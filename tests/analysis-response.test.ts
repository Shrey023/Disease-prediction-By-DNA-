import canonicalSchema from "../schemas/analysis_response.schema.json"
import {
  analysisErrorSchema,
  annotationAnalysisSuccessSchema,
  clinVarEvidenceSchema,
  configuredAnnotationDatasetSchema,
  demoAnalysisSuccessSchema,
  demoVariantSchema,
  gnomadEvidenceSchema,
  jobAcceptedSchema,
  analysisErrorCodeSchema,
  annotationDatasetSchema,
  matchedVariantSchema,
  mlFeatureContributionSchema,
  scoredMlAssessmentSchema,
  unscoredMlAssessmentSchema,
  parseAnalysisResponse,
  sampleGenotypeSchema,
  syntheticAnnotationEvidenceSchema,
  syntheticRecordEvidenceSchema,
  syntheticSampleDatasetSchema,
  unmatchedVariantSchema,
} from "../lib/analysis-response"
import { describe, expect, it } from "vitest"

const schema = canonicalSchema as {
  $defs: Record<
    string,
    {
      properties?: Record<string, unknown>
      allOf?: Array<{ properties?: Record<string, unknown>; required?: string[] }>
      required?: string[]
      enum?: string[]
    }
  >
}

const unmatched = {
  variant_id: "17:101:C>T",
  chromosome: "17",
  position: 101,
  ref: "C",
  alt: "T",
  filters: [],
  genotypes: [],
  match_status: "not_in_local_annotation_set",
  evidence: null,
  ml_assessment: {
    status: "not_scored",
    reason: "No trained model is installed.",
  },
}

const matched = {
  ...unmatched,
  match_status: "matched",
  ml_assessment: null,
  evidence: {
    dataset_kind: "configured_annotations",
    clinvar: [
      {
        source_name: "ClinVar",
        record_id: "12345",
        database_version: "2026-11-29",
        clinical_significance_reported: "Conflicting_interpretations_of_pathogenicity",
        review_status: "criteria_provided",
        explanation: "Source label preserved verbatim.",
        conflicting: true,
      },
    ],
    gnomad: {
      source_name: "gnomAD",
      record_id: "17-101-C-T",
      database_version: "4.1.1",
      allele_frequency: 0.0001,
      explanation: "Global allele frequency as reported.",
    },
  },
}

const annotationResponse = {
  analysis_mode: "annotation_database",
  reference_build: "GRCh38",
  annotation_dataset: {
    kind: "configured_annotations",
    source_name: "Configured local annotation database",
    database_version: null,
    sample_notice: null,
  },
  warnings: [],
  variants: [matched, unmatched],
  total_variants_analyzed: 2,
  analysis_summary: "One matched; one not present in the selected local set.",
}

describe("analysis response contract", () => {
  it("keeps every TypeScript object shape aligned with canonical JSON Schema", () => {
    const shapes = [
      ["DemoVariant", demoVariantSchema.shape],
      ["DemoAnalysisSuccess", demoAnalysisSuccessSchema.shape],
      ["SampleGenotype", sampleGenotypeSchema.shape],
      ["ClinVarEvidence", clinVarEvidenceSchema.shape],
      ["SyntheticRecordEvidence", syntheticRecordEvidenceSchema.shape],
      ["SyntheticAnnotationEvidence", syntheticAnnotationEvidenceSchema.shape],
      ["ConfiguredAnnotationDataset", configuredAnnotationDatasetSchema.shape],
      ["SyntheticSampleDataset", syntheticSampleDatasetSchema.shape],
      ["GnomadEvidence", gnomadEvidenceSchema.shape],
      ["MLFeatureContribution", mlFeatureContributionSchema.shape],
      ["ScoredMLAssessment", scoredMlAssessmentSchema.shape],
      ["UnscoredMLAssessment", unscoredMlAssessmentSchema.shape],
      ["AnnotationAnalysisSuccess", annotationAnalysisSuccessSchema.shape],
      ["AnalysisError", analysisErrorSchema.shape],
      ["JobAccepted", jobAcceptedSchema.shape],
    ] as const

    for (const [definitionName, shape] of shapes) {
      expect(Object.keys(shape).sort(), definitionName).toEqual(
        Object.keys(schema.$defs[definitionName].properties ?? {}).sort(),
      )
      const required = new Set(schema.$defs[definitionName].required ?? [])
      for (const [fieldName, fieldSchema] of Object.entries(shape)) {
        expect(fieldSchema.isOptional(), `${definitionName}.${fieldName}`).toBe(!required.has(fieldName))
      }
    }

    const matchedProperties = {
      ...schema.$defs.VariantBase.properties,
      ...schema.$defs.MatchedVariant.allOf?.[1].properties,
    }
    const unmatchedProperties = {
      ...schema.$defs.VariantBase.properties,
      ...schema.$defs.UnmatchedVariant.allOf?.[1].properties,
    }
    expect(Object.keys(matchedVariantSchema.shape).sort()).toEqual(
      Object.keys(matchedProperties).sort(),
    )
    expect(Object.keys(unmatchedVariantSchema.shape).sort()).toEqual(
      Object.keys(unmatchedProperties).sort(),
    )
    for (const [model, definitionName, required] of [
      [
        matchedVariantSchema,
        "MatchedVariant",
        new Set([
          ...(schema.$defs.VariantBase.required ?? []),
          ...(schema.$defs.MatchedVariant.allOf?.[1].required ?? []),
        ]),
      ],
      [
        unmatchedVariantSchema,
        "UnmatchedVariant",
        new Set([
          ...(schema.$defs.VariantBase.required ?? []),
          ...(schema.$defs.UnmatchedVariant.allOf?.[1].required ?? []),
        ]),
      ],
    ] as const) {
      for (const [fieldName, fieldSchema] of Object.entries(model.shape)) {
        expect(fieldSchema.isOptional(), `${definitionName}.${fieldName}`).toBe(!required.has(fieldName))
      }
    }
  })

  it("accepts a clearly synthetic evidence branch and exact dataset banner", () => {
    const syntheticRecord = {
      source_name: "GenomeAI synthetic sample set",
      record_id: "SYNTH-0001",
      database_version: "synthetic-sample-1.0",
      clinical_significance_reported: "Synthetic example label (not a real classification)",
      review_status: "Synthetic example; not reviewed",
      explanation: "Hand-written synthetic annotation for testing only.",
    }
    const syntheticResponse = {
      ...annotationResponse,
      annotation_dataset: {
        kind: "synthetic_sample",
        source_name: "GenomeAI synthetic sample set",
        database_version: "synthetic-sample-1.0",
        sample_notice: "SAMPLE DATA, NOT REAL ANNOTATIONS",
      },
      variants: [{
        ...matched,
        evidence: {
          dataset_kind: "synthetic_sample",
          records: [syntheticRecord],
        },
      }, unmatched],
    }
    expect(() => parseAnalysisResponse(syntheticResponse)).not.toThrow()
    expect(() => parseAnalysisResponse({
      ...syntheticResponse,
      variants: [{
        ...syntheticResponse.variants[0],
        evidence: {
          dataset_kind: "synthetic_sample",
          records: [{
            ...syntheticRecord,
            source_name: "ClinVar",
          }],
        },
      }, unmatched],
    })).toThrow()
  })

  it("accepts matched, unmatched, demo, and typed error responses", () => {
    expect([...analysisErrorCodeSchema.options].sort()).toEqual(
      [...(schema.$defs.AnalysisErrorCode.enum ?? [])].sort(),
    )
    expect(() => parseAnalysisResponse(annotationResponse)).not.toThrow()
    expect(() =>
      parseAnalysisResponse({
        analysis_mode: "python_ml_demo",
        pathogenic_variants: [],
        total_variants_analyzed: 0,
        analysis_summary: "Synthetic demo only.",
      }),
    ).not.toThrow()
    expect(() =>
      parseAnalysisResponse({
        error_code: "ANNOTATION_DATABASE_UNAVAILABLE",
        message: "Local annotation database is unavailable.",
      }),
    ).not.toThrow()
  })

  it("rejects malformed evidence and unmatched variants that claim a classification", () => {
    expect(() =>
      parseAnalysisResponse({
        ...annotationResponse,
        variants: [{ ...unmatched, evidence: { benign: true } }],
      }),
    ).toThrow()
    expect(() =>
      parseAnalysisResponse({
        ...annotationResponse,
        variants: [{ ...unmatched, classification: "benign" }],
      }),
    ).toThrow()
  })

  it("accepts a research score only for unmatched variants and rejects it on ClinVar matches", () => {
    const scored = {
      status: "scored",
      model_version: "0.1.0",
      data_manifest_sha256: "a".repeat(64),
      pathogenic_probability: 0.62,
      feature_contributions: [
        {
          feature_name: "consequence_missense_variant",
          contribution: 0.12,
          direction: "toward_pathogenic_class",
        },
      ],
      explanation: "Research prototype score only.",
    }
    expect(() =>
      parseAnalysisResponse({
        ...annotationResponse,
        variants: [{ ...unmatched, ml_assessment: scored }],
      }),
    ).not.toThrow()
    expect(() =>
      parseAnalysisResponse({
        ...annotationResponse,
        variants: [{ ...matched, ml_assessment: scored }],
      }),
    ).toThrow()
  })
})
