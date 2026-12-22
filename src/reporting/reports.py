"""Excel management report, written to a temporary file and atomically swapped in."""

import os
import tempfile
from pathlib import Path
from typing import Any, Final

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .config import DEFAULT_EXCEPTION_THRESHOLD
from .monitoring import detect_exceptions

SHEET_DETAIL: Final = "Monthly Detail"
SHEET_TOTALS: Final = "Monthly Totals"
SHEET_EXCEPTIONS: Final = "Exceptions"
SHEET_NAMES: Final = (SHEET_DETAIL, SHEET_TOTALS, SHEET_EXCEPTIONS)

HEADER_FILL_COLOR: Final = "173847"
HEADER_FONT_COLOR: Final = "FFFFFF"
MIN_COLUMN_WIDTH: Final = 13
MAX_COLUMN_WIDTH: Final = 38
COLUMN_PADDING: Final = 3
AMOUNT_FORMAT: Final = "#,##0.00"
PERCENT_FORMAT: Final = "0.0"
NUMBER_FORMATS: Final = {
    "amount": AMOUNT_FORMAT,
    "previous_amount": AMOUNT_FORMAT,
    "change_pct": PERCENT_FORMAT,
}
REPORT_FILE_MODE: Final = 0o644


def build_report_frames(
    summary: pd.DataFrame,
    threshold: float = DEFAULT_EXCEPTION_THRESHOLD,
) -> dict[str, pd.DataFrame]:
    """Return the report sheets, in order, keyed by sheet name."""
    totals = summary.groupby("month", as_index=False)[["records", "amount"]].sum()
    return {
        SHEET_DETAIL: summary,
        SHEET_TOTALS: totals,
        SHEET_EXCEPTIONS: detect_exceptions(summary, threshold),
    }


def write_excel(
    summary: pd.DataFrame,
    destination: Path,
    threshold: float = DEFAULT_EXCEPTION_THRESHOLD,
) -> Path:
    """Write the report next to ``destination`` and atomically replace it.

    Readers see either the previous complete workbook or the new one, never a partial
    file. The temporary file is removed if anything fails.
    """
    frames = build_report_frames(summary, threshold)
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(suffix=".xlsx", dir=destination.parent)
    os.close(handle)
    temp_path = Path(temp_name)
    try:
        with pd.ExcelWriter(temp_path, engine="openpyxl") as writer:
            for sheet_name, frame in frames.items():
                frame.to_excel(writer, sheet_name=sheet_name, index=False)
            for worksheet in writer.sheets.values():
                _format_worksheet(worksheet)
        temp_path.chmod(REPORT_FILE_MODE)
        os.replace(temp_path, destination)
    finally:
        temp_path.unlink(missing_ok=True)
    return destination


def _format_worksheet(worksheet: Any) -> None:
    """Style the header row, freeze it, add filters, size columns and format numbers."""
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions
    header_fill = PatternFill("solid", fgColor=HEADER_FILL_COLOR)
    header_font = Font(bold=True, color=HEADER_FONT_COLOR)
    for cell in worksheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center")
    for column in worksheet.columns:
        longest = max(len(str(cell.value or "")) for cell in column)
        width = min(MAX_COLUMN_WIDTH, max(MIN_COLUMN_WIDTH, longest + COLUMN_PADDING))
        worksheet.column_dimensions[get_column_letter(column[0].column)].width = width
        number_format = NUMBER_FORMATS.get(str(column[0].value))
        if number_format is not None:
            for cell in column[1:]:
                cell.number_format = number_format
