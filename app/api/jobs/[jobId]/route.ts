import { type NextRequest } from "next/server"
import { parseJobStatus } from "@/lib/analysis-response"
import { proxyJson } from "@/lib/api-proxy"

export const runtime = "nodejs"

type RouteContext = { params: { jobId: string } }

export function GET(request: NextRequest, context: RouteContext) {
  return proxyJson(
    request,
    `/jobs/${encodeURIComponent(context.params.jobId)}`,
    parseJobStatus,
  )
}

export function DELETE(request: NextRequest, context: RouteContext) {
  return proxyJson(
    request,
    `/jobs/${encodeURIComponent(context.params.jobId)}`,
    (value) => value,
  )
}
