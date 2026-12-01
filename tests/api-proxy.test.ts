import { beforeEach, describe, expect, it, vi } from "vitest"
import { NextRequest } from "next/server"
import { POST } from "../app/api/analyze/route"
import { GET as getJobStatus } from "../app/api/jobs/[jobId]/route"
import { GET as getEvaluation } from "../app/api/evaluation/route"

const jobId = "e9ad83e4-5c66-4a1f-a0de-32d8b63bdaca"
const accessToken = "a".repeat(43)

describe("FastAPI proxy routes", () => {
  beforeEach(() => {
    vi.stubEnv("GENOMEAI_API_URL", "http://127.0.0.1:8000")
  })

  it("proxies multipart upload and validates the accepted-job response", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          job_id: jobId,
          access_token: accessToken,
          state: "queued",
          status_url: `/jobs/${jobId}`,
          result_url: `/jobs/${jobId}/result`,
        }),
        { status: 202, headers: { "content-type": "application/json" } },
      ),
    )
    vi.stubGlobal("fetch", fetchMock)
    const formData = new FormData()
    formData.append("file", new File(["vcf"], "sample.vcf"))
    formData.append("reference_build", "GRCh38")
    const request = new NextRequest("http://localhost/api/analyze?target=https%3A%2F%2Fattacker.example", {
      method: "POST",
      body: formData,
    })

    const response = await POST(request)
    expect(response.status).toBe(202)
    expect(await response.json()).toMatchObject({
      job_id: jobId,
      access_token: accessToken,
      state: "queued",
    })
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8000/jobs",
      expect.objectContaining({ method: "POST", duplex: "half" }),
    )
    expect(fetchMock.mock.calls[0][0]).toBe("http://127.0.0.1:8000/jobs")
  })

  it("forwards status envelopes and preserves typed upload errors", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            job_id: jobId,
            state: "running",
            stage: "normalizing",
            processed_variants: 3,
            error_code: null,
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error_code: "FILE_TOO_LARGE",
            message: "The uploaded file exceeds the 50 MiB limit.",
          }),
          { status: 413, headers: { "content-type": "application/json" } },
        ),
      )
    vi.stubGlobal("fetch", fetchMock)

    const statusRequest = new NextRequest(`http://localhost/api/jobs/${jobId}`, {
      headers: { "x-job-token": accessToken },
    })
    const statusResponse = await getJobStatus(statusRequest, { params: { jobId } })
    expect(statusResponse.status).toBe(200)
    expect(await statusResponse.json()).toMatchObject({
      stage: "normalizing",
      processed_variants: 3,
    })
    expect(fetchMock.mock.calls[0][1].headers.get("x-job-token")).toBe(accessToken)

    const uploadRequest = new NextRequest("http://localhost/api/analyze", {
      method: "POST",
      body: new FormData(),
    })
    const uploadResponse = await POST(uploadRequest)
    expect(uploadResponse.status).toBe(413)
    expect(await uploadResponse.json()).toMatchObject({ error_code: "FILE_TOO_LARGE" })
  })

  it("rejects oversized proxy requests before forwarding them", async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal("fetch", fetchMock)
    const request = new NextRequest("http://localhost/api/analyze", {
      method: "POST",
      headers: { "content-length": String(51 * 1024 * 1024 + 1) },
      body: "too large",
    })
    const response = await POST(request)
    expect(response.status).toBe(413)
    expect(await response.json()).toMatchObject({ error_code: "FILE_TOO_LARGE" })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("counts streamed request bytes when content-length is absent", async () => {
    const fetchMock = vi.fn(async (_url: string, init: RequestInit) => {
      const reader = (init.body as ReadableStream<Uint8Array>).getReader()
      while (true) {
        const { done } = await reader.read()
        if (done) return new Response(JSON.stringify({}), { status: 202 })
      }
    })
    vi.stubGlobal("fetch", fetchMock)
    const chunk = new Uint8Array(64 * 1024)
    let emitted = 0
    const requestBody = new ReadableStream<Uint8Array>({
      pull(controller) {
        if (emitted >= 52 * 1024 * 1024) {
          controller.close()
          return
        }
        emitted += chunk.byteLength
        controller.enqueue(chunk)
      },
    })
    const requestInit = {
      method: "POST",
      body: requestBody,
      duplex: "half",
    } as const
    const request = new NextRequest("http://localhost/api/analyze", requestInit)

    const response = await POST(request)
    expect(response.status).toBe(413)
    expect(await response.json()).toMatchObject({ error_code: "FILE_TOO_LARGE" })
  })

  it("proxies a missing evaluation report without inventing metrics", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: "not_available",
            message: "No saved evaluation run was found for the GRCh38 research model.",
          }),
          { status: 404, headers: { "content-type": "application/json" } },
        ),
      ),
    )
    const response = await getEvaluation()
    expect(response.status).toBe(404)
    expect(await response.json()).toMatchObject({ status: "not_available" })
  })
})
