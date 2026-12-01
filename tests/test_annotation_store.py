import json
import os
from pathlib import Path
import subprocess
import sys

from pyfaidx import Fasta

from scripts.annotation_store import (
    MLAnnotationLookup,
    build_annotation_database,
    read_annotation_database,
)
from scripts.vcf_annotation_analyzer import analyze_vcf


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_builds_fixture_parquet_and_returns_traceable_annotation(tmp_path: Path) -> None:
    panel = _write(tmp_path / "panel.txt", "BRCA1\n")
    reference_path = _write(tmp_path / "reference.fa", ">chr1\nACGTACGT\n")
    indexed_reference = Fasta(str(reference_path))
    indexed_reference.close()

    clinvar = _write(
        tmp_path / "clinvar.vcf",
        "\n".join(
            [
                "##fileformat=VCFv4.2",
                "##INFO=<ID=GENEINFO,Number=1,Type=String,Description=\"Gene information\">",
                "##INFO=<ID=ALLELEID,Number=A,Type=Integer,Description=\"ClinVar allele ID\">",
                "##INFO=<ID=CLNSIG,Number=A,Type=String,Description=\"Clinical significance\">",
                "##INFO=<ID=CLNREVSTAT,Number=A,Type=String,Description=\"Review status\">",
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
                "1\t2\t.\tC\tT\t.\tPASS\tGENEINFO=BRCA1:672;ALLELEID=1234;"
                "CLNSIG=Conflicting_interpretations_of_pathogenicity;"
                "CLNREVSTAT=criteria_provided,_multiple_submitters",
                "1\t4\t.\tT\tA\t.\tPASS\tGENEINFO=OTHER:999;ALLELEID=5678;"
                "CLNSIG=Benign;CLNREVSTAT=criteria_provided,_single_submitter",
            ]
        )
        + "\n",
    )
    gnomad = _write(
        tmp_path / "gnomad.vcf",
        "\n".join(
            [
                "##fileformat=VCFv4.2",
                "##INFO=<ID=GENEINFO,Number=1,Type=String,Description=\"Gene information\">",
                "##INFO=<ID=AF,Number=A,Type=Float,Description=\"Global allele frequency\">",
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
                "chr1\t2\t.\tC\tT\t.\tPASS\tGENEINFO=BRCA1:672;AF=0.0001",
                "1\t3\t.\tG\tA\t.\tPASS\tGENEINFO=BRCA1:672;AF=0.2",
            ]
        )
        + "\n",
    )
    database_path = tmp_path / "annotations.parquet"
    manifest = build_annotation_database(
        build="GRCh38",
        clinvar_vcf=clinvar,
        gnomad_vcf=gnomad,
        reference_fasta=reference_path,
        output_path=database_path,
        clinvar_source_url="https://example.test/clinvar-fixture.vcf",
        gnomad_source_url="https://example.test/gnomad-fixture.vcf",
        clinvar_download_date="2026-12-01",
        gnomad_download_date="2026-12-01",
        reference_download_date="2026-12-01",
        gene_panel_path=panel,
    )

    assert manifest["record_count"] == 1
    assert manifest["gene_panel"] == ["BRCA1"]
    assert manifest["ml_lookup_database"]["clinvar_record_count"] == 2
    assert manifest["ml_lookup_database"]["gnomad_record_count"] == 2
    assert manifest["inputs"][0]["sha256"]
    assert json.loads(database_path.with_suffix(".parquet.manifest.json").read_text()) == manifest
    annotations = read_annotation_database(database_path, "GRCh38")
    row = annotations[("GRCh38", "1", 2, "C", "T")][0]
    assert row["clinical_significance_reported"] == "Conflicting_interpretations_of_pathogenicity"
    assert row["conflicting"] is True
    assert row["gnomad_allele_frequency"] == 0.0001
    lookup_path = database_path.with_suffix(".parquet.ml.sqlite")
    lookup = MLAnnotationLookup(lookup_path, "GRCh38")
    assert lookup.clinvar_for("chr1", 4, "T", "A")[0]["clinical_significance_reported"] == "Benign"
    assert lookup.gnomad_for("1", 3, "G", "A")["gnomad_allele_frequency"] == 0.2
    lookup.close()

    input_vcf = _write(
        tmp_path / "matched-input.vcf",
        "\n".join(
            [
                "##fileformat=VCFv4.2",
                "##reference=GRCh38",
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tSAMPLE",
                "chr1\t2\t.\tC\tT\t.\tPASS\t.\tGT\t0|1",
            ]
        )
        + "\n",
    )
    response = analyze_vcf(input_vcf, "GRCh38", database_path, reference_path)
    evidence = response["variants"][0]["evidence"]
    assert response["variants"][0]["match_status"] == "matched"
    assert evidence["clinvar"][0]["clinical_significance_reported"] == (
        "Conflicting_interpretations_of_pathogenicity"
    )
    assert evidence["clinvar"][0]["conflicting"] is True
    assert evidence["gnomad"]["allele_frequency"] == 0.0001
    assert response["variants"][0]["genotypes"][0]["phased"] is True
    assert response["variants"][0]["ml_assessment"] is None

    outside_panel_vcf = _write(
        tmp_path / "outside-panel-clinvar.vcf",
        "\n".join(
            [
                "##fileformat=VCFv4.2",
                "##reference=GRCh38",
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
                "1\t4\t.\tT\tA\t.\tPASS\t.",
            ]
        )
        + "\n",
    )
    outside_panel_response = analyze_vcf(
        outside_panel_vcf,
        "GRCh38",
        database_path,
        reference_path,
    )
    assert outside_panel_response["variants"][0]["match_status"] == "matched"
    assert (
        outside_panel_response["variants"][0]["evidence"]["clinvar"][0][
            "clinical_significance_reported"
        ]
        == "Benign"
    )

    environment = os.environ.copy()
    environment["ANNOTATION_DB_GRCh38"] = str(database_path)
    environment["GRCh38_REFERENCE_FASTA"] = str(reference_path)
    analyzer_script = Path(__file__).resolve().parents[1] / "scripts" / "vcf_annotation_analyzer.py"
    cli_result = subprocess.run(
        [sys.executable, str(analyzer_script), str(input_vcf), "GRCh38"],
        capture_output=True,
        check=True,
        cwd=Path(__file__).resolve().parents[1],
        env=environment,
        text=True,
    )
    cli_response = json.loads(cli_result.stdout)
    assert cli_response == response
    assert cli_result.stderr == ""


def test_analysis_marks_unknown_variants_unmatched_without_benign_claim(tmp_path: Path) -> None:
    reference_path = tmp_path / "reference.fa"
    reference_path.write_text(">chr1\nACGTACGT\n", encoding="utf-8")
    indexed_reference = Fasta(str(reference_path))
    indexed_reference.close()

    clinvar = _write(
        tmp_path / "clinvar.vcf",
        "\n".join(
            [
                "##fileformat=VCFv4.2",
                "##INFO=<ID=GENEINFO,Number=1,Type=String,Description=\"Gene information\">",
                "##INFO=<ID=ALLELEID,Number=A,Type=Integer,Description=\"ClinVar allele ID\">",
                "##INFO=<ID=CLNSIG,Number=A,Type=String,Description=\"Clinical significance\">",
                "##INFO=<ID=CLNREVSTAT,Number=A,Type=String,Description=\"Review status\">",
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
                "1\t2\t.\tC\tT\t.\tPASS\tGENEINFO=BRCA1:672;ALLELEID=1234;CLNSIG=Pathogenic;"
                "CLNREVSTAT=criteria_provided",
            ]
        )
        + "\n",
    )
    gnomad = _write(
        tmp_path / "gnomad.vcf",
        "\n".join(
            [
                "##fileformat=VCFv4.2",
                "##INFO=<ID=GENEINFO,Number=1,Type=String,Description=\"Gene information\">",
                "##INFO=<ID=AF,Number=A,Type=Float,Description=\"Global allele frequency\">",
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
                "1\t2\t.\tC\tT\t.\tPASS\tGENEINFO=BRCA1:672;AF=0.0001",
            ]
        )
        + "\n",
    )
    database_path = tmp_path / "annotations.parquet"
    build_annotation_database(
        build="GRCh38",
        clinvar_vcf=clinvar,
        gnomad_vcf=gnomad,
        reference_fasta=reference_path,
        output_path=database_path,
        clinvar_source_url="https://example.test/clinvar-fixture.vcf",
        gnomad_source_url="https://example.test/gnomad-fixture.vcf",
        clinvar_download_date="2026-12-01",
        gnomad_download_date="2026-12-01",
        reference_download_date="2026-12-01",
        gene_panel_path=_write(tmp_path / "panel.txt", "BRCA1\n"),
    )

    vcf_path = _write(
        tmp_path / "input.vcf",
        "\n".join(
            [
                "##fileformat=VCFv4.2",
                "##reference=GRCh38",
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
                "1\t3\t.\tG\tA\t.\tPASS\t.",
            ]
        )
        + "\n",
    )
    response = analyze_vcf(vcf_path, "GRCh38", database_path, reference_path)

    assert response["total_variants_analyzed"] == 1
    assert response["variants"][0]["match_status"] == "not_in_local_annotation_set"
    assert response["variants"][0]["evidence"] is None
    assert response["variants"][0]["ml_assessment"]["status"] == "not_scored"
    assert "benign" not in response["analysis_summary"].lower()
