-- Phase 3 End-to-End Traceability (EET) mart (DuckDB).
-- Two stars sharing the conformed Dim_Date and Dim_Medicine from Phase 1 and
-- the Dim_Warehouse / Dim_StorageZone / Dim_Lot / Dim_Plant / Dim_Carrier built
-- in Phase 2 (see Milestone.4.EET.DWH.Excel):
--   FactSensorReading (transaction: one IoT reading)
--   FactLotTrace      (accumulating snapshot: one warehouse lot, factory to pharmacy)
-- Surrogate key 0 is the unknown / not-applicable member in every dimension.
-- Foreign keys are verified by pipeline/verify.py rather than declared, for the
-- same reason as Phase 2: DuckDB blocks UPDATEs on referenced dimension rows,
-- and SCD Type 2 must close out old versions in place.

CREATE SEQUENCE IF NOT EXISTS seq_device_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_sensor_context_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_sensor_fact_key START 1;
CREATE SEQUENCE IF NOT EXISTS seq_lot_trace_fact_key START 1;

-- -------------------------------------------------------------- Dim_Device
-- SCD Type 2. A logger is either a warehouse environment probe or a shipment
-- telemetry unit, never both: DeviceType, AssetType and SourceStream move
-- together, so they are attributes of the device rather than of the reading.
CREATE TABLE IF NOT EXISTS dim_device (
    DeviceKey      INTEGER PRIMARY KEY,
    DeviceID       VARCHAR NOT NULL,
    DeviceType     VARCHAR,
    AssetType      VARCHAR,
    SourceStream   VARCHAR,
    RowHash        VARCHAR NOT NULL,
    EffectiveFrom  DATE NOT NULL,
    EffectiveTo    DATE NOT NULL,
    IsCurrent      BOOLEAN NOT NULL,
    SourceBatchID  BIGINT
);

-- ------------------------------------------------------- Dim_SensorContext
-- Junk dimension (Type 0): one row per observed combination of the per-reading
-- status fields and Y/N flags. Only values that vary reading to reading belong
-- here; the device's own attributes stay in Dim_Device.
CREATE TABLE IF NOT EXISTS dim_sensor_context (
    SensorContextKey      INTEGER PRIMARY KEY,
    AlertSeverity         VARCHAR,
    ReadingQuality        VARCHAR,
    DoorOpenFlag          BOOLEAN,
    TemperatureBreachFlag BOOLEAN,
    HumidityBreachFlag    BOOLEAN,
    ThresholdBreachFlag   BOOLEAN,
    LateArrivalFlag       BOOLEAN,
    ContextNaturalKey     VARCHAR NOT NULL UNIQUE
);

-- ------------------------------------------------------ FactSensorReading
-- Transaction fact: one row per sensor reading, at the moment it was taken.
-- Almost every measure is a point observation of a continuous quantity, so it
-- is NON-ADDITIVE: averaging, minimum and maximum are meaningful, a sum is
-- not. BreachReadings exists precisely so that breach *counts* can be summed
-- like any other additive measure.
-- A reading is either in transit (ShipmentID set, WarehouseKey = 0) or in a
-- warehouse zone (WarehouseKey and StorageZoneKey set, ShipmentID NULL).
CREATE TABLE IF NOT EXISTS fact_sensor_reading (
    SensorReadingFactKey  BIGINT PRIMARY KEY,
    EventDateKey          INTEGER NOT NULL,
    IngestionDateKey      INTEGER,
    DeviceKey             INTEGER NOT NULL,
    WarehouseKey          INTEGER NOT NULL,   -- 0 for in-transit readings
    StorageZoneKey        INTEGER NOT NULL,   -- 0 for in-transit readings
    SensorContextKey      INTEGER NOT NULL,
    SensorReadingID       VARCHAR NOT NULL UNIQUE,  -- degenerate; idempotency key
    ShipmentID            VARCHAR,                  -- degenerate (lineage to the delivery fact)
    SSCC18                BIGINT,                   -- degenerate (pallet identifier)
    EventTimestampUTC     TIMESTAMPTZ NOT NULL,
    EventHour             INTEGER NOT NULL,
    EventSequenceNumber   INTEGER,
    -- non-additive point measurements
    TemperatureC          DECIMAL(5,2) NOT NULL,
    RelativeHumidityPct   DECIMAL(5,2) NOT NULL,
    Latitude              DECIMAL(9,6),
    Longitude             DECIMAL(9,6),
    ShockG                DECIMAL(8,3),
    BatteryLevelPct       DECIMAL(5,2),
    SignalStrengthDbm     INTEGER,
    DataLatencySeconds    INTEGER,
    -- the product's own limits, carried on the reading that was judged against them
    StorageMinTempC       INTEGER NOT NULL,
    StorageMaxTempC       INTEGER NOT NULL,
    MaxHumidityPct        INTEGER NOT NULL,
    -- signed distance outside the limits; 0 while the reading is within them
    TempExcursionC        DECIMAL(6,2) NOT NULL,
    HumidityExcursionPct  DECIMAL(6,2) NOT NULL,
    -- additive counters
    BreachReadings        INTEGER NOT NULL,
    SuspectReadings       INTEGER NOT NULL,
    SourceBatchID         BIGINT NOT NULL,
    LoadedAtUTC           TIMESTAMPTZ NOT NULL
);

-- ---------------------------------------------------------- FactLotTrace
-- Accumulating snapshot: one row per warehouse lot, carrying the whole chain
-- from manufacturing order to pharmacy shelf. This is the traceability fact --
-- given a lot, a batch or a pallet it answers where the stock came from, where
-- it went, how long each leg took and whether the cold chain held.
--
-- Unlike the other facts it is REBUILT in place on every load rather than
-- appended to, because its milestones keep moving: a lot acquires its first
-- sale date weeks after it was delivered. That is what an accumulating
-- snapshot is for, and rebuilding is the simplest correct implementation at
-- this grain (one row per lot, not per event).
CREATE TABLE IF NOT EXISTS fact_lot_trace (
    LotTraceFactKey          BIGINT PRIMARY KEY,
    -- milestone date keys, in chain order; NULL means the lot has not reached it
    OrderDateKey             INTEGER,
    CompletionDateKey        INTEGER,
    BatchReleaseDateKey      INTEGER,
    DispatchDateKey          INTEGER,
    DeliveryDateKey          INTEGER,
    PutawayDateKey           INTEGER,
    FirstSaleDateKey         INTEGER,
    LastSaleDateKey          INTEGER,
    ExpiryDateKey            INTEGER,
    -- conformed dimensions
    MedicineKey              INTEGER NOT NULL,
    PlantKey                 INTEGER NOT NULL,
    WarehouseKey             INTEGER NOT NULL,
    CarrierKey               INTEGER NOT NULL,
    LotKey                   INTEGER NOT NULL,
    -- the chain of identifiers, degenerate: this is what a recall is traced on
    WarehouseLotID           VARCHAR NOT NULL UNIQUE,  -- grain; rebuild key
    ProductionBatchID        VARCHAR,
    ManufacturingOrderID     VARCHAR,
    ShipmentID               VARCHAR,
    ShipmentLineNumber       INTEGER,
    SSCC18                   BIGINT,
    -- additive quantities along the chain
    ReleasedQuantityPacks    INTEGER,
    ShippedQuantityPacks     INTEGER,
    ReceivedQuantityPacks    INTEGER,
    DamagedQuantityPacks     INTEGER,
    SoldQuantityPacks        INTEGER,
    ExpiredQuantityPacks     INTEGER,
    -- semi-additive: the latest snapshot's balance, never summed across dates
    ClosingQuantityPacks     INTEGER,
    SaleLines                INTEGER,
    -- accumulating-snapshot lag measures (days between consecutive milestones)
    ReleaseLagDays           INTEGER,   -- completion   -> release
    DispatchLagDays          INTEGER,   -- release      -> dispatch
    TransitDays              INTEGER,   -- dispatch     -> delivery
    PutawayLagDays           INTEGER,   -- delivery     -> putaway
    WarehouseDwellDays       INTEGER,   -- putaway      -> first sale
    TotalChainDays           INTEGER,   -- order        -> first sale
    ShelfLifeAtFirstSaleDays INTEGER,   -- first sale   -> expiry
    ShelfLifeConsumedPct     DECIMAL(5,2),
    -- cold-chain outcome over the lot's own journey
    TransitReadings          INTEGER NOT NULL,
    TransitBreachReadings    INTEGER NOT NULL,
    MaxTransitTempC          DECIMAL(5,2),
    StorageReadings          INTEGER NOT NULL,
    StorageBreachReadings    INTEGER NOT NULL,
    MaxStorageTempC          DECIMAL(5,2),
    ColdChainIntact          BOOLEAN NOT NULL,
    -- how many of the nine milestones above are known, for trace completeness
    MilestonesKnown          INTEGER NOT NULL,
    RebuiltAtUTC             TIMESTAMPTZ NOT NULL
);

-- Unknown members (key 0).
INSERT INTO dim_device (DeviceKey, DeviceID, DeviceType, AssetType, RowHash,
                        EffectiveFrom, EffectiveTo, IsCurrent)
SELECT 0, 'UNKNOWN', 'Unknown', 'Unknown', 'unknown', DATE '1900-01-01', DATE '9999-12-31', TRUE
WHERE NOT EXISTS (SELECT 1 FROM dim_device WHERE DeviceKey = 0);

INSERT INTO dim_sensor_context (SensorContextKey, AlertSeverity, ReadingQuality, ContextNaturalKey)
SELECT 0, 'Unknown', 'Unknown', 'unknown'
WHERE NOT EXISTS (SELECT 1 FROM dim_sensor_context WHERE SensorContextKey = 0);