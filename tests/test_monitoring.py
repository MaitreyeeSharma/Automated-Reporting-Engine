"""Adjacent-month exception rules and audit KPIs."""

import pandas as pd
import pytest

from reporting.monitoring import EXCEPTION_COLUMNS, audit_summary, detect_exceptions


def _segment(months: list[str], amounts: list[float]) -> pd.DataFrame:
    rows = {
        "month": months,
        "department": ["Ops"] * len(months),
        "region": ["India"] * len(months),
        "amount": amounts,
    }
    return pd.DataFrame(rows)


def test_exceptions() -> None:
    result = detect_exceptions(_segment(["2025-01", "2025-02", "2025-04"], [100, 150, 10]))
    assert result["exception"].tolist() == [False, True, False]
    assert result["change_pct"].iloc[1] == pytest.approx(50)


def test_zero_baseline() -> None:
    assert not detect_exceptions(_segment(["2025-01", "2025-02"], [0, 100]))["exception"].any()


def test_year_boundary_counts_as_adjacent() -> None:
    result = detect_exceptions(_segment(["2024-12", "2025-01"], [100, 200]))
    assert result["change_pct"].tolist()[1] == pytest.approx(100)


def test_segments_are_compared_independently() -> None:
    data = pd.concat(
        [
            _segment(["2025-01", "2025-02"], [100, 101]),
            _segment(["2025-01", "2025-02"], [100, 300]).assign(region="Europe"),
        ],
        ignore_index=True,
    )
    result = detect_exceptions(data)
    flagged = result[result["exception"]]
    assert flagged["region"].tolist() == ["Europe"]


@pytest.mark.parametrize(
    ("threshold", "expected"),
    [(0.10, True), (0.50, True), (0.51, False)],
)
def test_threshold_is_inclusive(threshold: float, expected: bool) -> None:
    result = detect_exceptions(_segment(["2025-01", "2025-02"], [100, 150]), threshold)
    assert bool(result["exception"].iloc[1]) is expected


@pytest.mark.parametrize(("threshold", "min_base"), [(0, 1.0), (-0.1, 1.0), (0.3, 0)])
def test_invalid_parameters_are_rejected(threshold: float, min_base: float) -> None:
    with pytest.raises(ValueError, match="positive"):
        detect_exceptions(_segment(["2025-01"], [1]), threshold, min_base)


def test_empty_summary_returns_typed_empty_frame() -> None:
    result = detect_exceptions(_segment([], []))
    assert list(result.columns) == EXCEPTION_COLUMNS
    assert result["exception"].dtype == "bool"
    assert result[result["exception"]].empty


def test_audit() -> None:
    rows = {"status": ["success", "failed", "report_failed"], "rows_loaded": [4, 0, 2]}
    audit = pd.DataFrame(rows)
    assert audit_summary(audit)["failed"] == 2


def test_audit_summary_excludes_skipped_from_success_rate() -> None:
    rows = {
        "run_id": ["r1", "r1", "r2", "r3"],
        "status": ["success", "skipped", "skipped", "failed"],
        "rows_loaded": [10, 0, 0, 0],
    }
    audit = pd.DataFrame(rows)
    stats = audit_summary(audit)
    assert stats["runs"] == 3
    assert stats["batches"] == 4
    assert stats["skipped"] == 2
    assert stats["success_rate"] == pytest.approx(50)
    assert stats["rows_loaded"] == 10


def test_audit_summary_without_attempts_has_no_rate() -> None:
    rows = {"run_id": ["r1"], "status": ["skipped"], "rows_loaded": [0]}
    audit = pd.DataFrame(rows)
    assert audit_summary(audit)["success_rate"] is None
