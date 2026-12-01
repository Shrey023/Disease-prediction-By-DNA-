import { gunzipSync } from "node:zlib"

export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024
export const MAX_DECOMPRESSED_UPLOAD_BYTES = 250 * 1024 * 1024

export type UploadErrorCode =
  | "FILE_TOO_LARGE"
  | "UNSUPPORTED_TYPE"
  | "EMPTY_FILE"
  | "MALFORMED_VCF"

export class UploadValidationError extends Error {
  constructor(
    public readonly code: UploadErrorCode,
    message: string,
  ) {
    super(message)
    this.name = "UploadValidationError"
  }
}

export interface UploadFile {
  name: string
  size: number
  arrayBuffer(): Promise<ArrayBuffer>
}

const VCF_HEADER_COLUMNS = ["#CHROM", "POS", "ID", "REF", "ALT", "QUAL", "FILTER", "INFO"]

function malformedVcf(lineNumber?: number, detail?: string): UploadValidationError {
  const message = lineNumber
    ? `Malformed VCF at line ${lineNumber}: ${detail ?? "check the VCF fields."}`
    : "The file is not a valid VCF. Check its VCFv4 header and tab-separated columns."
  return new UploadValidationError(
    "MALFORMED_VCF",
    message,
  )
}

export function decompressVcfGzip(
  fileBytes: Uint8Array,
  maxOutputBytes = MAX_DECOMPRESSED_UPLOAD_BYTES,
): Uint8Array {
  if (fileBytes[0] !== 0x1f || fileBytes[1] !== 0x8b) {
    throw malformedVcf()
  }

  try {
    return gunzipSync(fileBytes, { maxOutputLength: maxOutputBytes + 1 })
  } catch (error) {
    if (error instanceof Error && "code" in error && error.code === "ERR_BUFFER_TOO_LARGE") {
      throw new UploadValidationError(
        "FILE_TOO_LARGE",
        "The decompressed VCF exceeds the 250 MiB limit.",
      )
    }
    throw malformedVcf()
  }
}

export function validateVcfText(content: string): string {
  if (content.trim().length === 0) {
    throw new UploadValidationError("EMPTY_FILE", "The uploaded file is empty.")
  }

  const lines = content.split(/\r?\n/)
  const hasVcfVersion = lines.some((line) => /^##fileformat=VCFv4\.\d+$/.test(line))
  const headerLine = lines.findIndex((line) => line.startsWith("#CHROM\t"))

  if (!hasVcfVersion || headerLine === -1) {
    throw malformedVcf()
  }

  const headerColumns = lines[headerLine].split("\t")
  if (
    headerColumns.length < VCF_HEADER_COLUMNS.length ||
    VCF_HEADER_COLUMNS.some((column, index) => headerColumns[index] !== column)
  ) {
    throw malformedVcf(headerLine + 1, "header columns are missing or out of order.")
  }

  for (const [index, line] of lines.entries()) {
    if (!line || line.startsWith("#")) {
      continue
    }

    const fields = line.split("\t")
    const position = Number(fields[1])
    if (
      fields.length < VCF_HEADER_COLUMNS.length ||
      !fields[0] ||
      !Number.isSafeInteger(position) ||
      position < 1 ||
      !fields[3] ||
      !fields[4]
    ) {
      throw malformedVcf(index + 1, "expected a positive POS and non-empty CHROM, REF, and ALT fields.")
    }
  }

  return content
}

export async function validateVcfUpload(file: UploadFile): Promise<string> {
  if (file.size === 0) {
    throw new UploadValidationError("EMPTY_FILE", "The uploaded file is empty.")
  }

  if (file.size > MAX_UPLOAD_BYTES) {
    throw new UploadValidationError(
      "FILE_TOO_LARGE",
      "The uploaded file exceeds the 50 MiB limit.",
    )
  }

  const filename = file.name.toLowerCase()
  const isGzipVcf = filename.endsWith(".vcf.gz")
  if (!isGzipVcf && !filename.endsWith(".vcf")) {
    throw new UploadValidationError(
      "UNSUPPORTED_TYPE",
      "Only .vcf and .vcf.gz files are supported.",
    )
  }

  const fileBytes = Buffer.from(await file.arrayBuffer())
  if (fileBytes.byteLength === 0) {
    throw new UploadValidationError("EMPTY_FILE", "The uploaded file is empty.")
  }

  let contentBytes: Uint8Array = fileBytes
  if (isGzipVcf) {
    contentBytes = decompressVcfGzip(fileBytes)
  }

  const contentLimit = isGzipVcf ? MAX_DECOMPRESSED_UPLOAD_BYTES : MAX_UPLOAD_BYTES
  if (contentBytes.byteLength > contentLimit) {
    throw new UploadValidationError(
      "FILE_TOO_LARGE",
      isGzipVcf
        ? "The decompressed VCF exceeds the 250 MiB limit."
        : "The uploaded file exceeds the 50 MiB limit.",
    )
  }

  let content: string
  try {
    content = new TextDecoder("utf-8", { fatal: true }).decode(contentBytes)
  } catch {
    throw malformedVcf()
  }

  return validateVcfText(content)
}
