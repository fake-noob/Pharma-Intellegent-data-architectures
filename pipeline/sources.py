"""Phase 1 and Phase 2 source definitions: expected headers, file patterns and staging tables.

Headers are checked exactly (name and order) at ingestion time so a schema
change in a generated or delivered file fails loudly instead of loading
shifted columns.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


def snake(name: str) -> str:
    """SalesTransactionID -> sales_transaction_id, ICUBeds -> icu_beds, GTIN14 -> gtin14."""
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name)
    return s.lower()


@dataclass(frozen=True)
class Source:
    name: str            # logical source name used in logs and batch records
    file_glob: str       # matches the initial file and later refresh files
    raw_table: str       # Postgres staging table holding text copies of rows
    key_column: str      # source record identifier (CSV header name)
    columns: tuple[str, ...]

    @property
    def raw_columns(self) -> list[str]:
        return [snake(c) for c in self.columns]


MEDICINE = Source(
    name="medicine_master",
    file_glob="01_master_data*.csv",
    raw_table="staging.raw_medicine",
    key_column="MedicineID",
    columns=(
        "MedicineID", "InternalSKU", "GTIN14", "GenericName", "FictionalBrandName",
        "DiseaseCategory", "ICD10Category", "ATCCode", "TherapeuticClass", "DosageForm",
        "Strength", "RouteOfAdministration", "PackSize", "BaseUnitOfMeasure",
        "PrescriptionClass", "ControlledMedicineFlag", "ColdChainFlag", "StorageMinTempC",
        "StorageMaxTempC", "MaxHumidityPct", "ShelfLifeMonths",
        "MinimumRemainingShelfLifeDays", "PrimarySupplierID", "PrimaryPlantID",
        "ManufacturingLeadTimeDays", "StandardBatchSizePacks", "SafetyStockDays",
        "ReorderReviewCycleDays", "UnitManufacturingCostUSD", "WholesalePriceUSD",
        "RecommendedRetailPriceUSD", "ProductStatus", "EffectiveFromDate", "SourceSystem",
    ),
)

SALES = Source(
    name="pharmacy_sales",
    file_glob="05_pharmacy_sales_data*.csv",
    raw_table="staging.raw_sales",
    key_column="SalesTransactionID",
    columns=(
        "SalesTransactionID", "SalesDate", "SalesTimestampUTC", "SalesChannel", "PharmacyID",
        "PharmacyGLN", "PharmacyName", "PharmacyType", "HospitalID", "PharmacyCity",
        "PharmacyState", "CountryCode", "PharmacyOrderID", "PharmacyDeliveryID",
        "PharmacyDeliveryDate", "DeliveryQuantityPacks", "DeliveryOTIFFlag", "WarehouseLotID",
        "SourceWarehouseID", "ProductionBatchID", "MedicineID", "GTIN14", "DiseaseCategory",
        "GenericName", "BatchExpiryDate", "DaysToExpiryAtSale", "QuantitySoldPacks",
        "UnitRetailPriceUSD", "GrossSalesAmountUSD", "DiscountAmountUSD", "NetSalesAmountUSD",
        "SalesTaxUSD", "CostOfGoodsSoldUSD", "GrossMarginUSD", "PromotionCode",
        "PrescriptionRequiredFlag", "PrescriptionID", "CustomerSegment", "PayerType",
        "PaymentMethod", "EcommerceDeliveryStatus", "ReturnFlag", "ReturnedQuantityPacks",
        "SaleStatus", "SourceSystem",
    ),
)

HOSPITAL_DEMAND = Source(
    name="hospital_demand",
    file_glob="06_hospital_demand_data*.csv",
    raw_table="staging.raw_hospital_demand",
    key_column="HospitalDemandRecordID",
    columns=(
        "HospitalDemandRecordID", "DemandMonth", "HospitalID", "HospitalGLN", "HospitalName",
        "HospitalType", "HospitalPharmacyID", "City", "State", "CountryCode", "LicensedBeds",
        "ICUBeds", "AverageOccupancyRatePct", "TraumaLevel", "CatchmentPopulation",
        "MedicineID", "GTIN14", "GenericName", "DiseaseCategory", "ICD10Category",
        "EstimatedDiseaseCases", "DiseaseRelatedAdmissions", "OutpatientEncounters",
        "ForecastDemandPacks", "RequestedQuantityPacks", "ApprovedQuantityPacks",
        "ReceivedQuantityPacks", "EmergencyRequestQuantityPacks", "OpeningStockPacks",
        "DispensedQuantityPacks", "ConsumedQuantityPacks", "WastageQuantityPacks",
        "ClosingStockPacks", "UnfulfilledDemandPacks", "StockoutDays", "ServiceLevelPct",
        "MedicationRequestStatus", "FormularyStatus", "AverageLeadTimeDays",
        "DemandTrendIndex", "SourceSystem",
    ),
)

# ----------------------------------------------------------- Phase 2 (IER)
PRODUCTION_BATCH = Source(
    name="production_batch",
    file_glob="02_manufacturing_data*.csv",
    raw_table="staging.raw_production_batch",
    key_column="ProductionBatchID",
    columns=(
        "ManufacturingOrderID", "ProductionBatchID", "MedicineID", "GTIN14",
        "PlantID", "OrderDate", "DemandSignalSource", "PlanningRunType",
        "ManufacturingPriority", "PlannedStartDate", "PlannedCompletionDate", "ActualStartDate",
        "ActualCompletionDate", "PlannedQuantityPacks", "ActualQuantityPacks", "RejectedQuantityPacks",
        "ReleasedQuantityPacks", "YieldPct", "BatchStatus", "QualityTestStatus",
        "QualitySampleDate", "BatchReleaseDate", "ExpiryDate", "StandardBatchSizePacks",
        "ManufacturingLeadTimeDays", "SetupHours", "RunHours", "DowntimeHours",
        "DelayDays", "DelayReason", "LaborCostUSD", "MaterialCostUSD",
        "OverheadCostUSD", "TotalManufacturingCostUSD", "CostPerReleasedPackUSD", "DeviationFlag",
        "DeviationCategory", "SourceSystem", "RecordCreatedTimestampUTC",
    ),
)

INBOUND_DELIVERY = Source(
    name="inbound_delivery",
    file_glob="03_manufacturer_delivery_data*.csv",
    raw_table="staging.raw_inbound_delivery",
    key_column="ShipmentID",
    columns=(
        "ShipmentID", "ShipmentLineNumber", "SSCC18", "ManufacturingOrderID",
        "ProductionBatchID", "MedicineID", "GTIN14", "OriginPlantID",
        "OriginPlantGLN", "OriginPlantName", "DestinationWarehouseID", "DestinationWarehouseGLN",
        "DestinationWarehouseName", "DestinationCity", "DestinationState", "DestinationCountryCode",
        "CarrierID", "CarrierName", "TransportMode", "ColdChainRequiredFlag",
        "DispatchDate", "PromisedDeliveryDate", "ActualDeliveryDate", "ShipmentStatus",
        "ShippedQuantityPacks", "ReceivedQuantityPacks", "DamagedQuantityPacks", "ShortQuantityPacks",
        "DistanceMiles", "TransitHours", "OnTimeDeliveryFlag", "InFullDeliveryFlag",
        "OTIFFlag", "FreightCostUSD", "FreightCostPerPackUSD", "SealNumber",
        "TemperatureMonitoringRequiredFlag", "TemperatureExcursionFlag", "ProofOfDeliveryFlag",
        "DeliveryExceptionReason", "EPCISEventType", "SourceSystem",
    ),
)

WAREHOUSE_SNAPSHOT = Source(
    name="warehouse_snapshot",
    file_glob="04_warehouse_data*.csv",
    raw_table="staging.raw_warehouse_snapshot",
    key_column="InventorySnapshotID",
    columns=(
        "InventorySnapshotID", "SnapshotDate", "WarehouseLotID", "InboundShipmentID",
        "InboundShipmentLineNumber", "ProductionBatchID", "MedicineID", "GTIN14",
        "WarehouseID", "WarehouseGLN", "WarehouseName", "StorageZoneID",
        "StorageCondition", "BatchExpiryDate", "DaysToExpiry", "InventoryStatus",
        "OpeningQuantityPacks", "ReceivedQuantityPacks", "PutawayQuantityPacks", "QuarantineQuantityPacks",
        "AvailableQuantityPacks", "ReservedQuantityPacks", "PickedQuantityPacks", "ShippedQuantityPacks",
        "TransferInQuantityPacks", "TransferOutQuantityPacks", "DamagedQuantityPacks", "ExpiredQuantityPacks",
        "AdjustmentQuantityPacks", "ClosingQuantityPacks", "StockoutFlag", "NearExpiryFlag",
        "FEFOComplianceFlag", "CycleCountPerformedFlag", "CycleCountVariancePacks", "DockToStockHours",
        "OrderPickingAccuracyPct", "AllocatedBinCapacityPacks", "WarehouseTotalCapacityPacks",
        "WarehouseActivityStatus", "SourceSystem",
    ),
)
# ----------------------------------------------------------- Phase 3 (EET)
IOT_READING = Source(
    name="iot_reading",
    file_glob="07_iot_streaming_data*.csv",
    raw_table="staging.raw_iot_reading",
    key_column="SensorReadingID",
    columns=(
        "SensorReadingID", "DeviceID", "DeviceType", "AssetType",
        "ShipmentID", "SSCC18", "WarehouseID", "StorageZoneID",
        "EventTimestampUTC", "IngestionTimestampUTC", "EventSequenceNumber",
        "TemperatureC", "RelativeHumidityPct", "Latitude", "Longitude",
        "DoorOpenFlag", "ShockG", "BatteryLevelPct", "SignalStrengthDbm",
        "StorageMinTempC", "StorageMaxTempC", "MaxHumidityPct",
        "TemperatureBreachFlag", "HumidityBreachFlag", "ThresholdBreachFlag",
        "AlertSeverity", "ReadingQuality", "DataLatencySeconds",
        "LateArrivalFlag", "SourceStream",
    ),
)


# Load order matters: medicines must be staged before facts are validated
# against them. Within Phase 2, batches precede the shipments that carry them,
# which precede the warehouse lots they become.
PHASE1_SOURCES: tuple[Source, ...] = (MEDICINE, SALES, HOSPITAL_DEMAND)
PHASE2_SOURCES: tuple[Source, ...] = (PRODUCTION_BATCH, INBOUND_DELIVERY, WAREHOUSE_SNAPSHOT)
PHASE3_SOURCES: tuple[Source, ...] = (IOT_READING,)
ALL_SOURCES: tuple[Source, ...] = PHASE1_SOURCES + PHASE2_SOURCES + PHASE3_SOURCES

SOURCES_BY_NAME = {s.name: s for s in ALL_SOURCES}