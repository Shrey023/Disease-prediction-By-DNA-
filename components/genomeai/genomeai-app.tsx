"use client"

import Link from "next/link"
import { useCallback, useEffect, useState } from "react"
import { AlertTriangle, Dna } from "lucide-react"
import { AnalysisDashboard } from "@/components/genomeai/analysis-dashboard"
import { ErrorState } from "@/components/genomeai/error-state"
import { LocalHistory } from "@/components/genomeai/local-history"
import {
  UploadForm,
  type DemoFixture,
  type SelectedSource,
} from "@/components/genomeai/upload-form"
import { Button } from "@/components/ui/button"
import type {
  AnalysisError,
  AnalysisResponse,
  GenomeBuild,
  JobStage,
} from "@/lib/analysis-response"
import {
  isAnalysisError,
  parseAnalysisResponse,
  parseJobAccepted,
  parseJobStatus,
} from "@/lib/analysis-response"
import {
  clearHistory,
  listHistory,
  saveHistory,
  type HistoryEntry,
} from "@/lib/local-history"
import {
  createHistoryEntry,
  exportHistoryPdf,
  isSuccessfulAnalysis,
} from "@/lib/report-export"
import { validateUploadFile } from "@/lib/file-validation"

const STAGE_LABELS: Record<JobStage, string> = {
  validating: "Validating upload",
  parsing: "Parsing VCF",
  normalizing: "Normalizing variants",
  annotating: "Checking local annotations",
  scoring: "Scoring unmatched variants",
  completed: "Analysis complete",
  failed: "Analysis failed",
}

function isResponseError(payload: unknown, fallback: string): AnalysisError {
  try {
    const response = parseAnalysisResponse(payload)
    if (isAnalysisError(response)) return response
  } catch {
    // Use the typed fallback when the service did not return an analysis error envelope.
  }
  return { error_code: "INVALID_REQUEST", message: fallback }
}

export function GenomeAIApp() {
  const [file, setFile] = useState<File | null>(null)
  const [source, setSource] = useState<SelectedSource | null>(null)
  const [referenceBuild, setReferenceBuild] = useState<GenomeBuild>("GRCh38")
  const [consented, setConsented] = useState(false)
  const [busy, setBusy] = useState(false)
  const [loadingDemo, setLoadingDemo] = useState(false)
  const [analysis, setAnalysis] = useState<Extract<AnalysisResponse, { analysis_mode: string }> | null>(null)
  const [error, setError] = useState<AnalysisError | null>(null)
  const [progress, setProgress] = useState<{ stage: JobStage; processed: number } | null>(null)
  const [history, setHistory] = useState<HistoryEntry[]>([])
  const [historyLoading, setHistoryLoading] = useState(true)
  const [historyError, setHistoryError] = useState("")

  const refreshHistory = useCallback(async () => {
    try {
      setHistory(await listHistory())
      setHistoryError("")
    } catch (historyReadError) {
      setHistoryError(
        historyReadError instanceof Error
          ? historyReadError.message
          : "Local history could not be read.",
      )
    } finally {
      setHistoryLoading(false)
    }
  }, [])

  useEffect(() => {
    void refreshHistory()
  }, [refreshHistory])

  const selectFile = async (selected: File, selectedSource: SelectedSource) => {
    setError(null)
    setAnalysis(null)
    setProgress(null)
    const validationError = await validateUploadFile(selected)
    if (validationError) {
      setFile(null)
      setSource(null)
      setError(validationError)
      return
    }
    setFile(selected)
    setSource(selectedSource)
  }

  const loadDemo = async (fixture: DemoFixture) => {
    setLoadingDemo(true)
    setError(null)
    setReferenceBuild("GRCh38")
    const fixtures: Record<DemoFixture, { path: string; filename: string }> = {
      matching: {
        path: "/demo/sample-synthetic.vcf",
        filename: "sample-synthetic.vcf",
      },
      unmatched: {
        path: "/demo/sample-unmatched-synthetic.vcf",
        filename: "sample-unmatched-synthetic.vcf",
      },
      multi_allelic: {
        path: "/demo/sample-multiallelic-synthetic.vcf",
        filename: "sample-multiallelic-synthetic.vcf",
      },
      malformed: {
        path: "/demo/sample-malformed-synthetic.vcf",
        filename: "sample-malformed-synthetic.vcf",
      },
      gzip: {
        path: "/demo/sample-synthetic.vcf.gz",
        filename: "sample-synthetic.vcf.gz",
      },
    }
    const selectedFixture = fixtures[fixture]
    try {
      const response = await fetch(selectedFixture.path, { cache: "no-store" })
      if (!response.ok) {
        setError({
          error_code: "INVALID_REQUEST",
          message: "The bundled synthetic sample could not be loaded.",
        })
        return
      }
      const sample = new File([await response.blob()], selectedFixture.filename, {
        type: selectedFixture.filename.endsWith(".gz") ? "application/gzip" : "text/vcf",
      })
      await selectFile(sample, "synthetic_sample")
    } catch {
      setError({
        error_code: "INVALID_REQUEST",
        message: "The bundled synthetic sample could not be loaded.",
      })
    } finally {
      setLoadingDemo(false)
    }
  }

  const runAnalysis = async () => {
    if (!file || !consented || busy) return
    setBusy(true)
    setError(null)
    setAnalysis(null)
    setProgress({ stage: "validating", processed: 0 })
    const formData = new FormData()
    formData.append("file", file)
    formData.append("reference_build", referenceBuild)
    if (source === "synthetic_sample") {
      formData.append("annotation_dataset", "synthetic_sample")
    }
    let jobId: string | null = null
    let accessToken: string | null = null

    try {
      const submission = await fetch("/api/analyze", { method: "POST", body: formData })
      const submissionPayload: unknown = await submission.json()
      if (!submission.ok) {
        setError(isResponseError(submissionPayload, "The analysis request could not be submitted."))
        return
      }

      const accepted = parseJobAccepted(submissionPayload)
      jobId = accepted.job_id
      accessToken = accepted.access_token
      let completed = false
      for (let poll = 0; poll < 480; poll += 1) {
        await new Promise((resolve) => setTimeout(resolve, 750))
        const statusResponse = await fetch(`/api${accepted.status_url}`, {
          cache: "no-store",
          headers: { "x-job-token": accepted.access_token },
        })
        const statusPayload: unknown = await statusResponse.json()
        if (!statusResponse.ok) {
          setError(isResponseError(statusPayload, "Could not read the analysis job status."))
          return
        }
        const status = parseJobStatus(statusPayload)
        setProgress({ stage: status.stage, processed: status.processed_variants })
        if (status.state === "completed" || status.state === "failed") {
          completed = true
          break
        }
      }
      if (!completed) {
        setError({
          error_code: "INVALID_REQUEST",
          message: "The analysis job did not finish before the polling time limit.",
        })
        return
      }

      const resultResponse = await fetch(`/api${accepted.result_url}`, {
        cache: "no-store",
        headers: { "x-job-token": accepted.access_token },
      })
      const resultPayload: unknown = await resultResponse.json()
      const result = parseAnalysisResponse(resultPayload)
      if (!resultResponse.ok || isAnalysisError(result)) {
        setError(
          isAnalysisError(result)
            ? result
            : { error_code: "INVALID_REQUEST", message: "The analysis result could not be read." },
        )
        return
      }
      if (!isSuccessfulAnalysis(result)) {
        setError({ error_code: "INVALID_REQUEST", message: "The service returned an unsupported result type." })
        return
      }
      setAnalysis(result)
      const entry = createHistoryEntry(result, referenceBuild, source ?? "uploaded_file")
      try {
        await saveHistory(entry)
        await refreshHistory()
      } catch (historyWriteError) {
        setHistoryError(
          historyWriteError instanceof Error
            ? `Analysis completed, but local history could not be saved: ${historyWriteError.message}`
            : "Analysis completed, but local history could not be saved.",
        )
      }
    } catch (requestError) {
      setError({
        error_code: "PYTHON_FAILED",
        message: requestError instanceof Error
          ? requestError.message
          : "The local analysis service could not complete the request.",
      })
    } finally {
      if (jobId && accessToken) {
        try {
          await fetch(`/api/jobs/${encodeURIComponent(jobId)}`, {
            method: "DELETE",
            headers: { "x-job-token": accessToken },
          })
        } catch {
          setHistoryError("Analysis finished, but the service could not confirm job cleanup.")
        }
      }
      setBusy(false)
    }
  }

  const restoreHistory = (entry: HistoryEntry) => {
    setFile(null)
    setSource(entry.source)
    setReferenceBuild(entry.referenceBuild)
    setAnalysis(entry.analysis)
    setError(null)
    setProgress(null)
  }

  const deleteAllHistory = async () => {
    await clearHistory()
    setHistory([])
    setHistoryError("")
    setFile(null)
    setSource(null)
    setAnalysis(null)
    setError(null)
    setProgress(null)
    setConsented(false)
  }

  const exportCurrentPdf = () => {
    if (!analysis || !isSuccessfulAnalysis(analysis)) return
    const entry = createHistoryEntry(analysis, referenceBuild, source ?? "uploaded_file")
    exportHistoryPdf([entry])
  }

  const isAnnotationAnalysis = analysis?.analysis_mode === "annotation_database"

  return (
    <main className="min-h-screen bg-background">
      <header className="border-b bg-card">
        <div className="container mx-auto flex max-w-6xl flex-col gap-3 px-4 py-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3">
            <Dna aria-hidden="true" className="h-8 w-8 text-primary" />
            <div>
              <h1 className="text-2xl font-bold">GenomeAI</h1>
              <p className="text-sm text-muted-foreground">Research and education prototype, not for clinical use.</p>
            </div>
          </div>
          <nav aria-label="Main navigation">
            <Link className="rounded px-3 py-2 text-sm font-medium underline underline-offset-4 focus-visible:outline" href="/methods">
              Model and Methods
            </Link>
          </nav>
        </div>
      </header>

      <div className="container mx-auto max-w-6xl space-y-6 px-4 py-7">
        <section className="rounded-md border border-warning/40 bg-warning/10 p-4 text-sm">
          <p className="flex items-start gap-2 font-semibold">
            <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
            Research and education prototype, not for clinical use.
          </p>
          <p className="mt-1 text-muted-foreground">
            This tool does not diagnose disease or provide medical advice. No real-data training/evaluation run is
            documented; scores, when available, are experimental and must not replace source records.
          </p>
        </section>

        <UploadForm
          busy={busy}
          consented={consented}
          file={file}
          loadingDemo={loadingDemo}
          onAnalyze={() => void runAnalysis()}
          onConsentChange={setConsented}
          onLoadDemo={(fixture) => void loadDemo(fixture)}
          onReferenceBuildChange={(build) => {
            setReferenceBuild(build)
            setAnalysis(null)
            setError(null)
          }}
          onSelectFile={(selected, selectedSource) => void selectFile(selected, selectedSource)}
          referenceBuild={referenceBuild}
          source={source}
        />

        {busy && progress && (
          <section aria-live="polite" className="rounded-lg border bg-card p-5" role="status">
            <h2 className="font-semibold">{STAGE_LABELS[progress.stage]}</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              Backend reports {progress.processed} variant record(s) processed. No estimated percentage is shown.
            </p>
          </section>
        )}
        {error && <ErrorState error={error} onDismiss={() => setError(null)} />}

        {analysis && isAnnotationAnalysis && (
          <AnalysisDashboard
            analysis={analysis}
            onExportPdf={exportCurrentPdf}
          />
        )}
        {analysis && !isAnnotationAnalysis && (
          <section aria-labelledby="demo-results-heading" className="space-y-4 rounded-xl border bg-card p-5">
            <h2 className="text-xl font-semibold" id="demo-results-heading">Demo output</h2>
            <p className="text-sm text-muted-foreground">{analysis.analysis_summary}</p>
            <p className="rounded-md border border-primary/30 bg-primary/5 p-3 text-sm font-medium">
              {source === "synthetic_sample"
                ? "Synthetic sample VCF — artificial data only."
                : "Heuristic/demo output only; not source-backed genomic evidence."}
            </p>
            {analysis.pathogenic_variants.length === 0 ? (
              <p className="rounded-md border border-dashed p-5 text-center text-sm text-muted-foreground">
                No variants matched the limited demo list. This does not rule out any condition.
              </p>
            ) : (
              <ul className="divide-y rounded-md border">
                {analysis.pathogenic_variants.map((variant) => (
                  <li className="p-3" key={variant.id}>
                    <p className="font-mono">{variant.variant} · chr{variant.chromosome}:{variant.position}</p>
                    <p className="mt-1 text-sm text-muted-foreground">{variant.description}</p>
                  </li>
                ))}
              </ul>
            )}
            <Button onClick={exportCurrentPdf} variant="outline">Export PDF</Button>
          </section>
        )}

        {analysis && isAnnotationAnalysis && analysis.variants.length === 0 && (
          <p className="sr-only" role="status">Analysis completed with no variant records.</p>
        )}

        {historyError && <p className="text-sm text-destructive" role="alert">{historyError}</p>}
        <LocalHistory
          disabled={busy}
          entries={history}
          loading={historyLoading}
          onDeleteAll={deleteAllHistory}
          onRestore={restoreHistory}
        />
      </div>
    </main>
  )
}
