"""Synthetic IER refresh data: production batches, inbound deliveries and the
daily warehouse snapshot.

The snapshot is the hard part and the reason this module exists. Phase 1's
sources are transaction facts, where a refresh can simply append new events.
``04_warehouse_data.csv`` is a PERIODIC SNAPSHOT: one row per warehouse lot per
calendar day, whether or not anything moved. New rows therefore cannot be
sampled independently -- each day's opening balance must equal the previous
day's closing balance for the same lot, or the warehouse's own stock-flow rule
fails on the first validation.

So the snapshot is simulated forward, day by day, from the state at the end of
history:

* lots still holding stock on the last historical snapshot date are carried in
  with their closing balance, expiry date, zone and bin capacity;
* a delivery arriving in the window creates a new lot on its delivery date,
  with ``putaway = received - damaged`` (damage never enters stock);
* on every other day a lot ships some packs and its closing balance falls;
* a lot is reported once more at zero (its stockout day) and then leaves the
  snapshot, exactly as lots do in the supplied extract.

Every parameter below was measured from the supplied extract rather than
chosen, so a refresh continues the series instead of starting a new one.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import RefreshPlan
from .common import max_suffix, read_text_csv, source_files

BATCH_FILE = "02_manufacturing_data.csv"
DELIVERY_FILE = "03_manufacturer_delivery_data.csv"
SNAPSHOT_FILE = "04_warehouse_data.csv"

# --- measured from the supplied extract (561 / 999 / 112,184 rows) -----------
BATCHES_PER_MONTH = 15.6
DELIVERY_LINES_PER_MONTH = 27.0
LINE_COUNT_WEIGHTS = {1: 0.89, 2: 0.10, 3: 0.01}   # mean 1.11 lines per shipment
DAILY_MOVE_PROB = 0.983                            # share of lot-days with a pick
AVG_DAILY_SHIP = 76.9                              # packs, when the lot moves
SD_DAILY_SHIP = 77.4
NEAR_EXPIRY_DAYS = 180                             # NearExpiryFlag = Y for 1..180 days
STOCKOUT_GRACE_DAYS = 1                            # days a depleted lot stays on the snapshot

INT_LIKE = ("QuantityPacks", "Packs", "Days", "Miles", "Hours", "Number")


def _pad_width(values: pd.Series) -> int:
    return len(values.iloc[0].rsplit("-", 1)[-1])


def _mint(prefix: str, width: int, n: int, start: int) -> list[str]:
    return [f"{prefix}-{i:0{width}d}" for i in range(start, start + n)]


def _load(base: str, number: int) -> pd.DataFrame:
    frames = [read_text_csv(p) for p in source_files(base, before=number)]
    return pd.concat(frames, ignore_index=True)


def _days(start: pd.Timestamp, end: pd.Timestamp) -> pd.DatetimeIndex:
    return pd.date_range(start, end, freq="D")


# ---------------------------------------------------------------- batches
def generate_batches(plan: RefreshPlan, rng: np.random.Generator, hist: pd.DataFrame,
                     columns: list[str], shelf_days: np.ndarray) -> pd.DataFrame:
    """Bootstrap whole historical batches, re-key them and re-date them inside the window.

    Date offsets within a batch (order -> start -> completion -> sample -> release) are
    preserved exactly, so every ordering rule still holds. The expiry date is the one
    exception: it is drawn from ``shelf_days``, the observed remaining shelf life of real
    lots on the day they first appear in the warehouse. Preserving each template's own
    expiry offset instead would give every new lot two to three years of cover, and the
    refresh would contain no near-expiry stock at all -- which is not what the source
    looks like, and would leave the expiry dashboard empty.
    """
    start, end = pd.Timestamp(plan.sales_start), pd.Timestamp(plan.sales_end)
    months = (end - start).days / 30.44
    n = max(1, round(BATCHES_PER_MONTH * months))

    template = hist.sample(n, replace=True, random_state=int(rng.integers(1 << 31))).reset_index(drop=True)
    order_prefix, order_width = "MFG-ORD", _pad_width(hist.ManufacturingOrderID)
    batch_prefix, batch_width = "MFG-BAT", _pad_width(hist.ProductionBatchID)
    if hist.ProductionBatchID.iloc[0].rsplit("-", 1)[0] != batch_prefix:
        batch_prefix = hist.ProductionBatchID.iloc[0].rsplit("-", 1)[0]
    if hist.ManufacturingOrderID.iloc[0].rsplit("-", 1)[0] != order_prefix:
        order_prefix = hist.ManufacturingOrderID.iloc[0].rsplit("-", 1)[0]

    out = template.copy()
    out["ManufacturingOrderID"] = _mint(order_prefix, order_width, n,
                                        max_suffix(hist.ManufacturingOrderID) + 1)
    out["ProductionBatchID"] = _mint(batch_prefix, batch_width, n,
                                     max_suffix(hist.ProductionBatchID) + 1)

    base_order = pd.to_datetime(template.OrderDate)
    new_order = start + pd.to_timedelta(rng.integers(0, (end - start).days + 1, n), unit="D")
    shift = new_order - base_order
    for col in ("OrderDate", "PlannedStartDate", "PlannedCompletionDate", "ActualStartDate",
                "ActualCompletionDate", "QualitySampleDate", "BatchReleaseDate"):
        out[col] = (pd.to_datetime(template[col]) + shift).dt.strftime("%Y-%m-%d")
    # Remaining shelf life at receipt, bootstrapped from real lots. +2 days covers the
    # dispatch-to-delivery gap, so the lot's first snapshot carries the drawn value.
    drawn = rng.choice(shelf_days, size=n, replace=True)
    out["ExpiryDate"] = ((pd.to_datetime(out.BatchReleaseDate)
                          + pd.to_timedelta(drawn + 2, unit="D")).dt.strftime("%Y-%m-%d"))
    if "RecordCreatedTimestampUTC" in out and out.RecordCreatedTimestampUTC.iloc[0]:
        out["RecordCreatedTimestampUTC"] = (
            pd.to_datetime(template.RecordCreatedTimestampUTC, format="mixed", utc=True) + shift
        ).dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return out[columns]


# -------------------------------------------------------------- deliveries
def generate_deliveries(plan: RefreshPlan, rng: np.random.Generator, hist: pd.DataFrame,
                        batches: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """One shipment per released batch, dispatched after its release date.

    Quantities keep the source's identity: shipped = received + short + damaged.
    """
    released = batches[batches.BatchStatus == "Released"].reset_index(drop=True)
    if released.empty:
        released = batches.reset_index(drop=True)

    ship_prefix = hist.ShipmentID.iloc[0].rsplit("-", 1)[0]
    ship_width = _pad_width(hist.ShipmentID)
    next_ship = max_suffix(hist.ShipmentID) + 1
    next_sscc = int(hist.SSCC18.astype("int64").max()) + 1

    rows = []
    for i, batch in released.iterrows():
        template = hist.sample(1, random_state=int(rng.integers(1 << 31))).iloc[0]
        lines = int(rng.choice(list(LINE_COUNT_WEIGHTS), p=list(LINE_COUNT_WEIGHTS.values())))
        shipment_id = _mint(ship_prefix, ship_width, 1, next_ship + i)[0]

        release = pd.Timestamp(batch.BatchReleaseDate)
        dispatch = release + pd.Timedelta(days=int(rng.integers(0, 4)))
        transit_days = max(1, round(int(template.TransitHours) / 24))
        promised = dispatch + pd.Timedelta(days=transit_days + 1)
        actual = dispatch + pd.Timedelta(days=transit_days + int(rng.integers(-1, 2)))
        actual = max(actual, dispatch + pd.Timedelta(days=1))

        total = int(batch.ReleasedQuantityPacks)
        splits = np.full(lines, total // lines)
        splits[0] += total - splits.sum()
        for line in range(lines):
            shipped = int(splits[line])
            if shipped <= 0:
                continue
            damaged = int(rng.binomial(1, 0.033)) * int(rng.integers(1, 140))
            short = int(rng.binomial(1, 0.02)) * int(rng.integers(1, 80))
            damaged, short = min(damaged, shipped // 4), min(short, shipped // 4)
            received = shipped - damaged - short
            on_time = actual <= promised
            in_full = (damaged == 0 and short == 0)
            row = template.copy()
            row["ShipmentID"] = shipment_id
            row["ShipmentLineNumber"] = str(line + 1)
            row["SSCC18"] = str(next_sscc)
            next_sscc += 1
            row["ManufacturingOrderID"] = batch.ManufacturingOrderID
            row["ProductionBatchID"] = batch.ProductionBatchID
            row["MedicineID"] = batch.MedicineID
            row["GTIN14"] = batch.GTIN14
            row["DispatchDate"] = dispatch.strftime("%Y-%m-%d")
            row["PromisedDeliveryDate"] = promised.strftime("%Y-%m-%d")
            row["ActualDeliveryDate"] = actual.strftime("%Y-%m-%d")
            row["ShippedQuantityPacks"] = str(shipped)
            row["ReceivedQuantityPacks"] = str(received)
            row["DamagedQuantityPacks"] = str(damaged)
            row["ShortQuantityPacks"] = str(short)
            row["OnTimeDeliveryFlag"] = "Y" if on_time else "N"
            row["InFullDeliveryFlag"] = "Y" if in_full else "N"
            row["OTIFFlag"] = "Y" if (on_time and in_full) else "N"
            unit = float(template.FreightCostPerPackUSD)
            row["FreightCostUSD"] = f"{unit * shipped:.2f}"
            rows.append(row)
    return pd.DataFrame(rows)[columns].reset_index(drop=True)


# ---------------------------------------------------------------- snapshot
def _lot_rates(hist: pd.DataFrame) -> pd.Series:
    """Mean packs shipped per day for each lot, over its last 30 recorded days.

    Lots do NOT all move at the same speed, and that is what creates expiry risk. Every
    lot arrives with 684 to 1078 days of cover, so none is ever received near expiry;
    near-expiry stock exists only because slow lots sit. Giving every lot the fleet
    average would empty a lot in about 126 days and no lot would ever age into a risk
    band, whereas the longest-lived lot in the extract survives 867 days.
    """
    h = hist[["WarehouseLotID", "SnapshotDate", "ShippedQuantityPacks"]].copy()
    h["ShippedQuantityPacks"] = h.ShippedQuantityPacks.astype(int)
    h = h.sort_values(["WarehouseLotID", "SnapshotDate"])
    tail = h.groupby("WarehouseLotID").tail(30)
    return tail.groupby("WarehouseLotID").ShippedQuantityPacks.mean()


def _lot_state_from_history(hist: pd.DataFrame) -> tuple[list[dict], np.ndarray]:
    """Lots still holding stock on the last historical snapshot date, each carrying the
    movement rate it actually had, plus the fleet's rate distribution for new lots."""
    rates = _lot_rates(hist)
    last_day = hist.SnapshotDate.max()
    open_lots = hist[(hist.SnapshotDate == last_day) & (hist.ClosingQuantityPacks.astype(int) > 0)]
    state = []
    for _, r in open_lots.iterrows():
        state.append({
            "WarehouseLotID": r.WarehouseLotID, "InboundShipmentID": r.InboundShipmentID,
            "InboundShipmentLineNumber": r.InboundShipmentLineNumber,
            "ProductionBatchID": r.ProductionBatchID, "MedicineID": r.MedicineID,
            "GTIN14": r.GTIN14, "WarehouseID": r.WarehouseID, "WarehouseGLN": r.WarehouseGLN,
            "WarehouseName": r.WarehouseName, "StorageZoneID": r.StorageZoneID,
            "StorageCondition": r.StorageCondition, "BatchExpiryDate": r.BatchExpiryDate,
            "AllocatedBinCapacityPacks": r.AllocatedBinCapacityPacks,
            "WarehouseTotalCapacityPacks": r.WarehouseTotalCapacityPacks,
            "balance": int(r.ClosingQuantityPacks), "zero_days": 0, "arrived": None,
            "rate": float(rates.get(r.WarehouseLotID, AVG_DAILY_SHIP)),
        })
    return state, rates.to_numpy(dtype=float)


def generate_snapshots(plan: RefreshPlan, rng: np.random.Generator, hist: pd.DataFrame,
                       deliveries: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    start, end = pd.Timestamp(plan.sales_start), pd.Timestamp(plan.sales_end)
    lots, rate_pool = _lot_state_from_history(hist)

    zones = (hist[["WarehouseID", "StorageZoneID", "StorageCondition",
                   "AllocatedBinCapacityPacks", "WarehouseTotalCapacityPacks",
                   "WarehouseGLN", "WarehouseName"]].drop_duplicates("StorageZoneID"))
    by_warehouse = {w: g for w, g in zones.groupby("WarehouseID")}

    lot_prefix = hist.WarehouseLotID.iloc[0].rsplit("-", 1)[0]
    lot_width = _pad_width(hist.WarehouseLotID)
    next_lot = max_suffix(hist.WarehouseLotID) + 1
    snap_prefix = hist.InventorySnapshotID.iloc[0].rsplit("-", 1)[0]
    snap_width = _pad_width(hist.InventorySnapshotID)
    next_snap = max_suffix(hist.InventorySnapshotID) + 1

    arrivals: dict[str, list] = {}
    for _, d in deliveries.iterrows():
        arrivals.setdefault(d.ActualDeliveryDate, []).append(d)

    rows = []
    for day in _days(start, end):
        iso = day.strftime("%Y-%m-%d")
        for d in arrivals.get(iso, []):
            wh = d.DestinationWarehouseID
            pool = by_warehouse.get(wh)
            if pool is None or pool.empty:
                continue
            zone = pool.sample(1, random_state=int(rng.integers(1 << 31))).iloc[0]
            received, damaged = int(d.ReceivedQuantityPacks), int(d.DamagedQuantityPacks)
            lots.append({
                "WarehouseLotID": _mint(lot_prefix, lot_width, 1, next_lot)[0],
                "InboundShipmentID": d.ShipmentID,
                "InboundShipmentLineNumber": d.ShipmentLineNumber,
                "ProductionBatchID": d.ProductionBatchID, "MedicineID": d.MedicineID,
                "GTIN14": d.GTIN14, "WarehouseID": wh, "WarehouseGLN": zone.WarehouseGLN,
                "WarehouseName": zone.WarehouseName, "StorageZoneID": zone.StorageZoneID,
                "StorageCondition": zone.StorageCondition,
                "BatchExpiryDate": None,            # filled from the batch below
                "AllocatedBinCapacityPacks": zone.AllocatedBinCapacityPacks,
                "WarehouseTotalCapacityPacks": zone.WarehouseTotalCapacityPacks,
                "balance": 0, "zero_days": 0,
                "rate": float(rng.choice(rate_pool)),
                "arrived": {"received": received, "damaged": damaged,
                            "expiry": d.get("_expiry")},
            })
            next_lot += 1

        still_open = []
        for lot in lots:
            opening = lot["balance"]
            received = putaway = damaged = 0
            if lot["arrived"] is not None:
                received = lot["arrived"]["received"]
                damaged = lot["arrived"]["damaged"]
                putaway = received - damaged
                if lot["arrived"].get("expiry"):
                    lot["BatchExpiryDate"] = lot["arrived"]["expiry"]
                lot["arrived"] = None
                shipped = 0
            else:
                moves = rng.random() < DAILY_MOVE_PROB
                rate = lot["rate"]
                draw = abs(rng.normal(rate, max(rate, 1.0) * 0.8)) if moves else 0.0
                shipped = int(min(opening, round(draw)))
            closing = opening + putaway - shipped
            expiry = pd.Timestamp(lot["BatchExpiryDate"])
            dte = max((expiry - day).days, 0)
            expired = closing if dte == 0 and closing > 0 else 0
            closing -= expired

            rows.append({
                "InventorySnapshotID": _mint(snap_prefix, snap_width, 1, next_snap)[0],
                "SnapshotDate": iso, "WarehouseLotID": lot["WarehouseLotID"],
                "InboundShipmentID": lot["InboundShipmentID"],
                "InboundShipmentLineNumber": lot["InboundShipmentLineNumber"],
                "ProductionBatchID": lot["ProductionBatchID"], "MedicineID": lot["MedicineID"],
                "GTIN14": lot["GTIN14"], "WarehouseID": lot["WarehouseID"],
                "WarehouseGLN": lot["WarehouseGLN"], "WarehouseName": lot["WarehouseName"],
                "StorageZoneID": lot["StorageZoneID"], "StorageCondition": lot["StorageCondition"],
                "BatchExpiryDate": lot["BatchExpiryDate"], "DaysToExpiry": dte,
                "InventoryStatus": ("Expired" if dte == 0 else
                                    "Depleted" if closing == 0 else
                                    "Near expiry" if dte <= NEAR_EXPIRY_DAYS else "Available"),
                "OpeningQuantityPacks": opening, "ReceivedQuantityPacks": received,
                "PutawayQuantityPacks": putaway, "QuarantineQuantityPacks": 0,
                "AvailableQuantityPacks": closing, "ReservedQuantityPacks": 0,
                "PickedQuantityPacks": shipped, "ShippedQuantityPacks": shipped,
                "TransferInQuantityPacks": 0, "TransferOutQuantityPacks": 0,
                "DamagedQuantityPacks": damaged, "ExpiredQuantityPacks": expired,
                "AdjustmentQuantityPacks": 0, "ClosingQuantityPacks": closing,
                "StockoutFlag": "Y" if closing == 0 else "N",
                "NearExpiryFlag": "Y" if 1 <= dte <= NEAR_EXPIRY_DAYS else "N",
                "FEFOComplianceFlag": "N" if rng.random() < 0.035 else "Y",
                "CycleCountPerformedFlag": "N", "CycleCountVariancePacks": 0,
                "DockToStockHours": f"{rng.uniform(5, 15):.1f}" if received else "",
                "OrderPickingAccuracyPct": f"{rng.uniform(97.5, 100):.2f}",
                "AllocatedBinCapacityPacks": lot["AllocatedBinCapacityPacks"],
                "WarehouseTotalCapacityPacks": lot["WarehouseTotalCapacityPacks"],
                "WarehouseActivityStatus": ("Receive and putaway" if received else
                                            "Expiry disposal pending" if expired else
                                            "Pick and dispatch" if shipped else "Storage monitoring"),
                "SourceSystem": "WMS_DAILY_SNAPSHOT",
            })
            next_snap += 1
            lot["balance"] = closing
            lot["zero_days"] = lot["zero_days"] + 1 if closing == 0 else 0
            if lot["zero_days"] <= STOCKOUT_GRACE_DAYS:
                still_open.append(lot)
        lots = still_open
    return pd.DataFrame(rows)[columns].astype(str)


def generate_ier(plan: RefreshPlan, rng: np.random.Generator,
                 batch_cols: list[str], delivery_cols: list[str],
                 snapshot_cols: list[str]) -> dict[str, pd.DataFrame]:
    hist_batches = _load(BATCH_FILE, plan.number)
    hist_deliveries = _load(DELIVERY_FILE, plan.number)
    hist_snapshots = _load(SNAPSHOT_FILE, plan.number)

    # The empirical distribution of remaining shelf life on a lot's first day in the
    # warehouse. Sampling this keeps the refresh's expiry risk profile the same shape as
    # the supplied extract's, without hard-coding any percentile.
    first_day = (hist_snapshots.sort_values("SnapshotDate")
                 .groupby("WarehouseLotID", as_index=False).first())
    shelf_days = first_day.DaysToExpiry.astype(int).to_numpy()

    batches = generate_batches(plan, rng, hist_batches, batch_cols, shelf_days)
    deliveries = generate_deliveries(plan, rng, hist_deliveries, batches, delivery_cols)
    # A lot inherits its expiry date from the batch it was made from.
    expiry = dict(zip(batches.ProductionBatchID, batches.ExpiryDate))
    deliveries = deliveries.copy()
    deliveries["_expiry"] = deliveries.ProductionBatchID.map(expiry)
    snapshots = generate_snapshots(plan, rng, hist_snapshots, deliveries, snapshot_cols)
    return {"batches": batches, "deliveries": deliveries[delivery_cols], "snapshots": snapshots}