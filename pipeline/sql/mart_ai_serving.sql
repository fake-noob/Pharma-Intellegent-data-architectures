-- ---------------------------------------------------------------------------
-- Phase 4: the All-Integrated (AI) mart.
--
-- One table that no single mart can produce. It puts Phase 1's demand next to
-- Phase 2's stock, and then splits that stock by what Phase 3 can actually
-- vouch for.
--
-- Grain: month x medicine.
--
-- Why medicine and not medicine x warehouse: fact_sales carries no warehouse
-- key, so demand exists at medicine level only. Allocating it across six
-- warehouses would be an invention, so the grain stops where the data stops.
-- ---------------------------------------------------------------------------

-- Stock as at the last snapshot day of each month, per lot. A snapshot balance
-- is semi-additive: it may be summed across lots on one date, never across
-- dates, so a single date per month is chosen and every lot read as at it.
CREATE OR REPLACE VIEW v_month_end_lot AS
WITH last_day_of_month AS (
    SELECT SnapshotYearMonth, max(SnapshotDate) AS SnapshotDate
    FROM v_inventory_snapshot
    GROUP BY SnapshotYearMonth
)
SELECT s.SnapshotYearMonth              AS YearMonth,
       s.SnapshotDate,
       s.MedicineID, s.GenericName, s.DiseaseCategory, s.ColdChainFlag,
       s.WarehouseLotID,
       s.ClosingQuantityPacks,
       s.StockValueUSD,
       s.DaysToExpiry
FROM v_inventory_snapshot s
JOIN last_day_of_month d
  ON d.SnapshotYearMonth = s.SnapshotYearMonth
 AND d.SnapshotDate      = s.SnapshotDate;

-- ---------------------------------------------------------------------------
-- The 360 fact.
--
-- Three stock verdicts, not two. A lot with no storage readings has zero
-- breaches over zero readings; counting it as clean is the error the Phase 3
-- trace dashboard was built to avoid, and it would be a worse error here,
-- where the number drives a cover calculation.
--
--   verified    cold chain measured in both storage and transit, no breach
--   breached    a breach was recorded
--   unverified  no storage reading covers the lot - neither pass nor fail
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE agg_inventory_360_month AS
WITH stock AS (
    SELECT e.YearMonth, e.MedicineID, e.GenericName, e.DiseaseCategory, e.ColdChainFlag,
           count(DISTINCT e.WarehouseLotID)                       AS Lots,
           sum(e.ClosingQuantityPacks)                            AS ClosingQuantityPacks,
           sum(e.StockValueUSD)                                   AS StockValueUSD,
           sum(e.ClosingQuantityPacks) FILTER (
               WHERE t.StorageReadings > 0 AND t.TransitReadings > 0
                 AND t.ColdChainIntact)                           AS VerifiedPacks,
           sum(e.ClosingQuantityPacks) FILTER (
               WHERE NOT t.ColdChainIntact)                       AS BreachedPacks,
           sum(e.ClosingQuantityPacks) FILTER (
               WHERE t.WarehouseLotID IS NULL
                  OR (t.ColdChainIntact AND t.StorageReadings = 0)) AS UnverifiedPacks,
           sum(e.ClosingQuantityPacks) FILTER (WHERE e.DaysToExpiry <= 90)  AS NearExpiryPacks,
           sum(e.StockValueUSD)        FILTER (WHERE e.DaysToExpiry <= 90)  AS ValueAtRiskUSD
    FROM v_month_end_lot e
    LEFT JOIN agg_lot_trace t ON t.WarehouseLotID = e.WarehouseLotID
    GROUP BY ALL
),
retail AS (
    SELECT YearMonth, MedicineID, sum(QuantitySoldPacks) AS RetailDemandPacks
    FROM agg_sales_month GROUP BY ALL
),
hospital AS (
    SELECT YearMonth, MedicineID, sum(ConsumedQuantityPacks) AS HospitalDemandPacks
    FROM agg_hospital_demand_month GROUP BY ALL
)
SELECT s.YearMonth,
       CAST(strftime(strptime(s.YearMonth || '-01', '%Y-%m-%d'), '%Y%m%d') AS INTEGER) AS MonthKey,
       s.MedicineID, s.GenericName, s.DiseaseCategory, s.ColdChainFlag,
       s.Lots,

       -- demand (additive)
       coalesce(r.RetailDemandPacks, 0)                       AS RetailDemandPacks,
       coalesce(h.HospitalDemandPacks, 0)                     AS HospitalDemandPacks,
       coalesce(r.RetailDemandPacks, 0)
         + coalesce(h.HospitalDemandPacks, 0)                 AS DemandPacks,

       -- stock at month end (semi-additive: valid across medicines on one month)
       s.ClosingQuantityPacks,
       s.StockValueUSD,
       coalesce(s.VerifiedPacks, 0)                           AS VerifiedPacks,
       coalesce(s.BreachedPacks, 0)                           AS BreachedPacks,
       coalesce(s.UnverifiedPacks, 0)                         AS UnverifiedPacks,
       coalesce(s.NearExpiryPacks, 0)                         AS NearExpiryPacks,
       coalesce(s.ValueAtRiskUSD, 0)                          AS ValueAtRiskUSD,

       -- cover (non-additive: a ratio, never summed across rows)
       day(last_day(strptime(s.YearMonth || '-01', '%Y-%m-%d'))) AS DaysInMonth,
       CASE WHEN coalesce(r.RetailDemandPacks, 0) + coalesce(h.HospitalDemandPacks, 0) > 0
            THEN s.ClosingQuantityPacks
                 / ((coalesce(r.RetailDemandPacks, 0) + coalesce(h.HospitalDemandPacks, 0))
                    / day(last_day(strptime(s.YearMonth || '-01', '%Y-%m-%d'))))
       END                                                    AS DaysOfCover,
       CASE WHEN coalesce(r.RetailDemandPacks, 0) + coalesce(h.HospitalDemandPacks, 0) > 0
            THEN coalesce(s.VerifiedPacks, 0)
                 / ((coalesce(r.RetailDemandPacks, 0) + coalesce(h.HospitalDemandPacks, 0))
                    / day(last_day(strptime(s.YearMonth || '-01', '%Y-%m-%d'))))
       END                                                    AS VerifiedDaysOfCover,

       -- share of stock that cannot be stood behind
       CASE WHEN s.ClosingQuantityPacks > 0
            THEN (coalesce(s.BreachedPacks, 0) + coalesce(s.UnverifiedPacks, 0))
                 / s.ClosingQuantityPacks
       END                                                    AS UnvouchedStockPct
FROM stock s
LEFT JOIN retail   r ON r.YearMonth = s.YearMonth AND r.MedicineID = s.MedicineID
LEFT JOIN hospital h ON h.YearMonth = s.YearMonth AND h.MedicineID = s.MedicineID;
