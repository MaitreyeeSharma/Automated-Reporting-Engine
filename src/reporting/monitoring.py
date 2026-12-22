"""Operational monitoring: audit-trail KPIs and adjacent-month exception screening."""

from typing import Final

import pandas as pd

from .config import DEFAULT_EXCEPTION_THRESHOLD, DEFAULT_MIN_BASE

SEGMENT_COLUMNS: Final = ["department", "region"]
EXCEPTION_COLUMNS: Final = [
    "month",
    "department",
    "region",
    "amount",
    "previous_amount",
    "change_pct",
    "exception",
]
STATUS_SUCCESS: Final = "success"
STATUS_SKIPPED: Final = "skipped"
FAILURE_STATUSES: Final = ("failed", "report_failed")
MONTHS_PER_YEAR: Final = 12


def _empty_exceptions() -> pd.DataFrame:
    columns = {
        "month": pd.Series(dtype="object"),
        "department": pd.Series(dtype="object"),
        "region": pd.Series(dtype="object"),
        "amount": pd.Series(dtype="float64"),
        "previous_amount": pd.Series(dtype="float64"),
        "change_pct": pd.Series(dtype="float64"),
        "exception": pd.Series(dtype="bool"),
    }
    return pd.DataFrame(columns)


def detect_exceptions(
    summary: pd.DataFrame,
    threshold: float = DEFAULT_EXCEPTION_THRESHOLD,
    min_base: float = DEFAULT_MIN_BASE,
) -> pd.DataFrame:
    """Flag adjacent-month amount changes per department/region segment.

    A month is compared only with the immediately preceding calendar month of the same
    segment (no interpolation across gaps) and only when that baseline's absolute
    amount is at least ``min_base``. ``threshold`` is a fraction (0.30 = 30 %).
    """
    if threshold <= 0 or min_base <= 0:
        raise ValueError("threshold and min_base must be positive")
    if summary.empty:
        return _empty_exceptions()

    data = summary.copy()
    periods = pd.PeriodIndex(data["month"], freq="M")
    data["month_index"] = periods.year.to_numpy() * MONTHS_PER_YEAR + periods.month.to_numpy()
    data = data.sort_values([*SEGMENT_COLUMNS, "month_index"])

    grouped = data.groupby(SEGMENT_COLUMNS, sort=False)
    previous_amount = grouped["amount"].shift()
    previous_index = grouped["month_index"].shift()

    adjacent = (data["month_index"] - previous_index) == 1
    comparable = adjacent & (previous_amount.abs() >= min_base)
    change_pct = (data["amount"] - previous_amount) / previous_amount.abs() * 100

    data["previous_amount"] = previous_amount.where(comparable)
    data["change_pct"] = change_pct.where(comparable)
    data["exception"] = data["change_pct"].abs() >= 100 * threshold
    return data[EXCEPTION_COLUMNS]


def audit_summary(audit: pd.DataFrame) -> dict[str, int | float | None]:
    """Summarise the audit trail: runs, outcomes, success rate and rows loaded.

    Skipped (unchanged) batches are counted separately and excluded from the success
    rate, which is ``None`` when nothing has been attempted.
    """
    statuses = audit["status"]
    successful = int(statuses.eq(STATUS_SUCCESS).sum())
    skipped = int(statuses.eq(STATUS_SKIPPED).sum())
    failed = int(statuses.isin(FAILURE_STATUSES).sum())
    attempted = successful + failed
    runs = int(audit["run_id"].nunique()) if "run_id" in audit.columns else len(audit)
    return {
        "runs": runs,
        "batches": len(audit),
        "successful": successful,
        "skipped": skipped,
        "failed": failed,
        "success_rate": 100 * successful / attempted if attempted else None,
        "rows_loaded": int(audit["rows_loaded"].sum()),
    }
