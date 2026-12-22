"""Deterministic, fictional demo data: 24 months x 4 departments x 3 regions x 10 records.

Technology spend in 2025-08 is inflated by 80 % so the exception screen has something
to find. None of this is real business data.
"""

import random
from itertools import product
from pathlib import Path
from typing import Final

import pandas as pd

from .validation import REQUIRED_COLUMNS

DEMO_SEED: Final = 42
DEFAULT_DEMO_PATH: Final = Path("output/demo.csv")
DEMO_FIRST_MONTH: Final = "2024-01"
DEMO_LAST_MONTH: Final = "2025-12"
DEPARTMENTS: Final = ("Operations", "Technology", "Research", "Corporate")
REGIONS: Final = ("India", "Europe", "North America")
RECORDS_PER_SEGMENT: Final = 10
AMOUNT_LOW: Final = 100.0
AMOUNT_HIGH: Final = 500.0
SPIKE_MONTH: Final = "2025-08"
SPIKE_DEPARTMENT: Final = "Technology"
SPIKE_FACTOR: Final = 1.8


def build_demo_frame(seed: int = DEMO_SEED) -> pd.DataFrame:
    """Return the demo batch; the same seed always yields identical rows."""
    rng = random.Random(seed)
    months = pd.period_range(DEMO_FIRST_MONTH, DEMO_LAST_MONTH, freq="M")
    rows: list[tuple[str, str, str, str, float]] = []
    for month, department, region in product(months, DEPARTMENTS, REGIONS):
        spike = str(month) == SPIKE_MONTH and department == SPIKE_DEPARTMENT
        factor = SPIKE_FACTOR if spike else 1.0
        for index in range(RECORDS_PER_SEGMENT):
            amount = round(rng.uniform(AMOUNT_LOW, AMOUNT_HIGH) * factor, 2)
            record_id = f"{month}-{department}-{region}-{index}"
            day = f"{month}-{index + 1:02d}"
            rows.append((record_id, day, department, region, amount))
    return pd.DataFrame(rows, columns=REQUIRED_COLUMNS)


def write_demo(destination: Path = DEFAULT_DEMO_PATH, seed: int = DEMO_SEED) -> Path:
    """Write the whole demo batch to a single CSV file."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    build_demo_frame(seed).to_csv(destination, index=False)
    return destination


def write_monthly_demo(directory: Path, seed: int = DEMO_SEED) -> list[Path]:
    """Write one CSV per month (``demo-YYYY-MM.csv``) for directory-mode loading."""
    directory.mkdir(parents=True, exist_ok=True)
    frame = build_demo_frame(seed)
    written: list[Path] = []
    for month, batch in frame.groupby(frame["date"].str.slice(0, 7), sort=True):
        path = directory / f"demo-{month}.csv"
        batch.to_csv(path, index=False)
        written.append(path)
    return written
