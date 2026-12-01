import { spawnSync } from "node:child_process"
import { mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join, resolve } from "node:path"
import { describe, expect, it } from "vitest"
import { heuristicFallbackAnalysis } from "../lib/analysis-heuristic"
import { parseAnalysisResponse } from "../lib/analysis-response"

const validVcf = [
  "##fileformat=VCFv4.2",
  "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
  "17\t41197694\t.\tA\tG\t.\tPASS\t.",
].join("\n")

describe("analysis entrypoints", () => {
  it("returns schema-valid responses from Python and heuristic fallback modes", () => {
    const temporaryDirectory = mkdtempSync(join(tmpdir(), "genomeai-test-"))
    const inputPath = join(temporaryDirectory, "sample.vcf")
    const scriptPath = resolve(process.cwd(), "scripts", "dna_variant_analyzer.py")
    const pythonBin =
      process.env.PYTHON_BIN ?? (process.platform === "win32" ? "python" : "python3")

    try {
      writeFileSync(inputPath, validVcf, "utf8")
      const disabledResult = spawnSync(pythonBin, [scriptPath, inputPath], {
        encoding: "utf8",
        timeout: 60_000,
        windowsHide: true,
      })
      expect(disabledResult.status).toBe(2)
      const disabledResponse = parseAnalysisResponse(JSON.parse(disabledResult.stdout))
      expect("error_code" in disabledResponse && disabledResponse.error_code).toBe("INVALID_REQUEST")

      const pythonResult = spawnSync(pythonBin, [scriptPath, "--demo", inputPath], {
        encoding: "utf8",
        timeout: 60_000,
        windowsHide: true,
      })

      expect(pythonResult.error).toBeUndefined()
      expect(pythonResult.status, pythonResult.stderr).toBe(0)
      const pythonResponse = parseAnalysisResponse(JSON.parse(pythonResult.stdout))
      expect("analysis_mode" in pythonResponse && pythonResponse.analysis_mode).toBe("python_ml_demo")

      const fallbackResponse = parseAnalysisResponse(heuristicFallbackAnalysis(validVcf))
      expect("analysis_mode" in fallbackResponse && fallbackResponse.analysis_mode).toBe(
        "heuristic_fallback",
      )
    } finally {
      rmSync(temporaryDirectory, { recursive: true, force: true })
    }
  })
})
