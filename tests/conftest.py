"""Shared fixtures for the reporting engine test suite."""

import logging
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from reporting.config import (
    ENV_DATABASE,
    ENV_EXCEPTION_THRESHOLD,
    ENV_LOG_FORMAT,
    ENV_LOG_LEVEL,
    ENV_MAX_ERROR_EXAMPLES,
    ENV_REPORT,
)
from reporting.pipeline import PipelineConfig, ReportingPipeline
from reporting.store import Warehouse, connect

Query = Callable[[str], Any]
WriteCsv = Callable[[pd.DataFrame, str], Path]

SETTINGS_ENV = (
    ENV_DATABASE,
    ENV_REPORT,
    ENV_LOG_LEVEL,
    ENV_LOG_FORMAT,
    ENV_EXCEPTION_THRESHOLD,
    ENV_MAX_ERROR_EXAMPLES,
)


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Ignore REPORTING_* variables from the developer's shell and reset logging."""
    for name in SETTINGS_ENV:
        monkeypatch.delenv(name, raising=False)
    yield
    package_logger = logging.getLogger("reporting")
    for handler in list(package_logger.handlers):
        package_logger.removeHandler(handler)
    package_logger.setLevel(logging.NOTSET)


@pytest.fixture
def records() -> pd.DataFrame:
    """A valid two-row batch spanning two months."""
    columns = {
        "record_id": ["1", "2"],
        "date": ["2025-01-01", "2025-02-01"],
        "department": ["Tech", "Ops"],
        "region": ["India", "Europe"],
        "amount": [10, 20],
    }
    return pd.DataFrame(columns)


@pytest.fixture
def write_csv(tmp_path: Path) -> WriteCsv:
    """Write a frame to ``tmp_path / name`` (sub-directories are created)."""

    def write(frame: pd.DataFrame, name: str) -> Path:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(path, index=False)
        return path

    return write


@pytest.fixture
def source_csv(records: pd.DataFrame, write_csv: WriteCsv) -> Path:
    return write_csv(records, "source.csv")


@pytest.fixture
def config(tmp_path: Path, source_csv: Path) -> PipelineConfig:
    return PipelineConfig(str(source_csv), tmp_path / "warehouse.db", tmp_path / "report.xlsx")


@pytest.fixture
def pipeline() -> ReportingPipeline:
    return ReportingPipeline()


@pytest.fixture
def query(config: PipelineConfig) -> Query:
    """Run a scalar SQL query against the test warehouse."""

    def run_query(sql: str) -> Any:
        with closing(sqlite3.connect(config.database)) as connection:
            return connection.execute(sql).fetchone()[0]

    return run_query


@pytest.fixture
def warehouse(tmp_path: Path) -> Iterator[Warehouse]:
    with closing(connect(tmp_path / "warehouse.db")) as connection:
        yield Warehouse(connection)
