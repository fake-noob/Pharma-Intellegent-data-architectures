"""IER mart layer: typed Postgres staging -> DuckDB star schemas (Phase 2).

Mirrors ``pipeline.mart`` and reuses its helpers, so Phase 1 and Phase 2 share
one extraction path, one SCD Type 2 implementation and one junk-dimension
builder. Only the sources, dimensions and facts differ.

Each run:

1. Exports pending validated staging rows into DuckDB temp tables.
2. Extends Dim_Date to cover every new date, expiry dates included -- batch
   expiry runs years past the operational window, so a date key would
   otherwise be missing for lots that have not yet expired.
3. Applies SCD Type 2 to Dim_Warehouse, Dim_Plant and Dim_Carrier (from the
   delivery feed) and to Dim_StorageZone and Dim_Lot (from the snapshot feed).
4. Adds newly observed combinations to the three junk dimensions.
5. Inserts the three facts, resolving each dimension version as of the fact's
   own event date. Source IDs already present are skipped (idempotent).
6. Rebuilds the IER serving views and aggregate tables.

Steps 2-6 run in one DuckDB transaction, so a failed load leaves the mart
unchanged.
"""
from __future__ import annotations

import logging
import time

import duckdb

from .config import SQL_DIR
from .db import duck_connect, run_sql_file
from .mart import (_date_key, _duck_type, _natural_key, _stage, add_junk_members, apply_scd2,
                   ensure_mart_schema, extend_dim_date, extract_to_duck, pending_batches)
from .validate import (INBOUND_DELIVERY_SPEC, PRODUCTION_BATCH_SPEC, WAREHOUSE_SNAPSHOT_SPEC)

log = logging.getLogger(__name__)


def _opt_date_key(expr: str) -> str:
    """Date key for a nullable date column: NULL stays NULL rather than becoming 0."""
    return f"CASE WHEN {expr} IS NULL THEN NULL ELSE {_date_key(expr)} END"


# ---------------------------------------------------------------------------
# Dimension attribute maps
# ---------------------------------------------------------------------------
# Warehouse geography is only in the delivery feed; the snapshot feed names the
# same six warehouses but carries no city or state.
WAREHOUSE_ATTRS = {
    "WarehouseGLN": "destination_warehouse_gln", "WarehouseName": "destination_warehouse_name",
    "City": "destination_city", "State": "destination_state",
    "CountryCode": "destination_country_code",
}
PLANT_ATTRS = {"PlantGLN": "origin_plant_gln", "PlantName": "origin_plant_name"}
CARRIER_ATTRS = {"CarrierName": "carrier_name"}
STORAGE_ZONE_ATTRS = {"WarehouseID": "warehouse_id", "StorageCondition": "storage_condition"}
# A lot's batch, medicine and expiry date are fixed when the lot is created, so
# a second version here would itself be a data-quality finding.
LOT_ATTRS = {
    "ProductionBatchID": "production_batch_id", "MedicineID": "medicine_id",
    "GTIN14": "gtin14", "BatchExpiryDate": "batch_expiry_date",
    "InboundShipmentID": "inbound_shipment_id",
    "InboundShipmentLineNumber": "inbound_shipment_line_number",
    "WarehouseID": "warehouse_id",
}

INVENTORY_CONTEXT_COLS = {
    "InventoryStatus": "inventory_status",
    "WarehouseActivityStatus": "warehouse_activity_status",
    "StockoutFlag": "stockout_flag", "NearExpiryFlag": "near_expiry_flag",
    "FEFOComplianceFlag": "fefo_compliance_flag",
    "CycleCountPerformedFlag": "cycle_count_performed_flag",
}
DELIVERY_CONTEXT_COLS = {
    "TransportMode": "transport_mode", "ShipmentStatus": "shipment_status",
    "ColdChainRequiredFlag": "cold_chain_required_flag",
    "OnTimeDeliveryFlag": "on_time_delivery_flag",
    "InFullDeliveryFlag": "in_full_delivery_flag", "OTIFFlag": "otif_flag",
    "TemperatureMonitoringRequiredFlag": "temperature_monitoring_required_flag",
    "TemperatureExcursionFlag": "temperature_excursion_flag",
    "ProofOfDeliveryFlag": "proof_of_delivery_flag",
    "DeliveryExceptionReason": "delivery_exception_reason",
    "EPCISEventType": "epcis_event_type",
}
PRODUCTION_CONTEXT_COLS = {
    "DemandSignalSource": "demand_signal_source", "PlanningRunType": "planning_run_type",
    "ManufacturingPriority": "manufacturing_priority", "BatchStatus": "batch_status",
    "QualityTestStatus": "quality_test_status", "DeviationFlag": "deviation_flag",
    "DeviationCategory": "deviation_category", "DelayReason": "delay_reason",
}


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------
def insert_fact_inventory_snapshot(duck: duckdb.DuckDBPyConnection) -> int:
    ctx_nk = _natural_key(list(INVENTORY_CONTEXT_COLS.values()), "w")
    return duck.execute(f"""
        INSERT INTO fact_inventory_snapshot
        SELECT nextval('seq_inventory_fact_key'),
               {_date_key('w.snapshot_date')},
               {_opt_date_key('w.batch_expiry_date')},
               coalesce(m.MedicineKey, 0),
               coalesce(wh.WarehouseKey, 0),
               coalesce(z.StorageZoneKey, 0),
               coalesce(l.LotKey, 0),
               coalesce(c.InventoryContextKey, 0),
               w.inventory_snapshot_id, w.inbound_shipment_id,
               w.opening_quantity_packs, w.quarantine_quantity_packs,
               w.available_quantity_packs, w.reserved_quantity_packs,
               w.closing_quantity_packs, w.allocated_bin_capacity_packs,
               w.warehouse_total_capacity_packs,
               w.received_quantity_packs, w.putaway_quantity_packs,
               w.picked_quantity_packs, w.shipped_quantity_packs,
               w.transfer_in_quantity_packs, w.transfer_out_quantity_packs,
               w.damaged_quantity_packs, w.expired_quantity_packs,
               w.adjustment_quantity_packs,
               w.days_to_expiry, w.cycle_count_variance_packs,
               w.dock_to_stock_hours, w.order_picking_accuracy_pct,
               w.batch_id, now()
        FROM new_warehouse_snapshot w
        LEFT JOIN dim_medicine m
               ON m.MedicineID = w.medicine_id AND m.MedicineKey <> 0
              AND w.snapshot_date BETWEEN m.EffectiveFrom AND m.EffectiveTo
        LEFT JOIN dim_warehouse wh
               ON wh.WarehouseID = w.warehouse_id AND wh.WarehouseKey <> 0
              AND w.snapshot_date BETWEEN wh.EffectiveFrom AND wh.EffectiveTo
        LEFT JOIN dim_storage_zone z
               ON z.StorageZoneID = w.storage_zone_id AND z.StorageZoneKey <> 0
              AND w.snapshot_date BETWEEN z.EffectiveFrom AND z.EffectiveTo
        LEFT JOIN dim_lot l
               ON l.WarehouseLotID = w.warehouse_lot_id AND l.LotKey <> 0
              AND w.snapshot_date BETWEEN l.EffectiveFrom AND l.EffectiveTo
        LEFT JOIN dim_inventory_context c ON c.ContextNaturalKey = {ctx_nk}
        WHERE NOT EXISTS (SELECT 1 FROM fact_inventory_snapshot f
                          WHERE f.InventorySnapshotID = w.inventory_snapshot_id)
        ORDER BY w.snapshot_date, w.warehouse_lot_id
    """).fetchone()[0]


def insert_fact_inbound_delivery(duck: duckdb.DuckDBPyConnection) -> int:
    ctx_nk = _natural_key(list(DELIVERY_CONTEXT_COLS.values()), "d")
    return duck.execute(f"""
        INSERT INTO fact_inbound_delivery
        SELECT nextval('seq_delivery_fact_key'),
               {_date_key('d.dispatch_date')},
               {_opt_date_key('d.promised_delivery_date')},
               {_opt_date_key('d.actual_delivery_date')},
               coalesce(m.MedicineKey, 0),
               coalesce(p.PlantKey, 0),
               coalesce(wh.WarehouseKey, 0),
               coalesce(cr.CarrierKey, 0),
               coalesce(c.DeliveryContextKey, 0),
               concat_ws('|', d.shipment_id, CAST(d.shipment_line_number AS VARCHAR)),
               d.shipment_id, d.shipment_line_number, d.sscc18,
               d.manufacturing_order_id, d.production_batch_id, d.seal_number,
               d.shipped_quantity_packs, d.received_quantity_packs,
               d.damaged_quantity_packs, d.short_quantity_packs, d.freight_cost_usd,
               d.distance_miles, d.transit_hours, d.freight_cost_per_pack_usd,
               CAST(d.actual_delivery_date - d.dispatch_date AS INTEGER),
               CAST(d.actual_delivery_date - d.promised_delivery_date AS INTEGER),
               d.batch_id, now()
        FROM new_inbound_delivery d
        LEFT JOIN dim_medicine m
               ON m.MedicineID = d.medicine_id AND m.MedicineKey <> 0
              AND d.dispatch_date BETWEEN m.EffectiveFrom AND m.EffectiveTo
        LEFT JOIN dim_plant p
               ON p.PlantID = d.origin_plant_id AND p.PlantKey <> 0
              AND d.dispatch_date BETWEEN p.EffectiveFrom AND p.EffectiveTo
        LEFT JOIN dim_warehouse wh
               ON wh.WarehouseID = d.destination_warehouse_id AND wh.WarehouseKey <> 0
              AND d.dispatch_date BETWEEN wh.EffectiveFrom AND wh.EffectiveTo
        LEFT JOIN dim_carrier cr
               ON cr.CarrierID = d.carrier_id AND cr.CarrierKey <> 0
              AND d.dispatch_date BETWEEN cr.EffectiveFrom AND cr.EffectiveTo
        LEFT JOIN dim_delivery_context c ON c.ContextNaturalKey = {ctx_nk}
        WHERE NOT EXISTS (
            SELECT 1 FROM fact_inbound_delivery f
            WHERE f.ShipmentLineKey = concat_ws('|', d.shipment_id,
                                                CAST(d.shipment_line_number AS VARCHAR)))
        ORDER BY d.dispatch_date, d.shipment_id, d.shipment_line_number
    """).fetchone()[0]


def insert_fact_production_batch(duck: duckdb.DuckDBPyConnection) -> int:
    ctx_nk = _natural_key(list(PRODUCTION_CONTEXT_COLS.values()), "b")
    return duck.execute(f"""
        INSERT INTO fact_production_batch
        SELECT nextval('seq_production_fact_key'),
               {_date_key('b.order_date')},
               {_opt_date_key('b.planned_start_date')},
               {_opt_date_key('b.actual_start_date')},
               {_opt_date_key('b.planned_completion_date')},
               {_opt_date_key('b.actual_completion_date')},
               {_opt_date_key('b.quality_sample_date')},
               {_opt_date_key('b.batch_release_date')},
               {_opt_date_key('b.expiry_date')},
               coalesce(m.MedicineKey, 0),
               coalesce(p.PlantKey, 0),
               coalesce(c.ProductionContextKey, 0),
               b.production_batch_id, b.manufacturing_order_id,
               b.planned_quantity_packs, b.actual_quantity_packs,
               b.rejected_quantity_packs, b.released_quantity_packs,
               b.setup_hours, b.run_hours, b.downtime_hours,
               b.labor_cost_usd, b.material_cost_usd, b.overhead_cost_usd,
               b.total_manufacturing_cost_usd,
               b.yield_pct, b.cost_per_released_pack_usd,
               CAST(b.actual_start_date - b.planned_start_date AS INTEGER),
               CAST(b.actual_completion_date - b.planned_completion_date AS INTEGER),
               CAST(b.actual_completion_date - b.actual_start_date AS INTEGER),
               CAST(b.batch_release_date - b.actual_completion_date AS INTEGER),
               CAST(b.expiry_date - b.batch_release_date AS INTEGER),
               b.batch_id, now()
        FROM new_production_batch b
        LEFT JOIN dim_medicine m
               ON m.MedicineID = b.medicine_id AND m.MedicineKey <> 0
              AND b.order_date BETWEEN m.EffectiveFrom AND m.EffectiveTo
        LEFT JOIN dim_plant p
               ON p.PlantID = b.plant_id AND p.PlantKey <> 0
              AND b.order_date BETWEEN p.EffectiveFrom AND p.EffectiveTo
        LEFT JOIN dim_production_context c ON c.ContextNaturalKey = {ctx_nk}
        WHERE NOT EXISTS (SELECT 1 FROM fact_production_batch f
                          WHERE f.ProductionBatchID = b.production_batch_id)
        ORDER BY b.order_date, b.production_batch_id
    """).fetchone()[0]


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def ensure_ier_schema(duck: duckdb.DuckDBPyConnection) -> None:
    """Phase 1 objects first (Dim_Date and Dim_Medicine are conformed), then IER."""
    ensure_mart_schema(duck)
    run_sql_file(duck, SQL_DIR / "mart_ier_ddl.sql")


IER_SOURCES = (("production", PRODUCTION_BATCH_SPEC, "new_production_batch"),
               ("delivery", INBOUND_DELIVERY_SPEC, "new_inbound_delivery"),
               ("snapshot", WAREHOUSE_SNAPSHOT_SPEC, "new_warehouse_snapshot"))


def run_ier_mart_load() -> dict:
    t0 = time.perf_counter()
    timings: dict[str, float] = {}
    summary: dict = {"batches": {}, "dimensions": [], "facts": {}, "stage_seconds": timings}
    with duck_connect() as duck:
        ensure_ier_schema(duck)
        pending = {key: pending_batches(duck, spec) for key, spec, _ in IER_SOURCES}
        summary["batches"] = pending
        if not any(pending.values()):
            log.info("ier mart: no new validated batches")

        for key, spec, temp in IER_SOURCES:
            if pending[key]:
                with _stage(timings, f"extract_{key}"):
                    extract_to_duck(duck, spec, pending[key], temp)
            else:
                # Empty typed table keeps the downstream SQL uniform.
                cols = ", ".join(
                    ["CAST(NULL AS BIGINT) AS batch_id", "CAST(NULL AS BIGINT) AS source_row_num"]
                    + [f"CAST(NULL AS {_duck_type(c.type)}) AS {c.sql}" for c in spec.columns])
                duck.execute(f"CREATE OR REPLACE TEMP TABLE {temp} AS SELECT {cols} LIMIT 0")

        duck.execute("BEGIN TRANSACTION")
        try:
            with _stage(timings, "dim_date"):
                # Expiry dates run years beyond the operational window and must be
                # covered too, or lots that have not yet expired get no date key.
                extend_dim_date(duck, """
                    SELECT snapshot_date FROM new_warehouse_snapshot UNION ALL
                    SELECT batch_expiry_date FROM new_warehouse_snapshot UNION ALL
                    SELECT dispatch_date FROM new_inbound_delivery UNION ALL
                    SELECT promised_delivery_date FROM new_inbound_delivery UNION ALL
                    SELECT actual_delivery_date FROM new_inbound_delivery UNION ALL
                    SELECT order_date FROM new_production_batch UNION ALL
                    SELECT planned_start_date FROM new_production_batch UNION ALL
                    SELECT actual_start_date FROM new_production_batch UNION ALL
                    SELECT planned_completion_date FROM new_production_batch UNION ALL
                    SELECT actual_completion_date FROM new_production_batch UNION ALL
                    SELECT quality_sample_date FROM new_production_batch UNION ALL
                    SELECT batch_release_date FROM new_production_batch UNION ALL
                    SELECT expiry_date FROM new_production_batch""")

            order_by = "batch_id * 100000000 + source_row_num"
            scd2_specs = (
                ("scd2_warehouse", dict(dim="dim_warehouse", sk="WarehouseKey",
                                        seq="seq_warehouse_key", nk="WarehouseID",
                                        nk_src="destination_warehouse_id", attrs=WAREHOUSE_ATTRS,
                                        extra={}, obs_from="new_inbound_delivery",
                                        event_date="dispatch_date", order_by=order_by)),
                ("scd2_plant", dict(dim="dim_plant", sk="PlantKey", seq="seq_plant_key",
                                    nk="PlantID", nk_src="origin_plant_id", attrs=PLANT_ATTRS,
                                    extra={}, obs_from="new_inbound_delivery",
                                    event_date="dispatch_date", order_by=order_by)),
                ("scd2_carrier", dict(dim="dim_carrier", sk="CarrierKey", seq="seq_carrier_key",
                                      nk="CarrierID", nk_src="carrier_id", attrs=CARRIER_ATTRS,
                                      extra={}, obs_from="new_inbound_delivery",
                                      event_date="dispatch_date", order_by=order_by)),
                ("scd2_storage_zone", dict(dim="dim_storage_zone", sk="StorageZoneKey",
                                           seq="seq_storage_zone_key", nk="StorageZoneID",
                                           nk_src="storage_zone_id", attrs=STORAGE_ZONE_ATTRS,
                                           extra={}, obs_from="new_warehouse_snapshot",
                                           event_date="snapshot_date", order_by=order_by)),
                ("scd2_lot", dict(dim="dim_lot", sk="LotKey", seq="seq_lot_key",
                                  nk="WarehouseLotID", nk_src="warehouse_lot_id", attrs=LOT_ATTRS,
                                  extra={}, obs_from="new_warehouse_snapshot",
                                  event_date="snapshot_date", order_by=order_by)),
            )
            for stage_name, kwargs in scd2_specs:
                with _stage(timings, stage_name):
                    summary["dimensions"].append(apply_scd2(duck, **kwargs))

            with _stage(timings, "junk_dimensions"):
                for dim, sk, seq, cols, source in (
                        ("dim_inventory_context", "InventoryContextKey",
                         "seq_inventory_context_key", INVENTORY_CONTEXT_COLS,
                         "new_warehouse_snapshot"),
                        ("dim_delivery_context", "DeliveryContextKey",
                         "seq_delivery_context_key", DELIVERY_CONTEXT_COLS,
                         "new_inbound_delivery"),
                        ("dim_production_context", "ProductionContextKey",
                         "seq_production_context_key", PRODUCTION_CONTEXT_COLS,
                         "new_production_batch")):
                    summary["dimensions"].append({"dim": dim, "new_members": add_junk_members(
                        duck, dim=dim, sk=sk, seq=seq, cols=cols, source=source)})

            for stage_name, fn, fact in (
                    ("fact_production_batch", insert_fact_production_batch, "fact_production_batch"),
                    ("fact_inbound_delivery", insert_fact_inbound_delivery, "fact_inbound_delivery"),
                    ("fact_inventory_snapshot", insert_fact_inventory_snapshot,
                     "fact_inventory_snapshot")):
                with _stage(timings, stage_name):
                    summary["facts"][fact] = fn(duck)

            for key, spec, temp in IER_SOURCES:
                for b in pending[key]:
                    duck.execute(f"""
                        INSERT INTO etl_batch_load
                        SELECT ?, ?, (SELECT count(*) FROM {temp} WHERE batch_id = ?), NULL, now()
                    """, [b, spec.source.name, b])
            with _stage(timings, "serving_layer"):
                run_sql_file(duck, SQL_DIR / "mart_ier_serving.sql")
            duck.execute("""
                UPDATE etl_batch_load SET RowsInserted = x.n
                FROM (SELECT SourceBatchID AS b, count(*) AS n FROM fact_inventory_snapshot GROUP BY 1
                      UNION ALL
                      SELECT SourceBatchID, count(*) FROM fact_inbound_delivery GROUP BY 1
                      UNION ALL
                      SELECT SourceBatchID, count(*) FROM fact_production_batch GROUP BY 1) x
                WHERE etl_batch_load.BatchID = x.b AND etl_batch_load.RowsInserted IS NULL
            """)
            with _stage(timings, "commit"):
                duck.execute("COMMIT")
        except Exception:
            duck.execute("ROLLBACK")
            raise

    summary["seconds"] = round(time.perf_counter() - t0, 1)
    log.info("ier mart load: %s", summary)
    return summary