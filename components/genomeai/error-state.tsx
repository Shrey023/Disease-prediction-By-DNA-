"use client"

import { AlertTriangle } from "lucide-react"
import { Button } from "@/components/ui/button"
import type { AnalysisError, AnalysisErrorCode } from "@/lib/analysis-response"

type ErrorGuidance = {
  title: string
  nextStep: string
}

const ERROR_GUIDANCE: Record<AnalysisErrorCode, ErrorGuidance> = {
  FILE_TOO_LARGE: {
    title: "File exceeds the upload limit",
    nextStep: "Choose a VCF under 50 MiB compressed and 250 MiB decompressed, with gzip expansion below 100:1.",
  },
  UNSUPPORTED_TYPE: {
    title: "File format is not supported",
    nextStep: "Select a .vcf or .vcf.gz file. FASTQ, BAM, and FASTA are not supported.",
  },
  EMPTY_FILE: {
    title: "The selected file is empty",
    nextStep: "Choose a non-empty VCF containing a header and variant records.",
  },
  MALFORMED_VCF: {
    title: "The file could not be parsed as a VCF",
    nextStep: "Check that the file is valid UTF-8 VCF text, each line is at most 1 MiB, and any .gz file is intact.",
  },
  PYTHON_FAILED: {
    title: "The local analysis service could not complete the request",
    nextStep: "Check that the FastAPI service is running, then try again.",
  },
  MISSING_FILE: {
    title: "No file was selected",
    nextStep: "Choose a VCF or use the synthetic sample before starting analysis.",
  },
  INVALID_REQUEST: {
    title: "The request could not be completed",
    nextStep: "Refresh the page and try again. If it persists, check the local API service.",
  },
  INVALID_GENOME_BUILD: {
    title: "The reference build selection is invalid",
    nextStep: "Choose GRCh37 or GRCh38 and retry.",
  },
  ANNOTATION_DATABASE_UNAVAILABLE: {
    title: "Local annotation data are unavailable",
    nextStep: "Build and configure the annotation database for the selected reference build.",
  },
  REFERENCE_DATA_MISSING: {
    title: "Reference genome data are unavailable",
    nextStep: "Configure the indexed reference FASTA for the selected reference build.",
  },
  REFERENCE_ALLELE_MISMATCH: {
    title: "The reference allele does not match the selected build",
    nextStep: "Verify the VCF genome build and select the matching reference assembly.",
  },
  RATE_LIMITED: {
    title: "The analysis service is busy",
    nextStep: "Wait for an active job to finish, then retry after the current upload limit window.",
  },
}

export function getErrorGuidance(code: AnalysisErrorCode): ErrorGuidance {
  return ERROR_GUIDANCE[code]
}

export function ErrorState({
  error,
  onDismiss,
}: {
  error: AnalysisError
  onDismiss?: () => void
}) {
  const guidance = getErrorGuidance(error.error_code)
  return (
    <section className="rounded-lg border border-destructive/50 bg-card p-4" role="alert">
      <div className="flex items-start gap-3">
        <AlertTriangle aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-destructive" />
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold">{guidance.title}</h2>
          <p className="mt-1 text-sm">{error.message}</p>
          <p className="mt-2 text-sm text-muted-foreground">Next step: {guidance.nextStep}</p>
        </div>
        {onDismiss && (
          <Button aria-label="Dismiss error" onClick={onDismiss} size="sm" variant="ghost">
            Dismiss
          </Button>
        )}
      </div>
    </section>
  )
}
