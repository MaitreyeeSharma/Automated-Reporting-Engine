import sqlite3
import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS fact_records (
  record_id TEXT PRIMARY KEY, date TEXT NOT NULL, department TEXT NOT NULL,
  region TEXT NOT NULL, amount REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_fact_date ON fact_records(date);
CREATE TABLE IF NOT EXISTS pipeline_audit (
  run_id TEXT PRIMARY KEY, status TEXT NOT NULL, source_name TEXT NOT NULL,
  started_at TEXT NOT NULL, finished_at TEXT NOT NULL, rows_read INTEGER NOT NULL,
  rows_loaded INTEGER NOT NULL, message TEXT NOT NULL
);
"""


class Warehouse:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.connection.executescript(SCHEMA)

    def upsert(self, data: pd.DataFrame):
        """Idempotent batch on a stable record ID; caller manages transaction."""
        self.connection.executemany("""
            INSERT INTO fact_records VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(record_id) DO UPDATE SET
                date=excluded.date, department=excluded.department,
                region=excluded.region, amount=excluded.amount
            """, data.itertuples(index=False, name=None))

    def summary(self) -> pd.DataFrame:
        return pd.read_sql_query("""
            SELECT substr(date, 1, 7) AS month, department, region,
                   COUNT(*) AS records, SUM(amount) AS amount
            FROM fact_records
            GROUP BY month, department, region ORDER BY month, department, region
            """, self.connection)

    def audit(self, run_id, status, source_name, started, finished, rows_read, rows_loaded, message):
        with self.connection:
            self.connection.execute("INSERT INTO pipeline_audit VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                    (run_id, status, source_name, started, finished, rows_read, rows_loaded, message))
