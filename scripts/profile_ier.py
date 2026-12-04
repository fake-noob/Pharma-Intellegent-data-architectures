"""Profile the three IER sources: cardinalities, distinct values, grain checks."""
import pandas as pd
from pathlib import Path

D = Path("/opt/airflow/project/dataset")
pd.set_option("display.width", 200)


def show(name, df, cats, ids, dates):
    print("=" * 78)
    print(f"{name}   rows={len(df):,}  cols={len(df.columns)}")
    print("-" * 78)
    print("ID cardinality:")
    for c in ids:
        if c in df:
            print(f"  {c:<32} {df[c].nunique():>8,} distinct")
    print("\nCategorical values:")
    for c in cats:
        if c not in df:
            continue
        n = df[c].nunique()
        vals = sorted(map(str, df[c].dropna().unique()))
        shown = vals if n <= 12 else vals[:12] + ["..."]
        print(f"  {c:<32} {n:>4} -> {shown}")
    print("\nDates:")
    for c in dates:
        if c in df:
            s = pd.to_datetime(df[c], errors="coerce")
            print(f"  {c:<32} {s.min().date()} .. {s.max().date()}  ({s.nunique():,} distinct)")
    print()


wh = pd.read_csv(D / "04_warehouse_data.csv")
dl = pd.read_csv(D / "03_manufacturer_delivery_data.csv")
mf = pd.read_csv(D / "02_manufacturing_data.csv")

show("04_warehouse_data.csv", wh,
     cats=["StorageCondition", "InventoryStatus", "WarehouseActivityStatus", "SourceSystem",
           "StockoutFlag", "NearExpiryFlag", "FEFOComplianceFlag", "CycleCountPerformedFlag",
           "StorageZoneID", "WarehouseName"],
     ids=["InventorySnapshotID", "WarehouseLotID", "WarehouseID", "StorageZoneID",
          "ProductionBatchID", "MedicineID", "InboundShipmentID"],
     dates=["SnapshotDate", "BatchExpiryDate"])

show("03_manufacturer_delivery_data.csv", dl,
     cats=["TransportMode", "ColdChainRequiredFlag", "ShipmentStatus", "OnTimeDeliveryFlag",
           "InFullDeliveryFlag", "OTIFFlag", "DestinationState", "DestinationCountryCode",
           "OriginPlantName", "CarrierName"],
     ids=["ShipmentID", "OriginPlantID", "DestinationWarehouseID", "CarrierID",
          "ProductionBatchID", "MedicineID"],
     dates=["DispatchDate", "PromisedDeliveryDate", "ActualDeliveryDate"])

show("02_manufacturing_data.csv", mf,
     cats=["BatchStatus", "QualityTestStatus", "DemandSignalSource", "PlanningRunType",
           "ManufacturingPriority"],
     ids=["ManufacturingOrderID", "ProductionBatchID", "PlantID", "MedicineID"],
     dates=["OrderDate", "BatchReleaseDate", "ExpiryDate"])

print("=" * 78)
print("GRAIN AND RELATIONSHIP CHECKS")
print("-" * 78)
g = wh.duplicated(subset=["SnapshotDate", "WarehouseLotID"]).sum()
print(f"04 duplicates on (SnapshotDate, WarehouseLotID): {g:,}   <- must be 0")
print(f"04 rows per lot (avg): {len(wh) / wh['WarehouseLotID'].nunique():.1f}")

orphan_batch = (~wh["ProductionBatchID"].isin(mf["ProductionBatchID"])).sum()
orphan_ship = (~wh["InboundShipmentID"].isin(dl["ShipmentID"])).sum()
print(f"04 rows whose ProductionBatchID is not in 02: {orphan_batch:,}")
print(f"04 rows whose InboundShipmentID is not in 03: {orphan_ship:,}")

dl_orphan = (~dl["ProductionBatchID"].isin(mf["ProductionBatchID"])).sum()
print(f"03 rows whose ProductionBatchID is not in 02: {dl_orphan:,}")

print(f"\n04 one lot sample (all snapshots for one lot):")
lot = wh["WarehouseLotID"].iloc[0]
cols = ["SnapshotDate", "OpeningQuantityPacks", "ReceivedQuantityPacks",
        "ShippedQuantityPacks", "ClosingQuantityPacks", "DaysToExpiry", "InventoryStatus"]
print(wh[wh["WarehouseLotID"] == lot][cols].head(8).to_string(index=False))