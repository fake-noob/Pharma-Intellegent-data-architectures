"""Look at the raw text of 07_iot_streaming_data.csv before staging it.

Answers the questions the staging spec left open:

* do the Y/N flags, timestamps and SSCC18 parse with the staging helpers?
* what values do AlertSeverity / ReadingQuality / AssetType actually take?
* is (DeviceID, EventSequenceNumber) unique, so it can be the natural grain?
* is a reading always on a shipment XOR in a warehouse?

Everything is read as text, exactly as the COPY into the raw table would see it.

    python scripts/peek_iot.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

CSV = Path(sys.argv[1] if len(sys.argv) > 1 else "dataset/07_iot_streaming_data.csv")

# The regexes staging.try_ts / try_flag / try_bigint / try_num apply.
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:?\d{2}?)$")
INT_RE = re.compile(r"^[+-]?[0-9]+$")
NUM_RE = re.compile(r"^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)$")
FLAGS = ["DoorOpenFlag", "TemperatureBreachFlag", "HumidityBreachFlag",
         "ThresholdBreachFlag", "LateArrivalFlag"]
CODES = ["DeviceType", "AssetType", "AlertSeverity", "ReadingQuality", "SourceStream"]


def rule(title: str) -> None:
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")


def verdict(ok: bool) -> str:
    return "OK" if ok else "*** PROBLEM ***"


def main() -> None:
    if not CSV.is_file():
        sys.exit(f"{CSV} not found - run this from the project root")

    # keep_default_na=False: a blank stays "", never NaN, so we see the real text.
    df = pd.read_csv(CSV, dtype=str, keep_default_na=False)
    print(f"{CSV}: {len(df):,} rows x {len(df.columns)} columns")

    rule("1. Flag columns - staging.try_flag accepts only 'Y' and 'N'")
    for col in FLAGS:
        vals = sorted(df[col].unique())
        ok = set(vals) <= {"Y", "N", ""}
        print(f"  {col:<26} {verdict(ok):<16} values={vals[:6]}")

    rule("2. Timestamps - staging.try_ts needs an explicit timezone")
    for col in ["EventTimestampUTC", "IngestionTimestampUTC"]:
        sample = df[col].iloc[0]
        bad = (~df[col].str.match(TS_RE)).sum()
        print(f"  {col:<26} {verdict(bad == 0):<16} sample={sample!r} unparseable={bad:,}")

    rule("3. Numeric columns - scientific notation would fail to parse")
    checks = [("SSCC18", INT_RE), ("EventSequenceNumber", INT_RE),
              ("SignalStrengthDbm", INT_RE), ("DataLatencySeconds", INT_RE),
              ("StorageMinTempC", INT_RE), ("StorageMaxTempC", INT_RE),
              ("MaxHumidityPct", INT_RE), ("TemperatureC", NUM_RE),
              ("RelativeHumidityPct", NUM_RE), ("Latitude", NUM_RE),
              ("Longitude", NUM_RE), ("ShockG", NUM_RE), ("BatteryLevelPct", NUM_RE)]
    for col, pat in checks:
        nonblank = df[col][df[col] != ""]
        bad = (~nonblank.str.match(pat)).sum()
        sample = nonblank.iloc[0] if len(nonblank) else ""
        print(f"  {col:<26} {verdict(bad == 0):<16} sample={sample!r} unparseable={bad:,}")

    rule("4. Decimal places - does dec(9,6) / dec(5,2) / dec(8,3) keep the value?")
    for col, scale in [("Latitude", 6), ("Longitude", 6), ("TemperatureC", 2),
                       ("RelativeHumidityPct", 2), ("ShockG", 3), ("BatteryLevelPct", 2)]:
        dp = df[col][df[col] != ""].str.split(".").str[1].fillna("").str.len().max()
        print(f"  {col:<26} {verdict(dp <= scale):<16} max_decimals={dp} declared_scale={scale}")

    rule("5. Code columns - what the AlertSeverity / quality rules would compare to")
    for col in CODES:
        counts = df[col].value_counts()
        print(f"  {col}:")
        for val, n in counts.items():
            print(f"      {val!r:<22} {n:>9,}  ({n / len(df):.1%})")

    rule("6. Candidate natural grain")
    for cols in [["SensorReadingID"], ["DeviceID", "EventSequenceNumber"],
                 ["DeviceID", "EventTimestampUTC"]]:
        dup = df.duplicated(subset=cols).sum()
        print(f"  {' + '.join(cols):<40} {verdict(dup == 0):<16} duplicates={dup:,}")

    rule("7. Shipment XOR warehouse - the 'no_asset_reference' reject rule")
    has_ship = df["ShipmentID"] != ""
    has_wh = df["WarehouseID"] != ""
    print(f"  on a shipment only       {( has_ship & ~has_wh).sum():>9,}")
    print(f"  in a warehouse only      {(~has_ship &  has_wh).sum():>9,}")
    print(f"  both  (warns)            {( has_ship &  has_wh).sum():>9,}")
    print(f"  neither (REJECTED)       {(~has_ship & ~has_wh).sum():>9,}")
    print(f"\n  AssetType vs where the reading sits:")
    print(df.assign(placed=lambda d: d["ShipmentID"].where(has_ship, "")
                    .mask(has_ship, "shipment").mask(has_wh, "warehouse"))
            .groupby(["AssetType", "placed"]).size().to_string())

    rule("8. LateArrivalFlag vs DataLatencySeconds - is there a clean threshold?")
    lat = pd.to_numeric(df["DataLatencySeconds"], errors="coerce")
    for val in sorted(df["LateArrivalFlag"].unique()):
        s = lat[df["LateArrivalFlag"] == val]
        if len(s):
            print(f"  LateArrivalFlag={val!r:<5} n={len(s):>8,}  "
                  f"min={s.min():>6.0f}  max={s.max():>6.0f}  median={s.median():>6.0f}")

    rule("9. Would the breach warn-rules fire? (source flag vs the limits)")
    t = pd.to_numeric(df["TemperatureC"], errors="coerce")
    tmin = pd.to_numeric(df["StorageMinTempC"], errors="coerce")
    tmax = pd.to_numeric(df["StorageMaxTempC"], errors="coerce")
    h = pd.to_numeric(df["RelativeHumidityPct"], errors="coerce")
    hmax = pd.to_numeric(df["MaxHumidityPct"], errors="coerce")
    temp_mismatch = ((df["TemperatureBreachFlag"] == "Y") != ((t < tmin) | (t > tmax))).sum()
    hum_mismatch = ((df["HumidityBreachFlag"] == "Y") != (h > hmax)).sum()
    thr_mismatch = ((df["ThresholdBreachFlag"] == "Y") !=
                    ((df["TemperatureBreachFlag"] == "Y") |
                     (df["HumidityBreachFlag"] == "Y"))).sum()
    for name, n in [("temp_breach_flag_mismatch", temp_mismatch),
                    ("humidity_breach_flag_mismatch", hum_mismatch),
                    ("threshold_breach_flag_mismatch", thr_mismatch)]:
        print(f"  {name:<34} would warn on {n:>8,} rows ({n / len(df):.2%})")
    print("\n  (warnings load the row - only rejects stop the batch)")


if __name__ == "__main__":
    main()