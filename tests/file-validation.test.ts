import { gzipSync } from "node:zlib"
import { describe, expect, it } from "vitest"
import { formatFileSize, MAX_UPLOAD_BYTES, validateUploadFile } from "@/lib/file-validation"

const VALID_VCF = [
  "##fileformat=VCFv4.2",
  "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
  "1\t10\t.\tA\tG\t.\tPASS\t.",
  "",
].join("\n")

describe("client upload validation", () => {
  it("formats sub-MiB uploads in KiB and larger uploads in MiB", () => {
    expect(formatFileSize(512)).toBe("0.50 KiB")
    expect(formatFileSize(1024 * 1024 - 1)).toBe("1024.00 KiB")
    expect(formatFileSize(1024 * 1024)).toBe("1.00 MiB")
  })

  it("accepts non-empty UTF-8 VCF text", async () => {
    const file = new File([VALID_VCF], "sample.vcf")
    await expect(validateUploadFile(file)).resolves.toBeNull()
  })

  it("rejects unsupported, empty, oversized, and invalid-encoding inputs", async () => {
    const unsupported = await validateUploadFile(new File(["x"], "sample.bam"))
    expect(unsupported?.error_code).toBe("UNSUPPORTED_TYPE")

    const empty = await validateUploadFile(new File([], "empty.vcf"))
    expect(empty?.error_code).toBe("EMPTY_FILE")

    const oversized = new File(["x"], "large.vcf")
    Object.defineProperty(oversized, "size", { value: MAX_UPLOAD_BYTES + 1 })
    expect((await validateUploadFile(oversized))?.error_code).toBe("FILE_TOO_LARGE")

    const invalidEncoding = new File([new Uint8Array([0xff, 0xfe])], "invalid.vcf")
    expect((await validateUploadFile(invalidEncoding))?.error_code).toBe("MALFORMED_VCF")
  })

  it("checks gzip signature and validates decompressed UTF-8 content", async () => {
    const invalidGzip = await validateUploadFile(new File(["not gzip"], "sample.vcf.gz"))
    expect(invalidGzip?.error_code).toBe("MALFORMED_VCF")

    const compressed = new File([new Uint8Array(gzipSync(VALID_VCF))], "sample.vcf.gz")
    expect(await validateUploadFile(compressed)).toBeNull()
  })

  it("rejects gzip expansion ratios above the safety threshold", async () => {
    const compressed = new File(
      [new Uint8Array(gzipSync(Buffer.alloc(2 * 1024 * 1024, 0x41)))],
      "compressed-bomb.vcf.gz",
    )
    expect((await validateUploadFile(compressed))?.error_code).toBe("FILE_TOO_LARGE")
  })

  it("rejects a VCF line longer than 1 MiB while streaming", async () => {
    const longLine = new File(["A".repeat(1024 * 1024 + 1)], "long-line.vcf")
    expect((await validateUploadFile(longLine))?.error_code).toBe("MALFORMED_VCF")
  })
})
