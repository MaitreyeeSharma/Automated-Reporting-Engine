"""Source adapters, fingerprints and directory discovery."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import pytest

from reporting.exceptions import SourceError
from reporting.ingestion import discover_sources, fingerprint, read_source


def test_fingerprint_is_stable_and_content_sensitive(tmp_path: Path) -> None:
    path = tmp_path / "batch.csv"
    path.write_bytes(b"record_id\n1\n")
    first = fingerprint(path)

    assert fingerprint(path) == first
    assert len(first) == 64

    path.write_bytes(b"record_id\n2\n")
    assert fingerprint(path) != first


def test_fingerprint_of_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="absent.csv"):
        fingerprint(tmp_path / "absent.csv")


def test_csv_keeps_record_ids_as_text(tmp_path: Path) -> None:
    path = tmp_path / "batch.csv"
    path.write_text("record_id,amount\n007,1\n", encoding="utf-8")
    assert read_source(path)["record_id"].tolist() == ["007"]


def test_sqlite_source_requires_known_table(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="source_records"):
        read_source(tmp_path / "source.db")


def test_sqlite_source_without_table_raises(tmp_path: Path) -> None:
    database = tmp_path / "source.db"
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("CREATE TABLE other (id INTEGER)")
    with pytest.raises(SourceError, match="source.db"):
        read_source(database, "source_records")


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("notes.txt", b"record_id\n1\n"),
        ("empty.csv", b""),
        ("broken.xlsx", b"this is not a workbook"),
    ],
)
def test_unreadable_sources_raise_source_error(tmp_path: Path, name: str, content: bytes) -> None:
    path = tmp_path / name
    path.write_bytes(content)
    with pytest.raises(SourceError):
        read_source(path)


def test_discover_sources_filters_and_sorts(tmp_path: Path) -> None:
    for name in ["b.xlsx", "a.csv", "C.CSV", ".hidden.csv", "~$lock.xlsx", "notes.txt"]:
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "nested.csv").mkdir()
    report = tmp_path / "report.xlsx"
    report.write_bytes(b"x")

    found = discover_sources(tmp_path, exclude=[report])

    assert [path.name for path in found] == ["C.CSV", "a.csv", "b.xlsx"]


def test_discover_sources_requires_a_directory(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="not found"):
        discover_sources(tmp_path / "missing")


def test_excel_source_round_trip(tmp_path: Path, records: pd.DataFrame) -> None:
    path = tmp_path / "batch.xlsx"
    records.to_excel(path, index=False)
    assert read_source(path)["record_id"].tolist() == ["1", "2"]
