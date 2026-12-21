"""Publish layer: copy the dashboard-facing warehouse tables into Postgres.

DuckDB stays the warehouse of record. BI tools (Grafana) read the ``mart`` schema in
Postgres instead of the DuckDB file, which solves two problems at once:

* no BI tool can hold the DuckDB file and block the pipeline's single writer, and
* BI tools without a DuckDB driver can use ordinary Postgres SQL.

What is published (small, dashboard-sized tables; the 500,000+ row ``fact_sales`` stays in
DuckDB and is represented by its monthly aggregate):

* the six dimensions, ``fact_hospital_demand``, ``agg_sales_month`` and
  ``agg_hospital_demand_month``
* ``etl_batch_load`` and ``etl_query_log`` (pipeline observability)
* ``table_stats`` (row counts and date coverage of every warehouse table, including
  ``fact_sales``), ``storage_stats`` (rows and bytes of each staging table by source domain)
  and ``publish_log`` (one row per publish: duration, DuckDB file size)

It also keeps a read-only ``grafana_reader`` login in sync for the dashboards.

Column names are converted to snake_case (``NetSalesAmountUSD`` -> ``net_sales_amount_usd``).
Each table is replaced inside one transaction, so readers see the old data until the new
data is complete. After copying, row counts and measure totals are compared with DuckDB
and the publish fails on any difference. Reporting views in ``sql/mart_pg_views.sql``
(if present) are then (re)created.
"""
from __future__ import annotations

import logging
import os
import re
import time
from decimal import Decimal

import duckdb
from psycopg import sql

from .config import SQL_DIR, settings
from .db import pg_connect
from .ingest import ensure_raw_schema
from .sources import snake

log = logging.getLogger(__name__)

SCHEMA = "mart"
PHASE1_TABLES = ("dim_date", "dim_medicine", "dim_pharmacy", "dim_hospital",
                 "dim_sales_context", "dim_demand_context", "fact_hospital_demand",
                 "agg_sales_month", "agg_hospital_demand_month")
# Phase 2 (IER). FactInventorySnapshot is deliberately NOT published: at 112,184
# rows it is the Phase 2 equivalent of fact_sales, and every panel is served by
# agg_inventory_daily, agg_expiry_bucket_daily and agg_lot_latest instead.
IER_TABLES = ("dim_warehouse", "dim_storage_zone", "dim_lot", "dim_plant", "dim_carrier",
              "dim_inventory_context", "dim_delivery_context", "dim_production_context",
              "fact_inbound_delivery", "fact_production_batch",
              "agg_inventory_daily", "agg_expiry_bucket_daily", "agg_lot_latest",
              "agg_inbound_delivery_month", "agg_production_month")
# Phase 3 (EET). FactSensorReading is deliberately NOT published: at 293,425
# rows it is the Phase 3 equivalent of fact_sales, and every panel is served by
# agg_coldchain_daily and agg_coldchain_shipment instead. FactLotTrace is
# published in its flattened form, agg_lot_trace, which is what a recall
# lookup reads.
EET_TABLES = ("dim_device", "dim_sensor_context",
              "agg_coldchain_daily", "agg_coldchain_hourly", "agg_coldchain_shipment",
              "agg_lot_trace", "agg_chain_cycle_month")
# Phase 4 (AI, "All Integrated"). One table, crossing all three marts: Phase 1
# demand against Phase 2 stock, split by what Phase 3 can vouch for.
AI_TABLES = ("agg_inventory_360_month",)
TABLES = PHASE1_TABLES + IER_TABLES + EET_TABLES + AI_TABLES + ("etl_batch_load", "etl_query_log")
# Facts whose date coverage is reported in table_stats: table -> (date key column).
DATE_COVERAGE = {"fact_sales": "SalesDateKey", "fact_hospital_demand": "DemandMonthKey",
                 "fact_inventory_snapshot": "SnapshotDateKey",
                 "fact_inbound_delivery": "DispatchDateKey",
                 "fact_production_batch": "OrderDateKey"}
COPY_BATCH = 20_000


def pg_type(duck_type: str) -> str:
    t = duck_type.upper()
    m = re.fullmatch(r"DECIMAL\((\d+),\s*(\d+)\)", t)
    if m:
        return f"NUMERIC({m.group(1)},{m.group(2)})"
    mapping = {"INTEGER": "INTEGER", "BIGINT": "BIGINT", "SMALLINT": "SMALLINT", "VARCHAR": "TEXT",
               "DATE": "DATE", "BOOLEAN": "BOOLEAN", "DOUBLE": "DOUBLE PRECISION",
               "TIMESTAMP WITH TIME ZONE": "TIMESTAMPTZ", "TIMESTAMP": "TIMESTAMP",
               # DuckDB returns HUGEINT for sum() of integers; a value too large for BIGINT
               # would make the copy fail loudly rather than corrupt the data.
               "HUGEINT": "BIGINT"}
    if t not in mapping:
        raise ValueError(f"no Postgres type mapped for DuckDB type {duck_type}")
    return mapping[t]


def _present(duck: duckdb.DuckDBPyConnection, tables: tuple[str, ...]) -> list[str]:
    """Only the tables the warehouse actually has.

    Phase 2 objects do not exist until the IER mart has been built at least once,
    and a Phase 1 publish must not fail because of that.
    """
    have = {r[0].lower() for r in duck.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'").fetchall()}
    missing = [t for t in tables if t.lower() not in have]
    if missing:
        log.info("publish: skipping tables not in the warehouse yet: %s", ", ".join(missing))
    return [t for t in tables if t.lower() in have]


def _columns(duck: duckdb.DuckDBPyConnection, table: str) -> list[tuple[str, str]]:
    return [(snake(r[0]), pg_type(r[1])) for r in duck.execute(f"DESCRIBE {table}").fetchall()]


def _select_list(duck: duckdb.DuckDBPyConnection, table: str) -> str:
    """Column list for the copy. Timezone-aware timestamps are cast to UTC wall-clock
    timestamps: DuckDB would otherwise need the pytz package to hand them to Python, and
    Postgres reads them back as UTC (the connection time zone is UTC)."""
    cols = []
    for name, dtype, *_ in duck.execute(f"DESCRIBE {table}").fetchall():
        cols.append(f"CAST({name} AS TIMESTAMP) AS {name}" if dtype.upper() == "TIMESTAMP WITH TIME ZONE"
                    else name)
    return ", ".join(cols)


def _ensure_table(pg, table: str, cols: list[tuple[str, str]]) -> None:
    """Create the table, or recreate it if the warehouse's columns changed."""
    existing = pg.execute(
        """SELECT column_name, upper(data_type), numeric_precision, numeric_scale
           FROM information_schema.columns WHERE table_schema = %s AND table_name = %s
           ORDER BY ordinal_position""", (SCHEMA, table)).fetchall()
    if existing:
        names = [e[0] for e in existing]
        if names == [c[0] for c in cols]:
            return
        log.warning("%s.%s: columns changed; recreating", SCHEMA, table)
        pg.execute(f"DROP TABLE {SCHEMA}.{table} CASCADE")   # dependent views are recreated below
    col_sql = ", ".join(f"{n} {t}" for n, t in cols)
    pg.execute(f"CREATE TABLE {SCHEMA}.{table} ({col_sql})")


def _copy(duck, pg, table: str, select_sql: str, cols: list[tuple[str, str]]) -> int:
    n = 0
    cur = duck.execute(select_sql)
    col_list = ", ".join(c[0] for c in cols)
    with pg.cursor() as pc, pc.copy(f"COPY {SCHEMA}.{table} ({col_list}) FROM STDIN") as copy:
        while True:
            rows = cur.fetchmany(COPY_BATCH)
            if not rows:
                break
            for row in rows:
                copy.write_row(row)
            n += len(rows)
    return n


def publish_table(duck, pg, table: str) -> int:
    cols = _columns(duck, table)
    _ensure_table(pg, table, cols)
    pg.execute(f"TRUNCATE {SCHEMA}.{table}")
    return _copy(duck, pg, table, f"SELECT {_select_list(duck, table)} FROM {table}", cols)


def _table_stats(duck) -> list[tuple]:
    rows = []
    names = [r[0] for r in duck.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'main' AND table_type = 'BASE TABLE' ORDER BY 1").fetchall()]
    for t in names:
        n = duck.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        lo = hi = None
        if t in DATE_COVERAGE:
            lo, hi = duck.execute(
                f"SELECT min(d.FullDate), max(d.FullDate) FROM {t} f "
                f"JOIN dim_date d ON d.DateKey = f.{DATE_COVERAGE[t]}").fetchone()
        rows.append((t, n, lo, hi))
    return rows


def _parity(duck, pg, published: dict[str, int]) -> list[str]:
    """Compare what landed in Postgres with DuckDB; returns a list of problems."""
    problems = []
    measures = {
        "fact_hospital_demand": ["ConsumedQuantityPacks", "ForecastDemandPacks",
                                 "UnfulfilledDemandPacks", "ReceivedQuantityPacks"],
        "agg_sales_month": ["QuantitySoldPacks", "NetSalesAmountUSD", "GrossMarginUSD"],
        "agg_hospital_demand_month": ["ConsumedQuantityPacks", "StockoutDays"],
        "agg_inventory_daily": ["ClosingQuantityPacks", "StockValueUSD", "StockoutLots"],
        "agg_lot_latest": ["ClosingQuantityPacks", "StockValueUSD"],
        "agg_expiry_bucket_daily": ["ClosingQuantityPacks", "ValueAtRiskUSD"],
        "fact_inbound_delivery": ["ShippedQuantityPacks", "ReceivedQuantityPacks"],
        "fact_production_batch": ["ReleasedQuantityPacks", "RejectedQuantityPacks"],
    }
    for table, expected in published.items():
        got = pg.execute(f"SELECT count(*) FROM {SCHEMA}.{table}").fetchone()[0]
        if got != expected:
            problems.append(f"{table}: {got} rows in Postgres, {expected} in DuckDB")
    for table, cols in measures.items():
        if table not in published:
            continue
        d = duck.execute(f"SELECT {', '.join(f'sum({c})' for c in cols)} FROM {table}").fetchone()
        p = pg.execute(f"SELECT {', '.join(f'sum({snake(c)})' for c in cols)} "
                       f"FROM {SCHEMA}.{table}").fetchone()
        for c, a, b in zip(cols, d, p):
            if Decimal(str(a or 0)) != Decimal(str(b or 0)):
                problems.append(f"{table}.{c}: Postgres sum {b} != DuckDB sum {a}")
    # The monthly sales aggregate must still equal the (unpublished) fact table.
    fact = duck.execute("SELECT sum(QuantitySoldPacks), sum(NetSalesAmountUSD) FROM fact_sales").fetchone()
    agg = pg.execute(f"SELECT sum(quantity_sold_packs), sum(net_sales_amount_usd) "
                     f"FROM {SCHEMA}.agg_sales_month").fetchone()
    if (fact[0] or 0) != (agg[0] or 0) or Decimal(str(fact[1] or 0)) != Decimal(str(agg[1] or 0)):
        problems.append(f"agg_sales_month {agg} does not equal fact_sales {fact}")
    # Same guarantee for IER: the daily aggregate must still equal the
    # (unpublished) snapshot fact, so nothing is lost by not publishing it.
    if "agg_inventory_daily" in published:
        snap = duck.execute("SELECT sum(ClosingQuantityPacks), count(*) "
                            "FROM fact_inventory_snapshot").fetchone()
        daily = pg.execute(f"SELECT sum(closing_quantity_packs), sum(lots) "
                           f"FROM {SCHEMA}.agg_inventory_daily").fetchone()
        if (snap[0] or 0) != (daily[0] or 0) or (snap[1] or 0) != (daily[1] or 0):
            problems.append(
                f"agg_inventory_daily {daily} does not equal fact_inventory_snapshot {snap}")
    return problems


# Staging tables per source domain, for the storage-breakdown dashboard.
STORAGE_TABLES = (
    ("Raw staging", "Medicine master", "staging.raw_medicine"),
    ("Raw staging", "Pharmacy sales", "staging.raw_sales"),
    ("Raw staging", "Hospital demand", "staging.raw_hospital_demand"),
    ("Validated staging", "Medicine master", "staging.stg_medicine"),
    ("Validated staging", "Pharmacy sales", "staging.stg_sales"),
    ("Validated staging", "Hospital demand", "staging.stg_hospital_demand"),
    ("Raw staging", "Production batch", "staging.raw_production_batch"),
    ("Raw staging", "Inbound delivery", "staging.raw_inbound_delivery"),
    ("Raw staging", "Warehouse snapshot", "staging.raw_warehouse_snapshot"),
    ("Validated staging", "Production batch", "staging.stg_production_batch"),
    ("Validated staging", "Inbound delivery", "staging.stg_inbound_delivery"),
    ("Validated staging", "Warehouse snapshot", "staging.stg_warehouse_snapshot"),
    ("Raw staging", "IoT sensor reading", "staging.raw_iot_reading"),
    ("Validated staging", "IoT sensor reading", "staging.stg_iot_reading"),
)
READER_ROLE = "grafana_reader"


def _publish_storage_stats(pg) -> None:
    """Exact row counts and on-disk size (table + indexes) of each staging table."""
    pg.execute(f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.storage_stats (
        layer TEXT, domain TEXT, table_name TEXT, row_count BIGINT, bytes BIGINT,
        published_at TIMESTAMPTZ NOT NULL, PRIMARY KEY (layer, domain))""")
    pg.execute(f"TRUNCATE {SCHEMA}.storage_stats")
    for layer, domain, table in STORAGE_TABLES:
        n = pg.execute(sql.SQL("SELECT count(*) FROM {}").format(
            sql.Identifier(*table.split(".")))).fetchone()[0]
        size = pg.execute("SELECT pg_total_relation_size(%s::regclass)", (table,)).fetchone()[0]
        pg.execute(f"INSERT INTO {SCHEMA}.storage_stats VALUES (%s, %s, %s, %s, %s, now())",
                   (layer, domain, table, n, size))


def ensure_reader_role(pg) -> None:
    """A login that can only read the published tables and the batch/quality logs.

    Dashboards connect as this role, so they can never modify or even see the raw data.
    The password comes from GRAFANA_DB_PASSWORD (local development default below).
    """
    password = os.environ.get("GRAFANA_DB_PASSWORD", "grafana_reader_pw")
    verb = "ALTER" if pg.execute("SELECT 1 FROM pg_roles WHERE rolname = %s",
                                 (READER_ROLE,)).fetchone() else "CREATE"
    pg.execute(sql.SQL(f"{verb} ROLE {READER_ROLE} LOGIN PASSWORD {{}}").format(sql.Literal(password)))
    db = pg.execute("SELECT current_database()").fetchone()[0]
    pg.execute(sql.SQL(f"GRANT CONNECT ON DATABASE {{}} TO {READER_ROLE}").format(sql.Identifier(db)))
    pg.execute(f"GRANT USAGE ON SCHEMA {SCHEMA}, staging TO {READER_ROLE}")
    pg.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {SCHEMA} TO {READER_ROLE}")
    pg.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} GRANT SELECT ON TABLES TO {READER_ROLE}")
    pg.execute(f"GRANT SELECT ON staging.ingest_batch, staging.dq_issue TO {READER_ROLE}")


def run_publish() -> dict:
    t0 = time.perf_counter()
    if not settings.duckdb_path.is_file():
        raise FileNotFoundError(f"warehouse {settings.duckdb_path} does not exist; run the load first")
    duck = duckdb.connect(str(settings.duckdb_path), read_only=True)
    duck.execute("SET TimeZone = 'UTC'")
    try:
        # autocommit: the explicit transaction below is then a real one, not a savepoint.
        with pg_connect() as pg:
            ensure_raw_schema(pg)      # upgrades an older staging schema in place (idempotent)
        with pg_connect(autocommit=True) as pg:
            pg.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
            published: dict[str, int] = {}
            with pg.transaction():
                for table in _present(duck, TABLES):
                    published[table] = publish_table(duck, pg, table)

                stats = _table_stats(duck)
                pg.execute(f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.table_stats (
                    table_name TEXT PRIMARY KEY, row_count BIGINT NOT NULL,
                    min_date DATE, max_date DATE, published_at TIMESTAMPTZ NOT NULL)""")
                pg.execute(f"TRUNCATE {SCHEMA}.table_stats")
                with pg.cursor() as cur:
                    cur.executemany(
                        f"INSERT INTO {SCHEMA}.table_stats VALUES (%s, %s, %s, %s, now())", stats)

                problems = _parity(duck, pg, published)
                if problems:
                    raise RuntimeError("publish parity check failed (nothing was changed): "
                                       + "; ".join(problems))

                _publish_storage_stats(pg)
                ensure_reader_role(pg)

                views = SQL_DIR / "mart_pg_views.sql"
                if views.is_file():
                    pg.execute(views.read_text(encoding="utf-8"))

                seconds = round(time.perf_counter() - t0, 2)
                pg.execute(f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.publish_log (
                    published_at TIMESTAMPTZ PRIMARY KEY, duration_seconds NUMERIC(10,2),
                    duckdb_bytes BIGINT, tables_published INTEGER, fact_sales_rows BIGINT,
                    fact_hospital_demand_rows BIGINT)""")
                counts = {t: n for t, n, _, _ in stats}
                pg.execute(f"INSERT INTO {SCHEMA}.publish_log VALUES (now(), %s, %s, %s, %s, %s)",
                           (seconds, settings.duckdb_path.stat().st_size, len(published) + 2,
                            counts.get("fact_sales"), counts.get("fact_hospital_demand")))
    finally:
        duck.close()
    log.info("published %s tables to %s in %.1fs", len(published), SCHEMA, seconds)
    return {"tables": published, "fact_sales_rows": counts.get("fact_sales"),
            "duckdb_mb": round(settings.duckdb_path.stat().st_size / 1e6, 1), "seconds": seconds}