# GenomeAI Final-Year Project Implementation Plan

## Project status

GenomeAI is a **research and education prototype, not for clinical use**. It must not be presented as diagnosing disease or providing medical advice.

| Phase | Status | Notes |
|---|---|---|
| Phase 0 — Audit | Done | Existing code inspected, primary issues verified, and target architecture documented. |
| Phase 1 — Correctness and contracts | Done | Canonical response contract, VCF upload validation, typed errors, demo-mode disclosure, and focused tests are implemented. |
| Phase 2 — Genomics data layer | Code complete; data pending | Parser, normalization, annotation builder/API, evidence contract, and fixture tests are implemented. No external genomic datasets have been downloaded or built. |
| Phase 3 — Machine-learning pipeline | Code complete; evaluation pending | Approved pipeline, contract, UI, docs, and synthetic-fixture verification are complete. No real-data training or performance metrics exist. |
| Phase 4 — Backend architecture | Implemented; Docker runtime unverified | FastAPI jobs, polling, typed proxy routes, cleanup, and Compose configuration are in place. |
| Phase 5 — Frontend features | Implemented; ROC/PR curve data unavailable | Upload consent and validation, results dashboard, local history/export, synthetic VCF flow, and evaluation-report state are implemented. No real evaluation report or curve coordinates exist yet. |
| Phase 6 — Privacy and security | Not started | Existing privacy and security controls have not been hardened. |
| Phase 7 — Testing and CI | Partial | Parser, contract, annotation, and ML fixture tests exist; Playwright and CI remain pending. |
| Phase 8 — Academic documentation | Partial | README, data guide, ML workflow, Model Card, and Datasheet exist; report outline, verified references, and viva preparation remain pending. |

**Phase gate:** Work on a phase only after its plan and any decisions requiring approval have been reviewed and the student confirms proceeding. Phases 0–4 have been accepted. Phase 2's real-data build and Phase 3's real-data evaluation remain pending and must not be inferred from code-only tests. Phase 5 is the current authorized phase; Phase 6 has not started.

## Ground rules and acceptance criteria

- Display **“Research and education prototype, not for clinical use”** in the application and generated reports, and state this clearly in project documentation.
- Do not claim the project diagnoses disease or provides medical advice.
- Never invent data sources, licenses, citations, evaluation results, or accuracy figures.
- Use only public datasets whose licenses permit the intended use. Record each dataset's source, release/version, download date, license, and processing steps in a data manifest.
- Keep synthetic examples only in a clearly identified demo mode. Never describe results from synthetic data as real-world or clinically validated.
- Log no genomic content. Avoid retaining uploaded genomic files unless retention is explicitly required and approved.
- Verify issues against current code before fixing them. Keep a record of the evidence and test the fix.
- Target Windows, Node.js LTS, and Python 3.10 or later. Give exact PowerShell commands and account for Windows interpreter and virtual-environment behavior.
- Report only measurements produced by committed, reproducible evaluation code. Describe limitations and uncertainty alongside metrics.

## Phase 0 — Audit (complete; no code changes)

### Completed

- [x] Traced the current flow from `npm run dev` through upload, API processing, Python attempt/fallback, frontend result rendering, and PDF export.
- [x] Mapped the current components and data flow.
- [x] Classified the existing behavior as lookup-based, heuristic, synthetic-data ML, UI-only, or broken/unsupported.
- [x] Verified the Python import failure: `from typing import ... Anya` raises `ImportError` in the available Python 3.10 interpreter.
- [x] Verified the Python/frontend response mismatch: `analyze_dna_file` returns `variants`, while the page reads `pathogenic_variants`.
- [x] Verified the API reads every upload with `file.text()` and does not validate file size, extension, encoding, or file signature.
- [x] Verified the UI advertises FASTQ/BAM and `.gz`, although there is no corresponding robust parser, BAM pipeline, or gzip decompression.
- [x] Verified variant matching uses hard-coded sequence substrings or a chromosome/position lookup, rather than normalized build + chromosome + position + REF + ALT.
- [x] Identified that the Python script writes diagnostic messages to stdout before JSON, which conflicts with the API's attempt to parse all stdout as JSON.
- [x] Recorded the selected Phase 1 choices: JSON Schema as canonical contract and a 50 MiB maximum upload.
- [x] No code or data files were changed during the audit.

### Audit references

- Frontend and PDF: [app/page.tsx](./app/page.tsx)
- API route and JavaScript fallback: [app/api/analyze/route.ts](./app/api/analyze/route.ts)
- Python parsing and model code: [scripts/dna_variant_analyzer.py](./scripts/dna_variant_analyzer.py)
- Package scripts and JavaScript dependencies: [package.json](./package.json)

### Current end-to-end flow

```mermaid
flowchart TD
    A["npm run dev"] --> B["Next.js application"]
    B --> C["Upload UI"]
    C -->|"FormData POST /api/analyze"| D["Next.js API route"]
    D --> E["Read upload as text; write shared temporary file"]
    E --> F["Spawn python3 analyzer"]
    F -->|"ImportError or other failure"| G["JavaScript text-pattern fallback"]
    F -->|"If Python path succeeds"| H["Python parser, lookup, synthetic-data models"]
    G --> I["pathogenic_variants response"]
    H --> J["variants response"]
    I --> K["Frontend maps and displays results"]
    J -->|"Response-key mismatch"| L["Frontend does not map Python results"]
    K --> M["Summary, recommendations, PDF"]
```

### Audit findings to carry into Phase 1

- The Python import currently fails. The API catches that failure and silently switches to the JavaScript fallback from the user's perspective.
- The JavaScript fallback is hard-coded text matching plus a content-hash adjustment, not an ML model, despite its ML naming.
- The Python ML models are trained on generated synthetic examples and hand-generated labels, not on the uploaded file or documented real genomic training data.
- Python diagnostic output precedes its JSON output; even after fixing the import, the API's `JSON.parse` of the complete stdout would fail unless logging is separated from machine-readable output.
- Python returns `variants` from the CLI code path; the frontend expects `pathogenic_variants`.
- The route uses the fixed temporary filename `temp_dna_data.txt`; concurrent requests can interfere.
- The UI progress indicator is timer-based, not backend progress.
- The UI claims FASTQ/BAM support, accepts `.gz`, and displays a 10 GB limit. The current backend does not implement these capabilities or enforce that limit.
- The model's generated disease labels and prediction-time disease mapping are inconsistent.
- An empty result is rendered as “No Pathogenic Variants Detected,” although the current pipeline cannot justify that conclusion.
- The repository scan did not surface a root README, Python dependency manifest, or test configuration. Existing local data files do not have a checked-in source/license manifest.
- In the inspected Windows environment, `python` resolves to Python 3.10, while `python3` resolves to a WindowsApps alias. The API's hard-coded `python3` command therefore needs an explicit, tested Windows strategy.

## Phase 1 — Correctness and contracts

**Plan:** Make the existing upload path deterministic and safe before adding new genomic or ML capability. Establish one JSON Schema contract, validate inputs, return typed errors, and ensure the UI reflects actual support.

**Decisions already recorded:** JSON Schema is the canonical response contract; set the initial upload limit to 50 MiB.

- [x] Define the canonical JSON Schema and validate the Python/Pydantic and TypeScript/Zod representations against it.
- [x] Align the Python CLI/API result shape and frontend response parsing.
- [x] Send diagnostic logs to stderr and keep stdout machine-readable JSON.
- [x] Configure platform-aware `PYTHON_BIN` selection and document the override in `.env.example`.
- [x] Validate file extension, size (50 MiB), gzip signature, UTF-8 encoding, empty content, and malformed VCF content.
- [x] Support VCF text and `.vcf.gz` decompression and validation.
- [x] Return typed, user-facing errors for unsupported formats, oversized files, empty/malformed files, and analysis failures.
- [x] Remove FASTQ/BAM/FASTA from the upload path and clearly mark them unsupported.
- [x] Replace the shared temporary filename with a unique per-request directory and cleanup in `finally`.
- [x] Add focused schema, upload-validation, and Python/fallback response tests.
- [x] Put the research/education, not-for-clinical-use disclaimer in the UI and generated PDF.
- [x] Add a 250 MiB decompressed `.vcf.gz` limit with a focused test.
- [x] Run `npm audit fix` without `--force`; the remaining advisories are reported in the Phase 2 completion notes.
- [x] Keep the legacy hard-coded variant table only in the explicitly labeled synthetic demo analyzer; the real annotation API does not use it.

**Verification completed before the Phase 2 work:**

- `npm run lint` — passed with no ESLint warnings or errors.
- `npm run typecheck` — passed.
- `npm test` — passed, 3 test files and 10 tests.
- `python -m pytest -q` — passed, 3 tests.
- Pylance Python syntax check — no syntax errors.
- `git diff --check` — passed.

The Python/fallback entrypoint test executed the Python analyzer on this Windows environment and validated both results against the canonical schema. No Phase 2 work or external genomic data was added.

The initial `npm install` reported 22 dependency advisories (7 moderate, 10 high, 5 critical). A non-forced `npm audit fix` was run as the approved Phase 1 follow-up; the latest `npm audit` reports 13 remaining (4 moderate, 6 high, 3 critical). npm only offers fixes that require breaking upgrades for the remaining findings; no `--force` was used.

**Exit checks:** valid VCF and `.vcf.gz` inputs produce schema-valid responses; malformed/unsupported/oversized inputs produce typed errors; the documented Python CLI path and fallback return schema-valid responses; temporary request data is isolated and cleaned up.

## Phase 2 — Genomics data layer (code complete; real-data build pending)

**Plan:** Implement a real, testable VCF data layer and traceable local annotations. Do not infer variants by searching arbitrary text.

**Approvals recorded:** use the approved 54-symbol demo-derived panel; default to GRCh38 and allow GRCh37; use Parquet; include and visibly flag ClinVar conflicting labels; expose global gnomAD frequency only; warn and proceed on header/build mismatch; use the approved ClinVar 2026-11-29, gnomAD v4.1.1 (GRCh38) / v2.1.1 (GRCh37), and NCBI RefSeq snapshots. Data plan, exact URLs, license notes, and download/build commands are in [docs/genomics-data-layer.md](./docs/genomics-data-layer.md).

- [x] Build a streaming VCF v4.x parser that handles header metadata, multiallelic splitting, GT phasing/missing alleles, FILTER, INFO, chromosome aliases, malformed records with line numbers, and empty variant bodies.
- [x] Add Hypothesis property-based coverage and fixed valid, multiallelic, malformed, and empty-body VCF fixtures.
- [x] Normalize sequence variants by trimming and reference-backed left alignment; reject REF/reference mismatches.
- [x] Provide GRCh37/GRCh38 selection and build-hint mismatch warnings; liftover is not implemented.
- [x] Match variants by build + chromosome + normalized position + REF + ALT.
- [x] Add a versioned ClinVar/gnomAD Parquet builder that reads user-downloaded VCFs, filters against the approved gene panel, and does not fabricate inputs.
- [x] Keep ClinVar reported labels verbatim, include conflicting records with a flag, and join gnomAD global exome AF where a coordinate/allele match exists.
- [x] Extend JSON Schema, Pydantic, Zod, and tests for annotation evidence and explicit unmatched status.
- [x] Generate a source/version/date/license/checksum/processing manifest alongside each locally built database.
- [ ] Download and build a real approved public-data database locally; no real records are currently available in the repository.

**Verification completed for Phase 2:** `npm run lint`, `npm run typecheck`, `npm test` (3 files, 11 tests), `py -3.10 -m pytest -q` (16 tests), `npm run build`, and `git diff --check` passed before Phase 3 changes. `npm audit` reported 13 remaining advisories (4 moderate, 6 high, 3 critical); no breaking/forced upgrades were applied. Fixed synthetic fixtures build a one-row Parquet database and exercise matched evidence, conflicting-label flags, global AF, unmatched behavior, schema validation, and Python CLI JSON output. This fixture count is not a real dataset count. No public dataset was downloaded, no real annotation database was built, and therefore no real database record count is available. The new ML SQLite sidecar requires rebuilding older local annotation outputs. Liftover is deferred.

## Phase 3 — Machine-learning pipeline

**Plan:** Replace synthetic training as the primary model with a reproducible research pipeline trained and evaluated on permitted, documented data. Keep synthetic behavior only as clearly labeled demo mode.

**Approvals recorded:** unmatched-only GRCh38 triage framing; ClinVar 2026-11-29 precedence; one-star, concordant binary labels with VUS/conflicts excluded from evaluation and retained as a separate probe; approved 54-gene panel; VEP 116 core consequence/amino-acid features and gnomAD v4.1.1 global AF; grouped-by-gene evaluation; majority/AF-only/logistic/RF/LightGBM, Platt calibration, SHAP; conformal prediction deferred.

- [x] Define the approved binary prediction task and ClinVar label policy; VUS and conflicting/discordant records never enter training, calibration, or test evaluation.
- [x] Record per-filter counts and preserve uncertain records in a separate `uncertain_probe.json` artifact.
- [x] Use non-label predictors only: normalized variant class, local VEP 116 consequence/impact/amino-acid fields, and local gnomAD global AF; no gene identity, ClinVar labels/review, submitter counts, or gene-level label aggregates as predictors.
- [x] Group train, calibration, and held-out test splits by gene; fit imputation, scaling, and encoders within sklearn pipelines inside training folds.
- [x] Implement majority, AF-only, logistic regression, random forest, and LightGBM comparisons with grouped GridSearchCV and fixed seeds.
- [x] Implement requested metrics, calibration reporting, gene-cluster bootstrap intervals, class balance, ablation, and gene/consequence error analysis.
- [x] Calibrate using a separate gene-grouped calibration split and return per-variant SHAP contributions for scored variants.
- [ ] Run a real-data training/evaluation after the approved public datasets are downloaded and the manifest/database are built; record the actual counts, split balance, metrics, and limitations.
- [x] Save versioned model/manifest artifacts and JSON/CSV experiment outputs; do not commit generated models or genomic inputs.
- [x] Add a placeholder-only [Model Card](./MODEL_CARD.md) and [Datasheet](./DATASHEET.md), plus a reproducible [ML workflow guide](./docs/ml-pipeline.md).
- [x] Keep the old synthetic model behind the explicit demo flag.
- [ ] Optional conformal prediction; deferred pending a real cohort and adequate held-out genes.

**Exit checks:** implementation tests pass, then metrics must come from a repeatable evaluation command and actual dataset split; limitations and class-level performance are reported; no metric is shown in the UI/docs unless generated by that evaluation. This phase is not yet complete: no real input data have been downloaded and no real evaluation metrics exist.

**Implementation verification:** `npm run lint` passed with no ESLint warnings/errors; `npm run typecheck` passed; `npm test` passed (3 files, 12 tests); `py -3.10 -m pytest -q` passed (20 tests); and `npm run build` completed successfully. The Next.js build skips its own lint/type validation, so those ran separately. Vitest emitted a Vite CJS API deprecation notice, not a test failure. The ML smoke test trains only on generated synthetic fixtures to verify code paths. No public genomic files were downloaded, no real annotation database/model was built, and no training row counts, split counts, performance metrics, or confidence intervals have been measured.

## Phase 4 — Backend architecture

**Plan:** Separate the web interface from genomic analysis and support durable progress/error reporting without logging genomic content.

- [x] Move Python analysis into a FastAPI service with health, upload, job-status, results, and delete endpoints.
- [x] Run analyses as background jobs and report backend stages and processed-variant counts through polling.
- [x] Define job expiration (one-hour result TTL), typed failures, active-job cancellation, and temporary-file cleanup.
- [x] Add Docker Compose for web + API and an `.env.example`; genomic databases, reference files, and VEP data remain external read-only mounts.
- [x] Preserve and document a non-Docker Windows setup path.
- [x] Add structured logs that contain job IDs and error codes but never genomic content.

**Decision:** Polling is implemented as requested; SSE remains optional future work. The approved one-hour result TTL and job-response definitions in the existing JSON Schema are implemented. No unresolved Phase 4 design decision remains.

**Implementation verification:** `npm run lint` passed; `npm run typecheck` passed after the Next.js build generated its types; `npm test` passed (4 files, 14 tests); `py -3.10 -m pytest -q` passed (28 tests); and `npm run build` completed successfully. `docker compose --env-file .env.example config` passed. `docker compose --env-file .env.example up --build` was attempted but could not contact the Docker Desktop Linux engine (`dockerDesktopLinuxEngine` pipe missing), so no image was built and no container was run. The API was tested with FastAPI `TestClient`; live Uvicorn + Next.js integration remains unverified. Pytest reported one Starlette `PendingDeprecationWarning` about `python_multipart`; it did not fail tests. No real-data metrics were changed or measured in this phase.

## Phase 5 — Frontend features

**Plan:** Make the interface accurately describe input support, show traceable evidence and uncertainty, and provide accessible feedback for each state.

- [x] Add drag-and-drop, client-side checks mirroring extension, encoding, 50 MiB upload, and 250 MiB decompression constraints, plus the reference-build selector. Server limits remain authoritative.
- [x] Require consent before every analysis. Consent covers synthetic demo submission; explain processing at the configured API and ephemeral upload cleanup.
- [x] Add a small, clearly labeled synthetic VCF sample. The sample is not a real person or a clinical/data claim; analysis still requires the configured local sample annotation set.
- [x] Drive progress from backend job stages and provide typed-error-specific next steps and empty/loading states.
- [x] Add a sortable/filterable variant table and keyboard-operable evidence drawer with source identifiers, versions, verbatim ClinVar labels, review status, global gnomAD AF, and explanations.
- [x] Keep unmatched research prototype scores visually separate from ClinVar. Explain that SHAP values describe the underlying classifier before Platt calibration, not the calibrated probability.
- [x] Add only chromosome counts and local-match counts; do not chart risk categories.
- [x] Add a Model and Methods page that reads the saved local evaluation report and shows an explicit no-run state when absent. Existing reports contain aggregate ROC-AUC/PR-AUC, calibration points, and confusion matrices, but no threshold-level ROC/PR curve coordinates; the UI states this instead of fabricating curves.
- [x] Generate local PDF reports with method, available data/model versions, limitations, and the research/non-clinical-use disclaimer.
- [x] Add result/settings-only IndexedDB history on the user's device, JSON/CSV/PDF export, and a confirm-before-delete control. Uploaded VCF files are not retained in history.
- [x] Add responsive layouts, labels, keyboard-operable controls, accessible statuses, and explicit empty/error states.
- [x] Add component tests for table sorting/filtering, evidence drawer, and typed errors; add a Playwright synthetic upload → results → PDF export flow.

**Approved decisions:** Consent is required for synthetic demo as well as user uploads. IndexedDB stores analysis results/settings only and never source VCFs. A read-only FastAPI evaluation-report endpoint plus Next.js proxy exposes only an existing saved `evaluation.json`.

**Implementation verification:** `npm run lint` passed; `npm run typecheck` passed after the production build; `npm test` passed (6 files, 23 tests); `npm run test:e2e` passed (1 Playwright test); `py -3.10 -m pytest -q` passed (29 tests, one Starlette multipart deprecation warning); and `npm run build` completed successfully. The Next.js build skips lint/type validation, so those checks ran separately. `git diff --check` passed. The Playwright workflow uses a mocked, all-unmatched synthetic result because this repository has no real evaluation or annotation data run. The Methods page displays the no-run state; the existing evaluator does not persist threshold-level ROC/PR curve coordinates, and the UI explicitly avoids fabricating those curves.

## Phase 6 — Privacy and security

**Plan:** Minimize genomic-data exposure and document the threat model.

- [ ] Obtain informed consent before upload.
- [ ] Retain no upload by default; delete ephemeral files after processing, including failures and cancellations.
- [ ] Ensure no genomic data reaches application logs, analytics, crash reports, or third-party services.
- [ ] Add rate limiting, request-size limits, content verification, and safe error responses.
- [ ] Run and review `npm audit` and `pip-audit`; address findings based on severity and impact.
- [ ] Write a short threat model covering upload, temporary storage, logs, local history, and dependencies.
- [ ] Evaluate client-side encryption only if persistent history is approved and required.

**Exit checks:** verify deletion behavior for success and failure paths; inspect logs/analytics for accidental genomic content; document remaining risks.

## Phase 7 — Testing and CI

**Plan:** Automate correctness, schema compatibility, user workflow, and reproducibility checks.

- [ ] Add pytest coverage for parser, annotation, and ML pipeline.
- [ ] Add a small-fixture training smoke test without claiming it is a meaningful performance evaluation.
- [ ] Add Hypothesis-based parser tests.
- [ ] Add Vitest/Jest tests for frontend logic and API contract behavior.
- [ ] Add API contract tests validating responses against the shared JSON Schema.
- [x] Add Playwright end-to-end upload → results → PDF test using a clearly labeled synthetic fixture.
- [ ] Add GitHub Actions for lint, type-check, tests, and coverage reporting.

**Exit checks:** CI runs the same relevant validation commands documented for local development; failures are visible and not swallowed by fallback behavior.

## Phase 8 — Academic submission documentation

**Plan:** Document the system and research decisions without making unsupported claims.

- [ ] Write a README with architecture diagram, setup, usage, supported formats, and limitations.
- [ ] Include the research/education, not-for-clinical-use disclaimer.
- [ ] Prepare a report outline: problem statement, related work, methodology, system design, implementation, results, limitations, ethics, and future work.
- [ ] Use only real, verifiable references; verify each citation before inclusion.
- [ ] Prepare viva questions and honest answers about parser design, reference builds, data filtering, leakage, evaluation, calibration, explainability, privacy, and limitations.
- [ ] Link the data manifest, Datasheet, Model Card, and reproducible evaluation commands.

**Exit checks:** another student can set up the project and reproduce documented results using the instructions and versioned inputs.

## Windows development and verification notes

Current frontend commands from PowerShell:

```powershell
Set-Location 'C:\Documents\college\4th year\sem 1\edai'
npm install
npm run dev
```

Then open the URL printed by Next.js, usually `http://localhost:3000`.

Check tool versions before development:

```powershell
node --version
npm --version
py -3.10 --version
```

When a Python environment is introduced, create and activate it in PowerShell:

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
```

If PowerShell activation is restricted, use the environment's executable directly rather than changing the machine-wide execution policy:

```powershell
.\.venv\Scripts\python.exe --version
```

The current API invokes `python3`, which may resolve differently from `python` on Windows. Phase 1 must make interpreter selection explicit and test the documented command. The existing Python analyzer currently fails its `Anya` import check; the audit reproduced this error. No build, automated test suite, or end-to-end upload test has yet been run.

## Phase-by-phase reporting template

At the start and end of each future phase, record:

1. Plan and decisions requiring approval.
2. Files created or changed.
3. Exact commands used to run and verify.
4. What was actually measured/tested and what remains unverified.

