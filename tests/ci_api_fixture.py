from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from api.jobs import JobManager
from api.main import create_app
from scripts.vcf_parser import VCFParseError, VCFReader


FIXTURE_VCF_RESPONSE = {
    "analysis_mode": "annotation_database",
    "reference_build": "GRCh38",
    "annotation_dataset": {
        "kind": "configured_annotations",
        "source_name": "Configured local annotation database",
        "database_version": None,
        "sample_notice": None,
    },
    "warnings": [],
    "variants": [
        {
            "variant_id": "1:2:A>G",
            "chromosome": "1",
            "position": 2,
            "ref": "A",
            "alt": "G",
            "filters": ["PASS"],
            "genotypes": [],
            "match_status": "not_in_local_annotation_set",
            "evidence": None,
            "ml_assessment": {
                "status": "not_scored",
                "reason": "Fixture-only CI response.",
            },
        }
    ],
    "total_variants_analyzed": 1,
    "analysis_summary": "Fixture-only CI analysis.",
}


def _fixture_analyzer(
    input_path: Path,
    build: str,
    _annotation_path: Path | None,
    _reference_path: Path | None,
    *,
    progress_callback,
    cancellation_check=None,
) -> dict[str, Any]:
    del _annotation_path, _reference_path
    content = input_path.read_text(encoding="utf-8")
    for line in content.splitlines():
        if line.startswith("##ci-error="):
            code = line.partition("=")[2]
            if code == "PYTHON_FAILED":
                raise RuntimeError("Fixture-only analyzer failure.")
            return {"error_code": code, "message": "Fixture-only typed error."}

    variants = []
    try:
        for variant in VCFReader(content.splitlines(keepends=True), selected_build=build):
            if cancellation_check is not None:
                cancellation_check()
            progress_callback("parsing", len(variants))
            variants.append(variant)
    except VCFParseError as error:
        return {"error_code": "MALFORMED_VCF", "message": str(error)}

    progress_callback("completed", len(variants))
    return {
        **FIXTURE_VCF_RESPONSE,
        "reference_build": build,
        "variants": [
            {
                **FIXTURE_VCF_RESPONSE["variants"][0],
                "variant_id": (
                    f"{variant.chromosome}:{variant.position}:"
                    f"{variant.ref}>{variant.alt}"
                ),
                "chromosome": variant.chromosome,
                "position": variant.position,
                "ref": variant.ref,
                "alt": variant.alt,
                "filters": list(variant.filters),
            }
            for variant in variants
        ],
        "total_variants_analyzed": len(variants),
        "analysis_summary": f"Fixture-only CI analysis of {len(variants)} record(s).",
    }


def create_fixture_app():
    manager = JobManager(
        analyzer=_fixture_analyzer,
        submissions_per_minute=int(os.environ.get("GENOMEAI_CI_SUBMISSIONS_PER_MINUTE", "50")),
        temp_root=os.environ.get("GENOMEAI_JOB_TEMP_DIR"),
    )
    return create_app(manager)
