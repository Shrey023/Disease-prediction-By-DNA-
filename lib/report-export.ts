import jsPDF from "jspdf"
import type {
  AnnotationAnalysisSuccess,
  GenomeBuild,
} from "@/lib/analysis-response"
import type { HistoryEntry, SuccessfulAnalysis } from "@/lib/local-history"

const DISCLAIMER =
  "Research and education prototype, not for clinical use. This report is not a diagnosis and does not provide medical advice."

function downloadBlob(name: string, content: BlobPart, type: string): void {
  const url = URL.createObjectURL(new Blob([content], { type }))
  const link = document.createElement("a")
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}

function csvCell(value: unknown): string {
  const text = value === null || value === undefined ? "" : String(value)
  return `"${text.replace(/"/g, '""')}"`
}

function analysisRows(analysis: SuccessfulAnalysis): Array<Record<string, string | number>> {
  if (analysis.analysis_mode !== "annotation_database") {
    return analysis.pathogenic_variants.map((variant) => ({
      variant: variant.variant,
      chromosome: variant.chromosome,
      position: variant.position,
      match_status: "synthetic_demo",
      clinvar_label: "",
      review_status: "",
      gnomad_af: "",
      model_version: "",
      research_score: "",
      shap_contributions: "",
    }))
  }
  return analysis.variants.map((variant) => {
    const matched = variant.match_status === "matched" ? variant : null
    const scored = variant.match_status === "not_in_local_annotation_set" &&
      variant.ml_assessment?.status === "scored"
      ? variant.ml_assessment
      : null
    return {
      variant: variant.variant_id,
      chromosome: variant.chromosome,
      position: variant.position,
      match_status: variant.match_status,
      clinvar_label: matched?.evidence.clinvar
        .map((item) => item.clinical_significance_reported ?? "")
        .join("; ") ?? "",
      review_status: matched?.evidence.clinvar
        .map((item) => item.review_status ?? "")
        .join("; ") ?? "",
      gnomad_af: matched?.evidence.gnomad?.allele_frequency ?? "",
      model_version: scored?.model_version ?? "",
      research_score: scored?.pathogenic_probability ?? "",
      shap_contributions: scored?.feature_contributions
        .map((item) => `${item.feature_name}:${item.contribution}`)
        .join("; ") ?? "",
    }
  })
}

export function exportHistoryJson(entries: HistoryEntry[]): void {
  downloadBlob(
    "genomeai-local-history.json",
    JSON.stringify(entries, null, 2),
    "application/json",
  )
}

export function exportHistoryCsv(entries: HistoryEntry[]): void {
  const columns = [
    "created_at",
    "reference_build",
    "input_source",
    "analysis_mode",
    "variant",
    "chromosome",
    "position",
    "match_status",
    "clinvar_label",
    "review_status",
    "gnomad_af",
    "model_version",
    "research_score",
    "shap_contributions",
  ]
  const lines = entries.flatMap((entry) =>
    analysisRows(entry.analysis).map((row) =>
      [
        entry.createdAt,
        entry.referenceBuild,
        entry.source,
        entry.analysis.analysis_mode,
        ...columns.slice(4).map((column) => row[column] ?? ""),
      ]
        .map(csvCell)
        .join(","),
    ),
  )
  downloadBlob(
    "genomeai-local-history.csv",
    [columns.map(csvCell).join(","), ...lines].join("\r\n"),
    "text/csv;charset=utf-8",
  )
}

function writeWrapped(
  document: jsPDF,
  text: string,
  x: number,
  cursor: { y: number },
): void {
  const lines = document.splitTextToSize(text, 175) as string[]
  for (const line of lines) {
    if (cursor.y > 275) {
      document.addPage()
      cursor.y = 18
    }
    document.text(line, x, cursor.y)
    cursor.y += 6
  }
}

function annotationVersionLines(
  analysis: AnnotationAnalysisSuccess,
): string[] {
  const versions = new Set<string>()
  for (const variant of analysis.variants) {
    if (variant.match_status !== "matched") continue
    for (const record of variant.evidence.clinvar) {
      versions.add(`ClinVar: ${record.database_version}`)
    }
    if (variant.evidence.gnomad) {
      versions.add(`gnomAD: ${variant.evidence.gnomad.database_version}`)
    }
  }
  return versions.size > 0 ? [...versions] : ["No source version was returned for these records."]
}

function modelVersion(analysis: SuccessfulAnalysis): string {
  if (analysis.analysis_mode !== "annotation_database") {
    return "Not available; synthetic demo only."
  }
  const scored = analysis.variants.find(
    (variant) =>
      variant.match_status === "not_in_local_annotation_set" &&
      variant.ml_assessment?.status === "scored",
  )
  return scored?.match_status === "not_in_local_annotation_set" &&
    scored.ml_assessment?.status === "scored"
    ? scored.ml_assessment.model_version
    : "No model score was produced."
}

function writeAnalysis(
  document: jsPDF,
  analysis: SuccessfulAnalysis,
  build: GenomeBuild,
  source: HistoryEntry["source"],
  createdAt: string,
  cursor: { y: number },
): void {
  document.setFontSize(15)
  writeWrapped(document, `Analysis from ${new Date(createdAt).toLocaleString()}`, 18, cursor)
  document.setFontSize(10)
  writeWrapped(document, `Mode: ${analysis.analysis_mode}`, 18, cursor)
  if (source === "synthetic_sample") {
    writeWrapped(document, "Input source: synthetic sample VCF with artificial records.", 18, cursor)
  }
  writeWrapped(document, `Reference build: ${build}`, 18, cursor)
  writeWrapped(document, `Model version: ${modelVersion(analysis)}`, 18, cursor)
  writeWrapped(document, "Method: normalized small-variant lookup against configured local annotations. Unmatched-only research scores are separate from source evidence.", 18, cursor)
  writeWrapped(document, "Data versions:", 18, cursor)
  if (analysis.analysis_mode === "annotation_database") {
    for (const version of annotationVersionLines(analysis)) {
      writeWrapped(document, `- ${version}`, 24, cursor)
    }
    for (const variant of analysis.variants) {
      if (variant.match_status === "matched") {
        writeWrapped(
          document,
          `${variant.variant_id}: ${variant.evidence.clinvar.map((record) =>
            `ClinVar record ${record.record_id} (${record.database_version}) label ${
              record.clinical_significance_reported ?? "not reported"
            }, review status ${record.review_status ?? "not reported"}: ${record.explanation}`
          ).join(" ")}`,
          18,
          cursor,
        )
        if (variant.evidence.gnomad) {
          writeWrapped(
            document,
            `gnomAD record ${variant.evidence.gnomad.record_id} (${variant.evidence.gnomad.database_version}), global AF ${
              variant.evidence.gnomad.allele_frequency ?? "not reported"
            }: ${variant.evidence.gnomad.explanation}`,
            18,
            cursor,
          )
        }
      } else {
        writeWrapped(document, `${variant.variant_id}: not in the local annotation set.`, 18, cursor)
        if (variant.ml_assessment?.status === "scored") {
          writeWrapped(
            document,
            `Research prototype score (${variant.ml_assessment.model_version}): ${(variant.ml_assessment.pathogenic_probability * 100).toFixed(1)}%. SHAP contributions describe the underlying classifier before Platt calibration, not the calibrated probability. Contributions: ${variant.ml_assessment.feature_contributions
              .map((item) => `${item.feature_name} ${item.contribution.toFixed(4)} (${item.direction.replace(/_/g, " ")})`)
              .join("; ")}`,
            24,
            cursor,
          )
        }
      }
    }
  } else {
    writeWrapped(document, "Synthetic sample/demo output. No real-data model evaluation is represented.", 18, cursor)
    for (const variant of analysis.pathogenic_variants) {
      writeWrapped(
        document,
        `${variant.variant}: ${variant.description}`,
        18,
        cursor,
      )
    }
  }
  writeWrapped(document, "Limitations: local annotation coverage is incomplete; absence from the local set does not establish a benign result. Model outputs are research-only and are not clinically validated.", 18, cursor)
  writeWrapped(document, DISCLAIMER, 18, cursor)
}

export function exportHistoryPdf(entries: HistoryEntry[]): void {
  const document = new jsPDF()
  const cursor = { y: 18 }
  document.setFontSize(19)
  writeWrapped(document, "GenomeAI local analysis history", 18, cursor)
  document.setFontSize(10)
  writeWrapped(document, "Generated locally from browser history. Uploaded VCF files are not included.", 18, cursor)
  for (const entry of entries) {
    if (cursor.y > 245) {
      document.addPage()
      cursor.y = 18
    }
    writeAnalysis(
      document,
      entry.analysis,
      entry.referenceBuild,
      entry.source,
      entry.createdAt,
      cursor,
    )
    cursor.y += 8
  }
  document.save("genomeai-local-history.pdf")
}

export function createHistoryEntry(
  analysis: SuccessfulAnalysis,
  referenceBuild: GenomeBuild,
  source: HistoryEntry["source"],
): HistoryEntry {
  return {
    id: crypto.randomUUID(),
    createdAt: new Date().toISOString(),
    referenceBuild,
    source,
    analysis,
  }
}

export function isSuccessfulAnalysis(
  response: { analysis_mode: string },
): response is SuccessfulAnalysis {
  return (
    response.analysis_mode === "annotation_database" ||
    response.analysis_mode === "python_ml_demo" ||
    response.analysis_mode === "heuristic_fallback"
  )
}
