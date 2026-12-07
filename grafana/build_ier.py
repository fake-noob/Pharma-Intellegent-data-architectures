"""Business-intelligence dashboards for Phase 2 (Inventory, Expiry & Replenishment).

Called by build_dashboards.py. Three dashboards, one per dashboard in the project plan:
  1. Regional warehouse stockout vs overstock threshold monitoring
  2. Near-expiry risk matrix (30/60/90 days) with financial value at risk
  3. FEFO compliance score per warehouse, with the replenishment inflow behind it

Design decisions:
  * FactInventorySnapshot is a PERIODIC SNAPSHOT. Balances are semi-additive: they may be
    summed across lots, zones and warehouses on one date, never across dates. Every balance
    panel is therefore pinned to a snapshot date ("as at"), and the trends plot one point
    per date rather than a running total.
  * Movement measures (received, shipped, expired, damaged) are fully additive and are the
    only ones summed over a period.
  * Ratios are ratio-of-sums (sum the numerator and denominator, then divide), NULL on a zero
    denominator, exactly as in Phase 1.
  * Two thresholds are OURS, not the source's, and both are stated in the panel descriptions:
    overstock = a lot filling more than 80% of its allocated bin (peak observed utilisation is
    87%, so a 90% rule would never fire), and near-term expiry risk = 90 days or less.
  * Colour carries meaning: slate for a baseline, cyan for volume, green on target, amber for
    watch, coral for failing. Expiry bands run amber to coral as the horizon shortens.
"""
from __future__ import annotations

import json

from build_bi import query_var
from build_dashboards import (AQUA, BLUE, CRIT, CYAN, GOOD, ORANGE, OUT, SLATE, WARN, bars,
                              dashboard, gauge_override, pos, stat, table, text_override, trend)

MUTED = "#898781"
TIME_ALL = {"from": "2023-01-01T00:00:00.000Z", "to": "now"}

# Expiry bands, shortest horizon first. One colour per band, reused on every panel.
BUCKETS = [("Expired", "#991B1B"), ("0-30 days", CRIT), ("31-60 days", "#F97316"),
           ("61-90 days", WARN), ("91-180 days", BLUE), ("Over 180 days", SLATE)]
BUCKET_COLORS = dict(BUCKETS)

V_WAREHOUSE = query_var("warehouse", "Warehouse",
                        "SELECT DISTINCT warehouse_name FROM mart.dim_warehouse "
                        "WHERE is_current AND warehouse_key <> 0 ORDER BY 1")

# "As at" = the most recent snapshot in the warehouse. Balances are read at this date and
# never summed across dates.
LATEST = "(SELECT max(snapshot_date) FROM mart.agg_inventory_daily)"
WH_FILTER = "warehouse_name IN ($warehouse)"
DAY_MS = "extract(epoch FROM snapshot_date) * 1000"


# ------------------------------------------------------------ 1. stock position
def stock_position() -> dict:
    at_latest = f"FROM mart.agg_inventory_daily WHERE snapshot_date = {LATEST} AND {WH_FILTER}"
    panels = [
        stat("Stock on hand", f"SELECT sum(closing_quantity_packs) {at_latest}", pos(0, 0, 4, 4),
             "Packs on hand at the most recent snapshot date. This is a semi-additive balance: it is "
             "summed across lots and warehouses on one date and is never summed across dates.",
             unit="locale"),
        stat("Stock value", f"SELECT sum(stock_value_usd) {at_latest}", pos(4, 0, 4, 4),
             "Closing packs valued at each medicine's wholesale price, at the latest snapshot date.",
             unit="currencyUSD", decimals=0),
        stat("Lots on hand", f"SELECT sum(lots) {at_latest}", pos(8, 0, 4, 4),
             "Warehouse lots present in the latest snapshot. A lot leaves the snapshot once it is "
             "fully depleted.", unit="locale"),
        stat("Stockout lots", f"SELECT coalesce(sum(stockout_lots), 0) {at_latest}", pos(12, 0, 4, 4),
             "Lots the source flags as stocked out at the latest snapshot date.",
             thresholds=[(None, GOOD), (1, WARN), (5, CRIT)]),
        stat("Over 80% of bin", f"SELECT coalesce(sum(overstocked_lots), 0) {at_latest}", pos(16, 0, 4, 4),
             "Lots filling more than 80% of their allocated bin. The 80% line is our overstock "
             "threshold, not the source's: peak observed utilisation is 87%, so a 90% rule would "
             "never fire.", thresholds=[(None, GOOD), (1, WARN), (20, CRIT)]),
        stat("Bin utilisation",
             f"SELECT 100.0 * sum(closing_quantity_packs) / NULLIF(sum(allocated_bin_capacity_packs), 0) "
             f"{at_latest}", pos(20, 0, 4, 4),
             "Packs on hand / allocated bin capacity x 100, at the latest snapshot date. A ratio of "
             "sums, not an average of per-lot percentages.", unit="percent", decimals=1,
             thresholds=[(None, GOOD), (70, WARN), (85, CRIT)]),
        bars("Stock on hand by warehouse",
             f"""SELECT warehouse_name AS warehouse, sum(closing_quantity_packs) AS packs
                 {at_latest} GROUP BY 1 ORDER BY 2 DESC""", pos(0, 4, 12, 9),
             "Packs on hand per warehouse at the latest snapshot date.", color=CYAN, unit="locale"),
        bars("Bin utilisation by warehouse",
             f"""SELECT warehouse_name AS warehouse,
                        100.0 * sum(closing_quantity_packs)
                             / NULLIF(sum(allocated_bin_capacity_packs), 0) AS "utilisation"
                 {at_latest} GROUP BY 1 ORDER BY 2 DESC""", pos(12, 4, 12, 9),
             "Bin utilisation per warehouse at the latest snapshot date, with the 80% overstock line "
             "marked. Green below 70%, amber to 85%, coral above.", unit="percent", decimals=1,
             thresholds=[(None, GOOD), (70, WARN), (85, CRIT)], threshold_style="dashed"),

        trend("Stock on hand over time",
              f"""SELECT {DAY_MS} AS day, sum(closing_quantity_packs) AS packs
                  FROM mart.agg_inventory_daily
                  WHERE $__timeFilter(snapshot_date) AND {WH_FILTER}
                  GROUP BY 1 ORDER BY 1""", pos(0, 13, 12, 9),
              "Packs on hand at each snapshot date. One point per date: this is a series of balances, "
              "not a cumulative total.", x="day", x_unit="time:DD MMM YY", unit="locale", color=CYAN),
        trend("Peak lots in stockout by month",
              f"""SELECT extract(epoch FROM date_trunc('month', snapshot_date)) * 1000 AS month,
                         max(daily) AS "peak stockout lots"
                  FROM (SELECT snapshot_date, sum(stockout_lots) AS daily
                        FROM mart.agg_inventory_daily
                        WHERE $__timeFilter(snapshot_date) AND {WH_FILTER}
                        GROUP BY 1) d
                  GROUP BY 1 ORDER BY 1""", pos(12, 13, 12, 9),
              "The worst single day in each month, measured as lots flagged stocked out. A monthly "
              "peak rather than a daily series: 1,074 daily bars hide the pattern. Max is a valid "
              "reduction of a semi-additive balance; a sum across days would not be.",
              x="month", x_unit="time:MMM YY", color=CRIT, as_bars=True),

        table("Warehouse position as at the latest snapshot",
              f"""SELECT warehouse_name AS warehouse, warehouse_state AS state,
                         sum(lots) AS lots,
                         sum(closing_quantity_packs) AS packs,
                         round(sum(stock_value_usd)) AS "value (USD)",
                         round((100.0 * sum(closing_quantity_packs)
                              / NULLIF(sum(allocated_bin_capacity_packs), 0))::numeric, 1) AS "bin %",
                         sum(stockout_lots) AS stockout,
                         sum(near_expiry_lots) AS "near expiry",
                         sum(fefo_breach_lots) AS "FEFO breach",
                         sum(overstocked_lots) AS "over 80%"
                  {at_latest} GROUP BY 1, 2 ORDER BY 4 DESC""", pos(0, 22, 24, 10),
              "Every warehouse at the latest snapshot date. Sort by any column by clicking its header.",
              overrides=[text_override("warehouse", **{"custom.width": 250}),
                         text_override("state", **{"custom.width": 80}),
                         gauge_override("packs", CYAN, unit="locale", min=0),
                         gauge_override("value (USD)", ORANGE, unit="currencyUSD", min=0),
                         gauge_override("bin %", BLUE, unit="percent", min=0, max=100)],
              sort="packs"),
    ]
    return dashboard("ier-stock-position",
                     "Inventory: stock position, stockouts and overstock",
                     "Where stock sits across the six warehouses, which lots are stocked out, and "
                     "which are filling their bins. Balances are read as at a snapshot date.",
                     panels, tags=("pharma-ier",), templating=[V_WAREHOUSE], time=TIME_ALL)


# --------------------------------------------------------------- 2. expiry risk
def expiry_risk() -> dict:
    latest_b = ("(SELECT max(snapshot_date) FROM mart.agg_expiry_bucket_daily)")
    at_latest = (f"FROM mart.agg_expiry_bucket_daily WHERE snapshot_date = {latest_b} "
                 f"AND {WH_FILTER}")
    near = "expiry_bucket IN ('Expired', '0-30 days', '31-60 days', '61-90 days')"
    panels = [
        stat("Value at risk",
             f"SELECT coalesce(sum(value_at_risk_usd), 0) {at_latest} AND {near}", pos(0, 0, 4, 4),
             "Wholesale value of stock expiring within 90 days, at the latest snapshot date. "
             "The 90-day horizon is our definition of near-term risk, not the source's.",
             unit="currencyUSD", decimals=0, thresholds=[(None, GOOD), (10000, WARN), (50000, CRIT)]),
        stat("Packs at risk",
             f"SELECT coalesce(sum(closing_quantity_packs), 0) {at_latest} AND {near}", pos(4, 0, 4, 4),
             "Packs expiring within 90 days at the latest snapshot date.", unit="locale"),
        stat("Lots at risk", f"SELECT coalesce(sum(lots), 0) {at_latest} AND {near}", pos(8, 0, 4, 4),
             "Warehouse lots expiring within 90 days at the latest snapshot date.",
             thresholds=[(None, GOOD), (1, WARN), (10, CRIT)]),
        stat("Expired lots",
             f"SELECT coalesce(sum(lots), 0) {at_latest} AND expiry_bucket = 'Expired'", pos(12, 0, 4, 4),
             "Lots whose expiry date has passed and which are still on the snapshot. Packs may be "
             "zero: the lot is held for disposal rather than sale.",
             thresholds=[(None, GOOD), (1, CRIT)]),
        stat("Total value", f"SELECT sum(value_at_risk_usd) {at_latest}", pos(16, 0, 4, 4),
             "Wholesale value of all stock on hand at the latest snapshot date, across every band.",
             unit="currencyUSD", decimals=0),
        stat("Share at risk",
             f"""SELECT 100.0 * sum(value_at_risk_usd) FILTER (WHERE {near})
                      / NULLIF(sum(value_at_risk_usd), 0) {at_latest}""", pos(20, 0, 4, 4),
             "Value expiring within 90 days / total stock value x 100, at the latest snapshot date. "
             "A ratio of sums.", unit="percent", decimals=2,
             thresholds=[(None, GOOD), (1, WARN), (5, CRIT)]),

        bars("Risk matrix: value at risk by warehouse and expiry band",
             f"""SELECT warehouse_name AS warehouse,
                        sum(value_at_risk_usd) FILTER (WHERE expiry_bucket = 'Expired')     AS "Expired",
                        sum(value_at_risk_usd) FILTER (WHERE expiry_bucket = '0-30 days')   AS "0-30 days",
                        sum(value_at_risk_usd) FILTER (WHERE expiry_bucket = '31-60 days')  AS "31-60 days",
                        sum(value_at_risk_usd) FILTER (WHERE expiry_bucket = '61-90 days')  AS "61-90 days",
                        sum(value_at_risk_usd) FILTER (WHERE expiry_bucket = '91-180 days') AS "91-180 days"
                 {at_latest} GROUP BY 1 ORDER BY 1""", pos(0, 4, 14, 10),
             "The plan's risk matrix: each warehouse's stock value split by how soon it expires. "
             "Stock over 180 days is excluded so the near-term bands stay readable. Bands run coral "
             "to blue as the horizon lengthens.",
             stacked=True, horizontal=True, unit="currencyUSD", legend=True,
             series_colors={k: v for k, v in BUCKET_COLORS.items() if k != "Over 180 days"}),
        bars("Value at risk by expiry band",
             f"""SELECT expiry_bucket AS band, sum(value_at_risk_usd) AS "value at risk"
                 {at_latest} GROUP BY 1, expiry_bucket_order ORDER BY expiry_bucket_order""",
             pos(14, 4, 10, 10),
             "All stock on hand at the latest snapshot date, grouped by expiry band. The last band "
             "dwarfs the rest, which is the point: near-term risk is a small slice of a large stock.",
             horizontal=True, unit="currencyUSD", color_by=None, color=ORANGE),

        trend("Value expiring within 90 days, over time",
              f"""SELECT {DAY_MS} AS day, sum(value_at_risk_usd) AS "value at risk"
                  FROM mart.agg_expiry_bucket_daily
                  WHERE $__timeFilter(snapshot_date) AND {WH_FILTER} AND {near}
                  GROUP BY 1 ORDER BY 1""", pos(0, 14, 24, 9),
              "Near-term expiry exposure at each snapshot date. Peaks are lots approaching expiry "
              "together; a fall is either disposal or sale.", x="day", x_unit="time:DD MMM YY",
              unit="currencyUSD", color=WARN),

        table("Lots closest to expiry",
              f"""SELECT warehouse_name AS warehouse, warehouse_lot_id AS lot,
                         generic_name AS medicine,
                         CASE WHEN cold_chain_flag THEN 'cold chain' ELSE 'ambient' END AS storage,
                         batch_expiry_date AS expires,
                         days_to_expiry AS "days left",
                         expiry_bucket AS band,
                         closing_quantity_packs AS packs,
                         round(stock_value_usd) AS "value (USD)"
                  FROM mart.agg_lot_latest
                  WHERE {WH_FILTER} AND closing_quantity_packs > 0
                  ORDER BY days_to_expiry ASC LIMIT 25""", pos(0, 23, 24, 12),
              "The 25 lots with stock on hand closest to expiry, newest snapshot per lot. These are "
              "the lots to move, discount or write off first.",
              overrides=[text_override("warehouse", **{"custom.width": 210}),
                         text_override("lot", **{"custom.width": 150}),
                         text_override("medicine", **{"custom.width": 170}),
                         text_override("storage", **{"custom.width": 110,
                                                     "custom.cellOptions": {"type": "color-text"},
                                                     "mappings": [{"type": "value", "options": {
                                                         "cold chain": {"color": ORANGE, "index": 0},
                                                         "ambient": {"color": "#94A3B8", "index": 1}}}]}),
                         text_override("days left", **{"custom.width": 100}),
                         gauge_override("packs", CYAN, unit="locale", min=0),
                         gauge_override("value (USD)", ORANGE, unit="currencyUSD", min=0)]),
    ]
    return dashboard("ier-expiry-risk",
                     "Expiry: near-expiry risk matrix and value at risk",
                     "How much stock expires within 30, 60 and 90 days, what it is worth, and which "
                     "lots to act on first.",
                     panels, tags=("pharma-ier",), templating=[V_WAREHOUSE], time=TIME_ALL)


# ------------------------------------------------- 3. FEFO and replenishment
def fefo_replenishment() -> dict:
    inv = f"FROM mart.agg_inventory_daily WHERE snapshot_date = {LATEST} AND {WH_FILTER}"
    dlv = f"FROM mart.agg_inbound_delivery_month WHERE {WH_FILTER}"
    panels = [
        stat("FEFO compliance",
             f"""SELECT 100.0 * sum(fefo_compliant_lots) / NULLIF(sum(lots), 0) {inv}""",
             pos(0, 0, 4, 4),
             "Lots picked first-expired-first-out / all lots x 100, at the latest snapshot date. "
             "A ratio of sums. The source supplies the FEFO flag; it is not recalculated here.",
             unit="percent", decimals=2, thresholds=[(None, CRIT), (95, WARN), (99, GOOD)]),
        stat("FEFO breaches", f"SELECT coalesce(sum(fefo_breach_lots), 0) {inv}", pos(4, 0, 4, 4),
             "Lots that broke first-expired-first-out at the latest snapshot date.",
             thresholds=[(None, GOOD), (1, WARN), (5, CRIT)]),
        stat("OTIF", f"""SELECT 100.0 * sum(otif_lines) / NULLIF(sum(shipment_lines), 0) {dlv}""",
             pos(8, 0, 4, 4),
             "Inbound shipment lines delivered on time AND in full / all lines x 100. OTIF is "
             "stricter than on-time alone, which is why the two tiles differ.",
             unit="percent", decimals=2, thresholds=[(None, CRIT), (85, WARN), (90, GOOD)]),
        stat("On time", f"""SELECT 100.0 * sum(on_time_lines) / NULLIF(sum(shipment_lines), 0) {dlv}""",
             pos(12, 0, 4, 4),
             "Inbound shipment lines delivered on or before the promised date / all lines x 100.",
             unit="percent", decimals=2, thresholds=[(None, CRIT), (90, WARN), (95, GOOD)]),
        stat("Lead time",
             f"""SELECT sum(avg_lead_time_days * shipment_lines) / NULLIF(sum(shipment_lines), 0) {dlv}""",
             pos(16, 0, 4, 4),
             "Days from dispatch to actual delivery, weighted by shipment lines so a busy month "
             "counts more than a quiet one.", unit="d", decimals=2),
        stat("Damaged packs", f"SELECT coalesce(sum(damaged_quantity_packs), 0) {dlv}", pos(20, 0, 4, 4),
             "Packs recorded as damaged on arrival, across all inbound shipment lines. Damage is "
             "deducted at putaway, so these packs never enter stock.", unit="locale",
             thresholds=[(None, GOOD), (1, WARN)]),

        bars("FEFO compliance by warehouse",
             f"""SELECT warehouse_name AS warehouse,
                        100.0 * sum(fefo_compliant_lots) / NULLIF(sum(lots), 0) AS compliance
                 {inv} GROUP BY 1 ORDER BY 2 ASC""", pos(0, 4, 12, 9),
             "FEFO compliance per warehouse at the latest snapshot date, worst first. The 95% line is "
             "our target, not the source's.", unit="percent", decimals=2, soft_max=100,
             thresholds=[(None, CRIT), (95, WARN), (99, GOOD)], threshold_style="dashed"),
        trend("FEFO compliance by month",
              f"""SELECT extract(epoch FROM date_trunc('month', snapshot_date)) * 1000 AS month,
                         100.0 * sum(fefo_compliant_lots) / NULLIF(sum(lots), 0) AS compliance
                  FROM mart.agg_inventory_daily
                  WHERE $__timeFilter(snapshot_date) AND {WH_FILTER}
                  GROUP BY 1 ORDER BY 1""", pos(12, 4, 12, 9),
              "FEFO compliance per month, as a ratio of sums: compliant lot-days divided by all "
              "lot-days in the month. Monthly rather than daily, because 1,074 daily points hide "
              "the trend.", x="month", x_unit="time:MMM YY", unit="percent", decimals=1,
              color=GOOD, soft_min=90, soft_max=100),

        bars("OTIF by carrier",
             f"""SELECT carrier_name AS carrier,
                        100.0 * sum(otif_lines) / NULLIF(sum(shipment_lines), 0) AS otif
                 {dlv} GROUP BY 1 ORDER BY 2 DESC""", pos(0, 13, 12, 9),
             "On-time-in-full rate per carrier across all inbound shipment lines. Bands are set "
             "to the spread actually present in the data (86.5% to 91.0%), so the chart separates "
             "carriers instead of colouring every one of them red.",
             unit="percent", decimals=2, soft_max=100,
             thresholds=[(None, CRIT), (88, WARN), (90, GOOD)], threshold_style="dashed"),
        trend("Inbound packs received by month",
              f"""SELECT extract(epoch FROM to_date(year_month, 'YYYY-MM')) * 1000 AS month,
                         sum(received_quantity_packs) AS "received packs"
                  {dlv} GROUP BY 1 ORDER BY 1""", pos(12, 13, 12, 9),
              "Packs received into the warehouses each month. Received quantities are fully "
              "additive, unlike the stock balances on the other dashboards.",
              x="month", x_unit="time:MMM YY", unit="locale", color=BLUE, as_bars=True),

        table("Carrier and route performance",
              f"""SELECT carrier_name AS carrier, transport_mode AS mode,
                         count(DISTINCT warehouse_name) AS warehouses,
                         sum(shipment_lines) AS lines,
                         sum(shipped_quantity_packs) AS "packs shipped",
                         sum(damaged_quantity_packs) AS damaged,
                         sum(short_quantity_packs) AS short,
                         round((100.0 * sum(on_time_lines)
                              / NULLIF(sum(shipment_lines), 0))::numeric, 2) AS "on time %",
                         round((100.0 * sum(otif_lines)
                              / NULLIF(sum(shipment_lines), 0))::numeric, 2) AS "OTIF %",
                         round((sum(avg_lead_time_days * shipment_lines)
                              / NULLIF(sum(shipment_lines), 0))::numeric, 2) AS "lead days",
                         round(sum(freight_cost_usd)) AS "freight (USD)"
                  {dlv} GROUP BY 1, 2 ORDER BY 9 ASC""", pos(0, 22, 24, 10),
              "Every carrier and transport mode, ranked by OTIF, worst first. Lead days are weighted "
              "by shipment lines.",
              overrides=[text_override("carrier", **{"custom.width": 230}),
                         text_override("mode", **{"custom.width": 150}),
                         gauge_override("packs shipped", CYAN, unit="locale", min=0),
                         gauge_override("OTIF %", GOOD, unit="percent", min=0, max=100),
                         gauge_override("on time %", BLUE, unit="percent", min=0, max=100)]),
    ]
    return dashboard("ier-fefo-replenishment",
                     "FEFO compliance and replenishment inflow",
                     "Whether stock is picked first-expired-first-out, and how reliably the plants "
                     "and carriers replenish each warehouse.",
                     panels, tags=("pharma-ier",), templating=[V_WAREHOUSE], time=TIME_ALL)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, build in (("ier-stock-position", stock_position),
                        ("ier-expiry-risk", expiry_risk),
                        ("ier-fefo-replenishment", fefo_replenishment)):
        (OUT / f"{name}.json").write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n",
                                          encoding="utf-8")
        print("wrote", name)


if __name__ == "__main__":
    main()