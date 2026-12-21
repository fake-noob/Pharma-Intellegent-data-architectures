"""Phase 4: the All-Integrated (AI) dashboards.

Called by build_dashboards.py. Two dashboards:
  1. 360 inventory intelligence, built on one table that no single mart can produce:
     agg_inventory_360_month puts Phase 1's demand next to Phase 2's stock and splits
     that stock by what Phase 3 can actually vouch for.
  2. Pipeline health: every feed, mart and publish of all three phases on one page.

Design decisions:
  * GRAIN IS MEDICINE x MONTH. fact_sales carries no warehouse key, so demand exists at
    medicine level only. Allocating it across six warehouses would be an invention, so
    the grain stops where the data stops, and the dashboard says so.
  * DAYS OF COVER IS NON-ADDITIVE. It is a ratio and is never summed across rows: every
    headline figure is sum(stock) / (sum(demand)/days), a ratio of sums, so a slow-moving
    medicine with 568 days of cover cannot drag the warehouse figure.
  * THREE VERDICTS, NOT TWO. A lot with no storage reading has zero breaches over zero
    readings. Counting it as clean is the error the Phase 3 trace dashboard was built to
    avoid, and it would be worse here because the number drives a cover calculation.
    Stock is therefore split verified / breached / unverified and the three are shown
    side by side, never rolled into one "unvouched" bar.
  * Colour carries meaning: green verified, coral breached, grey unverified - grey because
    unknown is neither good nor bad.
"""
from __future__ import annotations

import json

from build_dashboards import (AQUA, BLUE, CRIT, GOOD, NONZERO_BAD, ORANGE, OUT, SLATE, WARN, bars,
                              dashboard, fixed, gauge_override, pos, stat, table, text_override,
                              trend)

MUTED = "#898781"
TIME_ALL = {"from": "2023-01-01T00:00:00.000Z", "to": "now"}

T = "mart.agg_inventory_360_month"
LATEST = f"(SELECT max(year_month) FROM {T})"
NOW = f"FROM {T} WHERE year_month = {LATEST}"
MONTH_MS = "extract(epoch FROM to_date(year_month, 'YYYY-MM')) * 1000"


def inventory_360() -> dict:
    panels = [
        stat("Stock on hand", f"SELECT sum(closing_quantity_packs) {NOW}", pos(0, 0, 4, 4),
             "Packs held at the last snapshot day of the most recent month, across all six "
             "warehouses. A snapshot balance is semi-additive: summed across medicines on one "
             "date, never across dates.", unit="none"),
        stat("Days of cover",
             f"""SELECT sum(closing_quantity_packs)
                      / NULLIF(sum(demand_packs) / max(days_in_month)::numeric, 0) {NOW}""",
             pos(4, 0, 4, 4),
             "How long the stock would last at the month's demand rate. A ratio of sums, so "
             "it is the warehouse's cover rather than an average of per-medicine figures.",
             decimals=1),
        stat("Vouched cover",
             f"""SELECT sum(verified_packs)
                      / NULLIF(sum(demand_packs) / max(days_in_month)::numeric, 0) {NOW}""",
             pos(8, 0, 4, 4),
             "The same calculation over verified stock only - lots measured in both storage "
             "and transit with no breach recorded. The gap between this and the figure to its "
             "left is what the three marts together reveal and none of them can show alone.",
             decimals=1, thresholds=[(None, CRIT), (14, WARN), (30, GOOD)]),
        stat("Breached stock",
             f"""SELECT 100.0 * sum(breached_packs)
                      / NULLIF(sum(closing_quantity_packs), 0) {NOW}""", pos(12, 0, 4, 4),
             "Share of stock on lots where a cold-chain breach was recorded. Measured and "
             "failed.", unit="percent", decimals=1,
             thresholds=[(None, GOOD), (5, WARN), (20, CRIT)]),
        stat("Never measured",
             f"""SELECT 100.0 * sum(unverified_packs)
                      / NULLIF(sum(closing_quantity_packs), 0) {NOW}""", pos(16, 0, 4, 4),
             "Share of stock on lots no storage sensor ever covered. Neither a pass nor a "
             "fail. Only two of each warehouse's twelve ambient zones carry a logger, which "
             "is why this figure is large.", unit="percent", decimals=1,
             thresholds=[(None, SLATE)]),
        stat("At risk, 90d", f"SELECT sum(value_at_risk_usd) {NOW}", pos(20, 0, 4, 4),
             "Value of stock expiring within 90 days of the snapshot date.",
             unit="currencyUSD", decimals=0),

        trend("Cover, and the part of it we can stand behind",
              f"""SELECT {MONTH_MS} AS month,
                         sum(closing_quantity_packs)
                           / NULLIF(sum(demand_packs) / max(days_in_month)::numeric, 0)
                           AS "days of cover",
                         sum(verified_packs)
                           / NULLIF(sum(demand_packs) / max(days_in_month)::numeric, 0)
                           AS "verified cover"
                  FROM {T} GROUP BY 1 ORDER BY 1""", pos(0, 5, 12, 9),
              "Both lines are ratios of sums. The distance between them is stock the "
              "warehouse holds but cannot evidence - the measure this mart exists to produce.",
              x="month", x_unit="time:MMM YY", decimals=1, legend=True,
              styles={"days of cover": fixed(BLUE), "verified cover": fixed(GOOD)}),

        trend("Stock by what the cold chain can prove",
              f"""SELECT {MONTH_MS} AS month,
                         sum(verified_packs)   AS "verified",
                         sum(breached_packs)   AS "breached",
                         sum(unverified_packs) AS "never measured"
                  FROM {T} GROUP BY 1 ORDER BY 1""", pos(12, 5, 12, 9),
              "Month-end stock split three ways. Verified is small not because the warehouse "
              "is failing but because the sensor network covers two of twelve ambient zones; "
              "the grey band is the cost of that gap, in packs.",
              x="month", x_unit="time:MMM YY", as_bars=True, stacked=True, legend=True,
              styles={"verified": fixed(GOOD), "breached": fixed(CRIT),
                      "never measured": fixed(MUTED)}),

        bars("Longest cover, latest month",
             f"""SELECT generic_name AS medicine, round(days_of_cover::numeric, 0) AS "days"
                 {NOW} AND days_of_cover IS NOT NULL
                 ORDER BY days_of_cover DESC LIMIT 10""", pos(0, 14, 12, 9),
             "Medicines holding the most stock relative to their own demand. These are the "
             "overstock candidates: capital and shelf space committed well ahead of need.",
             color=ORANGE, decimals=0),

        bars("Thinnest cover, latest month",
             f"""SELECT generic_name AS medicine, round(days_of_cover::numeric, 1) AS "days"
                 {NOW} AND days_of_cover IS NOT NULL
                 ORDER BY days_of_cover ASC LIMIT 10""", pos(12, 14, 12, 9),
             "Medicines closest to running out at the current demand rate. Read with the "
             "verified column in the table below: thin cover that is also unverified is the "
             "worst combination in the warehouse.",
             color=CRIT, decimals=1),

        table("The 360 view, latest month",
              f"""SELECT generic_name AS "medicine", disease_category AS "category",
                         demand_packs AS "demand", closing_quantity_packs AS "stock",
                         round(days_of_cover::numeric, 1) AS "cover days",
                         verified_packs AS "verified", breached_packs AS "breached",
                         unverified_packs AS "never measured",
                         round(value_at_risk_usd::numeric, 0) AS "at risk 90d"
                  {NOW} ORDER BY days_of_cover DESC NULLS LAST""", pos(0, 23, 24, 11),
              "One row per medicine. Demand comes from Phase 1, stock and expiry value from "
              "Phase 2, and the three verdict columns from Phase 3. No single mart can "
              "produce this row.",
              overrides=[gauge_override("cover days", BLUE),
                         text_override("verified", color=GOOD),
                         text_override("breached", color=CRIT),
                         text_override("never measured", color=MUTED)],
              sort=None),
    ]
    return dashboard("ai-inventory-360", "All-integrated: 360 inventory intelligence",
                     "Phase 1 demand, Phase 2 stock and Phase 3 cold-chain evidence on one "
                     "page. Grain is medicine x month: fact_sales carries no warehouse key, "
                     "so demand exists at medicine level only and is not allocated across "
                     "warehouses. Cover figures are ratios of sums and are never averaged.",
                     panels, tags=("pharma-ai",), time=TIME_ALL,
                     sections=[(5, "Cover over time"), (14, "Where the stock sits")])


# ------------------------------------------------------------------ 2. pipeline health
P1, P2, P3, P4 = "Phase 1 SDI", "Phase 2 IER", "Phase 3 EET", "Phase 4 AI"
PHASE_COLOR = {P1: BLUE, P2: ORANGE, P3: AQUA}
OK_BATCH = "status IN ('loaded', 'validated')"

# Which phase introduced each feed. An unknown feed shows as 'unassigned' instead of vanishing.
FEED_PHASE = f"""CASE WHEN source_name IN ('medicine_master', 'pharmacy_sales', 'hospital_demand') THEN '{P1}'
                      WHEN source_name IN ('production_batch', 'inbound_delivery', 'warehouse_snapshot') THEN '{P2}'
                      WHEN source_name = 'iot_reading' THEN '{P3}' ELSE 'unassigned' END"""

# Which mart owns each warehouse table; same grouping as pipeline/publish.py.
MART_TABLES = {
    P1: ("dim_date", "dim_medicine", "dim_pharmacy", "dim_hospital", "dim_sales_context",
         "dim_demand_context", "fact_sales", "fact_hospital_demand", "agg_sales_month",
         "agg_hospital_demand_month"),
    P2: ("dim_warehouse", "dim_storage_zone", "dim_lot", "dim_plant", "dim_carrier",
         "dim_inventory_context", "dim_delivery_context", "dim_production_context",
         "fact_inventory_snapshot", "fact_inbound_delivery", "fact_production_batch",
         "agg_inventory_daily", "agg_expiry_bucket_daily", "agg_lot_latest",
         "agg_inbound_delivery_month", "agg_production_month"),
    P3: ("dim_device", "dim_sensor_context", "fact_sensor_reading", "fact_lot_trace",
         "agg_coldchain_daily", "agg_coldchain_hourly", "agg_coldchain_shipment",
         "agg_lot_trace", "agg_chain_cycle_month"),
    P4: ("agg_inventory_360_month",),
    "Pipeline logs": ("etl_batch_load", "etl_query_log"),
}
MART_OF = "CASE " + " ".join(
    "WHEN s.table_name IN ({}) THEN '{}'".format(", ".join(f"'{t}'" for t in tables), mart)
    for mart, tables in MART_TABLES.items()) + " ELSE 'unassigned' END"

# Too large to publish: the dashboards read their aggregates instead (pipeline/publish.py).
NOT_PUBLISHED = "('fact_sales', 'fact_inventory_snapshot', 'fact_sensor_reading', 'fact_lot_trace')"

# Parity, measured live. publish.py checks parity inside its transaction and rolls back on a
# mismatch, so a failed check leaves no row to read. This repeats the row-count half of the
# check: the DuckDB count recorded at publish against a count of the Postgres table now.
PARITY = f"""
    SELECT {MART_OF} AS mart, s.table_name, s.row_count AS duck_rows,
           CASE WHEN t.tablename IS NOT NULL THEN
               (xpath('/row/c/text()', query_to_xml(
                   format('SELECT count(*) AS c FROM mart.%I', t.tablename), false, true, '')))[1]::text::bigint
           END AS pg_rows
    FROM mart.table_stats s
    LEFT JOIN pg_tables t ON t.schemaname = 'mart' AND t.tablename = s.table_name
    WHERE s.table_name NOT IN {NOT_PUBLISHED}"""


def pipeline_health() -> dict:
    red_if_any = [(None, GOOD), (1, CRIT)]
    none_ok = [{"type": "value", "options": {"0": {"text": "✔ none", "color": GOOD}}}]
    panels = [
        stat("Publish age",
             "SELECT extract(epoch FROM now() - max(published_at)) / 60 FROM mart.publish_log",
             pos(0, 0, 4, 4),
             "Minutes since the last successful publish, the final step of every refresh DAG. "
             "eet_refresh runs every five minutes, so amber (10) means a missed tick and red "
             "(30) means the schedule has stopped. It does not say which DAG published: run "
             "history per DAG is in Airflow, which this read-only login cannot see.",
             unit="m", decimals=0, thresholds=[(None, GOOD), (10, WARN), (30, CRIT)]),
        stat("Batches loaded",
             f"SELECT count(*) FROM staging.ingest_batch WHERE {OK_BATCH}", pos(4, 0, 4, 4),
             "Source files staged and validated since the start, across all seven feeds. "
             "Re-delivered files that were skipped as duplicates are not counted."),
        stat("Failed batches",
             "SELECT count(*) FROM staging.ingest_batch WHERE status = 'failed'",
             pos(8, 0, 4, 4),
             "Files the pipeline refused outright, since the start. The last table on this page "
             "gives the reason and whether a good copy of the same file is loaded.",
             thresholds=red_if_any, mappings=none_ok),
        stat("Reject rate",
             f"""SELECT 100.0 * sum(rows_rejected) / NULLIF(sum(rows_valid + rows_rejected), 0)
                 FROM staging.ingest_batch WHERE {OK_BATCH}""", pos(12, 0, 4, 4),
             "Rows quarantined by a validation rule as a share of all rows validated: a ratio of "
             "sums over every batch. The pipeline stops a batch above 1%.",
             unit="percent", decimals=2, thresholds=[(None, GOOD), (0.1, WARN), (1, CRIT)]),
        stat("Warned rows",
             f"SELECT sum(rows_with_warnings) FROM staging.ingest_batch WHERE {OK_BATCH}",
             pos(16, 0, 4, 4),
             "Rows loaded but flagged by at least one warning rule. They are in the warehouse; "
             "the rules that fired are listed further down.", unit="locale"),
        stat("Parity gaps",
             f"SELECT count(*) FROM ({PARITY}) p WHERE pg_rows IS DISTINCT FROM duck_rows",
             pos(20, 0, 4, 4),
             "Published tables whose Postgres row count differs from the DuckDB count recorded at "
             "publish, or that are missing. Counted live. Measure totals are also compared, but "
             "only inside the publish itself, which rolls back on a mismatch.",
             thresholds=red_if_any, mappings=none_ok),

        bars("Batches loaded by feed and phase",
             f"""SELECT source_name AS feed,
                        NULLIF(count(*) FILTER (WHERE phase = '{P1}'), 0) AS "{P1}",
                        NULLIF(count(*) FILTER (WHERE phase = '{P2}'), 0) AS "{P2}",
                        NULLIF(count(*) FILTER (WHERE phase = '{P3}'), 0) AS "{P3}"
                 FROM (SELECT source_name, {FEED_PHASE} AS phase
                       FROM staging.ingest_batch WHERE {OK_BATCH}) b
                 GROUP BY source_name ORDER BY min(phase), source_name""", pos(0, 4, 9, 9),
             "Files staged and validated per feed, coloured by the phase that introduced the "
             "feed. Each feed has one initial extract plus its refreshes.",
             stacked=True, legend=True, decimals=0, series_colors=PHASE_COLOR),
        table("Every feed: volume, quality and freshness",
              f"""SELECT source_name AS "feed", {FEED_PHASE} AS "phase",
                         sum(rows_loaded) FILTER (WHERE {OK_BATCH}) AS "rows",
                         coalesce(sum(rows_rejected), 0) AS "rejected",
                         coalesce(sum(rows_with_warnings), 0) AS "warned",
                         round(100.0 * coalesce(sum(rows_with_warnings), 0)
                               / NULLIF(sum(rows_valid + rows_rejected), 0), 2) AS "warned %",
                         count(*) FILTER (WHERE status = 'skipped_duplicate') AS "skipped",
                         max(started_at) FILTER (WHERE {OK_BATCH}) AS "last new data",
                         max(started_at) AS "last delivery"
                  FROM staging.ingest_batch GROUP BY 1, 2 ORDER BY 2, 1""", pos(9, 4, 15, 9),
              "One row per feed. 'Last delivery' moves on every DAG run that delivers the file; "
              "'last new data' moves only when the content is new, so a recent delivery beside an "
              "old load means the schedule is alive with nothing new to do. 'Skipped' counts "
              "those identical re-deliveries.",
              overrides=[text_override("feed", **{"custom.width": 160}),
                         text_override("phase", **{"custom.width": 105}),
                         text_override("rows", unit="locale", **{"custom.width": 80}),
                         text_override("rejected", mappings=NONZERO_BAD,
                                       **{"custom.cellOptions": {"type": "color-text"},
                                          "custom.width": 80}),
                         text_override("warned", unit="locale", **{"custom.width": 75}),
                         text_override("warned %", unit="percent", decimals=2,
                                       **{"custom.width": 85}),
                         text_override("skipped", unit="locale", **{"custom.width": 75}),
                         text_override("last new data", unit="dateTimeFromNow",
                                       **{"custom.width": 125}),
                         text_override("last delivery", unit="dateTimeFromNow",
                                       **{"custom.minWidth": 120})]),

        table("Publish parity by mart",
              f"""SELECT mart AS "mart", count(*) AS "tables", sum(duck_rows) AS "DuckDB rows",
                         sum(pg_rows) AS "Postgres rows",
                         count(*) FILTER (WHERE pg_rows IS DISTINCT FROM duck_rows) AS "gaps"
                  FROM ({PARITY}) p GROUP BY mart ORDER BY mart""", pos(0, 13, 12, 9),
              "Rows in the warehouse at the last publish against rows the dashboards can read "
              "now, for published tables only. Four large or lot-level facts stay in DuckDB by "
              "design and are left out here.",
              overrides=[text_override("tables", **{"custom.width": 80}),
                         text_override("DuckDB rows", unit="locale"),
                         text_override("Postgres rows", unit="locale"),
                         text_override("gaps", mappings=NONZERO_BAD,
                                       **{"custom.cellOptions": {"type": "color-text"}})]),
        bars("Warehouse rows by mart",
             f"""SELECT {MART_OF} AS mart, sum(s.row_count) AS "Rows"
                 FROM mart.table_stats s GROUP BY 1 ORDER BY 2 DESC""", pos(12, 13, 12, 9),
             "Rows stored in DuckDB for each mart: dimensions, facts and aggregates, including "
             "the facts that are not published. Date and medicine are shared by every mart and "
             "are counted once, under Phase 1.", unit="locale", show_value="always"),

        bars("Rows loaded, running total",
             """SELECT to_char(loaded_at_utc, 'MM-DD HH24:MI') AS load,
                       sum(sum(rows_extracted)) OVER (ORDER BY loaded_at_utc) AS "Rows loaded"
                FROM mart.etl_batch_load GROUP BY loaded_at_utc ORDER BY loaded_at_utc""",
             pos(0, 22, 8, 9),
             "Rows taken into the warehouse after each mart load that carried new data. A load "
             "can take in several files. Runs with nothing new add no bar.",
             horizontal=False, unit="locale", show_value="never", x_label_rotation=-45),
        bars("DuckDB file size by month (MB)",
             """SELECT to_char(published_at, 'YYYY-MM') AS month,
                       round((array_agg(duckdb_bytes ORDER BY published_at DESC))[1] / 1e6, 1) AS "MB"
                FROM mart.publish_log GROUP BY 1 ORDER BY 1""", pos(8, 22, 8, 9),
             "Size of the warehouse file at the last publish of each month. A size is a balance, "
             "so the month takes its closing value, never a sum.",
             horizontal=False, unit="suffix: MB", decimals=1, show_value="always"),
        bars("Staging storage by phase (MB)",
             f"""SELECT phase, round(sum(bytes) / 1e6, 1) AS "MB" FROM (
                    SELECT bytes, CASE
                        WHEN domain IN ('Medicine master', 'Pharmacy sales', 'Hospital demand') THEN '{P1}'
                        WHEN domain IN ('Production batch', 'Inbound delivery', 'Warehouse snapshot') THEN '{P2}'
                        WHEN domain = 'IoT sensor reading' THEN '{P3}' ELSE 'unassigned' END AS phase
                    FROM mart.storage_stats) d GROUP BY phase ORDER BY phase""", pos(16, 22, 8, 9),
             "Disk used in Postgres by raw and validated staging tables with their indexes, as of "
             "the last publish. Raw staging is emptied by a database restart, so this can be "
             "the validated layer alone.", unit="suffix: MB", decimals=0, show_value="always",
             soft_max=450),

        table("Data-quality findings by rule",
              f"""SELECT source_name AS "feed", {FEED_PHASE} AS "phase", severity AS "severity",
                         rule AS "rule", count(*) AS "findings"
                  FROM staging.dq_issue GROUP BY 1, 2, 3, 4 ORDER BY 5 DESC""", pos(0, 31, 12, 9),
              "Every validation rule that has fired. A reject quarantines the row; a warning "
              "loads it and records why.", no_value="✔ No rejected or warned rows",
              overrides=[text_override("feed", **{"custom.width": 160}),
                         text_override("phase", **{"custom.width": 105}),
                         text_override("severity", **{"custom.width": 75}),
                         text_override("rule", **{"custom.width": 240}),
                         gauge_override("findings", WARN, unit="locale", min=0)]),
        bars("Slowest analysis queries (average ms)",
             """SELECT query_name AS query, avg(duration_ms) AS "Average time"
                FROM mart.etl_query_log WHERE status = 'ok'
                GROUP BY 1 ORDER BY 2 DESC LIMIT 10""", pos(12, 31, 12, 9),
             "Mean execution time of each analysis query over every verification run since the "
             "start. Slowest first.", unit="ms", decimals=1, show_value="always"),
        table("Failed batches, and whether a good copy is loaded",
              """SELECT f.batch_id AS "batch", f.file_name AS "file", f.started_at AS "failed at",
                        CASE WHEN EXISTS (SELECT 1 FROM staging.ingest_batch g
                                          WHERE g.file_name = f.file_name AND g.status = 'validated')
                             THEN '✔ yes' ELSE '✖ no' END AS "good copy loaded",
                        left(f.error_message, 160) AS "error"
                 FROM staging.ingest_batch f WHERE f.status = 'failed'
                 ORDER BY f.batch_id DESC LIMIT 20""", pos(0, 40, 24, 6),
              "Each refused file with the reason, newest first. A good copy loaded means no data "
              "is missing because of the failure.", no_value="✔ No failed batches",
              overrides=[text_override("batch", **{"custom.width": 80}),
                         text_override("file", **{"custom.width": 330}),
                         text_override("failed at", **{"custom.width": 180}),
                         text_override("good copy loaded", **{"custom.width": 150})]),
    ]
    return dashboard("ai-pipeline-health", "All-integrated: pipeline health",
                     "Every feed, mart and publish of the three phases on one page. Figures cover "
                     "the whole history and ignore the time picker.",
                     panels, tags=("pharma-ai",), time=TIME_ALL,
                     sections=[(4, "Did every feed arrive, and was it clean?"),
                               (13, "Did it all reach the dashboards?"),
                               (22, "How fast is it growing?"),
                               (31, "What did the checks find?")])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, build in (("ai-inventory-360", inventory_360),
                        ("ai-pipeline-health", pipeline_health)):
        (OUT / f"{name}.json").write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n",
                                          encoding="utf-8")
        print("wrote", name)


if __name__ == "__main__":
    main()