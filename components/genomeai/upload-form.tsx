"use client"

import { useRef, useState } from "react"
import { FileText, FlaskConical, Upload } from "lucide-react"
import { Button } from "@/components/ui/button"
import type { GenomeBuild } from "@/lib/analysis-response"
import { formatFileSize } from "@/lib/file-validation"

export type SelectedSource = "uploaded_file" | "synthetic_sample"
export type DemoFixture = "matching" | "unmatched" | "multi_allelic" | "malformed" | "gzip"

export function UploadForm({
  file,
  source,
  referenceBuild,
  consented,
  busy,
  loadingDemo,
  onSelectFile,
  onReferenceBuildChange,
  onConsentChange,
  onAnalyze,
  onLoadDemo,
}: {
  file: File | null
  source: SelectedSource | null
  referenceBuild: GenomeBuild
  consented: boolean
  busy: boolean
  loadingDemo: boolean
  onSelectFile: (file: File, source: SelectedSource) => void
  onReferenceBuildChange: (build: GenomeBuild) => void
  onConsentChange: (consented: boolean) => void
  onAnalyze: () => void
  onLoadDemo: (fixture: DemoFixture) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)

  function chooseFile(candidate: File | undefined) {
    if (candidate) onSelectFile(candidate, "uploaded_file")
  }

  return (
    <section aria-labelledby="upload-heading" className="space-y-5 rounded-xl border bg-card p-5 shadow-sm sm:p-7">
      <div>
        <h2 className="flex items-center gap-2 text-2xl font-semibold" id="upload-heading">
          <Upload aria-hidden="true" className="h-6 w-6 text-primary" />
          Analyze a VCF
        </h2>
        <p className="mt-2 text-sm text-muted-foreground">
          Accepts VCF v4 text in .vcf or .vcf.gz form. FASTQ, BAM, and FASTA are not supported.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1">
          <label className="text-sm font-medium" htmlFor="reference-build">Reference build</label>
          <select
            className="min-h-11 w-full rounded-md border border-input bg-background px-3 text-sm"
            disabled={busy || source === "synthetic_sample"}
            id="reference-build"
            onChange={(event) => {
              const build = event.target.value
              if (build === "GRCh37" || build === "GRCh38") onReferenceBuildChange(build)
            }}
            value={referenceBuild}
          >
            <option value="GRCh38">GRCh38 (default)</option>
            <option value="GRCh37">GRCh37</option>
          </select>
          <p className="text-xs text-muted-foreground">
            {source === "synthetic_sample"
              ? "The sample uses GRCh38 only as an API selector; its coordinates are artificial, not real GRCh38 loci."
              : "Header/build conflicts are reported as warnings; analysis follows this selection."}
          </p>
        </div>
        <div className="rounded-md border border-primary/30 bg-primary/5 p-3 text-sm">
          <p className="font-medium">Upload limits</p>
          <p className="mt-1 text-muted-foreground">
            50 MiB compressed; 250 MiB decompressed; max 100:1 gzip expansion after 1 MiB.
          </p>
          <p className="mt-1 text-xs text-muted-foreground">Maximum VCF line length: 1 MiB.</p>
          <p className="mt-1 text-xs text-muted-foreground">The API enforces both limits even if a browser check is bypassed.</p>
        </div>
      </div>

      <div
        className={`rounded-lg border-2 border-dashed p-6 text-center transition-colors sm:p-10 ${dragging ? "border-primary bg-primary/10" : "border-border"}`}
        onDragEnter={(event) => {
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={(event) => {
          event.preventDefault()
          const nextTarget = event.relatedTarget
          if (!(nextTarget instanceof Node) || !event.currentTarget.contains(nextTarget)) {
            setDragging(false)
          }
        }}
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault()
          setDragging(false)
          chooseFile(event.dataTransfer.files[0])
        }}
      >
        <FileText aria-hidden="true" className="mx-auto h-9 w-9 text-primary" />
        <p className="mt-3 font-medium">
          {file ? file.name : "Drop a VCF file here or choose a file"}
        </p>
        {file && (
          <p className="mt-1 text-sm text-muted-foreground">
            {formatFileSize(file.size)}
            {source === "synthetic_sample" && " · synthetic sample"}
          </p>
        )}
        {source === "synthetic_sample" && (
          <p className="mt-2 text-sm font-semibold text-primary">
            Synthetic sample only — artificial records, not a real person or finding.
          </p>
        )}
        <label className="sr-only" htmlFor="vcf-file-input">Choose a VCF file to analyze</label>
        <input
          accept=".vcf,.vcf.gz"
          className="sr-only"
          disabled={busy}
          id="vcf-file-input"
          onChange={(event) => {
            chooseFile(event.currentTarget.files?.[0])
            event.currentTarget.value = ""
          }}
          ref={inputRef}
          type="file"
        />
        <div className="mt-4 flex flex-wrap justify-center gap-3">
          <Button
            disabled={busy}
            onClick={() => inputRef.current?.click()}
            type="button"
            variant="outline"
          >
            Browse files
          </Button>
          <Button disabled={busy || loadingDemo} onClick={() => onLoadDemo("matching")} type="button" variant="secondary">
            <FlaskConical aria-hidden="true" />
            {loadingDemo ? "Loading sample..." : "Try synthetic sample"}
          </Button>
        </div>
        <details className="mx-auto mt-4 max-w-2xl rounded-md border p-3 text-left">
          <summary className="cursor-pointer text-sm font-medium">
            More synthetic test fixtures
          </summary>
          <p className="mt-2 text-xs text-muted-foreground">
            These use the same explicitly selected sample annotation set; ordinary uploads never fall back to it.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button disabled={busy || loadingDemo} onClick={() => onLoadDemo("unmatched")} type="button" variant="outline">
              Unmatched variants
            </Button>
            <Button disabled={busy || loadingDemo} onClick={() => onLoadDemo("multi_allelic")} type="button" variant="outline">
              Multi-allelic split
            </Button>
            <Button disabled={busy || loadingDemo} onClick={() => onLoadDemo("malformed")} type="button" variant="outline">
              Malformed VCF
            </Button>
            <Button disabled={busy || loadingDemo} onClick={() => onLoadDemo("gzip")} type="button" variant="outline">
              Gzipped VCF
            </Button>
          </div>
        </details>
      </div>

      <div className="space-y-4 rounded-md border p-4">
        <div className="flex items-start gap-3">
          <input
            checked={consented}
            className="mt-1 h-4 w-4 accent-primary"
            disabled={busy}
            id="analysis-consent"
            onChange={(event) => onConsentChange(event.currentTarget.checked)}
            type="checkbox"
          />
          <label className="text-sm leading-6" htmlFor="analysis-consent">
            I understand this is a research and education prototype, not for clinical use. The selected VCF is sent
            to the server-configured analysis API (local by default); if its operator configured a remote endpoint,
            that endpoint receives the file. Temporary files are removed on a best-effort basis, not securely erased,
            after processing or deletion. Browser history stores analysis results and settings in this browser&apos;s
            IndexedDB, not the source VCF or job token,             and is not encrypted or synced to a server. Deleting history cannot guarantee erasure from browser/device
            backups. Optional VEP annotation runs
            offline on the analysis server from its local installation/cache.
          </label>
        </div>
        <Button
          className="w-full sm:w-auto"
          disabled={!file || !consented || busy}
          onClick={onAnalyze}
          type="button"
        >
          {busy ? "Analysis running..." : "Analyze local evidence"}
        </Button>
      </div>
    </section>
  )
}
