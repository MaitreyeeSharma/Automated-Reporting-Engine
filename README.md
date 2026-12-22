# Automated Reporting Engine

## Problem

A successful report export can still hide missing rows or changed totals. Analysts need a reproducible way to reconcile each batch against its source.

See the [system architecture](#architecture) for the main pipeline.

## Batch reconciliation

Enter one row per batch. Source and warehouse pairs hold row count and total in integer cents. Deltas are warehouse minus source. Matching totals alone cannot prove row equality.

![Batch reconciliation running locally with fictional input](review/preview.png)

Download the repository and open [review/index.html](review/index.html) locally. Expand **Edit input records**, change the example JSON and select **Apply changes**. Filter the table to export just the visible rows. This standalone tool processes up to 500 records in memory and has no live connection to the main application.

Run `node review/analysis.test.cjs` from the repository root to check the calculations and input validation with Node.js 22.

## Project overview

**Turn recurring CSV, Excel or SQLite extracts into a validated SQLite warehouse, an Excel management report and a monitoring dashboard.**

[![CI](https://github.com/MaitreyeeSharma/automated-reporting-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/MaitreyeeSharma/automated-reporting-engine/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![Ruff](https://img.shields.io/badge/lint-ruff-orange)
![mypy](https://img.shields.io/badge/types-mypy-informational)
![Docker](https://img.shields.io/badge/container-docker-2496ED)

![Dashboard running on fictional demo data](docs/dashboard.png)

## Overview

Many teams build their monthly reports by hand from data extracts: copy files around, paste into a spreadsheet, and hope nothing was loaded twice or loaded half-broken. This project automates that job as a batch ETL pipeline. It checks every incoming file against a data contract, loads only files that are new or changed, keeps a full audit trail, and produces a formatted Excel report plus a read-only dashboard. It is meant for analysts and data engineers who need a repeatable, traceable reporting run without operating a database server.

**Highlights**

- **Whole-batch validation**: one bad row rejects the batch, so the warehouse never holds a partial load. Error reports name the column, rule and row numbers, never the values.
- **Incremental loading**: SHA-256 fingerprints let reruns skip unchanged files; `--force` reloads them.
- **Idempotent upserts**: keyed on `record_id`, so replaying a batch never duplicates rows.
- **Audit trail**: one row per batch with run id, status, fingerprint, row counts and duration.
- **Excel report and dashboard**: a styled three-sheet workbook, replaced atomically, and a Panel + Plotly monitor.
- **Production basics**: versioned schema migrations, env-driven settings, JSON logs, documented exit codes, Docker image and CI.

## Table of contents

- [Tech stack](#tech-stack)
- [Architecture](#architecture)
- [Getting started](#getting-started)
- [Usage](#usage)
- [Configuration](#configuration)
- [Project structure](#project-structure)
- [Testing and quality](#testing-and-quality)
- [Design decisions](#design-decisions)
- [Limitations](#limitations)
- [Changelog](#changelog)

## Tech stack

| Layer | Technology |
|---|---|
| Language | Python 3.11, 3.12 |
| Data processing | Pandas |
| Storage | SQLite (`PRAGMA user_version` migrations) |
| Excel I/O | OpenPyXL, xlrd |
| Dashboard | Panel, Plotly |
| Quality | pytest, pytest-cov, Ruff, mypy, pre-commit |
| Delivery | Docker (multi-stage, non-root), Docker Compose, GitHub Actions |

## Architecture

```mermaid
flowchart LR
    S[Source file<br/>or directory] --> F{SHA-256<br/>changed?}
    F -->|no| K[Skip]
    F -->|yes| I[Ingest<br/>CSV / Excel / SQLite]
    I --> V{Validate<br/>whole batch}
    V -->|rejected| A[(Audit trail)]
    V -->|accepted| W[(SQLite warehouse)]
    W --> R[Excel report]
    W --> D[Panel dashboard]
    K --> A
    W --> A
    A --> D
```

**How it works**

1. The engine reads a single file (`--source`) or every CSV/Excel file in a directory (`--source-dir`).
2. Each file's SHA-256 is compared with its last successful load. Unchanged files are skipped and audited as `skipped`.
3. New or changed files are validated in full. Any rule failure rejects that batch and leaves the warehouse untouched.
4. Accepted rows are upserted on `record_id` through a staging table; the fingerprint is recorded in the same transaction.
5. The Excel report is rebuilt in a temp file and swapped in atomically. Every outcome lands in `pipeline_audit`.
6. The dashboard reads the warehouse and audit tables in read-only mode.

| Module | Responsibility |
|---|---|
| `src/reporting/cli.py` | `reporting-engine` console script and exit codes |
| `src/reporting/pipeline.py` | Orchestration, incremental skip logic, run results |
| `src/reporting/ingestion.py` | Source adapters, fingerprints, directory discovery |
| `src/reporting/validation.py` | Data contract and value-free validation reports |
| `src/reporting/store.py` | Schema migrations, upserts, fingerprints, audit trail |
| `src/reporting/reports.py` | Excel workbook generation |
| `src/reporting/monitoring.py` | Exception screening and audit KPIs |
| `src/reporting/dashboard.py` | Panel dashboard (`monitor.py` is the serve shim) |
| `src/reporting/config.py` | Settings and defaults, `REPORTING_*` overrides |
| `src/reporting/demo.py` | Deterministic fictional demo data |

## Getting started

### Prerequisites

- Python 3.11 or newer
- Docker with Compose (optional, for the container workflow)
- `make` (optional; every target has a plain command equivalent)

### Installation

```bash
git clone https://github.com/MaitreyeeSharma/automated-reporting-engine.git
cd automated-reporting-engine
python -m venv .venv
source .venv/bin/activate        # macOS / Linux
# .venv\Scripts\Activate.ps1     # Windows PowerShell
# .venv\Scripts\activate.bat     # Windows cmd
pip install -e ".[dashboard]"    # add ,dev for tests and linters: ".[dev,dashboard]"
```

### Run locally

```bash
make demo        # generate demo data, load it twice, print the audit trail
make dashboard   # serve the dashboard on http://localhost:5006
```

Without `make`, use the commands in [Usage](#usage).

### Run with Docker

```bash
mkdir -p data/incoming && cp sample_data/records.csv data/incoming/
docker compose up --build
```

The `pipeline` service loads `./data/incoming` (mounted read-only) into the named `warehouse` volume and exits. The `monitor` service then serves the dashboard at http://localhost:5006 from the same volume. Copy the report out with:

```bash
docker compose cp pipeline:/data/warehouse/report.xlsx ./report.xlsx
```

The image runs as a non-root user with `reporting-engine` as its entrypoint, so `docker run --rm automated-reporting-engine:local --help` works directly.

## Usage

**1. Generate demo data.** The demo is fictional: 2,880 records over 24 months (2024-01 to 2025-12), four departments and three regions, with a deliberate Technology spike in 2025-08 for the exception screen to find.

```bash
reporting-engine generate-demo --monthly-dir output/incoming
# Wrote 24 monthly files to output/incoming
```

**2. First run loads every file.** `run` prints a JSON summary to stdout; logs go to stderr.

```bash
reporting-engine run --source-dir output/incoming
```

```json
{
  "run_id": "...",
  "status": "success",
  "rows_inserted": 2880,
  "files_loaded": 24,
  "files_skipped": 0,
  "files_failed": 0,
  "report": "output/report.xlsx",
  "files": [ ... ]
}
```

**3. Rerun skips unchanged files.** Each file is hashed, no rows are loaded and the existing report is left in place. The run status is `skipped` with `files_skipped: 24` and `rows_loaded: 0`. Add `--force` to reload anyway.

```bash
reporting-engine run --source-dir output/incoming
```

**4. Inspect the audit trail.** Columns: `started_at`, `run_id`, `status`, `source_name`, `rows_read`, `rows_inserted`, `rows_updated`, `duration_ms`, `message`. Use `--json` for machine-readable output.

```bash
reporting-engine audit --limit 5
```

**5. Open the dashboard.**

```bash
panel serve monitor.py --show
```

| Tab | Contents |
|---|---|
| Executive report | KPI cards (runs, success rate, warehouse records, exceptions), monthly trend, amount by department, exception table |
| Operations | Run audit trail, loaded source files, full segment detail |

The sidebar has an exception-threshold slider and a refresh button. The Excel report (`output/report.xlsx`) has three sheets: **Monthly Detail**, **Monthly Totals** and **Exceptions**, each with frozen, filterable headers.

### Data contract

| Column | Rule |
|---|---|
| `record_id` | Required, non-blank, unique within the batch; stable across batches (upsert key) |
| `date` | Required, parseable; stored as ISO `YYYY-MM-DD` |
| `department` | Required, non-blank, whitespace trimmed |
| `region` | Required, non-blank, whitespace trimmed |
| `amount` | Required, numeric and finite; source units |

Extra columns are ignored. Exceptions compare a month with the preceding calendar month for the same department and region, only when that baseline is at least 1.0 in absolute value. They are screening flags, not statistical anomalies. `sample_data/records.csv` is a five-row fixture for quick checks.

<details>
<summary><strong>CLI reference and exit codes</strong></summary>

```text
reporting-engine [--version] [--log-level LEVEL] [--log-format text|json] COMMAND

  run            --source FILE | --source-dir DIR  [--database PATH] [--report PATH]
                 [--sql-table source_records] [--force] [--exception-threshold 0.30]
  generate-demo  [--output FILE | --monthly-dir DIR] [--seed 42]
  audit          [--database PATH] [--limit 20] [--json]
```

- `--source` accepts `.csv`, `.xls`, `.xlsx`, `.sqlite` or `.db`. SQLite sources need `--sql-table source_records`.
- In `--source-dir` mode each file is an independent batch: a rejected file is audited while the rest still load, and the run exits with code 3.

| Exit code | Meaning |
|---|---|
| 0 | Success, including runs where every file was skipped as unchanged |
| 1 | Runtime failure (unreadable source, storage or report error) |
| 2 | Usage or configuration error |
| 3 | At least one batch rejected by validation |

</details>

<details>
<summary><strong>Scheduling examples</strong></summary>

The engine is a batch job; schedule it with whatever runs jobs in your environment. Because unchanged files are skipped, running it more often than data arrives is cheap.

Cron, every weekday at 06:30:

```cron
30 6 * * 1-5  cd /srv/reporting && .venv/bin/reporting-engine --log-format json run --source-dir /srv/reporting/incoming >> /var/log/reporting-engine.log 2>&1
```

GitHub Actions (example only; not configured in this repository):

```yaml
on:
  schedule:
    - cron: "30 6 * * 1-5"
jobs:
  report:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-python@v6
        with:
          python-version: "3.12"
      - run: pip install .
      - run: reporting-engine run --source-dir data/incoming
```

</details>

## Configuration

Settings come from environment variables. CLI flags take precedence.

| Variable | Default | Purpose |
|---|---|---|
| `REPORTING_DB` | `output/warehouse.db` | Warehouse path (CLI and dashboard) |
| `REPORTING_REPORT` | `output/report.xlsx` | Excel report path |
| `REPORTING_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `REPORTING_LOG_FORMAT` | `text` | `text` or `json` (one object per line) |
| `REPORTING_EXCEPTION_THRESHOLD` | `0.30` | Month-over-month change flagged as an exception |
| `REPORTING_MAX_ERROR_EXAMPLES` | `5` | Example row numbers listed per failed rule |

## Project structure

```text
automated-reporting-engine/
├── src/reporting/          # package: CLI, pipeline, ingestion, validation, store, reports, dashboard
├── tests/                  # pytest suite
├── sample_data/records.csv # five-row fixture
├── scripts/                # dashboard screenshot helper (Playwright, optional)
├── docs/dashboard.png      # README screenshot
├── monitor.py              # `panel serve` entry point
├── Dockerfile              # multi-stage, non-root image
├── docker-compose.yml      # pipeline + monitor services
├── Makefile                # install, lint, typecheck, test, check, demo, dashboard
├── .github/workflows/ci.yml
├── pyproject.toml
└── CHANGELOG.md
```

## Testing and quality

```bash
pip install -e ".[dev,dashboard]"
make check        # runs all three below
make lint         # ruff check . && ruff format --check .
make typecheck    # mypy
make test         # pytest --cov --cov-report=term-missing
```

128 tests, about 99.8% coverage (the dashboard module is excluded from coverage; the gate is 85%).

**What is covered**

- Validation rules and value-free error reports
- Idempotent upserts, fingerprint skip, `--force` and file reverts
- Directory mode, including mixed accepted and rejected batches
- Schema migrations, including legacy upgrade and rollback
- CLI exit codes, report sheets and formatting, atomic report replacement
- Row values never reaching logs, exception messages or the audit table

**What CI runs** (on every push to `main` and every pull request)

- Lint (Ruff) and type check (mypy)
- Tests on Python 3.11 and 3.12 with the coverage gate
- End-to-end demo run asserting the first run loads 24 files / 2,880 rows and the second skips all 24, plus a dashboard render smoke test
- Docker build and a CLI smoke test inside the container

Pre-commit hooks (Ruff, mypy, basic file checks) are in `.pre-commit-config.yaml`.

## Design decisions

- **Reject whole batches.** Partial loads make totals silently wrong. A rejected batch leaves the warehouse and the last good report untouched and is easy to resubmit.
- **Fingerprint by content, compare with the latest load of that name.** Reverting a file to earlier content counts as a change and is reloaded, not skipped.
- **Fingerprint and data commit together.** The upsert and the `source_files` row share a transaction, so a crash cannot mark a file loaded without its data.
- **Value-free errors.** Reports and audit messages carry columns, rules, row numbers and counts only; third-party error messages are reduced to their type name.
- **SQLite with `user_version` migrations.** No server to run for a single-writer batch job, and the schema can still evolve; older databases upgrade in place.
- **Atomic report replacement.** Readers see either the previous complete workbook or the new one.

## Limitations

- Single writer: one pipeline process at a time.
- Source identity is the file name; two directories with the same `batch.csv` share one fingerprint history.
- Database commit and report write are not one transaction; a report failure is audited as `report_failed` and `--force` regenerates it.
- Directory mode is non-recursive and loads CSV/Excel only; SQLite sources use `--source`.
- Validation is schema-level; no referential checks against master data.
- Amounts stay in source units; no currency conversion.

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for release notes.
