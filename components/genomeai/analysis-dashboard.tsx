"use client"

import { useCallback, useMemo, useState } from "react"
import { Download } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { EvidenceDrawer } from "@/components/genomeai/evidence-drawer"
import { VariantTable } from "@/components/genomeai/variant-table"
import type { AnnotationAnalysisSuccess, AnnotationVariant } from "@/lib/analysis-response"

function countByChromosome(variants: AnnotationVariant[]) {
  const counts = new Map<string, number>()
  for (const variant of variants) {
    counts.set(variant.chromosome, (counts.get(variant.chromosome) ?? 0) + 1)
  }
  return [...counts.entries()].sort(([left], [right]) => {
    const leftValue = Number(left.replace(/^chr/i, ""))
    const rightValue = Number(right.replace(/^chr/i, ""))
    return (Number.isNaN(leftValue) ? 100 : leftValue) - (Number.isNaN(rightValue) ? 100 : rightValue)
  })
}

export function AnalysisDashboard({
  analysis,
  onExportPdf,
}: {
  analysis: AnnotationAnalysisSuccess
  onExportPdf: () => void
}) {
  const [selectedVariant, setSelectedVariant] = useState<AnnotationVariant | null>(null)
  const closeDrawer = useCallback(() => setSelectedVariant(null), [])
  const chromosomeCounts = useMemo(() => countByChromosome(analysis.variants), [analysis.variants])
  const matchedCount = analysis.variants.filter((variant) => variant.match_status === "matched").length
  const unmatchedCount = analysis.variants.length - matchedCount
  const maxChromosomeCount = Math.max(1, ...chromosomeCounts.map(([, count]) => count))

  return (
    <section aria-labelledby="results-heading" className="space-y-6 rounded-xl border bg-card p-5 shadow-sm sm:p-7">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h2 className="text-2xl font-semibold" id="results-heading">Analysis results</h2>
          <p className="mt-1 text-sm text-muted-foreground">{analysis.analysis_summary}</p>
        </div>
        <Button onClick={onExportPdf} variant="outline">
          <Download aria-hidden="true" />
          Export PDF
        </Button>
      </div>

      <Alert>
        <AlertDescription>
          <strong>Research and education prototype, not for clinical use.</strong>{" "}
          {analysis.annotation_dataset.kind === "synthetic_sample" && (
            <>
              <strong>{analysis.annotation_dataset.sample_notice}</strong>{" "}
              {analysis.annotation_dataset.source_name} {analysis.annotation_dataset.database_version}.{" "}
              These records and coordinates are artificial and do not represent a real person or real GRCh38 loci.{" "}
            </>
          )}
          Unmatched variants are not classified as benign and a missing match does not rule out a condition.
        </AlertDescription>
      </Alert>

      {analysis.warnings.length > 0 && (
        <Alert role="status">
          <AlertDescription>
            <strong>VCF/reference warnings</strong>
            <ul className="mt-1 list-disc pl-5">
              {analysis.warnings.map((warning, index) => <li key={`${warning}-${index}`}>{warning}</li>)}
            </ul>
          </AlertDescription>
        </Alert>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <section aria-labelledby="match-status-summary" className="rounded-md border p-4">
          <h3 className="font-semibold" id="match-status-summary">Counts by local match status</h3>
          <dl className="mt-3 space-y-3">
            <div className="flex justify-between gap-4">
              <dt>Matched local evidence</dt><dd className="font-semibold">{matchedCount}</dd>
            </div>
            <div className="flex justify-between gap-4">
              <dt>Not in local annotation set</dt><dd className="font-semibold">{unmatchedCount}</dd>
            </div>
          </dl>
        </section>
        <section aria-labelledby="chromosome-summary" className="rounded-md border p-4">
          <h3 className="font-semibold" id="chromosome-summary">Variant records per chromosome</h3>
          {chromosomeCounts.length === 0 ? (
            <p className="mt-3 text-sm text-muted-foreground">No chromosome counts to display.</p>
          ) : (
            <ul aria-label="Variants per chromosome" className="mt-3 space-y-2">
              {chromosomeCounts.map(([chromosome, count]) => (
                <li className="grid grid-cols-[4rem_1fr_2rem] items-center gap-2 text-sm" key={chromosome}>
                  <span>chr{chromosome}</span>
                  <span aria-hidden="true" className="h-3 rounded bg-muted">
                    <span
                      className="block h-3 rounded bg-primary"
                      style={{ width: `${(count / maxChromosomeCount) * 100}%` }}
                    />
                  </span>
                  <span className="text-right">{count}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <VariantTable onSelect={setSelectedVariant} variants={analysis.variants} />
      <EvidenceDrawer onClose={closeDrawer} variant={selectedVariant} />
    </section>
  )
}
