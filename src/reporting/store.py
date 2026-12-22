"""SQLite warehouse: versioned schema, idempotent upserts, source fingerprints and audit trail.

The schema version is tracked with ``PRAGMA user_version``. Each entry in
:data:`MIGRATIONS` upgrades the schema by one version inside a single transaction, so a
failed migration leaves the database at its previous version.
"""

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

import pandas as pd

from .exceptions import StorageError

logger = logging.getLogger(__name__)

SQLITE_TIMEOUT_SECONDS: Final = 30.0

MIGRATIONS: Final[tuple[str, ...]] = (
    # v1: original schema. IF NOT EXISTS keeps databases created before versioning valid.
    """
    CREATE TABLE IF NOT EXISTS fact_records (
        record_id TEXT PRIMARY KEY,
        date TEXT NOT NULL,
        department TEXT NOT NULL,
        region TEXT NOT NULL,
        amount REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_fact_date ON fact_records(date);
    CREATE TABLE IF NOT EXISTS pipeline_audit (
        run_id TEXT PRIMARY KEY,
        status TEXT NOT NULL,
        source_name TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT NOT NULL,
        rows_read INTEGER NOT NULL,
        rows_loaded INTEGER NOT NULL,
        message TEXT NOT NULL
    );
    """,
    # v2: one audit row per source batch (several per run), insert/update counts,
    # durations and file fingerprints for incremental loading.
    """
    CREATE TABLE pipeline_audit_v2 (
        audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL,
        status TEXT NOT NULL,
        source_name TEXT NOT NULL,
        source_sha256 TEXT,
        started_at TEXT NOT NULL,
        finished_at TEXT NOT NULL,
        rows_read INTEGER NOT NULL DEFAULT 0,
        rows_loaded INTEGER NOT NULL DEFAULT 0,
        rows_inserted INTEGER NOT NULL DEFAULT 0,
        rows_updated INTEGER NOT NULL DEFAULT 0,
        duration_ms INTEGER NOT NULL DEFAULT 0,
        message TEXT NOT NULL DEFAULT ''
    );
    INSERT INTO pipeline_audit_v2 (
        run_id, status, source_name, started_at, finished_at, rows_read, rows_loaded, message
    )
    SELECT run_id, status, source_name, started_at, finished_at, rows_read, rows_loaded, message
    FROM pipeline_audit
    ORDER BY started_at;
    DROP TABLE pipeline_audit;
    ALTER TABLE pipeline_audit_v2 RENAME TO pipeline_audit;
    CREATE INDEX ix_audit_run ON pipeline_audit(run_id);
    CREATE INDEX ix_audit_started ON pipeline_audit(started_at);
    CREATE TABLE source_files (
        source_file_id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_name TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        row_count INTEGER NOT NULL,
        run_id TEXT NOT NULL,
        loaded_at TEXT NOT NULL
    );
    CREATE INDEX ix_source_files_name ON source_files(source_name, source_file_id);
    """,
)
SCHEMA_VERSION: Final = len(MIGRATIONS)

_STAGING_TABLE_SQL: Final = """
CREATE TEMP TABLE IF NOT EXISTS staging_records (
    record_id TEXT PRIMARY KEY,
    date TEXT NOT NULL,
    department TEXT NOT NULL,
    region TEXT NOT NULL,
    amount REAL NOT NULL
)
"""
_STAGE_ROWS_SQL: Final = """
INSERT INTO staging_records (record_id, date, department, region, amount)
VALUES (?, ?, ?, ?, ?)
"""
_COUNT_CHANGES_SQL: Final = """
SELECT
    COUNT(*) AS existing,
    COALESCE(
        SUM(
            f.date IS NOT s.date
            OR f.department IS NOT s.department
            OR f.region IS NOT s.region
            OR f.amount IS NOT s.amount
        ),
        0
    ) AS changed
FROM staging_records AS s
JOIN fact_records AS f ON f.record_id = s.record_id
"""
_UPSERT_SQL: Final = """
INSERT INTO fact_records (record_id, date, department, region, amount)
SELECT record_id, date, department, region, amount FROM staging_records WHERE true
ON CONFLICT(record_id) DO UPDATE SET
    date = excluded.date,
    department = excluded.department,
    region = excluded.region,
    amount = excluded.amount
"""
_SUMMARY_SQL: Final = """
SELECT substr(date, 1, 7) AS month, department, region,
       COUNT(*) AS records, SUM(amount) AS amount
FROM fact_records
GROUP BY month, department, region
ORDER BY month, department, region
"""
_LATEST_FINGERPRINT_SQL: Final = """
SELECT sha256 FROM source_files
WHERE source_name = ?
ORDER BY source_file_id DESC
LIMIT 1
"""
_RECORD_SOURCE_SQL: Final = """
INSERT INTO source_files (source_name, sha256, row_count, run_id, loaded_at)
VALUES (?, ?, ?, ?, ?)
"""
_INSERT_AUDIT_SQL: Final = """
INSERT INTO pipeline_audit (
    run_id, status, source_name, source_sha256, started_at, finished_at,
    rows_read, rows_loaded, rows_inserted, rows_updated, duration_ms, message
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""
_MARK_REPORT_FAILED_SQL: Final = """
UPDATE pipeline_audit
SET status = ?, message = ?
WHERE run_id = ? AND status = ?
"""
_RECENT_AUDIT_SQL: Final = "SELECT * FROM pipeline_audit ORDER BY started_at DESC LIMIT ?"


class AuditStatus(StrEnum):
    """Outcome recorded for each source batch in ``pipeline_audit``."""

    SUCCESS = "success"
    SKIPPED = "skipped"
    FAILED = "failed"
    REPORT_FAILED = "report_failed"


@dataclass(frozen=True)
class UpsertResult:
    """How a batch changed ``fact_records``."""

    inserted: int
    updated: int
    unchanged: int


@dataclass(frozen=True)
class AuditEntry:
    """One ``pipeline_audit`` row. ``message`` must never contain source values."""

    run_id: str
    status: AuditStatus
    source_name: str
    source_sha256: str | None
    started_at: str
    finished_at: str
    rows_read: int = 0
    rows_loaded: int = 0
    rows_inserted: int = 0
    rows_updated: int = 0
    duration_ms: int = 0
    message: str = ""

    def as_row(self) -> tuple[object, ...]:
        """Return the values in ``_INSERT_AUDIT_SQL`` parameter order."""
        return (
            self.run_id,
            self.status.value,
            self.source_name,
            self.source_sha256,
            self.started_at,
            self.finished_at,
            self.rows_read,
            self.rows_loaded,
            self.rows_inserted,
            self.rows_updated,
            self.duration_ms,
            self.message,
        )


def connect(database: Path) -> sqlite3.Connection:
    """Open a read-write connection to the warehouse file."""
    try:
        return sqlite3.connect(database, timeout=SQLITE_TIMEOUT_SECONDS)
    except sqlite3.Error as exc:
        raise StorageError(f"Cannot open warehouse {database}: {exc}") from exc


def schema_version(connection: sqlite3.Connection) -> int:
    """Return the schema version stored in ``PRAGMA user_version``."""
    row = connection.execute("PRAGMA user_version").fetchone()
    return int(row[0])


def migrate(connection: sqlite3.Connection) -> int:
    """Apply pending migrations in order and return how many were applied.

    Safe to call on every start-up: an up-to-date database is left untouched.
    """
    current = schema_version(connection)
    if current > SCHEMA_VERSION:
        message = f"Warehouse schema v{current} is newer than supported v{SCHEMA_VERSION}"
        raise StorageError(message)
    for version in range(current + 1, SCHEMA_VERSION + 1):
        script = MIGRATIONS[version - 1]
        try:
            connection.executescript(
                f"BEGIN IMMEDIATE;\n{script}\nPRAGMA user_version = {version};\nCOMMIT;"
            )
        except sqlite3.Error as exc:
            if connection.in_transaction:
                connection.rollback()
            raise StorageError(f"Schema migration to v{version} failed: {exc}") from exc
        logger.info("schema migrated version=%d", version)
    return SCHEMA_VERSION - current


def read_recent_audit(database: Path, limit: int) -> pd.DataFrame:
    """Read the latest audit rows without creating or migrating the warehouse."""
    if not database.is_file():
        raise StorageError(f"Warehouse not found: {database}")
    uri = f"{database.resolve().as_uri()}?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            return pd.read_sql_query(_RECENT_AUDIT_SQL, connection, params=(limit,))
    except (sqlite3.Error, OSError) as exc:
        raise StorageError(f"Cannot read audit trail: {type(exc).__name__}") from exc


class Warehouse:
    """Repository over an open SQLite connection; migrates the schema on construction.

    Write methods except :meth:`record_audit` and :meth:`mark_report_failed` do not
    commit; wrap them in :meth:`transaction` so a batch is applied atomically.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        migrate(connection)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Commit on success, roll back on any exception."""
        with self.connection:
            yield

    def upsert(self, data: pd.DataFrame) -> UpsertResult:
        """Insert new records and update changed ones, keyed on ``record_id``.

        Replaying an identical batch is a no-op apart from the ``unchanged`` count.
        """
        self.connection.execute(_STAGING_TABLE_SQL)
        self.connection.execute("DELETE FROM staging_records")
        self.connection.executemany(_STAGE_ROWS_SQL, data.itertuples(index=False, name=None))
        existing, changed = self.connection.execute(_COUNT_CHANGES_SQL).fetchone()
        self.connection.execute(_UPSERT_SQL)
        self.connection.execute("DELETE FROM staging_records")
        return UpsertResult(
            inserted=len(data) - int(existing),
            updated=int(changed),
            unchanged=int(existing) - int(changed),
        )

    def latest_fingerprint(self, source_name: str) -> str | None:
        """Return the SHA-256 of the most recent successful load of ``source_name``."""
        row = self.connection.execute(_LATEST_FINGERPRINT_SQL, (source_name,)).fetchone()
        return None if row is None else str(row[0])

    def record_source_file(
        self,
        source_name: str,
        sha256: str,
        row_count: int,
        run_id: str,
        loaded_at: str,
    ) -> None:
        """Remember that this exact file content has been loaded."""
        params = (source_name, sha256, row_count, run_id, loaded_at)
        self.connection.execute(_RECORD_SOURCE_SQL, params)

    def summary(self) -> pd.DataFrame:
        """Monthly totals per department and region."""
        return pd.read_sql_query(_SUMMARY_SQL, self.connection)

    def record_audit(self, entry: AuditEntry) -> None:
        """Insert and commit one audit row."""
        with self.connection:
            self.connection.execute(_INSERT_AUDIT_SQL, entry.as_row())

    def mark_report_failed(self, run_id: str, message: str) -> int:
        """Downgrade this run's successful batches to ``report_failed``."""
        params = (AuditStatus.REPORT_FAILED.value, message, run_id, AuditStatus.SUCCESS.value)
        with self.connection:
            cursor = self.connection.execute(_MARK_REPORT_FAILED_SQL, params)
        return cursor.rowcount

    def fact_count(self) -> int:
        """Number of rows in ``fact_records``."""
        row = self.connection.execute("SELECT COUNT(*) FROM fact_records").fetchone()
        return int(row[0])
