# Testing and CI

GenomeAI is a research and education prototype, not for clinical use. CI runs
only against synthetic fixtures. It does not download ClinVar, gnomAD, reference
FASTAs, annotation databases, trained models, or VEP executables/caches.

## GitHub Actions

The `CI` workflow runs on pushes and pull requests with read-only repository
permissions and no secrets:

- **Node checks and coverage:** Node.js 24, Python 3.10 for existing
  Python-backed Vitest tests, `npm ci`, lint, type-check, Vitest coverage, and
  production build. The `node-coverage` artifact contains text, LCOV, and
  JSON-summary reports.
- **Python tests and coverage:** Python 3.10, installation from
  `requirements-dev.txt`, and pytest with coverage for `api` and `scripts`. The
  `python-coverage` artifact contains `coverage.xml`.
- **Playwright end-to-end:** installs Chromium and runs the browser tests.
  Playwright traces are uploaded if this job fails.
- **Dependency audit:** runs `npm audit --audit-level=high` and `pip-audit`.
  This job is non-blocking while the already documented major-upgrade
  advisories remain. Review the current package/severity/reachability inventory
  in [the threat model](./threat-model.md); newly reported findings should be
  distinguished from those known advisories.

There are no coverage thresholds. Each run prints the measured coverage and
uploads its report; no percentage is assumed or fabricated. The live-ish proxy
integration test starts a fixture-only FastAPI process and calls the Next.js
route handlers directly. Requests from those handlers use real local HTTP to
FastAPI; it does not launch a separate Next.js server. It validates job
submission, polling, result retrieval, deletion, tokens, and the typed error
responses without relying on real genomic data.

### Current measured coverage snapshot

The local Windows run on 2026-12-01 used Node.js 22.13.0 and Python 3.10.0:

- Vitest: **15.56% statements/lines**, **57.58% branches**, and **29.75%
  functions** across the configured `app`, `components`, and `lib` sources.
  The overall number includes untested pages and UI components.
- pytest: **69% statement coverage** across `api` and `scripts`.

These are observed test-run numbers, not targets or thresholds. GitHub Actions
uses the approved Node.js 24 runtime and Linux; those results remain unverified
until the first hosted workflow run.

## Run checks on Windows

From PowerShell at the repository root:

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:PYTHON_BIN = (Resolve-Path .\.venv\Scripts\python.exe).Path
npm ci
npm run lint
npm run typecheck
npm run test:coverage
npm run build
py -3.10 -m playwright install chromium
npm run test:e2e
py -3.10 -m pytest --cov=api --cov=scripts --cov-report=term-missing --cov-report=xml:coverage.xml -q
```

`PYTHON_BIN` lets the Vitest integration test start the same Python interpreter
where FastAPI and the development dependencies were installed. If Python 3.10
is available only through the Python Launcher, the explicit `.venv` executable
avoids relying on `python` being on `PATH`.

## Run checks on Linux

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
export PYTHON_BIN="$(command -v python)"
npm ci
npm run lint
npm run typecheck
npm run test:coverage
npm run build
npx playwright install --with-deps chromium
npm run test:e2e
python -m pytest --cov=api --cov=scripts --cov-report=term-missing --cov-report=xml:coverage.xml -q
```

The exact-case `Data/` versus `data/` test is skipped on Windows because
case-insensitive filesystems cannot prove that distinction. Ubuntu CI runs it
on a case-sensitive filesystem.

## Optional dependency audits

Run the same reports locally with:

```bash
npm audit --audit-level=high
python -m pip install pip-audit
pip-audit -r requirements-dev.txt
```

PowerShell users can run the Python commands with `py -3.10 -m pip ...` and
`py -3.10 -m pip_audit ...` as appropriate. These commands may exit nonzero for
the advisories already listed in the threat model; the workflow deliberately
keeps that audit job non-blocking so new advisories remain visible without
blocking merges on the known major-version upgrades.
