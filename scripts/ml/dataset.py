from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.annotation_store import MLAnnotationLookup, _load_panel
from scripts.ml.features import (
    FEATURE_NAMES,
    consequence_fields,
    extract_vep_features,
    has_supported_vep_release,
)
from scripts.variant_normalization import ReferenceGenome, normalize_variant
from scripts.vcf_parser import ParsedVariant, VCFReader


POSITIVE_LABELS = {"pathogenic", "likely pathogenic"}
NEGATIVE_LABELS = {"benign", "likely benign"}
LABEL_POLICY = {
    "positive": ["Pathogenic", "Likely_pathogenic"],
    "negative": ["Benign", "Likely_benign"],
    "minimum_review_stars": 1,
    "excluded": [
        "VUS",
        "conflicting or discordant source records",
        "risk-factor, drug-response, protective, association, and other labels",
        "unreviewed or zero-star records",
        "unsupported non-small variants",
        "variants without exactly one approved-panel gene",
    ],
}


@dataclass(frozen=True)
class TrainingExample:
    key: tuple[str, int, str, str]
    gene: str
    label: int
    features: dict[str, Any]
    clinical_significance_reported: str | None = None
    review_status: str | None = None


@dataclass(frozen=True)
class UncertainProbeRecord:
    key: tuple[str, int, str, str]
    gene: str
    clinical_significance_reported: str | None
    review_status: str | None
    reason: str


def _classify_label(value: str | None) -> tuple[int | None, str]:
    if not value:
        return None, "missing_or_unrecognized"
    labels = {
        token.strip().lower().replace("_", " ")
        for token in re.split(r"[,|;/]+", value)
        if token.strip()
    }
    if not labels:
        return None, "missing_or_unrecognized"
    if any("conflict" in label for label in labels):
        return None, "conflicting_interpretation"
    if labels & {"uncertain significance", "uncertain", "vus"}:
        return None, "vus_or_uncertain"
    if labels <= POSITIVE_LABELS:
        return 1, "binary"
    if labels <= NEGATIVE_LABELS:
        return 0, "binary"
    if labels & {
        "risk factor",
        "drug response",
        "protective",
        "association",
        "other",
        "not provided",
    }:
        return None, "risk_factor_or_other"
    return None, "mixed_or_unrecognized"


def _review_stars(value: str | None) -> int:
    if not value:
        return 0
    normalized = re.sub(r"[\s,]+", "_", value.strip().lower())
    if "practice_guideline" in normalized:
        return 4
    if "reviewed_by_expert_panel" in normalized:
        return 3
    if "multiple_submitters" in normalized and "no_conflicts" in normalized:
        return 2
    if "criteria_provided" in normalized and "single_submitter" in normalized:
        return 1
    return 0


def _gene_symbols(variant: ParsedVariant, csq_format: list[str] | None, panel: set[str]) -> set[str]:
    symbols: set[str] = set()
    if csq_format and "SYMBOL" in csq_format:
        index = csq_format.index("SYMBOL")
        raw = variant.info.get("CSQ")
        values = raw if isinstance(raw, list) else [raw]
        for item in values:
            if not isinstance(item, str):
                continue
            for annotation in item.split(","):
                fields = annotation.split("|")
                if index < len(fields) and fields[index].upper() in panel:
                    symbols.add(fields[index].upper())
    if symbols:
        return symbols
    geneinfo = variant.info_for_alt("GENEINFO")
    if isinstance(geneinfo, str):
        for item in re.split(r"[|,]", geneinfo):
            symbol = item.split(":", 1)[0].strip().upper()
            if symbol in panel:
                symbols.add(symbol)
    return symbols


def load_training_examples(
    annotated_clinvar_vcf: str | Path,
    lookup_database: str | Path,
    reference_fasta: str | Path,
    *,
    gene_panel_path: str | Path | None = None,
    build: str = "GRCh38",
) -> tuple[list[TrainingExample], dict[str, int], list[UncertainProbeRecord]]:
    if build != "GRCh38":
        raise ValueError("The approved Phase 3 model is GRCh38-only.")
    panel = _load_panel(Path(gene_panel_path) if gene_panel_path else None)
    counts: Counter[str] = Counter()
    grouped: dict[tuple[str, int, str, str], list[TrainingExample]] = defaultdict(list)
    uncertain_keys: set[tuple[str, int, str, str]] = set()
    uncertain_probe: list[UncertainProbeRecord] = []
    reference = ReferenceGenome(reference_fasta)
    lookup = MLAnnotationLookup(lookup_database, build)
    try:
        with Path(annotated_clinvar_vcf).open("rt", encoding="utf-8", newline="") as source:
            reader = VCFReader(source, selected_build=build)
            csq_format = consequence_fields(reader.header.metadata)
            if not csq_format:
                raise ValueError(
                    "Training VCF must contain VEP CSQ annotations from the pinned offline cache."
                )
            if not has_supported_vep_release(reader.header.metadata):
                raise ValueError("Training VCF must be annotated with the pinned Ensembl VEP release 116.")
            for variant in reader:
                counts["split_records"] += 1
                genes = _gene_symbols(variant, csq_format, panel)
                if len(genes) != 1:
                    counts["records_rejected_panel_gene_assignment"] += 1
                    continue
                counts["approved_panel_single_gene"] += 1
                if variant.alt.startswith("<") or "[" in variant.alt or "]" in variant.alt or variant.alt == "*":
                    counts["records_rejected_unsupported_allele"] += 1
                    continue
                counts["sequence_resolved_small_variants"] += 1
                position, ref, alt = normalize_variant(
                    variant.chromosome,
                    variant.position,
                    variant.ref,
                    variant.alt,
                    reference.fetch,
                )
                key = (variant.chromosome, position, ref, alt)
                label, label_reason = _classify_label(_info_text(variant, "CLNSIG"))
                if label_reason in {"conflicting_interpretation", "vus_or_uncertain"}:
                    uncertain_keys.add(key)
                    counts[f"{label_reason}_label_excluded"] += 1
                    uncertain_probe.append(
                        UncertainProbeRecord(
                            key=key,
                            gene=next(iter(genes)),
                            clinical_significance_reported=_info_text(variant, "CLNSIG"),
                            review_status=_info_text(variant, "CLNREVSTAT"),
                            reason=label_reason,
                        )
                    )
                    continue
                if _review_stars(_info_text(variant, "CLNREVSTAT")) < 1:
                    counts["records_rejected_below_one_review_star"] += 1
                    continue
                counts["at_least_one_review_star"] += 1
                if label is None:
                    counts[f"{label_reason}_label_excluded"] += 1
                    continue
                counts["unambiguous_binary_labels"] += 1
                af_row = lookup.gnomad_for(variant.chromosome, position, ref, alt)
                af = af_row["gnomad_allele_frequency"] if af_row else None
                features, reason = extract_vep_features(
                    variant,
                    csq_format,
                    gene_panel=panel,
                    allele_frequency=af,
                )
                if features is None:
                    if reason == "VEP consequence annotation is unavailable.":
                        counts["missing_vep_consequence"] += 1
                    counts["records_rejected_missing_usable_features"] += 1
                    continue
                counts["usable_feature_rows_before_deduplication"] += 1
                grouped[key].append(
                    TrainingExample(
                        key=key,
                        gene=next(iter(genes)),
                        label=label,
                        features=features,
                        clinical_significance_reported=_info_text(variant, "CLNSIG"),
                        review_status=_info_text(variant, "CLNREVSTAT"),
                    )
                )
    finally:
        lookup.close()
        reference.close()

    examples: list[TrainingExample] = []
    for key, records in grouped.items():
        if key in uncertain_keys:
            counts["variants_with_uncertain_clinvar_records_excluded"] += 1
            uncertain_probe.append(
                UncertainProbeRecord(
                    key=key,
                    gene=records[0].gene,
                    clinical_significance_reported=";".join(
                        sorted(
                            {
                                record.clinical_significance_reported or ""
                                for record in records
                            }
                        )
                    ),
                    review_status=";".join(
                        sorted({record.review_status or "" for record in records})
                    ),
                    reason="coexisting_vus_or_conflicting_record",
                )
            )
            continue
        labels = {record.label for record in records}
        if len(labels) != 1:
            counts["discordant_duplicate_variants_excluded"] += 1
            uncertain_probe.append(
                UncertainProbeRecord(
                    key=key,
                    gene=records[0].gene,
                    clinical_significance_reported=";".join(
                        sorted(
                            {
                                record.clinical_significance_reported or ""
                                for record in records
                            }
                        )
                    ),
                    review_status=";".join(
                        sorted({record.review_status or "" for record in records})
                    ),
                    reason="discordant_binary_records",
                )
            )
            continue
        unique_genes = {record.gene for record in records}
        if len(unique_genes) != 1:
            counts["multi_gene_duplicates_excluded"] += 1
            continue
        examples.append(sorted(records, key=lambda record: record.gene)[0])
    counts["deduplicated_unambiguous_variants"] = len(examples)
    counts["records_after_deduplication"] = len(examples)
    counts["positive_rows"] = sum(example.label == 1 for example in examples)
    counts["negative_rows"] = sum(example.label == 0 for example in examples)
    unique_probe = {
        (
            record.key,
            record.clinical_significance_reported,
            record.review_status,
            record.reason,
        ): record
        for record in uncertain_probe
    }
    uncertain_probe = list(unique_probe.values())
    counts["uncertain_probe_records"] = len(uncertain_probe)
    if not examples:
        raise ValueError("No rows remain after the approved ClinVar label and feature filters.")
    if set(examples[0].features) != set(FEATURE_NAMES):
        raise AssertionError("Training feature shape does not match the declared feature schema.")
    return examples, dict(sorted(counts.items())), uncertain_probe


def _info_text(variant: ParsedVariant, key: str) -> str | None:
    value = variant.info_for_alt(key)
    if value is None or isinstance(value, bool):
        return None
    return value
