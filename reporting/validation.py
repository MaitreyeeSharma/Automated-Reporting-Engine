import math
import pandas as pd

REQUIRED = ["record_id", "date", "department", "region", "amount"]


class DataQualityError(ValueError):
    pass


def validate(frame: pd.DataFrame) -> pd.DataFrame:
    missing = set(REQUIRED) - set(frame)
    if missing:
        raise DataQualityError(f"Missing required columns: {', '.join(sorted(missing))}")
    result = frame[REQUIRED].copy()
    for col in ("record_id", "department", "region"):
        result[col] = result[col].astype("string").str.strip().replace("", pd.NA)
    dates = pd.to_datetime(result["date"], errors="coerce")
    result["date"] = dates.dt.strftime("%Y-%m-%d")
    result["amount"] = pd.to_numeric(result["amount"], errors="coerce")
    invalid = result.isna().any(axis=1) | ~result["amount"].map(lambda x: math.isfinite(x))
    duplicates = result["record_id"].duplicated(keep=False)
    if invalid.any() or duplicates.any():
        raise DataQualityError(f"Rejected batch: {int(invalid.sum())} invalid rows; {int(duplicates.sum())} rows with duplicate record IDs.")
    if result.empty:
        raise DataQualityError("Rejected empty batch.")
    return result
