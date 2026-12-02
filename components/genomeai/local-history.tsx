"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { getHistoryDatasetMetadata, type HistoryEntry } from "@/lib/local-history"
import { exportHistoryCsv, exportHistoryJson, exportHistoryPdf } from "@/lib/report-export"

function variantCount(entry: HistoryEntry): number {
  return entry.analysis.analysis_mode === "annotation_database"
    ? entry.analysis.variants.length
    : entry.analysis.pathogenic_variants.length
}

export function LocalHistory({
  entries,
  loading,
  disabled = false,
  onDeleteAll,
  onRestore,
}: {
  entries: HistoryEntry[]
  loading: boolean
  disabled?: boolean
  onDeleteAll: () => Promise<void>
  onRestore: (entry: HistoryEntry) => void
}) {
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleteError, setDeleteError] = useState("")

  async function deleteAll() {
    setDeleteError("")
    try {
      await onDeleteAll()
      setConfirmDelete(false)
    } catch (error) {
      setDeleteError(error instanceof Error ? error.message : "Could not clear local history.")
    }
  }

  return (
    <section aria-labelledby="history-heading" className="space-y-4 rounded-xl border bg-card p-5 sm:p-7">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold" id="history-heading">Local analysis history</h2>
          <p className="text-sm text-muted-foreground">
            Stored unencrypted in this browser only. Source VCF files and job tokens are not stored in history or synced.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button disabled={disabled || entries.length === 0} onClick={() => exportHistoryJson(entries)} size="sm" variant="outline">
            Export JSON
          </Button>
          <Button disabled={disabled || entries.length === 0} onClick={() => exportHistoryCsv(entries)} size="sm" variant="outline">
            Export CSV
          </Button>
          <Button disabled={disabled || entries.length === 0} onClick={() => exportHistoryPdf(entries)} size="sm" variant="outline">
            Export PDF
          </Button>
        </div>
      </div>
      {loading ? (
        <p aria-live="polite" className="text-sm text-muted-foreground">Loading local history...</p>
      ) : entries.length === 0 ? (
        <p className="rounded-md border border-dashed p-5 text-sm text-muted-foreground">
          No saved analyses. Completed results will appear here.
        </p>
      ) : (
        <ul className="divide-y rounded-md border">
          {          entries.map((entry) => {
            const dataset = getHistoryDatasetMetadata(entry.analysis)
            return (
              <li className="flex flex-col gap-2 p-3 sm:flex-row sm:items-center sm:justify-between" key={entry.id}>
                <div>
                  <p className="font-medium">
                    {new Date(entry.createdAt).toLocaleString()} · {entry.referenceBuild}
                  </p>
                  <p className="text-sm text-muted-foreground">
                    {variantCount(entry)} result record(s) · {dataset.datasetName}
                    {dataset.isSampleData && (
                      <span className="ml-2 inline-flex rounded border border-primary/40 px-2 py-0.5 text-xs font-semibold text-primary">
                        SAMPLE DATA
                      </span>
                    )}
                  </p>
                </div>
                <Button disabled={disabled} onClick={() => onRestore(entry)} size="sm" variant="outline">
                  View saved result
                </Button>
              </li>
            )
          })}
        </ul>
      )}

      <div className="border-t pt-4">
        {!confirmDelete ? (
          <Button
            disabled={disabled || entries.length === 0}
            onClick={() => setConfirmDelete(true)}
            size="sm"
            variant="destructive"
          >
            Delete all my data
          </Button>
        ) : (
          <div className="space-y-2" role="group" aria-label="Confirm deletion of local history">
            <p className="text-sm">Permanently remove every saved analysis from this browser?</p>
            <div className="flex gap-2">
              <Button disabled={disabled} onClick={deleteAll} size="sm" variant="destructive">Confirm delete all</Button>
              <Button disabled={disabled} onClick={() => setConfirmDelete(false)} size="sm" variant="outline">Cancel</Button>
            </div>
          </div>
        )}
        {deleteError && <p className="mt-2 text-sm text-destructive" role="alert">{deleteError}</p>}
      </div>
    </section>
  )
}
