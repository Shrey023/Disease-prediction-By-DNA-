import { beforeEach, describe, expect, it, vi } from "vitest"
import type { AnnotationAnalysisSuccess } from "@/lib/analysis-response"
import type { HistoryEntry } from "@/lib/local-history"

const captured = vi.hoisted(() => ({ text: [] as string[] }))

vi.mock("jspdf", () => ({
  default: class {
    setFontSize() {}
    splitTextToSize(value: string) {
      return [value]
    }
    text(value: string) {
      captured.text.push(value)
    }
    addPage() {}
    save() {}
  },
}))

import {
  exportHistoryPdf,
  serializeHistoryCsv,
  serializeHistoryJson,
} from "@/lib/report-export"

function historyEntry(
  id: string,
  kind: "synthetic_sample" | "configured_annotations",
): HistoryEntry {
  const isSample = kind === "synthetic_sample"
  const analysis: AnnotationAnalysisSuccess = {
    analysis_mode: "annotation_database",
    reference_build: "GRCh38",
    annotation_dataset: isSample
      ? {
          kind: "synthetic_sample",
          source_name: "GenomeAI synthetic sample set",
          database_version: "synthetic-sample-1.0",
          sample_notice: "SAMPLE DATA, NOT REAL ANNOTATIONS",
        }
      : {
          kind: "configured_annotations",
          source_name: "Configured local annotation database",
          database_version: "fixture-db-1",
          sample_notice: null,
        },
    warnings: [],
    variants: [],
    total_variants_analyzed: 0,
    analysis_summary: "Fixture history entry.",
  }
  return {
    id,
    createdAt: "2026-12-01T00:00:00.000Z",
    referenceBuild: "GRCh38",
    source: isSample ? "synthetic_sample" : "uploaded_file",
    analysis,
  }
}

describe("synthetic PDF export", () => {
  beforeEach(() => {
    captured.text.length = 0
  })

  it("includes the sample warning and never labels fake evidence as ClinVar", () => {
    const entry: HistoryEntry = {
      id: "sample-history",
      createdAt: "2026-12-01T00:00:00.000Z",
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
        variants: [{
          variant_id: "1:2:C>T",
          chromosome: "1",
          position: 2,
          ref: "C",
          alt: "T",
          filters: ["PASS"],
          genotypes: [],
          match_status: "matched",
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
          ml_assessment: null,
        }],
        total_variants_analyzed: 1,
        analysis_summary: "One artificial sample match.",
      },
    }

    exportHistoryPdf([entry])
    const pdfText = captured.text.join("\n")
    expect(pdfText).toContain("SAMPLE DATA, NOT REAL ANNOTATIONS")
    expect(pdfText).toContain("Dataset: GenomeAI synthetic sample set")
    expect(pdfText).toContain("Sample-data warning: SAMPLE DATA, NOT REAL ANNOTATIONS")
    expect(pdfText).toContain("SYNTH-0001")
    expect(pdfText).toContain("synthetic-sample-1.0")
    expect(pdfText).not.toContain("vsynthetic-sample-1.0")
    expect(pdfText).toContain("Synthetic example label (not a real classification)")
    expect(pdfText).not.toContain("ClinVar")
  })

  it("adds the dataset name and sample-data warning to every JSON and CSV history entry", () => {
    const entries = [
      historyEntry("sample-history", "synthetic_sample"),
      historyEntry("configured-history", "configured_annotations"),
    ]

    const json = JSON.parse(serializeHistoryJson(entries)) as Array<{
      dataset_name: string
      sample_data_warning: string
    }>
    expect(json.map(({ dataset_name, sample_data_warning }) => [dataset_name, sample_data_warning])).toEqual([
      ["GenomeAI synthetic sample set", "SAMPLE DATA, NOT REAL ANNOTATIONS"],
      [
        "Configured local annotation database",
        "Not applicable; this entry uses the configured annotation dataset.",
      ],
    ])

    const csv = serializeHistoryCsv(entries)
    expect(csv.split("\r\n")[0]).toContain('"dataset_name","sample_data_warning"')
    expect(csv).toContain('"GenomeAI synthetic sample set","SAMPLE DATA, NOT REAL ANNOTATIONS"')
    expect(csv).toContain(
      '"Configured local annotation database","Not applicable; this entry uses the configured annotation dataset."',
    )
  })
})
