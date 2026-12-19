"""Oversampling for the IoT sensor stream (Phase 3, 07_iot_streaming_data.csv).

Readings are a bootstrap over the supplied history, re-keyed and re-dated, which is
the same method the sales generator uses and for the same reason: the measurements,
breach flags and alert severities keep the exact joint distribution of the real
extract, so a refresh moves the cold-chain dashboards without inventing a physics
model for a warehouse fridge.

Two streams, matching the source:

* **Warehouse zones.** Each monitored zone keeps its own logger and reports on the
  same fixed cadence the history shows (three-hourly). Readings for a refresh are
  sampled from that zone's own history, so a cold room stays a cold room and its
  breach rate stays its own.
* **Shipments in transit.** Every shipment generated for the refresh gets a logger
  and a block of readings spread across its dispatch-to-delivery window. The block
  is copied from one historical shipment in order, so the within-journey temperature
  profile -- including an excursion and its recovery -- survives rather than
  dissolving into independent samples.

Identifiers never collide with history: reading IDs and transit device IDs continue
from the highest number already issued. A logger is assigned to exactly one shipment,
because the staging layer's natural grain is (DeviceID, EventTimestampUTC) and one
device cannot be in two places at one instant.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from . import RefreshPlan
from .common import max_suffix, read_text_csv, source_files

log = logging.getLogger(__name__)

IOT_FILE = "07_iot_streaming_data.csv"
TS_FMT = "%Y-%m-%dT%H:%M:%SZ"

# Columns re-keyed or re-dated for a refresh; everything else is carried across
# from the sampled historical reading untouched.
REKEYED = ["SensorReadingID", "DeviceID", "ShipmentID", "SSCC18", "WarehouseID",
           "StorageZoneID", "EventTimestampUTC", "IngestionTimestampUTC",
           "EventSequenceNumber"]


def _load(number: int) -> pd.DataFrame:
    frames = [read_text_csv(p) for p in source_files(IOT_FILE, before=number)]
    if not frames:
        raise FileNotFoundError(f"{IOT_FILE} not found; the initial extract is required")
    return pd.concat(frames, ignore_index=True)


def _id_minter(values: pd.Series, label: str):
    """Continue an identifier series. Falls back to a refresh-marked suffix when the
    source's IDs do not end in a dash and digits, so an unexpected format is visible
    in the data rather than silently colliding."""
    sample = values.iloc[0]
    try:
        prefix = sample.rsplit("-", 1)[0]
        width = len(sample.rsplit("-", 1)[1])
        start = max_suffix(values) + 1
        if "-" not in sample or not sample.rsplit("-", 1)[1].isdigit():
            raise ValueError
    except (ValueError, IndexError):
        log.warning("%s: unrecognised id format %r; using a refresh-marked suffix",
                    label, sample)
        prefix, width, start = f"{sample}-GEN", 8, 1

    def mint(n: int) -> list[str]:
        nonlocal start
        out = [f"{prefix}-{i:0{width}d}" for i in range(start, start + n)]
        start += n
        return out
    return mint


def _cadence_hours(hist_zone: pd.DataFrame) -> float:
    """Median gap between consecutive readings of one logger, in hours."""
    t = pd.to_datetime(hist_zone.EventTimestampUTC, format=TS_FMT, utc=True).sort_values()
    gaps = t.diff().dropna()
    if gaps.empty:
        return 3.0
    return max(float(gaps.median().total_seconds()) / 3600.0, 0.25)


def _stamp(ts: pd.Series) -> pd.Series:
    return ts.dt.strftime(TS_FMT)


def _ingested(event: pd.Series, latency_seconds: pd.Series) -> pd.Series:
    """Ingestion follows the event by the reading's own reported latency, so the
    'ingested before event' reject rule and the late-arrival warn rule both hold."""
    secs = pd.to_numeric(latency_seconds, errors="coerce").fillna(5).astype("int64")
    return _stamp(event + pd.to_timedelta(secs, unit="s"))


def generate_iot(plan: RefreshPlan, rng: np.random.Generator,
                 deliveries: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    hist = _load(plan.number)
    hist_wh = hist[hist.StorageZoneID != ""].copy()
    hist_tr = hist[hist.ShipmentID != ""].copy()
    if hist_wh.empty or hist_tr.empty:
        raise ValueError("history must contain both warehouse and in-transit readings")

    mint_reading = _id_minter(hist.SensorReadingID, "SensorReadingID")
    mint_device = _id_minter(hist_tr.DeviceID.drop_duplicates(), "DeviceID")

    window_start = pd.Timestamp(plan.sales_start, tz="UTC")
    window_end = pd.Timestamp(plan.sales_end, tz="UTC") + pd.Timedelta(days=1)

    blocks: list[pd.DataFrame] = []

    # ------------------------------------------------------------ warehouse zones
    for (zone, device), zone_hist in hist_wh.groupby(["StorageZoneID", "DeviceID"], sort=True):
        hours = _cadence_hours(zone_hist)
        stamps = pd.date_range(window_start, window_end, freq=pd.Timedelta(hours=hours),
                               inclusive="left")
        if len(stamps) == 0:
            continue
        picks = zone_hist.sample(len(stamps), replace=True,
                                 random_state=int(rng.integers(1 << 31))).reset_index(drop=True)
        seq_from = pd.to_numeric(zone_hist.EventSequenceNumber).max() + 1
        picks["SensorReadingID"] = mint_reading(len(stamps))
        picks["DeviceID"] = device
        picks["StorageZoneID"] = zone
        picks["EventTimestampUTC"] = _stamp(pd.Series(stamps))
        picks["IngestionTimestampUTC"] = _ingested(pd.Series(stamps), picks.DataLatencySeconds)
        picks["EventSequenceNumber"] = [str(seq_from + i) for i in range(len(stamps))]
        picks["ShipmentID"] = ""
        picks["SSCC18"] = ""
        blocks.append(picks)

    # ----------------------------------------------------------- shipments in transit
    # One row per shipment: a shipment's lines share a vehicle, so they share a logger.
    ships = (deliveries.sort_values(["ShipmentID", "ShipmentLineNumber"])
             .groupby("ShipmentID", as_index=False)
             .agg(SSCC18=("SSCC18", "first"), DispatchDate=("DispatchDate", "first"),
                  ActualDeliveryDate=("ActualDeliveryDate", "first")))
    hist_blocks = [b for _, b in hist_tr.groupby("ShipmentID", sort=True)]

    for _, ship in ships.iterrows():
        template = hist_blocks[int(rng.integers(len(hist_blocks)))]
        n = len(template)
        start = pd.Timestamp(ship.DispatchDate, tz="UTC") + pd.Timedelta(hours=6)
        end = pd.Timestamp(ship.ActualDeliveryDate, tz="UTC") + pd.Timedelta(hours=18)
        if end <= start:
            end = start + pd.Timedelta(hours=max(n - 1, 1))
        stamps = pd.to_datetime(np.linspace(start.value, end.value, n), utc=True)
        picks = template.reset_index(drop=True).copy()
        picks["SensorReadingID"] = mint_reading(n)
        picks["DeviceID"] = mint_device(1)[0]
        picks["ShipmentID"] = ship.ShipmentID
        picks["SSCC18"] = ship.SSCC18
        picks["WarehouseID"] = ""
        picks["StorageZoneID"] = ""
        picks["EventTimestampUTC"] = _stamp(pd.Series(stamps))
        picks["IngestionTimestampUTC"] = _ingested(pd.Series(stamps), picks.DataLatencySeconds)
        picks["EventSequenceNumber"] = [str(i + 1) for i in range(n)]
        blocks.append(picks)

    out = pd.concat(blocks, ignore_index=True)[columns]
    out = out.sort_values("EventTimestampUTC").reset_index(drop=True)

    # The staging layer rejects a duplicate reading id and a device reported in two
    # places at one instant. Catch either here rather than at validation time.
    dup_ids = int(out.SensorReadingID.duplicated().sum())
    dup_grain = int(out.duplicated(subset=["DeviceID", "EventTimestampUTC"]).sum())
    clash = int(out.SensorReadingID.isin(set(hist.SensorReadingID)).sum())
    if dup_ids or dup_grain or clash:
        raise ValueError(
            f"generated IoT readings are not unique: {dup_ids} duplicate ids, "
            f"{dup_grain} duplicate (device, timestamp), {clash} ids clashing with history")

    log.info("refresh %s IoT: %s readings (%s warehouse, %s transit over %s shipments)",
             plan.number, len(out), int((out.StorageZoneID != "").sum()),
             int((out.ShipmentID != "").sum()), len(ships))
    return out