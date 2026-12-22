"""Deterministic demo data generation."""

from pathlib import Path

import pandas as pd

from reporting.demo import (
    SPIKE_DEPARTMENT,
    SPIKE_MONTH,
    build_demo_frame,
    write_demo,
    write_monthly_demo,
)
from reporting.monitoring import detect_exceptions
from reporting.validation import validate


def test_demo_is_deterministic_and_valid() -> None:
    frame = build_demo_frame()
    pd.testing.assert_frame_equal(frame, build_demo_frame())
    assert len(frame) == 2880
    assert len(validate(frame)) == 2880


def test_different_seed_changes_amounts() -> None:
    assert not build_demo_frame(1)["amount"].equals(build_demo_frame(2)["amount"])


def test_spike_is_detected_as_exception() -> None:
    frame = build_demo_frame()
    frame["month"] = frame["date"].str.slice(0, 7)
    summary = frame.groupby(["month", "department", "region"], as_index=False)["amount"].sum()

    exceptions = detect_exceptions(summary)

    flagged = exceptions[exceptions["exception"]]
    in_spike_month = flagged["month"] == SPIKE_MONTH
    in_spike_department = flagged["department"] == SPIKE_DEPARTMENT
    assert len(flagged[in_spike_month & in_spike_department]) >= 1


def test_write_demo_and_monthly_files_match(tmp_path: Path) -> None:
    single = write_demo(tmp_path / "demo.csv")
    monthly = write_monthly_demo(tmp_path / "incoming")

    combined = pd.concat([pd.read_csv(path) for path in monthly], ignore_index=True)

    assert len(monthly) == 24
    assert monthly[0].name == "demo-2024-01.csv"
    pd.testing.assert_frame_equal(combined, pd.read_csv(single))
