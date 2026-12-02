import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import ValidationError

from scripts.analysis_contract import validate_analysis_response
from scripts.annotation_store import (
    MLAnnotationLookup,
    AnnotationBuildError,
    _load_panel,
    read_annotation_database,
    read_annotation_database_metadata,
)
from scripts.ml.features import (
    consequence_fields,
    extract_vep_features,
    has_supported_vep_release,
)
from scripts.ml.predict import ResearchModel, not_scored
from scripts.ml.vep import VEPConfigurationError, annotate_vcf
from scripts.variant_normalization import (
    ReferenceAlleleMismatch,
    ReferenceDataError,
    ReferenceGenome,
    normalize_variant,
)
from scripts.vcf_parser import VCFParseError, VCFReader


ERROR_MESSAGES = {
    "INVALID_GENOME_BUILD": "Select GRCh37 or GRCh38.",
    "ANNOTATION_DATABASE_UNAVAILABLE": (
        "The local annotation database is unavailable. Follow the documented data-build steps."
    ),
    "REFERENCE_DATA_MISSING": (
        "The selected reference FASTA or its index is unavailable. Configure the local reference data."
    ),
    "REFERENCE_ALLELE_MISMATCH": (
        "A VCF REF allele does not match the selected reference assembly. Verify the genome build."
    ),
    "MALFORMED_VCF": "The input VCF is malformed.",
    "PYTHON_FAILED": "The annotation analysis could not be completed.",
}


def _error(code: str, message: str | None = None) -> dict[str, str]:
    return {"error_code": code, "message": message or ERROR_MESSAGES[code]}


def _genotype_payload(genotype) -> dict:
    return {
        "sample_id": genotype.sample_id,
        "raw_gt": genotype.raw_gt,
        "allele_indices": list(genotype.allele_indices),
        "phased": genotype.phased,
        "alt_dosage": genotype.alt_dosage,
    }


def _annotation_evidence(
    rows: list[dict],
    external_gnomad: dict | None = None,
    *,
    synthetic_sample: bool = False,
) -> dict:
    if synthetic_sample:
        return {
            "dataset_kind": "synthetic_sample",
            "records": [
                {
                    "source_name": row["source_name"],
                    "record_id": row["record_id"],
                    "database_version": row["database_version"],
                    "clinical_significance_reported": row["clinical_significance_reported"],
                    "review_status": row["review_status"],
                    "explanation": row["explanation"],
                }
                for row in rows
            ],
        }

    clinvar_evidence = [
        {
            "source_name": row.get("source_name") or "ClinVar",
            "record_id": row.get("record_id") or row["clinvar_record_id"],
            "database_version": row.get("database_version") or row["clinvar_version"],
            "clinical_significance_reported": row["clinical_significance_reported"],
            "review_status": row["review_status"],
            "explanation": row["explanation"],
            "conflicting": row["conflicting"],
        }
        for row in rows
    ]
    gnomad_row = external_gnomad or next(
        (row for row in rows if row.get("gnomad_record_id") is not None),
        None,
    )
    gnomad_evidence = None
    if gnomad_row is not None:
        gnomad_evidence = {
            "source_name": "gnomAD",
            "record_id": gnomad_row["gnomad_record_id"],
            "database_version": gnomad_row["gnomad_version"],
            "allele_frequency": gnomad_row["gnomad_allele_frequency"],
            "explanation": (
                "Global gnomAD exome allele frequency as reported by the selected database snapshot; "
                "frequency alone does not classify a variant."
            ),
        }
    return {
        "dataset_kind": "configured_annotations",
        "clinvar": clinvar_evidence,
        "gnomad": gnomad_evidence,
    }


def analyze_vcf(
    input_path: str | Path,
    build: str,
    annotation_path: str | Path,
    reference_path: str | Path | None,
    *,
    progress_callback: Callable[[str, int], None] | None = None,
    cancellation_check: Callable[[], None] | None = None,
    synthetic_sample: bool = False,
) -> dict:
    if cancellation_check is not None:
        cancellation_check()

    def report_diagnostic(message: str) -> None:
        if progress_callback is None:
            print(message, file=sys.stderr)

    def report_progress(stage: str, processed: int) -> None:
        if cancellation_check is not None:
            cancellation_check()
        if progress_callback is not None:
            progress_callback(stage, processed)

    if build not in {"GRCh37", "GRCh38"}:
        return _error("INVALID_GENOME_BUILD")

    try:
        annotations = read_annotation_database(annotation_path, build)
        dataset_metadata = read_annotation_database_metadata(annotation_path)
    except (FileNotFoundError, OSError, AnnotationBuildError, ValueError) as error:
        report_diagnostic(f"Annotation database unavailable: {error}")
        return _error("ANNOTATION_DATABASE_UNAVAILABLE")
    is_synthetic_database = dataset_metadata["dataset_kind"] == "synthetic_sample"
    if synthetic_sample != is_synthetic_database:
        report_diagnostic("Selected annotation mode does not match the database data kind.")
        return _error("ANNOTATION_DATABASE_UNAVAILABLE")

    lookup: MLAnnotationLookup | None = None
    if not synthetic_sample:
        lookup_path = Path(
            os.environ.get(
                f"ML_LOOKUP_DB_{build}",
                str(annotation_path) + ".ml.sqlite",
            )
        )
        if not lookup_path.is_file():
            report_diagnostic(
                "Full-snapshot ClinVar lookup is missing; rebuild the selected annotation database."
            )
            return _error("ANNOTATION_DATABASE_UNAVAILABLE")
        try:
            lookup = MLAnnotationLookup(lookup_path, build)
        except (OSError, AnnotationBuildError, ValueError) as error:
            report_diagnostic(f"ML annotation lookup unavailable: {error}")
            return _error("ANNOTATION_DATABASE_UNAVAILABLE")

    if reference_path is None:
        if lookup is not None:
            lookup.close()
        return _error("REFERENCE_DATA_MISSING")
    try:
        reference = ReferenceGenome(reference_path)
    except (ReferenceDataError, OSError, ValueError) as error:
        if lookup is not None:
            lookup.close()
        report_diagnostic(f"Reference data unavailable: {error}")
        return _error("REFERENCE_DATA_MISSING")

    variants: list[dict] = []
    warnings: list[str] = []
    if synthetic_sample:
        warnings.append(
            "Synthetic sample coordinates are artificial and do not represent real GRCh38 loci."
        )
    model_directory = Path(
        os.environ.get(
            f"ML_MODEL_{build}",
            Path(__file__).resolve().parents[1] / "data" / "models" / build,
        )
    )
    model_available = (
        build == "GRCh38"
        and (model_directory / "model.joblib").is_file()
        and (model_directory / "model.manifest.json").is_file()
    )
    research_model = ResearchModel(model_directory) if model_available else None
    analysis_input = Path(input_path)
    annotated_temporary_directory: tempfile.TemporaryDirectory[str] | None = None
    try:
        if model_available:
            with Path(input_path).open("rt", encoding="utf-8", newline="") as source:
                initial_reader = VCFReader(source, selected_build=build)
                has_vep = (
                    consequence_fields(initial_reader.header.metadata) is not None
                    and has_supported_vep_release(initial_reader.header.metadata)
                )
            if not has_vep:
                annotated_temporary_directory = tempfile.TemporaryDirectory(prefix="genomeai-vep-")
                output_path = Path(annotated_temporary_directory.name) / "annotated.vcf"
                try:
                    report_progress("annotating", 0)
                    analysis_input = annotate_vcf(
                        input_path,
                        output_path,
                        build,
                        cancellation_check=cancellation_check,
                    )
                except VEPConfigurationError as error:
                    warnings.append(
                        f"Local VEP annotation was unavailable; no research model score will be produced. {error}"
                    )

        with analysis_input.open("rt", encoding="utf-8", newline="") as source:
            if progress_callback is not None:
                progress_callback("parsing", 0)
            reader = VCFReader(source, selected_build=build)
            csq_format = consequence_fields(reader.header.metadata)
            vep_is_supported = has_supported_vep_release(reader.header.metadata)
            warnings.extend(reader.header.warnings)
            panel = _load_panel(None)
            processed_variants = 0
            for variant in reader:
                if cancellation_check is not None:
                    cancellation_check()
                if progress_callback is not None:
                    progress_callback("parsing", processed_variants)
                    progress_callback("normalizing", processed_variants)
                position, ref, alt = normalize_variant(
                    variant.chromosome,
                    variant.position,
                    variant.ref,
                    variant.alt,
                    reference.fetch,
                )

                if alt.startswith("<") or "[" in alt or "]" in alt or alt == "*":
                    warning = (
                        f"Variant {variant.chromosome}:{variant.position}:{variant.ref}:{variant.alt} "
                        "is not a sequence-resolved small variant and was not normalized."
                    )
                    if warning not in warnings:
                        warnings.append(warning)

                key = (build, variant.chromosome, position, ref, alt)
                if progress_callback is not None:
                    progress_callback("annotating", processed_variants)
                full_clinvar_rows = (
                    lookup.clinvar_for(variant.chromosome, position, ref, alt)
                    if lookup is not None
                    else []
                )
                matched_rows = full_clinvar_rows or annotations.get(key, [])
                gnomad_row = (
                    lookup.gnomad_for(variant.chromosome, position, ref, alt)
                    if lookup is not None
                    else None
                )
                base = {
                    "variant_id": f"{variant.chromosome}:{position}:{ref}>{alt}",
                    "chromosome": variant.chromosome,
                    "position": position,
                    "ref": ref,
                    "alt": alt,
                    "filters": list(variant.filters),
                    "genotypes": [_genotype_payload(genotype) for genotype in variant.genotypes],
                }
                if matched_rows:
                    variants.append(
                        {
                            **base,
                            "match_status": "matched",
                            "evidence": _annotation_evidence(
                                matched_rows,
                                gnomad_row,
                                synthetic_sample=synthetic_sample,
                            ),
                            "ml_assessment": None,
                        }
                    )
                else:
                    if progress_callback is not None:
                        progress_callback("scoring", processed_variants)
                    if synthetic_sample:
                        assessment = not_scored(
                            "Synthetic sample data is not used to produce research model scores."
                        )
                    elif build != "GRCh38":
                        assessment = not_scored("The Phase 3 research model is trained for GRCh38 only.")
                    elif research_model is None:
                        assessment = not_scored("A trained research model is not installed for this build.")
                    elif csq_format is None or not vep_is_supported:
                        assessment = not_scored(
                            "VEP consequence annotation from the pinned release 116 is unavailable."
                        )
                    else:
                        features, reason = extract_vep_features(
                            variant,
                            csq_format,
                            gene_panel=panel,
                            allele_frequency=(
                                gnomad_row["gnomad_allele_frequency"] if gnomad_row else None
                            ),
                        )
                        if features is None:
                            assessment = not_scored(reason or "Required local features are unavailable.")
                        else:
                            assessment = research_model.score(features)
                    variants.append(
                        {
                            **base,
                            "match_status": "not_in_local_annotation_set",
                            "evidence": None,
                            "ml_assessment": assessment,
                        }
                    )
                processed_variants += 1
            if progress_callback is not None:
                progress_callback("completed", processed_variants)
    except VCFParseError as error:
        report_diagnostic(str(error))
        return _error("MALFORMED_VCF", str(error))
    except ReferenceAlleleMismatch as error:
        report_diagnostic(str(error))
        return _error("REFERENCE_ALLELE_MISMATCH", str(error))
    except ReferenceDataError as error:
        report_diagnostic(str(error))
        return _error("REFERENCE_DATA_MISSING", str(error))
    finally:
        reference.close()
        if lookup is not None:
            lookup.close()
        if annotated_temporary_directory is not None:
            annotated_temporary_directory.cleanup()

    matched_count = sum(variant["match_status"] == "matched" for variant in variants)
    unmatched_count = len(variants) - matched_count
    if variants and matched_count == 0:
        summary = (
            f"No variants matched the local annotation set; {unmatched_count} variant(s) "
            "were not in the local annotation set. "
            "This does not rule out any condition."
        )
    else:
        summary = (
            f"{matched_count} variant(s) matched the local annotation set; "
            f"{unmatched_count} variant(s) were not in the local annotation set. "
            "This is not a clinical assessment."
        )

    response = {
        "analysis_mode": "annotation_database",
        "reference_build": build,
        "annotation_dataset": (
            {
                "kind": "synthetic_sample",
                "source_name": dataset_metadata["dataset_name"],
                "database_version": dataset_metadata["dataset_version"],
                "sample_notice": "SAMPLE DATA, NOT REAL ANNOTATIONS",
            }
            if synthetic_sample
            else {
                "kind": "configured_annotations",
                "source_name": "Configured local annotation database",
                "database_version": dataset_metadata["dataset_version"],
                "sample_notice": None,
            }
        ),
        "warnings": warnings,
        "variants": variants,
        "total_variants_analyzed": len(variants),
        "analysis_summary": summary,
    }
    return validate_analysis_response(response)


def main() -> int:
    if len(sys.argv) != 3:
        response = _error("INVALID_REQUEST", "Usage: vcf_annotation_analyzer.py INPUT.vcf GRCh37|GRCh38")
    else:
        input_path = Path(sys.argv[1])
        build = sys.argv[2]
        if build not in {"GRCh37", "GRCh38"}:
            response = _error("INVALID_GENOME_BUILD")
        else:
            database_path = Path(
                os.environ.get(
                    f"ANNOTATION_DB_{build}",
                    Path(__file__).resolve().parents[1]
                    / "data"
                    / "annotations"
                    / build
                    / "annotations.parquet",
                )
            )
            reference_path = os.environ.get(f"{build.upper()}_REFERENCE_FASTA")
            if not reference_path:
                reference_path = os.environ.get(f"{build}_REFERENCE_FASTA")
            if not reference_path:
                response = _error("REFERENCE_DATA_MISSING")
            else:
                try:
                    response = analyze_vcf(input_path, build, database_path, reference_path)
                except ValidationError as error:
                    print(f"Response contract validation failed: {error}", file=sys.stderr)
                    response = _error("PYTHON_FAILED")

    try:
        response = validate_analysis_response(response)
    except ValidationError as error:
        print(f"Could not validate analyzer response: {error}", file=sys.stderr)
        response = _error("PYTHON_FAILED")
    sys.stdout.write(json.dumps(response, separators=(",", ":"), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
