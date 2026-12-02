import type { AnalysisErrorCode } from "@/lib/analysis-response"

export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024
export const MAX_DECOMPRESSED_UPLOAD_BYTES = 250 * 1024 * 1024
export const MAX_VCF_LINE_BYTES = 1024 * 1024
export const MAX_GZIP_EXPANSION_RATIO = 100
const GZIP_RATIO_CHECK_BYTES = 1024 * 1024

export type ClientFileValidationError = {
  error_code: AnalysisErrorCode
  message: string
}

export async function validateUploadFile(
  file: File,
): Promise<ClientFileValidationError | null> {
  const name = file.name.toLowerCase()
  const isGzip = name.endsWith(".vcf.gz")
  if (!isGzip && !name.endsWith(".vcf")) {
    return {
      error_code: "UNSUPPORTED_TYPE",
      message: "Choose a .vcf or .vcf.gz file.",
    }
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    return {
      error_code: "FILE_TOO_LARGE",
      message: "The compressed upload exceeds the 50 MiB limit.",
    }
  }
  if (file.size === 0) {
    return { error_code: "EMPTY_FILE", message: "The selected file is empty." }
  }

  if (isGzip) {
    const signature = new Uint8Array(await file.slice(0, 2).arrayBuffer())
    if (signature.length !== 2 || signature[0] !== 0x1f || signature[1] !== 0x8b) {
      return {
        error_code: "MALFORMED_VCF",
        message: "The .vcf.gz file does not have a valid gzip signature.",
      }
    }
  }

  let stream: ReadableStream<Uint8Array>
  try {
    const source = file.stream()
    stream =
      isGzip && typeof DecompressionStream !== "undefined"
        ? source.pipeThrough(new DecompressionStream("gzip"))
        : source
  } catch {
    return {
      error_code: "MALFORMED_VCF",
      message: "The compressed file could not be opened by this browser.",
    }
  }
  const reader = stream.getReader()
  const decoder = new TextDecoder("utf-8", { fatal: true })
  let decompressedBytes = 0
  let lineBytes = 0
  let hasContent = false

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      decompressedBytes += value.byteLength
      if (decompressedBytes > MAX_DECOMPRESSED_UPLOAD_BYTES) {
        await reader.cancel()
        return {
          error_code: "FILE_TOO_LARGE",
          message: "The decompressed VCF exceeds the 250 MiB limit.",
        }
      }
      if (
        isGzip &&
        decompressedBytes > GZIP_RATIO_CHECK_BYTES &&
        decompressedBytes > file.size * MAX_GZIP_EXPANSION_RATIO
      ) {
        await reader.cancel()
        return {
          error_code: "FILE_TOO_LARGE",
          message: "The .vcf.gz expansion ratio exceeds the 100:1 safety limit.",
        }
      }
      hasContent = hasContent || value.some((byte) => ![9, 10, 13, 32].includes(byte))
      let start = 0
      while (true) {
        const newline = value.indexOf(10, start)
        const end = newline === -1 ? value.byteLength : newline
        lineBytes += end - start
        if (lineBytes > MAX_VCF_LINE_BYTES) {
          await reader.cancel()
          return {
            error_code: "MALFORMED_VCF",
            message: "A VCF line exceeds the 1 MiB line-length limit.",
          }
        }
        if (newline === -1) break
        lineBytes = 0
        start = newline + 1
      }
      decoder.decode(value, { stream: true })
    }
    decoder.decode()
  } catch {
    return {
      error_code: "MALFORMED_VCF",
      message: "The file must be valid UTF-8 text and, for .vcf.gz, valid gzip data.",
    }
  } finally {
    reader.releaseLock()
  }

  if (!hasContent) {
    return { error_code: "EMPTY_FILE", message: "The selected file contains no text." }
  }
  return null
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(2)} KiB`
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`
}
