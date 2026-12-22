"""Excel report content, formatting and atomic replacement."""

from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

from reporting.reports import (
    AMOUNT_FORMAT,
    HEADER_FILL_COLOR,
    MAX_COLUMN_WIDTH,
    MIN_COLUMN_WIDTH,
    SHEET_DETAIL,
    SHEET_EXCEPTIONS,
    SHEET_NAMES,
    SHEET_TOTALS,
    write_excel,
)


@pytest.fixture
def summary() -> pd.DataFrame:
    rows = {
        "month": ["2025-01", "2025-02", "2025-02"],
        "department": ["Ops", "Ops", "Tech"],
        "region": ["India", "India", "Europe"],
        "records": [2, 3, 1],
        "amount": [100.0, 150.0, 40.0],
    }
    return pd.DataFrame(rows)


@pytest.fixture
def report(tmp_path: Path, summary: pd.DataFrame) -> Path:
    return write_excel(summary, tmp_path / "reports" / "report.xlsx")


def test_report_has_expected_sheets(report: Path) -> None:
    assert load_workbook(report).sheetnames == list(SHEET_NAMES)


def test_totals_and_exceptions_reconcile(report: Path) -> None:
    totals = pd.read_excel(report, sheet_name=SHEET_TOTALS)
    exceptions = pd.read_excel(report, sheet_name=SHEET_EXCEPTIONS)
    assert totals["amount"].tolist() == [100.0, 190.0]
    assert totals["records"].sum() == 6
    assert exceptions["exception"].tolist() == [False, True, False]


@pytest.mark.parametrize("sheet", SHEET_NAMES)
def test_every_sheet_has_a_styled_frozen_filtered_header(report: Path, sheet: str) -> None:
    worksheet = load_workbook(report)[sheet]
    header = worksheet["A1"]
    assert header.font.bold
    assert header.fill.fgColor.rgb.endswith(HEADER_FILL_COLOR)
    assert worksheet.freeze_panes == "A2"
    assert worksheet.auto_filter.ref == worksheet.dimensions


def test_amounts_use_number_format_and_widths_are_bounded(report: Path) -> None:
    worksheet = load_workbook(report)[SHEET_DETAIL]
    headers = [cell.value for cell in worksheet[1]]
    amount_column = headers.index("amount") + 1
    assert worksheet.cell(row=2, column=amount_column).number_format == AMOUNT_FORMAT
    for letter in "ABCDE":
        width = worksheet.column_dimensions[letter].width
        assert MIN_COLUMN_WIDTH <= width <= MAX_COLUMN_WIDTH


def test_failed_write_keeps_previous_report_and_no_temp_files(
    report: Path,
    summary: pd.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    previous = report.read_bytes()

    def explode(worksheet: object) -> None:
        raise RuntimeError("formatting failed")

    monkeypatch.setattr("reporting.reports._format_worksheet", explode)

    with pytest.raises(RuntimeError):
        write_excel(summary, report)

    assert report.read_bytes() == previous
    assert list(report.parent.iterdir()) == [report]


def test_empty_summary_still_produces_a_workbook(tmp_path: Path, summary: pd.DataFrame) -> None:
    path = write_excel(summary.iloc[0:0], tmp_path / "empty.xlsx")
    assert load_workbook(path).sheetnames == list(SHEET_NAMES)
