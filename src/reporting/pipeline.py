"""Pipeline orchestration: fingerprint, ingest, validate, load, report and audit.

Every source batch is validated in full before anything is written and is loaded in its
own transaction together with its fingerprint. A batch whose content matches the last
successful load of the same file name is skipped unless ``force`` is set.
"""

import logging
import time
from collections.abc import Sequence
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .config import DEFAULT_EXCEPTION_THRESHOLD, DEFAULT_MAX_ERROR_EXAMPLES
from .exceptions import ConfigurationError, ReportError, ReportingError
from .ingestion import discover_sources, fingerprint, read_source
from .reports import write_excel
from .store import AuditEntry, AuditStatus, Warehouse, connect
from .validation import validate

logger = logging.getLogger(__name__)

SKIPPED_MESSAGE = "unchanged since last successful load"


def utc_now() -> str:
    """Current UTC time as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _error_message(exc: BaseException) -> str:
    """Value-free description of an error for logs and the audit table.

    Engine errors carry curated messages; anything else is reduced to its type name
    because third-party messages may quote source values.
    """
    if isinstance(exc, ReportingError):
        return f"{type(exc).__name__}: {exc}"
    return type(exc).__name__


@dataclass(frozen=True)
class PipelineConfig:
    """Inputs for one pipeline invocation.

    ``source`` is a file for :meth:`ReportingPipeline.run` and a directory for
    :meth:`ReportingPipeline.run_directory`.
    """

    source: str | Path
    database: Path
    report: Path
    sql_table: str | None = None
    force: bool = False
    exception_threshold: float = DEFAULT_EXCEPTION_THRESHOLD
    max_error_examples: int = DEFAULT_MAX_ERROR_EXAMPLES

    @property
    def source_path(self) -> Path:
        """``source`` as a :class:`~pathlib.Path`."""
        return Path(self.source)


@dataclass(frozen=True)
class FileResult:
    """Outcome of processing one source batch."""

    source_name: str
    status: AuditStatus
    sha256: str | None = None
    rows_read: int = 0
    rows_loaded: int = 0
    rows_inserted: int = 0
    rows_updated: int = 0
    rows_unchanged: int = 0
    duration_ms: int = 0
    error_type: str | None = None
    message: str = ""

    def to_dict(self) -> dict[str, object]:
        """JSON-serialisable representation."""
        data = asdict(self)
        data["status"] = self.status.value
        return data


@dataclass(frozen=True)
class RunResult:
    """Outcome of one pipeline invocation (one ``run_id``)."""

    run_id: str
    files: tuple[FileResult, ...]
    report: Path | None
    duration_ms: int

    def _count(self, status: AuditStatus) -> int:
        return sum(1 for item in self.files if item.status is status)

    @property
    def failed(self) -> tuple[FileResult, ...]:
        """Batches that were rejected or could not be read."""
        return tuple(item for item in self.files if item.status is AuditStatus.FAILED)

    @property
    def status(self) -> str:
        """``success``, ``skipped``, ``partial``, ``failed`` or ``no_sources``."""
        if not self.files:
            return "no_sources"
        loaded = self._count(AuditStatus.SUCCESS)
        if self.failed:
            return "partial" if loaded else "failed"
        return "success" if loaded else "skipped"

    @property
    def rows_read(self) -> int:
        """Rows read across all batches."""
        return sum(item.rows_read for item in self.files)

    @property
    def rows_loaded(self) -> int:
        """Rows written (inserted or upserted) across all batches."""
        return sum(item.rows_loaded for item in self.files)

    @property
    def rows_inserted(self) -> int:
        """New ``record_id`` values across all batches."""
        return sum(item.rows_inserted for item in self.files)

    @property
    def rows_updated(self) -> int:
        """Existing records whose values changed across all batches."""
        return sum(item.rows_updated for item in self.files)

    def to_dict(self) -> dict[str, object]:
        """JSON-serialisable summary printed by the CLI."""
        return {
            "run_id": self.run_id,
            "status": self.status,
            "rows_read": self.rows_read,
            "rows_loaded": self.rows_loaded,
            "rows_inserted": self.rows_inserted,
            "rows_updated": self.rows_updated,
            "files_loaded": self._count(AuditStatus.SUCCESS),
            "files_skipped": self._count(AuditStatus.SKIPPED),
            "files_failed": self._count(AuditStatus.FAILED),
            "report": None if self.report is None else str(self.report),
            "duration_ms": self.duration_ms,
            "files": [item.to_dict() for item in self.files],
        }


class ReportingPipeline:
    """Coordinates ingestion, validation, warehouse loading, reporting and auditing."""

    def run(self, config: PipelineConfig) -> RunResult:
        """Process a single source file.

        Any failure is audited and then re-raised; a rejected batch leaves the
        warehouse and the existing report untouched.
        """
        source = config.source_path
        _check_distinct_paths(config, source)
        return self._execute([source], config, fail_fast=True)

    def run_directory(self, config: PipelineConfig) -> RunResult:
        """Process every CSV/Excel file in ``config.source`` in name order.

        Each file is an independent batch: a rejected file is audited and reported in
        the result while the remaining files are still processed. Unexpected
        (non-engine) errors abort the run.
        """
        _check_distinct_paths(config, None)
        excluded = (config.database, config.report)
        sources = discover_sources(config.source_path, exclude=excluded)
        return self._execute(sources, config, fail_fast=False)

    def _execute(
        self,
        sources: Sequence[Path],
        config: PipelineConfig,
        *,
        fail_fast: bool,
    ) -> RunResult:
        run_id = str(uuid4())
        started = time.perf_counter()
        logger.info(
            "run started run_id=%s sources=%d force=%s",
            run_id,
            len(sources),
            config.force,
        )
        config.database.parent.mkdir(parents=True, exist_ok=True)
        with closing(connect(config.database)) as connection:
            warehouse = Warehouse(connection)
            files = tuple(
                self._process_source(warehouse, source, run_id, config, fail_fast=fail_fast)
                for source in sources
            )
            report = self._write_report(warehouse, files, run_id, config)
        result = RunResult(run_id, files, report, _elapsed_ms(started))
        logger.info(
            "run finished run_id=%s status=%s inserted=%d updated=%d duration_ms=%d",
            run_id,
            result.status,
            result.rows_inserted,
            result.rows_updated,
            result.duration_ms,
        )
        return result

    def _process_source(
        self,
        warehouse: Warehouse,
        source: Path,
        run_id: str,
        config: PipelineConfig,
        *,
        fail_fast: bool,
    ) -> FileResult:
        started_at = utc_now()
        clock = time.perf_counter()
        name = source.name
        digest: str | None = None
        rows_read = 0
        try:
            digest = fingerprint(source)
            if not config.force and warehouse.latest_fingerprint(name) == digest:
                result = FileResult(name, AuditStatus.SKIPPED, digest, message=SKIPPED_MESSAGE)
            else:
                frame = read_source(source, config.sql_table)
                rows_read = len(frame)
                clean = validate(frame, config.max_error_examples)
                with warehouse.transaction():
                    counts = warehouse.upsert(clean)
                    warehouse.record_source_file(name, digest, len(clean), run_id, utc_now())
                result = FileResult(
                    name,
                    AuditStatus.SUCCESS,
                    digest,
                    rows_read=rows_read,
                    rows_loaded=len(clean),
                    rows_inserted=counts.inserted,
                    rows_updated=counts.updated,
                    rows_unchanged=counts.unchanged,
                )
        except Exception as exc:
            failure = FileResult(
                name,
                AuditStatus.FAILED,
                digest,
                rows_read=rows_read,
                duration_ms=_elapsed_ms(clock),
                error_type=type(exc).__name__,
                message=_error_message(exc),
            )
            self._audit(warehouse, run_id, failure, started_at)
            logger.warning(
                "source rejected run_id=%s source=%s error=%s duration_ms=%d",
                run_id,
                name,
                failure.error_type,
                failure.duration_ms,
            )
            if fail_fast or not isinstance(exc, ReportingError):
                raise
            return failure

        result = replace(result, duration_ms=_elapsed_ms(clock))
        self._audit(warehouse, run_id, result, started_at)
        logger.info(
            "source %s run_id=%s source=%s rows=%d inserted=%d updated=%d duration_ms=%d",
            result.status.value,
            run_id,
            name,
            result.rows_loaded,
            result.rows_inserted,
            result.rows_updated,
            result.duration_ms,
        )
        return result

    def _write_report(
        self,
        warehouse: Warehouse,
        files: Sequence[FileResult],
        run_id: str,
        config: PipelineConfig,
    ) -> Path | None:
        """Regenerate the report when data changed (or no report exists yet)."""
        loaded = any(item.status is AuditStatus.SUCCESS for item in files)
        failed = any(item.status is AuditStatus.FAILED for item in files)
        if not loaded and (failed or config.report.exists()):
            logger.info("report unchanged run_id=%s path=%s", run_id, config.report)
            return None
        clock = time.perf_counter()
        try:
            write_excel(warehouse.summary(), config.report, config.exception_threshold)
        except Exception as exc:
            error = type(exc).__name__
            warehouse.mark_report_failed(run_id, f"report generation failed: {error}")
            logger.error("report failed run_id=%s error=%s", run_id, error)
            raise ReportError(f"Could not write report {config.report}: {error}") from exc
        logger.info(
            "report written run_id=%s path=%s duration_ms=%d",
            run_id,
            config.report,
            _elapsed_ms(clock),
        )
        return config.report

    @staticmethod
    def _audit(
        warehouse: Warehouse,
        run_id: str,
        result: FileResult,
        started_at: str,
    ) -> None:
        entry = AuditEntry(
            run_id=run_id,
            status=result.status,
            source_name=result.source_name,
            source_sha256=result.sha256,
            started_at=started_at,
            finished_at=utc_now(),
            rows_read=result.rows_read,
            rows_loaded=result.rows_loaded,
            rows_inserted=result.rows_inserted,
            rows_updated=result.rows_updated,
            duration_ms=result.duration_ms,
            message=result.message,
        )
        warehouse.record_audit(entry)


def _check_distinct_paths(config: PipelineConfig, source: Path | None) -> None:
    """Refuse configurations where the source, warehouse and report would collide."""
    database = config.database.resolve()
    report = config.report.resolve()
    if database == report:
        raise ConfigurationError("Warehouse and report must be different files.")
    if source is not None and source.resolve() in {database, report}:
        raise ConfigurationError("Source, warehouse and report must be distinct files.")
