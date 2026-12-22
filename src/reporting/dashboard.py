"""Read-only Panel dashboard over the reporting warehouse.

Requires the ``dashboard`` extra. Serve it from the repository root with
``panel serve monitor.py`` after at least one pipeline run; set ``REPORTING_DB`` to
point at a warehouse other than ``output/warehouse.db``.
"""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Final

import pandas as pd
import panel as pn
import plotly.express as px

from .config import DEFAULT_EXCEPTION_THRESHOLD, Settings
from .monitoring import audit_summary, detect_exceptions

TITLE: Final = "Reporting Operations"
BRAND_DARK: Final = "#173847"
BRAND_ACCENT: Final = "#147D82"
BRAND_SECONDARY: Final = "#6476BC"
TEXT_COLOR: Final = "#244256"
CHART_HEIGHT: Final = 300
PAGE_SIZE: Final = 10
CARD_STYLE: Final = "border:1px solid #d9e4e8;border-radius:12px;background:white;padding:16px"
EMPTY_STATE: Final = (
    "No warehouse found yet. Run `reporting-engine run` first, or set `REPORTING_DB` "
    "to the warehouse path."
)

_SUMMARY_SQL: Final = """
SELECT substr(date, 1, 7) AS month, department, region,
       COUNT(*) AS records, SUM(amount) AS amount
FROM fact_records
GROUP BY month, department, region
ORDER BY month, department, region
"""
_AUDIT_SQL: Final = "SELECT * FROM pipeline_audit ORDER BY started_at DESC"
_SOURCES_SQL: Final = """
SELECT source_name, sha256, row_count, run_id, loaded_at
FROM source_files
ORDER BY source_file_id DESC
"""


def load_warehouse(database: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Read monthly summary, audit trail and loaded-source history (read-only)."""
    uri = f"{database.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        summary = pd.read_sql_query(_SUMMARY_SQL, connection)
        audit = pd.read_sql_query(_AUDIT_SQL, connection)
        sources = pd.read_sql_query(_SOURCES_SQL, connection)
    return summary, audit, sources


def _card(label: str, value: object, caption: str = "") -> Any:
    parts = [
        f"<div style='{CARD_STYLE}'>",
        f"<div style='color:#586d7d'>{label}</div>",
        f"<div style='font-size:30px;color:{BRAND_DARK};font-weight:700'>{value}</div>",
        f"<div style='color:#627485;font-size:12px'>{caption}</div>",
        "</div>",
    ]
    return pn.pane.HTML("".join(parts))


def _chart(figure: Any) -> Any:
    figure.update_layout(
        template="plotly_white",
        font={"color": TEXT_COLOR},
        margin={"l": 35, "r": 20, "t": 55, "b": 40},
        height=CHART_HEIGHT,
    )
    return pn.pane.Plotly(figure, height=CHART_HEIGHT, config={"displayModeBar": False})


def _table(frame: pd.DataFrame) -> Any:
    return pn.widgets.Tabulator(
        frame.round(2),
        disabled=True,
        show_index=False,
        pagination="local",
        page_size=PAGE_SIZE,
    )


def render(database: Path, threshold: float) -> Any:
    """Build the dashboard body for the given warehouse and exception threshold."""
    try:
        summary, audit, sources = load_warehouse(database)
    except (sqlite3.Error, OSError):
        return pn.pane.Markdown(EMPTY_STATE)

    stats = audit_summary(audit)
    exceptions = detect_exceptions(summary, threshold)
    flagged = exceptions[exceptions["exception"]]
    rate = stats["success_rate"]
    rate_text = "N/A" if rate is None else f"{rate:.0f}%"
    monthly = summary.groupby("month", as_index=False)[["records", "amount"]].sum()
    by_department = summary.groupby("department", as_index=False)["amount"].sum()

    trend = px.line(
        monthly,
        x="month",
        y="amount",
        markers=True,
        title="Monthly reported amount",
        color_discrete_sequence=[BRAND_ACCENT],
    )
    departments = px.bar(
        by_department,
        x="department",
        y="amount",
        title="Amount by department",
        color_discrete_sequence=[BRAND_SECONDARY],
    )
    cards = pn.Row(
        _card("Pipeline runs", stats["runs"]),
        _card("Success rate", rate_text, "Skipped (unchanged) batches excluded"),
        _card("Warehouse records", int(summary["records"].sum())),
        _card("Exceptions", len(flagged), "Adjacent-month amount changes"),
    )
    overview = pn.Column(
        cards,
        pn.Row(_chart(trend), _chart(departments)),
        pn.pane.Markdown("### Period-over-period exceptions"),
        _table(flagged),
    )
    operations = pn.Column(
        pn.pane.Markdown("### Run audit trail"),
        _table(audit),
        pn.pane.Markdown("### Loaded source files"),
        _table(sources),
        pn.pane.Markdown("### Full segment detail"),
        _table(exceptions),
    )
    return pn.Tabs(("Executive report", overview), ("Operations", operations))


def build_app(database: Path | None = None) -> Any:
    """Assemble the servable Panel template."""
    pn.extension("plotly", "tabulator", sizing_mode="stretch_width")
    warehouse = database if database is not None else Settings.from_env().database
    threshold = pn.widgets.FloatSlider(
        name="Exception threshold (%)",
        start=10,
        end=100,
        step=5,
        value=DEFAULT_EXCEPTION_THRESHOLD * 100,
    )
    refresh = pn.widgets.Button(name="Refresh warehouse", button_type="primary")

    @pn.depends(refresh.param.clicks, threshold.param.value)
    def view(*_: object) -> Any:
        threshold_pct = (
            threshold.value if threshold.value is not None else DEFAULT_EXCEPTION_THRESHOLD * 100
        )
        return render(warehouse, threshold_pct / 100)

    return pn.template.FastListTemplate(
        title=TITLE,
        header_background=BRAND_DARK,
        accent_base_color=BRAND_ACCENT,
        sidebar=[
            threshold,
            refresh,
            pn.pane.Markdown("Read-only warehouse monitor. Amounts use source units."),
        ],
        main=[view],
    )
