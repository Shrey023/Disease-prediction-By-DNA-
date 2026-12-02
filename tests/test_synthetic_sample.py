from __future__ import annotations

import json
import shutil
from pathlib import Path

import pyarrow.parquet as pq

from scripts.annotation_store import (
    ANNOTATION_SCHEMA_VERSION,
    OUTPUT_COLUMNS,
    read_annotation_database,
    read_annotation_database_metadata,
)
from scripts.build_synthetic_sample_database import build_synthetic_sample_database
from scripts.variant_normalization import ReferenceGenome
from scripts.vcf_annotation_analyzer import analyze_vcf


ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = ROOT / "Data" / "synthetic-sample"
DEMO_DIR = ROOT / "public" / "demo"


def _build_database(tmp_path: Path) -> Path:
    output = tmp_path / "synthetic.parquet"
    build_synthetic_sample_database(output_path=output)
    return output


def test_builder_creates_versioned_shared_schema_and_traceable_fake_records(
    tmp_path: Path,
) -> None:
    output = _build_database(tmp_path)
    manifest_path = output.with_suffix(output.suffix + ".manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    parquet_schema = pq.read_schema(output)

    assert manifest["dataset_kind"] == "synthetic_sample"
    assert manifest["dataset_name"] == "GenomeAI synthetic sample set"
    assert manifest["record_count"] == 2
    assert manifest["coordinate_notice"].startswith("All coordinates and reference bases are artificial")
    assert manifest["output"]["sha256"]
    assert parquet_schema.names == list(OUTPUT_COLUMNS)
    assert parquet_schema.metadata[b"schema_version"] == str(ANNOTATION_SCHEMA_VERSION).encode()
    assert parquet_schema.metadata[b"dataset_kind"] == b"synthetic_sample"

    annotations = read_annotation_database(output, "GRCh38")
    row = annotations[("GRCh38", "1", 2, "C", "T")][0]
    assert row["source_name"] == "GenomeAI synthetic sample set"
    assert row["record_id"] == "SYNTH-0001"
    assert row["clinvar_record_id"] is None
    assert read_annotation_database_metadata(output)["dataset_kind"] == "synthetic_sample"


def test_rebuilt_sample_outputs_match_the_bundled_files_byte_for_byte(
    tmp_path: Path,
) -> None:
    sample_dir = tmp_path / "synthetic-sample"
    sample_dir.mkdir()
    csv_path = sample_dir / "annotations.csv"
    reference_path = sample_dir / "reference.fa"
    shutil.copyfile(SAMPLE_DIR / "annotations.csv", csv_path)
    shutil.copyfile(SAMPLE_DIR / "reference.fa", reference_path)
    output_path = sample_dir / "annotations.parquet"

    build_synthetic_sample_database(
        csv_path=csv_path,
        reference_path=reference_path,
        output_path=output_path,
    )

    for name in (
        "annotations.parquet",
        "annotations.parquet.manifest.json",
        "reference.fa.fai",
    ):
        assert (sample_dir / name).read_bytes() == (SAMPLE_DIR / name).read_bytes()


def test_fai_offsets_match_fasta_bytes_and_reader_rebuilds_stale_crlf_index(
    tmp_path: Path,
) -> None:
    fasta_bytes = (SAMPLE_DIR / "reference.fa").read_bytes()
    fai_bytes = (SAMPLE_DIR / "reference.fa.fai").read_bytes()
    first_sequence_offset = fasta_bytes.index(b"ACGT")
    fields = fai_bytes.rstrip(b"\n").split(b"\t")
    assert int(fields[2]) == first_sequence_offset
    assert fasta_bytes[int(fields[2]) : int(fields[2]) + int(fields[3])] == b"ACGTACGTACGTACGT"
    assert int(fields[4]) == len(b"ACGTACGTACGTACGT\n")

    crlf_reference = tmp_path / "reference.fa"
    crlf_reference.write_bytes(fasta_bytes.replace(b"\n", b"\r\n"))
    crlf_fai = Path(f"{crlf_reference}.fai")
    crlf_fai.write_bytes(fai_bytes)
    reference = ReferenceGenome(crlf_reference)
    try:
        assert reference.fetch("1", 1, 2) == "C"
        assert "\r" not in reference.fetch("1", 0, 16)
    finally:
        reference.close()


def test_synthetic_analyzer_matches_only_fake_records_and_never_scores(
    tmp_path: Path,
) -> None:
    database = _build_database(tmp_path)
    reference = SAMPLE_DIR / "reference.fa"

    matched = analyze_vcf(
        DEMO_DIR / "sample-synthetic.vcf",
        "GRCh38",
        database,
        reference,
        synthetic_sample=True,
    )
    assert matched["annotation_dataset"]["sample_notice"] == "SAMPLE DATA, NOT REAL ANNOTATIONS"
    assert "not in the local annotation set" in matched["analysis_summary"]
    assert matched["variants"][0]["match_status"] == "matched"
    evidence = matched["variants"][0]["evidence"]
    assert evidence["dataset_kind"] == "synthetic_sample"
    record = evidence["records"][0]
    assert record["source_name"] == "GenomeAI synthetic sample set"
    assert record["record_id"] == "SYNTH-0001"
    assert record["clinical_significance_reported"] == (
        "Synthetic example label (not a real classification)"
    )
    assert "clinvar" not in evidence

    unmatched = analyze_vcf(
        DEMO_DIR / "sample-unmatched-synthetic.vcf",
        "GRCh38",
        database,
        reference,
        synthetic_sample=True,
    )
    assert [item["match_status"] for item in unmatched["variants"]] == [
        "not_in_local_annotation_set",
        "not_in_local_annotation_set",
    ]
    assert all(item["ml_assessment"]["status"] == "not_scored" for item in unmatched["variants"])
    assert "2 variant(s) were not in the local annotation set" in unmatched["analysis_summary"]

    multiallelic = analyze_vcf(
        DEMO_DIR / "sample-multiallelic-synthetic.vcf",
        "GRCh38",
        database,
        reference,
        synthetic_sample=True,
    )
    assert [(item["ref"], item["alt"]) for item in multiallelic["variants"]] == [
        ("C", "T"),
        ("C", "G"),
    ]
    assert [item["match_status"] for item in multiallelic["variants"]] == [
        "matched",
        "not_in_local_annotation_set",
    ]

    malformed = analyze_vcf(
        DEMO_DIR / "sample-malformed-synthetic.vcf",
        "GRCh38",
        database,
        reference,
        synthetic_sample=True,
    )
    assert malformed["error_code"] == "MALFORMED_VCF"


def test_sample_database_cannot_be_used_by_the_configured_upload_path(
    tmp_path: Path,
) -> None:
    database = _build_database(tmp_path)
    response = analyze_vcf(
        DEMO_DIR / "sample-synthetic.vcf",
        "GRCh38",
        database,
        SAMPLE_DIR / "reference.fa",
    )
    assert response["error_code"] == "ANNOTATION_DATABASE_UNAVAILABLE"
