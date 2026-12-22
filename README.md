# Automated Reporting Engine

[![CI](https://github.com/MaitreyeeSharma/automated-reporting-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/MaitreyeeSharma/automated-reporting-engine/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![Ruff](https://img.shields.io/badge/lint-ruff-orange)
![mypy](https://img.shields.io/badge/types-mypy-informational)
![Docker](https://img.shields.io/badge/container-docker-2496ED)

A batch ETL and reporting tool that turns recurring CSV, Excel or SQLite extracts into a
validated SQLite warehouse, an Excel management report and a read-only operations
dashboard. Every batch is validated in full before anything is written, loaded
idempotently, fingerprinted so unchanged files are skipped on the next run, and recorded
in an audit trail.

![Dashboard running on fictional demo data](docs/dashboard.png)

## Features

- **Ingestion**: CSV, XLS/XLSX and a read-only SQLite `source_records` table, one file at a
  time (`--source`) or every new file in a directory (`--source-dir`).
- **Validation**: required columns, non-blank text, parseable dates, finite amounts and
  unique `record_id`s. One bad row rejects the whole batch; the rejection report names
  the column, the rule and up to N example row numbers, never the values.
- **Incremental loading**: SHA-256 fingerprints in a `source_files` table. A file whose
  content matches the last successful load of the same name is skipped unless `--force`.
- **Idempotent upserts**: keyed on `record_id` through a staging table, with inserted,
  updated and unchanged counts per batch.
- **Versioned schema**: `PRAGMA user_version` migrations run in a transaction on start-up;
  databases created by earlier versions upgrade in place.
- **Audit trail**: one row per batch with `run_id`, status, SHA-256, rows read, inserted
  and updated, duration and a value-free error message.
- **Excel report**: monthly detail, monthly totals and adjacent-month exceptions with
  styled, frozen, filterable headers, written to a temp file and atomically swapped in.
- **Dashboard**: Panel + Plotly view of KPIs, trends, exceptions, audit history and
  loaded files, opened read-only against the warehouse.
- **Operations**: env-driven settings, text or JSON logs (run id, counts, durations),
  documented exit codes, Docker image and Compose stack.

## Architecture

```mermaid
flowchart LR
    S[Source file or directory] --> F[Fingerprint<br/>SHA-256]
    F -->|unchanged| K[Skip and audit]
    F -->|new or changed| I[Ingest<br/>CSV / Excel / SQLite]
    I --> V[Validate whole batch]
    V -->|rejected| A[(pipeline_audit)]
    V -->|accepted| T[Upsert + record fingerprint<br/>single transaction]
    T --> W[(SQLite warehouse<br/>fact_records, source_files)]
    W --> R[Excel report<br/>atomic replace]
    W --> D[Panel dashboard<br/>read-only]
    T --> A
    K --> A
    R -->|on failure| A
    A --> D
```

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

## Quick start

Requires Python 3.11 or newer.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dashboard]"

reporting-engine generate-demo --monthly-dir output/incoming
reporting-engine run --source-dir output/incoming     # loads 24 monthly files
reporting-engine run --source-dir output/incoming     # every file reported as "skipped"
reporting-engine audit --limit 5

panel serve monitor.py --show
```

The demo data is fictional: 2,880 records over 24 months, four departments and three
regions, with a deliberate spike in Technology for 2025-08 so the exception screen has
something to find. `sample_data/records.csv` is a five-row fixture for quick checks.

## Data contract

| Column | Rule |
|---|---|
| `record_id` | Required, non-blank, unique within the batch; stable across batches (upsert key) |
| `date` | Required, parseable; stored as ISO `YYYY-MM-DD` |
| `department` | Required, non-blank, whitespace trimmed |
| `region` | Required, non-blank, whitespace trimmed |
| `amount` | Required, numeric and finite; source units |

Extra columns are ignored. Replaying a batch never duplicates rows. Exceptions compare a
month only with the immediately preceding calendar month of the same department/region,
and only when that baseline is at least 1.0 in absolute value; they are screening flags,
not statistical anomalies.

## CLI

```text
reporting-engine [--log-level LEVEL] [--log-format text|json] COMMAND

  run            --source FILE | --source-dir DIR  [--database PATH] [--report PATH]
                 [--sql-table source_records] [--force] [--exception-threshold 0.30]
  generate-demo  [--output FILE | --monthly-dir DIR] [--seed 42]
  audit          [--database PATH] [--limit 20] [--json]
```

`run` prints a JSON summary (run id, status, rows read/inserted/updated, per-file results)
to stdout; logs go to stderr.

| Exit code | Meaning |
|---|---|
| 0 | Success, including runs where every file was skipped as unchanged |
| 1 | Runtime failure (unreadable source, storage or report error) |
| 2 | Usage or configuration error |
| 3 | At least one batch rejected by validation |

In `--source-dir` mode each file is an independent batch: a rejected file is audited and
reported while the remaining files still load, and the run exits with code 3.

## Configuration

CLI flags take precedence over environment variables.

| Variable | Default | Purpose |
|---|---|---|
| `REPORTING_DB` | `output/warehouse.db` | Warehouse path (CLI and dashboard) |
| `REPORTING_REPORT` | `output/report.xlsx` | Excel report path |
| `REPORTING_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `REPORTING_LOG_FORMAT` | `text` | `text` or `json` (one object per line) |
| `REPORTING_EXCEPTION_THRESHOLD` | `0.30` | Month-over-month change flagged as an exception |
| `REPORTING_MAX_ERROR_EXAMPLES` | `5` | Example row numbers listed per failed rule |

## Scheduling

The engine is a batch job; schedule it with whatever runs jobs in your environment.
Because unchanged files are skipped, running it more often than data arrives is cheap.

Cron, every weekday at 06:30:

```cron
30 6 * * 1-5  cd /srv/reporting && .venv/bin/reporting-engine --log-format json run --source-dir /srv/reporting/incoming >> /var/log/reporting-engine.log 2>&1
```

A GitHub Actions schedule, shown as an example only (it is not configured in this
repository):

```yaml
on:
  schedule:
    - cron: "30 6 * * 1-5"
jobs:
  report:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install .
      - run: reporting-engine run --source-dir data/incoming
```

## Docker

```bash
mkdir -p data/incoming && cp sample_data/records.csv data/incoming/
docker compose up --build
```

`pipeline` loads `./data/incoming` (mounted read-only) into the named `warehouse` volume
and exits; `monitor` then serves the dashboard at http://localhost:5006 from the same
volume. Copy the report out with
`docker compose cp pipeline:/data/warehouse/report.xlsx ./report.xlsx`. The image runs as
a non-root user and its entrypoint is `reporting-engine`, so
`docker run --rm automated-reporting-engine:local --help` works as expected.

## Testing and quality

```bash
pip install -e ".[dev,dashboard]"
make check          # ruff lint + format check, mypy, pytest with coverage
```

The pytest suite covers validation rules, idempotent upserts, fingerprint skip, force and
revert, directory mode, schema migrations (including legacy upgrade and rollback), CLI
exit codes, report sheets and formatting, atomic report replacement, and that row values
never reach logs, exception messages or the audit table. CI runs lint, type checks, tests
on Python 3.11 and 3.12 with an 85% coverage gate (dashboard excluded), an end-to-end
demo run that asserts the second run skips every file, and a Docker build.
Pre-commit hooks are provided in `.pre-commit-config.yaml`.

## Design decisions

- **Reject whole batches.** Partial loads make totals silently wrong; a rejected batch
  leaves the warehouse and the last good report untouched and is easy to resubmit.
- **Fingerprint by content, compare with the latest load of that name.** Reverting a file
  to earlier content is treated as a change and reloaded, rather than being skipped
  because that content was seen once before.
- **Fingerprint and data commit together.** The upsert and the `source_files` row share a
  transaction, so a crash cannot mark a file loaded without its data.
- **Value-free errors.** Validation reports and audit messages carry columns, rules, row
  numbers and counts only; third-party error messages are reduced to their type name.
- **SQLite and `user_version` migrations.** No server to run for a single-writer batch
  job; the schema can still evolve safely.
- **Atomic report replacement.** Readers of the workbook see either the previous complete
  file or the new one.

## Limitations

- Single writer. SQLite and the migration runner assume one pipeline process at a time.
- Source identity is the file name. Two different directories that both contain
  `batch.csv` share one fingerprint history.
- The database commit and the report replacement are not one distributed transaction; a
  report failure after a successful load is audited as `report_failed`, the previous
  workbook stays in place, and rerunning with `--force` regenerates it.
- Directory mode is non-recursive and loads CSV/Excel only; SQLite sources use `--source`.
- Validation is schema-level. There are no referential checks against master data.
- Amounts are reported in source units with no currency conversion.

## Project layout

```text
src/reporting/    package (CLI, pipeline, storage, reports, dashboard)
tests/            pytest suite
monitor.py        `panel serve` entry point
sample_data/      five-row fixture
scripts/          dashboard screenshot helper (Playwright, optional)
docs/             README assets
```

See [CHANGELOG.md](CHANGELOG.md) for release notes.
