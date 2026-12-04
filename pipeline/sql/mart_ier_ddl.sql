-- Phase 2 Inventory, Expiry & Replenishment (IER) mart (DuckDB).
-- Three stars sharing the conformed Dim_Date and Dim_Medicine already built in
-- Phase 1 (see Milestone.3.IER.DWH.Excel):
--   FactInventorySnapshot (periodic snapshot: one warehouse lot per day)
--   FactInboundDelivery   (transaction: one shipment line)
--   FactProductionBatch   (accumulating snapshot: one production batch)
-- Surrogate key 0 is the unknown / not-applicable member in every dimension.
-- Foreign keys are verified by pipeline/verify.py rather than declared, because
-- DuckDB blocks UPDATEs on dimension rows referenced by declared foreign keys,
-- and SCD Type 2 must close out old versions in place.

CREATE SEQUENCE IF NOT EXISTS seq_warehouse_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_storage_zone_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_lot_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_plant_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_carrier_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_inventory_context_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_delivery_context_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_production_context_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_inventory_fact_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_delivery_fact_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_production_fact_key START 1;

-- ----------------------------------------------------------- Dim_Warehouse
-- SCD Type 2. Built from the delivery feed, which is the only source carrying
-- the warehouse's city and state; the snapshot feed names the same six
-- warehouses but has no geography. Capacity is NOT here: it is reported per
-- snapshot row and belongs on the fact as a measure.
CREATE TABLE IF NOT EXISTS dim_warehouse (
    WarehouseKey   INTEGER PRIMARY KEY,
    WarehouseID    VARCHAR NOT NULL,
    WarehouseGLN   VARCHAR,
    WarehouseName  VARCHAR,
    City           VARCHAR,
    State          VARCHAR,
    CountryCode    VARCHAR,
    RowHash        VARCHAR NOT NULL,
    EffectiveFrom  DATE NOT NULL,
    EffectiveTo    DATE NOT NULL,
    IsCurrent      BOOLEAN NOT NULL,
    SourceBatchID  BIGINT
);

-- -------------------------------------------------------- Dim_StorageZone
-- SCD Type 2. A zone belongs to one warehouse and has one storage condition
-- ("2-8 C" cold chain or "15-25 C" ambient), which is a property of the zone
-- rather than of the stock sitting in it.
CREATE TABLE IF NOT EXISTS dim_storage_zone (
    StorageZoneKey   INTEGER PRIMARY KEY,
    StorageZoneID    VARCHAR NOT NULL,
    WarehouseID      VARCHAR,
    StorageCondition VARCHAR,
    RowHash          VARCHAR NOT NULL,
    EffectiveFrom    DATE NOT NULL,
    EffectiveTo      DATE NOT NULL,
    IsCurrent        BOOLEAN NOT NULL,
    SourceBatchID    BIGINT
);

-- ----------------------------------------------------------------- Dim_Lot
-- SCD Type 2 machinery applied to attributes that are immutable in practice:
-- a warehouse lot's batch, medicine and expiry date are fixed when the lot is
-- created, so a second version would itself be a data-quality signal.
-- BatchExpiryDate lives here because it is a property of the lot. DaysToExpiry
-- does NOT: it changes with every snapshot and is a fact measure.
CREATE TABLE IF NOT EXISTS dim_lot (
    LotKey                    INTEGER PRIMARY KEY,
    WarehouseLotID            VARCHAR NOT NULL,
    ProductionBatchID         VARCHAR,
    MedicineID                VARCHAR,
    GTIN14                    VARCHAR,
    BatchExpiryDate           DATE,
    InboundShipmentID         VARCHAR,
    InboundShipmentLineNumber INTEGER,
    WarehouseID               VARCHAR,
    RowHash                   VARCHAR NOT NULL,
    EffectiveFrom             DATE NOT NULL,
    EffectiveTo               DATE NOT NULL,
    IsCurrent                 BOOLEAN NOT NULL,
    SourceBatchID             BIGINT
);

-- --------------------------------------------------------------- Dim_Plant
CREATE TABLE IF NOT EXISTS dim_plant (
    PlantKey       INTEGER PRIMARY KEY,
    PlantID        VARCHAR NOT NULL,
    PlantGLN       VARCHAR,
    PlantName      VARCHAR,
    RowHash        VARCHAR NOT NULL,
    EffectiveFrom  DATE NOT NULL,
    EffectiveTo    DATE NOT NULL,
    IsCurrent      BOOLEAN NOT NULL,
    SourceBatchID  BIGINT
);

-- ------------------------------------------------------------- Dim_Carrier
CREATE TABLE IF NOT EXISTS dim_carrier (
    CarrierKey     INTEGER PRIMARY KEY,
    CarrierID      VARCHAR NOT NULL,
    CarrierName    VARCHAR,
    RowHash        VARCHAR NOT NULL,
    EffectiveFrom  DATE NOT NULL,
    EffectiveTo    DATE NOT NULL,
    IsCurrent      BOOLEAN NOT NULL,
    SourceBatchID  BIGINT
);

-- ---------------------------------------------------- Dim_InventoryContext
-- Junk dimension (Type 0): one row per observed combination of the snapshot's
-- status fields and Y/N flags.
CREATE TABLE IF NOT EXISTS dim_inventory_context (
    InventoryContextKey     INTEGER PRIMARY KEY,
    InventoryStatus         VARCHAR,
    WarehouseActivityStatus VARCHAR,
    StockoutFlag            BOOLEAN,
    NearExpiryFlag          BOOLEAN,
    FEFOComplianceFlag      BOOLEAN,
    CycleCountPerformedFlag BOOLEAN,
    ContextNaturalKey       VARCHAR NOT NULL UNIQUE
);

-- ----------------------------------------------------- Dim_DeliveryContext
CREATE TABLE IF NOT EXISTS dim_delivery_context (
    DeliveryContextKey                INTEGER PRIMARY KEY,
    TransportMode                     VARCHAR,
    ShipmentStatus                    VARCHAR,
    ColdChainRequiredFlag             BOOLEAN,
    OnTimeDeliveryFlag                BOOLEAN,
    InFullDeliveryFlag                BOOLEAN,
    OTIFFlag                          BOOLEAN,
    TemperatureMonitoringRequiredFlag BOOLEAN,
    TemperatureExcursionFlag          BOOLEAN,
    ProofOfDeliveryFlag               BOOLEAN,
    DeliveryExceptionReason           VARCHAR,
    EPCISEventType                    VARCHAR,
    ContextNaturalKey                 VARCHAR NOT NULL UNIQUE
);

-- --------------------------------------------------- Dim_ProductionContext
CREATE TABLE IF NOT EXISTS dim_production_context (
    ProductionContextKey  INTEGER PRIMARY KEY,
    DemandSignalSource    VARCHAR,
    PlanningRunType       VARCHAR,
    ManufacturingPriority VARCHAR,
    BatchStatus           VARCHAR,
    QualityTestStatus     VARCHAR,
    DeviationFlag         BOOLEAN,
    DeviationCategory     VARCHAR,
    DelayReason           VARCHAR,
    ContextNaturalKey     VARCHAR NOT NULL UNIQUE
);

-- ------------------------------------------------- FactInventorySnapshot
-- Periodic snapshot. One row per warehouse lot per calendar day, whether or
-- not anything moved. Additivity is NOT uniform across these measures:
--   semi-additive  sum across lots/zones/warehouses/medicines, NEVER across
--                  dates; stock on hand is always "as at" a snapshot date
--   additive       movement during that day; safe to sum over any period
--   non-additive   average or min only
CREATE TABLE IF NOT EXISTS fact_inventory_snapshot (
    InventorySnapshotFactKey   BIGINT PRIMARY KEY,
    SnapshotDateKey            INTEGER NOT NULL,
    ExpiryDateKey              INTEGER,
    MedicineKey                INTEGER NOT NULL,
    WarehouseKey               INTEGER NOT NULL,
    StorageZoneKey             INTEGER NOT NULL,
    LotKey                     INTEGER NOT NULL,
    InventoryContextKey        INTEGER NOT NULL,
    InventorySnapshotID        VARCHAR NOT NULL UNIQUE,  -- degenerate; idempotency key
    InboundShipmentID          VARCHAR,                  -- degenerate (lineage to the delivery fact)
    -- semi-additive
    OpeningQuantityPacks       INTEGER NOT NULL,
    QuarantineQuantityPacks    INTEGER NOT NULL,
    AvailableQuantityPacks     INTEGER NOT NULL,
    ReservedQuantityPacks      INTEGER NOT NULL,
    ClosingQuantityPacks       INTEGER NOT NULL,
    AllocatedBinCapacityPacks  INTEGER NOT NULL,
    WarehouseTotalCapacityPacks INTEGER NOT NULL,
    -- additive
    ReceivedQuantityPacks      INTEGER NOT NULL,
    PutawayQuantityPacks       INTEGER NOT NULL,
    PickedQuantityPacks        INTEGER NOT NULL,
    ShippedQuantityPacks       INTEGER NOT NULL,
    TransferInQuantityPacks    INTEGER NOT NULL,
    TransferOutQuantityPacks   INTEGER NOT NULL,
    DamagedQuantityPacks       INTEGER NOT NULL,
    ExpiredQuantityPacks       INTEGER NOT NULL,
    AdjustmentQuantityPacks    INTEGER NOT NULL,   -- signed
    -- non-additive
    DaysToExpiry               INTEGER NOT NULL,
    CycleCountVariancePacks    INTEGER,            -- signed; only on cycle-count days
    DockToStockHours           DECIMAL(8,3),       -- only on putaway days
    OrderPickingAccuracyPct    DECIMAL(5,2),
    SourceBatchID              BIGINT NOT NULL,
    LoadedAtUTC                TIMESTAMPTZ NOT NULL
);

-- ---------------------------------------------------- FactInboundDelivery
-- Transaction fact: one medicine line within one plant-to-warehouse shipment.
-- ShipmentID alone is not unique (a shipment carries up to three lines), so the
-- grain and the idempotency key are ShipmentID + ShipmentLineNumber.
CREATE TABLE IF NOT EXISTS fact_inbound_delivery (
    InboundDeliveryFactKey  BIGINT PRIMARY KEY,
    DispatchDateKey         INTEGER NOT NULL,
    PromisedDeliveryDateKey INTEGER,
    ActualDeliveryDateKey   INTEGER,
    MedicineKey             INTEGER NOT NULL,
    PlantKey                INTEGER NOT NULL,
    WarehouseKey            INTEGER NOT NULL,
    CarrierKey              INTEGER NOT NULL,
    DeliveryContextKey      INTEGER NOT NULL,
    ShipmentLineKey         VARCHAR NOT NULL UNIQUE,  -- ShipmentID|LineNumber; idempotency key
    ShipmentID              VARCHAR NOT NULL,         -- degenerate
    ShipmentLineNumber      INTEGER NOT NULL,         -- degenerate
    SSCC18                  BIGINT,                   -- degenerate (pallet identifier)
    ManufacturingOrderID    VARCHAR,                  -- degenerate (lineage to production)
    ProductionBatchID       VARCHAR,                  -- degenerate (lineage to lot)
    SealNumber              VARCHAR,                  -- degenerate
    -- additive
    ShippedQuantityPacks    INTEGER NOT NULL,
    ReceivedQuantityPacks   INTEGER NOT NULL,
    DamagedQuantityPacks    INTEGER NOT NULL,
    ShortQuantityPacks      INTEGER NOT NULL,
    FreightCostUSD          DECIMAL(12,2),
    -- non-additive
    DistanceMiles           INTEGER,
    TransitHours            INTEGER,
    FreightCostPerPackUSD   DECIMAL(12,4),
    LeadTimeDays            INTEGER,   -- ActualDeliveryDate - DispatchDate
    DeliveryDelayDays       INTEGER,   -- ActualDeliveryDate - PromisedDeliveryDate (negative = early)
    SourceBatchID           BIGINT NOT NULL,
    LoadedAtUTC             TIMESTAMPTZ NOT NULL
);

-- ---------------------------------------------------- FactProductionBatch
-- Accumulating snapshot: one row per production batch, carrying the whole
-- milestone chain from order to release. The lag measures are the point of
-- this fact type -- they are what an accumulating snapshot exists to report.
CREATE TABLE IF NOT EXISTS fact_production_batch (
    ProductionBatchFactKey    BIGINT PRIMARY KEY,
    OrderDateKey              INTEGER NOT NULL,
    PlannedStartDateKey       INTEGER,
    ActualStartDateKey        INTEGER,
    PlannedCompletionDateKey  INTEGER,
    ActualCompletionDateKey   INTEGER,
    QualitySampleDateKey      INTEGER,
    BatchReleaseDateKey       INTEGER,
    ExpiryDateKey             INTEGER,
    MedicineKey               INTEGER NOT NULL,
    PlantKey                  INTEGER NOT NULL,
    ProductionContextKey      INTEGER NOT NULL,
    ProductionBatchID         VARCHAR NOT NULL UNIQUE,  -- degenerate; idempotency key
    ManufacturingOrderID      VARCHAR NOT NULL,         -- degenerate
    -- additive
    PlannedQuantityPacks      INTEGER NOT NULL,
    ActualQuantityPacks       INTEGER NOT NULL,
    RejectedQuantityPacks     INTEGER NOT NULL,
    ReleasedQuantityPacks     INTEGER NOT NULL,
    SetupHours                DECIMAL(8,3),
    RunHours                  DECIMAL(8,3),
    DowntimeHours             DECIMAL(8,3),
    LaborCostUSD              DECIMAL(14,2),
    MaterialCostUSD           DECIMAL(14,2),
    OverheadCostUSD           DECIMAL(14,2),
    TotalManufacturingCostUSD DECIMAL(14,2),
    -- non-additive
    YieldPct                  DECIMAL(5,2),
    CostPerReleasedPackUSD    DECIMAL(12,4),
    -- accumulating-snapshot lag measures (days; negative = ahead of plan)
    StartDelayDays            INTEGER,
    CompletionDelayDays       INTEGER,
    ProductionCycleDays       INTEGER,
    ReleaseLagDays            INTEGER,
    ShelfLifeAtReleaseDays    INTEGER,
    SourceBatchID             BIGINT NOT NULL,
    LoadedAtUTC               TIMESTAMPTZ NOT NULL
);

-- Unknown members (key 0).
INSERT INTO dim_warehouse (WarehouseKey, WarehouseID, WarehouseName, RowHash,
                           EffectiveFrom, EffectiveTo, IsCurrent)
SELECT 0, 'UNKNOWN', 'Unknown', 'unknown', DATE '1900-01-01', DATE '9999-12-31', TRUE
WHERE NOT EXISTS (SELECT 1 FROM dim_warehouse WHERE WarehouseKey = 0);

INSERT INTO dim_storage_zone (StorageZoneKey, StorageZoneID, StorageCondition, RowHash,
                              EffectiveFrom, EffectiveTo, IsCurrent)
SELECT 0, 'UNKNOWN', 'Unknown', 'unknown', DATE '1900-01-01', DATE '9999-12-31', TRUE
WHERE NOT EXISTS (SELECT 1 FROM dim_storage_zone WHERE StorageZoneKey = 0);

INSERT INTO dim_lot (LotKey, WarehouseLotID, RowHash, EffectiveFrom, EffectiveTo, IsCurrent)
SELECT 0, 'UNKNOWN', 'unknown', DATE '1900-01-01', DATE '9999-12-31', TRUE
WHERE NOT EXISTS (SELECT 1 FROM dim_lot WHERE LotKey = 0);

INSERT INTO dim_plant (PlantKey, PlantID, PlantName, RowHash, EffectiveFrom, EffectiveTo, IsCurrent)
SELECT 0, 'UNKNOWN', 'Unknown', 'unknown', DATE '1900-01-01', DATE '9999-12-31', TRUE
WHERE NOT EXISTS (SELECT 1 FROM dim_plant WHERE PlantKey = 0);

INSERT INTO dim_carrier (CarrierKey, CarrierID, CarrierName, RowHash, EffectiveFrom, EffectiveTo, IsCurrent)
SELECT 0, 'UNKNOWN', 'Unknown', 'unknown', DATE '1900-01-01', DATE '9999-12-31', TRUE
WHERE NOT EXISTS (SELECT 1 FROM dim_carrier WHERE CarrierKey = 0);

INSERT INTO dim_inventory_context (InventoryContextKey, InventoryStatus, ContextNaturalKey)
SELECT 0, 'Unknown', 'unknown'
WHERE NOT EXISTS (SELECT 1 FROM dim_inventory_context WHERE InventoryContextKey = 0);

INSERT INTO dim_delivery_context (DeliveryContextKey, TransportMode, ContextNaturalKey)
SELECT 0, 'Unknown', 'unknown'
WHERE NOT EXISTS (SELECT 1 FROM dim_delivery_context WHERE DeliveryContextKey = 0);

INSERT INTO dim_production_context (ProductionContextKey, BatchStatus, ContextNaturalKey)
SELECT 0, 'Unknown', 'unknown'
WHERE NOT EXISTS (SELECT 1 FROM dim_production_context WHERE ProductionContextKey = 0);