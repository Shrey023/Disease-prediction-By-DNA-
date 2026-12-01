import { spawn, type ChildProcess } from "node:child_process"
import { createServer } from "node:net"
import path from "node:path"
import { setTimeout as delay } from "node:timers/promises"
import { NextRequest } from "next/server"
import { afterAll, beforeAll, describe, expect, it } from "vitest"
import { DELETE as deleteJob, GET as getJobStatus } from "../app/api/jobs/[jobId]/route"
import { GET as getJobResult } from "../app/api/jobs/[jobId]/result/route"
import { POST as submitJob } from "../app/api/analyze/route"
import { analysisErrorCodeSchema } from "../lib/analysis-response"

const validVcf = [
  "##fileformat=VCFv4.2",
  "##reference=GRCh38",
  "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
  "1\t2\t.\tA\tG\t.\tPASS\t.",
  "",
].join("\n")

const expectedErrorCodes = [
  "FILE_TOO_LARGE",
  "UNSUPPORTED_TYPE",
  "EMPTY_FILE",
  "MALFORMED_VCF",
  "PYTHON_FAILED",
  "MISSING_FILE",
  "INVALID_REQUEST",
  "INVALID_GENOME_BUILD",
  "ANNOTATION_DATABASE_UNAVAILABLE",
  "REFERENCE_DATA_MISSING",
  "REFERENCE_ALLELE_MISMATCH",
  "RATE_LIMITED",
] as const

const integrationTimeoutMs = 30_000
const repositoryRoot = process.cwd()
const previousApiUrl = process.env.GENOMEAI_API_URL
let apiProcess: ChildProcess | undefined
let apiBaseUrl = ""

async function findFreePort(): Promise<number> {
  const server = createServer()
  await new Promise<void>((resolve, reject) => {
    server.once("error", reject)
    server.listen(0, "127.0.0.1", resolve)
  })
  const address = server.address()
  if (!address || typeof address === "string") {
    server.close()
    throw new Error("Could not allocate a local API test port.")
  }
  await new Promise<void>((resolve, reject) => {
    server.close((error) => (error ? reject(error) : resolve()))
  })
  return address.port
}

async function startFixtureApi(submissionsPerMinute = 50): Promise<{
  baseUrl: string
  process: ChildProcess
}> {
  const port = await findFreePort()
  const baseUrl = `http://127.0.0.1:${port}`
  const python = process.env.PYTHON_BIN || process.env.PYTHON || "python"
  const tempDirectory = path.join(repositoryRoot, ".pytest_cache", `proxy-api-${port}`)
  const server = spawn(
    python,
    [
      "-m",
      "uvicorn",
      "--factory",
      "--app-dir",
      path.join(repositoryRoot, "tests"),
      "ci_api_fixture:create_fixture_app",
      "--host",
      "127.0.0.1",
      "--port",
      String(port),
      "--log-level",
      "error",
    ],
    {
      cwd: repositoryRoot,
      env: {
        ...process.env,
        GENOMEAI_CI_SUBMISSIONS_PER_MINUTE: String(submissionsPerMinute),
        GENOMEAI_JOB_TEMP_DIR: tempDirectory,
      },
      stdio: ["ignore", "pipe", "pipe"],
    },
  )

  let output = ""
  server.stdout?.on("data", (chunk: Buffer) => {
    output = `${output}${chunk.toString()}`.slice(-4000)
  })
  server.stderr?.on("data", (chunk: Buffer) => {
    output = `${output}${chunk.toString()}`.slice(-4000)
  })

  const deadline = Date.now() + integrationTimeoutMs
  while (Date.now() < deadline) {
    if (server.exitCode !== null) {
      throw new Error(`Fixture FastAPI process exited early.\n${output}`)
    }
    try {
      const response = await fetch(`${baseUrl}/health`)
      if (response.ok) return { baseUrl, process: server }
    } catch {
      await delay(100)
    }
  }
  server.kill()
  throw new Error(`Fixture FastAPI did not become ready.\n${output}`)
}

async function stopFixtureApi(server: ChildProcess | undefined): Promise<void> {
  if (!server || server.exitCode !== null) return
  const stopped = new Promise<void>((resolve) => server.once("exit", () => resolve()))
  server.kill()
  await Promise.race([stopped, delay(5000)])
}

function uploadRequest(
  fileContent: string,
  filename = "sample.vcf",
  referenceBuild = "GRCh38",
): NextRequest {
  const formData = new FormData()
  formData.append("file", new File([fileContent], filename))
  formData.append("reference_build", referenceBuild)
  return new NextRequest("http://localhost/api/analyze", {
    method: "POST",
    body: formData,
  })
}

async function responseErrorCode(response: Response): Promise<string> {
  const payload = (await response.json()) as { error_code?: string }
  expect(payload.error_code).toBeTruthy()
  return payload.error_code as string
}

async function pollUntilComplete(
  jobId: string,
  accessToken: string,
): Promise<Response> {
  const deadline = Date.now() + integrationTimeoutMs
  while (Date.now() < deadline) {
    const response = await getJobStatus(
      new NextRequest(`http://localhost/api/jobs/${jobId}`, {
        headers: { "x-job-token": accessToken },
      }),
      { params: { jobId } },
    )
    const status = (await response.clone().json()) as { state?: string }
    if (status.state === "completed" || status.state === "failed") return response
    await delay(25)
  }
  throw new Error(`Fixture analysis job ${jobId} did not complete.`)
}

async function submitAndGetResult(
  content: string,
  filename = "sample.vcf",
  referenceBuild = "GRCh38",
): Promise<Response> {
  const acceptedResponse = await submitJob(uploadRequest(content, filename, referenceBuild))
  if (acceptedResponse.status !== 202) return acceptedResponse
  const accepted = (await acceptedResponse.json()) as {
    job_id: string
    access_token: string
  }
  await pollUntilComplete(accepted.job_id, accepted.access_token)
  return getJobResult(
    new NextRequest(`http://localhost/api/jobs/${accepted.job_id}/result`, {
      headers: { "x-job-token": accepted.access_token },
    }),
    { params: { jobId: accepted.job_id } },
  )
}

describe("Next proxy handlers with a live fixture FastAPI service", () => {
  beforeAll(async () => {
    const server = await startFixtureApi()
    apiProcess = server.process
    apiBaseUrl = server.baseUrl
    process.env.GENOMEAI_API_URL = apiBaseUrl
  }, integrationTimeoutMs)

  afterAll(async () => {
    await stopFixtureApi(apiProcess)
    if (previousApiUrl === undefined) delete process.env.GENOMEAI_API_URL
    else process.env.GENOMEAI_API_URL = previousApiUrl
  })

  it("submits, polls, retrieves, and deletes a token-protected job through the proxy", async () => {
    const acceptedResponse = await submitJob(uploadRequest(validVcf))
    expect(acceptedResponse.status).toBe(202)
    const accepted = (await acceptedResponse.json()) as {
      job_id: string
      access_token: string
    }
    expect(accepted.access_token).toMatch(/^[A-Za-z0-9_-]{43}$/)

    const statusResponse = await pollUntilComplete(accepted.job_id, accepted.access_token)
    expect(statusResponse.status).toBe(200)
    expect(await statusResponse.json()).toMatchObject({
      job_id: accepted.job_id,
      state: "completed",
      stage: "completed",
    })

    const resultResponse = await getJobResult(
      new NextRequest(`http://localhost/api/jobs/${accepted.job_id}/result`, {
        headers: { "x-job-token": accepted.access_token },
      }),
      { params: { jobId: accepted.job_id } },
    )
    expect(resultResponse.status).toBe(200)
    expect(await resultResponse.json()).toMatchObject({
      analysis_mode: "annotation_database",
      total_variants_analyzed: 1,
      analysis_summary: expect.stringContaining("Fixture-only"),
    })

    const deleteResponse = await deleteJob(
      new NextRequest(`http://localhost/api/jobs/${accepted.job_id}`, {
        method: "DELETE",
        headers: { "x-job-token": accepted.access_token },
      }),
      { params: { jobId: accepted.job_id } },
    )
    expect(deleteResponse.status).toBe(204)
  }, integrationTimeoutMs)

  it("returns INVALID_REQUEST for a job request without its token", async () => {
    const response = await getJobStatus(
      new NextRequest("http://localhost/api/jobs/00000000-0000-4000-8000-000000000000"),
      { params: { jobId: "00000000-0000-4000-8000-000000000000" } },
    )
    expect(response.status).toBe(401)
    expect(await responseErrorCode(response)).toBe("INVALID_REQUEST")
  })

  it.each(expectedErrorCodes)("preserves the %s typed error through the proxy path", async (code) => {
    expect([...analysisErrorCodeSchema.options].sort()).toEqual([...expectedErrorCodes].sort())

    if (code === "FILE_TOO_LARGE") {
      const response = await submitJob(
        new NextRequest("http://localhost/api/analyze", {
          method: "POST",
          headers: { "content-length": String(51 * 1024 * 1024 + 1) },
          body: "oversized fixture request",
        }),
      )
      expect(response.status).toBe(413)
      expect(await responseErrorCode(response)).toBe(code)
      return
    }

    if (code === "UNSUPPORTED_TYPE") {
      const response = await submitAndGetResult("not a VCF", "sample.txt")
      expect(await responseErrorCode(response)).toBe(code)
      return
    }

    if (code === "EMPTY_FILE") {
      const response = await submitAndGetResult("")
      expect(await responseErrorCode(response)).toBe(code)
      return
    }

    if (code === "MALFORMED_VCF") {
      const malformed = "##fileformat=VCFv4.2\n#CHROM\tPOS\nnot-a-valid-record\n"
      const response = await submitAndGetResult(malformed)
      expect(await responseErrorCode(response)).toBe(code)
      return
    }

    if (code === "MISSING_FILE") {
      const formData = new FormData()
      formData.append("reference_build", "GRCh38")
      const response = await submitJob(
        new NextRequest("http://localhost/api/analyze", {
          method: "POST",
          body: formData,
        }),
      )
      expect(await responseErrorCode(response)).toBe(code)
      return
    }

    if (code === "INVALID_GENOME_BUILD") {
      const response = await submitAndGetResult(validVcf, "sample.vcf", "hg38")
      expect(await responseErrorCode(response)).toBe(code)
      return
    }

    if (code === "RATE_LIMITED") {
      const limitedServer = await startFixtureApi(1)
      const previousBaseUrl = process.env.GENOMEAI_API_URL
      process.env.GENOMEAI_API_URL = limitedServer.baseUrl
      try {
        const first = await submitJob(uploadRequest(validVcf))
        expect(first.status).toBe(202)
        const response = await submitJob(uploadRequest(validVcf))
        expect(response.status).toBe(429)
        expect(await responseErrorCode(response)).toBe(code)
      } finally {
        if (previousBaseUrl === undefined) delete process.env.GENOMEAI_API_URL
        else process.env.GENOMEAI_API_URL = previousBaseUrl
        await stopFixtureApi(limitedServer.process)
      }
      return
    }

    const content = validVcf.replace(
      "##reference=GRCh38",
      `##reference=GRCh38\n##ci-error=${code}`,
    )
    const response = await submitAndGetResult(content)
    expect(await responseErrorCode(response)).toBe(code)
  }, integrationTimeoutMs)
})
