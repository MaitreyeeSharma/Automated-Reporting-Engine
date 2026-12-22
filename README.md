# Automated Analytics & Reporting Engine
![CI](https://github.com/MaitreyeeSharma/automated-reporting-engine/actions/workflows/ci.yml/badge.svg)

A modular Python ETL and reporting application. It turns incoming CSV, Excel or SQLite batches into a validated reporting warehouse, executive workbook and operational dashboard.

## Business problem
Recurring management reports require consistent validation, repeatable ingestion, traceable errors and exceptions. The pipeline minimizes manual spreadsheet consolidation while retaining an auditable SQL data layer.

## Application preview

![Running application preview on fictional demonstration data](docs/dashboard.png)

## Capabilities
| Layer | Implementation |
|---|---|
| Ingestion | CSV, XLS/XLSX, read-only SQLite source_records |
| Data quality | Required fields, finite numeric values, valid dates, unique record IDs; reject invalid batches before loading |
| Storage | Transactional idempotent upsert, stable keys, indexed reporting facts |
| Reporting | Monthly detail, totals, adjacent-period exception analysis; atomic Excel replacement, formatted headers, filters and freeze panes |
| Operations | Run audit, success rate, rows loaded, report failures, segment exception drilldown |
| Analytics | Configurable percentage-change threshold, zero-baseline and missing-period guards |

## Architecture
```mermaid
flowchart LR
 A[Source batch] --> B[Ingest] --> C[Validate]
 C --> D[(SQL warehouse)]
 D --> E[Monthly aggregates]
 E --> F[Excel export]
 E --> G[Panel monitor]
 C --> H[(Run audit)]
 F --> H
 H --> G
```

## Reproduce
Python 3.11+. From repository root:
```bash
pip install -r requirements-dashboard.txt
python generate_demo.py
python cli.py --source output/demo.csv --database output/warehouse.db --report output/report.xlsx
panel serve monitor.py --show
```
The generated dataset contains 2,880 fictional records spanning 24 months, four departments and three regions, with an intentional synthetic spike. It is not real business data. A tiny CSV fixture is also included.

## Project structure
| Path | Purpose |
|---|---|
| cli.py | Command-line entry point |
| reporting/ingestion.py | Source adapters |
| reporting/validation.py | Schema and batch validation |
| reporting/store.py | SQL storage and audit |
| reporting/pipeline.py | Transaction orchestration |
| reporting/reports.py | Workbook export |
| reporting/monitoring.py | Exception and audit analytics |
| monitor.py | Read-only dashboard |
| generate_demo.py | Repeatable demo batch |
| tests/ | Validation, reconciliation and reliability tests |

## Data contract
`record_id` (stable identifier), `date`, `department`, `region`, `amount` (finite source-unit amount). An identical batch can be replayed safely without duplicate fact rows. Adjacent-month comparisons require an observed non-zero baseline; changes are screening exceptions, not statistical anomalies.

## Testing and automation
```bash
python -m unittest discover -s tests -v
```
CI exercises ingestion, data rejection, idempotency, auditing, workbook reconciliation and exception rules. Schedule the CLI through an external job runner; a production schedule is not configured. A report failure after database commit is logged and can be retried; report replacement and database updates are not a distributed transaction.
