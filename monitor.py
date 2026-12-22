"""Read-only report operations dashboard; start after running cli.py."""
from pathlib import Path
import os
import sqlite3
import pandas as pd
import panel as pn
import plotly.express as px
from reporting.monitoring import detect_exceptions,audit_summary
pn.extension("plotly","tabulator",sizing_mode="stretch_width")
db=Path(os.environ.get("REPORTING_DB","output/warehouse.db"))
threshold=pn.widgets.FloatSlider(name="Exception threshold (%)",start=10,end=100,step=5,value=30)
refresh=pn.widgets.Button(name="Refresh warehouse",button_type="primary")
def load():
    with sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True) as c:
        s=pd.read_sql_query("SELECT substr(date,1,7) month, department,region,count(*) records,sum(amount) amount FROM fact_records GROUP BY 1,2,3 ORDER BY 1,2,3",c)
        a=pd.read_sql_query("SELECT * FROM pipeline_audit ORDER BY started_at DESC",c)
    return s,a
def card(label,v,sub=""):
    return pn.pane.HTML(f'<div style="border:1px solid #d9e4e8;border-radius:12px;background:white;padding:16px"><div style="color:#586d7d">{label}</div><div style="font-size:30px;color:#173847;font-weight:700">{v}</div><div style="color:#627485;font-size:12px">{sub}</div></div>')
def plot(f):
    f.update_layout(template="plotly_white",font=dict(color="#244256"),margin=dict(l=35,r=20,t=55,b=40),height=300)
    return pn.pane.Plotly(f,height=300,config={"displayModeBar":False})
def table(d): return pn.widgets.Tabulator(d.round(2),disabled=True,show_index=False,pagination="local",page_size=10)
@pn.depends(refresh.param.clicks,threshold.param.value)
def dashboard(*_):
    try:s,a=load()
    except (sqlite3.Error,OSError):return pn.pane.Markdown("Run the sample pipeline first. Set REPORTING_DB to the generated warehouse path.")
    stats=audit_summary(a); exceptions=detect_exceptions(s,threshold.value/100); flagged=exceptions[exceptions.exception]
    rates="N/A" if stats["success_rate"] is None else f'{stats["success_rate"]:.0f}%'
    monthly=s.groupby("month",as_index=False)[["records","amount"]].sum()
    overview=pn.Column(pn.Row(card("Pipeline runs",stats["runs"]),card("Success rate",rates),card("Warehouse records",int(s.records.sum())),card("Exceptions",len(flagged),"Adjacent-month amount changes")),
        pn.Row(plot(px.line(monthly,x="month",y="amount",markers=True,title="Monthly reported amount",color_discrete_sequence=["#147D82"])),plot(px.bar(s.groupby("department",as_index=False).amount.sum(),x="department",y="amount",title="Amount by department",color_discrete_sequence=["#6476BC"]))),
        pn.pane.Markdown("### Period-over-period exceptions"),table(flagged))
    operations=pn.Column(pn.pane.Markdown("### Run audit trail"),table(a),pn.pane.Markdown("### Full segment detail"),table(exceptions))
    return pn.Tabs(("Executive report",overview),("Operations",operations))
pn.template.FastListTemplate(title="Reporting Operations",header_background="#173847",accent_base_color="#147D82",sidebar=[threshold,refresh,pn.pane.Markdown("Read-only warehouse monitor. Amounts use source units.")],main=[dashboard]).servable()
