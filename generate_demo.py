"""Generate deterministic fictional monthly reporting batches."""
import random
from pathlib import Path
import pandas as pd
def make_demo(destination=Path("output/demo.csv"),seed=42):
    rng=random.Random(seed); rows=[]
    for month in pd.period_range("2024-01","2025-12",freq="M"):
        for d in ["Operations","Technology","Research","Corporate"]:
            for region in ["India","Europe","North America"]:
                for i in range(10):
                    amount=round(rng.uniform(100,500)*(1.8 if str(month)=="2025-08" and d=="Technology" else 1),2)
                    rows.append([f"{month}-{d}-{region}-{i}",f"{month}-{i+1:02d}",d,region,amount])
    destination.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame(rows,columns=["record_id","date","department","region","amount"]).to_csv(destination,index=False)
if __name__=="__main__":make_demo()
