"""Append the Milestone 4 / Phase 3 (EET) section to the Milestone 3 workbooks.

    python scripts/build_milestone4_workbooks.py

Reads the two Milestone 3 workbooks in the repository root and writes

    Milestone.4.EET.DWH.Excel.xlsx
    Milestone.4.EET.BI.Excel.xlsx

The workbooks are cumulative by design: Milestone 1 documented Phase 1 (SDI),
Milestone 3 added a "MILESTONE 3 - PHASE 2 (IER)" section to every sheet, and
this adds "MILESTONE 4 - PHASE 3 (EET)" in exactly the same shape. Nothing
already in the file is touched; each sheet only grows.

Styling is copied from the Phase 2 rows rather than invented, so the new
section matches the rest of the workbook without hard-coded fonts or fills.
"""
from __future__ import annotations

import sys
from copy import copy
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
DWH_IN = ROOT / "Milestone.3.IER.DWH.Final.4.Excel.xlsx"
BI_IN = ROOT / "Milestone.3.IER.BI.Final.4.Excel.xlsx"
DWH_OUT = ROOT / "Milestone.4.EET.DWH.Excel.xlsx"
BI_OUT = ROOT / "Milestone.4.EET.BI.Excel.xlsx"

BANNER = "MILESTONE 4 - PHASE 3 (EET)"


# ---------------------------------------------------------------------------
# sheet-writing helpers
# ---------------------------------------------------------------------------
def find_row(ws, text: str, col: int = 1) -> int | None:
    """Row number whose cell in `col` starts with `text`."""
    for r in range(1, ws.max_row + 1):
        v = ws.cell(r, col).value
        if isinstance(v, str) and v.strip().startswith(text):
            return r
    return None


def style_from(ws, src_row: int, dst_row: int, cols: int) -> None:
    for c in range(1, cols + 1):
        s = ws.cell(src_row, c)
        d = ws.cell(dst_row, c)
        d._style = copy(s._style)


def write_row(ws, row: int, values: dict[int, str], style_row: int | None, cols: int) -> None:
    if style_row:
        style_from(ws, style_row, row, cols)
    for col, val in values.items():
        ws.cell(row, col).value = val


def banner(ws, row: int, text: str, cols: int, style_row: int | None) -> None:
    write_row(ws, row, {1: text}, style_row, cols)
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=cols)


def image_bottom_row(ws) -> int:
    """Lowest row a floating picture reaches.

    ``ws.max_row`` only counts cells with values, so a sheet whose diagram floats below
    the last populated row reports a max_row well above the picture. On Star.Schema the
    Phase 2 diagram is anchored at row 52 and renders about 42 rows tall, while max_row
    is 49 -- appending at max_row + 2 writes the new section straight underneath it.
    """
    bottom = 0
    for img in getattr(ws, "_images", []):
        anchor = getattr(img, "anchor", None)
        frm = getattr(anchor, "_from", None)
        if frm is None:
            continue
        top = frm.row + 1
        ext = getattr(anchor, "ext", None)
        to = getattr(anchor, "to", None)
        if ext is not None and getattr(ext, "cy", None):
            # EMU -> pixels -> points -> rows at the 15pt default row height
            rows = int((ext.cy / 9525) * 0.75 / 15) + 1
        elif to is not None:
            rows = (to.row + 1) - top
        else:
            rows = 0
        bottom = max(bottom, top + rows)
    return bottom


def start_row(ws) -> int:
    """First free row, clear of both the last populated cell and any floating picture."""
    return max(ws.max_row, image_bottom_row(ws)) + 3


# ---------------------------------------------------------------------------
# content
# ---------------------------------------------------------------------------
BUSINESS_REQ = [
    ("Name of business domain of DWH",
     "Pharmaceutical cold-chain supply - End-to-End Traceability (Phase 3). Same domain as "
     "Phases 1 and 2, now following one unit of stock across the whole of it."),
    ("Name of business process within the domain",
     "Tracing a pack from the manufacturing order that made it, through the pallet that "
     "carried it, the warehouse lot it became and the pharmacy that dispensed it, while an "
     "IoT sensor network reports temperature and humidity every three hours in the warehouse "
     "and continuously in transit. The question the business has to answer under regulation "
     "is 'where did this batch go, and did it stay cold the whole way?'"),
    ("How does this business process run? (show ur knowledge and understanding)",
     "A plant releases a batch and stamps an expiry date on it. The batch is packed onto "
     "pallets, each with an 18-digit GS1 SSCC code, and loaded onto a vehicle. A GPS logger "
     "rides with it and reports temperature, humidity, door state, shock and position until "
     "the delivery is signed for.\n"
     "At the warehouse the pallet is received into a lot and put away in a storage zone. "
     "Monitored zones have their own fixed probe reporting every three hours against that "
     "zone's limits: 2-8 C in a cold room, 15-25 C in an ambient zone.\n"
     "The lot is then picked down into pharmacy deliveries over several weeks. Eventually a "
     "recall, an audit or a patient complaint arrives naming a batch, a lot or a pallet. At "
     "that point somebody has to reconstruct the whole journey out of four separate systems, "
     "plus a sensor stream that was never joined to any of them."),
    ("List of Stakeholders who will use the DWH",
     "Users: quality assurance and regulatory affairs, who own recall and must answer a "
     "regulator in hours, not days; cold-chain and logistics managers, who own the "
     "carriers and the fridges; warehouse managers; supply planners, who care about the "
     "cycle time between milestones; and finance, for the value of stock that cannot be "
     "vouched for."),
    ("How are your competitors faring?\n(those with and without DWH)",
     "No source publishes a competitor's traceability warehouse performance, so this compares "
     "documented organisations with and without integrated serialisation and cold-chain data. "
     "Figures are as reported by each source; the relevance to this project is our own "
     "assessment.\n"
     "Competition is not what drives this; regulation is. The US Drug Supply Chain "
     "Security Act requires interoperable, electronic, package-level traceability, and the EU "
     "Falsified Medicines Directive requires serialisation and verification at dispensing. An "
     "organisation without an integrated trace answers a recall by hand from four systems; one "
     "with it answers from a single query. The gap is in hours against days, and in how much "
     "stock has to be withdrawn because it cannot be ruled out."),
    ("List and Summarize Case Studies with Successful DWH solutions",
     "Results as reported by each source; relevance is our own assessment.\n"
     "1. PHCC Qatar, integrating a fragmented pharmacy network into one supply-chain system. "
     "Relevance: the same conformed-dimension problem we solved in Phase 1, extended here to a "
     "sensor feed that arrives with no medicine key at all.\n"
     "2. Published cold-chain monitoring deployments report that most excursions are short and "
     "recoverable, and that the expensive failure is not the excursion but the inability to say "
     "afterwards which stock it touched. Relevance: this is exactly why FactLotTrace carries a "
     "cold-chain verdict per lot instead of leaving the readings in their own star.\n"
     "3. GS1 serialisation programmes under DSCSA and the FMD. Relevance: the SSCC-18 pallet "
     "code is the join between the sensor stream and the physical goods, and its leading zero "
     "is significant - a point that cost us a real design decision, recorded on this sheet.\n"
     "[TEAM TO EXTEND with the two sources used in Milestones 1 and 3 for continuity.]"),
    ("What are the analytical (OLAP) requirements that the stakeholders expect the DWH to "
     "fulfill?\n\n[One team member can become a stakeholder temporarily]",
     "R1. Given a batch, lot, pallet or shipment, return the whole chain: plant, shipment, "
     "carrier, warehouse, zone, pharmacy deliveries, with every milestone date.\n"
     "R2. For the stock named by R1, how many packs were released, how many are still on hand "
     "and how many have already been dispensed and cannot be recovered.\n"
     "R3. Did the cold chain hold for that stock, in transit and in storage, and if not, by how "
     "much and for how long.\n"
     "R4. Breach rate by warehouse, storage zone and carrier, over time.\n"
     "R5. Cycle time between each pair of consecutive milestones, so delay can be attributed to "
     "a leg and not to the chain as a whole.\n"
     "R6. Where the sensor evidence disagrees with what the carrier's paperwork reported."),
    ("Use AI to find out more and list all standard analytical requirements which were not "
     "specified by stakeholders",
     "Trace completeness as a measure in its own right: how many of the nine milestones are "
     "actually known per lot, so a gap in the chain shows up instead of staying silent.\n"
     "Sensor coverage as a measure: which lots have no environmental evidence at all. Absence "
     "of evidence is not evidence of absence, and a recall decision turns on the difference.\n"
     "Mean kinetic temperature, the pharmaceutical industry's standard summary of a thermal "
     "history. Not implemented: it needs a weighting the source does not supply, and we would "
     "rather report what we can defend.\n"
     "Excursion duration as well as excursion count: three consecutive readings out of limits "
     "is a nine-hour excursion, which matters more than three isolated ones.\n"
     "Shelf life consumed at the point of sale, which turns expiry risk into a chain measure."),
    ("From your searches above, extract all KPIs related to business requirements and global "
     "trends \n(use standard/global KPI names)",
     "Cold-chain breach rate % = SUM(BreachReadings) / SUM(Readings), a ratio of sums.\n"
     "Cold-chain compliance % = lots with no breach / all lots.\n"
     "Order-to-shelf cycle time (days) = first sale date - manufacturing order date.\n"
     "Leg cycle times (days): completion to release, release to dispatch, dispatch to delivery, "
     "delivery to putaway, putaway to first sale.\n"
     "Shelf life consumed at first sale % = (first sale - release) / (expiry - release).\n"
     "Trace completeness = milestones known out of nine.\n"
     "Recall exposure (packs) = packs already dispensed from the matched lots.\n"
     "Recoverable stock (packs) = packs still on hand from the matched lots.\n"
     "Excursion reporting gap = shipments where the sensor saw an excursion and the carrier "
     "reported none."),
    ("The reason I am building the DWH:",
     "Phase 1 can say what sold. Phase 2 can say what is on the shelf and what expires soon. "
     "Neither answers the question a regulator actually asks, which is about one batch: where "
     "did it go, how much of it can we still get back, and can we show it stayed inside its "
     "storage limits from the plant to the patient?\n"
     "Right now that answer is pieced together by hand from four systems, and the sensor feed "
     "that would settle half of it is joined to none of them. This mart makes it one query.\n"
     "It also shows what we cannot prove. Only two of each warehouse's twelve ambient zones "
     "carry a logger, so most ambient stock has no environmental record behind it. We put "
     "that on the dashboard instead of hiding it."),
]

OLTP_XRAY_INTRO = [
    ("The reason I am building the DWH:",
     "Phases 1 and 2 describe what happened at each end of the supply chain, but nothing joins "
     "one unit of stock across all of it, and the IoT sensor stream is not joined to anything "
     "at all. This mart adds the sensor feed and consolidates the existing facts into a single "
     "lot-level trace."),
    ("List of all OLTP tables which will feed the DWH:",
     "Phase 3 source CSV: 07_iot_streaming_data.csv (293,425 rows in the supplied extract). "
     "Consolidated from the warehouse itself instead of re-read from staging: "
     "FactProductionBatch, FactInboundDelivery and FactInventorySnapshot (Phase 2). "
     "Conformed: Dim_Medicine, Dim_Date (Phase 1); Dim_Warehouse, Dim_StorageZone, Dim_Lot, "
     "Dim_Plant, Dim_Carrier (Phase 2). One exception, recorded here because it is a real "
     "design compromise: 05_pharmacy_sales_data.csv is re-read from typed staging for the sale "
     "milestones, because FactSales does not carry WarehouseLotID and backfilling it would mean "
     "reloading half a million rows."),
]

# (sno, oltp table, dim/fact target, attribute, measure, comment)
OLTP_XRAY_ROWS = [
    ("07_iot_streaming_data.csv", "Dim_Device", "DeviceID", "",
     "[NaturalKey] 891 loggers in the supplied extract: 24 fixed zone probes and 867 shipment units"),
    ("", "", "DeviceType", "", "Temperature-humidity logger / Multi-sensor GPS logger"),
    ("", "", "AssetType", "", "WarehouseZone / Shipment - the two never mix on one device"),
    ("", "", "SourceStream", "",
     "MQTT topic. Moves with DeviceType and AssetType, so it is a device attribute, not a reading one"),
    ("", "Dim_Warehouse", "WarehouseID", "",
     "[CONFORMED Dim_Warehouse] blank on in-transit readings, which resolve to key 0 by design"),
    ("", "Dim_StorageZone", "StorageZoneID", "",
     "[CONFORMED Dim_StorageZone] the sensor feed names 10 cold rooms the warehouse feed never "
     "did, so this source EXTENDS the dimension - see the Transform sheet"),
    ("", "Dim_Date", "EventTimestampUTC", "", "[ROLE-PLAYING Dim_Date] the reading's own date"),
    ("", "", "IngestionTimestampUTC", "", "[ROLE-PLAYING Dim_Date] when the stream delivered it"),
    ("", "Dim_SensorContext", "AlertSeverity", "", "Normal (99.6%) / Warning / Critical"),
    ("", "", "ReadingQuality", "", "Valid / Suspect (0.7%)"),
    ("", "", "DoorOpenFlag", "", "Junk member attribute; the usual cause of a short excursion"),
    ("", "", "TemperatureBreachFlag", "", "Junk member attribute"),
    ("", "", "HumidityBreachFlag", "", "Junk member attribute"),
    ("", "", "ThresholdBreachFlag", "",
     "Junk member attribute. Disagrees with its own two components on 320 rows - loaded with a warning"),
    ("", "", "LateArrivalFlag", "", "Junk member attribute; true above 300 seconds of latency"),
    ("", "FactSensorReading", "", "SensorReadingID",
     "[DEGENERATE] source reading id; the idempotency key"),
    ("", "", "", "ShipmentID", "[DEGENERATE] the join to FactInboundDelivery"),
    ("", "", "", "SSCC18", "[DEGENERATE] GS1 pallet code; see the Transform sheet on its leading zero"),
    ("", "", "", "EventSequenceNumber", "[DEGENERATE] the logger's own counter"),
    ("", "", "", "TemperatureC",
     "[NON-ADDITIVE] point observation. Average, min or max only - a sum is meaningless"),
    ("", "", "", "RelativeHumidityPct", "[NON-ADDITIVE] point observation"),
    ("", "", "", "Latitude / Longitude",
     "[NON-ADDITIVE] position fix, 6 decimal places; a 4-place type would move it by 10 m"),
    ("", "", "", "ShockG", "[NON-ADDITIVE] peak shock since the previous reading"),
    ("", "", "", "BatteryLevelPct", "[NON-ADDITIVE] logger health, not product condition"),
    ("", "", "", "SignalStrengthDbm",
     "[NON-ADDITIVE] always negative (-96..-48), so excluded from the non-negative rules"),
    ("", "", "", "DataLatencySeconds", "[NON-ADDITIVE] stream lag; 300 s is the implied SLA"),
    ("", "", "", "StorageMinTempC / StorageMaxTempC / MaxHumidityPct",
     "The limits the reading was judged against, carried on the reading itself"),
    ("", "", "", "TempExcursionC / HumidityExcursionPct",
     "[NON-ADDITIVE] derived: signed distance outside the limits, 0 while inside"),
    ("", "", "", "BreachReadings",
     "[ADDITIVE] derived counter, 1 when ThresholdBreachFlag. Exists so breaches can be summed "
     "when the measurements cannot"),
    ("", "", "", "SuspectReadings", "[ADDITIVE] derived counter for ReadingQuality = Suspect"),
    ("(consolidated from the warehouse)", "FactLotTrace", "", "nine milestone DateKeys",
     "Order, completion, release, dispatch, delivery, putaway, first sale, last sale, expiry"),
    ("", "", "", "six leg durations (days)",
     "[NON-ADDITIVE] per-lot durations; averaged across lots, never summed"),
    ("", "", "", "ReleasedQuantityPacks ... SoldQuantityPacks",
     "[ADDITIVE] at lot grain - one row per lot, so these sum safely across lots"),
    ("", "", "", "ClosingQuantityPacks",
     "[SEMI-ADDITIVE] the latest snapshot balance; summed across lots, never across dates"),
    ("", "", "", "ColdChainIntact",
     "Derived verdict: no breach in transit and none in storage. A lot with no readings is "
     "reported separately as 'no sensor data', never as intact"),
    ("(not loaded)", "", "SSCC18 as printed", "",
     "The 18-digit form with its leading zero is rebuilt in the serving view, not stored twice"),
]

TRANSFORM_ROWS = [
    ("SensorReadingID", "Dimension natural key / degenerate", "TEXT",
     "Trim; reject blanks on required keys",
     "Identifier. Kept on the fact as the degenerate key and the idempotency key."),
    ("DeviceID", "Dim_Device", "TEXT", "Trim; reject blanks on required keys",
     "Natural key of the SCD Type 2 device dimension."),
    ("DeviceType / AssetType / SourceStream", "Dim_Device", "TEXT",
     "Trim and clean; blank becomes NULL",
     "Historised device attributes. They move together, so they describe the logger and not "
     "the reading."),
    ("ShipmentID", "Degenerate on FactSensorReading", "TEXT", "Trim; blank becomes NULL",
     "Blank on 71.7% of rows (warehouse readings). Not required, because a reading is either "
     "in transit or in a zone."),
    ("SSCC18", "Degenerate on FactSensorReading", "BIGINT",
     "Parse as an integer; reject non-numeric",
     "GS1 pallet code, 18 digits WITH A SIGNIFICANT LEADING ZERO. Staged as BIGINT to match the "
     "Phase 2 delivery feed, so the join works; the printed form is rebuilt with lpad(...,18,'0') "
     "in the serving view. Staging it as text on one side only would have broken the join."),
    ("WarehouseID", "Dim_Warehouse", "TEXT", "Trim; blank becomes NULL",
     "Blank on in-transit readings; those resolve to the unknown member, key 0, by design."),
    ("StorageZoneID", "Dim_StorageZone", "TEXT", "Trim; blank becomes NULL",
     "The sensor feed reports 24 zones, 10 of which the Phase 2 warehouse feed never named "
     "because they never held stock. Phase 3 therefore EXTENDS Dim_StorageZone by SCD Type 2 "
     "from this source, deriving StorageCondition from the limits the reading carries "
     "('2-8 C', '15-25 C') - which reproduces the Phase 2 wording exactly, so a zone already in "
     "the dimension keeps its row hash and no spurious version is created."),
    ("EventTimestampUTC", "Dim_Date (event role)", "TIMESTAMPTZ",
     "Parse ISO-8601 with an explicit timezone; derive DateKey and EventHour",
     "Required. The reading's own instant; the calendar date drives every dimension lookup."),
    ("IngestionTimestampUTC", "Dim_Date (ingestion role)", "TIMESTAMPTZ",
     "Parse ISO-8601 with an explicit timezone",
     "Rejected when earlier than the event: a reading cannot arrive before it was taken."),
    ("EventSequenceNumber", "Degenerate", "INTEGER", "Parse integer; reject negatives",
     "The logger's own counter."),
    ("TemperatureC", "FactSensorReading measure", "DECIMAL(5,2)", "Parse numeric; round to 2 dp",
     "Point observation. Required - a reading without a temperature is not a reading."),
    ("RelativeHumidityPct", "FactSensorReading measure", "DECIMAL(5,2)",
     "Parse numeric; reject outside 0-100", "Point observation."),
    ("Latitude / Longitude", "FactSensorReading measure", "DECIMAL(9,6)",
     "Parse numeric; keep 6 decimal places",
     "A 4-place type would round every position fix by up to 10 m, so a decimal type was added "
     "for this feed."),
    ("DoorOpenFlag / TemperatureBreachFlag / HumidityBreachFlag / ThresholdBreachFlag / "
     "LateArrivalFlag", "Dim_SensorContext", "BOOLEAN", "Canonical Y/N only",
     "All five parse cleanly as Y/N in the supplied extract, which was checked before staging: "
     "an unexpected True/False would have rejected every row."),
    ("ShockG", "FactSensorReading measure", "DECIMAL(8,3)", "Parse numeric; reject negatives",
     "Peak shock since the previous reading."),
    ("BatteryLevelPct", "FactSensorReading measure", "DECIMAL(5,2)",
     "Parse numeric; reject outside 0-100", "Logger health."),
    ("SignalStrengthDbm", "FactSensorReading measure", "INTEGER", "Parse integer",
     "Deliberately excluded from the non-negative rules: dBm is always negative, and including "
     "it would have rejected all 293,425 rows."),
    ("StorageMinTempC / StorageMaxTempC / MaxHumidityPct", "FactSensorReading measure", "INTEGER",
     "Parse integer; reject when min > max",
     "The product's own limits, carried on the reading. The breach flags are judged against "
     "these, never against the medicine master."),
    ("AlertSeverity / ReadingQuality", "Dim_SensorContext", "TEXT",
     "Trim and clean; blank becomes NULL",
     "Normal/Warning/Critical and Valid/Suspect. Severity rises exactly when a threshold is "
     "breached - confirmed on every row by a warn rule."),
    ("DataLatencySeconds", "FactSensorReading measure", "INTEGER", "Parse integer; reject negatives",
     "On-time readings top out at 140 s and late ones start at 301 s, so 300 s is the implied "
     "stream SLA and the warn rule uses it."),
    ("TempExcursionC / HumidityExcursionPct", "FactSensorReading measure", "DECIMAL(6,2)",
     "Derived at load: signed distance outside the limits, 0 while inside",
     "Derived, not sourced. Lets a panel rank excursions by severity, not just count them."),
    ("BreachReadings / SuspectReadings", "FactSensorReading measure", "INTEGER",
     "Derived at load: 1 or 0",
     "Additive counters. They exist because the measurements they summarise are not additive."),
    ("(nine milestone dates)", "FactLotTrace", "INTEGER DateKeys",
     "Consolidated from FactProductionBatch, FactInboundDelivery, FactInventorySnapshot and "
     "typed staging for sales",
     "Built from facts the warehouse already held, not from a fresh pass over staging. That is "
     "what makes it a consolidated fact table."),
    ("(six leg durations)", "FactLotTrace", "INTEGER days",
     "Derived at rebuild: difference between consecutive milestone dates",
     "NULL until the lot reaches the later milestone - that is what an accumulating snapshot "
     "looks like before the chain completes."),
    ("ShelfLifeConsumedPct", "FactLotTrace", "DECIMAL(5,2)",
     "(first sale - release) / (expiry - release) * 100, clamped",
     "Clamped so an unusual chain cannot overflow the declared precision and abort the rebuild."),
]

DIM_TABLES = [
    {
        "name": "Dim_Device (SCD Type 2)",
        "pk": "DeviceKey INTEGER (sequence seq_device_key); 0 = unknown member",
        "nk": "DeviceID",
        "rows": [
            ("DeviceKey", "INTEGER", "Type 2", "Device", "Warehouse surrogate key."),
            ("DeviceID", "VARCHAR", "Type 2", "Device", "Natural source key; 984 loggers after two refreshes."),
            ("DeviceType", "VARCHAR", "Type 2", "AssetType > DeviceType > Device",
             "Temperature-humidity logger or multi-sensor GPS logger."),
            ("AssetType", "VARCHAR", "Type 2", "AssetType > Device",
             "WarehouseZone or Shipment. A logger is only ever one of the two."),
            ("SourceStream", "VARCHAR", "Type 2", "Device",
             "MQTT topic. Moves with the two attributes above, which is why all three sit here "
             "and not in the junk dimension."),
            ("RowHash / EffectiveFrom / EffectiveTo / IsCurrent", "mixed", "Type 2 mechanics", "-",
             "Standard SCD Type 2 columns, identical to the Phase 1 and Phase 2 dimensions."),
        ],
    },
    {
        "name": "Dim_SensorContext (junk, Type 0)",
        "pk": "SensorContextKey INTEGER (sequence seq_sensor_context_key); 0 = unknown member",
        "nk": "ContextNaturalKey - the seven attribute values concatenated",
        "rows": [
            ("SensorContextKey", "INTEGER", "Type 0", "-", "Surrogate key; 27 members observed."),
            ("AlertSeverity", "VARCHAR", "Type 0", "Severity",
             "Normal / Warning / Critical."),
            ("ReadingQuality", "VARCHAR", "Type 0", "Quality", "Valid / Suspect."),
            ("DoorOpenFlag", "BOOLEAN", "Type 0", "-", "Usual cause of a short warehouse excursion."),
            ("TemperatureBreachFlag", "BOOLEAN", "Type 0", "-", "Source flag, never recalculated."),
            ("HumidityBreachFlag", "BOOLEAN", "Type 0", "-", "Source flag, never recalculated."),
            ("ThresholdBreachFlag", "BOOLEAN", "Type 0", "-",
             "Source flag. Disagrees with its own two components on 320 of 293,425 rows; those "
             "rows load with a warning instead of being thrown away."),
            ("LateArrivalFlag", "BOOLEAN", "Type 0", "-", "True above 300 seconds of stream latency."),
        ],
    },
    {
        "name": "Dim_StorageZone (CONFORMED, extended in Phase 3)",
        "pk": "StorageZoneKey INTEGER - unchanged from Phase 2",
        "nk": "StorageZoneID",
        "rows": [
            ("(all Phase 2 attributes)", "-", "Type 2", "Warehouse > Zone",
             "Unchanged. Listed here only because Phase 3 adds members to it."),
            ("StorageZoneID", "VARCHAR", "Type 2", "Warehouse > Zone",
             "The sensor feed named 10 cold rooms the warehouse feed never did, because those "
             "rooms never held stock. Phase 3 conforms them in from this second source."),
            ("StorageCondition", "VARCHAR", "Type 2", "Condition > Zone",
             "Derived from the limits the reading carries, which reproduces the Phase 2 wording "
             "exactly, so an existing zone keeps its row hash and gains no spurious version."),
        ],
    },
    {
        "name": "Dim_Vehicle - NOT BUILT (decision recorded)",
        "pk": "n/a",
        "nk": "n/a",
        "rows": [
            ("(no vehicle identifier exists)", "-", "-", "-",
             "The project plan names Dim_Vehicle for this phase, but the supplied dataset "
             "carries no vehicle identifier anywhere: 03_manufacturer_delivery_data.csv has "
             "CarrierID, CarrierName and TransportMode but no registration, trailer or asset "
             "number, and 07_iot_streaming_data.csv has DeviceID and nothing else about the "
             "vehicle it is riding in."),
            ("(what plays its role instead)", "-", "-", "-",
             "A shipment's telemetry logger is one-to-one with the vehicle for that journey - "
             "867 loggers across 867 monitored shipments in the supplied extract - so "
             "Dim_Device carries the vehicle grain, and Dim_Carrier carries the level the "
             "business can actually act on. The in-transit excursion heatmap is therefore "
             "drawn by carrier, not by vehicle."),
            ("(why not a stub dimension)", "-", "-", "-",
             "A Dim_Vehicle populated from DeviceID would be a second name for Dim_Device with "
             "no attribute of its own, and a dimension that adds no attribute adds no analysis. "
             "Recording the gap is more useful than filling it with a synonym. If a vehicle "
             "master is ever supplied, Dim_Device already holds the foreign key it would hang "
             "off."),
        ],
    },
    {
        "name": "Conformed dimensions reused unchanged",
        "pk": "-",
        "nk": "-",
        "rows": [
            ("Dim_Date", "-", "Type 0", "-",
             "Role-played twice more in Phase 3 (event, ingestion) and nine times on FactLotTrace."),
            ("Dim_Medicine", "-", "Type 2", "-",
             "Reached through the lot, not from the reading: a sensor reading carries no MedicineID."),
            ("Dim_Warehouse / Dim_Lot / Dim_Plant / Dim_Carrier", "-", "Type 2", "-",
             "Reused exactly as built in Phase 2. Phase 3 adds no attributes to any of them."),
        ],
    },
]

FACT_TABLES = [
    {
        "name": "FactSensorReading",
        "head": [
            ("Grain:", "One IoT sensor reading, at the instant it was taken."),
            ("Type:", "Transactional fact."),
            ("Primary/Surrogate Key",
             "SensorReadingFactKey BIGINT (sequence seq_sensor_fact_key); UNIQUE(SensorReadingID)."),
            ("Partitioning:",
             "By load order, not declarative. Rows are inserted in EventTimestampUTC order so "
             "DuckDB's zone maps prune date-range scans. EventDateKey by month is the partition "
             "key if this is ever moved to an engine that partitions."),
            ("Indexing:",
             "Unique index on SensorReadingID. That is what makes a reload idempotent. No FK "
             "indexes: columnar scans with zone maps do not need them at this size, and "
             "pipeline/verify.py checks FK integrity instead."),
            ("Source / rows:",
             "07_iot_streaming_data   |   293,425 baseline, 336,669 after two refreshes"),
            ("Notes:",
             "ALMOST EVERY MEASURE IS NON-ADDITIVE. A temperature or a humidity is a point "
             "observation of a continuous quantity: averaging, minimum and maximum are "
             "meaningful, a sum is not. BreachReadings and SuspectReadings exist precisely so "
             "that counts CAN be summed. A reading is either in transit (ShipmentID set, "
             "WarehouseKey 0) or in a storage zone (WarehouseKey and StorageZoneKey set, "
             "ShipmentID null); the two never mix, and a row with neither is quarantined."),
        ],
        "rows": [
            ("SensorReadingFactKey", "BIGINT", "N", "Non", "N", "Warehouse-generated",
             "Surrogate primary key."),
            ("EventDateKey", "INTEGER NOT NULL", "Y", "Non", "N", "07: EventTimestampUTC",
             "Required FK to role-playing Dim_Date."),
            ("IngestionDateKey", "INTEGER", "Y", "Non", "N", "07: IngestionTimestampUTC",
             "FK to the same Dim_Date; supports stream-latency analysis."),
            ("DeviceKey", "INTEGER NOT NULL", "Y", "Non", "N", "07: DeviceID",
             "FK to Dim_Device as of the reading's own date."),
            ("WarehouseKey", "INTEGER NOT NULL", "Y", "Non", "N", "07: WarehouseID",
             "FK to Dim_Warehouse. 0 on in-transit readings, which is correct and not a failure."),
            ("StorageZoneKey", "INTEGER NOT NULL", "Y", "Non", "N", "07: StorageZoneID",
             "FK to Dim_StorageZone. 0 on in-transit readings."),
            ("SensorContextKey", "INTEGER NOT NULL", "Y", "Non", "N", "07: status and flag columns",
             "FK to the Dim_SensorContext junk dimension."),
            ("SensorReadingID", "VARCHAR NOT NULL", "N", "Non", "Y", "07: SensorReadingID",
             "Degenerate; unique, and the idempotency key."),
            ("ShipmentID", "VARCHAR", "N", "Non", "Y", "07: ShipmentID",
             "Degenerate; the join to FactInboundDelivery and the whole transit half of the trace."),
            ("SSCC18", "BIGINT", "N", "Non", "Y", "07: SSCC18",
             "Degenerate GS1 pallet code. Leading zero rebuilt in the serving view."),
            ("EventTimestampUTC", "TIMESTAMPTZ NOT NULL", "N", "Non", "N", "07: EventTimestampUTC",
             "Retained for sub-daily analysis; the grain is the instant, not the day."),
            ("EventHour", "INTEGER NOT NULL", "N", "Non", "N", "derived",
             "Hour of day, for time-of-day excursion patterns."),
            ("EventSequenceNumber", "INTEGER", "N", "Non", "Y", "07: EventSequenceNumber",
             "The logger's own counter."),
            ("TemperatureC", "DECIMAL(5,2) NOT NULL", "N", "Non", "N", "07: TemperatureC",
             "NON-ADDITIVE point observation. Never sum."),
            ("RelativeHumidityPct", "DECIMAL(5,2) NOT NULL", "N", "Non", "N", "07: RelativeHumidityPct",
             "NON-ADDITIVE point observation."),
            ("Latitude / Longitude", "DECIMAL(9,6)", "N", "Non", "N", "07: Latitude, Longitude",
             "NON-ADDITIVE. We kept all six decimal places on purpose."),
            ("ShockG", "DECIMAL(8,3)", "N", "Non", "N", "07: ShockG",
             "NON-ADDITIVE peak since the previous reading."),
            ("BatteryLevelPct", "DECIMAL(5,2)", "N", "Non", "N", "07: BatteryLevelPct",
             "NON-ADDITIVE logger health."),
            ("SignalStrengthDbm", "INTEGER", "N", "Non", "N", "07: SignalStrengthDbm",
             "NON-ADDITIVE; always negative."),
            ("DataLatencySeconds", "INTEGER", "N", "Non", "N", "07: DataLatencySeconds",
             "NON-ADDITIVE stream lag."),
            ("StorageMinTempC / StorageMaxTempC / MaxHumidityPct", "INTEGER NOT NULL", "N", "Non",
             "N", "07: storage limit columns",
             "The limits this reading was judged against, carried on the reading itself."),
            ("TempExcursionC / HumidityExcursionPct", "DECIMAL(6,2) NOT NULL", "N", "Non", "N",
             "derived", "Signed distance outside the limits; 0 while inside."),
            ("BreachReadings", "INTEGER NOT NULL", "N", "Fully", "N", "derived",
             "ADDITIVE counter. The only honest way to total breaches when the measurements "
             "cannot be summed."),
            ("SuspectReadings", "INTEGER NOT NULL", "N", "Fully", "N", "derived",
             "ADDITIVE counter for ReadingQuality = Suspect."),
        ],
    },
    {
        "name": "FactLotTrace",
        "head": [
            ("Grain:", "One warehouse lot - the unit that physically travels."),
            ("Type:", "ACCUMULATING SNAPSHOT (also a consolidated fact table)."),
            ("Primary/Surrogate Key",
             "LotTraceFactKey BIGINT (sequence seq_lot_trace_fact_key); UNIQUE(WarehouseLotID)."),
            ("Partitioning:", "None. 1,032 rows; the table is read whole by every panel."),
            ("Indexing:",
             "Unique on WarehouseLotID, which is both the grain and the rebuild key."),
            ("Source / rows:",
             "Consolidated from FactProductionBatch, FactInboundDelivery, "
             "FactInventorySnapshot, FactSensorReading and typed staging for sales   |   "
             "1,032 lots"),
            ("Notes:",
             "REBUILT IN PLACE on every load instead of appended to, because an accumulating "
             "snapshot's milestones keep moving: a lot delivered in March acquires its first "
             "sale date in May, and the row describing it has to change. It is built from facts "
             "the warehouse already held, not from a fresh pass over staging. That is what makes it a "
             "consolidated fact table. Quantities are additive across lots because the grain is "
             "the lot; ClosingQuantityPacks is the latest balance and is semi-additive."),
        ],
        "rows": [
            ("LotTraceFactKey", "BIGINT", "N", "Non", "N", "Warehouse-generated", "Surrogate key."),
            ("OrderDateKey ... ExpiryDateKey (nine)", "INTEGER", "Y", "Non", "N",
             "Phase 2 facts + staged sales",
             "Nine role-playing FKs to Dim_Date, in chain order. NULL means the lot has not "
             "reached that milestone - the defining property of an accumulating snapshot."),
            ("MedicineKey / PlantKey / WarehouseKey / CarrierKey / LotKey", "INTEGER NOT NULL",
             "Y", "Non", "N", "Phase 2 facts", "FKs to the conformed Phase 1 and Phase 2 dimensions."),
            ("WarehouseLotID", "VARCHAR NOT NULL", "N", "Non", "Y", "Dim_Lot",
             "Degenerate; the grain and the rebuild key."),
            ("ProductionBatchID / ManufacturingOrderID / ShipmentID / ShipmentLineNumber / SSCC18",
             "mixed", "N", "Non", "Y", "Phase 2 facts",
             "The identifier chain. This is what a recall is actually traced on."),
            ("ReleasedQuantityPacks", "INTEGER", "N", "Fully", "N", "FactProductionBatch",
             "Additive across lots."),
            ("ShippedQuantityPacks / ReceivedQuantityPacks / DamagedQuantityPacks", "INTEGER",
             "N", "Fully", "N", "FactInboundDelivery", "Additive across lots."),
            ("SoldQuantityPacks / SaleLines", "INTEGER", "N", "Fully", "N", "staging.stg_sales",
             "Additive. The recall exposure: packs already dispensed cannot be recovered."),
            ("ExpiredQuantityPacks", "INTEGER", "N", "Fully", "N", "FactInventorySnapshot",
             "Additive across lots."),
            ("ClosingQuantityPacks", "INTEGER", "N", "Semi", "N", "FactInventorySnapshot",
             "SEMI-ADDITIVE: the latest snapshot balance. Sum across lots on one date, never "
             "across dates. The recoverable stock in a recall."),
            ("ReleaseLagDays / DispatchLagDays / TransitDays / PutawayLagDays / "
             "WarehouseDwellDays / TotalChainDays", "INTEGER", "N", "Non", "N", "derived",
             "NON-ADDITIVE per-lot durations. Averaged across lots, never summed. Each leg is "
             "separate, so a delay lands on a leg and not on the chain as a whole."),
            ("ShelfLifeAtFirstSaleDays / ShelfLifeConsumedPct", "INTEGER / DECIMAL(5,2)",
             "N", "Non", "N", "derived", "NON-ADDITIVE. Turns expiry risk into a chain measure."),
            ("TransitReadings / TransitBreachReadings / StorageReadings / StorageBreachReadings",
             "INTEGER NOT NULL", "N", "Fully", "N", "FactSensorReading",
             "Additive counters rolled up from the sensor star. Storage readings are matched "
             "through a zone-day aggregate over the lot's own dwell window."),
            ("MaxTransitTempC / MaxStorageTempC", "DECIMAL(5,2)", "N", "Non", "N",
             "FactSensorReading", "NON-ADDITIVE worst observed temperature on the lot's journey."),
            ("ColdChainIntact", "BOOLEAN NOT NULL", "N", "Non", "N", "derived",
             "No breach in transit and none in storage. A lot with no readings at all is "
             "reported as 'no sensor data' on the dashboard, never as intact."),
            ("MilestonesKnown", "INTEGER NOT NULL", "N", "Fully", "N", "derived",
             "How many of the nine milestones are known. Trace completeness as a measure, so a "
             "gap in the chain shows up instead of staying silent."),
        ],
    },
]

STAR_SCHEMA = (
    "PHASE 3 EET MART - two stars joined to the Phase 1 and Phase 2 conformed dimensions\n\n"
    "Star 1  FactSensorReading (transaction: one IoT reading)\n"
    "        <- Dim_Date (event role, ingestion role)\n"
    "        <- Dim_Device (SCD Type 2: logger, its type and its MQTT topic)\n"
    "        <- Dim_Warehouse (conformed, Phase 2)        [0 on in-transit readings]\n"
    "        <- Dim_StorageZone (conformed, EXTENDED here) [0 on in-transit readings]\n"
    "        <- Dim_SensorContext (junk: severity, quality, four Y/N flags)\n"
    "        degenerate: SensorReadingID, ShipmentID, SSCC18, EventSequenceNumber\n\n"
    "Star 2  FactLotTrace (accumulating snapshot: one warehouse lot, factory to shelf)\n"
    "        <- Dim_Date x 9 role-playing (order, completion, release, dispatch,\n"
    "           delivery, putaway, first sale, last sale, expiry)\n"
    "        <- Dim_Medicine (conformed, Phase 1)\n"
    "        <- Dim_Plant, Dim_Carrier, Dim_Warehouse, Dim_Lot (conformed, Phase 2)\n"
    "        degenerate: WarehouseLotID, ProductionBatchID, ManufacturingOrderID,\n"
    "           ShipmentID, ShipmentLineNumber, SSCC18\n\n"
    "The two stars meet on the degenerate ShipmentID and, for storage, on\n"
    "(WarehouseKey, StorageZoneKey, EventDateKey) rolled up to zone-day before the join.\n"
    "FactLotTrace is a CONSOLIDATED fact table: it is built from FactProductionBatch,\n"
    "FactInboundDelivery, FactInventorySnapshot and FactSensorReading - facts already in\n"
    "the warehouse - plus one lot-level aggregate of staged sales, because FactSales does\n"
    "not carry WarehouseLotID.\n\n"
    "Serving layer built on the two stars:\n"
    "  agg_coldchain_hourly  - the plan's hourly thermal exposure table, event date x hour\n"
    "                          x zone (storage) or x carrier (transit). The hour is the\n"
    "                          natural bucket because the zone loggers report three-hourly.\n"
    "  agg_coldchain_daily   - the same roll-up at date grain, for the trends\n"
    "  agg_coldchain_shipment- one row per shipment, sensor against carrier paperwork\n"
    "  agg_lot_trace         - FactLotTrace flattened; the recall lookup reads this\n"
    "  agg_chain_cycle_month - release month x medicine x warehouse cycle times\n\n"
    "[TEAM: paste the rendered diagram here, as in Milestones 1 and 3.]"
)

STAR_QUERIES = [
    ("R1 + R2. Given a batch, lot, pallet or shipment, what is the whole chain, how many packs "
     "have already been dispensed, and how many are still on the shelf?",
     "agg_lot_trace, one row per lot, flattened from FactLotTrace x Dim_Medicine x Dim_Plant x "
     "Dim_Warehouse x Dim_Carrier x Dim_Date (nine roles). Free-text match on any of the five "
     "identifiers. SoldQuantityPacks is the unrecoverable exposure; ClosingQuantityPacks is "
     "what a recall can still intercept, read as at the latest snapshot."),
    ("R3 + R6. For that stock, did the cold chain hold in transit and in storage, and where does "
     "the sensor disagree with the carrier's paperwork?",
     "agg_lot_trace for the per-lot verdict, and agg_coldchain_shipment for the comparison: "
     "FactSensorReading rolled up per shipment and matched to FactInboundDelivery's own "
     "TemperatureExcursionFlag. The disagreement runs one way only - 301 shipments where the "
     "sensor saw an excursion and the paperwork reported none, and none the other way."),
    ("R4. What is the breach rate by warehouse, storage zone and carrier, and is it moving?",
     "agg_coldchain_daily at event date x warehouse x zone, and agg_coldchain_shipment by "
     "carrier. Every rate is SUM(BreachReadings)/SUM(Readings), a ratio of sums, because the "
     "measurements behind it are point observations and cannot be averaged across zones of "
     "different sizes."),
    ("R5. Where do the 35.8 days from manufacturing order to pharmacy shelf actually go?",
     "agg_chain_cycle_month, release month x medicine x warehouse, with each leg averaged "
     "separately: completion to release 4.4 days, release to dispatch 4.0, dispatch to delivery "
     "2.3, delivery to putaway 0.0, putaway to first sale 4.9. Averaging each leg separately is "
     "what makes the delay attributable; a single end-to-end number is not actionable."),
]

KPI_CONTRACTS = [
    ("Breach rate %", "Cold chain", "SUM(BreachReadings) / SUM(Readings)",
     "Over whatever the filters select, never per row", "No - ratio of sums", "NULL",
     "FactSensorReading.BreachReadings",
     "Each reading covers about three hours, so this is close to the share of time out of "
     "limits. The temperatures themselves are point observations and are never summed."),
    ("Breach readings", "Cold chain", "SUM(BreachReadings)", "Any level", "Yes", "n/a",
     "FactSensorReading.BreachReadings",
     "An additive counter added at load time, so breaches can be totalled when the "
     "measurements behind them cannot."),
    ("Critical alerts", "Cold chain", "COUNT rows WHERE AlertSeverity = 'Critical'",
     "Any level", "Yes", "n/a", "Dim_SensorContext.AlertSeverity",
     "Severity rises exactly when a threshold is breached; a warn rule confirms this on every row."),
    ("Worst temperature", "Cold chain", "MAX(TemperatureC)", "Over the selection",
     "No - never sum or average a maximum", "n/a", "FactSensorReading.TemperatureC",
     "Against limits of 8 C for a cold room and 25 C for an ambient zone, which are carried on "
     "the reading itself."),
    ("Zones monitored", "Cold chain", "COUNT(DISTINCT StorageZoneID)", "Over the selection",
     "No", "n/a", "Dim_StorageZone",
     "24 of 84 zones carry a logger. Stated on the dashboard on purpose: most ambient stock has "
     "no environmental evidence behind it."),
    ("Excursions the paperwork missed", "Cold chain",
     "COUNT shipments WHERE (BreachReadings > 0) <> ReportedExcursionFlag",
     "Per shipment, then counted", "Yes", "n/a",
     "FactSensorReading.BreachReadings, FactInboundDelivery.TemperatureExcursionFlag",
     "301 shipments after two refreshes, and zero in the other direction: the carrier's "
     "paperwork only ever under-reports."),
    ("Order to shelf (days)", "Lot journey", "AVG(TotalChainDays)",
     "Averaged across lots that reached a sale", "No - a duration, never summed", "NULL",
     "FactLotTrace.TotalChainDays",
     "35.8 days. Left unitless on the tile because Grafana's duration unit rescales it to "
     "'5.1 weeks', which hides the number the five legs add up to."),
    ("Leg cycle times (days)", "Lot journey",
     "AVG of each of ReleaseLag, DispatchLag, Transit, PutawayLag, WarehouseDwell",
     "Each leg averaged separately across lots", "No", "NULL",
     "FactLotTrace", "Averaging each leg separately is what makes a delay attributable."),
    ("Reached a pharmacy %", "Lot journey",
     "COUNT(lots with FirstSaleDate) / COUNT(lots)", "Over the selection", "No - ratio of counts",
     "NULL", "FactLotTrace.FirstSaleDateKey", "92.6%. The rest are still in the warehouse."),
    ("Cold chain intact %", "Lot journey",
     "COUNT(lots WHERE ColdChainIntact) / COUNT(lots)", "Over the selection", "No", "NULL",
     "FactLotTrace.ColdChainIntact",
     "A lot with no sensor coverage counts as intact here, which overstates it. The trace "
     "lookup reports those lots as 'no sensor data' instead, and the completeness tile says "
     "how often it happens."),
    ("Shelf life used at sale %", "Lot journey",
     "AVG((FirstSale - Release) / (Expiry - Release) * 100)", "Per lot, then averaged", "No",
     "NULL (release and expiry equal)", "FactLotTrace.ShelfLifeConsumedPct",
     "1.3%. Clamped at load so an unusual chain cannot overflow the declared precision."),
    ("Trace completeness", "Lot journey", "AVG(MilestonesKnown)", "Averaged across lots",
     "No", "n/a", "FactLotTrace.MilestonesKnown",
     "8.9 of 9. Shows the gaps in the chain instead of hiding them."),
    ("Packs sold (recall exposure)", "Trace lookup", "SUM(SoldQuantityPacks)",
     "Across the matched lots", "Yes", "n/a", "FactLotTrace.SoldQuantityPacks",
     "Units already dispensed. In a recall these cannot be taken back off a shelf."),
    ("Packs still on hand (recoverable)", "Trace lookup", "SUM(ClosingQuantityPacks)",
     "Across the matched lots, as at the latest snapshot", "SEMI - across lots on one date, "
     "never across dates", "n/a", "FactLotTrace.ClosingQuantityPacks",
     "The stock a recall can still intercept. Summing this across dates would count the same "
     "packs once per day."),
    ("Pharmacy deliveries", "Trace lookup", "SUM(SaleLines)", "Across the matched lots", "Yes",
     "n/a", "FactLotTrace.SaleLines",
     "The number of separate dispensing events a recall notice would have to reach."),
    ("Thermal exposure (degrees C)", "Cold chain", "SUM(ABS(TempExcursionC))",
     "Per hour x zone, then summed over the selection", "Yes", "n/a",
     "FactSensorReading.TempExcursionC",
     "How far outside its limits a zone sat. Summed, not averaged: two readings 5 C "
     "out are twice the exposure of one. Multiply by the sensor interval - three hours in "
     "storage - to read it as degree-hours."),
    ("Stream throughput (readings/sec)", "Streaming ingestion",
     "SUM(rows_loaded) / SUM(duration_seconds)", "Over the selected batches",
     "No - ratio of sums", "NULL", "staging.ingest_batch",
     "A ratio of sums, not an average of per-batch rates, which would let a tiny batch "
     "outweigh a large one."),
    ("End-to-end latency (s)", "Streaming ingestion", "AVG(DataLatencySeconds); p95 for the tail",
     "Per reading, then averaged", "No", "n/a", "staging.stg_iot_reading.data_latency_seconds",
     "The source's own event-to-commit lag, carried on every row. Deliberately NOT added to "
     "the pipeline's file-load duration: the two measure different hops and a sum would be "
     "meaningless."),
    ("Malformed / dropped records", "Streaming ingestion",
     "SUM(rows_malformed) + COUNT(dq_issue WHERE severity = 'reject')", "Across all IoT batches",
     "Yes", "n/a", "staging.ingest_batch, staging.dq_issue",
     "Zero is the expected value for this feed. Rows that only trip a warn rule are loaded "
     "and counted separately - discarding them would hide a failing sensor."),
    ("Late arrivals", "Streaming ingestion", "COUNT WHERE LateArrivalFlag",
     "Any level", "Yes", "n/a", "staging.stg_iot_reading.late_arrival_flag",
     "The flag turns on above 300 s, confirmed against the data: on-time readings top out at "
     "140 s and late ones start at 301 s, with nothing in between."),
]

BI_DYNAMICS = [
    ("List your stakeholders (Same as DAWH):",
     "Same people as the DWH, plus regulatory affairs. Who looks at what:\n\n"
     "Quality assurance and regulatory affairs - the traceability lookup, whenever a recall, "
     "complaint or audit arrives. This is the dashboard that has a deadline attached to it.\n"
     "Cold-chain and logistics managers - cold-chain performance, weekly, and whenever a "
     "carrier is up for review.\n"
     "Supply planners - the lot journey, monthly, for where the cycle time goes.\n"
     "Warehouse managers - the zone breakdown on the cold-chain dashboard."),
    ("Which problem will your dashboard solve?",
     "A regulator, a hospital or a patient names a batch. We then have hours - not days - to "
     "say where that batch went, how much has already been dispensed, and whether it stayed "
     "inside its storage limits.\n"
     "At the moment that means pulling four systems together by hand. The sensor feed that "
     "would settle the cold-chain half of it is joined to none of them. Phase 1 knows what "
     "sold; Phase 2 knows what is on the shelf; neither can follow one pallet.\n"
     "There is a second problem, quieter and more expensive. Nobody can see where the 36 days "
     "between the manufacturing order and the pharmacy shelf go. So nobody can shorten them."),
    ("Turn this problem into a business question",
     "1. Given a batch, lot or pallet, where did the stock go, how much has been dispensed, and "
     "how much can we still intercept?\n"
     "2. Did the cold chain hold for that stock - in the vehicle and in the warehouse - and if "
     "not, by how much?\n"
     "3. Where do the 36 days from order to shelf go, and which leg is worth attacking?"),
    ("Google Images: Paste images of dashboards which solve similar problems",
     "[TEAM TO PASTE] - two or three. Search terms that worked: 'pharmaceutical cold chain "
     "monitoring dashboard', 'supply chain traceability recall dashboard', 'GDP temperature "
     "excursion dashboard'.\n\n"
     "What we noticed: the good ones put the search box first, because the user arrives with an "
     "identifier already in hand and does not want to filter their way to it. The weak ones "
     "lead with a map, which looks impressive and answers nothing."),
    ("Your Analysis? (facts/dimensions etc.)",
     "Dashboard 1 (cold chain) reads agg_coldchain_daily at event date x warehouse x zone, and "
     "agg_coldchain_shipment at shipment grain. FactSensorReading itself is NOT published: at "
     "336,669 rows it is the Phase 3 equivalent of FactSales, and the aggregates serve every "
     "panel.\n\n"
     "Dashboards 2 and 3 read agg_lot_trace and agg_chain_cycle_month, both flattened from "
     "FactLotTrace. At 1,032 rows the lot trace is published whole, because the recall lookup "
     "needs row-level detail and cannot work from an aggregate.\n\n"
     "Dimensions: Dim_Device, Dim_SensorContext, Dim_Warehouse, Dim_StorageZone, Dim_Medicine, "
     "Dim_Plant, Dim_Carrier, Dim_Lot, and Dim_Date role-played eleven ways across the two stars."),
    ("AI: Give your data points to AI, your business question, and your business guardrails - "
     "ask it to generate a simple, interactive dashboard according to UX and standard BI "
     "principles.",
     "The guardrails we gave it were the ones this data actually needs:\n\n"
     "\"Temperature and humidity are point observations. Average them, take a min or a max, "
     "but do not sum them. Breach counts come from a separate additive counter. Every "
     "percentage is a ratio of sums. The lot trace is an accumulating snapshot at lot grain, "
     "so quantities sum across lots, but the closing balance is semi-additive and has to be "
     "read as at a date. A lot with no sensor readings is not a compliant lot. It is an "
     "unknown one, and it must look different from a compliant one on screen.\""),
    ("Your Analysis? (facts/dimensions etc.)",
     "It got two things wrong, and both were worth the argument.\n\n"
     "First it wanted 'average temperature across the warehouse network' as a headline tile. "
     "That averages a 2-8 C cold room with a 15-25 C ambient zone. The answer is inside "
     "neither range. Every temperature panel is now split by storage condition.\n\n"
     "Then it treated a lot with no sensor readings as compliant, because zero breaches over "
     "zero readings looks like a clean record. This was the dangerous one. It would certify "
     "stock nobody ever measured. The trace lookup now shows 'no sensor data' as a third "
     "verdict in its own right.\n\n"
     "It was right about the layout: tiles in one row across the top, the search box above "
     "everything on the recall page, worst-first ordering in every table."),
    ("KPIs you will use on your dashboard",
     "Cold chain: readings monitored, breach readings, breach rate %, critical alerts, zones "
     "monitored, worst temperature; then shipments with telemetry, shipments with an excursion, "
     "excursions the paperwork missed, packs on those shipments, worst transit temperature, "
     "hardest knock; plus the two excursion heatmaps and the carrier table (OTIF %, freight "
     "cost per pack, breach %, unreported excursions).\n\n"
     "Streaming ingestion (the fourth dashboard, a data engineering one): stream throughput "
     "in readings per second, mean and 95th-percentile end-to-end latency, late arrivals, "
     "malformed and dropped records.\n\n"
     "Lot journey: lots traced, order to shelf (days), reached a pharmacy %, cold chain intact "
     "%, shelf life used at sale %, trace completeness.\n\n"
     "Trace lookup: lots matched, packs released, packs sold, packs still on hand, lots with a "
     "breach, pharmacy deliveries."),
    ("Specify contract of each KPI",
     "Every one is on the KPI.Contracts sheet - formula, the level it is computed at, whether it "
     "can be added up, what happens on a zero denominator, and the source fields.\n\n"
     "Three rules run across all of them. A measurement is never summed. A percentage is always "
     "a ratio of sums, never an average of percentages. A balance is always read as at a date."),
    ("Draw the KPI Tree (if applicable)",
     "[TEAM TO DRAW] Top: packs that cannot be vouched for. It splits two ways - packs on lots "
     "with a recorded breach, and packs on lots with no sensor evidence at all. The first "
     "splits into transit breaches and storage breaches; the second into zones with no logger "
     "and shipments with no telemetry.\n\n"
     "The point of drawing it this way is that the right-hand branch is invisible on most "
     "cold-chain dashboards, and it is the larger of the two here."),
    ("Other fact table attributes (from dimension tables) that you will use on your dashboard",
     "Dim_Medicine: GenericName, DiseaseCategory, ColdChainFlag.\n"
     "Dim_Warehouse: WarehouseName, City, State.\n"
     "Dim_StorageZone: StorageZoneID, StorageCondition - the split that makes a temperature "
     "average meaningful.\n"
     "Dim_Carrier: CarrierName. Dim_Plant: PlantName.\n"
     "Dim_Device: DeviceType, AssetType.\n"
     "Dim_SensorContext: AlertSeverity, ReadingQuality, DoorOpenFlag.\n"
     "Dim_Date: month start, year-month, day name."),
    ("Pen down any KPIs which were not in your DWH but now you found out about them. Include "
     "them in your DWH and refresh DWH pipeline",
     "Three turned up while building the dashboards.\n\n"
     "Excursion reporting gap. Comparing the sensor's verdict with the carrier's own flag was "
     "not in the plan. It is now the most-cited number in the report: 301 shipments, and the "
     "disagreement runs one way only.\n\n"
     "Trace completeness. We had the nine milestone dates but no measure of how many were "
     "actually known, so a broken chain looked the same as a complete one. MilestonesKnown was "
     "added to FactLotTrace.\n\n"
     "Sensor coverage. Discovered by accident: 87,000 readings were landing on the unknown "
     "storage zone because the sensor feed names ten cold rooms the warehouse feed never did. "
     "Fixing it meant conforming those zones in from the sensor stream, and it exposed that only "
     "two of twelve ambient zones per warehouse are monitored at all."),
    ("Which type of dashboard are you building (strategic, operational, analytical)",
     "Cold-chain performance - operational. Reviewed weekly, and the DAG runs hourly to match: "
     "a telemetry feed read once a day is not a cold-chain control.\n"
     "The lot's journey - analytical. Monthly, and built for digging into a leg.\n"
     "Traceability lookup - operational, but event-driven. Nobody opens it on a schedule. It is opened "
     "when something has gone wrong, and the clock is running.\n"
     "Streaming ingestion - operational, and the only data engineering dashboard of the four. "
     "Watched while the pipeline runs, which is why it measures the stream's health rather "
     "than the business's."),
    ("What is the dashboard task: Monitor, compare, diagnose, prioritize, forecast, or explain?",
     "Cold chain - monitor, then compare. Tiles monitor; the zone bars and the carrier bars "
     "compare.\n"
     "Lot journey - explain. The leg breakdown exists to answer 'why 36 days', not 'is it 36 "
     "days'.\n"
     "Trace lookup - prioritize. It ranks what is recoverable against what is already gone, "
     "which is the only decision a recall actually makes."),
    ("How often and quickly the stakeholders need to make the decision (from the dashboard)",
     "Trace lookup - hours. A regulator's question has a statutory clock on it, and the whole "
     "point of this mart is that the answer is one query instead of four systems.\n"
     "Cold chain - weekly for the trend, immediate for a critical alert.\n"
     "Lot journey - monthly. Cycle time moves slowly and is attacked by changing a process, not "
     "by reacting to a day."),
    ("What would they check first? What would make them take action?",
     "On the trace lookup they type the batch number first - the search box sits above "
     "everything. Then they read two tiles against each other: packs sold, and packs still on "
     "hand. That one comparison decides the scale of the recall.\n\n"
     "On the cold-chain dashboard they check critical alerts and the excursions-the-paperwork-"
     "missed tile. The second one is what triggers a conversation with a carrier.\n\n"
     "Action when: any critical alert on a cold-chain product; a carrier whose transit breach "
     "rate separates from the others; a zone whose breach rate climbs over consecutive weeks."),
    ("Ensure that the stakeholders understand the data",
     "Every tile and panel has an info tooltip carrying the actual formula.\n\n"
     "The panel text says which measures cannot be summed, and why breach counts come from a "
     "counter instead of from the temperatures.\n\n"
     "The part that matters most is the third verdict. The trace lookup separates 'intact', "
     "'BREACHED' and 'no sensor data', and the cold-chain page states on its zone tile how "
     "many zones actually carry a logger. If we reported absence of evidence as evidence of "
     "absence, the dashboard would be doing active harm."),
    ("Tablet/Mobile or Desktop dashboard?",
     "Desktop, built for 1080p. The trace table is twenty columns wide and is the deliverable "
     "of the recall dashboard; it does not fold onto a phone. Quality staff run a recall from a "
     "desk, with the regulator's email open beside it."),
    ("What detail must be visible (main view), and what can be one click away (reporting stuff "
     "like tables)?",
     "Trace lookup: the search box and the six tiles, with no scrolling. Those answer 'how bad "
     "is this'. The chain table and the cold-chain evidence table are below the fold on the "
     "same page, because a recall needs them both and a click is friction when the clock is "
     "running.\n\n"
     "Cold chain: the six tiles and the two month trends. Zone and carrier detail below.\n\n"
     "Lot journey: tiles and the leg breakdown. The slowest-lots table last."),
    ("Convert problem to tasks",
     "1. Find every lot that matches an identifier, whichever of the five the user has.\n"
     "2. Separate what is recoverable from what has already been dispensed.\n"
     "3. State the cold-chain verdict per lot, and say plainly when there is no evidence.\n"
     "4. Show breach rate by zone and by carrier, and whether it is moving.\n"
     "5. Compare what the sensor saw with what the carrier reported.\n"
     "6. Break the end-to-end cycle time into its five legs."),
    ("Convert tasks to charts/tables",
     "0 - excursion by time of day -> a heatmap, drawn as a coloured table of zone (or "
     "carrier) by three-hour slot. Three-hour slots because that is the loggers' own "
     "reporting cadence, not an arbitrary bucket, and eight columns stay readable where "
     "twenty-four would not. Each cell is a ratio of sums inside its slot, never an average "
     "of hourly rates.\n"
     "1 - free-text variable plus a wide table ordered so lots that reached a pharmacy come "
     "first. A table, not a chart: the user needs the identifiers themselves.\n"
     "2 - two tiles side by side, green for recoverable and coral for dispensed. The comparison "
     "is the message, so they sit adjacent and share a scale of meaning.\n"
     "3 - a colour-mapped verdict column with three states, not two.\n"
     "4 - horizontal bars by zone and by carrier, worst first; month trend as a line.\n"
     "5 - a filtered table of only the disagreeing shipments, ranked by how far past the limit.\n"
     "6 - horizontal bars, one per leg, in chain order. Bars because the legs are compared by "
     "length and the order is fixed."),
    ("Determine the filters and justify them",
     "Cold chain and lot journey: warehouse, multi-select, defaulting to All. It is the unit of "
     "action - a manager owns a warehouse, not the network.\n\n"
     "Trace lookup: a free-text box matching batch, lot, pallet, manufacturing order or "
     "shipment, and nothing else. Deliberately not a dropdown: the user arrives with an "
     "identifier already in hand and should not have to find it in a list of a thousand. Empty "
     "matches everything, so the dashboard is useful before anything is typed."),
    ("Draw the dashboard with hand - Paste it here:",
     "[TEAM TO PASTE] Matching what we built: search box top-left on the trace dashboard, one "
     "row of six tiles beneath it, then two full-width tables. On the cold-chain dashboard: "
     "filter bar, six tiles, two month trends side by side, then zone bars beside the zone "
     "table, then a labelled 'In transit' section with its own tiles."),
    ("Verify dashboard solves the business question",
     "Q1 - trace lookup. 1,032 lots traced; for any search it returns the chain, 710,162 packs "
     "dispensed in total against 656,088 still on hand, and the pharmacy delivery count.\n\n"
     "Q2 - cold chain and the per-lot verdict. 336,669 readings after two refreshes, breach "
     "rate 0.37% in the warehouse, 411 of 1,032 lots with a breach somewhere on the journey, "
     "and 301 shipments where the carrier's paperwork missed an excursion the sensor recorded.\n\n"
     "Q3 - lot journey. 35.8 days end to end, split 4.4 / 4.0 / 2.3 / 0.0 / 4.9. The two legs "
     "worth attacking are completion-to-release and warehouse dwell; transit is not the problem, "
     "which is the opposite of what the team assumed before building it."),
    ("Verify visual hierarchy",
     "Who, how much, how bad - top to bottom.\n\n"
     "On the trace lookup the search box is above the tiles, because nothing below it means "
     "anything until it is filled. Then the tile row, biggest type on the page. Then the chain "
     "table, then the evidence table.\n\n"
     "On the cold-chain dashboard the warehouse section comes before the transit section, with "
     "a labelled divider, because they are different populations of readings and mixing them in "
     "one tile row would invite a meaningless total."),
    ("Verify color selection logic, no clutter/ample whitespace, contrast, context, appropiate "
     "chart scales, appropriate titles, no uncertainty, gestalt grouping of KPIs, appropriate "
     "tooltips",
     "Colour. Only where it carries meaning, and consistent with Phases 1 and 2: slate for a "
     "baseline, cyan for volume, green within limits, amber for a warning-level alert, coral "
     "for critical or for a failed cold chain. Blue for cold rooms and orange for ambient zones "
     "on the temperature trend, so the two series are distinguishable without reading the "
     "legend. Grey - not green - for 'no sensor data', because it is neither good nor bad, it "
     "is unknown.\n\n"
     "Scales. Temperature panels never share an axis across storage conditions. Breach rates "
     "are shown as percentages to two decimal places because the whole range is under 1%, and "
     "rounding to whole numbers would flatten every zone to 0%.\n\n"
     "We state the uncertainty instead of hiding it. The zone tile says how many zones are "
     "monitored, and the evidence table has a third verdict for stock nobody measured."),
]


# ---------------------------------------------------------------------------
# writers
# ---------------------------------------------------------------------------
def write_business_req(ws) -> None:
    ref_banner = find_row(ws, "MILESTONE 3")
    ref_label = ref_banner + 1 if ref_banner else None
    r = start_row(ws)
    banner(ws, r, f"{BANNER}: End-to-End Traceability and cold chain", 6, ref_banner)
    r += 1
    for label, value in BUSINESS_REQ:
        write_row(ws, r, {1: label, 3: value}, ref_label, 6)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=6)
        r += 1


def write_oltp_xray(ws) -> None:
    ref_banner = find_row(ws, "MILESTONE 3 - PHASE 2 (IER) SOURCES")
    ref_intro = ref_banner + 1 if ref_banner else None
    ref_head = ref_banner + 3 if ref_banner else None
    ref_body = ref_banner + 4 if ref_banner else None
    r = start_row(ws)
    banner(ws, r, f"{BANNER} SOURCES", 6, ref_banner)
    r += 1
    for label, value in OLTP_XRAY_INTRO:
        write_row(ws, r, {1: label, 3: value}, ref_intro, 6)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=6)
        r += 1
    write_row(ws, r, {1: "Sno.", 2: "Your selected OLTP Table",
                      3: "This table will become the data source for which DimTable?",
                      4: " Attributes from this OLTP table which will export to the DimTable ",
                      5: "Any facts/KPIs of OLTP Table which you will export to the Fact Table",
                      6: "Comments"}, ref_head, 6)
    r += 1
    for i, (src, target, attr, measure, comment) in enumerate(OLTP_XRAY_ROWS, 1):
        vals = {1: i, 6: comment}
        if src:
            vals[2] = src
        if target:
            vals[3] = target
        if attr:
            vals[4] = attr
        if measure:
            vals[5] = measure
        write_row(ws, r, vals, ref_body, 6)
        r += 1


def write_transform(ws) -> None:
    ref_banner = find_row(ws, "MILESTONE 3 - PHASE 2 (IER): Attributes")
    ref_head = ref_banner + 1 if ref_banner else None
    ref_body = ref_banner + 2 if ref_banner else None
    r = start_row(ws)
    banner(ws, r, f"{BANNER}: Attributes exported into Dimension Tables", 7, ref_banner)
    r += 1
    write_row(ws, r, {1: "Sno", 2: "Attrb.Name", 3: "DimTable Name", 4: "Data.Type",
                      5: "Transformation Action", 7: "Comments"}, ref_head, 7)
    r += 1
    for i, (attr, dim, dtype, action, comment) in enumerate(TRANSFORM_ROWS, 1):
        write_row(ws, r, {1: i, 2: attr, 3: dim, 4: dtype, 5: action, 7: comment}, ref_body, 7)
        ws.merge_cells(start_row=r, start_column=5, end_row=r, end_column=6)
        r += 1


def write_dim_tables(ws) -> None:
    ref_banner = find_row(ws, "MILESTONE 3 - PHASE 2 (IER) DIMENSION")
    ref_title = ref_banner + 1 if ref_banner else None
    ref_head = ref_banner + 4 if ref_banner else None
    ref_body = ref_banner + 5 if ref_banner else None
    r = start_row(ws)
    banner(ws, r, f"{BANNER} DIMENSION TABLES", 7, ref_banner)
    r += 1
    for dim in DIM_TABLES:
        write_row(ws, r, {1: dim["name"]}, ref_title, 7)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7)
        r += 1
        write_row(ws, r, {1: "Primary/Surrogate Key:", 2: dim["pk"]}, ref_body, 7)
        r += 1
        write_row(ws, r, {1: "Natural Key:", 2: dim["nk"]}, ref_body, 7)
        r += 1
        write_row(ws, r, {1: "Attribute", 2: "Data.Type", 3: "SCD Strategy", 6: "Hierarchy",
                          7: "Comments"}, ref_head, 7)
        r += 1
        for attr, dtype, scd, hier, comment in dim["rows"]:
            write_row(ws, r, {1: attr, 2: dtype, 3: scd, 6: hier, 7: comment}, ref_body, 7)
            r += 1
        r += 1


def write_fact_tables(ws) -> None:
    ref_banner = find_row(ws, "MILESTONE 3 - PHASE 2 (IER) FACT TABLES")
    ref_title = ref_banner + 1 if ref_banner else None
    ref_head = ref_banner + 9 if ref_banner else None
    ref_body = ref_banner + 10 if ref_banner else None
    r = start_row(ws)
    banner(ws, r, f"{BANNER} FACT TABLES", 8, ref_banner)
    r += 1
    for fact in FACT_TABLES:
        write_row(ws, r, {1: fact["name"]}, ref_title, 8)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
        r += 1
        for label, value in fact["head"]:
            write_row(ws, r, {1: label, 2: value}, ref_body, 8)
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=8)
            r += 1
        write_row(ws, r, {1: "S.No", 2: "Name", 3: "Data.Type", 4: "FK (Y/N)",
                          5: "Measure Type \n(Fully, Semi, Non)", 6: "Degenerate (Y/N)",
                          7: "OLTP Source Table", 8: "Comments"}, ref_head, 8)
        r += 1
        for i, (name, dtype, fk, measure, degen, src, comment) in enumerate(fact["rows"], 1):
            write_row(ws, r, {1: i, 2: name, 3: dtype, 4: fk, 5: measure, 6: degen,
                              7: src, 8: comment}, ref_body, 8)
            r += 1
        r += 1


def write_star_schema(ws) -> None:
    """Mirror the Phase 2 block: a banner, an image caption, the queries in columns
    L-O, and the text schema in one tall merged block on the left. No oversized merge
    across the whole sheet -- that is what made the first attempt unreadable."""
    ref_banner = find_row(ws, "MILESTONE 3 - PHASE 2 (IER) FACT CONSTELLATION")
    ref_cap = ref_banner + 1 if ref_banner else None
    ref_head = ref_banner + 2 if ref_banner else None
    ref_body = ref_banner + 3 if ref_banner else None

    r = start_row(ws)
    banner(ws, r, f"{BANNER} FACT CONSTELLATION", 10, ref_banner)
    r += 1

    write_row(ws, r, {1: "Star Schema Image  (docs/EET_star_schema.png)",
                      12: f"{len(STAR_QUERIES)} Solvable Dimensional Queries"}, ref_cap, 15)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=10)
    ws.merge_cells(start_row=r, start_column=12, end_row=r, end_column=15)
    r += 1

    write_row(ws, r, {12: "Sno", 13: "Query (English)",
                      14: "Prove it solves the business problem"}, ref_head, 15)
    ws.merge_cells(start_row=r, start_column=14, end_row=r, end_column=15)
    r += 1

    first_q = r
    for i, (q, proof) in enumerate(STAR_QUERIES, 1):
        write_row(ws, r, {12: i, 13: q, 14: proof}, ref_body, 15)
        ws.merge_cells(start_row=r, start_column=14, end_row=r, end_column=15)
        ws.row_dimensions[r].height = 150
        r += 1
    last_q = r - 1

    # The text schema sits in one block spanning the query rows: four rows at 150pt is
    # 600pt of height, enough for the diagram's 25 lines.
    ws.merge_cells(start_row=first_q, start_column=1, end_row=last_q, end_column=10)
    cell = ws.cell(first_q, 1)
    cell.value = STAR_SCHEMA
    cell.alignment = Alignment(wrap_text=True, vertical="top", horizontal="left")

    # Room below for the rendered diagram to be pasted, as in Milestones 1 and 3.
    note = ws.cell(r + 1, 1)
    note.value = ("[Paste docs/EET_star_schema.png here, and "
                  "docs/EET_lot_trace_milestones.png beneath it.]")
    note.alignment = Alignment(vertical="top")


def write_kpi_contracts(ws) -> None:
    ref_banner = find_row(ws, "MILESTONE 3 - PHASE 2 (IER) KPI CONTRACTS")
    ref_head = ref_banner + 1 if ref_banner else None
    ref_body = ref_banner + 2 if ref_banner else None
    r = start_row(ws)
    banner(ws, r, f"{BANNER} KPI CONTRACTS", 8, ref_banner)
    r += 1
    write_row(ws, r, {1: "KPI", 2: "Dashboard", 3: "Formula", 4: "Computed at",
                      5: "Can it be added up?", 6: "Zero denominator", 7: "Source fields",
                      8: "Notes"}, ref_head, 8)
    r += 1
    for row in KPI_CONTRACTS:
        write_row(ws, r, {i + 1: v for i, v in enumerate(row)}, ref_body, 8)
        r += 1


def write_bi_dynamics(ws) -> None:
    ref_banner = find_row(ws, "MILESTONE 3 - PHASE 2 (IER) DASHBOARDS")
    ref_body = ref_banner + 1 if ref_banner else None
    r = start_row(ws)
    banner(ws, r, f"{BANNER} DASHBOARDS", 3, ref_banner)
    r += 2
    for label, value in BI_DYNAMICS:
        write_row(ws, r, {2: label, 3: value}, ref_body, 3)
        r += 3


WRITERS = {
    "Business.Req.XRay": write_business_req,
    "OLTP.XRay": write_oltp_xray,
    "Transform.OLTP": write_transform,
    "Dim.Tables": write_dim_tables,
    "Fact.Table": write_fact_tables,
    "Star.Schema": write_star_schema,
    "KPI.Contracts": write_kpi_contracts,
    "BI.Dynamics": write_bi_dynamics,
}


def build(src: Path, dst: Path) -> None:
    if not src.is_file():
        print(f"  SKIPPED: {src.name} not found")
        return
    if src.open("rb").read(2) != b"PK":
        # A Git LFS pointer rather than the workbook itself.
        print(f"  SKIPPED: {src.name} is not a real .xlsx here "
              f"(run 'git lfs pull' to fetch it)")
        return
    wb = load_workbook(src)
    for sheet, writer in WRITERS.items():
        if sheet in wb.sheetnames:
            writer(wb[sheet])
            print(f"  {sheet}: Phase 3 section appended")
    wb.save(dst)
    print(f"  wrote {dst.name}\n")


def main() -> None:
    print(f"Building the Milestone 4 workbooks from the Milestone 3 originals.\n")
    print(f"{DWH_IN.name}:")
    build(DWH_IN, DWH_OUT)
    print(f"{BI_IN.name}:")
    build(BI_IN, BI_OUT)


if __name__ == "__main__":
    sys.exit(main())