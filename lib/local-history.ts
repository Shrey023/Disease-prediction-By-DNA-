import type {
  AnnotationAnalysisSuccess,
  DemoAnalysisSuccess,
  GenomeBuild,
} from "@/lib/analysis-response"

export type SuccessfulAnalysis = AnnotationAnalysisSuccess | DemoAnalysisSuccess

export type HistoryEntry = {
  id: string
  createdAt: string
  referenceBuild: GenomeBuild
  source: "uploaded_file" | "synthetic_sample"
  analysis: SuccessfulAnalysis
}

export const SAMPLE_DATA_WARNING = "SAMPLE DATA, NOT REAL ANNOTATIONS"

export function getHistoryDatasetMetadata(analysis: SuccessfulAnalysis): {
  datasetName: string
  sampleDataWarning: string
  isSampleData: boolean
} {
  if (analysis.analysis_mode !== "annotation_database") {
    return {
      datasetName: analysis.analysis_mode === "python_ml_demo" ? "Python ML demo" : "Heuristic fallback demo",
      sampleDataWarning: "SYNTHETIC DEMO OUTPUT; not real data or findings.",
      isSampleData: true,
    }
  }

  const isSampleData = analysis.annotation_dataset.kind === "synthetic_sample"
  return {
    datasetName: analysis.annotation_dataset.source_name,
    sampleDataWarning:
      analysis.annotation_dataset.kind === "synthetic_sample"
        ? analysis.annotation_dataset.sample_notice
        : "Not applicable; this entry uses the configured annotation dataset.",
    isSampleData,
  }
}

const DATABASE_NAME = "genomeai-local-history"
const DATABASE_VERSION = 1
const STORE_NAME = "analyses"

function openHistoryDatabase(): Promise<IDBDatabase> {
  if (typeof indexedDB === "undefined") {
    return Promise.reject(new Error("Local browser history is unavailable in this environment."))
  }
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE_NAME, DATABASE_VERSION)
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(STORE_NAME)) {
        request.result.createObjectStore(STORE_NAME, { keyPath: "id" })
      }
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error ?? new Error("Could not open local history."))
  })
}

function runTransaction<T>(
  mode: IDBTransactionMode,
  operation: (store: IDBObjectStore) => IDBRequest<T>,
): Promise<T> {
  return openHistoryDatabase().then(
    (database) =>
      new Promise<T>((resolve, reject) => {
        const transaction = database.transaction(STORE_NAME, mode)
        const request = operation(transaction.objectStore(STORE_NAME))
        request.onsuccess = () => resolve(request.result)
        request.onerror = () => reject(request.error ?? new Error("Local history request failed."))
        transaction.oncomplete = () => database.close()
        transaction.onerror = () => {
          database.close()
          reject(transaction.error ?? new Error("Local history transaction failed."))
        }
      }),
  )
}

export async function listHistory(): Promise<HistoryEntry[]> {
  const entries = await runTransaction<HistoryEntry[]>("readonly", (store) => store.getAll())
  return entries.sort((left, right) => right.createdAt.localeCompare(left.createdAt))
}

export function saveHistory(entry: HistoryEntry): Promise<IDBValidKey> {
  return runTransaction<IDBValidKey>("readwrite", (store) => store.put(entry))
}

export function clearHistory(): Promise<undefined> {
  return runTransaction<undefined>("readwrite", (store) => store.clear())
}
