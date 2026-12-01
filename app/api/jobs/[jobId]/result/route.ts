import { type NextRequest } from "next/server"
import { parseAnalysisResponse } from "@/lib/analysis-response"
import { proxyJson } from "@/lib/api-proxy"

export const runtime = "nodejs"

type RouteContext = { params: { jobId: string } }

export function GET(request: NextRequest, context: RouteContext) {
  return proxyJson(
    request,
    `/jobs/${encodeURIComponent(context.params.jobId)}/result`,
    parseAnalysisResponse,
  )
}
