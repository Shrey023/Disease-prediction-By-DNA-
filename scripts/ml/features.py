from __future__ import annotations

import re
from typing import Any

from scripts.vcf_parser import ParsedVariant


CATEGORICAL_FEATURES = (
    "variant_type",
    "consequence",
    "impact",
    "amino_acid_change",
)
NUMERIC_FEATURES = ("gnomad_af",)
FEATURE_NAMES = (*CATEGORICAL_FEATURES, *NUMERIC_FEATURES)
FEATURE_GROUPS = {
    "variant_type": ("variant_type",),
    "consequence": ("consequence", "impact"),
    "population_frequency": ("gnomad_af",),
    "amino_acid_change": ("amino_acid_change",),
}


def variant_type(ref: str, alt: str) -> str:
    if not ref or not alt or any(base not in "ACGTN" for base in (ref + alt).upper()):
        return "unsupported"
    if len(ref) == len(alt) == 1:
        return "snv"
    if len(ref) == len(alt):
        return "mnv"
    if len(ref) > len(alt):
        return "deletion"
    return "insertion"


def consequence_fields(metadata: tuple[str, ...]) -> list[str] | None:
    for line in metadata:
        if not line.startswith("##INFO=<ID=CSQ,"):
            continue
        match = re.search(r"Format: ([^\"<>]+)", line)
        if match:
            return match.group(1).split("|")
    return None


def has_supported_vep_release(metadata: tuple[str, ...]) -> bool:
    return any(
        re.search(r"ensembl-vep/116(?:[.\s\"]|$)", line, re.IGNORECASE)
        for line in metadata
    )


def _csq_values(variant: ParsedVariant, fields: list[str] | None) -> list[dict[str, str]]:
    if not fields:
        return []
    raw = variant.info.get("CSQ")
    if raw is None or isinstance(raw, bool):
        return []
    values = raw if isinstance(raw, list) else [raw]
    results: list[dict[str, str]] = []
    for item in values:
        for annotation in str(item).split(","):
            parts = annotation.split("|")
            results.append(
                {
                    field: parts[index] if index < len(parts) else ""
                    for index, field in enumerate(fields)
                }
            )
    return results


def extract_vep_features(
    variant: ParsedVariant,
    fields: list[str] | None,
    *,
    gene_panel: set[str],
    allele_frequency: float | None,
) -> tuple[dict[str, Any] | None, str | None]:
    annotations = _csq_values(variant, fields)
    if not annotations:
        return None, "VEP consequence annotation is unavailable."

    symbol_field = "SYMBOL" if fields and "SYMBOL" in fields else "Gene"
    panel_annotations = [
        annotation
        for annotation in annotations
        if annotation.get(symbol_field, "").upper() in gene_panel
    ]
    genes = {annotation[symbol_field].upper() for annotation in panel_annotations}
    if len(genes) != 1:
        return None, "A single approved-panel gene could not be determined."

    allele_field = "Allele"
    if fields and allele_field in fields:
        exact_allele = [
            annotation
            for annotation in panel_annotations
            if annotation.get(allele_field, "").upper() == variant.alt.upper()
        ]
        if exact_allele:
            panel_annotations = exact_allele
        elif variant.alt_count > 1:
            return None, "VEP annotations could not be matched unambiguously to this ALT allele."

    canonical = [annotation for annotation in panel_annotations if annotation.get("CANONICAL") == "YES"]
    selected = sorted(canonical or panel_annotations, key=lambda item: tuple(item.values()))[0]
    consequence = selected.get("Consequence", "")
    impact = selected.get("IMPACT", "")
    if not consequence or not impact:
        return None, "VEP consequence or impact is missing."

    amino_acids = selected.get("Amino_acids", "")
    amino_acid_change = amino_acids if amino_acids and amino_acids != "-" else None
    return (
        {
            "variant_type": variant_type(variant.ref, variant.alt),
            "consequence": consequence,
            "impact": impact,
            "amino_acid_change": amino_acid_change,
            "gnomad_af": allele_frequency,
        },
        None,
    )
