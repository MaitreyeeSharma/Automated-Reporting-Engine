"""Operational monitoring and robust period-over-period exception detection."""
import pandas as pd
import numpy as np

def detect_exceptions(summary: pd.DataFrame, threshold=0.30, min_base=1.0):
    """Compare adjacent calendar months for each department/region. No interpolation."""
    if threshold <= 0 or min_base <= 0:
        raise ValueError("threshold and min_base must be positive")
    cols=["month","department","region","amount","previous_amount","change_pct","exception"]
    if summary.empty: return pd.DataFrame(columns=cols)
    data=summary.copy();data["period"]=pd.PeriodIndex(data.month,freq="M")
    data=data.sort_values(["department","region","period"])
    grouping=data.groupby(["department","region"],sort=False)
    prior=grouping.amount.shift();prior_period=grouping.period.shift()
    adjacent=data.period.map(lambda x:x.ordinal)-prior_period.map(lambda x:x.ordinal if pd.notna(x) else np.nan)==1
    valid=adjacent & (prior.abs()>=min_base)
    data["previous_amount"]=prior.where(valid)
    data["change_pct"]=((data.amount-prior)/prior.abs()*100).where(valid)
    data["exception"]=data.change_pct.abs()>=100*threshold
    return data[cols]

def audit_summary(audit: pd.DataFrame):
    n=len(audit); ok=int(audit.status.eq("success").sum())
    return {"runs":n,"successful":ok,"failed":n-ok,"success_rate":100*ok/n if n else None,
            "rows_loaded":int(audit.rows_loaded.sum())}
