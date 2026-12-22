from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from uuid import uuid4

from .ingestion import read_source
from .validation import validate
from .reports import write_excel
from .store import Warehouse


@dataclass(frozen=True)
class PipelineConfig:
    source: str
    database: Path
    report: Path
    sql_table: str | None = None


def now():
    return datetime.now(timezone.utc).isoformat()


class ReportingPipeline:
    def run(self, config: PipelineConfig):
        run_id, started = str(uuid4()), now()
        read_count = loaded = 0
        source_name = Path(config.source).name
        config.database.parent.mkdir(parents=True, exist_ok=True)
        if Path(config.source).resolve() in {config.database.resolve(), config.report.resolve()} or config.database.resolve() == config.report.resolve():
            raise ValueError("Source, warehouse and report must be distinct files.")
        with sqlite3.connect(config.database) as connection:
            warehouse = Warehouse(connection)
            try:
                raw = read_source(config.source, config.sql_table)
                read_count = len(raw)
                clean = validate(raw)
                with connection:
                    warehouse.upsert(clean)
                loaded = len(clean)
                write_excel(warehouse.summary(), config.report)
                warehouse.audit(run_id, "success", source_name, started, now(), read_count, loaded, "")
                return {"run_id": run_id, "rows_read": read_count, "rows_loaded": loaded}
            except Exception as exc:
                status = "report_failed" if loaded else "failed"
                # Record error class only; source values and secrets are not logged.
                warehouse.audit(run_id, status, source_name, started, now(), read_count, loaded, type(exc).__name__)
                raise
