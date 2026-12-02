"use client"

import { useEffect, useRef } from "react"
import type { AnnotationVariant } from "@/lib/analysis-response"

export function EvidenceDrawer({
  variant,
  onClose,
}: {
  variant: AnnotationVariant | null
  onClose: () => void
}) {
  const closeButton = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!variant) return
    const previousFocus = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null
    closeButton.current?.focus()
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose()
      if (event.key === "Tab") {
        event.preventDefault()
        closeButton.current?.focus()
      }
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => {
      window.removeEventListener("keydown", handleKeyDown)
      previousFocus?.focus()
    }
  }, [onClose, variant])

  if (!variant) return null

  return (
    <div
      aria-labelledby="evidence-title"
      aria-modal="true"
      className="fixed inset-0 z-[60] flex justify-end bg-black/50"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
      role="dialog"
    >
      <section className="h-full w-full max-w-xl overflow-y-auto border-l bg-background p-5 shadow-xl sm:p-8">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-sm text-muted-foreground">Variant evidence</p>
            <h2 className="mt-1 font-mono text-lg font-semibold" id="evidence-title">
              chr{variant.chromosome}:{variant.position} {variant.ref}&gt;{variant.alt}
            </h2>
          </div>
          <button
            className="min-h-10 rounded-md border bg-background px-4 py-2 text-sm font-medium hover:bg-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-ring"
            onClick={onClose}
            ref={closeButton}
            type="button"
          >
            Close
          </button>
        </div>

        {variant.match_status === "matched" ? (
          <div className="mt-6 space-y-4">
            <p className="rounded-md border p-3 text-sm">
              Matched local evidence. Source labels below are shown as reported and are not clinical interpretations.
            </p>
            {variant.evidence.dataset_kind === "synthetic_sample" ? (
              <>
                <p className="rounded-md border border-primary/40 bg-primary/5 p-3 text-sm font-semibold">
                  SAMPLE DATA, NOT REAL ANNOTATIONS
                </p>
                {variant.evidence.records.map((record) => (
                  <article className="space-y-2 rounded-md border p-4" key={record.record_id}>
                    <h3 className="font-semibold">Synthetic sample annotation</h3>
                    <dl className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-[10rem_1fr]">
                      <dt className="font-medium">Source</dt><dd>{record.source_name}</dd>
                      <dt className="font-medium">Record ID</dt><dd>{record.record_id}</dd>
                      <dt className="font-medium">Database version</dt><dd>{record.database_version}</dd>
                      <dt className="font-medium">Synthetic example label</dt><dd>{record.clinical_significance_reported}</dd>
                      <dt className="font-medium">Review status</dt><dd>{record.review_status}</dd>
                      <dt className="font-medium">Explanation</dt><dd>{record.explanation}</dd>
                    </dl>
                  </article>
                ))}
              </>
            ) : (
              <>
                {variant.evidence.clinvar.map((record) => (
                  <article className="space-y-2 rounded-md border p-4" key={`${record.record_id}-${record.database_version}`}>
                    <h3 className="font-semibold">ClinVar evidence</h3>
                    <dl className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-[10rem_1fr]">
                      <dt className="font-medium">Source</dt><dd>{record.source_name}</dd>
                      <dt className="font-medium">Record ID</dt><dd>{record.record_id}</dd>
                      <dt className="font-medium">Database version</dt><dd>{record.database_version}</dd>
                      <dt className="font-medium">Verbatim source label</dt><dd>{record.clinical_significance_reported ?? "Not provided"}</dd>
                      <dt className="font-medium">Review status</dt><dd>{record.review_status ?? "Not provided"}</dd>
                      {record.conflicting && (
                        <><dt className="font-medium">Conflict note</dt><dd>Source records report conflicting interpretations.</dd></>
                      )}
                      <dt className="font-medium">Explanation</dt><dd>{record.explanation}</dd>
                    </dl>
                  </article>
                ))}
                {variant.evidence.gnomad && (
                  <article className="space-y-2 rounded-md border p-4 text-sm">
                    <h3 className="font-semibold">gnomAD frequency evidence</h3>
                    <dl className="grid grid-cols-1 gap-2 sm:grid-cols-[10rem_1fr]">
                      <dt className="font-medium">Source</dt><dd>{variant.evidence.gnomad.source_name}</dd>
                      <dt className="font-medium">Record ID</dt><dd>{variant.evidence.gnomad.record_id}</dd>
                      <dt className="font-medium">Database version</dt><dd>{variant.evidence.gnomad.database_version}</dd>
                      <dt className="font-medium">Global allele frequency</dt>
                      <dd>{variant.evidence.gnomad.allele_frequency ?? "Not reported"}</dd>
                      <dt className="font-medium">Explanation</dt><dd>{variant.evidence.gnomad.explanation}</dd>
                    </dl>
                  </article>
                )}
              </>
            )}
          </div>
        ) : (
          <div className="mt-6 space-y-4">
            <p className="rounded-md border border-dashed p-4 text-sm">
              This variant is <strong>not in the local annotation set</strong>. That does not establish a benign result.
            </p>
            {variant.ml_assessment?.status === "scored" ? (
              <section aria-labelledby="research-score-heading" className="space-y-3 rounded-md border-2 border-primary/40 bg-primary/5 p-4">
                <h3 className="font-semibold" id="research-score-heading">Research prototype score — not for clinical use</h3>
                <p className="text-sm">
                  Model-estimated probability for the pathogenic/likely pathogenic training class:{" "}
                  {(variant.ml_assessment.pathogenic_probability * 100).toFixed(1)}%.
                  This does not override ClinVar and is not a clinical classification.
                </p>
                <p className="break-all text-xs text-muted-foreground">
                  Model {variant.ml_assessment.model_version}; manifest SHA-256 {variant.ml_assessment.data_manifest_sha256}
                </p>
                <p className="text-sm">{variant.ml_assessment.explanation}</p>
                <div>
                  <h4 className="text-sm font-semibold">SHAP contributions</h4>
                  <p className="mb-2 text-xs text-muted-foreground">
                    These contributions describe the underlying classifier before Platt calibration; they do not explain
                    the calibrated probability as additive values.
                  </p>
                  <ul className="space-y-2">
                    {variant.ml_assessment.feature_contributions.map((item) => {
                      const magnitude = Math.min(100, Math.abs(item.contribution) * 100)
                      return (
                        <li className="rounded bg-background p-2" key={item.feature_name}>
                          <div className="flex justify-between gap-3 text-xs">
                            <span>{item.feature_name}</span>
                            <span>{item.direction.replace(/_/g, " ")} ({item.contribution.toFixed(4)})</span>
                          </div>
                          <div aria-hidden="true" className="mt-1 h-2 rounded bg-muted">
                            <div
                              className={`h-2 rounded ${item.direction === "toward_pathogenic_class" ? "bg-orange-700" : item.direction === "toward_benign_class" ? "bg-blue-800" : "bg-gray-600"}`}
                              style={{ width: `${magnitude}%` }}
                            />
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                </div>
              </section>
            ) : (
              <p className="text-sm text-muted-foreground">
                No research prototype score was produced:{" "}
                {variant.ml_assessment?.status === "not_scored"
                  ? variant.ml_assessment.reason
                  : "no model assessment is available."}
              </p>
            )}
          </div>
        )}
      </section>
    </div>
  )
}
