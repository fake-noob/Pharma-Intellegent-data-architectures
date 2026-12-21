"""Phase 4: the All-Integrated (AI) mart.

One table, ``agg_inventory_360_month``, built entirely from tables the three marts have
already produced. It reads no staging and loads no fact of its own, so it is a serving
step rather than a mart load: Phase 1's demand, Phase 2's month-end stock and Phase 3's
cold-chain verdict, on one row per medicine per month.

It runs last in the master DAG for the obvious reason -- every input has to exist first --
and it is cheap enough to rebuild in full on every run rather than maintained
incrementally. A medicine's cover changes whenever any of the three marts changes, so
there is no subset of rows that can safely be left alone.
"""
from __future__ import annotations

import logging
import time

from .config import SQL_DIR
from .db import duck_connect, run_sql_file

log = logging.getLogger(__name__)


def run_ai_mart_load() -> dict:
    """Rebuild the 360 table from the three marts' serving layers."""
    t0 = time.perf_counter()
    with duck_connect() as duck:
        have = {r[0] for r in duck.execute(
            "SELECT table_name FROM duckdb_tables()"
            " UNION ALL SELECT view_name FROM duckdb_views()").fetchall()}
        missing = [t for t in ("agg_sales_month", "agg_hospital_demand_month",
                               "v_inventory_snapshot", "agg_lot_trace")
                   if t not in have]
        if missing:
            raise RuntimeError(
                "the 360 mart needs all three phases loaded first; missing: "
                + ", ".join(missing))

        run_sql_file(duck, SQL_DIR / "mart_ai_serving.sql")

        rows, months, meds = duck.execute(
            "SELECT count(*), count(DISTINCT YearMonth), count(DISTINCT MedicineID)"
            " FROM agg_inventory_360_month").fetchone()
        latest = duck.execute("""
            SELECT YearMonth,
                   sum(ClosingQuantityPacks),
                   sum(VerifiedPacks),
                   sum(BreachedPacks),
                   sum(UnverifiedPacks)
            FROM agg_inventory_360_month
            WHERE YearMonth = (SELECT max(YearMonth) FROM agg_inventory_360_month)
            GROUP BY 1
        """).fetchone()

    summary = {
        "rows": rows, "months": months, "medicines": meds,
        "latest_month": latest[0] if latest else None,
        "stock_packs": int(latest[1]) if latest and latest[1] is not None else 0,
        "verified_packs": int(latest[2]) if latest and latest[2] is not None else 0,
        "breached_packs": int(latest[3]) if latest and latest[3] is not None else 0,
        "unverified_packs": int(latest[4]) if latest and latest[4] is not None else 0,
        "seconds": round(time.perf_counter() - t0, 2),
    }
    log.info("ai mart: %s rows over %s months, latest %s", rows, months, summary["latest_month"])
    return summary