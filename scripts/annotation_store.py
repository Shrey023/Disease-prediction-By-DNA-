import gzip
import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, TextIO

import pyarrow as pa
import pyarrow.parquet as pq

from scripts.variant_normalization import ReferenceGenome, normalize_variant
from scripts.vcf_parser import ParsedVariant, VCFReader, canonical_chromosome


GENE_PANEL_PATH = Path(__file__).resolve().parents[1] / "Data" / "gene_panel.txt"
GNOMAD_VERSION = {"GRCh38": "4.1.1", "GRCh37": "2.1.1"}
CLINVAR_VERSION = "2026-11-29"
CLINVAR_LICENSE = (
    "NCBI public data policy: NCBI imposes no restrictions on use or redistribution; "
    "submitter rights may apply."
)
GNOMAD_LICENSE = "CC0; gnomAD requests attribution."
NCBI_POLICY_URL = "https://www.ncbi.nlm.nih.gov/home/about/policies/"
GNOMAD_POLICY_URL = "https://gnomad.broadinstitute.org/policies"
NCBI_REFSEQ_LICENSE = "NCBI public data policy; submitter rights may apply."
REFSEQ_URLS = {
    "GRCh38": (
        "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/"
        "GCF_000001405.40_GRCh38.p14/GCF_000001405.40_GRCh38.p14_genomic.fna.gz"
    ),
    "GRCh37": (
        "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/"
        "GCF_000001405.25_GRCh37.p13/GCF_000001405.25_GRCh37.p13_genomic.fna.gz"
    ),
}
KEY_COLUMNS = ("build", "chromosome", "position", "ref", "alt")
ANNOTATION_SCHEMA_VERSION = 2
OUTPUT_COLUMNS = (
    *KEY_COLUMNS,
    "source_name",
    "record_id",
    "database_version",
    "clinvar_record_id",
    "clinvar_version",
    "clinical_significance_reported",
    "review_status",
    "explanation",
    "conflicting",
    "gnomad_record_id",
    "gnomad_version",
    "gnomad_allele_frequency",
)
ML_LOOKUP_SUFFIX = ".ml.sqlite"


class AnnotationBuildError(RuntimeError):
    pass


def _open_vcf(path: Path) -> TextIO:
    if path.suffix.lower() in {".gz", ".bgz", ".bgzip"}:
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    return path.open("rt", encoding="utf-8", newline="")


def _sha256(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def _validate_date(value: str, label: str) -> str:
    try:
        date.fromisoformat(value)
    except ValueError as error:
        raise AnnotationBuildError(f"{label} must use YYYY-MM-DD format") from error
    return value


def _load_panel(path: Path | None) -> set[str]:
    panel_path = path or GENE_PANEL_PATH
    if not panel_path.is_file():
        raise AnnotationBuildError(f"Gene panel file not found: {panel_path}")
    genes = {
        line.strip().upper()
        for line in panel_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    if not genes:
        raise AnnotationBuildError("Gene panel contains no gene symbols")
    return genes


def _format_symbols(value: Any, format_fields: list[str] | None) -> set[str]:
    if value is None or isinstance(value, bool):
        return set()
    values = value if isinstance(value, list) else [value]
    symbols: set[str] = set()
    for item in values:
        if not isinstance(item, str):
            continue
        if format_fields and ("SYMBOL" in format_fields or "Gene" in format_fields):
            symbol_field = "SYMBOL" if "SYMBOL" in format_fields else "Gene"
            index = format_fields.index(symbol_field)
            for annotation in item.split(","):
                fields = annotation.split("|")
                if index < len(fields) and fields[index]:
                    symbols.add(fields[index].upper())
        else:
            for gene in re.split(r"[|,]", item):
                symbol = gene.split(":", 1)[0].strip()
                if symbol and symbol != ".":
                    symbols.add(symbol.upper())
    return symbols


def _csq_format(metadata: tuple[str, ...]) -> list[str] | None:
    for line in metadata:
        if not line.startswith("##INFO=<ID=CSQ,"):
            continue
        match = re.search(r"Format: ([^\"<>]+)", line)
        if match:
            return match.group(1).split("|")
    return None


def _gene_symbols(variant: ParsedVariant, csq_fields: list[str] | None) -> set[str]:
    geneinfo = variant.info_for_alt("GENEINFO")
    symbols = _format_symbols(geneinfo, None)
    if symbols:
        return symbols
    csq = variant.info_for_alt("CSQ")
    return _format_symbols(csq, csq_fields)


def _alt_info_text(variant: ParsedVariant, key: str) -> str | None:
    value = variant.info_for_alt(key)
    if value is None or isinstance(value, bool):
        return None
    return value


def _source_record_id(variant: ParsedVariant) -> str:
    allele_id = _alt_info_text(variant, "ALLELEID")
    if allele_id:
        return allele_id
    if variant.record_id and variant.record_id != ".":
        return variant.record_id
    variation_id = _alt_info_text(variant, "CLNVID")
    if variation_id:
        return variation_id
    return f"ClinVar VCF line {variant.line_number} ({variant.chromosome}:{variant.position}:{variant.ref}:{variant.alt})"


def _conflicting(label: str | None) -> bool:
    return bool(label and "conflict" in label.lower())


def _normalize(
    variant: ParsedVariant,
    reference: ReferenceGenome,
) -> tuple[int, str, str]:
    return normalize_variant(
        variant.chromosome,
        variant.position,
        variant.ref,
        variant.alt,
        reference.fetch,
    )


def _read_clinvar(
    source: Path,
    build: str,
    panel: set[str],
    reference: ReferenceGenome,
    lookup_database: sqlite3.Connection | None = None,
) -> dict[tuple[str, int, str, str], list[dict[str, Any]]]:
    entries: dict[tuple[str, int, str, str], list[dict[str, Any]]] = defaultdict(list)
    with _open_vcf(source) as source_file:
        reader = VCFReader(source_file, selected_build=build)
        csq_fields = _csq_format(reader.header.metadata)
        for variant in reader:
            if not (_gene_symbols(variant, csq_fields) & panel):
                panel_match = False
            else:
                panel_match = True
            position, ref, alt = _normalize(variant, reference)
            key = (variant.chromosome, position, ref, alt)
            significance = _alt_info_text(variant, "CLNSIG")
            review_status = _alt_info_text(variant, "CLNREVSTAT")
            record = {
                "source_name": "ClinVar",
                "record_id": _source_record_id(variant),
                "database_version": CLINVAR_VERSION,
                "clinvar_record_id": _source_record_id(variant),
                "clinvar_version": CLINVAR_VERSION,
                "clinical_significance_reported": significance,
                "review_status": review_status,
                "explanation": (
                    f"ClinVar reports the source label '{significance}'. "
                    "This is source evidence, not a diagnosis or clinical interpretation."
                    if significance
                    else "ClinVar record matched, but no clinical-significance label was present."
                ),
                "conflicting": _conflicting(significance),
            }
            if lookup_database is not None:
                lookup_database.execute(
                    """
                    INSERT OR REPLACE INTO clinvar_variants
                    (build, chromosome, position, ref, alt, record_id, database_version,
                     clinical_significance_reported, review_status, explanation, conflicting)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        build,
                        variant.chromosome,
                        position,
                        ref,
                        alt,
                        record["clinvar_record_id"],
                        record["clinvar_version"],
                        significance,
                        review_status,
                        record["explanation"],
                        int(record["conflicting"]),
                    ),
                )
            if panel_match:
                entries[key].append(record)
    return entries


def _read_gnomad(
    source: Path,
    build: str,
    panel: set[str],
    reference: ReferenceGenome,
    lookup_database: sqlite3.Connection | None = None,
) -> dict[tuple[str, int, str, str], dict[str, Any]]:
    entries: dict[tuple[str, int, str, str], dict[str, Any]] = {}
    with _open_vcf(source) as source_file:
        reader = VCFReader(source_file, selected_build=build)
        csq_fields = _csq_format(reader.header.metadata)
        for variant in reader:
            if not (_gene_symbols(variant, csq_fields) & panel):
                continue
            frequency_text = _alt_info_text(variant, "AF")
            if frequency_text is None:
                continue
            try:
                frequency = float(frequency_text)
            except ValueError as error:
                raise AnnotationBuildError(
                    f"Invalid gnomAD AF at VCF line {variant.line_number}"
                ) from error
            if not 0 <= frequency <= 1:
                raise AnnotationBuildError(
                    f"Out-of-range gnomAD AF at VCF line {variant.line_number}"
                )
            position, ref, alt = _normalize(variant, reference)
            key = (variant.chromosome, position, ref, alt)
            entry = {
                "gnomad_record_id": (
                    variant.record_id
                    if variant.record_id and variant.record_id != "."
                    else f"{variant.chromosome}-{position}-{ref}-{alt}"
                ),
                "gnomad_version": GNOMAD_VERSION[build],
                "gnomad_allele_frequency": frequency,
            }
            entries[key] = entry
            if lookup_database is not None:
                lookup_database.execute(
                    """
                    INSERT OR REPLACE INTO gnomad_variants
                    (build, chromosome, position, ref, alt, record_id, database_version, allele_frequency)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        build,
                        variant.chromosome,
                        position,
                        ref,
                        alt,
                        entry["gnomad_record_id"],
                        entry["gnomad_version"],
                        frequency,
                    ),
                )
    return entries


def _initialize_ml_lookup_database(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        DROP TABLE IF EXISTS clinvar_variants;
        DROP TABLE IF EXISTS gnomad_variants;
        CREATE TABLE clinvar_variants (
            build TEXT NOT NULL,
            chromosome TEXT NOT NULL,
            position INTEGER NOT NULL,
            ref TEXT NOT NULL,
            alt TEXT NOT NULL,
            record_id TEXT NOT NULL,
            database_version TEXT NOT NULL,
            clinical_significance_reported TEXT,
            review_status TEXT,
            explanation TEXT NOT NULL,
            conflicting INTEGER NOT NULL,
            PRIMARY KEY (build, chromosome, position, ref, alt, record_id)
        );
        CREATE INDEX clinvar_variant_key
            ON clinvar_variants (build, chromosome, position, ref, alt);
        CREATE TABLE gnomad_variants (
            build TEXT NOT NULL,
            chromosome TEXT NOT NULL,
            position INTEGER NOT NULL,
            ref TEXT NOT NULL,
            alt TEXT NOT NULL,
            record_id TEXT NOT NULL,
            database_version TEXT NOT NULL,
            allele_frequency REAL NOT NULL,
            PRIMARY KEY (build, chromosome, position, ref, alt)
        );
        CREATE INDEX gnomad_variant_key
            ON gnomad_variants (build, chromosome, position, ref, alt);
        PRAGMA user_version = 1;
        """
    )


def build_annotation_database(
    *,
    build: str,
    clinvar_vcf: str | Path,
    gnomad_vcf: str | Path | list[str | Path],
    reference_fasta: str | Path,
    output_path: str | Path,
    clinvar_source_url: str,
    gnomad_source_url: str,
    clinvar_download_date: str,
    gnomad_download_date: str,
    reference_download_date: str,
    gene_panel_path: str | Path | None = None,
) -> dict[str, Any]:
    if build not in GNOMAD_VERSION:
        raise AnnotationBuildError("build must be GRCh37 or GRCh38")
    clinvar_path = Path(clinvar_vcf)
    gnomad_paths = (
        [Path(path) for path in gnomad_vcf]
        if isinstance(gnomad_vcf, list)
        else [Path(gnomad_vcf)]
    )
    reference_path = Path(reference_fasta)
    output = Path(output_path)
    for path in (clinvar_path, *gnomad_paths, reference_path):
        if not path.is_file():
            raise AnnotationBuildError(f"Input file not found: {path}")
    if not gnomad_paths:
        raise AnnotationBuildError("At least one gnomAD VCF shard must be provided")
    if not clinvar_source_url or not gnomad_source_url:
        raise AnnotationBuildError("Source URLs must be provided for the data manifest")

    clinvar_date = _validate_date(clinvar_download_date, "ClinVar download date")
    gnomad_date = _validate_date(gnomad_download_date, "gnomAD download date")
    reference_date = _validate_date(reference_download_date, "Reference download date")
    panel = _load_panel(Path(gene_panel_path) if gene_panel_path else None)

    ml_lookup_path = output.with_suffix(output.suffix + ML_LOOKUP_SUFFIX)
    ml_lookup_path.parent.mkdir(parents=True, exist_ok=True)
    reference = ReferenceGenome(reference_path)
    lookup_database: sqlite3.Connection | None = None
    try:
        lookup_database = sqlite3.connect(ml_lookup_path)
        _initialize_ml_lookup_database(lookup_database)
        clinvar_entries = _read_clinvar(
            clinvar_path,
            build,
            panel,
            reference,
            lookup_database,
        )
        gnomad_entries: dict[tuple[str, int, str, str], dict[str, Any]] = {}
        for gnomad_path in gnomad_paths:
            gnomad_entries.update(
                _read_gnomad(gnomad_path, build, panel, reference, lookup_database)
            )
        lookup_database.commit()
    finally:
        reference.close()
        if lookup_database is not None:
            lookup_database.close()

    rows: list[dict[str, Any]] = []
    for key, clinvar_records in clinvar_entries.items():
        chromosome, position, ref, alt = key
        gnomad_record = gnomad_entries.get(key)
        for clinvar_record in clinvar_records:
            rows.append(
                {
                    "build": build,
                    "chromosome": chromosome,
                    "position": position,
                    "ref": ref,
                    "alt": alt,
                    **clinvar_record,
                    "gnomad_record_id": gnomad_record["gnomad_record_id"] if gnomad_record else None,
                    "gnomad_version": gnomad_record["gnomad_version"] if gnomad_record else None,
                    "gnomad_allele_frequency": (
                        gnomad_record["gnomad_allele_frequency"] if gnomad_record else None
                    ),
                }
            )

    output.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(rows) if rows else pa.table({column: pa.array([], type=pa.string()) for column in OUTPUT_COLUMNS})
    table = table.select(OUTPUT_COLUMNS)
    table = table.replace_schema_metadata(
        {
            b"schema_version": str(ANNOTATION_SCHEMA_VERSION).encode("ascii"),
            b"reference_build": build.encode("ascii"),
            b"manifest_file": (output.name + ".manifest.json").encode("utf-8"),
            b"dataset_kind": b"configured_annotations",
            b"dataset_name": b"Configured local annotation database",
        }
    )
    pq.write_table(table, output, compression="zstd")

    manifest = {
        "schema_version": ANNOTATION_SCHEMA_VERSION,
        "dataset_kind": "configured_annotations",
        "dataset_name": "Configured local annotation database",
        "generated_at": date.today().isoformat(),
        "reference_build": build,
        "gene_panel": sorted(panel),
        "record_count": len(rows),
        "ml_lookup_database": {
            "file": ml_lookup_path.name,
            "schema_version": 1,
            "clinvar_record_count": _sqlite_count(ml_lookup_path, "clinvar_variants"),
            "gnomad_record_count": _sqlite_count(ml_lookup_path, "gnomad_variants"),
            "sha256": _sha256(ml_lookup_path),
        },
        "inputs": [
            {
                "source": "ClinVar",
                "version": CLINVAR_VERSION,
                "source_url": clinvar_source_url,
                "local_file": clinvar_path.name,
                "download_date": clinvar_date,
                "license": CLINVAR_LICENSE,
                "license_url": NCBI_POLICY_URL,
                "sha256": _sha256(clinvar_path),
            },
            *[
                {
                "source": "gnomAD exomes",
                "version": GNOMAD_VERSION[build],
                "source_url": gnomad_source_url,
                "local_file": gnomad_path.name,
                "download_date": gnomad_date,
                "license": GNOMAD_LICENSE,
                "license_url": GNOMAD_POLICY_URL,
                "sha256": _sha256(gnomad_path),
                }
                for gnomad_path in gnomad_paths
            ],
            {
                "source": "NCBI RefSeq reference assembly",
                "version": "GCF_000001405.40" if build == "GRCh38" else "GCF_000001405.25",
                "source_url": REFSEQ_URLS[build],
                "local_file": reference_path.name,
                "download_date": reference_date,
                "license": NCBI_REFSEQ_LICENSE,
                "license_url": NCBI_POLICY_URL,
                "sha256": _sha256(reference_path),
            },
        ],
        "processing": [
            "Split multiallelic records into one row per ALT allele.",
            "Filtered ClinVar and gnomAD rows to the approved gene panel.",
            "Indexed ClinVar records across the full downloaded snapshot for precedence checks.",
            "Indexed gnomAD AF for panel variants independently of ClinVar matches.",
            "Normalized alleles against the selected NCBI RefSeq assembly.",
            "Retained ClinVar conflicting labels verbatim and flagged them.",
            "Stored global gnomAD exome AF only; population-specific AF is not included.",
            "Joined gnomAD frequency to ClinVar variants by build, chromosome, position, REF, and ALT.",
        ],
        "limitations": [
            "Only variants represented in this local panel subset are queryable.",
            "The ClinVar precedence index covers the full downloaded snapshot; it is not a live ClinVar query.",
            "gnomAD-only rows are restricted to the approved gene panel.",
            "The database is research and education data, not for clinical use.",
        ],
    }
    manifest_path = output.with_suffix(output.suffix + ".manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def _sqlite_count(path: Path, table_name: str) -> int:
    with sqlite3.connect(path) as connection:
        return int(connection.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0])


class MLAnnotationLookup:
    def __init__(self, path: str | Path, expected_build: str):
        self.path = Path(path)
        if not self.path.is_file():
            raise FileNotFoundError(f"ML annotation lookup database not found: {self.path}")
        self.connection = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        self.connection.row_factory = sqlite3.Row
        schema_version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        if schema_version != 1:
            self.connection.close()
            raise AnnotationBuildError(
                f"ML lookup schema version {schema_version} is not supported"
            )
        builds = {
            row[0]
            for row in self.connection.execute(
                "SELECT DISTINCT build FROM clinvar_variants UNION SELECT DISTINCT build FROM gnomad_variants"
            )
        }
        if builds and builds != {expected_build}:
            self.connection.close()
            raise AnnotationBuildError(
                f"ML lookup build is {', '.join(sorted(builds))}, not {expected_build}"
            )
        self.expected_build = expected_build

    def clinvar_for(
        self,
        chromosome: str,
        position: int,
        ref: str,
        alt: str,
    ) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            """
            SELECT record_id, database_version, clinical_significance_reported,
                   review_status, explanation, conflicting
            FROM clinvar_variants
            WHERE build = ? AND chromosome = ? AND position = ? AND ref = ? AND alt = ?
            ORDER BY record_id
            """,
            (self.expected_build, canonical_chromosome(chromosome), position, ref, alt),
        )
        return [
            {
                "source_name": "ClinVar",
                "record_id": row["record_id"],
                "database_version": row["database_version"],
                "clinvar_record_id": row["record_id"],
                "clinvar_version": row["database_version"],
                "clinical_significance_reported": row["clinical_significance_reported"],
                "review_status": row["review_status"],
                "explanation": row["explanation"],
                "conflicting": bool(row["conflicting"]),
            }
            for row in rows
        ]

    def gnomad_for(
        self,
        chromosome: str,
        position: int,
        ref: str,
        alt: str,
    ) -> dict[str, Any] | None:
        row = self.connection.execute(
            """
            SELECT record_id, database_version, allele_frequency
            FROM gnomad_variants
            WHERE build = ? AND chromosome = ? AND position = ? AND ref = ? AND alt = ?
            """,
            (self.expected_build, canonical_chromosome(chromosome), position, ref, alt),
        ).fetchone()
        if row is None:
            return None
        return {
            "gnomad_record_id": row["record_id"],
            "gnomad_version": row["database_version"],
            "gnomad_allele_frequency": row["allele_frequency"],
        }

    def close(self) -> None:
        self.connection.close()


def read_annotation_database(
    path: str | Path,
    expected_build: str,
) -> dict[tuple[str, str, int, str, str], list[dict[str, Any]]]:
    database_path = Path(path)
    if not database_path.is_file():
        raise FileNotFoundError(f"Annotation database not found: {database_path}")
    try:
        metadata = pq.read_schema(database_path).metadata or {}
        stored_build = metadata.get(b"reference_build", b"").decode("ascii", errors="replace")
        if stored_build != expected_build:
            raise AnnotationBuildError(
                f"Annotation database build is {stored_build or 'unknown'}, not {expected_build}"
            )
        available_columns = set(pq.read_schema(database_path).names)
        missing_key_columns = set(KEY_COLUMNS) - available_columns
        if missing_key_columns:
            raise AnnotationBuildError(
                "Annotation Parquet is missing key columns: "
                + ", ".join(sorted(missing_key_columns))
            )
        table = pq.read_table(
            database_path,
            columns=[column for column in OUTPUT_COLUMNS if column in available_columns],
        )
    except (pa.ArrowException, OSError, ValueError) as error:
        raise AnnotationBuildError(f"Could not read annotation Parquet: {error}") from error
    result: dict[tuple[str, str, int, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in table.to_pylist():
        if "source_name" not in row:
            row["source_name"] = "ClinVar" if row.get("clinvar_record_id") else None
        if "record_id" not in row:
            row["record_id"] = row.get("clinvar_record_id")
        if "database_version" not in row:
            row["database_version"] = row.get("clinvar_version")
        for column in OUTPUT_COLUMNS:
            row.setdefault(column, None)
        if row["build"] != expected_build:
            continue
        key = (
            row["build"],
            canonical_chromosome(row["chromosome"]),
            row["position"],
            row["ref"],
            row["alt"],
        )
        result[key].append(row)
    return result


def read_annotation_database_metadata(path: str | Path) -> dict[str, str | None]:
    database_path = Path(path)
    if not database_path.is_file():
        raise FileNotFoundError(f"Annotation database not found: {database_path}")
    try:
        metadata = pq.read_schema(database_path).metadata or {}
    except (pa.ArrowException, OSError) as error:
        raise AnnotationBuildError(f"Could not read annotation Parquet metadata: {error}") from error

    def decode(name: str) -> str | None:
        value = metadata.get(name.encode("ascii"))
        return value.decode("utf-8", errors="replace") if value is not None else None

    return {
        "dataset_kind": decode("dataset_kind") or "configured_annotations",
        "dataset_name": decode("dataset_name") or "Configured local annotation database",
        "dataset_version": decode("dataset_version"),
        "source_name": decode("source_name"),
        "reference_build": decode("reference_build"),
    }
