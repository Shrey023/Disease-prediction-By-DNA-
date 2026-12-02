# GenomeAI

![CI](https://github.com/Shrey023/Disease-prediction-By-DNA-/actions/workflows/ci.yml/badge.svg)

GenomeAI is a **research and education prototype, not for clinical use**. It does not diagnose disease, provide medical advice, or rule out any condition.

## Current analysis

- Accepts `.vcf` and `.vcf.gz` uploads up to 50 MiB compressed and 250 MiB decompressed.
- Uses the selected GRCh37 or GRCh38 reference and a local Parquet annotation subset. Header/build conflicts are shown as warnings; analysis follows the user's selection.
- Matches normalized variants by reference build, chromosome, position, REF, and ALT.
- Displays source-reported ClinVar labels and review status verbatim, flags conflicting ClinVar records, and optionally shows global gnomAD exome allele frequency.
- Unmatched variants are described as **not in the local annotation set**, not as benign or low risk.
- Phase 3 defines an unmatched-only GRCh38 research score. A score is shown only when the local model artifact and VEP configuration are available, and never for a ClinVar match. See the [Model Card](./MODEL_CARD.md) for the recorded evaluation status and limitations.
- A tiny, hand-written synthetic annotation database and mini-reference are bundled for the offline demo only. Real ClinVar/gnomAD annotations and a real-data model are not bundled; real annotation analysis still requires the approved data downloads and build steps below.
- FASTQ, BAM, and FASTA are not supported as uploads. FASTQ/BAM would require alignment and variant calling; an ordinary SNV/indel VCF does not represent the HTT CAG repeat expansion. APOE variants are risk factors, not deterministic disease calls.

The legacy synthetic Python model and heuristic fallback are isolated demo code only. The API does not fall back to either demo when the annotation database is unavailable.

## Frontend workflow

- Choose `.vcf` or `.vcf.gz`, select GRCh37/GRCh38, and acknowledge the processing notice before starting any analysis. The browser and API enforce extension, encoding, gzip, 50 MiB compressed, 250 MiB decompressed, 100:1 gzip expansion-ratio, and 1 MiB per-line limits.
- **Try synthetic sample** loads [`public/demo/sample-synthetic.vcf`](./public/demo/sample-synthetic.vcf) and explicitly selects the bundled `GenomeAI synthetic sample set`; ordinary uploads never fall back to it. Its artificial coordinates use GRCh38 only as the API selector and do not represent real GRCh38 loci. The UI, API response, evidence drawer, and PDF show **SAMPLE DATA, NOT REAL ANNOTATIONS**. No real genes or disease claims are attached, and the sample label is explicitly not a real classification.
- The upload form's **More synthetic test fixtures** controls load unmatched, multi-allelic, malformed, and gzipped matching files through the same submission path. Every VCF header marks its contents as synthetic test data, not a real person's genome.
- Rebuild the bundled sample database without downloading any external data:

  ```powershell
  py -3.10 scripts/build_synthetic_sample_database.py
  ```

  This reads `Data/synthetic-sample/annotations.csv` and the artificial `reference.fa`, then writes `reference.fa.fai`, `annotations.parquet`, and its manifest deterministically. The generated Parquet is included for offline use. The sample dataset is not a substitute for real annotations.
  On Linux, run `python3 scripts/build_synthetic_sample_database.py`.
- Results show source evidence separately from unmatched-only research prototype scores. SHAP contributions are identified as describing the underlying classifier before Platt calibration, not as additive explanations of the calibrated probability.
- The Model and Methods page reads `evaluation.json` from the mounted GRCh38 model directory. With no saved report it displays **No evaluation run yet**. The current evaluator report stores aggregate ROC-AUC/PR-AUC, calibration points, and a confusion matrix, but does not store ROC/precision-recall curve coordinates; the page does not fabricate those curves.
- Browser history is kept in IndexedDB on this device and contains analysis results/settings only, never the source VCF or per-job access token. It is not encrypted or synced. JSON, CSV, and PDF exports are generated in the browser. **Delete all my data** clears saved history and the current in-memory selection/results; history actions are disabled while a job is active.
- Uploads go to the server-configured analysis API; the default is local, but an operator can configure a remote endpoint, which then receives the VCF. Vercel Analytics is not included. If configured, VEP runs offline on the analysis server using its local executable/cache.

## Run locally on Windows

Requirements: Node.js LTS and Python 3.10 or later.

```powershell
Set-Location 'C:\Documents\college\4th year\sem 1\edai'
npm install
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env.local
```

Run `py -3.10 scripts/build_synthetic_sample_database.py` to reproduce the bundled sample Parquet and manifest. Set the `GRCh37_REFERENCE_FASTA`, `GRCh38_REFERENCE_FASTA`, and `ANNOTATION_DB_GRCh37` / `ANNOTATION_DB_GRCh38` paths in `.env.local` only when you have prepared real annotation data. `SAMPLE_ANNOTATION_DB` and `SAMPLE_REFERENCE_FASTA` point to the bundled synthetic files by default and are used only by the demo button. If dependencies were installed into `.venv`, set `PYTHON_BIN=.\.venv\Scripts\python.exe`; otherwise leave it blank. `PYTHON_BIN` is retained for the isolated demo CLI; the analysis API now runs as FastAPI.

Start the API in PowerShell terminal 1:

```powershell
py -3.10 -m uvicorn api.main:app --host 127.0.0.1 --port 8000 --env-file .env.local
```

Start Next.js in PowerShell terminal 2:

```powershell
npm run dev
```

Open the URL printed by Next.js, usually `http://localhost:3000`.

The web server submits jobs through `/api/analyze`, polls `/api/jobs/{job_id}`, and fetches `/api/jobs/{job_id}/result`. The FastAPI service exposes `POST /jobs`, `GET /jobs/{job_id}`, `GET /jobs/{job_id}/result`, `DELETE /jobs/{job_id}`, and `GET /health`. Each accepted job returns a random access token; the browser keeps it in memory and sends it in `X-Job-Token` for status, result, and delete requests. The API accepts at most 5 job submissions per minute and 4 queued/running jobs per process. These in-memory limits are not shared across multiple API processes. Status reports the current backend stage and number of processed variants; it does not invent a completion percentage. Temporary files are removed on completion, failure, cancellation, deletion, and orderly shutdown on a best-effort basis; deletion is not secure erasure and abrupt process/host failure can leave files behind. Completed in-memory results expire after one hour, or earlier when deleted. Job-event logs contain event names, job IDs, and typed error codes, not VCF contents or original filenames.

The Next.js proxy uses only the server-configured `GENOMEAI_API_URL`; request parameters cannot change its destination. Browser API calls are same-origin and the FastAPI service does not enable cross-origin access. See [docs/threat-model.md](./docs/threat-model.md) for mitigations and residual risks.

## Run with Docker Compose

Docker is optional. Copy `.env.example` to `.env`, then set `GENOMEAI_DATA_DIR`, `VEP_INSTALL_DIR`, and `VEP_CACHE_DIR` to the local directories you prepared. For Docker Desktop on Windows, use an absolute drive path such as `C:/Users/you/genomeai/data` for these Compose mount values. Set `VEP_COMMAND_JSON` to `["/opt/ensembl-vep/vep"]` only when that executable and the matching offline VEP cache are mounted.

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Open `http://localhost:3000`. Stop the services with `docker compose down`; this does not remove your host data. The Docker build context excludes local genomic inputs, reference files, annotation databases, model artifacts, and environment files. Compose mounts the data, the small synthetic sample directory, and VEP directories read-only; none of those datasets or caches are copied into either image.

## Download and build data

See [docs/genomics-data-layer.md](./docs/genomics-data-layer.md) for the approved ClinVar, gnomAD and NCBI RefSeq snapshots, source/license notes, Windows/WSL2 download commands, Parquet generation, and manifest fields. Data files are intentionally excluded from Git.

See [docs/ml-pipeline.md](./docs/ml-pipeline.md), [MODEL_CARD.md](./MODEL_CARD.md), and [DATASHEET.md](./DATASHEET.md) for the approved label policy, feature availability, local VEP setup, grouped evaluation workflow, and current no-real-data/no-metrics status.

## Checks

```powershell
npm run lint
npm run typecheck
npm run test:coverage
npx playwright install chromium
npm run test:e2e
py -3.10 -m pytest --cov=api --cov=scripts --cov-report=term-missing --cov-report=xml:coverage.xml -q
```

Playwright starts Next.js on port 3100 and uses a mocked job response with the synthetic VCF; this tests the frontend flow, not real model inference. Vitest also has a live local FastAPI fixture integration test through the Next route handlers. All CI tests use fixtures only: workflows do not download ClinVar, gnomAD, reference FASTAs, or VEP caches. See [docs/testing.md](./docs/testing.md) for Windows/Linux commands, coverage artifacts, and the non-blocking dependency audit. These checks do not constitute clinical validation. No real-data annotation count or model-performance metric is available until the downloaded inputs are processed locally.

## Project layout

- `app/page.tsx` and `components/genomeai/`: upload, consent, real backend progress, sortable results, evidence drawer, local IndexedDB history, and browser-generated exports.
- `app/api/analyze/route.ts`: thin upload proxy to the FastAPI job service.
- `app/methods/page.tsx` and `app/api/evaluation/route.ts`: read-only evaluation report view; no-run and unavailable-curve states use no placeholder figures.
- `api/main.py` and `api/jobs.py`: typed API endpoints, background-job lifecycle, progress, and one-hour TTL cleanup.
- `lib/analysis-response.ts`: Zod validation against the canonical JSON Schema.
- `scripts/vcf_parser.py`: streaming VCFv4 parser with multiallelic splitting and GT parsing.
- `scripts/variant_normalization.py`: reference-backed trim and left alignment.
- `scripts/annotation_store.py`: local annotation Parquet builder/reader, including legacy Parquet compatibility and generic source identity fields.
- `scripts/vcf_annotation_analyzer.py`: annotation API entry point.
- `scripts/dna_variant_analyzer.py`: legacy synthetic ML demo, not used for API annotations.
- `schemas/analysis_response.schema.json`: canonical response schema.
- `Data/gene_panel.txt`: approved 54-symbol demo-derived panel; not a claim that every gene is suitable for clinical interpretation.
