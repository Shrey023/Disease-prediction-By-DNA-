import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as JsonSchemaValidationError
from pydantic import ValidationError

from scripts.analysis_contract import (
    AnalysisError,
    AnnotationAnalysisSuccess,
    ClinVarEvidence,
    ConfiguredAnnotationDataset,
    DemoAnalysisSuccess,
    DemoVariant,
    GnomadEvidence,
    JobAccepted,
    MatchedVariant,
    MLFeatureContribution,
    SampleGenotype,
    SyntheticAnnotationEvidence,
    SyntheticRecordEvidence,
    SyntheticSampleDataset,
    ScoredMLAssessment,
    UnscoredMLAssessment,
    UnmatchedVariant,
    analysis_response_adapter,
    validate_analysis_response,
)


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas" / "analysis_response.schema.json").read_text(encoding="utf-8"))
DEMO_RESPONSE = {
    "analysis_mode": "python_ml_demo",
    "pathogenic_variants": [],
    "total_variants_analyzed": 0,
    "analysis_summary": "Synthetic demo only.",
}
ANNOTATION_RESPONSE = {
    "analysis_mode": "annotation_database",
    "reference_build": "GRCh38",
    "warnings": [],
    "annotation_dataset": {
        "kind": "configured_annotations",
        "source_name": "Configured local annotation database",
        "database_version": None,
        "sample_notice": None,
    },
    "variants": [
        {
            "variant_id": "17:100:A>G",
            "chromosome": "17",
            "position": 100,
            "ref": "A",
            "alt": "G",
            "filters": ["PASS"],
            "genotypes": [
                {
                    "sample_id": "S1",
                    "raw_gt": "0|1",
                    "allele_indices": [0, 1],
                    "phased": True,
                    "alt_dosage": 1,
                }
            ],
            "match_status": "matched",
            "ml_assessment": None,
            "evidence": {
                "dataset_kind": "configured_annotations",
                "clinvar": [
                    {
                        "source_name": "ClinVar",
                        "record_id": "12345",
                        "database_version": "2026-11-29",
                        "clinical_significance_reported": "Conflicting_interpretations_of_pathogenicity",
                        "review_status": "criteria_provided",
                        "explanation": "ClinVar source label, not a diagnosis.",
                        "conflicting": True,
                    }
                ],
                "gnomad": {
                    "source_name": "gnomAD",
                    "record_id": "17-100-A-G",
                    "database_version": "4.1.1",
                    "allele_frequency": 0.0001,
                    "explanation": "Global allele frequency as reported by gnomAD.",
                },
            },
        },
        {
            "variant_id": "17:101:C>T",
            "chromosome": "17",
            "position": 101,
            "ref": "C",
            "alt": "T",
            "filters": [],
            "genotypes": [],
            "match_status": "not_in_local_annotation_set",
            "evidence": None,
            "ml_assessment": {
                "status": "not_scored",
                "reason": "No trained model is installed.",
            },
        },
    ],
    "total_variants_analyzed": 2,
    "analysis_summary": "One match and one not in the local annotation set.",
}
ERROR_RESPONSE = {"error_code": "ANNOTATION_DATABASE_UNAVAILABLE", "message": "Unavailable."}


class AnalysisContractTests(unittest.TestCase):
    def test_pydantic_fields_match_canonical_schema(self) -> None:
        models = {
            "DemoVariant": DemoVariant,
            "DemoAnalysisSuccess": DemoAnalysisSuccess,
            "AnalysisError": AnalysisError,
            "JobAccepted": JobAccepted,
            "SampleGenotype": SampleGenotype,
            "ClinVarEvidence": ClinVarEvidence,
            "SyntheticRecordEvidence": SyntheticRecordEvidence,
            "SyntheticAnnotationEvidence": SyntheticAnnotationEvidence,
            "ConfiguredAnnotationDataset": ConfiguredAnnotationDataset,
            "SyntheticSampleDataset": SyntheticSampleDataset,
            "GnomadEvidence": GnomadEvidence,
            "MLFeatureContribution": MLFeatureContribution,
            "ScoredMLAssessment": ScoredMLAssessment,
            "UnscoredMLAssessment": UnscoredMLAssessment,
            "AnnotationAnalysisSuccess": AnnotationAnalysisSuccess,
            "MatchedVariant": MatchedVariant,
            "UnmatchedVariant": UnmatchedVariant,
        }

        for definition_name, model in models.items():
            definition = SCHEMA["$defs"][definition_name]
            schema_properties = definition.get("properties", {})
            if definition_name in {"MatchedVariant", "UnmatchedVariant"}:
                schema_properties = {
                    **SCHEMA["$defs"]["VariantBase"]["properties"],
                    **definition["allOf"][1]["properties"],
                }
                schema_required = (
                    set(SCHEMA["$defs"]["VariantBase"]["required"])
                    | set(definition["allOf"][1]["required"])
                )
            else:
                schema_required = set(definition.get("required", []))
            fields = model.model_fields
            self.assertEqual(set(fields), set(schema_properties), definition_name)
            self.assertEqual(
                {name for name, field in fields.items() if field.is_required()},
                schema_required,
                definition_name,
            )

    def test_canonical_examples_validate_with_json_schema_and_pydantic(self) -> None:
        for example in (DEMO_RESPONSE, ANNOTATION_RESPONSE, ERROR_RESPONSE):
            Draft202012Validator(SCHEMA).validate(example)
            self.assertEqual(analysis_response_adapter.validate_python(example).model_dump(mode="json"), example)
            self.assertEqual(validate_analysis_response(example), example)

    def test_synthetic_annotation_evidence_is_not_shaped_as_clinvar(self) -> None:
        synthetic = json.loads(json.dumps(ANNOTATION_RESPONSE))
        synthetic["annotation_dataset"] = {
            "kind": "synthetic_sample",
            "source_name": "GenomeAI synthetic sample set",
            "database_version": "synthetic-sample-1.0",
            "sample_notice": "SAMPLE DATA, NOT REAL ANNOTATIONS",
        }
        synthetic["variants"][0]["evidence"] = {
            "dataset_kind": "synthetic_sample",
            "records": [
                {
                    "source_name": "GenomeAI synthetic sample set",
                    "record_id": "SYNTH-0001",
                    "database_version": "synthetic-sample-1.0",
                    "clinical_significance_reported": (
                        "Synthetic example label (not a real classification)"
                    ),
                    "review_status": "Synthetic example; not reviewed",
                    "explanation": "Hand-written synthetic annotation for testing only.",
                }
            ],
        }
        self.assertEqual(validate_analysis_response(synthetic), synthetic)

    def test_invalid_or_incomplete_responses_are_rejected(self) -> None:
        invalid_responses = [
            {**DEMO_RESPONSE, "analysis_mode": "clinical_prediction"},
            {
                **ANNOTATION_RESPONSE,
                "variants": [{**ANNOTATION_RESPONSE["variants"][0], "evidence": None}],
            },
            {
                **ANNOTATION_RESPONSE,
                "variants": [{**ANNOTATION_RESPONSE["variants"][1], "match_status": "benign"}],
            },
        ]

        for response in invalid_responses:
            with self.subTest(response=response):
                with self.assertRaises((ValidationError, JsonSchemaValidationError)):
                    validate_analysis_response(response)


if __name__ == "__main__":
    unittest.main()
