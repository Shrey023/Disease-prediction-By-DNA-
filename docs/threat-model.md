# GenomeAI threat model

GenomeAI is a research and education prototype, not for clinical use. This document describes the local prototype's security controls and residual risks; it does not claim that the application is secure.

## Current data and deployment state

No real ClinVar/gnomAD annotation database, reference FASTA, or trained real-data model is present in the repository. The Model Card records that real-data training/evaluation has not been run. In the default Windows setup, the browser talks to Next.js on localhost and Next.js proxies to FastAPI on localhost. Docker Compose keeps the API service internal to the Compose network.

`GENOMEAI_API_URL` is server-side configuration, not request input. Its default is local; Compose configures `http://api:8000`. If an operator points it at a remote host, uploaded VCF contents are sent to that host. The consent notice tells users to verify the configured destination.

## Assets, actors, and entry points

**Assets**

- Uploaded VCF and decompressed VCF content.
- In-memory job state, access-token hashes, and analysis results.
- Temporary upload/decompression files.
- Browser IndexedDB history, which stores result/evidence and settings metadata, not source VCFs or job tokens.
- Local annotation databases, reference files, and optional local VEP installation/cache.

**Actors**

- The user uploading their own file.
- A malicious or careless user submitting malformed/oversized files or guessing job URLs.
- A malicious website attempting cross-origin requests to a locally running instance.
- The operator configuring the API endpoint, data mounts, VEP executable, and host filesystem.
- A person or process with access to the user's browser profile or analysis host.

**Entry points**

- `POST /api/analyze` in Next.js and `POST /jobs` in FastAPI.
- Job status, result, and delete routes through Next.js and FastAPI.
- Public health and evaluation-report endpoints.
- The configured `GENOMEAI_API_URL` and local `VEP_COMMAND_JSON` operator settings.
- Browser IndexedDB history and exports.

## Threats and controls

| Threat | Mitigation in code | Residual risk |
|---|---|---|
| Oversized, malformed, or misleading upload | Next proxy and FastAPI enforce a 50 MiB request/file cap; FastAPI checks extension, gzip signature and stream validity, UTF-8, a 250 MiB decompressed cap, 100:1 expansion ratio after 1 MiB, and 1 MiB VCF line limit while streaming. Typed errors are returned. | A file within the limits can still consume CPU, memory, or temporary disk. The browser checks are only UX; server checks are authoritative. |
| Gzip expansion/zip-bomb pattern | Absolute decompressed cap and a ratio cap are checked during decompression; both compressed and decompressed streams are processed in chunks. | Highly compressible but valid VCFs above the ratio threshold are rejected. This does not prevent all resource-exhaustion attacks. |
| Unauthorized access to a job | Job IDs use UUID4. Accepted jobs receive a separate 32-byte random bearer token; only its SHA-256 hash is retained by the API. Status, result, and delete require `X-Job-Token`; missing/incorrect token returns the same generic 401 response. The web client holds the token in memory and does not save it to IndexedDB. | A token exposed through browser compromise, extensions, debugging tools, or an XSS issue can be used until job deletion/expiry. Jobs and tokens are in-memory and are not shared across API processes. |
| Upload flood or unbounded job queue | Before the multipart body is parsed, each API process allows at most 5 submissions per minute and 4 queued/running jobs. The Next proxy also limits streamed request bodies. | Limits are process-local, not distributed, and do not account for multiple replicas. They can also deny service to other users sharing one process. No upstream network-level DDoS protection is included. |
| Proxy-target manipulation / SSRF through request input | Next routes pass fixed endpoint paths and use only server-side `GENOMEAI_API_URL`; query/body parameters cannot select the upstream. Tests verify a supplied `target` query parameter is ignored. | An operator can configure a remote or unsafe API URL. The app intentionally does not enforce local-only destinations; verify configuration before uploading. |
| Cross-origin access | No permissive CORS middleware is enabled. Browser requests use same-origin Next routes. Security headers include CSP `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, and a strict referrer policy. | CORS is not a CSRF defense. A hostile site may still attempt simple requests to a local instance; there are no cookies or ambient auth credentials, and upload/job caps reduce but do not eliminate resource abuse. |
| Script injection or clickjacking | Content Security Policy defaults to `'self'`, disallows objects and framing, and limits connections to same-origin. Vercel Analytics was removed. | Next.js inline bootstrap scripts require `'unsafe-inline'`; development additionally uses `'unsafe-eval'`. The static CSP is weaker than a per-request nonce policy. |
| Third-party disclosure | The app no longer loads Vercel Analytics. The analysis proxy sends content only to the configured API. Optional Ensembl VEP is launched locally with `--offline` and local cache settings. | A remote `GENOMEAI_API_URL` receives uploads. Next's Google font integration may fetch font assets at build time; runtime font assets are served by the app. Operator-provided VEP binaries/data are outside this repository's verification. |
| Genomic content in logs | Job logging uses structured event, job ID, and typed error-code fields. Original upload filenames are replaced with a fixed internal name before job storage. Failure-path tests assert that filenames, exception details, and variant coordinates are absent. | Server/framework access logs may include request paths and job IDs. Operators must not enable request-body or multipart debug logging. Host-level logs and telemetry are outside application control. |
| Temporary-file recovery or forensic access | Unique per-job temporary directories are removed on completion, failure, cancellation, deletion, and orderly shutdown. Cleanup failures are logged with job ID only. In-memory results expire after one hour or can be deleted earlier. | Removal is best-effort, not secure erasure. Abrupt termination, filesystem snapshots/backups, OS caches, storage wear-leveling, and permission errors can leave data. Results remain in memory until deletion/TTL/process exit. |
| Browser history exposure | IndexedDB stores analysis result/evidence and settings only; source VCF and access tokens are not stored. A delete-all control clears entries. | History is not encrypted (passphrase encryption was deferred), and same-profile scripts, browser extensions, malware, or another user of the profile may read it. Browser backups may persist after deletion. |
| Public evaluation/health endpoints | Health exposes only an OK status. Evaluation serves the configured aggregate evaluation report and returns a no-run state if absent. No user VCF is accepted by these endpoints. | Endpoints have no authentication; a configured evaluation report may contain more metadata than intended. Deployments should treat it as public output. |

## Operational controls and limits

- Keep the API bound to loopback for a non-Docker Windows run. Compose does not publish the API port to the host.
- Keep genomic files, model artifacts, VEP, and caches outside images; mounted data is read-only in Compose.
- Restrict filesystem access to the temp directory and configured data directories.
- Do not configure request-body logging, analytics containing upload metadata, or untrusted remote API/VEP endpoints.
- Review dependency audit output before deployment. Audit results describe package advisories, not proof that a vulnerable path is exploitable or unreachable in every deployment.
- Client-side history encryption is not enabled. If enabled later, a lost passphrase would make saved history unrecoverable and encryption would not protect a compromised browser.

## Dependency audit results

The local audit snapshot on 2026-12-01 reported 15 npm findings: 4 critical, 6 high, and 5 moderate. The coverage provider added for Phase 7 introduced two additional affected development-tool packages (`@vitest/coverage-v8` and `test-exclude`). `npm audit fix` previously made no version changes; current suggested fixes require major upgrades (Next.js 16, Vitest 5, and Zod 4 among them), which were not applied under the non-breaking-change constraint. The CI audit job prints these reports but is non-blocking while these known advisories remain. Vercel Analytics was removed from the application and its dependency manifest to avoid sending page telemetry to a third party.

| Package | Severity | Reachability in this project |
|---|---|---|
| `next` | Critical | Direct runtime dependency. The app uses the App Router, React Server Components, and route handlers, so some server request paths are active. No Server Actions, `next/image`, middleware, or rewrites were found; advisories specific to those features may not apply. Treat the aggregate Next.js findings as a deployment risk; applicability was not proven advisory-by-advisory. |
| `@vitest/coverage-v8` | Critical | Development coverage provider only; its audit finding follows the vulnerable Vitest dependency tree and is not part of the production server. |
| `vitest` | Critical | Development/test dependency only; the app does not expose the Vitest UI/server. |
| `tinypool` | Critical | Vitest test-runner dependency only. |
| `zod` | High | Direct runtime dependency used to validate API/proxy responses. The parsing path is active; the audit advisory concerns memory exhaustion for oversized constrained collections. No malicious response was tested, so exact triggerability is unverified. |
| `@next/eslint-plugin-next` | High | Development/lint dependency only. |
| `eslint-config-next` | High | Development/lint dependency only; not included in the production request path. |
| `glob` | High | Transitive lint/tooling dependency. The app does not invoke its CLI with upload-controlled arguments. |
| `postcss` | High | Build-time CSS tooling; uploaded VCF data is not processed as CSS. |
| `vite` | High | Vitest/test tooling only; not used by the Next production server. |
| `@vitest/mocker` | Moderate | Vitest test-runner dependency only. |
| `esbuild` | Moderate | Vite/Vitest test tooling only; not used by the deployed app. |
| `minimatch` | Moderate | Transitive lint/tooling dependency. |
| `test-exclude` | Moderate | Coverage/test tooling dependency only. |
| `vite-node` | Moderate | Vitest test-runner dependency only. |

`pip-audit -r requirements-dev.txt` on 2026-12-01 found four package/version rows representing two distinct advisories:

| Package | Severity | Reachability in this project |
|---|---|---|
| `pyarrow 19.0.1` (`PYSEC-2026-113`) | High (CVSS 7.0) | Used for local Parquet annotation data, not for user-uploaded Arrow IPC files. The reviewed advisory states the vulnerable pre-buffering function is not exposed through Python bindings, so the described path is not reachable through this application's PyArrow usage. Fix 23.0.1 is outside the current `<20` constraint and would be a major-version change. |
| `pytest 8.4.2` (`PYSEC-2026-1845`) | Medium (CVSS 6.8) | Test-only dependency; not used by the deployed API. The issue is specific to Unix `/tmp` handling; this project's target run path is Windows, though Ubuntu CI may be affected. Fix 9.0.3 is outside the current `<9` constraint. |

The duplicate Python rows arise from the development requirements including the base requirements. No Python dependency changes were made because the available patched versions exceed the existing major-version bounds. Audit commands did not execute proof-of-concept payloads; reachability notes are based on current call paths and the cited advisory descriptions.
