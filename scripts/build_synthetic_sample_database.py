from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.annotation_store import ANNOTATION_SCHEMA_VERSION, OUTPUT_COLUMNS
from scripts.variant_normalization import ReferenceGenome, write_fai
from scripts.vcf_parser import canonical_chromosome


ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = ROOT / "Data" / "synthetic-sample"
SAMPLE_SOURCE_NAME = "GenomeAI synthetic sample set"
SAMPLE_VERSION = "synthetic-sample-1.0"
SAMPLE_CREATED_DATE = "2026-12-01"
SAMPLE_LABEL = "Synthetic example label (not a real classification)"
SAMPLE_LICENSE = (
    "Hand-written synthetic test records authored for this project; no third-party "
    "records or real genomic data are included."
)
CSV_COLUMNS = {
    "build",
    "chromosome",
    "position",
    "ref",
    "alt",
    "source_name",
    "record_id",
    "database_version",
    "clinical_significance_reported",
    "review_status",
    "explanation",
    "conflicting",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_synthetic_sample_database(
    *,
    csv_path: str | Path = SAMPLE_DIR / "annotations.csv",
    reference_path: str | Path = SAMPLE_DIR / "reference.fa",
    output_path: str | Path = SAMPLE_DIR / "annotations.parquet",
) -> dict[str, Any]:
    csv_file = Path(csv_path)
    reference_file = Path(reference_path)
    output = Path(output_path)
    if not csv_file.is_file() or not reference_file.is_file():
        raise FileNotFoundError("The synthetic annotation CSV and reference FASTA are required.")

    write_fai(reference_file)
    reference = ReferenceGenome(reference_file)
    rows: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, int, str, str, str]] = set()
    try:
        with csv_file.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if reader.fieldnames is None or not CSV_COLUMNS.issubset(reader.fieldnames):
                raise ValueError("Synthetic annotation CSV is missing required columns.")
            for line_number, record in enumerate(reader, start=2):
                try:
                    build = record["build"].strip()
                    chromosome = canonical_chromosome(record["chromosome"])
                    position = int(record["position"])
                    ref = record["ref"].strip().upper()
                    alt = record["alt"].strip().upper()
                except (KeyError, ValueError) as error:
                    raise ValueError(
                        f"Invalid synthetic annotation fields on CSV line {line_number}."
                    ) from error
                if build != "GRCh38" or position < 1 or not ref or not alt:
                    raise ValueError(f"Invalid synthetic variant key on CSV line {line_number}.")
                if record["source_name"] != SAMPLE_SOURCE_NAME:
                    raise ValueError(f"Unexpected source name on CSV line {line_number}.")
                if not re.fullmatch(r"SYNTH-\d{4}", record["record_id"]):
                    raise ValueError(f"Synthetic record IDs must use SYNTH-#### format (line {line_number}).")
                if record["database_version"] != SAMPLE_VERSION:
                    raise ValueError(f"Unexpected database version on CSV line {line_number}.")
                if record["clinical_significance_reported"] != SAMPLE_LABEL:
                    raise ValueError(f"Unexpected synthetic label on CSV line {line_number}.")
                conflicting_text = record["conflicting"].strip().lower()
                if conflicting_text not in {"true", "false"}:
                    raise ValueError(f"Invalid conflict flag on CSV line {line_number}.")
                if not record["review_status"].strip() or not record["explanation"].strip():
                    raise ValueError(f"Review status and explanation are required (line {line_number}).")
                key = (build, chromosome, position, ref, alt)
                if key in seen_keys:
                    raise ValueError(f"Duplicate synthetic variant key on CSV line {line_number}.")
                seen_keys.add(key)
                reference_allele = reference.fetch(
                    chromosome,
                    position - 1,
                    position - 1 + len(ref),
                )
                if reference_allele != ref:
                    raise ValueError(f"Synthetic REF does not match the mini-reference on line {line_number}.")
                rows.append(
                    {
                        "build": build,
                        "chromosome": chromosome,
                        "position": position,
                        "ref": ref,
                        "alt": alt,
                        "source_name": SAMPLE_SOURCE_NAME,
                        "record_id": record["record_id"],
                        "database_version": SAMPLE_VERSION,
                        "clinvar_record_id": None,
                        "clinvar_version": None,
                        "clinical_significance_reported": SAMPLE_LABEL,
                        "review_status": record["review_status"],
                        "explanation": record["explanation"],
                        "conflicting": conflicting_text == "true",
                        "gnomad_record_id": None,
                        "gnomad_version": None,
                        "gnomad_allele_frequency": None,
                    }
                )
    finally:
        reference.close()

    if not rows:
        raise ValueError("The synthetic annotation CSV contains no records.")
    output.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(rows).select(OUTPUT_COLUMNS)
    table = table.replace_schema_metadata(
        {
            b"schema_version": str(ANNOTATION_SCHEMA_VERSION).encode("ascii"),
            b"reference_build": b"GRCh38",
            b"manifest_file": (output.name + ".manifest.json").encode("utf-8"),
            b"dataset_kind": b"synthetic_sample",
            b"dataset_name": SAMPLE_SOURCE_NAME.encode("utf-8"),
            b"dataset_version": SAMPLE_VERSION.encode("ascii"),
            b"source_name": SAMPLE_SOURCE_NAME.encode("utf-8"),
        }
    )
    pq.write_table(table, output, compression="zstd")

    manifest = {
        "schema_version": ANNOTATION_SCHEMA_VERSION,
        "dataset_kind": "synthetic_sample",
        "dataset_name": SAMPLE_SOURCE_NAME,
        "dataset_version": SAMPLE_VERSION,
        "created_date": SAMPLE_CREATED_DATE,
        "license": SAMPLE_LICENSE,
        "record_count": len(rows),
        "reference_build_selector": "GRCh38",
        "coordinate_notice": (
            "All coordinates and reference bases are artificial; they do not represent real GRCh38 loci."
        ),
        "inputs": [
            {
                "source": SAMPLE_SOURCE_NAME,
                "local_file": csv_file.name,
                "version": SAMPLE_VERSION,
                "created_date": SAMPLE_CREATED_DATE,
                "license": SAMPLE_LICENSE,
                "sha256": _sha256(csv_file),
            },
            {
                "source": "Synthetic mini-reference authored for this sample set",
                "local_file": reference_file.name,
                "version": SAMPLE_VERSION,
                "created_date": SAMPLE_CREATED_DATE,
                "license": SAMPLE_LICENSE,
                "sha256": _sha256(reference_file),
            },
        ],
        "output": {
            "file": output.name,
            "sha256": _sha256(output),
        },
        "limitations": [
            "This is fabricated test data, not a person's genome or a real annotation source.",
            "Synthetic labels are not clinical classifications and must not be interpreted as disease evidence.",
        ],
    }
    manifest_path = output.with_suffix(output.suffix + ".manifest.json")
    manifest_path.write_bytes((json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the offline synthetic demo annotation Parquet.")
    parser.add_argument("--csv", default=str(SAMPLE_DIR / "annotations.csv"))
    parser.add_argument("--reference", default=str(SAMPLE_DIR / "reference.fa"))
    parser.add_argument("--output", default=str(SAMPLE_DIR / "annotations.parquet"))
    args = parser.parse_args()
    manifest = build_synthetic_sample_database(
        csv_path=args.csv,
        reference_path=args.reference,
        output_path=args.output,
    )
    print(json.dumps(manifest, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
