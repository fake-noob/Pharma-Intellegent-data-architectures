-- EET serving layer for queries and BI, rebuilt after every EET mart load.
-- The views flatten each star once so every panel uses the same definitions.
--
-- Two additivity rules govern everything below. A sensor reading is a point
-- observation: temperature and humidity may be averaged, min'd or max'd but
-- NEVER summed, which is why breaches are counted through the additive
-- BreachReadings counter instead. FactLotTrace is an accumulating snapshot at
-- lot grain, so its quantities sum safely across lots but its ClosingQuantity
-- is the latest balance and must not be summed across dates.

CREATE OR REPLACE VIEW v_sensor_reading AS
SELECT f.SensorReadingFactKey, f.SensorReadingID,
       d.FullDate AS EventDate, d.YearMonth AS EventYearMonth,
       d.MonthStartDateKey AS EventMonthKey, d.DayName, d.IsWeekend,
       f.EventTimestampUTC, f.EventHour, f.EventSequenceNumber,
       dv.DeviceID, dv.DeviceType, dv.AssetType,
       w.WarehouseID, w.WarehouseName, w.City AS WarehouseCity, w.State AS WarehouseState,
       z.StorageZoneID, z.StorageCondition,
       f.ShipmentID, f.SSCC18,
       -- GS1 pallet codes are 18 digits and may lead with a zero, which the
       -- numeric staging type inherited from Phase 2 drops. Joins are
       -- unaffected (both sides lose it alike); the printed form is rebuilt here.
       CASE WHEN f.SSCC18 IS NULL THEN NULL
            ELSE lpad(CAST(f.SSCC18 AS VARCHAR), 18, '0') END AS SSCC18Label,
       c.AlertSeverity, c.ReadingQuality, c.DoorOpenFlag, c.TemperatureBreachFlag,
       c.HumidityBreachFlag, c.ThresholdBreachFlag, c.LateArrivalFlag,
       f.TemperatureC, f.RelativeHumidityPct, f.Latitude, f.Longitude, f.ShockG,
       f.BatteryLevelPct, f.SignalStrengthDbm, f.DataLatencySeconds,
       f.StorageMinTempC, f.StorageMaxTempC, f.MaxHumidityPct,
       f.TempExcursionC, f.HumidityExcursionPct, f.BreachReadings, f.SuspectReadings,
       CASE WHEN f.ShipmentID IS NULL THEN 'Warehouse' ELSE 'In transit' END AS ReadingPlacement
FROM fact_sensor_reading f
JOIN dim_date d              ON d.DateKey = f.EventDateKey
LEFT JOIN dim_device dv      ON dv.DeviceKey = f.DeviceKey
LEFT JOIN dim_warehouse w    ON w.WarehouseKey = f.WarehouseKey
LEFT JOIN dim_storage_zone z ON z.StorageZoneKey = f.StorageZoneKey
LEFT JOIN dim_sensor_context c ON c.SensorContextKey = f.SensorContextKey;

CREATE OR REPLACE VIEW v_lot_trace AS
SELECT f.*,
       m.MedicineID, m.GenericName, m.DiseaseCategory, m.TherapeuticClass, m.ColdChainFlag,
       p.PlantID, p.PlantName,
       w.WarehouseID, w.WarehouseName, w.City AS WarehouseCity, w.State AS WarehouseState,
       cr.CarrierID, cr.CarrierName,
       od.FullDate AS OrderDate,
       rd.FullDate AS BatchReleaseDate, rd.YearMonth AS ReleaseYearMonth,
       rd.MonthStartDateKey AS ReleaseMonthKey,
       vd.FullDate AS DeliveryDate,
       sd.FullDate AS FirstSaleDate, sd.YearMonth AS FirstSaleYearMonth,
       xd.FullDate AS ExpiryDate,
       CASE WHEN f.SSCC18 IS NULL THEN NULL
            ELSE lpad(CAST(f.SSCC18 AS VARCHAR), 18, '0') END AS SSCC18Label,
       -- Where the lot has got to, for a status breakdown that always adds to 100%.
       CASE WHEN f.FirstSaleDateKey IS NOT NULL THEN '6 Sold'
            WHEN f.PutawayDateKey   IS NOT NULL THEN '5 In warehouse'
            WHEN f.DeliveryDateKey  IS NOT NULL THEN '4 Delivered'
            WHEN f.DispatchDateKey  IS NOT NULL THEN '3 In transit'
            WHEN f.BatchReleaseDateKey IS NOT NULL THEN '2 Released'
            WHEN f.OrderDateKey     IS NOT NULL THEN '1 In production'
            ELSE '0 Unknown' END AS ChainStage
FROM fact_lot_trace f
LEFT JOIN dim_medicine m  ON m.MedicineKey = f.MedicineKey
LEFT JOIN dim_plant p     ON p.PlantKey = f.PlantKey
LEFT JOIN dim_warehouse w ON w.WarehouseKey = f.WarehouseKey
LEFT JOIN dim_carrier cr  ON cr.CarrierKey = f.CarrierKey
LEFT JOIN dim_date od     ON od.DateKey = f.OrderDateKey
LEFT JOIN dim_date rd     ON rd.DateKey = f.BatchReleaseDateKey
LEFT JOIN dim_date vd     ON vd.DateKey = f.DeliveryDateKey
LEFT JOIN dim_date sd     ON sd.DateKey = f.FirstSaleDateKey
LEFT JOIN dim_date xd     ON xd.DateKey = f.ExpiryDateKey;

-- ---------------------------------------------------------------------------
-- Cold chain in the warehouse. Grain: event date x warehouse x storage zone.
-- The date is part of the grain because temperatures are point observations,
-- so a panel averages them within a day and never sums anything but the
-- breach counters.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE agg_coldchain_daily AS
SELECT EventDate, EventMonthKey, EventYearMonth,
       WarehouseID, WarehouseName, WarehouseState, StorageZoneID, StorageCondition,
       count(*)                                           AS Readings,
       sum(BreachReadings)                                AS BreachReadings,
       sum(SuspectReadings)                               AS SuspectReadings,
       count(*) FILTER (WHERE TemperatureBreachFlag)      AS TemperatureBreaches,
       count(*) FILTER (WHERE HumidityBreachFlag)         AS HumidityBreaches,
       count(*) FILTER (WHERE AlertSeverity = 'Critical') AS CriticalReadings,
       count(*) FILTER (WHERE AlertSeverity = 'Warning')  AS WarningReadings,
       count(*) FILTER (WHERE DoorOpenFlag)               AS DoorOpenReadings,
       count(*) FILTER (WHERE LateArrivalFlag)            AS LateArrivalReadings,
       min(TemperatureC)                                  AS MinTemperatureC,
       avg(TemperatureC)                                  AS AvgTemperatureC,
       max(TemperatureC)                                  AS MaxTemperatureC,
       max(abs(TempExcursionC))                           AS MaxTempExcursionC,
       avg(RelativeHumidityPct)                           AS AvgRelativeHumidityPct,
       max(RelativeHumidityPct)                           AS MaxRelativeHumidityPct,
       min(BatteryLevelPct)                               AS MinBatteryLevelPct,
       avg(DataLatencySeconds)                            AS AvgDataLatencySeconds,
       any_value(StorageMinTempC)                         AS StorageMinTempC,
       any_value(StorageMaxTempC)                         AS StorageMaxTempC
FROM v_sensor_reading
WHERE ReadingPlacement = 'Warehouse'
GROUP BY ALL;

-- ---------------------------------------------------------------------------
-- Cold chain in transit. Grain: one shipment. Readings are rolled up from the
-- telemetry logger and matched to the shipment's own delivery lines, so a
-- panel can compare what the sensor saw with what the carrier reported.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE agg_coldchain_shipment AS
WITH r AS (
    SELECT ShipmentID,
           min(EventDate)                                     AS FirstReadingDate,
           max(EventDate)                                     AS LastReadingDate,
           count(*)                                           AS Readings,
           sum(BreachReadings)                                AS BreachReadings,
           sum(SuspectReadings)                               AS SuspectReadings,
           count(*) FILTER (WHERE TemperatureBreachFlag)      AS TemperatureBreaches,
           count(*) FILTER (WHERE HumidityBreachFlag)         AS HumidityBreaches,
           count(*) FILTER (WHERE AlertSeverity = 'Critical') AS CriticalReadings,
           count(*) FILTER (WHERE DoorOpenFlag)               AS DoorOpenReadings,
           min(TemperatureC)                                  AS MinTemperatureC,
           avg(TemperatureC)                                  AS AvgTemperatureC,
           max(TemperatureC)                                  AS MaxTemperatureC,
           max(abs(TempExcursionC))                           AS MaxTempExcursionC,
           max(ShockG)                                        AS MaxShockG,
           min(BatteryLevelPct)                               AS MinBatteryLevelPct,
           any_value(SSCC18Label)                             AS SSCC18Label
    FROM v_sensor_reading WHERE ReadingPlacement = 'In transit' GROUP BY ShipmentID
), s AS (
    SELECT ShipmentID,
           any_value(DispatchMonthKey)          AS MonthKey,
           any_value(DispatchYearMonth)         AS YearMonth,
           any_value(DispatchDate)              AS DispatchDate,
           any_value(ActualDeliveryDate)        AS ActualDeliveryDate,
           any_value(CarrierID)                 AS CarrierID,
           any_value(CarrierName)               AS CarrierName,
           any_value(TransportMode)             AS TransportMode,
           any_value(PlantID)                   AS PlantID,
           any_value(PlantName)                 AS PlantName,
           any_value(WarehouseID)               AS WarehouseID,
           any_value(WarehouseName)             AS WarehouseName,
           any_value(WarehouseState)            AS WarehouseState,
           bool_or(ColdChainRequiredFlag)       AS ColdChainRequiredFlag,
           -- what the carrier's own paperwork claimed, to compare with the sensor
           bool_or(TemperatureExcursionFlag)    AS ReportedExcursionFlag,
           bool_or(OTIFFlag)                    AS OTIFFlag,
           count(*)                             AS ShipmentLines,
           sum(ShippedQuantityPacks)            AS ShippedQuantityPacks,
           sum(DamagedQuantityPacks)            AS DamagedQuantityPacks,
           avg(TransitHours)                    AS TransitHours,
           avg(DistanceMiles)                   AS DistanceMiles
    FROM v_inbound_delivery GROUP BY ShipmentID
)
SELECT r.*, s.MonthKey, s.YearMonth, s.DispatchDate, s.ActualDeliveryDate,
       s.CarrierID, s.CarrierName, s.TransportMode, s.PlantID, s.PlantName,
       s.WarehouseID, s.WarehouseName, s.WarehouseState,
       s.ColdChainRequiredFlag, s.ReportedExcursionFlag, s.OTIFFlag,
       s.ShipmentLines, s.ShippedQuantityPacks, s.DamagedQuantityPacks,
       s.TransitHours, s.DistanceMiles,
       r.BreachReadings > 0                               AS SensorExcursion,
       (r.BreachReadings > 0) <> coalesce(s.ReportedExcursionFlag, FALSE)
                                                          AS ExcursionReportMismatch
FROM r LEFT JOIN s ON s.ShipmentID = r.ShipmentID;

-- ---------------------------------------------------------------------------
-- The trace itself. Grain: one warehouse lot, so it is safe to sum across
-- lots. This is the table a recall query reads: give it a batch, a lot or a
-- pallet and it returns the whole journey and the cold-chain verdict.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE agg_lot_trace AS
SELECT WarehouseLotID, ProductionBatchID, ManufacturingOrderID,
       ShipmentID, ShipmentLineNumber, SSCC18Label, ChainStage,
       MedicineID, GenericName, DiseaseCategory, ColdChainFlag,
       PlantID, PlantName, WarehouseID, WarehouseName, WarehouseState,
       CarrierID, CarrierName,
       OrderDate, BatchReleaseDate, ReleaseMonthKey, ReleaseYearMonth,
       DeliveryDate, FirstSaleDate, ExpiryDate,
       ReleasedQuantityPacks, ShippedQuantityPacks, ReceivedQuantityPacks,
       DamagedQuantityPacks, SoldQuantityPacks, ExpiredQuantityPacks,
       ClosingQuantityPacks, SaleLines,
       ReleaseLagDays, DispatchLagDays, TransitDays, PutawayLagDays,
       WarehouseDwellDays, TotalChainDays, ShelfLifeAtFirstSaleDays, ShelfLifeConsumedPct,
       TransitReadings, TransitBreachReadings, MaxTransitTempC,
       StorageReadings, StorageBreachReadings, MaxStorageTempC,
       ColdChainIntact, MilestonesKnown
FROM v_lot_trace;

-- ---------------------------------------------------------------------------
-- Cycle time along the chain. Grain: release month x medicine x warehouse.
-- Each leg is averaged separately so a dashboard can show where the days go
-- rather than only the total.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE agg_chain_cycle_month AS
SELECT ReleaseMonthKey AS MonthKey, ReleaseYearMonth AS YearMonth,
       MedicineID, GenericName, DiseaseCategory, ColdChainFlag,
       WarehouseID, WarehouseName, PlantName, CarrierName,
       count(*)                                        AS Lots,
       count(*) FILTER (WHERE FirstSaleDate IS NOT NULL) AS LotsReachingSale,
       count(*) FILTER (WHERE NOT ColdChainIntact)     AS LotsWithExcursion,
       sum(ReleasedQuantityPacks)                      AS ReleasedQuantityPacks,
       sum(ReceivedQuantityPacks)                      AS ReceivedQuantityPacks,
       sum(SoldQuantityPacks)                          AS SoldQuantityPacks,
       sum(ExpiredQuantityPacks)                       AS ExpiredQuantityPacks,
       sum(DamagedQuantityPacks)                       AS DamagedQuantityPacks,
       sum(TransitBreachReadings)                      AS TransitBreachReadings,
       sum(StorageBreachReadings)                      AS StorageBreachReadings,
       avg(ReleaseLagDays)                             AS AvgReleaseLagDays,
       avg(DispatchLagDays)                            AS AvgDispatchLagDays,
       avg(TransitDays)                                AS AvgTransitDays,
       avg(PutawayLagDays)                             AS AvgPutawayLagDays,
       avg(WarehouseDwellDays)                         AS AvgWarehouseDwellDays,
       avg(TotalChainDays)                             AS AvgTotalChainDays,
       avg(ShelfLifeAtFirstSaleDays)                   AS AvgShelfLifeAtFirstSaleDays,
       avg(ShelfLifeConsumedPct)                       AS AvgShelfLifeConsumedPct,
       avg(MilestonesKnown)                            AS AvgMilestonesKnown
FROM v_lot_trace
WHERE ReleaseMonthKey IS NOT NULL
GROUP BY ALL;

-- ---------------------------------------------------------------------------
-- Hourly thermal exposure. Grain: event date x hour x zone (storage) or
-- x shipment's carrier (transit). The project plan asks for telemetry
-- aggregated into hourly thermal exposure tables, and the hour is the natural
-- bucket: the fixed zone loggers report every three hours, so an hour holds at
-- most one reading per zone and the table stays faithful to the source cadence.
--
-- ExcursionDegreeC is the additive exposure measure: the sum of how far each
-- reading sat outside its own limits, in degrees. Multiply by the sensor
-- interval to read it as degree-hours -- three hours for a storage zone,
-- shorter in transit where the logger reports more often. It is summed, not
-- averaged, because two readings 5 C out are twice the exposure of one.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE agg_coldchain_hourly AS
WITH carrier AS (
    SELECT ShipmentID, any_value(CarrierName) AS CarrierName,
           any_value(TransportMode) AS TransportMode
    FROM v_inbound_delivery GROUP BY ShipmentID
)
SELECT r.EventDate, r.EventHour,
       CAST(r.EventDate AS TIMESTAMP) + to_hours(r.EventHour) AS HourStartUTC,
       r.EventMonthKey, r.EventYearMonth, r.ReadingPlacement,
       r.WarehouseID, r.WarehouseName, r.WarehouseState,
       r.StorageZoneID, r.StorageCondition,
       c.CarrierName, c.TransportMode,
       count(*)                                             AS Readings,
       sum(r.BreachReadings)                                AS BreachReadings,
       sum(r.SuspectReadings)                               AS SuspectReadings,
       count(*) FILTER (WHERE r.TemperatureBreachFlag)      AS TemperatureBreaches,
       count(*) FILTER (WHERE r.HumidityBreachFlag)         AS HumidityBreaches,
       count(*) FILTER (WHERE r.AlertSeverity = 'Critical') AS CriticalReadings,
       count(*) FILTER (WHERE r.DoorOpenFlag)               AS DoorOpenReadings,
       count(*) FILTER (WHERE r.LateArrivalFlag)            AS LateArrivalReadings,
       min(r.TemperatureC)                                  AS MinTemperatureC,
       avg(r.TemperatureC)                                  AS AvgTemperatureC,
       max(r.TemperatureC)                                  AS MaxTemperatureC,
       -- additive thermal exposure: degrees outside the limits, summed
       sum(abs(r.TempExcursionC))                           AS ExcursionDegreeC,
       max(abs(r.TempExcursionC))                           AS MaxTempExcursionC,
       sum(r.HumidityExcursionPct)                          AS ExcursionHumidityPct,
       avg(r.RelativeHumidityPct)                           AS AvgRelativeHumidityPct,
       max(r.RelativeHumidityPct)                           AS MaxRelativeHumidityPct,
       min(r.BatteryLevelPct)                               AS MinBatteryLevelPct,
       avg(r.DataLatencySeconds)                            AS AvgDataLatencySeconds,
       max(r.DataLatencySeconds)                            AS MaxDataLatencySeconds
FROM v_sensor_reading r
LEFT JOIN carrier c ON c.ShipmentID = r.ShipmentID
GROUP BY ALL;