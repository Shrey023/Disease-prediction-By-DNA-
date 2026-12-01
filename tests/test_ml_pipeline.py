from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from scripts.ml.dataset import (
    TrainingExample,
    UncertainProbeRecord,
    _classify_label,
    load_training_examples,
    _review_stars,
)
from scripts.ml.predict import score_features
from scripts.ml.train import _gene_splits, train_pipeline
from scripts.annotation_store import build_annotation_database


def _examples() -> list[TrainingExample]:
    examples = []
    for gene_number in range(20):
        gene = f"GENE{gene_number}"
        examples.extend(
            [
                TrainingExample(
                    key=(str(gene_number + 1), 10, "A", "G"),
                    gene=gene,
                    label=0,
                    features={
                        "variant_type": "snv",
                        "consequence": "synonymous_variant",
                        "impact": "LOW",
                        "amino_acid_change": None,
                        "gnomad_af": 0.1,
                    },
                ),
                TrainingExample(
                    key=(str(gene_number + 1), 20, "C", "T"),
                    gene=gene,
                    label=1,
                    features={
                        "variant_type": "snv",
                        "consequence": "missense_variant",
                        "impact": "MODERATE",
                        "amino_acid_change": "R/H",
                        "gnomad_af": 0.00001,
                    },
                ),
            ]
        )
    return examples


def test_label_policy_only_accepts_unambiguous_binary_classes() -> None:
    assert _classify_label("Pathogenic") == (1, "binary")
    assert _classify_label("Likely_benign") == (0, "binary")
    assert _classify_label("Conflicting_interpretations_of_pathogenicity")[1] == (
        "conflicting_interpretation"
    )
    assert _classify_label("Uncertain_significance")[1] == "vus_or_uncertain"
    assert _classify_label("risk_factor")[1] == "risk_factor_or_other"
    assert _review_stars("criteria_provided,_single_submitter") == 1
    assert _review_stars("criteria_provided,_multiple_submitters,_no_conflicts") == 2
    assert _review_stars("no_assertion_criteria_provided") == 0


def test_vus_records_are_kept_separate_from_binary_training_rows(tmp_path: Path) -> None:
    panel = tmp_path / "panel.txt"
    panel.write_text("BRCA1\n", encoding="utf-8")
    reference = tmp_path / "reference.fa"
    reference.write_text(">1\nACGTACGT\n", encoding="utf-8")
    clinvar = tmp_path / "clinvar.vcf"
    clinvar.write_text(
        "\n".join(
            [
                "##fileformat=VCFv4.2",
                "##INFO=<ID=GENEINFO,Number=1,Type=String,Description=\"Gene\">",
                "##INFO=<ID=CLNSIG,Number=A,Type=String,Description=\"Significance\">",
                "##INFO=<ID=CLNREVSTAT,Number=1,Type=String,Description=\"Review status\">",
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
                "1\t2\t.\tC\tT\t.\tPASS\tGENEINFO=BRCA1:672;CLNSIG=Pathogenic;"
                "CLNREVSTAT=criteria_provided,_single_submitter",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    gnomad = tmp_path / "gnomad.vcf"
    gnomad.write_text(
        "\n".join(
            [
                "##fileformat=VCFv4.2",
                "##INFO=<ID=GENEINFO,Number=1,Type=String,Description=\"Gene\">",
                "##INFO=<ID=AF,Number=A,Type=Float,Description=\"Frequency\">",
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    database = tmp_path / "annotations.parquet"
    build_annotation_database(
        build="GRCh38",
        clinvar_vcf=clinvar,
        gnomad_vcf=gnomad,
        reference_fasta=reference,
        output_path=database,
        clinvar_source_url="https://example.test/clinvar.vcf",
        gnomad_source_url="https://example.test/gnomad.vcf",
        clinvar_download_date="2026-12-01",
        gnomad_download_date="2026-12-01",
        reference_download_date="2026-12-01",
        gene_panel_path=panel,
    )
    annotated = tmp_path / "clinvar-vep.vcf"
    annotated.write_text(
        "\n".join(
            [
                "##fileformat=VCFv4.2",
                "##ensembl-vep=ensembl-vep/116",
                "##INFO=<ID=CSQ,Number=.,Type=String,Description=\"Format: "
                "Allele|Consequence|IMPACT|SYMBOL|Gene|Amino_acids|CANONICAL\">",
                "##INFO=<ID=CLNSIG,Number=A,Type=String,Description=\"Significance\">",
                "##INFO=<ID=CLNREVSTAT,Number=1,Type=String,Description=\"Review status\">",
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
                "1\t2\t.\tC\tT\t.\tPASS\tCLNSIG=Pathogenic;"
                "CLNREVSTAT=criteria_provided,_single_submitter;"
                "CSQ=T|missense_variant|MODERATE|BRCA1|672|R/H|YES",
                "1\t3\t.\tG\tA\t.\tPASS\tCLNSIG=Benign;"
                "CLNREVSTAT=criteria_provided,_single_submitter;"
                "CSQ=A|synonymous_variant|LOW|BRCA1|672|R/R|YES",
                "1\t4\t.\tT\tC\t.\tPASS\tCLNSIG=Uncertain_significance;"
                "CLNREVSTAT=criteria_provided,_single_submitter;"
                "CSQ=C|missense_variant|MODERATE|BRCA1|672|R/H|YES",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    examples, counts, uncertain_probe = load_training_examples(
        annotated,
        database.with_suffix(".parquet.ml.sqlite"),
        reference,
        gene_panel_path=panel,
    )

    assert len(examples) == 2
    assert counts["uncertain_probe_records"] == 1
    assert uncertain_probe[0].reason == "vus_or_uncertain"
    assert uncertain_probe[0].clinical_significance_reported == "Uncertain_significance"


def test_gene_splits_keep_groups_disjoint_and_report_class_balance() -> None:
    examples = _examples()
    labels = np.asarray([example.label for example in examples], dtype=int)
    training, calibration, test, cv_splits, report = _gene_splits(examples, labels, seed=42)
    genes = [example.gene for example in examples]
    training_genes = {genes[index] for index in training}
    calibration_genes = {genes[index] for index in calibration}
    test_genes = {genes[index] for index in test}
    assert not training_genes & calibration_genes
    assert not training_genes & test_genes
    assert not calibration_genes & test_genes
    assert len(cv_splits) == 4
    assert report["test"]["class_balance"]["benign_or_likely_benign"] > 0
    assert report["test"]["class_balance"]["pathogenic_or_likely_pathogenic"] > 0


def test_tiny_fixture_trains_evaluates_and_produces_a_local_score(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"source": "synthetic test fixture"}), encoding="utf-8")
    model_dir = tmp_path / "model"
    report = train_pipeline(
        _examples(),
        data_manifest=manifest_path,
        output_dir=model_dir,
        uncertain_probe_records=[
            UncertainProbeRecord(
                key=("1", 30, "G", "A"),
                gene="GENE0",
                clinical_significance_reported="Uncertain_significance",
                review_status="criteria_provided,_single_submitter",
                reason="vus_or_uncertain",
            )
        ],
        bootstrap_replicates=10,
    )

    assert report["selected_model"] in {
        "allele_frequency_only",
        "logistic_regression",
        "random_forest",
        "lightgbm",
    }
    assert report["partitions"]["test"]["rows"] > 0
    assert "ablation_by_removed_feature_group" in report
    assert (model_dir / "model.joblib").is_file()
    model_manifest = json.loads(
        (model_dir / "model.manifest.json").read_text(encoding="utf-8")
    )
    assert model_manifest["reference_build"] == "GRCh38"
    assert model_manifest["vep_release"] == 116
    uncertain_probe = json.loads((model_dir / "uncertain_probe.json").read_text(encoding="utf-8"))
    assert uncertain_probe["record_count"] == 1
    assert uncertain_probe["records"][0]["clinical_significance_reported"] == (
        "Uncertain_significance"
    )
    assert report["uncertain_probe_record_count"] == 1
    assessment = score_features(
        model_dir,
        {
            "variant_type": "snv",
            "consequence": "missense_variant",
            "impact": "MODERATE",
            "amino_acid_change": "R/H",
            "gnomad_af": 0.00001,
        },
    )
    assert assessment["status"] == "scored"
    assert 0 <= assessment["pathogenic_probability"] <= 1
    assert assessment["feature_contributions"]
