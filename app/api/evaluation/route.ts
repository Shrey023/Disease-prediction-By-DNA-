import { NextResponse } from "next/server"

export async function GET(): Promise<NextResponse> {
  const baseUrl = process.env.GENOMEAI_API_URL?.trim() || "http://127.0.0.1:8000"
  try {
    const response = await fetch(`${baseUrl.replace(/\/+$/, "")}/evaluation`, {
      cache: "no-store",
    })
    let payload: unknown
    try {
      payload = await response.json()
    } catch {
      return NextResponse.json(
        { status: "unavailable", message: "The analysis service returned an unreadable evaluation response." },
        { status: 502 },
      )
    }
    return NextResponse.json(payload, { status: response.status })
  } catch {
    return NextResponse.json(
      { status: "unavailable", message: "The local analysis service could not be reached." },
      { status: 503 },
    )
  }
}
