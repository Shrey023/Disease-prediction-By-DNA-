import { expect, test } from "@playwright/test"

const jobId = "e9ad83e4-5c66-4a1f-a0de-32d8b63bdaca"
const accessToken = "a".repeat(43)

const result = {
  analysis_mode: "annotation_database",
  reference_build: "GRCh38",
  annotation_dataset: {
    kind: "synthetic_sample",
    source_name: "GenomeAI synthetic sample set",
    database_version: "synthetic-sample-1.0",
    sample_notice: "SAMPLE DATA, NOT REAL ANNOTATIONS",
  },
  warnings: [],
  total_variants_analyzed: 3,
  analysis_summary: "Three synthetic VCF records were parsed; no local records were returned as evidence.",
  variants: [
    {
      variant_id: "1:10001:A>G",
      chromosome: "1",
      position: 10001,
      ref: "A",
      alt: "G",
      filters: ["PASS"],
      genotypes: [],
      match_status: "not_in_local_annotation_set",
      evidence: null,
      ml_assessment: { status: "not_scored", reason: "Synthetic end-to-end fixture; no model score." },
    },
    {
      variant_id: "7:20002:C>T",
      chromosome: "7",
      position: 20002,
      ref: "C",
      alt: "T",
      filters: ["PASS"],
      genotypes: [],
      match_status: "not_in_local_annotation_set",
      evidence: null,
      ml_assessment: { status: "not_scored", reason: "Synthetic end-to-end fixture; no model score." },
    },
    {
      variant_id: "17:30003:G>A",
      chromosome: "17",
      position: 30003,
      ref: "G",
      alt: "A",
      filters: ["PASS"],
      genotypes: [],
      match_status: "not_in_local_annotation_set",
      evidence: null,
      ml_assessment: { status: "not_scored", reason: "Synthetic end-to-end fixture; no model score." },
    },
  ],
}

test("loads synthetic VCF, displays results, and exports a PDF", async ({ page }) => {
  await page.route("**/api/analyze", async (route) => {
    const requestBody = route.request().postData() ?? ""
    expect(requestBody).toContain("annotation_dataset")
    expect(requestBody).toContain("synthetic_sample")
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        job_id: jobId,
        access_token: accessToken,
        state: "queued",
        status_url: `/jobs/${jobId}`,
        result_url: `/jobs/${jobId}/result`,
      }),
    })
  })
  await page.route(`**/api/jobs/${jobId}`, async (route) => {
    expect(route.request().headers()["x-job-token"]).toBe(accessToken)
    if (route.request().method() === "DELETE") {
      await route.fulfill({ status: 204, body: "" })
      return
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        job_id: jobId,
        state: "completed",
        stage: "completed",
        processed_variants: 3,
        error_code: null,
      }),
    })
  })
  await page.route(`**/api/jobs/${jobId}/result`, async (route) => {
    expect(route.request().headers()["x-job-token"]).toBe(accessToken)
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(result),
    })
  })
  await page.route("**/api/evaluation", async (route) => {
    await route.fulfill({
      status: 404,
      contentType: "application/json",
      body: JSON.stringify({
        status: "not_available",
        message: "No saved evaluation run was found for the GRCh38 research model.",
      }),
    })
  })

  const pageResponse = await page.goto("/")
  expect(pageResponse?.headers()["content-security-policy"]).toContain("frame-ancestors 'none'")
  expect(pageResponse?.headers()["x-content-type-options"]).toBe("nosniff")
  await page.getByRole("button", { name: /try synthetic sample/i }).click()
  await expect(page.getByText(/Synthetic sample only — artificial records/i)).toBeVisible()
  await page.getByRole("checkbox", { name: /research and education prototype/i }).check()
  await page.getByRole("button", { name: "Analyze local evidence" }).click()

  await expect(page.getByRole("heading", { name: "Analysis results" })).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText("SAMPLE DATA, NOT REAL ANNOTATIONS")).toBeVisible()
  await expect(page.getByText("Not in local annotation set").first()).toBeVisible()
  await expect(page.getByRole("heading", { name: /variant records per chromosome/i })).toBeVisible()

  const downloadPromise = page.waitForEvent("download")
  await page.getByRole("button", { name: "Export PDF" }).first().click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toMatch(/genomeai-local-history\.pdf/)

  await expect(page.getByText(/3 result record\(s\) · GenomeAI synthetic sample set/i)).toBeVisible()
  await expect(page.getByText("SAMPLE DATA").last()).toBeVisible()
  await page.getByRole("button", { name: "Delete all my data" }).click()
  await page.getByRole("button", { name: "Confirm delete all" }).click()
  await expect(page.getByText(/No saved analyses/i)).toBeVisible()
  await expect(page.getByRole("heading", { name: "Analysis results" })).toHaveCount(0)
  await page.getByRole("link", { name: "Model and Methods" }).click()
  await expect(page.getByRole("heading", { name: "No evaluation run yet" })).toBeVisible()
})
