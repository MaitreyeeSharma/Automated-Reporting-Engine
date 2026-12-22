"""Batch validation against the record data contract.

A batch is accepted or rejected as a whole. Rejections carry a :class:`ValidationReport`
that names the failing columns and rules with example row numbers, never the values.
"""

from dataclasses import dataclass
from typing import Final

import numpy as np
import pandas as pd

from .config import DEFAULT_MAX_ERROR_EXAMPLES
from .exceptions import DataQualityError

__all__ = [
    "REQUIRED_COLUMNS",
    "DataQualityError",
    "ValidationIssue",
    "ValidationReport",
    "validate",
]

REQUIRED_COLUMNS: Final = ["record_id", "date", "department", "region", "amount"]
TEXT_COLUMNS: Final = ("record_id", "department", "region")
DATE_FORMAT: Final = "%Y-%m-%d"

RULE_BLANK: Final = "blank value"
RULE_DATE: Final = "missing or unparseable date"
RULE_AMOUNT: Final = "missing, non-numeric or non-finite amount"
RULE_DUPLICATE: Final = "duplicate record_id within the batch"


@dataclass(frozen=True)
class ValidationIssue:
    """One failed rule: how many rows broke it and the first few row numbers.

    Row numbers are 1-based positions within the batch, excluding the header row.
    """

    column: str
    rule: str
    count: int
    example_rows: tuple[int, ...]

    def describe(self) -> str:
        """Return a one-line, value-free description of the issue."""
        rows = ", ".join(str(row) for row in self.example_rows)
        more = ", ..." if self.count > len(self.example_rows) else ""
        return f"{self.column}: {self.rule} - {self.count} row(s), e.g. rows {rows}{more}"


@dataclass(frozen=True)
class ValidationReport:
    """Outcome of validating one batch."""

    total_rows: int
    invalid_rows: int = 0
    duplicate_rows: int = 0
    issues: tuple[ValidationIssue, ...] = ()
    missing_columns: tuple[str, ...] = ()

    @property
    def is_valid(self) -> bool:
        """True when the batch can be loaded."""
        has_problems = bool(self.invalid_rows or self.duplicate_rows or self.missing_columns)
        return self.total_rows > 0 and not has_problems

    def summary(self) -> str:
        """One-line, value-free summary used as the exception message."""
        invalid = f"{self.invalid_rows} invalid row(s)"
        duplicates = f"{self.duplicate_rows} row(s) with duplicate record IDs"
        return f"Rejected batch: {invalid}; {duplicates}."

    def format(self) -> str:
        """Render a multi-line report suitable for a terminal or a ticket."""
        lines = [f"Validation report: {self.total_rows} row(s) checked"]
        if self.missing_columns:
            lines.append(f"  missing columns: {', '.join(self.missing_columns)}")
        lines.extend(f"  - {issue.describe()}" for issue in self.issues)
        if self.total_rows == 0 and not self.missing_columns:
            lines.append("  - batch is empty")
        return "\n".join(lines)


def _example_rows(mask: pd.Series, limit: int) -> tuple[int, ...]:
    positions = np.flatnonzero(mask.to_numpy(dtype=bool))
    return tuple(int(position) + 1 for position in positions[:limit])


def _issue(column: str, rule: str, mask: pd.Series, limit: int) -> ValidationIssue | None:
    count = int(mask.sum())
    if count == 0:
        return None
    return ValidationIssue(column, rule, count, _example_rows(mask, limit))


def _normalise(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame[REQUIRED_COLUMNS].copy()
    for column in TEXT_COLUMNS:
        stripped = result[column].astype("string").str.strip()
        result[column] = stripped.mask(stripped.fillna("").eq(""))
    dates = pd.to_datetime(result["date"], errors="coerce", format="mixed")
    result["date"] = dates.dt.strftime(DATE_FORMAT)
    result["amount"] = pd.to_numeric(result["amount"], errors="coerce").astype("float64")
    return result


def validate(
    frame: pd.DataFrame,
    max_examples: int = DEFAULT_MAX_ERROR_EXAMPLES,
) -> pd.DataFrame:
    """Normalise and validate a batch, returning the clean frame or raising.

    Text columns are stripped, dates normalised to ISO ``YYYY-MM-DD`` and amounts
    coerced to finite floats. Any invalid row, duplicate ``record_id`` or empty batch
    rejects the whole batch with :class:`DataQualityError`.
    """
    present = {str(column) for column in frame.columns}
    missing = tuple(column for column in REQUIRED_COLUMNS if column not in present)
    if missing:
        report = ValidationReport(total_rows=len(frame), missing_columns=missing)
        raise DataQualityError(f"Missing required columns: {', '.join(missing)}", report)

    result = _normalise(frame)
    finite_amounts = np.isfinite(result["amount"].to_numpy(dtype="float64"))
    checks: list[tuple[str, str, pd.Series]] = [
        (column, RULE_BLANK, result[column].isna()) for column in TEXT_COLUMNS
    ]
    checks.append(("date", RULE_DATE, result["date"].isna()))
    checks.append(("amount", RULE_AMOUNT, pd.Series(~finite_amounts, index=result.index)))
    duplicates = result["record_id"].duplicated(keep=False)

    invalid = pd.Series(False, index=result.index)
    for _, _, mask in checks:
        invalid = invalid | mask
    candidates = [_issue(column, rule, mask, max_examples) for column, rule, mask in checks]
    candidates.append(_issue("record_id", RULE_DUPLICATE, duplicates, max_examples))
    issues = tuple(issue for issue in candidates if issue is not None)

    invalid_count = int(invalid.sum())
    duplicate_count = int(duplicates.sum())
    report = ValidationReport(
        total_rows=len(result),
        invalid_rows=invalid_count,
        duplicate_rows=duplicate_count,
        issues=issues,
    )
    if invalid_count or duplicate_count:
        raise DataQualityError(report.summary(), report)
    if result.empty:
        raise DataQualityError("Rejected empty batch.", report)
    return result
