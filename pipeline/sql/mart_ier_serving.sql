-- IER serving layer for queries and BI, rebuilt after every IER mart load.
-- The views flatten each star once so every panel uses the same definitions.
-- The aggregate tables are what Grafana reads: FactInventorySnapshot is a
-- periodic snapshot at lot-day grain, and a dashboard must never sum a balance
-- across dates, so each aggregate carries its date in the grain.

CREATE OR REPLACE VIEW v_inventory_snapshot AS
SELECT f.*,
       sd.FullDate           AS SnapshotDate,
       sd.YearMonth          AS SnapshotYearMonth,
       sd.Year               AS SnapshotYear,
       sd.MonthStartDateKey  AS SnapshotMonthKey,
       ed.FullDate           AS BatchExpiryDate,
       m.MedicineID, m.GenericName, m.DiseaseCategory, m.TherapeuticClass,
       m.ColdChainFlag, m.WholesalePriceUSD,
       w.WarehouseID, w.WarehouseName, w.City AS WarehouseCity, w.State AS WarehouseState,
       z.StorageZoneID, z.StorageCondition,
       l.WarehouseLotID, l.ProductionBatchID,
       c.InventoryStatus, c.WarehouseActivityStatus, c.StockoutFlag, c.NearExpiryFlag,
       c.FEFOComplianceFlag, c.CycleCountPerformedFlag,
       -- Expiry banding as the plan's risk matrix asks for it. Bucketing is done
       -- once here so every panel bands stock the same way.
       CASE WHEN f.DaysToExpiry <= 0   THEN 'Expired'
            WHEN f.DaysToExpiry <= 30  THEN '0-30 days'
            WHEN f.DaysToExpiry <= 60  THEN '31-60 days'
            WHEN f.DaysToExpiry <= 90  THEN '61-90 days'
            WHEN f.DaysToExpiry <= 180 THEN '91-180 days'
            ELSE 'Over 180 days' END AS ExpiryBucket,
       CASE WHEN f.DaysToExpiry <= 0   THEN 0
            WHEN f.DaysToExpiry <= 30  THEN 1
            WHEN f.DaysToExpiry <= 60  THEN 2
            WHEN f.DaysToExpiry <= 90  THEN 3
            WHEN f.DaysToExpiry <= 180 THEN 4
            ELSE 5 END AS ExpiryBucketOrder,
       -- Financial exposure: stock on hand valued at the medicine's wholesale price.
       CAST(f.ClosingQuantityPacks * coalesce(m.WholesalePriceUSD, 0) AS DECIMAL(18,2))
           AS StockValueUSD
FROM fact_inventory_snapshot f
JOIN dim_date sd             ON sd.DateKey = f.SnapshotDateKey
LEFT JOIN dim_date ed        ON ed.DateKey = f.ExpiryDateKey
JOIN dim_medicine m          ON m.MedicineKey = f.MedicineKey
JOIN dim_warehouse w         ON w.WarehouseKey = f.WarehouseKey
JOIN dim_storage_zone z      ON z.StorageZoneKey = f.StorageZoneKey
JOIN dim_lot l               ON l.LotKey = f.LotKey
JOIN dim_inventory_context c ON c.InventoryContextKey = f.InventoryContextKey;

CREATE OR REPLACE VIEW v_inbound_delivery AS
SELECT f.*,
       dd.FullDate  AS DispatchDate,  dd.YearMonth AS DispatchYearMonth,
       dd.MonthStartDateKey AS DispatchMonthKey,
       ad.FullDate  AS ActualDeliveryDate,
       m.MedicineID, m.GenericName, m.DiseaseCategory, m.ColdChainFlag,
       p.PlantID, p.PlantName,
       w.WarehouseID, w.WarehouseName, w.City AS WarehouseCity, w.State AS WarehouseState,
       cr.CarrierID, cr.CarrierName,
       c.TransportMode, c.ShipmentStatus, c.ColdChainRequiredFlag, c.OnTimeDeliveryFlag,
       c.InFullDeliveryFlag, c.OTIFFlag, c.TemperatureExcursionFlag, c.DeliveryExceptionReason
FROM fact_inbound_delivery f
JOIN dim_date dd            ON dd.DateKey = f.DispatchDateKey
LEFT JOIN dim_date ad       ON ad.DateKey = f.ActualDeliveryDateKey
JOIN dim_medicine m         ON m.MedicineKey = f.MedicineKey
JOIN dim_plant p            ON p.PlantKey = f.PlantKey
JOIN dim_warehouse w        ON w.WarehouseKey = f.WarehouseKey
JOIN dim_carrier cr         ON cr.CarrierKey = f.CarrierKey
JOIN dim_delivery_context c ON c.DeliveryContextKey = f.DeliveryContextKey;

CREATE OR REPLACE VIEW v_production_batch AS
SELECT f.*,
       od.FullDate AS OrderDate, od.YearMonth AS OrderYearMonth,
       od.MonthStartDateKey AS OrderMonthKey,
       rd.FullDate AS BatchReleaseDate,
       m.MedicineID, m.GenericName, m.DiseaseCategory, m.ColdChainFlag,
       p.PlantID, p.PlantName,
       c.DemandSignalSource, c.PlanningRunType, c.ManufacturingPriority,
       c.BatchStatus, c.QualityTestStatus, c.DeviationFlag, c.DeviationCategory, c.DelayReason
FROM fact_production_batch f
JOIN dim_date od              ON od.DateKey = f.OrderDateKey
LEFT JOIN dim_date rd         ON rd.DateKey = f.BatchReleaseDateKey
JOIN dim_medicine m           ON m.MedicineKey = f.MedicineKey
JOIN dim_plant p              ON p.PlantKey = f.PlantKey
JOIN dim_production_context c ON c.ProductionContextKey = f.ProductionContextKey;

-- ---------------------------------------------------------------------------
-- Daily warehouse position: stockout vs overstock monitoring.
-- Grain: snapshot date x warehouse. The date is ALWAYS part of the grain
-- because the balances below are semi-additive.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE agg_inventory_daily AS
SELECT SnapshotDateKey                                        AS DateKey,
       SnapshotDate, SnapshotYearMonth, SnapshotMonthKey,
       WarehouseID, WarehouseName, WarehouseCity, WarehouseState,
       count(*)                                               AS Lots,
       -- semi-additive balances (valid across lots on one date, never across dates)
       sum(ClosingQuantityPacks)                              AS ClosingQuantityPacks,
       sum(AvailableQuantityPacks)                            AS AvailableQuantityPacks,
       sum(ReservedQuantityPacks)                             AS ReservedQuantityPacks,
       sum(QuarantineQuantityPacks)                           AS QuarantineQuantityPacks,
       sum(AllocatedBinCapacityPacks)                         AS AllocatedBinCapacityPacks,
       max(WarehouseTotalCapacityPacks)                       AS WarehouseTotalCapacityPacks,
       sum(StockValueUSD)                                     AS StockValueUSD,
       -- additive movement during the day
       sum(ReceivedQuantityPacks)                             AS ReceivedQuantityPacks,
       sum(ShippedQuantityPacks)                              AS ShippedQuantityPacks,
       sum(ExpiredQuantityPacks)                              AS ExpiredQuantityPacks,
       sum(DamagedQuantityPacks)                              AS DamagedQuantityPacks,
       -- counts of lots in each condition
       count(*) FILTER (WHERE StockoutFlag)                   AS StockoutLots,
       count(*) FILTER (WHERE NearExpiryFlag)                 AS NearExpiryLots,
       count(*) FILTER (WHERE NOT FEFOComplianceFlag)         AS FEFOBreachLots,
       count(*) FILTER (WHERE FEFOComplianceFlag)             AS FEFOCompliantLots,
       count(*) FILTER (WHERE CycleCountPerformedFlag)        AS CycleCountedLots,
       -- Overstock is a bin-level condition: a lot filling more than 80% of its
       -- allocated bin. 80% is our threshold, not the source's, and is stated as
       -- an assumption on the dashboard. It was set after measuring the data:
       -- peak bin utilisation is 87%, so a 90% rule would never fire.
       count(*) FILTER (WHERE AllocatedBinCapacityPacks > 0
                          AND ClosingQuantityPacks > 0.8 * AllocatedBinCapacityPacks)
                                                              AS OverstockedLots
FROM v_inventory_snapshot
GROUP BY ALL;

-- ---------------------------------------------------------------------------
-- Expiry risk matrix: packs and financial exposure by expiry band.
-- Grain: snapshot date x warehouse x expiry bucket.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE agg_expiry_bucket_daily AS
SELECT SnapshotDateKey AS DateKey, SnapshotDate, SnapshotYearMonth,
       WarehouseID, WarehouseName, WarehouseState,
       ExpiryBucket, ExpiryBucketOrder,
       count(*)                                  AS Lots,
       sum(ClosingQuantityPacks)                 AS ClosingQuantityPacks,
       sum(StockValueUSD)                        AS ValueAtRiskUSD,
       min(DaysToExpiry)                         AS MinDaysToExpiry
FROM v_inventory_snapshot
GROUP BY ALL;

-- ---------------------------------------------------------------------------
-- The latest snapshot of every lot: the "where does the risk sit right now"
-- table. One row per lot, so it is safe to sum across lots.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE agg_lot_latest AS
SELECT * EXCLUDE (rn)
FROM (
    SELECT SnapshotDate, SnapshotDateKey AS DateKey,
           WarehouseID, WarehouseName, WarehouseState, StorageZoneID, StorageCondition,
           WarehouseLotID, ProductionBatchID, MedicineID, GenericName, DiseaseCategory,
           ColdChainFlag, BatchExpiryDate, DaysToExpiry, ExpiryBucket, ExpiryBucketOrder,
           InventoryStatus, StockoutFlag, NearExpiryFlag, FEFOComplianceFlag,
           ClosingQuantityPacks, AvailableQuantityPacks, ReservedQuantityPacks,
           AllocatedBinCapacityPacks, StockValueUSD,
           row_number() OVER (PARTITION BY WarehouseLotID ORDER BY SnapshotDate DESC) AS rn
    FROM v_inventory_snapshot
) WHERE rn = 1;

-- ---------------------------------------------------------------------------
-- Replenishment inflow: monthly delivery performance per warehouse and carrier.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE agg_inbound_delivery_month AS
SELECT DispatchMonthKey AS MonthKey, DispatchYearMonth AS YearMonth,
       WarehouseID, WarehouseName, WarehouseState, CarrierID, CarrierName,
       PlantID, PlantName, TransportMode,
       count(*)                                   AS ShipmentLines,
       count(DISTINCT ShipmentID)                 AS Shipments,
       sum(ShippedQuantityPacks)                  AS ShippedQuantityPacks,
       sum(ReceivedQuantityPacks)                 AS ReceivedQuantityPacks,
       sum(DamagedQuantityPacks)                  AS DamagedQuantityPacks,
       sum(ShortQuantityPacks)                    AS ShortQuantityPacks,
       sum(FreightCostUSD)                        AS FreightCostUSD,
       count(*) FILTER (WHERE OnTimeDeliveryFlag) AS OnTimeLines,
       count(*) FILTER (WHERE InFullDeliveryFlag) AS InFullLines,
       count(*) FILTER (WHERE OTIFFlag)           AS OTIFLines,
       avg(LeadTimeDays)                          AS AvgLeadTimeDays,
       avg(DeliveryDelayDays)                     AS AvgDeliveryDelayDays
FROM v_inbound_delivery
GROUP BY ALL;

-- ---------------------------------------------------------------------------
-- Upstream supply: monthly production per plant.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE agg_production_month AS
SELECT OrderMonthKey AS MonthKey, OrderYearMonth AS YearMonth,
       PlantID, PlantName, ManufacturingPriority, BatchStatus,
       count(*)                                AS Batches,
       sum(PlannedQuantityPacks)               AS PlannedQuantityPacks,
       sum(ActualQuantityPacks)                AS ActualQuantityPacks,
       sum(RejectedQuantityPacks)              AS RejectedQuantityPacks,
       sum(ReleasedQuantityPacks)              AS ReleasedQuantityPacks,
       sum(TotalManufacturingCostUSD)          AS TotalManufacturingCostUSD,
       avg(YieldPct)                           AS AvgYieldPct,
       avg(ProductionCycleDays)                AS AvgProductionCycleDays,
       avg(ReleaseLagDays)                     AS AvgReleaseLagDays,
       avg(ShelfLifeAtReleaseDays)             AS AvgShelfLifeAtReleaseDays,
       count(*) FILTER (WHERE DeviationFlag)   AS DeviationBatches
FROM v_production_batch
GROUP BY ALL;