"""Sanity-check the EET mart after a load.

Confirms the chain actually joined up rather than quietly producing empty
columns, and prints the numbers worth quoting in the Milestone 4 report.

    docker compose exec -w /opt/airflow/project airflow python scripts/check_eet.py
"""
from __future__ import annotations

import sys

from pipeline.db import duck_connect

PROBLEM = "  *** CHECK THIS ***"


def rule(title: str) -> None:
    print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")


def table(duck, sql: str) -> None:
    rows = duck.execute(sql).fetchall()
    if not rows:
        print("  (no rows)")
        return
    names = [d[0] for d in duck.description]
    widths = [max(len(str(n)), max((len(str(r[i])) for r in rows), default=0))
              for i, n in enumerate(names)]
    print("  " + "  ".join(str(n).ljust(w) for n, w in zip(names, widths)))
    print("  " + "  ".join("-" * w for w in widths))
    for r in rows:
        print("  " + "  ".join(str(v).ljust(w) for v, w in zip(r, widths)))


def main() -> None:
    with duck_connect() as duck:
        rule("1. Row counts")
        table(duck, """
            SELECT 'dim_device' AS Table, count(*) AS Rows FROM dim_device
            UNION ALL SELECT 'dim_sensor_context', count(*) FROM dim_sensor_context
            UNION ALL SELECT 'fact_sensor_reading', count(*) FROM fact_sensor_reading
            UNION ALL SELECT 'fact_lot_trace', count(*) FROM fact_lot_trace
            UNION ALL SELECT 'agg_coldchain_daily', count(*) FROM agg_coldchain_daily
            UNION ALL SELECT 'agg_coldchain_shipment', count(*) FROM agg_coldchain_shipment
            UNION ALL SELECT 'agg_lot_trace', count(*) FROM agg_lot_trace
            UNION ALL SELECT 'agg_chain_cycle_month', count(*) FROM agg_chain_cycle_month""")

        rule("2. Unknown dimension members (key 0) -- these mean a lookup failed")
        table(duck, """
            SELECT 'fact_sensor_reading.DeviceKey' AS Column,
                   count(*) FILTER (WHERE DeviceKey = 0) AS UnknownRows, count(*) AS TotalRows
            FROM fact_sensor_reading
            UNION ALL
            SELECT 'fact_sensor_reading.SensorContextKey',
                   count(*) FILTER (WHERE SensorContextKey = 0), count(*) FROM fact_sensor_reading
            UNION ALL
            SELECT 'fact_lot_trace.MedicineKey',
                   count(*) FILTER (WHERE MedicineKey = 0), count(*) FROM fact_lot_trace
            UNION ALL
            SELECT 'fact_lot_trace.PlantKey',
                   count(*) FILTER (WHERE PlantKey = 0), count(*) FROM fact_lot_trace
            UNION ALL
            SELECT 'fact_lot_trace.WarehouseKey',
                   count(*) FILTER (WHERE WarehouseKey = 0), count(*) FROM fact_lot_trace
            UNION ALL
            SELECT 'fact_lot_trace.CarrierKey',
                   count(*) FILTER (WHERE CarrierKey = 0), count(*) FROM fact_lot_trace""")
        print("  (WarehouseKey = 0 on in-transit sensor readings is correct and not listed here)")

        rule("3. Where readings sit -- expect 210,432 warehouse / 82,993 in transit")
        table(duck, """
            SELECT ReadingPlacement, count(*) AS Readings,
                   count(DISTINCT DeviceID) AS Devices,
                   sum(BreachReadings) AS Breaches, sum(SuspectReadings) AS Suspect,
                   round(min(TemperatureC), 2) AS MinTempC,
                   round(avg(TemperatureC), 2) AS AvgTempC,
                   round(max(TemperatureC), 2) AS MaxTempC
            FROM v_sensor_reading GROUP BY 1 ORDER BY 1""")

        rule("4. Alert severity vs breach flag")
        table(duck, """
            SELECT AlertSeverity, ThresholdBreachFlag, count(*) AS Readings
            FROM v_sensor_reading GROUP BY 1, 2 ORDER BY 1, 2""")

        rule("5. Did each leg of the chain join? (zero anywhere = a broken join)")
        table(duck, """
            SELECT count(*)                                            AS Lots,
                   count(ProductionBatchID)                            AS WithBatch,
                   count(ManufacturingOrderID)                         AS WithProduction,
                   count(ShipmentID)                                   AS WithShipment,
                   count(DeliveryDate)                                 AS WithDelivery,
                   count(*) FILTER (WHERE ClosingQuantityPacks IS NOT NULL) AS WithSnapshot,
                   count(FirstSaleDate)                                AS WithSale,
                   count(*) FILTER (WHERE TransitReadings > 0)         AS WithTransitSensor,
                   count(*) FILTER (WHERE StorageReadings > 0)         AS WithStorageSensor
            FROM agg_lot_trace""")

        rule("6. How far along the chain each lot has got")
        table(duck, """
            SELECT ChainStage, count(*) AS Lots,
                   round(avg(MilestonesKnown), 1) AS AvgMilestonesKnown,
                   sum(ReleasedQuantityPacks) AS ReleasedPacks,
                   sum(SoldQuantityPacks) AS SoldPacks,
                   sum(ClosingQuantityPacks) AS OnHandPacks
            FROM agg_lot_trace GROUP BY 1 ORDER BY 1""")

        rule("7. Cycle time: where the days go, factory to pharmacy shelf")
        table(duck, """
            SELECT round(avg(ReleaseLagDays), 1)           AS CompletionToRelease,
                   round(avg(DispatchLagDays), 1)          AS ReleaseToDispatch,
                   round(avg(TransitDays), 1)              AS DispatchToDelivery,
                   round(avg(PutawayLagDays), 1)           AS DeliveryToPutaway,
                   round(avg(WarehouseDwellDays), 1)       AS PutawayToFirstSale,
                   round(avg(TotalChainDays), 1)           AS OrderToFirstSale,
                   round(avg(ShelfLifeAtFirstSaleDays), 1) AS ShelfLifeLeftAtSale,
                   round(avg(ShelfLifeConsumedPct), 1)     AS PctShelfLifeUsed
            FROM agg_lot_trace WHERE FirstSaleDate IS NOT NULL""")

        rule("8. Cold-chain outcome per lot")
        table(duck, """
            SELECT ColdChainIntact, count(*) AS Lots,
                   sum(TransitBreachReadings) AS TransitBreaches,
                   sum(StorageBreachReadings) AS StorageBreaches,
                   round(max(MaxTransitTempC), 2) AS WorstTransitTempC,
                   round(max(MaxStorageTempC), 2) AS WorstStorageTempC,
                   sum(SoldQuantityPacks) AS PacksSold
            FROM agg_lot_trace GROUP BY 1 ORDER BY 1""")

        rule("9. Sensor vs carrier paperwork -- shipments where the two disagree")
        table(duck, """
            SELECT SensorExcursion, ReportedExcursionFlag, count(*) AS Shipments,
                   sum(ShippedQuantityPacks) AS ShippedPacks
            FROM agg_coldchain_shipment GROUP BY 1, 2 ORDER BY 1, 2""")
        mismatch = duck.execute(
            "SELECT count(*) FROM agg_coldchain_shipment WHERE ExcursionReportMismatch").fetchone()[0]
        print(f"\n  shipments where the sensor and the paperwork disagree: {mismatch}")

        rule("10. Worst warehouse zones by breach rate")
        table(duck, """
            SELECT WarehouseName, StorageZoneID, StorageCondition,
                   sum(Readings) AS Readings, sum(BreachReadings) AS Breaches,
                   round(100.0 * sum(BreachReadings) / sum(Readings), 2) AS BreachPct,
                   round(max(MaxTemperatureC), 2) AS MaxTempC,
                   any_value(StorageMaxTempC) AS LimitC
            FROM agg_coldchain_daily GROUP BY 1, 2, 3
            ORDER BY BreachPct DESC LIMIT 10""")

        rule("11. Date coverage")
        table(duck, """
            SELECT min(EventDate) AS FirstReading, max(EventDate) AS LastReading,
                   count(DISTINCT EventDate) AS Days
            FROM v_sensor_reading""")

        bad = duck.execute("""
            SELECT count(*) FROM fact_sensor_reading f
            LEFT JOIN dim_date d ON d.DateKey = f.EventDateKey WHERE d.DateKey IS NULL""").fetchone()[0]
        print(f"\n  sensor readings with no matching Dim_Date row: {bad}"
              + (PROBLEM if bad else "  OK"))


if __name__ == "__main__":
    sys.exit(main())