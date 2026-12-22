from pathlib import Path
import os
import tempfile
import pandas as pd


def write_excel(summary: pd.DataFrame, destination: Path):
    """Write to a same-directory temp file and atomically replace the report."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".xlsx", dir=destination.parent, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            summary.to_excel(writer, sheet_name="Monthly Detail", index=False)
            (summary.groupby("month", as_index=False)[["records", "amount"]].sum()
             .to_excel(writer, sheet_name="Monthly Totals", index=False))
        os.replace(path, destination)
    finally:
        path.unlink(missing_ok=True)
