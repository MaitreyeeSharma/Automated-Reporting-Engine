from pathlib import Path
import sqlite3
import tempfile
import unittest

import pandas as pd

from reporting.pipeline import PipelineConfig, ReportingPipeline
from reporting.validation import DataQualityError, validate


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = PipelineConfig(str(self.root / "source.csv"), self.root / "warehouse.db", self.root / "report.xlsx")
        self.df = pd.DataFrame({"record_id": ["1", "2"], "date": ["2025-01-01", "2025-02-01"],
                                "department": ["Tech", "Ops"], "region": ["India", "Europe"], "amount": [10, 20]})
        self.df.to_csv(self.config.source, index=False)
        self.pipeline = ReportingPipeline()

    def query(self, query):
        with sqlite3.connect(self.config.database) as conn:
            return conn.execute(query).fetchone()[0]

    def test_idempotent_load_and_update(self):
        self.pipeline.run(self.config)
        self.pipeline.run(self.config)
        self.assertEqual(self.query("SELECT COUNT(*) FROM fact_records"), 2)
        self.df.loc[0, "amount"] = 50
        self.df.to_csv(self.config.source, index=False)
        self.pipeline.run(self.config)
        self.assertEqual(self.query("SELECT SUM(amount) FROM fact_records"), 70)
        self.assertEqual(self.query("SELECT COUNT(*) FROM pipeline_audit WHERE status='success'"), 3)

    def test_invalid_batch_keeps_existing_records_and_report(self):
        self.pipeline.run(self.config)
        report = self.config.report.read_bytes()
        self.df.loc[0, "date"] = "bad"
        self.df.to_csv(self.config.source, index=False)
        with self.assertRaises(DataQualityError):
            self.pipeline.run(self.config)
        self.assertEqual(self.query("SELECT SUM(amount) FROM fact_records"), 30)
        self.assertEqual(self.config.report.read_bytes(), report)
        self.assertEqual(self.query("SELECT COUNT(*) FROM pipeline_audit WHERE status='failed'"), 1)

    def test_excel_export_totals(self):
        self.pipeline.run(self.config)
        report = pd.read_excel(self.config.report, sheet_name="Monthly Totals")
        self.assertEqual(report.amount.sum(), 30)

    def test_excel_input(self):
        source = self.root / "source.xlsx"
        self.df.to_excel(source, index=False)
        self.pipeline.run(PipelineConfig(str(source), self.config.database, self.config.report))
        self.assertEqual(self.query("SELECT COUNT(*) FROM fact_records"), 2)

    def test_sql_input(self):
        source = self.root / "source.db"
        with sqlite3.connect(source) as conn:
            self.df.to_sql("source_records", conn, index=False)
        self.pipeline.run(PipelineConfig(str(source), self.config.database, self.config.report, "source_records"))
        self.assertEqual(self.query("SELECT SUM(amount) FROM fact_records"), 30)

    def test_duplicates_rejected(self):
        with self.assertRaises(DataQualityError):
            validate(pd.concat([self.df, self.df]))

    def test_schema_error(self):
        with self.assertRaises(DataQualityError):
            validate(self.df.drop(columns="amount"))


if __name__ == "__main__":
    unittest.main()
