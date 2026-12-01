"use client"

import { useEffect, useMemo, useState } from "react"
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts"
import { z } from "zod"
import { Alert, AlertDescription } from "@/components/ui/alert"

const metricSetSchema = z.object({
  roc_auc: z.number().optional(),
  pr_auc: z.number().optional(),
  f1: z.number().optional(),
  mcc: z.number().optional(),
  brier_score: z.number().optional(),
  confusion_matrix: z.array(z.array(z.number())).optional(),
  calibration_curve: z.object({
    fraction_of_positives: z.array(z.number()).optional(),
    mean_predicted_probability: z.array(z.number()).optional(),
  }).passthrough().optional(),
}).passthrough()

const evaluationReportSchema = z.object({
  generated_at: z.string().optional(),
  model_version: z.string().optional(),
  reference_build: z.string().optional(),
  selected_model: z.string().optional(),
  data_manifest_sha256: z.string().optional(),
  model_comparison: z.record(z.object({
    calibrated: z.boolean().optional(),
    mean_grouped_cv_roc_auc: z.number().nullable().optional(),
    test_metrics: metricSetSchema.optional(),
  }).passthrough()),
}).passthrough()

type EvaluationReport = z.infer<typeof evaluationReportSchema>
type ModelResult = z.infer<typeof metricSetSchema>

type EvaluationState =
  | { kind: "loading" }
  | { kind: "not_available"; message: string }
  | { kind: "error"; message: string }
  | { kind: "ready"; report: EvaluationReport }

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

function parseEvaluationReport(value: unknown): EvaluationReport | null {
  const parsed = evaluationReportSchema.safeParse(value)
  return parsed.success ? parsed.data : null
}

function safeMetric(value: number | undefined): string {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(3) : "Not reported"
}

export function MethodsDashboard() {
  const [state, setState] = useState<EvaluationState>({ kind: "loading" })

  useEffect(() => {
    let active = true
    fetch("/api/evaluation", { cache: "no-store" })
      .then(async (response) => {
        const payload: unknown = await response.json()
        if (response.status === 404 && isRecord(payload)) {
          return {
            kind: "not_available" as const,
            message: typeof payload.message === "string" ? payload.message : "No evaluation run is available yet.",
          }
        }
        if (!response.ok) {
          return {
            kind: "error" as const,
            message: isRecord(payload) && typeof payload.message === "string"
              ? payload.message
              : "Could not load the saved evaluation report.",
          }
        }
        const report = parseEvaluationReport(payload)
        return report
          ? { kind: "ready" as const, report }
          : { kind: "error" as const, message: "The saved evaluation report has an unsupported shape." }
      })
      .catch(() => ({
        kind: "error" as const,
        message: "The local analysis service could not be reached to read evaluation output.",
      }))
      .then((nextState) => {
        if (active) setState(nextState)
      })
    return () => {
      active = false
    }
  }, [])

  const selectedMetrics = useMemo(() => {
    if (state.kind !== "ready") return null
    return state.report.model_comparison[state.report.selected_model ?? ""]?.test_metrics ?? null
  }, [state])

  if (state.kind === "loading") {
    return <p aria-live="polite">Checking for a saved evaluation run...</p>
  }
  if (state.kind === "not_available") {
    return (
      <section aria-labelledby="no-evaluation-heading" className="rounded-xl border bg-card p-6">
        <h2 className="text-xl font-semibold" id="no-evaluation-heading">No evaluation run yet</h2>
        <p className="mt-2 text-sm text-muted-foreground">{state.message}</p>
        <p className="mt-2 text-sm text-muted-foreground">
          No evaluation figures or performance metrics are shown until an actual evaluation report exists.
        </p>
      </section>
    )
  }
  if (state.kind === "error") {
    return <p className="rounded-md border border-destructive p-4 text-sm" role="alert">{state.message}</p>
  }

  const report = state.report
  const calibration = selectedMetrics?.calibration_curve
  const calibrationRows = calibration?.mean_predicted_probability?.map((probability, index) => ({
    predicted: probability,
    observed: calibration.fraction_of_positives?.[index],
  })).filter((row) => typeof row.observed === "number") ?? []
  const confusion = selectedMetrics?.confusion_matrix

  return (
    <div className="space-y-6">
      <section aria-labelledby="evaluation-run-heading" className="rounded-xl border bg-card p-5">
        <h2 className="text-xl font-semibold" id="evaluation-run-heading">Saved evaluation run</h2>
        <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
          <div><dt className="font-medium">Model version</dt><dd>{report.model_version ?? "Not recorded"}</dd></div>
          <div><dt className="font-medium">Selected model</dt><dd>{report.selected_model ?? "Not recorded"}</dd></div>
          <div><dt className="font-medium">Reference build</dt><dd>{report.reference_build ?? "Not recorded"}</dd></div>
          <div><dt className="font-medium">Evaluation generated</dt><dd>{report.generated_at ?? "Not recorded"}</dd></div>
        </dl>
        {report.data_manifest_sha256 && (
          <p className="mt-3 break-all text-xs text-muted-foreground">
            Data manifest SHA-256: {report.data_manifest_sha256}
          </p>
        )}
      </section>

      <section aria-labelledby="model-metrics-heading" className="rounded-xl border bg-card p-5">
        <h2 className="text-xl font-semibold" id="model-metrics-heading">Metrics reported by the evaluation run</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Values are read from the saved report; no client-side estimates or placeholder numbers are used.
        </p>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[35rem] text-left text-sm">
            <caption className="sr-only">Saved model comparison evaluation metrics</caption>
            <thead><tr className="border-b">
              <th className="p-2" scope="col">Model</th>
              <th className="p-2" scope="col">ROC-AUC</th>
              <th className="p-2" scope="col">PR-AUC</th>
              <th className="p-2" scope="col">F1</th>
              <th className="p-2" scope="col">MCC</th>
              <th className="p-2" scope="col">Brier</th>
            </tr></thead>
            <tbody>
              {Object.entries(report.model_comparison).map(([name, result]) => (
                <tr className="border-b" key={name}>
                  <th className="p-2 font-medium" scope="row">{name}</th>
                  <td className="p-2">{safeMetric(result.test_metrics?.roc_auc)}</td>
                  <td className="p-2">{safeMetric(result.test_metrics?.pr_auc)}</td>
                  <td className="p-2">{safeMetric(result.test_metrics?.f1)}</td>
                  <td className="p-2">{safeMetric(result.test_metrics?.mcc)}</td>
                  <td className="p-2">{safeMetric(result.test_metrics?.brier_score)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        <section aria-labelledby="roc-pr-heading" className="rounded-xl border bg-card p-5">
          <h2 className="text-lg font-semibold" id="roc-pr-heading">ROC and precision-recall figures</h2>
          <p className="mt-2 text-sm text-muted-foreground">
            The current evaluation artifact stores ROC-AUC and PR-AUC summary values but not threshold-level curve
            coordinates. Curves cannot be rendered faithfully from those summary values, so no ROC or PR curve is
            fabricated here.
          </p>
        </section>
        <section aria-labelledby="calibration-heading" className="rounded-xl border bg-card p-5">
          <h2 className="text-lg font-semibold" id="calibration-heading">Calibration curve</h2>
          {calibrationRows.length > 0 ? (
            <div aria-label="Observed fraction by mean predicted probability from saved evaluation output" role="img">
              <ResponsiveContainer height={260} width="100%">
                <LineChart data={calibrationRows} margin={{ top: 16, right: 16, bottom: 24, left: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="predicted" domain={[0, 1]} type="number" label={{ value: "Mean predicted probability", position: "insideBottom", offset: -12 }} />
                  <YAxis dataKey="observed" domain={[0, 1]} type="number" label={{ value: "Observed fraction", angle: -90, position: "insideLeft" }} />
                  <Tooltip />
                  <Line dataKey="observed" name="Observed fraction" stroke="#155e75" type="monotone" />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <p className="mt-2 text-sm text-muted-foreground">No calibration-curve points were saved in this evaluation report.</p>
          )}
        </section>
      </div>

      <section aria-labelledby="confusion-heading" className="rounded-xl border bg-card p-5">
        <h2 className="text-lg font-semibold" id="confusion-heading">Confusion matrix for selected model</h2>
        {confusion && confusion.length === 2 && confusion.every((row) => row.length === 2) ? (
          <table className="mt-3 border-collapse text-sm">
            <caption className="sr-only">Rows are actual classes; columns are predicted classes.</caption>
            <thead>
              <tr><th className="border p-3" scope="col">Actual / predicted</th><th className="border p-3" scope="col">Benign class</th><th className="border p-3" scope="col">Pathogenic class</th></tr>
            </thead>
            <tbody>
              <tr><th className="border p-3" scope="row">Benign class</th><td className="border p-3">{confusion[0][0]}</td><td className="border p-3">{confusion[0][1]}</td></tr>
              <tr><th className="border p-3" scope="row">Pathogenic class</th><td className="border p-3">{confusion[1][0]}</td><td className="border p-3">{confusion[1][1]}</td></tr>
            </tbody>
          </table>
        ) : (
          <p className="mt-2 text-sm text-muted-foreground">No confusion matrix was saved for the selected model.</p>
        )}
      </section>
      <Alert>
        <AlertDescription>
          Research and education prototype, not for clinical use. Evaluation metrics describe the saved test split and
          are not evidence of clinical validity.
        </AlertDescription>
      </Alert>
    </div>
  )
}
