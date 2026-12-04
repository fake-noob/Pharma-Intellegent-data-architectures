"""Confirm the exact domain of the columns I'm about to type as flags."""
import pandas as pd
from pathlib import Path

D = Path("/opt/airflow/project/dataset")
checks = {
    "02_manufacturing_data.csv": ["DeviationFlag", "DeviationCategory", "DelayReason"],
    "03_manufacturer_delivery_data.csv": [
        "TemperatureMonitoringRequiredFlag", "TemperatureExcursionFlag",
        "ProofOfDeliveryFlag", "DeliveryExceptionReason", "EPCISEventType"],
    "04_warehouse_data.csv": ["SourceSystem"],
}
for f, cols in checks.items():
    df = pd.read_csv(D / f, usecols=cols)
    print("=" * 70)
    print(f)
    for c in cols:
        n = df[c].nunique(dropna=True)
        miss = df[c].isna().sum()
        vals = sorted(map(str, df[c].dropna().unique()))
        print(f"  {c:<36} n={n:<4} missing={miss:<7} {vals if n <= 10 else vals[:10] + ['...']}")