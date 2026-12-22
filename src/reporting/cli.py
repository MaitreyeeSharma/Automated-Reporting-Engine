"""``reporting-engine`` command-line interface.

Exit codes: 0 success (including skipped batches), 1 runtime failure, 2 usage or
configuration error, 3 at least one batch rejected by validation.
"""

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from enum import IntEnum
from pathlib import Path
from typing import Final

from . import __version__
from .config import LOG_FORMATS, LOG_LEVELS, Settings
from .demo import DEFAULT_DEMO_PATH, DEMO_SEED, write_demo, write_monthly_demo
from .exceptions import ConfigurationError, DataQualityError, ReportingError
from .ingestion import SUPPORTED_SQL_TABLES
from .logging_config import configure_logging
from .pipeline import PipelineConfig, ReportingPipeline, RunResult
from .store import read_recent_audit

logger = logging.getLogger(__name__)

DEFAULT_AUDIT_LIMIT: Final = 20
AUDIT_DISPLAY_COLUMNS: Final = [
    "started_at",
    "run_id",
    "status",
    "source_name",
    "rows_read",
    "rows_inserted",
    "rows_updated",
    "duration_ms",
    "message",
]


class ExitCode(IntEnum):
    """Process exit codes returned by :func:`main`."""

    OK = 0
    FAILURE = 1
    USAGE = 2
    DATA_REJECTED = 3


def build_parser(settings: Settings) -> argparse.ArgumentParser:
    """Create the argument parser; ``settings`` supply the defaults."""
    parser = argparse.ArgumentParser(
        prog="reporting-engine",
        description="Validate, load and report on analytical record batches.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--log-level", choices=LOG_LEVELS, default=settings.log_level)
    parser.add_argument("--log-format", choices=LOG_FORMATS, default=settings.log_format)
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    run = commands.add_parser("run", help="validate and load sources, then refresh the report")
    sources = run.add_mutually_exclusive_group(required=True)
    sources.add_argument("--source", type=Path, help="a CSV, XLS/XLSX or SQLite file")
    sources.add_argument("--source-dir", type=Path, help="load every new CSV/Excel file here")
    run.add_argument("--database", type=Path, default=settings.database)
    run.add_argument("--report", type=Path, default=settings.report)
    run.add_argument("--sql-table", choices=SUPPORTED_SQL_TABLES)
    run.add_argument("--force", action="store_true", help="reload files even if unchanged")
    run.add_argument(
        "--exception-threshold",
        type=float,
        default=settings.exception_threshold,
        help="fractional month-over-month change flagged as an exception (default: %(default)s)",
    )
    run.set_defaults(handler=_cmd_run)

    demo = commands.add_parser("generate-demo", help="write deterministic fictional data")
    target = demo.add_mutually_exclusive_group()
    target.add_argument("--output", type=Path, default=DEFAULT_DEMO_PATH)
    target.add_argument("--monthly-dir", type=Path, help="write one CSV per month here")
    demo.add_argument("--seed", type=int, default=DEMO_SEED)
    demo.set_defaults(handler=_cmd_generate_demo)

    audit = commands.add_parser("audit", help="show recent pipeline audit rows")
    audit.add_argument("--database", type=Path, default=settings.database)
    audit.add_argument("--limit", type=int, default=DEFAULT_AUDIT_LIMIT)
    audit.add_argument("--json", action="store_true", help="print JSON instead of a table")
    audit.set_defaults(handler=_cmd_audit)
    return parser


def _cmd_run(args: argparse.Namespace, settings: Settings) -> int:
    directory_mode = args.source_dir is not None
    if directory_mode and args.sql_table:
        raise ConfigurationError("--sql-table applies to --source only")
    config = PipelineConfig(
        source=args.source_dir if directory_mode else args.source,
        database=args.database,
        report=args.report,
        sql_table=args.sql_table,
        force=args.force,
        exception_threshold=args.exception_threshold,
        max_error_examples=settings.max_error_examples,
    )
    pipeline = ReportingPipeline()
    result = pipeline.run_directory(config) if directory_mode else pipeline.run(config)
    print(json.dumps(result.to_dict(), indent=2))
    return _exit_code(result)


def _exit_code(result: RunResult) -> int:
    if not result.failed:
        return ExitCode.OK
    if all(item.error_type == DataQualityError.__name__ for item in result.failed):
        return ExitCode.DATA_REJECTED
    return ExitCode.FAILURE


def _cmd_generate_demo(args: argparse.Namespace, settings: Settings) -> int:
    if args.monthly_dir is not None:
        written = write_monthly_demo(args.monthly_dir, args.seed)
        print(f"Wrote {len(written)} monthly files to {args.monthly_dir}")
    else:
        path = write_demo(args.output, args.seed)
        print(f"Wrote demo batch to {path}")
    return ExitCode.OK


def _cmd_audit(args: argparse.Namespace, settings: Settings) -> int:
    if args.limit < 1:
        raise ConfigurationError("--limit must be at least 1")
    frame = read_recent_audit(args.database, args.limit)
    if args.json:
        print(frame.to_json(orient="records", indent=2))
    elif frame.empty:
        print("No audit rows recorded yet.")
    else:
        columns = [column for column in AUDIT_DISPLAY_COLUMNS if column in frame.columns]
        print(frame[columns].to_string(index=False))
    return ExitCode.OK


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the ``reporting-engine`` console script."""
    try:
        settings = Settings.from_env()
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return ExitCode.USAGE
    args = build_parser(settings).parse_args(argv)
    configure_logging(args.log_level, args.log_format)
    try:
        return int(args.handler(args, settings))
    except DataQualityError as exc:
        print(f"Batch rejected: {exc}", file=sys.stderr)
        if exc.report is not None:
            print(exc.report.format(), file=sys.stderr)
        return ExitCode.DATA_REJECTED
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return ExitCode.USAGE
    except ReportingError as exc:
        print(f"Pipeline failed: {exc}", file=sys.stderr)
        return ExitCode.FAILURE
    except Exception as exc:
        logger.debug("unexpected error", exc_info=True)
        print(f"Unexpected error: {type(exc).__name__}", file=sys.stderr)
        return ExitCode.FAILURE


if __name__ == "__main__":
    sys.exit(main())
