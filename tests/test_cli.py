"""CLI behaviour and exit codes, exercised through ``main(argv)``."""

import json
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest

from reporting import __version__
from reporting.cli import ExitCode, main
from reporting.pipeline import PipelineConfig, ReportingPipeline

WriteCsv = Callable[[pd.DataFrame, str], Path]


def _run_args(config: PipelineConfig, *extra: str) -> list[str]:
    return [
        "run",
        "--source",
        str(config.source),
        "--database",
        str(config.database),
        "--report",
        str(config.report),
        *extra,
    ]


def _json_out(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    output: dict[str, object] = json.loads(capsys.readouterr().out)
    return output


def test_run_succeeds_and_prints_summary(
    config: PipelineConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(_run_args(config)) == ExitCode.OK
    summary = _json_out(capsys)
    assert summary["status"] == "success"
    assert summary["rows_inserted"] == 2
    assert config.report.exists()


def test_rerun_is_skipped_unless_forced(
    config: PipelineConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(_run_args(config))
    capsys.readouterr()

    assert main(_run_args(config)) == ExitCode.OK
    assert _json_out(capsys)["status"] == "skipped"

    assert main(_run_args(config, "--force")) == ExitCode.OK
    assert _json_out(capsys)["status"] == "success"


def test_rejected_batch_exits_3_with_report(
    config: PipelineConfig,
    records: pd.DataFrame,
    capsys: pytest.CaptureFixture[str],
) -> None:
    records.loc[0, "date"] = "bad"
    records.to_csv(config.source, index=False)

    assert main(_run_args(config)) == ExitCode.DATA_REJECTED

    stderr = capsys.readouterr().err
    assert "Batch rejected" in stderr
    assert "date: missing or unparseable date" in stderr


def test_missing_source_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = PipelineConfig(tmp_path / "absent.csv", tmp_path / "w.db", tmp_path / "r.xlsx")
    assert main(_run_args(config)) == ExitCode.FAILURE
    assert "Pipeline failed" in capsys.readouterr().err


def test_source_dir_with_rejected_file_exits_3(
    tmp_path: Path,
    records: pd.DataFrame,
    write_csv: WriteCsv,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_csv(records, "incoming/good.csv")
    write_csv(records.assign(record_id=["3", "3"]), "incoming/duplicates.csv")
    args = [
        "run",
        "--source-dir",
        str(tmp_path / "incoming"),
        "--database",
        str(tmp_path / "w.db"),
        "--report",
        str(tmp_path / "r.xlsx"),
    ]

    assert main(args) == ExitCode.DATA_REJECTED
    summary = _json_out(capsys)
    assert summary["status"] == "partial"
    assert summary["files_loaded"] == 1
    assert summary["files_failed"] == 1


def test_source_dir_failure_other_than_validation_exits_1(
    tmp_path: Path,
    records: pd.DataFrame,
    write_csv: WriteCsv,
) -> None:
    write_csv(records, "incoming/good.csv")
    (tmp_path / "incoming" / "broken.xlsx").write_bytes(b"not a workbook")
    args = [
        "run",
        "--source-dir",
        str(tmp_path / "incoming"),
        "--database",
        str(tmp_path / "w.db"),
        "--report",
        str(tmp_path / "r.xlsx"),
    ]
    assert main(args) == ExitCode.FAILURE


def test_sql_table_is_rejected_in_directory_mode(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = ["run", "--source-dir", str(tmp_path), "--sql-table", "source_records"]
    assert main(args) == ExitCode.USAGE
    assert "--sql-table" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["run"],
        ["run", "--source", "a.csv", "--source-dir", "data"],
        ["unknown-command"],
    ],
)
def test_usage_errors_exit_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(argv)
    assert excinfo.value.code == ExitCode.USAGE


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_invalid_environment_exits_2(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("REPORTING_EXCEPTION_THRESHOLD", "lots")
    assert main(["audit"]) == ExitCode.USAGE
    assert "REPORTING_EXCEPTION_THRESHOLD" in capsys.readouterr().err


def test_environment_supplies_default_paths(
    config: PipelineConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPORTING_DB", str(config.database))
    monkeypatch.setenv("REPORTING_REPORT", str(config.report))
    assert main(["run", "--source", str(config.source)]) == ExitCode.OK
    assert config.database.exists()
    assert config.report.exists()


def test_unexpected_errors_exit_1_without_details(
    config: PipelineConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def explode(self: ReportingPipeline, config: PipelineConfig) -> None:
        raise RuntimeError("sensitive detail")

    monkeypatch.setattr(ReportingPipeline, "run", explode)

    assert main(_run_args(config)) == ExitCode.FAILURE
    stderr = capsys.readouterr().err
    assert "Unexpected error: RuntimeError" in stderr
    assert "sensitive detail" not in stderr


def test_json_logging_emits_one_object_per_line(
    config: PipelineConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--log-format", "json", *_run_args(config)]) == ExitCode.OK
    lines = [line for line in capsys.readouterr().err.splitlines() if line.strip()]
    events = [json.loads(line) for line in lines]
    assert events
    assert any("run_id=" in event["message"] for event in events)
    assert {event["logger"] for event in events} <= {
        "reporting.pipeline",
        "reporting.store",
    }


def test_generate_demo_writes_single_file(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = tmp_path / "demo.csv"
    assert main(["generate-demo", "--output", str(output)]) == ExitCode.OK
    assert len(pd.read_csv(output)) == 2880
    assert str(output) in capsys.readouterr().out


def test_generate_demo_writes_monthly_files(tmp_path: Path) -> None:
    target = tmp_path / "incoming"
    assert main(["generate-demo", "--monthly-dir", str(target)]) == ExitCode.OK
    assert len(list(target.glob("demo-*.csv"))) == 24


def test_audit_lists_recent_runs(
    config: PipelineConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(_run_args(config))
    run_id = _json_out(capsys)["run_id"]

    assert main(["audit", "--database", str(config.database)]) == ExitCode.OK
    table = capsys.readouterr().out
    assert str(run_id) in table
    assert "rows_inserted" in table

    assert main(["audit", "--database", str(config.database), "--json"]) == ExitCode.OK
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["run_id"] == run_id
    assert rows[0]["status"] == "success"


def test_audit_on_empty_warehouse(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    database = tmp_path / "w.db"
    args = ["run", "--source-dir", str(empty), "--database", str(database)]
    assert main([*args, "--report", str(tmp_path / "r.xlsx")]) == ExitCode.OK
    capsys.readouterr()

    assert main(["audit", "--database", str(database)]) == ExitCode.OK
    assert "No audit rows recorded yet." in capsys.readouterr().out


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["audit", "--database", "does-not-exist.db"], ExitCode.FAILURE),
        (["audit", "--limit", "0"], ExitCode.USAGE),
    ],
)
def test_audit_errors(argv: list[str], expected: ExitCode) -> None:
    assert main(argv) == expected
