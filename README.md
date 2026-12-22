# Automated Analytics & Reporting Engine

A small, reusable Python ETL framework that validates source batches, loads a SQL reporting warehouse and generates management reports. The included dataset is fictional.

## Run

```bash
python -m venv .venv
# Activate the environment.
python -m pip install -r requirements.txt
python cli.py --source sample_data/records.csv --database output/warehouse.db --report output/report.xlsx
```

The CLI accepts CSV, Excel and SQLite (`--sql-table source_records`). Required fields: `record_id`, `date`, `department`, `region`, `amount`.

## Architecture

```text
CSV / Excel / SQLite -> schema validation -> transactional upsert
                     -> monthly SQL aggregation -> atomic Excel export
                     -> audit status, record counts and run identifiers
```

- Validates required fields, dates, finite amounts, and duplicate record IDs.
- Rejects invalid batches before loading or replacing the previous report.
- Incremental batches upsert by stable record ID: rerunning an identical file does not duplicate rows.
- Stores pipeline audit records with success, failure or report-failed status.
- Reports aggregate the entire current warehouse by month, department and region.
- Generates Excel with monthly detail and reconciled totals.
- Separates ingestion, validation, storage, reporting and orchestration.

A report failure after the database commit is explicitly logged as report-failed; database writes remain committed and the run can be retried idempotently. The report replacement is atomic, but it is not a distributed transaction with the database.

## Automation

Run the CLI from a scheduler such as cron, Windows Task Scheduler, or an orchestration framework. The command returns a non-zero exit status on failure. No production schedule or real notification service is configured. Inputs and outputs should live in access-controlled paths. CI runs the demo pipeline and publishes the fictional Excel report as an artifact.

## Tests

```bash
python -m unittest discover -s tests -v
```

Includes CSV, Excel and SQLite ingestion, duplicate/schema validation, idempotency, failed-batch protection, audit entries and Excel reconciliation.

This version uses SQLite for a portable demonstration. Production migration to SQL Server, PDF generation, external scheduling and notifications would be separate enhancements, not implemented features.
