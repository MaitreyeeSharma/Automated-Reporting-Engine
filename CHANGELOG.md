# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-12-22

### Added

- `reporting-engine` console script with `run`, `generate-demo` and `audit` subcommands
  and documented exit codes (0 success, 1 failure, 2 usage, 3 batch rejected).
- Incremental loading: SHA-256 fingerprints stored in a new `source_files` table; files
  unchanged since their last successful load are skipped and audited as `skipped`.
  `--force` reloads them.
- `--source-dir` mode that processes every CSV/Excel file in a directory as an
  independent batch.
- Versioned schema via `PRAGMA user_version` with transactional migrations; existing
  warehouses upgrade in place.
- Audit rows now record `run_id` per batch, SHA-256, rows inserted and updated, and
  duration.
- Validation reports listing failing columns, rules and example row numbers (no values).
- `ReportingError` exception hierarchy (`ConfigurationError`, `SourceError`,
  `DataQualityError`, `StorageError`, `ReportError`).
- Environment-driven settings (`REPORTING_*`) and text or JSON structured logging.
- Monthly demo generation (`generate-demo --monthly-dir`).
- Number formats in the Excel report and a loaded-files table in the dashboard.
- Multi-stage Dockerfile, `docker-compose.yml` (pipeline and monitor services),
  pre-commit hooks, Makefile and `.editorconfig`.
- CI jobs for ruff, mypy, pytest (3.11/3.12, coverage gate), an end-to-end demo run
  and a Docker build.

### Changed

- Source moved to a `src/` layout packaged with `pyproject.toml`; dependencies are
  declared there with `dashboard` and `dev` extras.
- The Panel dashboard moved into `reporting.dashboard`; `monitor.py` is now a thin
  shim so `panel serve monitor.py` keeps working.
- Tests ported from unittest to pytest with shared fixtures.
- The dashboard success rate excludes skipped batches.

### Removed

- Root `cli.py` and `generate_demo.py` (replaced by the console script).
- `requirements.txt` and `requirements-dashboard.txt` (replaced by `pyproject.toml`).
