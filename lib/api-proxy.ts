import { NextResponse, type NextRequest } from "next/server"
import {
  isAnalysisError,
  parseAnalysisResponse,
  type AnalysisError,
} from "@/lib/analysis-response"

const SERVICE_UNAVAILABLE: AnalysisError = {
  error_code: "PYTHON_FAILED",
  message: "The local analysis service is unavailable.",
}

const PROXY_REQUEST_BODY_LIMIT = 51 * 1024 * 1024

function analysisErrorResponse(error: AnalysisError, status: number) {
  return NextResponse.json(parseAnalysisResponse(error), {
    status,
    headers: { "Cache-Control": "no-store" },
  })
}

function tooLargeResponse() {
  return analysisErrorResponse(
    {
      error_code: "FILE_TOO_LARGE",
      message: "The uploaded request exceeds the 50 MiB file limit plus multipart overhead.",
    },
    413,
  )
}

export async function proxyJson<T>(
  request: NextRequest,
  endpoint: string,
  parseSuccess: (value: unknown) => T,
): Promise<NextResponse> {
  const baseUrl = process.env.GENOMEAI_API_URL?.trim() || "http://127.0.0.1:8000"
  const headers = new Headers()
  for (const headerName of ["content-type", "content-length", "x-job-token"]) {
    const headerValue = request.headers.get(headerName)
    if (headerValue) headers.set(headerName, headerValue)
  }

  const contentLength = request.headers.get("content-length")
  if (contentLength && /^\d+$/.test(contentLength) && Number(contentLength) > PROXY_REQUEST_BODY_LIMIT) {
    return tooLargeResponse()
  }

  let exceededBodyLimit = false
  let bodyBytes = 0
  const body = request.body?.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(chunk, controller) {
        bodyBytes += chunk.byteLength
        if (bodyBytes > PROXY_REQUEST_BODY_LIMIT) {
          exceededBodyLimit = true
          controller.error(new Error("Proxy request size limit exceeded."))
          return
        }
        controller.enqueue(chunk)
      },
    }),
  )

  const init: RequestInit & { duplex: "half" } = {
    method: request.method,
    headers,
    body,
    cache: "no-store",
    duplex: "half",
  }

  try {
    const upstream = await fetch(`${baseUrl.replace(/\/+$/, "")}${endpoint}`, init)
    if (upstream.status === 204) {
      return new NextResponse(null, {
        status: 204,
        headers: { "Cache-Control": "no-store" },
      })
    }

    let payload: unknown
    try {
      payload = await upstream.json()
    } catch {
      return analysisErrorResponse(SERVICE_UNAVAILABLE, 502)
    }

    try {
      const analysisResponse = parseAnalysisResponse(payload)
      if (isAnalysisError(analysisResponse)) {
        return NextResponse.json(analysisResponse, {
          status: upstream.status,
          headers: { "Cache-Control": "no-store" },
        })
      }
    } catch {
      // Job envelopes use their own definitions in the canonical schema.
    }

    try {
      return NextResponse.json(parseSuccess(payload), {
        status: upstream.status,
        headers: { "Cache-Control": "no-store" },
      })
    } catch {
      return analysisErrorResponse(SERVICE_UNAVAILABLE, 502)
    }
  } catch {
    if (exceededBodyLimit) return tooLargeResponse()
    return analysisErrorResponse(SERVICE_UNAVAILABLE, 503)
  }
}
