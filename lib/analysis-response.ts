import Ajv2020 from "ajv/dist/2020"
import { z } from "zod"
import canonicalSchema from "../schemas/analysis_response.schema.json"

export const genomeBuildSchema = z.enum(["GRCh37", "GRCh38"])

export const demoVariantSchema = z
  .object({
    id: z.string(),
    variant: z.string(),
    chromosome: z.string(),
    position: z.number().int().min(0),
    gene: z.string(),
    pathogenicity_score: z.number().min(0).max(1),
    disease: z.string(),
    confidence: z.number().min(0).max(1),
    risk_level: z.enum(["high", "medium", "low"]),
    description: z.string(),
    recommendations: z.array(z.string()),
    is_known_pathogenic: z.boolean(),
  })
  .strict()

export const demoAnalysisSuccessSchema = z
  .object({
    analysis_mode: z.enum(["python_ml_demo", "heuristic_fallback"]),
    pathogenic_variants: z.array(demoVariantSchema),
    total_variants_analyzed: z.number().int().min(0),
    analysis_summary: z.string(),
  })
  .strict()

export const sampleGenotypeSchema = z
  .object({
    sample_id: z.string(),
    raw_gt: z.string().nullable(),
    allele_indices: z.array(z.number().int().min(0).nullable()),
    phased: z.boolean().nullable(),
    alt_dosage: z.number().int().min(0).nullable(),
  })
  .strict()

export const clinVarEvidenceSchema = z
  .object({
    source_name: z.literal("ClinVar"),
    record_id: z.string(),
    database_version: z.string(),
    clinical_significance_reported: z.string().nullable(),
    review_status: z.string().nullable(),
    explanation: z.string(),
    conflicting: z.boolean(),
  })
  .strict()

export const syntheticRecordEvidenceSchema = z
  .object({
    source_name: z.literal("GenomeAI synthetic sample set"),
    record_id: z.string().regex(/^SYNTH-\d{4}$/),
    database_version: z.string(),
    clinical_significance_reported: z.literal(
      "Synthetic example label (not a real classification)",
    ),
    review_status: z.string(),
    explanation: z.string(),
  })
  .strict()

export const gnomadEvidenceSchema = z
  .object({
    source_name: z.literal("gnomAD"),
    record_id: z.string(),
    database_version: z.string(),
    allele_frequency: z.number().min(0).max(1).nullable(),
    explanation: z.string(),
  })
  .strict()

export const mlFeatureContributionSchema = z
  .object({
    feature_name: z.string(),
    contribution: z.number(),
    direction: z.enum([
      "toward_pathogenic_class",
      "toward_benign_class",
      "neutral",
    ]),
  })
  .strict()

export const scoredMlAssessmentSchema = z
  .object({
    status: z.literal("scored"),
    model_version: z.string(),
    data_manifest_sha256: z.string().regex(/^[a-f0-9]{64}$/),
    pathogenic_probability: z.number().min(0).max(1),
    feature_contributions: z.array(mlFeatureContributionSchema).max(8),
    explanation: z.string(),
  })
  .strict()

export const unscoredMlAssessmentSchema = z
  .object({
    status: z.literal("not_scored"),
    reason: z.string(),
  })
  .strict()

export const mlAssessmentSchema = z.discriminatedUnion("status", [
  scoredMlAssessmentSchema,
  unscoredMlAssessmentSchema,
])

export const annotationEvidenceSchema = z
  .object({
    dataset_kind: z.literal("configured_annotations"),
    clinvar: z.array(clinVarEvidenceSchema).min(1),
    gnomad: gnomadEvidenceSchema.nullable(),
  })
  .strict()

export const syntheticAnnotationEvidenceSchema = z
  .object({
    dataset_kind: z.literal("synthetic_sample"),
    records: z.array(syntheticRecordEvidenceSchema).min(1),
  })
  .strict()

export const matchEvidenceSchema = z.discriminatedUnion("dataset_kind", [
  annotationEvidenceSchema,
  syntheticAnnotationEvidenceSchema,
])

export const configuredAnnotationDatasetSchema = z
  .object({
    kind: z.literal("configured_annotations"),
    source_name: z.literal("Configured local annotation database"),
    database_version: z.string().nullable(),
    sample_notice: z.null(),
  })
  .strict()

export const syntheticSampleDatasetSchema = z
  .object({
    kind: z.literal("synthetic_sample"),
    source_name: z.literal("GenomeAI synthetic sample set"),
    database_version: z.string(),
    sample_notice: z.literal("SAMPLE DATA, NOT REAL ANNOTATIONS"),
  })
  .strict()

export const annotationDatasetSchema = z.discriminatedUnion("kind", [
  configuredAnnotationDatasetSchema,
  syntheticSampleDatasetSchema,
])

const annotationVariantBaseSchema = z.object({
  variant_id: z.string(),
  chromosome: z.string(),
  position: z.number().int().min(1),
  ref: z.string().min(1),
  alt: z.string().min(1),
  filters: z.array(z.string()),
  genotypes: z.array(sampleGenotypeSchema),
})

export const matchedVariantSchema = annotationVariantBaseSchema
  .extend({
    match_status: z.literal("matched"),
    evidence: matchEvidenceSchema,
    ml_assessment: z.null(),
  })
  .strict()

export const unmatchedVariantSchema = annotationVariantBaseSchema
  .extend({
    match_status: z.literal("not_in_local_annotation_set"),
    evidence: z.null(),
    ml_assessment: mlAssessmentSchema.nullable(),
  })
  .strict()

export const annotationVariantSchema = z.discriminatedUnion("match_status", [
  matchedVariantSchema,
  unmatchedVariantSchema,
])

export const annotationAnalysisSuccessSchema = z
  .object({
    analysis_mode: z.literal("annotation_database"),
    reference_build: genomeBuildSchema,
    annotation_dataset: annotationDatasetSchema,
    warnings: z.array(z.string()),
    variants: z.array(annotationVariantSchema),
    total_variants_analyzed: z.number().int().min(0),
    analysis_summary: z.string(),
  })
  .strict()

export const analysisErrorCodeSchema = z.enum([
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
])

export const analysisErrorSchema = z
  .object({
    error_code: analysisErrorCodeSchema,
    message: z.string(),
  })
  .strict()

export const jobAcceptedSchema = z
  .object({
    job_id: z.string().regex(/^[a-f0-9-]{36}$/),
    access_token: z.string().regex(/^[A-Za-z0-9_-]{43}$/),
    state: z.literal("queued"),
    status_url: z.string(),
    result_url: z.string(),
  })
  .strict()

export const jobStatusSchema = z
  .object({
    job_id: z.string().regex(/^[a-f0-9-]{36}$/),
    state: z.enum(["queued", "running", "completed", "failed"]),
    stage: z.enum([
      "validating",
      "parsing",
      "normalizing",
      "annotating",
      "scoring",
      "completed",
      "failed",
    ]),
    processed_variants: z.number().int().min(0),
    error_code: analysisErrorCodeSchema.nullable(),
  })
  .strict()

export const healthResponseSchema = z.object({ status: z.literal("ok") }).strict()

export const analysisResponseSchema = z.union([
  annotationAnalysisSuccessSchema,
  demoAnalysisSuccessSchema,
  analysisErrorSchema,
])

export type GenomeBuild = z.infer<typeof genomeBuildSchema>
export type DemoVariant = z.infer<typeof demoVariantSchema>
export type AnalysisVariant = DemoVariant
export type SampleGenotype = z.infer<typeof sampleGenotypeSchema>
export type ClinVarEvidence = z.infer<typeof clinVarEvidenceSchema>
export type SyntheticRecordEvidence = z.infer<typeof syntheticRecordEvidenceSchema>
export type GnomadEvidence = z.infer<typeof gnomadEvidenceSchema>
export type MLFeatureContribution = z.infer<typeof mlFeatureContributionSchema>
export type ScoredMLAssessment = z.infer<typeof scoredMlAssessmentSchema>
export type UnscoredMLAssessment = z.infer<typeof unscoredMlAssessmentSchema>
export type MLAssessment = z.infer<typeof mlAssessmentSchema>
export type AnnotationEvidence = z.infer<typeof annotationEvidenceSchema>
export type SyntheticAnnotationEvidence = z.infer<typeof syntheticAnnotationEvidenceSchema>
export type MatchEvidence = z.infer<typeof matchEvidenceSchema>
export type AnnotationDataset = z.infer<typeof annotationDatasetSchema>
export type MatchedVariant = z.infer<typeof matchedVariantSchema>
export type UnmatchedVariant = z.infer<typeof unmatchedVariantSchema>
export type AnnotationVariant = z.infer<typeof annotationVariantSchema>
export type AnnotationAnalysisSuccess = z.infer<typeof annotationAnalysisSuccessSchema>
export type DemoAnalysisSuccess = z.infer<typeof demoAnalysisSuccessSchema>
export type AnalysisSuccess = DemoAnalysisSuccess
export type AnalysisError = z.infer<typeof analysisErrorSchema>
export type AnalysisErrorCode = z.infer<typeof analysisErrorCodeSchema>
export type AnalysisResponse = z.infer<typeof analysisResponseSchema>
export type JobAccepted = z.infer<typeof jobAcceptedSchema>
export type JobStatus = z.infer<typeof jobStatusSchema>
export type JobStage = JobStatus["stage"]
export type HealthResponse = z.infer<typeof healthResponseSchema>

const canonicalValidator = new Ajv2020({
  allErrors: true,
  strict: false,
}).compile(canonicalSchema)
const canonicalJobDefinitions = {
  $schema: canonicalSchema.$schema,
  $defs: canonicalSchema.$defs,
}
const jobAcceptedValidator = new Ajv2020({ allErrors: true, strict: false }).compile({
  ...canonicalJobDefinitions,
  $ref: "#/$defs/JobAccepted",
})
const jobStatusValidator = new Ajv2020({ allErrors: true, strict: false }).compile({
  ...canonicalJobDefinitions,
  $ref: "#/$defs/JobStatus",
})
const healthResponseValidator = new Ajv2020({ allErrors: true, strict: false }).compile({
  ...canonicalJobDefinitions,
  $ref: "#/$defs/HealthResponse",
})

export function parseAnalysisResponse(value: unknown): AnalysisResponse {
  const parsed = analysisResponseSchema.parse(value)

  if (!canonicalValidator(value)) {
    throw new Error("Analysis response does not match the canonical JSON Schema")
  }

  return parsed
}

function parseCanonicalJobResponse<T>(
  value: unknown,
  parse: (input: unknown) => T,
  validate: (input: unknown) => boolean,
): T {
  const parsed = parse(value)
  if (!validate(value)) {
    throw new Error("Job response does not match the canonical JSON Schema")
  }
  return parsed
}

export function parseJobAccepted(value: unknown): JobAccepted {
  return parseCanonicalJobResponse(value, jobAcceptedSchema.parse, jobAcceptedValidator)
}

export function parseJobStatus(value: unknown): JobStatus {
  return parseCanonicalJobResponse(value, jobStatusSchema.parse, jobStatusValidator)
}

export function parseHealthResponse(value: unknown): HealthResponse {
  return parseCanonicalJobResponse(value, healthResponseSchema.parse, healthResponseValidator)
}

export function isAnalysisError(response: AnalysisResponse): response is AnalysisError {
  return "error_code" in response
}
