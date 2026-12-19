"""EET mart layer: typed Postgres staging -> DuckDB star schemas (Phase 3).

Mirrors ``pipeline.mart_ier`` and reuses the same helpers, so all three phases
share one extraction path, one SCD Type 2 implementation and one junk-dimension
builder. Only the sources, dimensions and facts differ.

Each run:

1. Exports pending validated IoT batches into a DuckDB temp table.
2. Extends Dim_Date to cover every new event and ingestion date.
3. Applies SCD Type 2 to Dim_Device.
4. Adds newly observed combinations to Dim_SensorContext.
5. Inserts FactSensorReading, resolving the warehouse and zone as of the
   reading's own date. Reading IDs already present are skipped (idempotent).
6. **Rebuilds** FactLotTrace from the facts already in the warehouse. This one
   is rebuilt rather than appended to because an accumulating snapshot's
   milestones keep moving: a lot delivered in March acquires its first sale
   date in May, and the row that describes it has to change.
7. Rebuilds the EET serving views and aggregate tables.

Steps 2-7 run in one DuckDB transaction, so a failed load leaves the mart
unchanged.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import duckdb

from .config import SQL_DIR, settings
from .db import duck_connect, pg_connect, run_sql_file
from .mart import (_date_key, _duck_type, _natural_key, _stage, add_junk_members, apply_scd2,
                   extend_dim_date, extract_to_duck, pending_batches)
from .mart_ier import ensure_ier_schema
from .validate import IOT_READING_SPEC

log = logging.getLogger(__name__)

# A logger's type, asset class and MQTT topic move together, so they describe
# the device rather than the reading.
DEVICE_ATTRS = {"DeviceType": "device_type", "AssetType": "asset_type",
                "SourceStream": "source_stream"}

# The sensor feed is a second, independent source of storage-zone master data.
# Phase 2 built Dim_StorageZone from the warehouse snapshot feed, which only
# ever names a zone that held stock: the cold rooms of WH001-WH005 are
# monitored but never stocked, so ten of the twenty-four monitored zones were
# missing and their readings fell to the unknown member. The condition label is
# derived from the limits the reading carries, which reproduces the snapshot
# feed's own wording exactly ('2-8 C', '15-25 C'), so a zone already in the
# dimension keeps its row hash and no spurious version is created.
# Key order must match Phase 2's STORAGE_ZONE_ATTRS, because the SCD Type 2
# row hash is built from the attribute values in dictionary order.
ZONE_CONDITION = ("CAST(storage_min_temp_c AS VARCHAR) || '-' || "
                  "CAST(storage_max_temp_c AS VARCHAR) || ' C'")
STORAGE_ZONE_ATTRS_FROM_SENSOR = {"WarehouseID": "warehouse_id",
                                  "StorageCondition": ZONE_CONDITION}

# Only what varies reading to reading belongs in the junk dimension.
SENSOR_CONTEXT_COLS = {
    "AlertSeverity": "alert_severity", "ReadingQuality": "reading_quality",
    "DoorOpenFlag": "door_open_flag",
    "TemperatureBreachFlag": "temperature_breach_flag",
    "HumidityBreachFlag": "humidity_breach_flag",
    "ThresholdBreachFlag": "threshold_breach_flag",
    "LateArrivalFlag": "late_arrival_flag",
}

# Signed distance outside the product's own limits; 0 while the reading is inside.
TEMP_EXCURSION = """
    CASE WHEN r.temperature_c > r.storage_max_temp_c THEN r.temperature_c - r.storage_max_temp_c
         WHEN r.temperature_c < r.storage_min_temp_c THEN r.temperature_c - r.storage_min_temp_c
         ELSE 0 END"""
HUMIDITY_EXCURSION = """
    CASE WHEN r.relative_humidity_pct > r.max_humidity_pct
         THEN r.relative_humidity_pct - r.max_humidity_pct ELSE 0 END"""


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------
def insert_fact_sensor_reading(duck: duckdb.DuckDBPyConnection) -> int:
    ctx_nk = _natural_key(list(SENSOR_CONTEXT_COLS.values()), "r")
    return duck.execute(f"""
        INSERT INTO fact_sensor_reading
        SELECT nextval('seq_sensor_fact_key'),
               {_date_key('r.event_date')},
               {_date_key('CAST(r.ingestion_timestamp_utc AS DATE)')},
               coalesce(dv.DeviceKey, 0),
               coalesce(wh.WarehouseKey, 0),
               coalesce(z.StorageZoneKey, 0),
               coalesce(c.SensorContextKey, 0),
               r.sensor_reading_id, r.shipment_id, r.sscc18,
               r.event_timestamp_utc, hour(r.event_timestamp_utc), r.event_sequence_number,
               r.temperature_c, r.relative_humidity_pct, r.latitude, r.longitude,
               r.shock_g, r.battery_level_pct, r.signal_strength_dbm, r.data_latency_seconds,
               r.storage_min_temp_c, r.storage_max_temp_c, r.max_humidity_pct,
               {TEMP_EXCURSION}, {HUMIDITY_EXCURSION},
               CASE WHEN r.threshold_breach_flag THEN 1 ELSE 0 END,
               CASE WHEN r.reading_quality = 'Suspect' THEN 1 ELSE 0 END,
               r.batch_id, now()
        FROM new_iot_reading r
        LEFT JOIN dim_device dv
               ON dv.DeviceID = r.device_id AND dv.DeviceKey <> 0
              AND r.event_date BETWEEN dv.EffectiveFrom AND dv.EffectiveTo
        LEFT JOIN dim_warehouse wh
               ON wh.WarehouseID = r.warehouse_id AND wh.WarehouseKey <> 0
              AND r.event_date BETWEEN wh.EffectiveFrom AND wh.EffectiveTo
        LEFT JOIN dim_storage_zone z
               ON z.StorageZoneID = r.storage_zone_id AND z.StorageZoneKey <> 0
              AND r.event_date BETWEEN z.EffectiveFrom AND z.EffectiveTo
        LEFT JOIN dim_sensor_context c ON c.ContextNaturalKey = {ctx_nk}
        WHERE NOT EXISTS (SELECT 1 FROM fact_sensor_reading f
                          WHERE f.SensorReadingID = r.sensor_reading_id)
        ORDER BY r.event_timestamp_utc, r.sensor_reading_id
    """).fetchone()[0]


def load_lot_sales(duck: duckdb.DuckDBPyConnection) -> int:
    """Summarise the pharmacy end of the chain, one row per warehouse lot.

    ``fact_sales`` carries no WarehouseLotID -- Phase 1 had no need of it and
    backfilling it would mean reloading half a million rows -- so the sale
    milestones come straight from typed staging. The aggregate is one row per
    lot, so what crosses into DuckDB stays small whatever the sales volume.
    """
    settings.work_dir.mkdir(parents=True, exist_ok=True)
    path: Path = settings.work_dir / "lot_sales.csv"
    query = """
        SELECT warehouse_lot_id,
               min(sales_date)           AS first_sale_date,
               max(sales_date)           AS last_sale_date,
               sum(quantity_sold_packs)  AS sold_quantity_packs,
               count(*)                  AS sale_lines
        FROM staging.stg_sales
        WHERE warehouse_lot_id IS NOT NULL
        GROUP BY warehouse_lot_id"""
    with pg_connect() as pg, pg.cursor() as cur, path.open("wb") as f:
        with cur.copy(f"COPY ({query}) TO STDOUT WITH (FORMAT csv, HEADER)") as copy:
            for block in copy:
                f.write(block)
    duck.execute("""
        CREATE OR REPLACE TEMP TABLE lot_sales AS
        SELECT CAST(warehouse_lot_id AS VARCHAR)     AS WarehouseLotID,
               CAST(first_sale_date AS DATE)         AS FirstSaleDate,
               CAST(last_sale_date AS DATE)          AS LastSaleDate,
               CAST(sold_quantity_packs AS INTEGER)  AS SoldQuantityPacks,
               CAST(sale_lines AS INTEGER)           AS SaleLines
        FROM read_csv(?, header = true, all_varchar = true, quote = '"', escape = '"')
    """, [str(path)])
    n = duck.execute("SELECT count(*) FROM lot_sales").fetchone()[0]
    path.unlink(missing_ok=True)
    log.info("lot_sales: %s lots with at least one sale", n)
    return n


def rebuild_fact_lot_trace(duck: duckdb.DuckDBPyConnection) -> int:
    """Rebuild the accumulating snapshot from the facts already in the mart.

    The lot is the unit that physically travels, so it is the grain: a
    production batch becomes a pallet on a shipment line, which becomes a
    warehouse lot, which is sold down over weeks. Every leg of that journey is
    already a fact in this warehouse, which is what makes a consolidated fact
    table the right shape here rather than another trip to staging.

    Cold-chain readings are rolled up to zone-day first. Joining 210,000
    warehouse readings to every lot's dwell window directly is a range join
    over a large table; against a zone-day aggregate (six warehouses x a few
    zones x about 1,100 days) it is trivial.
    """
    duck.execute("DELETE FROM fact_lot_trace")
    return duck.execute(f"""
        INSERT INTO fact_lot_trace
        WITH lot AS (
            SELECT LotKey, WarehouseLotID, ProductionBatchID, MedicineID, BatchExpiryDate,
                   InboundShipmentID, InboundShipmentLineNumber
            FROM dim_lot WHERE IsCurrent AND LotKey <> 0
        ), prod AS (
            SELECT f.ProductionBatchID, f.ManufacturingOrderID, f.MedicineKey, f.PlantKey,
                   f.ReleasedQuantityPacks,
                   f.OrderDateKey, f.ActualCompletionDateKey AS CompletionDateKey,
                   f.BatchReleaseDateKey, f.ExpiryDateKey,
                   od.FullDate AS OrderDate, cd.FullDate AS CompletionDate,
                   rd.FullDate AS ReleaseDate, xd.FullDate AS ExpiryDate
            FROM fact_production_batch f
            LEFT JOIN dim_date od ON od.DateKey = f.OrderDateKey
            LEFT JOIN dim_date cd ON cd.DateKey = f.ActualCompletionDateKey
            LEFT JOIN dim_date rd ON rd.DateKey = f.BatchReleaseDateKey
            LEFT JOIN dim_date xd ON xd.DateKey = f.ExpiryDateKey
        ), deliv AS (
            SELECT f.ShipmentID, f.ShipmentLineNumber, f.SSCC18, f.CarrierKey,
                   f.WarehouseKey, f.ShippedQuantityPacks, f.ReceivedQuantityPacks,
                   f.DamagedQuantityPacks, f.DispatchDateKey,
                   f.ActualDeliveryDateKey AS DeliveryDateKey,
                   dd.FullDate AS DispatchDate, ad.FullDate AS DeliveryDate
            FROM fact_inbound_delivery f
            LEFT JOIN dim_date dd ON dd.DateKey = f.DispatchDateKey
            LEFT JOIN dim_date ad ON ad.DateKey = f.ActualDeliveryDateKey
        ), snap AS (
            SELECT f.LotKey,
                   min(CASE WHEN f.PutawayQuantityPacks > 0 THEN f.SnapshotDateKey END)
                       AS PutawayDateKey,
                   min(CASE WHEN f.PutawayQuantityPacks > 0 THEN d.FullDate END) AS PutawayDate,
                   max(f.SnapshotDateKey) AS LastSnapshotDateKey,
                   sum(f.ExpiredQuantityPacks) AS ExpiredQuantityPacks,
                   arg_max(f.ClosingQuantityPacks, f.SnapshotDateKey) AS ClosingQuantityPacks,
                   arg_max(f.WarehouseKey, f.SnapshotDateKey) AS WarehouseKey,
                   arg_max(f.StorageZoneKey, f.SnapshotDateKey) AS StorageZoneKey
            FROM fact_inventory_snapshot f
            JOIN dim_date d ON d.DateKey = f.SnapshotDateKey
            GROUP BY f.LotKey
        ), transit AS (
            SELECT ShipmentID, count(*) AS Readings, sum(BreachReadings) AS Breaches,
                   max(TemperatureC) AS MaxTempC
            FROM fact_sensor_reading WHERE ShipmentID IS NOT NULL GROUP BY ShipmentID
        ), zone_day AS (
            SELECT WarehouseKey, StorageZoneKey, EventDateKey,
                   count(*) AS Readings, sum(BreachReadings) AS Breaches,
                   max(TemperatureC) AS MaxTempC
            FROM fact_sensor_reading WHERE ShipmentID IS NULL
            GROUP BY WarehouseKey, StorageZoneKey, EventDateKey
        ), storage AS (
            SELECT s.LotKey, sum(z.Readings) AS Readings, sum(z.Breaches) AS Breaches,
                   max(z.MaxTempC) AS MaxTempC
            FROM snap s
            JOIN zone_day z
              ON z.WarehouseKey = s.WarehouseKey AND z.StorageZoneKey = s.StorageZoneKey
             AND z.EventDateKey BETWEEN s.PutawayDateKey AND s.LastSnapshotDateKey
            GROUP BY s.LotKey
        )
        SELECT nextval('seq_lot_trace_fact_key'),
               p.OrderDateKey, p.CompletionDateKey, p.BatchReleaseDateKey,
               v.DispatchDateKey, v.DeliveryDateKey, s.PutawayDateKey,
               CASE WHEN sl.FirstSaleDate IS NULL THEN NULL
                    ELSE {_date_key('sl.FirstSaleDate')} END,
               CASE WHEN sl.LastSaleDate IS NULL THEN NULL
                    ELSE {_date_key('sl.LastSaleDate')} END,
               p.ExpiryDateKey,
               coalesce(p.MedicineKey, 0), coalesce(p.PlantKey, 0),
               coalesce(s.WarehouseKey, v.WarehouseKey, 0), coalesce(v.CarrierKey, 0), l.LotKey,
               l.WarehouseLotID, l.ProductionBatchID, p.ManufacturingOrderID,
               l.InboundShipmentID, l.InboundShipmentLineNumber, v.SSCC18,
               p.ReleasedQuantityPacks, v.ShippedQuantityPacks, v.ReceivedQuantityPacks,
               v.DamagedQuantityPacks, sl.SoldQuantityPacks, s.ExpiredQuantityPacks,
               s.ClosingQuantityPacks, sl.SaleLines,
               CAST(p.ReleaseDate   - p.CompletionDate AS INTEGER),
               CAST(v.DispatchDate  - p.ReleaseDate    AS INTEGER),
               CAST(v.DeliveryDate  - v.DispatchDate   AS INTEGER),
               CAST(s.PutawayDate   - v.DeliveryDate   AS INTEGER),
               CAST(sl.FirstSaleDate - s.PutawayDate   AS INTEGER),
               CAST(sl.FirstSaleDate - p.OrderDate     AS INTEGER),
               CAST(p.ExpiryDate    - sl.FirstSaleDate AS INTEGER),
               -- clamped so an unusual chain cannot overflow DECIMAL(5,2)
               CASE WHEN p.ExpiryDate > p.ReleaseDate AND sl.FirstSaleDate IS NOT NULL
                    THEN round(least(greatest(100.0 *
                         (sl.FirstSaleDate - p.ReleaseDate) /
                         (p.ExpiryDate - p.ReleaseDate), -999), 999), 2) END,
               coalesce(t.Readings, 0), coalesce(t.Breaches, 0), t.MaxTempC,
               coalesce(st.Readings, 0), coalesce(st.Breaches, 0), st.MaxTempC,
               coalesce(t.Breaches, 0) = 0 AND coalesce(st.Breaches, 0) = 0,
               (CASE WHEN p.OrderDateKey        IS NULL THEN 0 ELSE 1 END
              + CASE WHEN p.CompletionDateKey   IS NULL THEN 0 ELSE 1 END
              + CASE WHEN p.BatchReleaseDateKey IS NULL THEN 0 ELSE 1 END
              + CASE WHEN v.DispatchDateKey     IS NULL THEN 0 ELSE 1 END
              + CASE WHEN v.DeliveryDateKey     IS NULL THEN 0 ELSE 1 END
              + CASE WHEN s.PutawayDateKey      IS NULL THEN 0 ELSE 1 END
              + CASE WHEN sl.FirstSaleDate      IS NULL THEN 0 ELSE 1 END
              + CASE WHEN sl.LastSaleDate       IS NULL THEN 0 ELSE 1 END
              + CASE WHEN p.ExpiryDateKey       IS NULL THEN 0 ELSE 1 END),
               now()
        FROM lot l
        LEFT JOIN prod p  ON p.ProductionBatchID = l.ProductionBatchID
        LEFT JOIN deliv v ON v.ShipmentID = l.InboundShipmentID
                         AND v.ShipmentLineNumber = l.InboundShipmentLineNumber
        LEFT JOIN snap s  ON s.LotKey = l.LotKey
        LEFT JOIN lot_sales sl ON sl.WarehouseLotID = l.WarehouseLotID
        LEFT JOIN transit t ON t.ShipmentID = l.InboundShipmentID
        LEFT JOIN storage st ON st.LotKey = l.LotKey
        ORDER BY l.WarehouseLotID
    """).fetchone()[0]


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def ensure_eet_schema(duck: duckdb.DuckDBPyConnection) -> None:
    """Phase 1 and Phase 2 objects first (their dimensions are conformed), then EET."""
    ensure_ier_schema(duck)
    run_sql_file(duck, SQL_DIR / "mart_eet_ddl.sql")


def run_eet_mart_load() -> dict:
    t0 = time.perf_counter()
    timings: dict[str, float] = {}
    summary: dict = {"batches": {}, "dimensions": [], "facts": {}, "stage_seconds": timings}
    with duck_connect() as duck:
        ensure_eet_schema(duck)
        pending = pending_batches(duck, IOT_READING_SPEC)
        summary["batches"] = {"iot": pending}
        if not pending:
            log.info("eet mart: no new validated IoT batches; rebuilding the trace anyway")

        if pending:
            with _stage(timings, "extract_iot"):
                extract_to_duck(duck, IOT_READING_SPEC, pending, "new_iot_reading")
        else:
            cols = ", ".join(
                ["CAST(NULL AS BIGINT) AS batch_id", "CAST(NULL AS BIGINT) AS source_row_num"]
                + [f"CAST(NULL AS {_duck_type(c.type)}) AS {c.sql}"
                   for c in IOT_READING_SPEC.columns])
            duck.execute(f"CREATE OR REPLACE TEMP TABLE new_iot_reading AS SELECT {cols} LIMIT 0")
        # SCD Type 2 and the dimension lookups work on calendar days, not instants.
        duck.execute("ALTER TABLE new_iot_reading ADD COLUMN event_date DATE")
        duck.execute("UPDATE new_iot_reading SET event_date = CAST(event_timestamp_utc AS DATE)")

        with _stage(timings, "lot_sales"):
            summary["lot_sales_rows"] = load_lot_sales(duck)

        duck.execute("BEGIN TRANSACTION")
        try:
            with _stage(timings, "dim_date"):
                extend_dim_date(duck, """
                    SELECT event_date FROM new_iot_reading UNION ALL
                    SELECT CAST(ingestion_timestamp_utc AS DATE) FROM new_iot_reading UNION ALL
                    SELECT FirstSaleDate FROM lot_sales UNION ALL
                    SELECT LastSaleDate FROM lot_sales""")

            with _stage(timings, "scd2_storage_zone"):
                # Conform the zones the sensors report before the readings look
                # them up; only warehouse readings name a zone.
                summary["dimensions"].append(apply_scd2(
                    duck, dim="dim_storage_zone", sk="StorageZoneKey",
                    seq="seq_storage_zone_key", nk="StorageZoneID",
                    nk_src="storage_zone_id", attrs=STORAGE_ZONE_ATTRS_FROM_SENSOR,
                    extra={}, obs_from="(SELECT * FROM new_iot_reading "
                                       "WHERE storage_zone_id IS NOT NULL)",
                    event_date="event_date",
                    order_by="batch_id * 100000000 + source_row_num"))

            with _stage(timings, "scd2_device"):
                summary["dimensions"].append(apply_scd2(
                    duck, dim="dim_device", sk="DeviceKey", seq="seq_device_key",
                    nk="DeviceID", nk_src="device_id", attrs=DEVICE_ATTRS, extra={},
                    obs_from="new_iot_reading", event_date="event_date",
                    order_by="batch_id * 100000000 + source_row_num"))

            with _stage(timings, "junk_dimensions"):
                summary["dimensions"].append({"dim": "dim_sensor_context", "new_members":
                    add_junk_members(duck, dim="dim_sensor_context", sk="SensorContextKey",
                                     seq="seq_sensor_context_key", cols=SENSOR_CONTEXT_COLS,
                                     source="new_iot_reading")})

            with _stage(timings, "fact_sensor_reading"):
                summary["facts"]["fact_sensor_reading"] = insert_fact_sensor_reading(duck)
            with _stage(timings, "fact_lot_trace"):
                summary["facts"]["fact_lot_trace"] = rebuild_fact_lot_trace(duck)

            for b in pending:
                duck.execute("""
                    INSERT INTO etl_batch_load
                    SELECT ?, ?, (SELECT count(*) FROM new_iot_reading WHERE batch_id = ?),
                           NULL, now()
                """, [b, IOT_READING_SPEC.source.name, b])
            with _stage(timings, "serving_layer"):
                run_sql_file(duck, SQL_DIR / "mart_eet_serving.sql")
            duck.execute("""
                UPDATE etl_batch_load SET RowsInserted = x.n
                FROM (SELECT SourceBatchID AS b, count(*) AS n
                      FROM fact_sensor_reading GROUP BY 1) x
                WHERE etl_batch_load.BatchID = x.b AND etl_batch_load.RowsInserted IS NULL
            """)
            with _stage(timings, "commit"):
                duck.execute("COMMIT")
        except Exception:
            duck.execute("ROLLBACK")
            raise

    summary["seconds"] = round(time.perf_counter() - t0, 1)
    log.info("eet mart load: %s", summary)
    return summary