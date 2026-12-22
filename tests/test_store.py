"""Warehouse storage: migrations, upsert accounting, fingerprints and audit access."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import pytest

from reporting import store
from reporting.exceptions import StorageError
from reporting.store import (
    SCHEMA_VERSION,
    AuditEntry,
    AuditStatus,
    UpsertResult,
    Warehouse,
    migrate,
    read_recent_audit,
    schema_version,
)
from reporting.validation import validate

LEGACY_SCHEMA = """
CREATE TABLE fact_records (
    record_id TEXT PRIMARY KEY, date TEXT NOT NULL, department TEXT NOT NULL,
    region TEXT NOT NULL, amount REAL NOT NULL
);
CREATE TABLE pipeline_audit (
    run_id TEXT PRIMARY KEY, status TEXT NOT NULL, source_name TEXT NOT NULL,
    started_at TEXT NOT NULL, finished_at TEXT NOT NULL, rows_read INTEGER NOT NULL,
    rows_loaded INTEGER NOT NULL, message TEXT NOT NULL
);
INSERT INTO fact_records VALUES ('1', '2025-01-01', 'Tech', 'India', 10);
INSERT INTO pipeline_audit VALUES ('run-1', 'success', 'a.csv', 't0', 't1', 1, 1, '');
"""


def _tables(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    return {row[0] for row in rows}


def _entry(run_id: str, status: AuditStatus, started_at: str = "t0") -> AuditEntry:
    return AuditEntry(run_id, status, "a.csv", "abc", started_at, "t1", rows_loaded=2)


def test_migrations_are_idempotent(tmp_path: Path) -> None:
    with closing(sqlite3.connect(tmp_path / "w.db")) as connection:
        assert migrate(connection) == SCHEMA_VERSION
        assert migrate(connection) == 0
        assert schema_version(connection) == SCHEMA_VERSION
        assert {"fact_records", "pipeline_audit", "source_files"} <= _tables(connection)


def test_legacy_database_is_upgraded_in_place(tmp_path: Path) -> None:
    with closing(sqlite3.connect(tmp_path / "legacy.db")) as connection:
        connection.executescript(LEGACY_SCHEMA)
        assert schema_version(connection) == 0

        warehouse = Warehouse(connection)

        assert schema_version(connection) == SCHEMA_VERSION
        audit = connection.execute(
            "SELECT run_id, rows_loaded, rows_inserted, message FROM pipeline_audit"
        ).fetchall()
        assert audit == [("run-1", 1, 0, "")]
        assert warehouse.fact_count() == 1


def test_newer_schema_is_refused(tmp_path: Path) -> None:
    with closing(sqlite3.connect(tmp_path / "w.db")) as connection:
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        with pytest.raises(StorageError, match="newer than supported"):
            migrate(connection)


def test_failed_migration_rolls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broken = (store.MIGRATIONS[0], "CREATE TABLE half_done (id INTEGER);\nCREATE TABLE (")
    monkeypatch.setattr(store, "MIGRATIONS", broken)
    monkeypatch.setattr(store, "SCHEMA_VERSION", len(broken))

    with closing(sqlite3.connect(tmp_path / "w.db")) as connection:
        with pytest.raises(StorageError, match="v2"):
            migrate(connection)
        assert schema_version(connection) == 1
        assert "half_done" not in _tables(connection)


def test_upsert_counts_inserted_updated_and_unchanged(
    warehouse: Warehouse,
    records: pd.DataFrame,
) -> None:
    clean = validate(records)
    with warehouse.transaction():
        first = warehouse.upsert(clean)

    changed = clean.copy()
    changed.loc[0, "amount"] = 11.0
    with warehouse.transaction():
        second = warehouse.upsert(changed)

    assert first == UpsertResult(inserted=2, updated=0, unchanged=0)
    assert second == UpsertResult(inserted=0, updated=1, unchanged=1)
    assert warehouse.fact_count() == 2


def test_transaction_rolls_back_on_error(warehouse: Warehouse, records: pd.DataFrame) -> None:
    clean = validate(records)
    with pytest.raises(RuntimeError), warehouse.transaction():
        warehouse.upsert(clean)
        raise RuntimeError("abort")
    assert warehouse.fact_count() == 0


def test_latest_fingerprint_tracks_most_recent_load(warehouse: Warehouse) -> None:
    assert warehouse.latest_fingerprint("a.csv") is None
    with warehouse.transaction():
        warehouse.record_source_file("a.csv", "old", 1, "run-1", "t1")
        warehouse.record_source_file("a.csv", "new", 1, "run-2", "t2")
        warehouse.record_source_file("b.csv", "other", 1, "run-2", "t2")
    assert warehouse.latest_fingerprint("a.csv") == "new"


def test_summary_groups_by_month_and_segment(warehouse: Warehouse, records: pd.DataFrame) -> None:
    with warehouse.transaction():
        warehouse.upsert(validate(records))
    summary = warehouse.summary()
    assert summary["month"].tolist() == ["2025-01", "2025-02"]
    assert summary["amount"].sum() == 30


def test_mark_report_failed_only_touches_successful_rows(warehouse: Warehouse) -> None:
    warehouse.record_audit(_entry("run-1", AuditStatus.SUCCESS))
    warehouse.record_audit(_entry("run-1", AuditStatus.SKIPPED))
    warehouse.record_audit(_entry("run-2", AuditStatus.SUCCESS))

    assert warehouse.mark_report_failed("run-1", "report generation failed: OSError") == 1

    statuses = warehouse.connection.execute(
        "SELECT run_id, status FROM pipeline_audit ORDER BY audit_id"
    ).fetchall()
    assert statuses == [
        ("run-1", "report_failed"),
        ("run-1", "skipped"),
        ("run-2", "success"),
    ]


def test_read_recent_audit_returns_newest_first(tmp_path: Path) -> None:
    database = tmp_path / "warehouse.db"
    with closing(sqlite3.connect(database)) as connection:
        warehouse = Warehouse(connection)
        warehouse.record_audit(_entry("run-1", AuditStatus.SUCCESS, started_at="2025-01-01"))
        warehouse.record_audit(_entry("run-2", AuditStatus.SKIPPED, started_at="2025-02-01"))

    recent = read_recent_audit(database, limit=1)

    assert recent["run_id"].tolist() == ["run-2"]


def test_read_recent_audit_requires_existing_warehouse(tmp_path: Path) -> None:
    with pytest.raises(StorageError, match="not found"):
        read_recent_audit(tmp_path / "missing.db", limit=5)


def test_read_recent_audit_wraps_sql_errors(tmp_path: Path) -> None:
    database = tmp_path / "unrelated.db"
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("CREATE TABLE something_else (id INTEGER)")
    with pytest.raises(StorageError, match="Cannot read audit trail"):
        read_recent_audit(database, limit=5)


def test_connect_reports_unopenable_path(tmp_path: Path) -> None:
    with pytest.raises(StorageError):
        store.connect(tmp_path)
