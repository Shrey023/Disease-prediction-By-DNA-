import { gzipSync } from "node:zlib"
import { describe, expect, it } from "vitest"
import {
  decompressVcfGzip,
  MAX_DECOMPRESSED_UPLOAD_BYTES,
  MAX_UPLOAD_BYTES,
  UploadValidationError,
  validateVcfUpload,
  type UploadFile,
} from "../lib/analyze-upload"

const validVcf = [
  "##fileformat=VCFv4.2",
  "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
  "17\t41197694\t.\tA\tG\t.\tPASS\t.",
].join("\n")

function upload(name: string, value: string | Buffer, size?: number): UploadFile {
  const bytes = typeof value === "string" ? Buffer.from(value, "utf8") : value

  return {
    name,
    size: size ?? bytes.byteLength,
    arrayBuffer: () => new Blob([new Uint8Array(bytes)]).arrayBuffer(),
  }
}

describe("VCF upload validation", () => {
  it("accepts a structurally valid VCF", async () => {
    await expect(validateVcfUpload(upload("sample.vcf", validVcf))).resolves.toBe(validVcf)
  })

  it("accepts and decompresses a gzip-compressed VCF", async () => {
    const compressed = gzipSync(Buffer.from(validVcf, "utf8"))
    await expect(validateVcfUpload(upload("sample.vcf.gz", compressed))).resolves.toBe(validVcf)
  })

  it("rejects gzip expansion beyond the 250 MiB decompressed cap", () => {
    expect(MAX_DECOMPRESSED_UPLOAD_BYTES).toBe(250 * 1024 * 1024)
    const compressed = gzipSync(Buffer.alloc(4096, 0x41))

    let error: unknown
    try {
      decompressVcfGzip(compressed, 1024)
    } catch (caught) {
      error = caught
    }

    expect(error).toBeInstanceOf(UploadValidationError)
    expect(error).toMatchObject({ code: "FILE_TOO_LARGE" })
  })

  it("rejects unsupported extensions", async () => {
    await expect(validateVcfUpload(upload("sample.bam", validVcf))).rejects.toMatchObject({
      code: "UNSUPPORTED_TYPE",
    })
  })

  it("rejects empty files", async () => {
    await expect(validateVcfUpload(upload("empty.vcf", ""))).rejects.toMatchObject({
      code: "EMPTY_FILE",
    })
  })

  it("rejects files over the server-side size cap before reading their bytes", async () => {
    const tooLarge: UploadFile = {
      name: "large.vcf",
      size: MAX_UPLOAD_BYTES + 1,
      arrayBuffer: () => {
        throw new Error("Oversized upload should be rejected before reading")
      },
    }

    await expect(validateVcfUpload(tooLarge)).rejects.toMatchObject({
      code: "FILE_TOO_LARGE",
    })
  })

  it("rejects malformed VCF headers and rows", async () => {
    await expect(validateVcfUpload(upload("bad.vcf", "not a VCF"))).rejects.toMatchObject({
      code: "MALFORMED_VCF",
    })
    await expect(validateVcfUpload(upload("bad-encoding.vcf", Buffer.from([0xff, 0xfe])))).rejects.toMatchObject({
      code: "MALFORMED_VCF",
    })
    const malformedRow = `${validVcf}\n17\tzero\t.\tA\tG\t.\tPASS\t.`
    await expect(validateVcfUpload(upload("bad-row.vcf", malformedRow))).rejects.toMatchObject({
      code: "MALFORMED_VCF",
      message: expect.stringContaining("line 4"),
    })
  })
})
