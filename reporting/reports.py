from pathlib import Path
import os
import tempfile
import pandas as pd
from openpyxl.styles import Font,PatternFill,Alignment
from openpyxl.utils import get_column_letter
from .monitoring import detect_exceptions

def write_excel(summary: pd.DataFrame, destination: Path):
    """Atomically replace the report, with executive totals and exceptions."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".xlsx",dir=destination.parent,delete=False) as tmp:path=Path(tmp.name)
    try:
        with pd.ExcelWriter(path,engine="openpyxl") as writer:
            summary.to_excel(writer,sheet_name="Monthly Detail",index=False)
            summary.groupby("month",as_index=False)[["records","amount"]].sum().to_excel(writer,sheet_name="Monthly Totals",index=False)
            detect_exceptions(summary).to_excel(writer,sheet_name="Exceptions",index=False)
            for ws in writer.book.worksheets:
                ws.freeze_panes="A2";ws.auto_filter.ref=ws.dimensions
                for cell in ws[1]:
                    cell.fill=PatternFill("solid",fgColor="173847");cell.font=Font(bold=True,color="FFFFFF");cell.alignment=Alignment(vertical="center")
                for col in ws.columns:
                    length=max(len(str(cell.value or "")) for cell in col)
                    ws.column_dimensions[get_column_letter(col[0].column)].width=min(38,max(13,length+3))
        os.replace(path,destination)
    finally:path.unlink(missing_ok=True)
