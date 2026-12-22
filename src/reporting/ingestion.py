"""Source adapters (CSV, Excel, read-only SQLite), file fingerprints and directory discovery."""

import hashlib
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path
from typing import Final
from zipfile import BadZipFile

import pandas as pd

from .exceptions import SourceError

CSV_SUFFIXES: Final = frozenset({".csv"})
EXCEL_SUFFIXES: Final = frozenset({".xls", ".xlsx"})
SQLITE_SUFFIXES: Final = frozenset({".sqlite", ".db"})
SUPPORTED_SUFFIXES: Final = CSV_SUFFIXES | EXCEL_SUFFIXES | SQLITE_SUFFIXES
DIRECTORY_SUFFIXES: Final = CSV_SUFFIXES | EXCEL_SUFFIXES
SUPPORTED_SQL_TABLES: Final = ("source_records",)
IGNORED_PREFIXES: Final = (".", "~$")
HASH_CHUNK_BYTES: Final = 1024 * 1024

_SQL_SOURCE_QUERY: Final = "SELECT * FROM source_records"


def fingerprint(path: Path) -> str:
    """Return the SHA-256 hex digest of a file's bytes."""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(HASH_CHUNK_BYTES):
                digest.update(chunk)
    except OSError as exc:
        raise SourceError(f"Cannot read source {path.name}: {type(exc).__name__}") from exc
    return digest.hexdigest()


def read_source(source: str | Path, sql_table: str | None = None) -> pd.DataFrame:
    """Read one batch from a CSV, XLS/XLSX or SQLite ``source_records`` table.

    SQLite sources are opened read-only. Any read failure is raised as
    :class:`SourceError` naming the file and the error type only.
    """
    path = Path(source)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise SourceError(f"Unsupported source type for {path.name}; use CSV, XLS/XLSX or SQLite.")
    if suffix in SQLITE_SUFFIXES and sql_table not in SUPPORTED_SQL_TABLES:
        raise SourceError("SQL input supports only the source_records table.")
    try:
        if suffix in CSV_SUFFIXES:
            return pd.read_csv(path, dtype={"record_id": "string"})
        if suffix in EXCEL_SUFFIXES:
            return pd.read_excel(path, dtype={"record_id": "string"})
        return _read_sqlite(path)
    except (OSError, ValueError, BadZipFile, sqlite3.Error) as exc:
        raise SourceError(f"Cannot read source {path.name}: {type(exc).__name__}") from exc


def _read_sqlite(path: Path) -> pd.DataFrame:
    uri = f"{path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        return pd.read_sql_query(_SQL_SOURCE_QUERY, connection)


def discover_sources(directory: Path, exclude: Iterable[Path] = ()) -> list[Path]:
    """List loadable CSV/Excel files in ``directory`` (non-recursive), sorted by name.

    Hidden files, Office lock files (``~$*``) and any path in ``exclude`` (typically the
    warehouse and the report) are skipped.
    """
    if not directory.is_dir():
        raise SourceError(f"Source directory not found: {directory}")
    excluded = {path.resolve() for path in exclude}
    candidates = [path for path in directory.iterdir() if _is_candidate(path, excluded)]
    return sorted(candidates, key=lambda path: path.name)


def _is_candidate(path: Path, excluded: set[Path]) -> bool:
    if not path.is_file() or path.name.startswith(IGNORED_PREFIXES):
        return False
    return path.suffix.lower() in DIRECTORY_SUFFIXES and path.resolve() not in excluded
