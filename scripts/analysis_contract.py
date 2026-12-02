import json
from pathlib import Path
from typing import Annotated, Literal, Union

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas" / "analysis_response.schema.json"
with SCHEMA_PATH.open(encoding="utf-8") as schema_file:
    ANALYSIS_RESPONSE_SCHEMA = json.load(schema_file)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class DemoVariant(StrictModel):
    id: str
    variant: str
    chromosome: str
    position: int = Field(ge=0)
    gene: str
    pathogenicity_score: float = Field(ge=0, le=1)
    disease: str
    confidence: float = Field(ge=0, le=1)
    risk_level: Literal["high", "medium", "low"]
    description: str
    recommendations: list[str]
    is_known_pathogenic: bool


class DemoAnalysisSuccess(StrictModel):
    analysis_mode: Literal["python_ml_demo", "heuristic_fallback"]
    pathogenic_variants: list[DemoVariant]
    total_variants_analyzed: int = Field(ge=0)
    analysis_summary: str


class SampleGenotype(StrictModel):
    sample_id: str
    raw_gt: str | None
    allele_indices: list[int | None]
    phased: bool | None
    alt_dosage: int | None = Field(ge=0)


class ClinVarEvidence(StrictModel):
    source_name: Literal["ClinVar"]
    record_id: str
    database_version: str
    clinical_significance_reported: str | None
    review_status: str | None
    explanation: str
    conflicting: bool


class SyntheticRecordEvidence(StrictModel):
    source_name: Literal["GenomeAI synthetic sample set"]
    record_id: str = Field(pattern=r"^SYNTH-\d{4}$")
    database_version: str
    clinical_significance_reported: Literal[
        "Synthetic example label (not a real classification)"
    ]
    review_status: str
    explanation: str


class GnomadEvidence(StrictModel):
    source_name: Literal["gnomAD"]
    record_id: str
    database_version: str
    allele_frequency: float | None = Field(ge=0, le=1)
    explanation: str


class MLFeatureContribution(StrictModel):
    feature_name: str
    contribution: float
    direction: Literal[
        "toward_pathogenic_class",
        "toward_benign_class",
        "neutral",
    ]


class ScoredMLAssessment(StrictModel):
    status: Literal["scored"]
    model_version: str
    data_manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    pathogenic_probability: float = Field(ge=0, le=1)
    feature_contributions: list[MLFeatureContribution] = Field(max_length=8)
    explanation: str


class UnscoredMLAssessment(StrictModel):
    status: Literal["not_scored"]
    reason: str


MLAssessment = Annotated[
    Union[ScoredMLAssessment, UnscoredMLAssessment],
    Field(discriminator="status"),
]


class AnnotationEvidence(StrictModel):
    dataset_kind: Literal["configured_annotations"]
    clinvar: list[ClinVarEvidence] = Field(min_length=1)
    gnomad: GnomadEvidence | None


class SyntheticAnnotationEvidence(StrictModel):
    dataset_kind: Literal["synthetic_sample"]
    records: list[SyntheticRecordEvidence] = Field(min_length=1)


MatchEvidence = Annotated[
    Union[AnnotationEvidence, SyntheticAnnotationEvidence],
    Field(discriminator="dataset_kind"),
]


class ConfiguredAnnotationDataset(StrictModel):
    kind: Literal["configured_annotations"]
    source_name: Literal["Configured local annotation database"]
    database_version: str | None
    sample_notice: None


class SyntheticSampleDataset(StrictModel):
    kind: Literal["synthetic_sample"]
    source_name: Literal["GenomeAI synthetic sample set"]
    database_version: str
    sample_notice: Literal["SAMPLE DATA, NOT REAL ANNOTATIONS"]


AnnotationDataset = Annotated[
    Union[ConfiguredAnnotationDataset, SyntheticSampleDataset],
    Field(discriminator="kind"),
]


class MatchedVariant(StrictModel):
    variant_id: str
    chromosome: str
    position: int = Field(ge=1)
    ref: str = Field(min_length=1)
    alt: str = Field(min_length=1)
    filters: list[str]
    genotypes: list[SampleGenotype]
    match_status: Literal["matched"]
    evidence: MatchEvidence
    ml_assessment: None


class UnmatchedVariant(StrictModel):
    variant_id: str
    chromosome: str
    position: int = Field(ge=1)
    ref: str = Field(min_length=1)
    alt: str = Field(min_length=1)
    filters: list[str]
    genotypes: list[SampleGenotype]
    match_status: Literal["not_in_local_annotation_set"]
    evidence: None
    ml_assessment: MLAssessment | None


AnnotationVariant = Annotated[
    Union[MatchedVariant, UnmatchedVariant],
    Field(discriminator="match_status"),
]


class AnnotationAnalysisSuccess(StrictModel):
    analysis_mode: Literal["annotation_database"]
    reference_build: Literal["GRCh37", "GRCh38"]
    annotation_dataset: AnnotationDataset
    warnings: list[str]
    variants: list[AnnotationVariant]
    total_variants_analyzed: int = Field(ge=0)
    analysis_summary: str


AnalysisErrorCode = Literal[
    "FILE_TOO_LARGE",
    "UNSUPPORTED_TYPE",
    "EMPTY_FILE",
    "MALFORMED_VCF",
    "PYTHON_FAILED",
    "MISSING_FILE",
    "INVALID_REQUEST",
    "INVALID_GENOME_BUILD",
    "ANNOTATION_DATABASE_UNAVAILABLE",
    "REFERENCE_DATA_MISSING",
    "REFERENCE_ALLELE_MISMATCH",
    "RATE_LIMITED",
]


class AnalysisError(StrictModel):
    error_code: AnalysisErrorCode
    message: str


class JobAccepted(StrictModel):
    job_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    access_token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    state: Literal["queued"]
    status_url: str
    result_url: str


class JobStatus(StrictModel):
    job_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    state: Literal["queued", "running", "completed", "failed"]
    stage: Literal[
        "validating",
        "parsing",
        "normalizing",
        "annotating",
        "scoring",
        "completed",
        "failed",
    ]
    processed_variants: int = Field(ge=0)
    error_code: AnalysisErrorCode | None


class HealthResponse(StrictModel):
    status: Literal["ok"]


AnalysisResponse = Union[
    AnnotationAnalysisSuccess,
    DemoAnalysisSuccess,
    AnalysisError,
]
analysis_response_adapter = TypeAdapter(AnalysisResponse)


def validate_analysis_response(response: object) -> dict:
    validated = analysis_response_adapter.validate_python(response)
    result = validated.model_dump(mode="json")
    Draft202012Validator(ANALYSIS_RESPONSE_SCHEMA).validate(result)
    return result


def validate_job_response(
    response: object,
    response_kind: Literal["accepted", "status", "health"],
) -> dict:
    model_by_kind = {
        "accepted": JobAccepted,
        "status": JobStatus,
        "health": HealthResponse,
    }
    definition_by_kind = {
        "accepted": "JobAccepted",
        "status": "JobStatus",
        "health": "HealthResponse",
    }
    result = model_by_kind[response_kind].model_validate(response).model_dump(mode="json")
    schema = {
        "$schema": ANALYSIS_RESPONSE_SCHEMA["$schema"],
        "$ref": f"#/$defs/{definition_by_kind[response_kind]}",
        "$defs": ANALYSIS_RESPONSE_SCHEMA["$defs"],
    }
    Draft202012Validator(schema).validate(result)
    return result
