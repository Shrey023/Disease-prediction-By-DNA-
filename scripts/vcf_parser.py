from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Iterable, Iterator


class VCFParseError(ValueError):
    def __init__(self, line_number: int, message: str):
        self.line_number = line_number
        self.error_code = "MALFORMED_VCF"
        super().__init__(f"VCF line {line_number}: {message}")


@dataclass(frozen=True)
class SampleGenotype:
    sample_id: str
    raw_gt: str | None
    allele_indices: tuple[int | None, ...]
    phased: bool | None
    alt_dosage: int | None


@dataclass(frozen=True)
class ParsedVariant:
    line_number: int
    chromosome: str
    position: int
    record_id: str
    ref: str
    alt: str
    alt_index: int
    alt_count: int
    quality: float | None
    filters: tuple[str, ...]
    info: dict[str, str | bool | list[str]]
    info_numbers: dict[str, str]
    format_keys: tuple[str, ...]
    genotypes: tuple[SampleGenotype, ...]

    def info_for_alt(self, key: str) -> str | bool | None:
        value = self.info.get(key)
        if isinstance(value, bool) or value is None:
            return value

        number = self.info_numbers.get(key)
        values = value if isinstance(value, list) else [value]
        if number == "A" and len(values) == self.alt_count:
            return None if values[self.alt_index] == "." else values[self.alt_index]
        if number == "R" and len(values) == self.alt_count + 1:
            selected = values[self.alt_index + 1]
            return None if selected == "." else selected
        if len(values) == 1:
            return None if values[0] == "." else values[0]
        return ",".join(values)


@dataclass(frozen=True)
class VCFDocument:
    version: str
    metadata: tuple[str, ...]
    columns: tuple[str, ...]
    samples: tuple[str, ...]
    info_numbers: dict[str, str]
    reference_build_hint: str | None
    build_hints: tuple[str, ...]
    warnings: tuple[str, ...]
    variants: tuple[ParsedVariant, ...]


REQUIRED_COLUMNS = ("#CHROM", "POS", "ID", "REF", "ALT", "QUAL", "FILTER", "INFO")
FILEFORMAT_RE = re.compile(r"^##fileformat=VCFv4\.(\d+)$")
REFSEQ_CHROM_RE = re.compile(r"^NC_0000(\d{2})\.\d+$", re.IGNORECASE)


def canonical_chromosome(chromosome: str) -> str:
    value = chromosome.strip()
    if value.lower().startswith("chr"):
        value = value[3:]

    if value.upper().startswith("NC_012920."):
        return "MT"

    accession_match = REFSEQ_CHROM_RE.fullmatch(value)
    if accession_match:
        number = int(accession_match.group(1))
        if 1 <= number <= 22:
            return str(number)
        if number == 23:
            return "X"
        if number == 24:
            return "Y"

    upper = value.upper()
    if upper in {"M", "MT"}:
        return "MT"
    if upper in {"X", "Y"}:
        return upper
    if value.isdigit():
        return str(int(value))
    if not value:
        raise ValueError("chromosome must not be empty")
    return value


def _parse_meta_attributes(text: str) -> dict[str, str]:
    attributes: dict[str, str] = {}
    token: list[str] = []
    quoted = False
    escaped = False
    parts: list[str] = []

    for character in text:
        if escaped:
            token.append(character)
            escaped = False
        elif character == "\\" and quoted:
            token.append(character)
            escaped = True
        elif character == '"':
            token.append(character)
            quoted = not quoted
        elif character == "," and not quoted:
            parts.append("".join(token))
            token = []
        else:
            token.append(character)
    if token:
        parts.append("".join(token))

    for part in parts:
        key, separator, value = part.partition("=")
        if not separator:
            continue
        attributes[key.strip()] = value.strip().strip('"')
    return attributes


def _parse_info(value: str, line_number: int) -> dict[str, str | bool | list[str]]:
    if value == ".":
        return {}

    result: dict[str, str | bool | list[str]] = {}
    for item in value.split(";"):
        if not item:
            raise VCFParseError(line_number, "INFO contains an empty field")
        key, separator, raw_value = item.partition("=")
        if not key or key in result:
            raise VCFParseError(line_number, "INFO contains an empty or duplicate key")
        if not separator:
            result[key] = True
        elif not raw_value:
            raise VCFParseError(line_number, f"INFO field {key} has an empty value")
        elif "," in raw_value:
            result[key] = raw_value.split(",")
        else:
            result[key] = raw_value
    return result


def _parse_gt(
    sample_id: str,
    raw_gt: str | None,
    alt_index: int,
    alt_count: int,
    line_number: int,
) -> SampleGenotype:
    if raw_gt is None or raw_gt == "":
        return SampleGenotype(sample_id, None, (), None, None)

    if "/" in raw_gt and "|" in raw_gt:
        raise VCFParseError(line_number, f"sample {sample_id} has a GT mixing phase separators")

    separator = "|" if "|" in raw_gt else "/" if "/" in raw_gt else None
    tokens = raw_gt.split(separator) if separator else [raw_gt]
    alleles: list[int | None] = []
    for token in tokens:
        if token == ".":
            alleles.append(None)
        elif token.isdigit():
            allele_index = int(token)
            if allele_index > alt_count:
                raise VCFParseError(
                    line_number,
                    f"sample {sample_id} GT allele index exceeds the record's ALT count",
                )
            alleles.append(allele_index)
        else:
            raise VCFParseError(line_number, f"sample {sample_id} has an invalid GT value")

    phased = True if separator == "|" else False if separator == "/" else None
    if any(allele is None for allele in alleles):
        dosage = None
    else:
        dosage = sum(allele == alt_index + 1 for allele in alleles)

    return SampleGenotype(sample_id, raw_gt, tuple(alleles), phased, dosage)


def _infer_build_hints(metadata: Iterable[str]) -> tuple[str, ...]:
    hints: set[str] = set()
    for line in metadata:
        lowered = line.lower()
        if re.search(r"grch38|hg38|gcf_000001405\.40|\b38\b", lowered):
            hints.add("GRCh38")
        if re.search(r"grch37|hg19|gcf_000001405\.25|\b37\b", lowered):
            hints.add("GRCh37")

        if line.startswith("##contig=<") and line.endswith(">"):
            attributes = _parse_meta_attributes(line[len("##contig=<"):-1])
            contig_id = attributes.get("ID", "")
            version_match = re.search(r"^NC_\d+\.(\d+)$", contig_id, re.IGNORECASE)
            if version_match:
                version = int(version_match.group(1))
                if version >= 11:
                    hints.add("GRCh38")
                elif version <= 10:
                    hints.add("GRCh37")

    return tuple(sorted(hints))


def _parse_record(
    line: str,
    line_number: int,
    columns: tuple[str, ...],
    samples: tuple[str, ...],
    info_numbers: dict[str, str],
) -> list[ParsedVariant]:
    fields = line.split("\t")
    if len(fields) != len(columns):
        raise VCFParseError(
            line_number,
            f"expected {len(columns)} tab-separated fields from the header, found {len(fields)}",
        )

    try:
        chromosome = canonical_chromosome(fields[0])
    except ValueError as error:
        raise VCFParseError(line_number, str(error)) from error

    if not fields[1].isdigit() or int(fields[1]) < 1:
        raise VCFParseError(line_number, "POS must be a positive integer")
    position = int(fields[1])
    ref = fields[3]
    if not ref or ref == ".":
        raise VCFParseError(line_number, "REF must contain an allele")

    alts = fields[4].split(",")
    if not alts or any(not alt or alt == "." for alt in alts):
        raise VCFParseError(line_number, "ALT must contain one or more alleles")
    if any(alt.upper() == ref.upper() for alt in alts):
        raise VCFParseError(line_number, "ALT allele must differ from REF")

    if fields[5] == ".":
        quality = None
    else:
        try:
            quality = float(fields[5])
        except ValueError as error:
            raise VCFParseError(line_number, "QUAL must be numeric or '.'") from error
        if not math.isfinite(quality) or quality < 0:
            raise VCFParseError(line_number, "QUAL must be finite and non-negative")

    if fields[6] == ".":
        filters: tuple[str, ...] = ()
    else:
        filters = tuple(fields[6].split(";"))
        if any(not value for value in filters):
            raise VCFParseError(line_number, "FILTER contains an empty value")

    info = _parse_info(fields[7], line_number)
    format_keys: tuple[str, ...] = ()
    sample_fields: list[str] = []
    if samples:
        raw_format = fields[8]
        format_keys = tuple(raw_format.split(":"))
        if not raw_format or any(not key for key in format_keys) or len(set(format_keys)) != len(format_keys):
            raise VCFParseError(line_number, "FORMAT contains an empty or duplicate key")
        sample_fields = fields[9:]

    variants: list[ParsedVariant] = []
    for alt_index, alt in enumerate(alts):
        genotypes: list[SampleGenotype] = []
        if samples:
            for sample_id, sample_field in zip(samples, sample_fields):
                values = sample_field.split(":")
                if len(values) > len(format_keys):
                    raise VCFParseError(line_number, f"sample {sample_id} has too many FORMAT values")
                values.extend(["."] * (len(format_keys) - len(values)))
                if "GT" in format_keys:
                    raw_gt = values[format_keys.index("GT")]
                    genotypes.append(
                        _parse_gt(sample_id, raw_gt, alt_index, len(alts), line_number)
                    )

        variants.append(
            ParsedVariant(
                line_number=line_number,
                chromosome=chromosome,
                position=position,
                record_id=fields[2],
                ref=ref,
                alt=alt,
                alt_index=alt_index,
                alt_count=len(alts),
                quality=quality,
                filters=filters,
                info=info,
                info_numbers=info_numbers,
                format_keys=format_keys,
                genotypes=tuple(genotypes),
            )
        )

    return variants


class VCFReader:
    def __init__(self, lines: Iterable[str], selected_build: str | None = None):
        if selected_build is not None and selected_build not in {"GRCh37", "GRCh38"}:
            raise ValueError("selected_build must be GRCh37, GRCh38, or None")

        self._lines = iter(lines)
        metadata: list[str] = []
        version: str | None = None
        columns: tuple[str, ...] | None = None
        info_numbers: dict[str, str] = {}
        self._next_line_number = 1

        for line_number, raw_line in enumerate(self._lines, start=1):
            line = raw_line.rstrip("\r\n")
            self._next_line_number = line_number + 1
            if not line:
                continue
            if line.startswith("##"):
                metadata.append(line)
                match = FILEFORMAT_RE.fullmatch(line)
                if match:
                    if version is not None:
                        raise VCFParseError(line_number, "duplicate fileformat declaration")
                    version = f"VCFv4.{match.group(1)}"
                if line.startswith("##INFO=<") and line.endswith(">"):
                    attributes = _parse_meta_attributes(line[len("##INFO=<"):-1])
                    if "ID" in attributes and "Number" in attributes:
                        info_numbers[attributes["ID"]] = attributes["Number"]
                continue
            if not line.startswith("#CHROM"):
                raise VCFParseError(line_number, "record or header appeared before the #CHROM line")

            candidate_columns = tuple(line.split("\t"))
            if len(candidate_columns) < len(REQUIRED_COLUMNS) or candidate_columns[:8] != REQUIRED_COLUMNS:
                raise VCFParseError(line_number, "header must start with the eight required VCF columns")
            if len(candidate_columns) > 8 and candidate_columns[8] != "FORMAT":
                raise VCFParseError(line_number, "sample columns must be preceded by FORMAT")
            if len(candidate_columns) == 9:
                raise VCFParseError(line_number, "FORMAT requires at least one sample column")
            samples = candidate_columns[9:] if len(candidate_columns) > 8 else ()
            if len(set(samples)) != len(samples) or any(not sample for sample in samples):
                raise VCFParseError(line_number, "sample names must be non-empty and unique")
            columns = candidate_columns
            break
        else:
            line_number = self._next_line_number - 1

        if version is None:
            raise VCFParseError(1, "missing VCFv4 fileformat declaration")
        if columns is None:
            raise VCFParseError(max(line_number, 1), "missing #CHROM header")

        build_hints = _infer_build_hints(metadata)
        reference_build_hint = build_hints[0] if len(build_hints) == 1 else None
        warnings: list[str] = []
        if len(build_hints) > 1:
            warnings.append(
                f"VCF header contains conflicting genome-build hints ({', '.join(build_hints)})."
            )
        elif reference_build_hint and selected_build and reference_build_hint != selected_build:
            warnings.append(
                f"VCF header suggests {reference_build_hint}, but {selected_build} was selected; "
                "proceeding with the selected build."
            )
        elif reference_build_hint is None:
            warnings.append("VCF header does not identify a reference build.")

        self.header = VCFDocument(
            version=version,
            metadata=tuple(metadata),
            columns=columns,
            samples=columns[9:] if len(columns) > 8 else (),
            info_numbers=info_numbers,
            reference_build_hint=reference_build_hint,
            build_hints=build_hints,
            warnings=tuple(warnings),
            variants=(),
        )

    def __iter__(self) -> Iterator[ParsedVariant]:
        for line_number, raw_line in enumerate(self._lines, start=self._next_line_number):
            line = raw_line.rstrip("\r\n")
            if not line:
                continue
            if line.startswith("#"):
                raise VCFParseError(line_number, "unexpected header line after #CHROM")
            for variant in _parse_record(
                line,
                line_number,
                self.header.columns,
                self.header.samples,
                self.header.info_numbers,
            ):
                yield variant


def parse_vcf(text: str, selected_build: str | None = None) -> VCFDocument:
    reader = VCFReader(text.splitlines(), selected_build)
    return VCFDocument(
        version=reader.header.version,
        metadata=reader.header.metadata,
        columns=reader.header.columns,
        samples=reader.header.samples,
        info_numbers=reader.header.info_numbers,
        reference_build_hint=reader.header.reference_build_hint,
        build_hints=reader.header.build_hints,
        warnings=reader.header.warnings,
        variants=tuple(reader),
    )
