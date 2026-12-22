from pathlib import Path
import sqlite3
import pandas as pd


def read_source(source: str, sql_table: str | None = None) -> pd.DataFrame:
    path = Path(source)
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype={"record_id": "string"})
    if path.suffix.lower() in {".xls", ".xlsx"}:
        return pd.read_excel(path, dtype={"record_id": "string"})
    if path.suffix.lower() in {".sqlite", ".db"}:
        if sql_table != "source_records":
            raise ValueError("SQL input supports only the source_records table.")
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as conn:
            return pd.read_sql_query("SELECT * FROM source_records", conn)
    raise ValueError("Supported inputs: CSV, XLS/XLSX or SQLite source_records.")
