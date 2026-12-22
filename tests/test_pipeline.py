"""Pipeline behaviour: loading, idempotency, incremental skips, directory mode and auditing."""

import logging
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from reporting.exceptions import ConfigurationError, ReportError, SourceError
from reporting.pipeline import PipelineConfig, ReportingPipeline
from reporting.store import AuditStatus
from reporting.validation import DataQualityError

Query = Callable[[str], Any]
WriteCsv = Callable[[pd.DataFrame, str], Path]


def test_replay_is_idempotent_and_updates_changed_values(
    config: PipelineConfig,
    pipeline: ReportingPipeline,
    records: pd.DataFrame,
    query: Query,
) -> None:
    pipeline.run(config)
    replay = pipeline.run(replace(config, force=True))
    assert query("SELECT COUNT(*) FROM fact_records") == 2
    assert replay.rows_inserted == 0
    assert replay.files[0].rows_unchanged == 2

    records.loc[0, "amount"] = 50
    records.to_csv(config.source, index=False)
    pipeline.run(config)

    assert query("SELECT SUM(amount) FROM fact_records") == 70
    assert query("SELECT COUNT(*) FROM pipeline_audit WHERE status='success'") == 3


def test_invalid_batch_keeps_existing_records_and_report(
    config: PipelineConfig,
    pipeline: ReportingPipeline,
    records: pd.DataFrame,
    query: Query,
) -> None:
    pipeline.run(config)
    report = config.report.read_bytes()
    records.loc[0, "date"] = "bad"
    records.to_csv(config.source, index=False)

    with pytest.raises(DataQualityError):
        pipeline.run(config)

    assert query("SELECT SUM(amount) FROM fact_records") == 30
    assert config.report.read_bytes() == report
    assert query("SELECT COUNT(*) FROM pipeline_audit WHERE status='failed'") == 1


def test_excel_export_totals(config: PipelineConfig, pipeline: ReportingPipeline) -> None:
    pipeline.run(config)
    report = pd.read_excel(config.report, sheet_name="Monthly Totals")
    assert report["amount"].sum() == 30


def test_excel_input(
    tmp_path: Path,
    config: PipelineConfig,
    pipeline: ReportingPipeline,
    records: pd.DataFrame,
    query: Query,
) -> None:
    source = tmp_path / "source.xlsx"
    records.to_excel(source, index=False)
    pipeline.run(replace(config, source=str(source)))
    assert query("SELECT COUNT(*) FROM fact_records") == 2


def test_sql_input(
    tmp_path: Path,
    config: PipelineConfig,
    pipeline: ReportingPipeline,
    records: pd.DataFrame,
    query: Query,
) -> None:
    source = tmp_path / "source.db"
    with closing(sqlite3.connect(source)) as connection, connection:
        records.to_sql("source_records", connection, index=False)
    pipeline.run(replace(config, source=str(source), sql_table="source_records"))
    assert query("SELECT SUM(amount) FROM fact_records") == 30


def test_unchanged_source_is_skipped_and_report_kept(
    config: PipelineConfig,
    pipeline: ReportingPipeline,
    query: Query,
) -> None:
    first = pipeline.run(config)
    report = config.report.read_bytes()

    second = pipeline.run(config)

    assert first.status == "success"
    assert second.status == "skipped"
    assert second.rows_loaded == 0
    assert second.report is None
    assert config.report.read_bytes() == report
    assert query("SELECT COUNT(*) FROM pipeline_audit WHERE status='skipped'") == 1


def test_force_reloads_unchanged_source(
    config: PipelineConfig,
    pipeline: ReportingPipeline,
) -> None:
    pipeline.run(config)
    forced = pipeline.run(replace(config, force=True))
    assert forced.status == "success"
    assert forced.rows_loaded == 2
    assert forced.report == config.report


def test_skipped_run_regenerates_missing_report(
    config: PipelineConfig,
    pipeline: ReportingPipeline,
) -> None:
    pipeline.run(config)
    config.report.unlink()
    result = pipeline.run(config)
    assert result.status == "skipped"
    assert config.report.exists()


def test_counts_inserted_updated_and_unchanged_rows(
    config: PipelineConfig,
    pipeline: ReportingPipeline,
    records: pd.DataFrame,
    query: Query,
) -> None:
    pipeline.run(config)
    records.loc[0, "amount"] = 99
    records.loc[2] = ["3", "2025-03-01", "Tech", "India", 5]
    records.to_csv(config.source, index=False)

    result = pipeline.run(config)

    batch = result.files[0]
    assert batch.rows_inserted == 1
    assert batch.rows_updated == 1
    assert batch.rows_unchanged == 1
    latest = "SELECT {} FROM pipeline_audit ORDER BY audit_id DESC LIMIT 1"
    assert query(latest.format("rows_inserted")) == 1
    assert query(latest.format("rows_updated")) == 1


def test_reverted_content_is_reloaded(
    config: PipelineConfig,
    pipeline: ReportingPipeline,
    records: pd.DataFrame,
    query: Query,
) -> None:
    original = config.source_path.read_bytes()
    pipeline.run(config)
    records.loc[0, "amount"] = 99
    records.to_csv(config.source, index=False)
    pipeline.run(config)

    config.source_path.write_bytes(original)
    result = pipeline.run(config)

    assert result.status == "success"
    assert query("SELECT SUM(amount) FROM fact_records") == 30


def test_run_id_and_fingerprint_are_recorded(
    config: PipelineConfig,
    pipeline: ReportingPipeline,
    query: Query,
) -> None:
    result = pipeline.run(config)
    assert query("SELECT run_id FROM pipeline_audit") == result.run_id
    assert query("SELECT run_id FROM source_files") == result.run_id
    assert query("SELECT sha256 FROM source_files") == result.files[0].sha256
    assert query("SELECT source_sha256 FROM pipeline_audit") == result.files[0].sha256


def test_directory_mode_loads_good_files_and_isolates_rejections(
    tmp_path: Path,
    pipeline: ReportingPipeline,
    records: pd.DataFrame,
    write_csv: WriteCsv,
) -> None:
    write_csv(records.iloc[:1], "incoming/a.csv")
    write_csv(records.iloc[1:], "incoming/b.csv")
    write_csv(records.iloc[:1].assign(record_id="9", amount="n/a"), "incoming/c.csv")
    (tmp_path / "incoming" / "notes.txt").write_text("not a batch", encoding="utf-8")
    config = PipelineConfig(
        tmp_path / "incoming",
        tmp_path / "warehouse.db",
        tmp_path / "report.xlsx",
    )

    result = pipeline.run_directory(config)

    assert [item.source_name for item in result.files] == ["a.csv", "b.csv", "c.csv"]
    assert [item.status for item in result.files] == [
        AuditStatus.SUCCESS,
        AuditStatus.SUCCESS,
        AuditStatus.FAILED,
    ]
    assert result.status == "partial"
    assert result.files[2].error_type == "DataQualityError"
    assert result.rows_inserted == 2
    assert config.report.exists()

    rerun = pipeline.run_directory(config)
    assert [item.status for item in rerun.files] == [
        AuditStatus.SKIPPED,
        AuditStatus.SKIPPED,
        AuditStatus.FAILED,
    ]
    assert rerun.status == "failed"


def test_directory_mode_rerun_skips_everything(
    tmp_path: Path,
    pipeline: ReportingPipeline,
    records: pd.DataFrame,
    write_csv: WriteCsv,
) -> None:
    write_csv(records, "incoming/batch-1.csv")
    config = PipelineConfig(
        tmp_path / "incoming",
        tmp_path / "warehouse.db",
        tmp_path / "report.xlsx",
    )
    assert pipeline.run_directory(config).status == "success"

    write_csv(records.assign(record_id=["3", "4"]), "incoming/batch-2.csv")
    second = pipeline.run_directory(config)
    third = pipeline.run_directory(config)

    assert [item.status for item in second.files] == [AuditStatus.SKIPPED, AuditStatus.SUCCESS]
    assert third.status == "skipped"
    assert third.report is None


def test_directory_mode_ignores_its_own_warehouse_and_report(
    tmp_path: Path,
    pipeline: ReportingPipeline,
    records: pd.DataFrame,
    write_csv: WriteCsv,
) -> None:
    write_csv(records, "data/batch.csv")
    data = tmp_path / "data"
    config = PipelineConfig(data, data / "warehouse.db", data / "report.xlsx")

    pipeline.run_directory(config)
    result = pipeline.run_directory(config)

    assert [item.source_name for item in result.files] == ["batch.csv"]


def test_directory_mode_with_no_sources(tmp_path: Path, pipeline: ReportingPipeline) -> None:
    (tmp_path / "empty").mkdir()
    config = PipelineConfig(tmp_path / "empty", tmp_path / "w.db", tmp_path / "r.xlsx")
    result = pipeline.run_directory(config)
    assert result.status == "no_sources"
    assert result.to_dict()["files"] == []


def test_directory_mode_requires_existing_directory(
    tmp_path: Path,
    pipeline: ReportingPipeline,
) -> None:
    config = PipelineConfig(tmp_path / "missing", tmp_path / "w.db", tmp_path / "r.xlsx")
    with pytest.raises(SourceError):
        pipeline.run_directory(config)


def test_unexpected_error_aborts_directory_run_after_auditing(
    tmp_path: Path,
    pipeline: ReportingPipeline,
    records: pd.DataFrame,
    write_csv: WriteCsv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(frame: pd.DataFrame, max_examples: int) -> pd.DataFrame:
        raise RuntimeError("boom")

    monkeypatch.setattr("reporting.pipeline.validate", explode)
    write_csv(records, "incoming/batch.csv")
    config = PipelineConfig(tmp_path / "incoming", tmp_path / "w.db", tmp_path / "r.xlsx")

    with pytest.raises(RuntimeError):
        pipeline.run_directory(config)

    with closing(sqlite3.connect(config.database)) as connection:
        row = connection.execute("SELECT status, message FROM pipeline_audit").fetchone()
    assert row == ("failed", "RuntimeError")


def test_report_failure_is_audited_and_data_kept(
    config: PipelineConfig,
    pipeline: ReportingPipeline,
    query: Query,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*args: object, **kwargs: object) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr("reporting.pipeline.write_excel", fail)

    with pytest.raises(ReportError):
        pipeline.run(config)

    assert query("SELECT status FROM pipeline_audit") == "report_failed"
    assert query("SELECT message FROM pipeline_audit") == "report generation failed: OSError"
    assert query("SELECT COUNT(*) FROM fact_records") == 2


@pytest.mark.parametrize(
    ("database_name", "report_name"),
    [
        ("same.db", "same.db"),
        ("source.csv", "report.xlsx"),
        ("warehouse.db", "source.csv"),
    ],
)
def test_colliding_paths_are_rejected(
    tmp_path: Path,
    source_csv: Path,
    pipeline: ReportingPipeline,
    database_name: str,
    report_name: str,
) -> None:
    config = PipelineConfig(source_csv, tmp_path / database_name, tmp_path / report_name)
    with pytest.raises(ConfigurationError):
        pipeline.run(config)


def test_unsupported_source_is_audited(
    tmp_path: Path,
    config: PipelineConfig,
    pipeline: ReportingPipeline,
    query: Query,
) -> None:
    source = tmp_path / "notes.txt"
    source.write_text("record_id\n1\n", encoding="utf-8")

    with pytest.raises(SourceError):
        pipeline.run(replace(config, source=source))

    assert query("SELECT status FROM pipeline_audit") == "failed"
    assert query("SELECT message FROM pipeline_audit").startswith("SourceError: ")


def test_missing_source_raises_source_error(
    tmp_path: Path,
    config: PipelineConfig,
    pipeline: ReportingPipeline,
) -> None:
    with pytest.raises(SourceError):
        pipeline.run(replace(config, source=tmp_path / "absent.csv"))


def test_row_values_never_reach_logs_or_audit(
    config: PipelineConfig,
    pipeline: ReportingPipeline,
    records: pd.DataFrame,
    query: Query,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "SECRET-VALUE-7731"
    records["department"] = records["department"].astype(object)
    records.loc[0, "department"] = secret
    records.loc[1, "date"] = secret
    records.to_csv(config.source, index=False)
    caplog.set_level(logging.DEBUG, logger="reporting")

    with pytest.raises(DataQualityError) as excinfo:
        pipeline.run(config)

    assert excinfo.value.report is not None
    assert secret not in caplog.text
    assert secret not in str(excinfo.value)
    assert secret not in excinfo.value.report.format()
    assert secret not in query("SELECT message FROM pipeline_audit")


def test_run_result_serialises_to_json_friendly_dict(
    config: PipelineConfig,
    pipeline: ReportingPipeline,
) -> None:
    summary = pipeline.run(config).to_dict()
    assert summary["status"] == "success"
    assert summary["rows_read"] == 2
    assert summary["files_loaded"] == 1
    assert summary["report"] == str(config.report)
    assert summary["files"][0]["status"] == "success"
