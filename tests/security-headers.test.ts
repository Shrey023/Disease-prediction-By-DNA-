import { describe, expect, it } from "vitest"
import nextConfig from "../next.config.mjs"

describe("Next.js security headers", () => {
  it("applies a same-origin CSP and standard browser hardening headers", async () => {
    const rules = await nextConfig.headers()
    const headers = new Map(
      rules[0].headers.map(({ key, value }) => [key.toLowerCase(), value]),
    )
    const csp = headers.get("content-security-policy")

    expect(rules[0].source).toBe("/:path*")
    expect(csp).toContain("default-src 'self'")
    expect(csp).toContain("frame-ancestors 'none'")
    expect(csp).toContain("object-src 'none'")
    expect(headers.get("x-content-type-options")).toBe("nosniff")
    expect(headers.get("referrer-policy")).toBe("strict-origin-when-cross-origin")
    expect(headers.get("x-frame-options")).toBe("DENY")
  })
})
