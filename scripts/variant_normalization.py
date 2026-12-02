from pathlib import Path
from typing import Callable

from pyfaidx import Fasta

from scripts.vcf_parser import canonical_chromosome


class ReferenceDataError(RuntimeError):
    pass


class ReferenceAlleleMismatch(ValueError):
    pass


def _strip_newline(line: bytes) -> bytes:
    if line.endswith(b"\r\n"):
        return line[:-2]
    if line.endswith((b"\r", b"\n")):
        return line[:-1]
    return line


def write_fai(reference_path: str | Path) -> Path:
    path = Path(reference_path)
    entries: list[tuple[str, int, int, int, int]] = []
    current_name: str | None = None
    sequence_length = 0
    sequence_offset = 0
    line_bases = 0
    line_width = 0
    previous_line_bases: int | None = None
    previous_line_width: int | None = None

    def finish_record() -> None:
        if current_name is None:
            return
        if sequence_length == 0:
            raise ValueError(f"Reference contig {current_name!r} has no sequence.")
        if previous_line_bases is None or previous_line_bases > line_bases:
            raise ValueError(f"Reference contig {current_name!r} has invalid line wrapping.")
        entries.append(
            (current_name, sequence_length, sequence_offset, line_bases, line_width)
        )

    byte_offset = 0
    with path.open("rb") as source:
        for line in source:
            if line.startswith(b">"):
                finish_record()
                header = line[1:].strip().split()
                if not header:
                    raise ValueError("Reference FASTA contains an empty header.")
                current_name = header[0].decode("utf-8")
                sequence_length = 0
                sequence_offset = 0
                line_bases = 0
                line_width = 0
                previous_line_bases = None
                previous_line_width = None
            elif _strip_newline(line):
                if current_name is None:
                    raise ValueError("Reference sequence appears before a FASTA header.")
                bases = _strip_newline(line)
                if line_bases == 0:
                    sequence_offset = byte_offset
                    line_bases = len(bases)
                    line_width = len(line)
                elif (
                    previous_line_bases != line_bases
                    or previous_line_width != line_width
                ):
                    raise ValueError(
                        f"Reference contig {current_name!r} has inconsistent wrapped lines."
                    )
                previous_line_bases = len(bases)
                previous_line_width = len(line)
                sequence_length += len(bases)
            byte_offset += len(line)
    finish_record()

    if not entries:
        raise ValueError("Reference FASTA contains no records.")
    index_path = Path(f"{path}.fai")
    index_bytes = "".join(
        f"{name}\t{length}\t{offset}\t{bases}\t{width}\n"
        for name, length, offset, bases, width in entries
    ).encode("utf-8")
    index_path.write_bytes(index_bytes)
    return index_path


def _fai_matches_first_record(reference_path: Path) -> bool:
    index_path = Path(f"{reference_path}.fai")
    try:
        with reference_path.open("rb") as fasta:
            header = fasta.readline()
            sequence_line = b""
            sequence_offset = 0
            while line := fasta.readline():
                if _strip_newline(line):
                    sequence_line = line
                    sequence_offset = fasta.tell() - len(sequence_line)
                    break
        with index_path.open("rb") as index:
            fields = index.readline().rstrip(b"\r\n").split(b"\t")
        header_fields = header[1:].strip().split()
        if not header.startswith(b">") or not sequence_line or not fields or not header_fields:
            return False
        sequence = _strip_newline(sequence_line)
        return (
            len(fields) >= 5
            and fields[0] == header_fields[0]
            and int(fields[2]) == sequence_offset
            and int(fields[3]) == len(sequence)
            and int(fields[4]) == len(sequence_line)
        )
    except (OSError, ValueError):
        return False


class ReferenceGenome:
    def __init__(self, path: str | Path):
        reference_path = Path(path)
        if not reference_path.is_file():
            raise ReferenceDataError(f"Reference FASTA not found: {reference_path}")

        try:
            if not _fai_matches_first_record(reference_path):
                write_fai(reference_path)
            self._fasta = Fasta(
                str(reference_path),
                as_raw=True,
                sequence_always_upper=True,
                rebuild=False,
            )
        except (OSError, ValueError) as error:
            raise ReferenceDataError(f"Could not open reference FASTA: {error}") from error

        self._contigs: dict[str, str] = {}
        for contig in self._fasta.keys():
            canonical = canonical_chromosome(contig)
            if canonical in self._contigs:
                self._fasta.close()
                raise ReferenceDataError(
                    f"Reference FASTA has ambiguous contigs for chromosome {canonical}"
                )
            self._contigs[canonical] = contig

    def fetch(self, chromosome: str, start: int, end: int) -> str:
        canonical = canonical_chromosome(chromosome)
        contig = self._contigs.get(canonical)
        if contig is None:
            raise ReferenceDataError(f"Reference FASTA has no contig for chromosome {canonical}")
        if start < 0 or end < start:
            raise ValueError("Reference coordinates must be non-negative and ordered")

        sequence = str(self._fasta[contig][start:end]).upper()
        if len(sequence) != end - start:
            raise ReferenceDataError(f"Reference interval is out of range on chromosome {canonical}")
        return sequence

    def close(self) -> None:
        self._fasta.close()


def normalize_variant(
    chromosome: str,
    position: int,
    ref: str,
    alt: str,
    fetch_reference: Callable[[str, int, int], str],
) -> tuple[int, str, str]:
    """Return a minimally represented, left-aligned small variant (VCF 1-based position)."""
    ref = ref.upper()
    alt = alt.upper()
    if position < 1 or not ref or not alt:
        raise ValueError("Variant position, REF, and ALT must be non-empty and valid")

    reference_allele = fetch_reference(chromosome, position - 1, position - 1 + len(ref))
    if reference_allele != ref:
        raise ReferenceAlleleMismatch(
            f"Reference allele mismatch at {chromosome}:{position}: expected {reference_allele}, found {ref}"
        )

    sequence_alleles = set("ACGTN")
    if any(base not in sequence_alleles for base in ref + alt):
        return position, ref, alt

    position, ref, alt = _trim_common_bases(position, ref, alt)
    while len(ref) != len(alt) and position > 1:
        previous_base = fetch_reference(chromosome, position - 2, position - 1)
        shifted_allele = ref if len(ref) > len(alt) else alt
        if shifted_allele[-1] != previous_base:
            break
        ref = previous_base + ref[:-1]
        alt = previous_base + alt[:-1]
        position -= 1
        position, ref, alt = _trim_common_bases(position, ref, alt)

    return position, ref, alt


def _trim_common_bases(position: int, ref: str, alt: str) -> tuple[int, str, str]:
    while len(ref) > 1 and len(alt) > 1 and ref[-1] == alt[-1]:
        ref = ref[:-1]
        alt = alt[:-1]
    while len(ref) > 1 and len(alt) > 1 and ref[0] == alt[0]:
        ref = ref[1:]
        alt = alt[1:]
        position += 1
    return position, ref, alt
