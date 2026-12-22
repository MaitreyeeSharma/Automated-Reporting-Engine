"""Data contract validation and value-free error reporting."""

import pandas as pd
import pytest

from reporting.validation import (
    RULE_AMOUNT,
    RULE_BLANK,
    RULE_DATE,
    RULE_DUPLICATE,
    DataQualityError,
    ValidationReport,
    validate,
)


def _rejection(frame: pd.DataFrame, max_examples: int = 5) -> ValidationReport:
    with pytest.raises(DataQualityError) as excinfo:
        validate(frame, max_examples)
    assert excinfo.value.report is not None
    return excinfo.value.report


def test_valid_batch_is_normalised(records: pd.DataFrame) -> None:
    records["department"] = ["  Tech ", "Ops"]
    records["date"] = ["2025-01-01 09:30:00", "2025-02-01 10:00:00"]

    clean = validate(records)

    assert clean["department"].tolist() == ["Tech", "Ops"]
    assert clean["date"].tolist() == ["2025-01-01", "2025-02-01"]
    assert clean["amount"].dtype == "float64"
    assert list(clean.columns) == ["record_id", "date", "department", "region", "amount"]


@pytest.mark.parametrize(
    ("column", "value", "rule"),
    [
        ("date", "not-a-date", RULE_DATE),
        ("amount", "abc", RULE_AMOUNT),
        ("amount", float("inf"), RULE_AMOUNT),
        ("department", "   ", RULE_BLANK),
        ("region", "", RULE_BLANK),
        ("record_id", None, RULE_BLANK),
    ],
)
def test_one_bad_value_rejects_the_whole_batch(
    records: pd.DataFrame,
    column: str,
    value: object,
    rule: str,
) -> None:
    records[column] = records[column].astype(object)
    records.loc[1, column] = value

    report = _rejection(records)

    assert report.invalid_rows == 1
    assert not report.is_valid
    issue = next(issue for issue in report.issues if issue.column == column)
    assert issue.rule == rule
    assert issue.example_rows == (2,)


def test_duplicate_record_ids_are_rejected(records: pd.DataFrame) -> None:
    report = _rejection(pd.concat([records, records], ignore_index=True))

    assert report.duplicate_rows == 4
    assert report.invalid_rows == 0
    assert len(report.issues) == 1
    issue = report.issues[0]
    assert issue.rule == RULE_DUPLICATE
    assert issue.example_rows == (1, 2, 3, 4)


def test_missing_columns_are_named(records: pd.DataFrame) -> None:
    with pytest.raises(DataQualityError, match="Missing required columns: amount") as excinfo:
        validate(records.drop(columns="amount"))
    assert excinfo.value.report is not None
    assert excinfo.value.report.missing_columns == ("amount",)
    assert "missing columns: amount" in excinfo.value.report.format()


def test_empty_batch_is_rejected(records: pd.DataFrame) -> None:
    report = _rejection(records.iloc[0:0])
    assert report.total_rows == 0
    assert "batch is empty" in report.format()


def test_examples_are_capped(records: pd.DataFrame) -> None:
    batch = pd.concat([records] * 5, ignore_index=True)
    batch["record_id"] = [str(index) for index in range(len(batch))]
    batch["date"] = "bad"

    report = _rejection(batch, max_examples=3)

    assert len(report.issues) == 1
    issue = report.issues[0]
    assert issue.count == 10
    assert issue.example_rows == (1, 2, 3)
    assert issue.describe().endswith("e.g. rows 1, 2, 3, ...")


def test_report_and_message_never_echo_values(records: pd.DataFrame) -> None:
    secret = "CONFIDENTIAL-42"
    records["date"] = [secret, "2025-02-01"]
    records["record_id"] = [secret, secret]

    with pytest.raises(DataQualityError) as excinfo:
        validate(records)

    assert excinfo.value.report is not None
    rendered = f"{excinfo.value}\n{excinfo.value.report.format()}"
    assert secret not in rendered
    assert "date: missing or unparseable date" in rendered


def test_report_is_valid_only_for_clean_non_empty_batches() -> None:
    assert ValidationReport(total_rows=2).is_valid
    assert not ValidationReport(total_rows=0).is_valid
    assert not ValidationReport(total_rows=2, duplicate_rows=2).is_valid


def test_data_quality_error_is_a_value_error() -> None:
    assert issubclass(DataQualityError, ValueError)
