"""Phase 3 dashboards: End-to-End Traceability, and the streaming ingestion of its feed.

Called by build_dashboards.py. Four dashboards:
  1. Cold-chain performance, in the warehouse and in transit, with the plan's excursion
     heatmaps and its carrier OTIF / freight-cost view
  2. The lot's journey from factory to pharmacy shelf, and where the days go
  3. Traceability lookup: given a batch, lot or pallet, the whole chain
  4. Streaming ingestion observability for the IoT feed (throughput, end-to-end latency,
     dropped records) -- a data engineering dashboard rather than a business one, and it
     lives here because the sensor stream is the only streaming source in the project


Design decisions:
  * A sensor reading is a POINT OBSERVATION. Temperature and humidity are non-additive: they
    may be averaged, min'd or max'd, never summed. Every breach figure therefore comes from
    the additive BreachReadings counter rather than from the measurements themselves.
  * Breach rate is a ratio of sums (breach readings / all readings), NULL on a zero
    denominator, exactly as in Phase 1 and Phase 2.
  * FactLotTrace is an ACCUMULATING SNAPSHOT at lot grain, so its quantities sum safely
    across lots. ClosingQuantityPacks is the latest balance and is never summed across dates.
  * Two facts about coverage are stated on the dashboards rather than hidden, because a
    traceability system that silently omits what it cannot see is worse than useless: only
    two of each warehouse's twelve ambient zones carry a logger, and 68 of 1,032 lots have
    no transit telemetry at all.
  * Colour carries meaning: slate for a baseline, cyan for volume, green within limits,
    amber for a warning-level alert, coral for critical or for a failed cold chain.
"""
from __future__ import annotations

import json

from build_bi import query_var
from build_dashboards import (BLUE, CRIT, CYAN, GOOD, ORANGE, OUT, SLATE, WARN, bars,
                              dashboard, fixed, gauge_override, pos, stat, table, text_override,
                              trend)

MUTED = "#898781"

# The fixed zone loggers report every three hours, so three-hour slots are the source's
# own cadence rather than an arbitrary bucket, and eight columns stay readable.
HOUR_SLOTS = [("00-03", 0, 3), ("03-06", 3, 6), ("06-09", 6, 9), ("09-12", 9, 12),
              ("12-15", 12, 15), ("15-18", 15, 18), ("18-21", 18, 21), ("21-24", 21, 24)]


def slot_columns(measure: str = "breach") -> str:
    """Eight pivoted columns, one per three-hour slot, as a breach-rate percentage.

    A ratio of sums inside each slot, never an average of per-hour rates: hours hold
    different numbers of readings and averaging percentages would weight a quiet hour
    the same as a busy one.
    """
    parts = []
    for label, lo, hi in HOUR_SLOTS:
        win = f"event_hour >= {lo} AND event_hour < {hi}"
        parts.append(
            f'round((100.0 * sum(breach_readings) FILTER (WHERE {win})'
            f' / NULLIF(sum(readings) FILTER (WHERE {win}), 0))::numeric, 3) AS "{label}"')
    return ",\n                        ".join(parts)


def heat_override(column: str) -> dict:
    """Colour a slot column as a heatmap cell rather than plain text."""
    return text_override(column, **{
        "custom.cellOptions": {"type": "color-background", "mode": "gradient"},
        "color": {"mode": "continuous-GrYlRd"},
        "unit": "percent", "decimals": 3, "custom.align": "center", "min": 0})


HEAT_OVERRIDES = [heat_override(label) for label, _, _ in HOUR_SLOTS]
TIME_ALL = {"from": "2023-01-01T00:00:00.000Z", "to": "now"}

V_WAREHOUSE = query_var("warehouse", "Warehouse",
                        "SELECT DISTINCT warehouse_name FROM mart.dim_warehouse "
                        "WHERE is_current AND warehouse_key <> 0 ORDER BY 1")
WH = "warehouse_name IN ($warehouse)"
DAY_MS = "extract(epoch FROM event_date) * 1000"
MONTH_MS = "extract(epoch FROM date_trunc('month', event_date)) * 1000"


def textbox_var(name: str, label: str, description: str) -> dict:
    """A free-text filter. Used for the recall lookup, where the user arrives with an
    identifier in hand rather than picking from a list of a thousand lots."""
    return {"type": "textbox", "name": name, "label": label, "description": description,
            "query": "", "current": {"text": "", "value": ""}, "options": [], "hide": 0,
            "skipUrlSync": False}


# --------------------------------------------------------- 1. cold chain performance
def cold_chain() -> dict:
    wh = f"FROM mart.agg_coldchain_daily WHERE {WH}"
    panels = [
        stat("Readings monitored", f"SELECT sum(readings) {wh}", pos(0, 0, 4, 4),
             "Warehouse environment readings held in the warehouse, across every monitored "
             "storage zone. In-transit telemetry is counted separately below.", unit="locale"),
        stat("Breach readings", f"SELECT sum(breach_readings) {wh}", pos(4, 0, 4, 4),
             "Readings outside the zone's own temperature or humidity limits. Breaches are "
             "counted through an additive counter; the temperatures themselves are point "
             "observations and are never summed.", unit="locale",
             thresholds=[(None, WARN)]),
        stat("Breach rate", f"""SELECT 100.0 * sum(breach_readings)
                                     / NULLIF(sum(readings), 0) {wh}""", pos(8, 0, 4, 4),
             "Breach readings divided by all readings, as a ratio of sums. Each reading covers "
             "roughly three hours, so this is close to the share of time out of limits.",
             unit="percent", decimals=2, thresholds=[(None, GOOD), (1, WARN), (5, CRIT)]),
        stat("Critical alerts", f"SELECT sum(critical_readings) {wh}", pos(12, 0, 4, 4),
             "Readings the source graded Critical rather than Warning. Severity rises exactly "
             "when a threshold is breached, which the staging rules confirm on every row.",
             unit="locale", thresholds=[(None, CRIT)]),
        stat("Zones monitored", f"SELECT count(DISTINCT storage_zone_id) {wh}", pos(16, 0, 4, 4),
             "Storage zones with a logger. Each warehouse has twelve ambient zones and two "
             "cold rooms, but only two ambient zones carry a sensor, so most ambient stock "
             "has no environmental evidence behind it.", unit="none"),
        stat("Worst temperature", f"SELECT max(max_temperature_c) {wh}", pos(20, 0, 4, 4),
             "The highest temperature any monitored zone reached, against limits of 8 C for a "
             "cold room and 25 C for an ambient zone.", unit="celsius", decimals=1,
             thresholds=[(None, CRIT)]),

        trend("Breach rate by month",
              f"""SELECT {MONTH_MS} AS month,
                         100.0 * sum(breach_readings) / NULLIF(sum(readings), 0) AS "breach rate"
                  {wh} AND $__timeFilter(event_date) GROUP BY 1 ORDER BY 1""", pos(0, 5, 12, 9),
              "Share of readings out of limits each month, as a ratio of sums. Monthly rather "
              "than daily, because 1,096 daily points hide the trend.",
              x="month", x_unit="time:MMM YY", unit="percent", decimals=2, color=WARN),
        trend("Average temperature by month, cold rooms and ambient zones",
              f"""SELECT {MONTH_MS} AS month,
                         avg(avg_temperature_c) FILTER (WHERE storage_condition = '2-8 C')
                             AS "cold rooms (2-8 C)",
                         avg(avg_temperature_c) FILTER (WHERE storage_condition = '15-25 C')
                             AS "ambient zones (15-25 C)"
                  {wh} AND $__timeFilter(event_date) GROUP BY 1 ORDER BY 1""",
              pos(12, 5, 12, 9),
              "Mean temperature per month in each class of zone. The two conditions are "
              "pivoted into their own columns because the panel plots one row per x value. "
              "An average of averages is used deliberately: every zone-day carries the same "
              "number of readings, so the days weight equally.",
              x="month", x_unit="time:MMM YY", unit="celsius", decimals=1, legend=True,
              styles={"cold rooms (2-8 C)": fixed(BLUE),
                      "ambient zones (15-25 C)": fixed(ORANGE)}),

        bars("Breach rate by storage zone",
             f"""SELECT storage_zone_id AS zone,
                        100.0 * sum(breach_readings) / NULLIF(sum(readings), 0) AS "breach rate"
                 {wh} GROUP BY 1 ORDER BY 2 DESC LIMIT 24""", pos(0, 14, 12, 10),
             "Every monitored zone, worst first. Cold rooms breach more often than ambient "
             "zones: a 6 C band leaves far less headroom than a 10 C one.",
             unit="percent", decimals=2, color=WARN),
        table("Zones outside limits most often",
              f"""SELECT warehouse_name AS warehouse, storage_zone_id AS zone,
                         storage_condition AS condition,
                         sum(readings) AS readings,
                         sum(breach_readings) AS breaches,
                         round((100.0 * sum(breach_readings)
                              / NULLIF(sum(readings), 0))::numeric, 2) AS "breach %",
                         round(avg(avg_temperature_c)::numeric, 1) AS "avg C",
                         round(max(max_temperature_c)::numeric, 1) AS "worst C",
                         max(storage_max_temp_c) AS "limit C",
                         sum(door_open_readings) AS "door open"
                  {wh} GROUP BY 1, 2, 3 ORDER BY 6 DESC NULLS LAST LIMIT 24""",
              pos(12, 14, 12, 10),
              "Every monitored zone ranked by breach rate. 'Door open' counts readings taken "
              "while the door was open, which is the usual explanation for a short excursion.",
              overrides=[gauge_override("breach %", WARN)]),

        stat("Shipments with telemetry",
             "SELECT count(*) FROM mart.agg_coldchain_shipment", pos(0, 25, 4, 4),
             "Plant-to-warehouse shipments carrying a GPS telemetry logger.", unit="none"),
        stat("Shipments with an excursion",
             "SELECT count(*) FROM mart.agg_coldchain_shipment WHERE sensor_excursion",
             pos(4, 25, 4, 4),
             "Shipments where at least one reading fell outside the product's limits.",
             unit="none", thresholds=[(None, WARN)]),
        stat("Excursions the paperwork missed",
             "SELECT count(*) FROM mart.agg_coldchain_shipment WHERE excursion_report_mismatch",
             pos(8, 25, 4, 4),
             "Shipments where the sensor recorded an excursion but the carrier's own "
             "TemperatureExcursionFlag reported none. The disagreement runs one way only: no "
             "shipment is flagged by the carrier without the sensor agreeing.",
             unit="none", thresholds=[(None, CRIT)]),
        stat("Packs on those shipments",
             """SELECT sum(shipped_quantity_packs) FROM mart.agg_coldchain_shipment
                WHERE excursion_report_mismatch""", pos(12, 25, 4, 4),
             "Packs that travelled on a shipment whose excursion went unreported.",
             unit="locale", thresholds=[(None, CRIT)]),
        stat("Worst transit temperature",
             "SELECT max(max_temperature_c) FROM mart.agg_coldchain_shipment", pos(16, 25, 4, 4),
             "The highest temperature recorded in any vehicle.", unit="celsius", decimals=1,
             thresholds=[(None, CRIT)]),
        stat("Hardest knock",
             "SELECT max(max_shock_g) FROM mart.agg_coldchain_shipment", pos(20, 25, 4, 4),
             "Peak shock in g recorded by any telemetry logger in transit.", decimals=2,
             unit="none"),

        bars("Transit breach rate by carrier",
             """SELECT carrier_name AS carrier,
                       100.0 * sum(breach_readings) / NULLIF(sum(readings), 0) AS "breach rate"
                FROM mart.agg_coldchain_shipment WHERE carrier_name IS NOT NULL
                GROUP BY 1 ORDER BY 2 DESC""", pos(0, 30, 12, 9),
             "Share of in-transit readings out of limits, by carrier. A ratio of sums, so a "
             "carrier with more shipments does not dominate by volume alone.",
             unit="percent", decimals=2, color=ORANGE),
        table("Shipments where the sensor and the paperwork disagree",
              """SELECT shipment_id AS shipment, carrier_name AS carrier,
                        transport_mode AS mode, plant_name AS "from",
                        warehouse_name AS "to", dispatch_date AS dispatched,
                        readings, breach_readings AS breaches,
                        round(max_temperature_c::numeric, 1) AS "worst C",
                        round(max_temp_excursion_c::numeric, 1) AS "over by C",
                        shipped_quantity_packs AS packs
                 FROM mart.agg_coldchain_shipment
                 WHERE excursion_report_mismatch
                 ORDER BY max_temp_excursion_c DESC NULLS LAST LIMIT 25""", pos(12, 30, 12, 9),
              "The 25 worst shipments whose excursion the carrier did not report, by how far "
              "the temperature went past the limit. 'over by C' is the signed distance "
              "outside the product's own storage range.",
              overrides=[gauge_override("over by C", CRIT)]),

        table("Excursion heatmap: warehouse zone by time of day",
              f"""SELECT storage_zone_id AS zone, any_value(storage_condition) AS condition,
                         {slot_columns()}
                  FROM mart.agg_coldchain_hourly
                  WHERE reading_placement = 'Warehouse' AND {WH}
                  GROUP BY 1 ORDER BY 1""", pos(0, 40, 12, 12),
              "Breach rate per three-hour slot, which is the loggers' own reporting cadence. "
              "Each cell is a ratio of sums inside that slot, not an average of hourly rates: "
              "hours hold different numbers of readings, and averaging percentages would give "
              "a quiet hour the same weight as a busy one. Reading across a row shows whether "
              "a zone fails at a particular time of day - a defrost cycle or a shift change - "
              "rather than at random.",
              overrides=HEAT_OVERRIDES),
        table("Excursion heatmap: carrier by time of day (in transit)",
              f"""SELECT coalesce(carrier_name, '(unmatched shipment)') AS carrier,
                         any_value(transport_mode) AS mode,
                         {slot_columns()}
                  FROM mart.agg_coldchain_hourly
                  WHERE reading_placement = 'In transit'
                  GROUP BY 1 ORDER BY 1""", pos(12, 40, 12, 12),
              "The same view for vehicles on the road. The dataset carries no vehicle "
              "identifier, so the carrier stands in for it: a shipment's telemetry logger is "
              "one-to-one with the vehicle for that journey, and the carrier is the level at "
              "which the business can actually act.",
              overrides=HEAT_OVERRIDES),

        table("Carrier performance: cold chain, OTIF and freight cost",
              """WITH d AS (
                     SELECT carrier_name, sum(shipments) AS shipments,
                            sum(shipment_lines) AS lines,
                            sum(shipped_quantity_packs) AS packs,
                            sum(otif_lines) AS otif_lines,
                            sum(freight_cost_usd) AS freight
                     FROM mart.agg_inbound_delivery_month
                     WHERE carrier_name IS NOT NULL GROUP BY 1
                 ), s AS (
                     SELECT carrier_name, count(*) AS monitored,
                            sum(readings) AS readings, sum(breach_readings) AS breaches,
                            count(*) FILTER (WHERE sensor_excursion) AS with_excursion,
                            count(*) FILTER (WHERE excursion_report_mismatch) AS unreported,
                            avg(transit_hours) AS transit_hours,
                            avg(distance_miles) AS miles
                     FROM mart.agg_coldchain_shipment
                     WHERE carrier_name IS NOT NULL GROUP BY 1
                 )
                 SELECT d.carrier_name AS carrier, d.shipments, d.packs,
                        round((100.0 * d.otif_lines / NULLIF(d.lines, 0))::numeric, 1) AS "OTIF %",
                        round((d.freight / NULLIF(d.packs, 0))::numeric, 4) AS "freight $/pack",
                        round(d.freight::numeric, 0) AS "freight $",
                        s.monitored AS "monitored",
                        round((100.0 * s.breaches / NULLIF(s.readings, 0))::numeric, 3) AS "breach %",
                        s.with_excursion AS "with excursion",
                        s.unreported AS "unreported",
                        round(s.transit_hours::numeric, 1) AS "transit hrs",
                        round(s.miles::numeric, 0) AS "miles"
                 FROM d LEFT JOIN s ON s.carrier_name = d.carrier_name
                 ORDER BY 8 DESC NULLS LAST""", pos(0, 52, 24, 10),
              "The plan's carrier view, with the cold-chain evidence beside it. OTIF and "
              "freight come from every shipment line the carrier moved; the four columns from "
              "'monitored' rightwards cover only the shipments that carried a telemetry "
              "logger, which is most but not all of them - the two populations are kept "
              "visibly separate rather than silently mixed. Freight cost per pack is a ratio "
              "of sums, so a carrier moving more packs does not look cheaper for that reason "
              "alone. 'Unreported' counts shipments where the carrier's own paperwork missed "
              "an excursion the sensor recorded, which is the column that should decide a "
              "contract review.",
              overrides=[gauge_override("breach %", WARN),
                         gauge_override("unreported", CRIT)]),
    ]
    return dashboard("eet-cold-chain", "EET: cold chain performance",
                     "Whether medicines stayed inside their storage limits, in the warehouse "
                     "and on the road, measured from 293,425 IoT sensor readings.",
                     panels, tags=("pharma-eet",), templating=[V_WAREHOUSE], time=TIME_ALL,
                     sections=[(4, "In the warehouse"), (24, "In transit"),
                               (39, "Excursion heatmaps and carrier performance")])


# ------------------------------------------------------------- 2. the lot's journey
def lot_journey() -> dict:
    lt = f"FROM mart.agg_lot_trace WHERE {WH}"
    panels = [
        stat("Lots traced", f"SELECT count(*) {lt}", pos(0, 0, 4, 4),
             "Warehouse lots with a complete row in the traceability fact. Each one is a "
             "production batch that became a pallet, a shipment line and then stock.",
             unit="none"),
        stat("Order to shelf (days)", f"SELECT avg(total_chain_days) {lt}", pos(4, 0, 4, 4),
             "Mean days from the manufacturing order being raised to the lot's first sale in "
             "a pharmacy, across lots that have reached a sale. Left unitless on purpose: "
             "Grafana's duration unit rescales 35.8 days to '5.1 weeks', which hides the "
             "number the legs below add up to.", decimals=1),
        stat("Reached a pharmacy",
             f"""SELECT 100.0 * count(*) FILTER (WHERE first_sale_date IS NOT NULL)
                      / NULLIF(count(*), 0) {lt}""", pos(8, 0, 4, 4),
             "Share of lots that have been sold at least once. The rest are still in the "
             "warehouse.", unit="percent", decimals=1),
        stat("Cold chain intact",
             f"""SELECT 100.0 * count(*) FILTER (WHERE cold_chain_intact)
                      / NULLIF(count(*), 0) {lt}""", pos(12, 0, 4, 4),
             "Share of lots with no breach recorded anywhere on their journey. A lot with no "
             "sensor coverage counts as intact, which overstates this figure; the trace "
             "completeness panel below says how often that happens.",
             unit="percent", decimals=1, thresholds=[(None, CRIT), (60, WARN), (85, GOOD)]),
        stat("Shelf life used at sale", f"SELECT avg(shelf_life_consumed_pct) {lt}",
             pos(16, 0, 4, 4),
             "Share of a lot's total shelf life already spent by the time it first reaches a "
             "pharmacy. Low figures mean stock moves well ahead of expiry.",
             unit="percent", decimals=1),
        stat("Trace completeness", f"SELECT avg(milestones_known) {lt}", pos(20, 0, 4, 4),
             "Mean number of the nine chain milestones known per lot: order, completion, "
             "release, dispatch, delivery, putaway, first sale, last sale, expiry.",
             decimals=1, unit="none"),

        bars("Where the days go, factory to pharmacy shelf",
             f"""SELECT v.leg, round(avg(v.days)::numeric, 1) AS "avg days"
                 FROM mart.agg_lot_trace t
                 CROSS JOIN LATERAL (VALUES
                     ('1 Completion to release', t.release_lag_days),
                     ('2 Release to dispatch',   t.dispatch_lag_days),
                     ('3 Dispatch to delivery',  t.transit_days),
                     ('4 Delivery to putaway',   t.putaway_lag_days),
                     ('5 Putaway to first sale', t.warehouse_dwell_days)
                 ) AS v(leg, days)
                 WHERE {WH} AND v.days IS NOT NULL
                 GROUP BY 1 ORDER BY 1""", pos(0, 5, 12, 9),
             "Each leg of the chain averaged separately, which is what an accumulating "
             "snapshot exists to report. The legs sum to less than the end-to-end figure "
             "because the order-to-completion leg (manufacturing itself) is not shown here.",
             unit="d", decimals=1, horizontal=True, color=BLUE),
        bars("How far along the chain each lot has got",
             f"""SELECT chain_stage AS stage, count(*) AS lots {lt}
                 GROUP BY 1 ORDER BY 1""", pos(12, 5, 12, 9),
             "Lots by the furthest milestone they have reached. The numeric prefix keeps the "
             "stages in chain order rather than alphabetical.",
             unit="none", horizontal=True, color=CYAN),

        trend("Order-to-shelf days by release month",
              f"""SELECT extract(epoch FROM to_date(release_year_month, 'YYYY-MM')) * 1000 AS month,
                         avg(total_chain_days) AS "order to shelf"
                  {lt} AND release_year_month IS NOT NULL
                  GROUP BY 1 ORDER BY 1""", pos(0, 14, 12, 9),
              "End-to-end days by the month the batch was released, so a lot is counted "
              "against when it entered the chain rather than when it happened to sell.",
              x="month", x_unit="time:MMM YY", unit="d", decimals=1, color=BLUE),
        trend("Lots with a cold-chain breach, by release month",
              """SELECT extract(epoch FROM month) * 1000 AS month,
                        sum(lots_with_excursion) AS "lots with a breach"
                 FROM (SELECT to_date(year_month, 'YYYY-MM') AS month, lots_with_excursion
                       FROM mart.agg_chain_cycle_month) x
                 WHERE $__timeFilter(month)
                 GROUP BY 1 ORDER BY 1""", pos(12, 14, 12, 9),
              "Lots whose journey included at least one reading outside limits, counted "
              "against their release month.",
              x="month", x_unit="time:MMM YY", unit="none", color=CRIT, as_bars=True),

        table("Slowest lots to reach a pharmacy",
              f"""SELECT warehouse_lot_id AS lot, generic_name AS medicine,
                         plant_name AS plant, warehouse_name AS warehouse,
                         carrier_name AS carrier,
                         total_chain_days AS "total days",
                         release_lag_days AS release,
                         dispatch_lag_days AS dispatch,
                         transit_days AS transit,
                         warehouse_dwell_days AS dwell,
                         sold_quantity_packs AS "packs sold",
                         CASE WHEN cold_chain_intact THEN 'intact' ELSE 'BREACHED' END AS "cold chain"
                  {lt} AND total_chain_days IS NOT NULL
                  ORDER BY total_chain_days DESC LIMIT 25""", pos(0, 23, 24, 11),
              "The 25 lots that took longest from manufacturing order to first sale, with the "
              "individual legs alongside so the delay can be attributed.",
              overrides=[gauge_override("total days", BLUE),
                         text_override("cold chain", **{"custom.cellOptions": {"type": "color-text"},
                                                        "mappings": [{"type": "value", "options": {
                                                            "intact": {"color": GOOD, "index": 0},
                                                            "BREACHED": {"color": CRIT, "index": 1}}}]})]),
    ]
    return dashboard("eet-lot-journey", "EET: the lot's journey",
                     "Every warehouse lot as one row of an accumulating snapshot: the nine "
                     "milestones from manufacturing order to pharmacy shelf, and the days "
                     "between them.",
                     panels, tags=("pharma-eet",), templating=[V_WAREHOUSE], time=TIME_ALL,
                     sections=[(4, "Where the time goes"), (22, "Lot by lot")])


# -------------------------------------------------------------- 3. traceability lookup
V_SEARCH = textbox_var("search", "Batch / lot / pallet",
                       "Type a production batch, warehouse lot or SSCC pallet code. "
                       "Leave empty to see every lot.")
MATCH = """('$search' = '' OR production_batch_id ILIKE '%$search%'
            OR warehouse_lot_id ILIKE '%$search%' OR sscc18_label ILIKE '%$search%'
            OR manufacturing_order_id ILIKE '%$search%' OR shipment_id ILIKE '%$search%')"""


def trace_lookup() -> dict:
    hit = f"FROM mart.agg_lot_trace WHERE {MATCH}"
    panels = [
        stat("Lots matched", f"SELECT count(*) {hit}", pos(0, 0, 4, 4),
             "Warehouse lots matching the search. Empty search matches every lot.",
             unit="none"),
        stat("Packs released", f"SELECT sum(released_quantity_packs) {hit}", pos(4, 0, 4, 4),
             "Packs released by quality control across the matched batches.", unit="locale"),
        stat("Packs sold", f"SELECT sum(sold_quantity_packs) {hit}", pos(8, 0, 4, 4),
             "Packs already dispensed from the matched lots. In a recall these are the units "
             "that have reached patients and cannot be retrieved from a shelf.",
             unit="locale", thresholds=[(None, CRIT)]),
        stat("Packs still on hand", f"SELECT sum(closing_quantity_packs) {hit}", pos(12, 0, 4, 4),
             "Packs remaining in the warehouse at the latest snapshot. A semi-additive "
             "balance: summed across lots on one date, never across dates. These are the "
             "units a recall can still intercept.", unit="locale", thresholds=[(None, GOOD)]),
        stat("Lots with a breach",
             f"SELECT count(*) FILTER (WHERE NOT cold_chain_intact) {hit}", pos(16, 0, 4, 4),
             "Matched lots with at least one reading outside limits anywhere on their "
             "journey.", unit="none", thresholds=[(None, CRIT)]),
        stat("Pharmacy deliveries",
             f"SELECT sum(sale_lines) {hit}", pos(20, 0, 4, 4),
             "Sales lines drawn from the matched lots, which is the number of separate "
             "dispensing events a recall notice would have to reach.", unit="locale"),

        table("The chain, lot by lot",
              f"""SELECT warehouse_lot_id AS lot, production_batch_id AS batch,
                         sscc18_label AS pallet, generic_name AS medicine,
                         plant_name AS plant, shipment_id AS shipment,
                         carrier_name AS carrier, warehouse_name AS warehouse,
                         chain_stage AS stage,
                         to_char(order_date, 'YYYY-MM-DD') AS ordered,
                         to_char(batch_release_date, 'YYYY-MM-DD') AS released,
                         to_char(delivery_date, 'YYYY-MM-DD') AS delivered,
                         to_char(first_sale_date, 'YYYY-MM-DD') AS "first sale",
                         to_char(expiry_date, 'YYYY-MM-DD') AS expires,
                         released_quantity_packs AS released_packs,
                         sold_quantity_packs AS sold_packs,
                         closing_quantity_packs AS on_hand,
                         CASE WHEN cold_chain_intact THEN 'intact' ELSE 'BREACHED' END AS "cold chain",
                         milestones_known AS milestones
                  {hit} ORDER BY first_sale_date DESC NULLS LAST, batch_release_date DESC NULLS LAST
                  LIMIT 200""", pos(0, 5, 24, 13),
              "One row per warehouse lot: the identifier chain, every milestone date and the "
              "cold-chain verdict. This is the table a recall is worked from. Lots that have "
              "reached a pharmacy sort first, because those are the ones a recall cannot take "
              "back off a shelf. Capped at 200 rows; narrow the search to a batch or pallet.",
              overrides=[
                  text_override("cold chain", **{"custom.cellOptions": {"type": "color-text"},
                                                 "mappings": [{"type": "value", "options": {
                                                     "intact": {"color": GOOD, "index": 0},
                                                     "BREACHED": {"color": CRIT, "index": 1}}}]}),
                  gauge_override("milestones", SLATE, max=9)]),

        table("Cold-chain evidence for the matched lots",
              f"""SELECT warehouse_lot_id AS lot, generic_name AS medicine,
                         CASE WHEN cold_chain_flag THEN 'cold chain' ELSE 'ambient' END AS storage,
                         transit_readings AS "transit readings",
                         transit_breach_readings AS "transit breaches",
                         round(max_transit_temp_c::numeric, 1) AS "worst transit C",
                         storage_readings AS "storage readings",
                         storage_breach_readings AS "storage breaches",
                         round(max_storage_temp_c::numeric, 1) AS "worst storage C",
                         CASE WHEN transit_readings = 0 AND storage_readings = 0
                                  THEN 'no sensor data'
                              WHEN cold_chain_intact THEN 'intact'
                              ELSE 'BREACHED' END AS verdict
                  {hit}
                  ORDER BY transit_breach_readings + storage_breach_readings DESC,
                           warehouse_lot_id LIMIT 200""", pos(0, 18, 24, 12),
              "What the sensors actually saw for each matched lot. A lot with no readings at "
              "all is marked 'no sensor data' rather than intact: only two of each "
              "warehouse's twelve ambient zones carry a logger, so absence of evidence is "
              "common and must not be read as evidence of absence.",
              overrides=[text_override("verdict", **{
                  "custom.cellOptions": {"type": "color-text"},
                  "mappings": [{"type": "value", "options": {
                      "intact": {"color": GOOD, "index": 0},
                      "BREACHED": {"color": CRIT, "index": 1},
                      "no sensor data": {"color": MUTED, "index": 2}}}]})]),
    ]
    return dashboard("eet-trace-lookup", "EET: traceability lookup",
                     "Given a batch, lot, pallet or shipment, where the stock came from, "
                     "where it went, how much has been dispensed and whether the cold chain "
                     "held. Built for a recall.",
                     panels, tags=("pharma-eet",), templating=[V_SEARCH], time=TIME_ALL,
                     sections=[(4, "Trace")])




# ------------------------------------------------- 4. streaming ingestion (data engineering)
IOT = "source_name = 'iot_reading'"
OK = "status IN ('loaded', 'validated')"
STG = "FROM staging.stg_iot_reading"


def stream_ingestion() -> dict:
    """The plan's streaming ingestion observability dashboard.

    The IoT feed is the only streaming source in the project, so this is where throughput,
    end-to-end latency and dropped records are measured. Two different latencies are
    reported and kept apart on purpose: the stream's own event-to-commit lag, which the
    source reports per reading, and the pipeline's file-load duration. Adding them would
    be meaningless -- they measure different hops.
    """
    bt = f"WHERE {IOT} AND {OK} AND $__timeFilter(started_at)"
    panels = [
        stat("Stream throughput",
             f"""SELECT sum(rows_loaded) / NULLIF(sum(duration_seconds), 0)
                 FROM staging.ingest_batch {bt}""", pos(0, 0, 4, 4),
             "Readings ingested per second: total rows loaded divided by total load seconds, "
             "a ratio of sums across the selected batches. Not an average of per-batch rates, "
             "which would let a tiny batch outweigh a large one.",
             unit="none", decimals=0),
        stat("Events ingested",
             f"SELECT sum(rows_loaded) FROM staging.ingest_batch {bt}", pos(4, 0, 4, 4),
             "Sensor readings loaded into staging from the IoT feed.", unit="locale"),
        stat("End-to-end latency",
             f"SELECT avg(data_latency_seconds) {STG}", pos(8, 0, 4, 4),
             "Mean seconds between a reading being taken at the sensor and the stream "
             "committing it. This is the source's own event-to-commit lag, carried on every "
             "row - not the time our file load took, which is measured separately below.",
             unit="s", decimals=1, thresholds=[(None, GOOD), (120, WARN), (300, CRIT)]),
        stat("95th percentile latency",
             f"SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY data_latency_seconds) {STG}",
             pos(12, 0, 4, 4),
             "The tail, not the average. A stream whose mean is fine and whose 95th percentile "
             "is minutes is a stream with a problem the mean hides.",
             unit="s", decimals=0, thresholds=[(None, GOOD), (300, WARN)]),
        stat("Late arrivals",
             f"SELECT count(*) {STG} WHERE late_arrival_flag", pos(16, 0, 4, 4),
             "Readings the source flagged as late. The flag turns on above 300 seconds, which "
             "we confirmed against the data: on-time readings top out at 140s and late ones "
             "start at 301s, with nothing in between.",
             unit="locale", thresholds=[(None, WARN)]),
        stat("Malformed / dropped",
             f"""SELECT coalesce(sum(rows_malformed), 0)
                        + (SELECT count(*) FROM staging.dq_issue
                           WHERE {IOT} AND severity = 'reject')
                 FROM staging.ingest_batch WHERE {IOT}""", pos(20, 0, 4, 4),
             "Rows the pipeline refused: malformed at parse time, plus rows quarantined by a "
             "reject rule. Zero is the expected value for this feed and anything above it "
             "should be explained, not tolerated.",
             unit="locale", thresholds=[(None, GOOD), (1, CRIT)]),

        trend("Stream throughput per batch",
              f"""SELECT extract(epoch FROM started_at) * 1000 AS month,
                         rows_loaded / NULLIF(duration_seconds, 0) AS "readings/sec"
                  FROM staging.ingest_batch {bt} ORDER BY started_at""", pos(0, 5, 12, 9),
              "Readings per second for each IoT batch, in the order they ran. The plan's "
              "stability check: a flat line means the pipeline is not degrading as the "
              "warehouse fills.",
              x="month", x_unit="time:DD MMM HH:mm", unit="none", decimals=0, color=CYAN),
        trend("End-to-end latency by month of event",
              f"""SELECT extract(epoch FROM date_trunc('month', event_timestamp_utc)) * 1000
                             AS month,
                         avg(data_latency_seconds) AS "mean",
                         max(data_latency_seconds) AS "worst"
                  {STG} GROUP BY 1 ORDER BY 1""", pos(12, 5, 12, 9),
              "Mean and worst event-to-commit lag per month, plotted against when the reading "
              "was taken rather than when we loaded it. The gap between the two lines is the "
              "tail: the mean sits near a minute while the worst case reaches an hour.",
              x="month", x_unit="time:MMM YY", unit="s", decimals=0, legend=True,
              styles={"mean": fixed(CYAN), "worst": fixed(CRIT)}),

        bars("Rows loaded per IoT batch",
             f"""SELECT file_name AS file, sum(rows_loaded) AS readings
                 FROM staging.ingest_batch {bt} GROUP BY 1 ORDER BY 1""", pos(0, 14, 12, 9),
             "The initial extract against each refresh, so the oversampling volume is visible "
             "next to the baseline it was generated from.",
             unit="locale", horizontal=True, color=BLUE),
        table("Reading quality and arrival",
              f"""SELECT reading_quality AS quality,
                         CASE WHEN late_arrival_flag THEN 'late' ELSE 'on time' END AS arrival,
                         count(*) AS readings,
                         round(avg(data_latency_seconds)::numeric, 1) AS "mean lag s",
                         max(data_latency_seconds) AS "worst lag s",
                         round((100.0 * count(*) / sum(count(*)) OVER ())::numeric, 2) AS "share %"
                  {STG} GROUP BY 1, 2 ORDER BY 3 DESC""", pos(12, 14, 12, 9),
              "Every reading classified two ways: whether the source trusts the measurement, "
              "and whether it arrived inside the stream's own latency budget. Suspect readings "
              "are loaded, not dropped - the source graded them, and discarding them would "
              "hide a sensor that is failing.",
              overrides=[gauge_override("share %", SLATE)]),

        table("Data quality rules fired on the IoT feed",
              f"""SELECT rule, severity,
                         count(*) AS rows,
                         count(DISTINCT batch_id) AS batches,
                         min(logged_at) AS "first seen"
                  FROM staging.dq_issue WHERE {IOT}
                  GROUP BY 1, 2 ORDER BY 3 DESC""", pos(0, 23, 12, 9),
              "Which validation rules the sensor feed trips. A reject quarantines the row; a "
              "warning loads it and records the discrepancy, which is how the 320 rows whose "
              "ThresholdBreachFlag disagrees with its own two components are kept rather than "
              "silently discarded.",
              overrides=[text_override("severity", **{
                  "custom.cellOptions": {"type": "color-text"},
                  "mappings": [{"type": "value", "options": {
                      "reject": {"color": CRIT, "index": 0},
                      "warn": {"color": WARN, "index": 1}}}]})]),
        table("IoT stream batches",
              f"""SELECT batch_id, file_name AS file, status,
                         rows_read AS read, rows_loaded AS loaded,
                         rows_malformed AS malformed, rows_valid AS valid,
                         rows_rejected AS rejected, rows_with_warnings AS warned,
                         round(duration_seconds, 2) AS seconds,
                         round((rows_loaded / NULLIF(duration_seconds, 0))::numeric, 0)
                             AS "readings/sec",
                         started_at AS started
                  FROM staging.ingest_batch WHERE {IOT}
                  ORDER BY batch_id DESC LIMIT 25""", pos(12, 23, 12, 9),
              "Every IoT batch the pipeline has seen, newest first. Re-delivering a file it "
              "has already loaded shows as skipped_duplicate rather than loading the rows "
              "twice, which is what makes the five-minute schedule safe.",
              overrides=[text_override("status", **{
                  "custom.cellOptions": {"type": "color-text"},
                  "mappings": [{"type": "value", "options": {
                      "validated": {"color": GOOD, "index": 0},
                      "loaded": {"color": CYAN, "index": 1},
                      "failed": {"color": CRIT, "index": 2},
                      "skipped_duplicate": {"color": MUTED, "index": 3}}}]})]),
    ]
    return dashboard("de-stream-ingestion", "Pipeline: streaming ingestion (IoT)",
                     "Throughput, end-to-end latency and dropped records for the IoT sensor "
                     "stream - the project's only streaming source. Batch file ingestion is "
                     "measured on its own dashboard.",
                     panels, tags=("pharma-sdi",), time=TIME_ALL,
                     sections=[(4, "Throughput and latency"), (22, "What the pipeline refused")])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, build in (("eet-cold-chain", cold_chain),
                        ("eet-lot-journey", lot_journey),
                        ("eet-trace-lookup", trace_lookup),
                        ("de-stream-ingestion", stream_ingestion)):
        (OUT / f"{name}.json").write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n",
                                          encoding="utf-8")
        print("wrote", name)


if __name__ == "__main__":
    main()