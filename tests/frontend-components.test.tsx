// @vitest-environment jsdom

import "@testing-library/jest-dom/vitest"
import React from "react"
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { EvidenceDrawer } from "@/components/genomeai/evidence-drawer"
import { ErrorState, getErrorGuidance } from "@/components/genomeai/error-state"
import { AnalysisDashboard } from "@/components/genomeai/analysis-dashboard"
import { LocalHistory } from "@/components/genomeai/local-history"
import { MethodsDashboard } from "@/components/genomeai/methods-dashboard"
import { VariantTable } from "@/components/genomeai/variant-table"
import type { AnalysisErrorCode, AnnotationVariant } from "@/lib/analysis-response"

const matched: AnnotationVariant = {
  variant_id: "1:101:A>G",
  chromosome: "1",
  position: 101,
  ref: "A",
  alt: "G",
  filters: ["PASS"],
  genotypes: [],
  match_status: "matched",
  ml_assessment: null,
  evidence: {
    dataset_kind: "configured_annotations",
    clinvar: [{
      source_name: "ClinVar",
      record_id: "fixture-record",
      database_version: "fixture-version",
      clinical_significance_reported: "Conflicting_interpretations_of_pathogenicity",
      review_status: "criteria_provided",
      explanation: "Fixture evidence for component testing only.",
      conflicting: true,
    }],
    gnomad: {
      source_name: "gnomAD",
      record_id: "fixture-frequency",
      database_version: "fixture-version",
      allele_frequency: 0.001,
      explanation: "Fixture frequency for component testing only.",
    },
  },
}

const unmatched: AnnotationVariant = {
  variant_id: "2:202:C>T",
  chromosome: "2",
  position: 202,
  ref: "C",
  alt: "T",
  filters: [],
  genotypes: [],
  match_status: "not_in_local_annotation_set",
  evidence: null,
  ml_assessment: {
    status: "scored",
    model_version: "fixture-model",
    data_manifest_sha256: "a".repeat(64),
    pathogenic_probability: 0.6,
    feature_contributions: [{
      feature_name: "fixture_feature",
      contribution: 0.1,
      direction: "toward_pathogenic_class",
    }],
    explanation: "Fixture score for component testing only.",
  },
}

const syntheticMatched: AnnotationVariant = {
  ...matched,
  evidence: {
    dataset_kind: "synthetic_sample",
    records: [{
      source_name: "GenomeAI synthetic sample set",
      record_id: "SYNTH-0001",
      database_version: "synthetic-sample-1.0",
      clinical_significance_reported: "Synthetic example label (not a real classification)",
      review_status: "Synthetic example; not reviewed",
      explanation: "Hand-written synthetic annotation for testing only.",
    }],
  },
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("frontend result components", () => {
  it("sorts and filters variants by match status", () => {
    const onSelect = vi.fn()
    render(<VariantTable onSelect={onSelect} variants={[unmatched, matched]} />)

    const table = screen.getByRole("table", { name: /parsed vcf variant records/i })
    let rows = within(table).getAllByRole("row")
    expect(within(rows[1]).getByText("chr1")).toBeInTheDocument()

    fireEvent.click(screen.getByRole("button", { name: /sort by position/i }))
    fireEvent.click(screen.getByRole("button", { name: /sort by position/i }))
    rows = within(table).getAllByRole("row")
    expect(within(rows[1]).getByText("chr2")).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText("Filter by match status"), {
      target: { value: "not_in_local_annotation_set" },
    })
    expect(within(table).getAllByRole("row")).toHaveLength(2)
    expect(within(table).getByText("chr2")).toBeInTheDocument()
  })

  it("shows traceable ClinVar and gnomAD evidence in the drawer", () => {
    const onClose = vi.fn()
    render(<EvidenceDrawer onClose={onClose} variant={matched} />)

    expect(screen.getByRole("dialog", { name: /chr1:101 a>g/i })).toBeInTheDocument()
    expect(screen.getByText("fixture-record")).toBeInTheDocument()
    expect(screen.getByText("Conflicting_interpretations_of_pathogenicity")).toBeInTheDocument()
    expect(screen.getByText("fixture-frequency")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Close" }))
    expect(onClose).toHaveBeenCalledOnce()
  })

  it("labels synthetic sample evidence without calling it ClinVar", () => {
    render(<EvidenceDrawer onClose={vi.fn()} variant={syntheticMatched} />)

    expect(screen.getByText("SAMPLE DATA, NOT REAL ANNOTATIONS")).toBeInTheDocument()
    expect(screen.getByText("GenomeAI synthetic sample set")).toBeInTheDocument()
    expect(screen.getByText("SYNTH-0001")).toBeInTheDocument()
    expect(screen.getByText("synthetic-sample-1.0")).toBeInTheDocument()
    expect(screen.queryByText("ClinVar evidence")).not.toBeInTheDocument()
  })

  it("shows the sample-data banner from the API dataset marker", () => {
    render(
      <AnalysisDashboard
        analysis={{
          analysis_mode: "annotation_database",
          reference_build: "GRCh38",
          annotation_dataset: {
            kind: "synthetic_sample",
            source_name: "GenomeAI synthetic sample set",
            database_version: "synthetic-sample-1.0",
            sample_notice: "SAMPLE DATA, NOT REAL ANNOTATIONS",
          },
          warnings: [],
          variants: [syntheticMatched],
          total_variants_analyzed: 1,
          analysis_summary: "One synthetic match.",
        }}
        onExportPdf={vi.fn()}
      />,
    )
    expect(screen.getByText("SAMPLE DATA, NOT REAL ANNOTATIONS")).toBeInTheDocument()
    expect(screen.getByRole("alert")).toHaveTextContent(
      "GenomeAI synthetic sample set synthetic-sample-1.0",
    )
    expect(screen.getByRole("alert")).not.toHaveTextContent(/vsynthetic-sample-1\.0/)
  })

  it("shows dataset names and a sample-data label in local history", () => {
    render(
      <LocalHistory
        entries={[
          {
            id: "sample-history",
            createdAt: "2026-01-01T00:00:00.000Z",
            referenceBuild: "GRCh38",
            source: "synthetic_sample",
            analysis: {
              analysis_mode: "annotation_database",
              reference_build: "GRCh38",
              annotation_dataset: {
                kind: "synthetic_sample",
                source_name: "GenomeAI synthetic sample set",
                database_version: "synthetic-sample-1.0",
                sample_notice: "SAMPLE DATA, NOT REAL ANNOTATIONS",
              },
              warnings: [],
              variants: [syntheticMatched],
              total_variants_analyzed: 1,
              analysis_summary: "One synthetic match.",
            },
          },
        ]}
        loading={false}
        onDeleteAll={vi.fn()}
        onRestore={vi.fn()}
      />,
    )
    expect(screen.getByText(/1 result record\(s\) · GenomeAI synthetic sample set/)).toBeInTheDocument()
    expect(screen.getByText("SAMPLE DATA")).toBeInTheDocument()
    expect(screen.queryByText("annotation_database")).not.toBeInTheDocument()
  })

  it("separates unmatched research scores and discloses SHAP calibration scope", () => {
    render(<EvidenceDrawer onClose={vi.fn()} variant={unmatched} />)

    expect(screen.getByText(/not in the local annotation set/i)).toBeInTheDocument()
    expect(screen.getByText(/Research prototype score — not for clinical use/i)).toBeInTheDocument()
    expect(screen.getByText(/before Platt calibration/i)).toBeInTheDocument()
    expect(screen.queryByText("fixture-record")).not.toBeInTheDocument()
  })

  it("provides a specific title and next step for every typed error code", () => {
    const codes: AnalysisErrorCode[] = [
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
    for (const error_code of codes) {
      const guidance = getErrorGuidance(error_code)
      expect(guidance.title).not.toBe("")
      expect(guidance.nextStep).not.toBe("")
    }

    render(
      <ErrorState
        error={{
          error_code: "ANNOTATION_DATABASE_UNAVAILABLE",
          message: "Local annotation database is unavailable.",
        }}
      />,
    )
    expect(screen.getByRole("alert")).toHaveTextContent("Build and configure the annotation database")
  })

  it("disables local-history actions while a job is active", () => {
    render(
      <LocalHistory
        disabled
        entries={[
          {
            id: "history-entry",
            createdAt: "2026-01-01T00:00:00.000Z",
            referenceBuild: "GRCh38",
            source: "uploaded_file",
            analysis: {
              analysis_mode: "annotation_database",
              reference_build: "GRCh38",
              annotation_dataset: {
                kind: "configured_annotations",
                source_name: "Configured local annotation database",
                database_version: null,
                sample_notice: null,
              },
              warnings: [],
              variants: [unmatched],
              total_variants_analyzed: 1,
              analysis_summary: "One fixture result.",
            },
          },
        ]}
        loading={false}
        onDeleteAll={vi.fn()}
        onRestore={vi.fn()}
      />,
    )

    expect(screen.getByRole("button", { name: "Delete all my data" })).toBeDisabled()
    expect(screen.getByRole("button", { name: "Export JSON" })).toBeDisabled()
    expect(screen.getByRole("button", { name: "View saved result" })).toBeDisabled()
  })

  it("shows an explicit no-evaluation state when no report exists", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: "not_available",
            message: "No saved evaluation run was found for the GRCh38 research model.",
          }),
          { status: 404, headers: { "content-type": "application/json" } },
        ),
      ),
    )
    render(<MethodsDashboard />)

    expect(await screen.findByRole("heading", { name: "No evaluation run yet" })).toBeInTheDocument()
    expect(screen.getByText(/No evaluation figures or performance metrics are shown/i)).toBeInTheDocument()
  })
})
