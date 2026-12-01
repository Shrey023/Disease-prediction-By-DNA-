import { type NextRequest, NextResponse } from "next/server"
import { parseJobAccepted } from "@/lib/analysis-response"
import { proxyJson } from "@/lib/api-proxy"

export const runtime = "nodejs"

export async function POST(request: NextRequest) {
  return proxyJson(request, "/jobs", parseJobAccepted)
}
