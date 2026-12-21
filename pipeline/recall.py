"""Phase 4 extra: the recall simulation.

A recall is the question the whole warehouse exists to answer and the one no mart could
answer on its own. Given a batch, a lot, a pallet or a shipment:

    where did it go, how much of it can we still stop, and what does stopping it cost?

``agg_recall_impact`` is one row per warehouse lot per pharmacy. It is built from typed
staging rather than from ``fact_sales``, for the same reason ``load_lot_sales`` is:
``fact_sales`` carries no ``WarehouseLotID``. Phase 1 never needed one, and backfilling
it would mean reloading half a million rows to answer a question that an aggregate over
staging answers exactly as well.

WHAT THE TABLE CAN AND CANNOT SAY.

  * Sold packs are UNRECOVERABLE. They are dispensed. The figure is what a recall cannot
    reach, and it is the number a quality lead actually wants first.
  * Closing packs are INTERCEPTABLE - still on a shelf somewhere in the chain. They come
    from the lot's latest snapshot, so they are a balance and not a flow.
  * The cold-chain verdict comes from ``agg_lot_trace`` and keeps its three values. A lot
    nobody measured is not a lot that passed, and in a recall that distinction decides
    whether you are recalling on evidence or on suspicion.
  * The cost of a recall is expressed in days of cover lost, from the 360 table, because
    packs withdrawn are packs that stop covering demand. That join is the reason this
    sits in Phase 4 and not in Phase 3.

Grain note: one row per lot per pharmacy. Summing SoldQuantityPacks across the rows of
one lot gives the lot's total; summing ClosingQuantityPacks across them does not, because
the closing balance belongs to the lot and is repeated on every row. It is carried here
for display beside each pharmacy and is tagged non-additive on the KPI sheet.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import duckdb

from .config import settings
from .db import duck_connect, pg_connect

log = logging.getLogger(__name__)

STAGING_QUERY = """
    SELECT warehouse_lot_id,
           max(production_batch_id)          AS production_batch_id,
           max(medicine_id)                  AS medicine_id,
           max(generic_name)                 AS generic_name,
           pharmacy_id,
           max(pharmacy_name)                AS pharmacy_name,
           max(pharmacy_city)                AS pharmacy_city,
           max(pharmacy_state)               AS pharmacy_state,
           min(sales_date)                   AS first_sale_date,
           max(sales_date)                   AS last_sale_date,
           count(*)                          AS sale_lines,
           sum(quantity_sold_packs)          AS sold_quantity_packs,
           sum(net_sales_amount_usd)         AS net_sales_usd
    FROM staging.stg_sales
    WHERE warehouse_lot_id IS NOT NULL
      AND pharmacy_id IS NOT NULL
    GROUP BY warehouse_lot_id, pharmacy_id"""


def _stage_sales_by_pharmacy(duck: duckdb.DuckDBPyConnection) -> int:
    """COPY the lot-by-pharmacy aggregate out of Postgres and into DuckDB.

    Same device as load_lot_sales: the aggregate is small whatever the sales volume, so
    what crosses between the two engines stays small too.
    """
    settings.work_dir.mkdir(parents=True, exist_ok=True)
    path: Path = settings.work_dir / "recall_sales.csv"
    with pg_connect() as pg, pg.cursor() as cur, path.open("wb") as f:
        with cur.copy(f"COPY ({STAGING_QUERY}) TO STDOUT WITH (FORMAT csv, HEADER)") as copy:
            for block in copy:
                f.write(block)
    duck.execute("""
        CREATE OR REPLACE TEMP TABLE recall_sales AS
        SELECT CAST(warehouse_lot_id    AS VARCHAR) AS WarehouseLotID,
               CAST(production_batch_id AS VARCHAR) AS ProductionBatchID,
               CAST(medicine_id         AS VARCHAR) AS MedicineID,
               CAST(generic_name        AS VARCHAR) AS GenericName,
               CAST(pharmacy_id         AS VARCHAR) AS PharmacyID,
               CAST(pharmacy_name       AS VARCHAR) AS PharmacyName,
               CAST(pharmacy_city       AS VARCHAR) AS PharmacyCity,
               CAST(pharmacy_state      AS VARCHAR) AS PharmacyState,
               CAST(first_sale_date     AS DATE)    AS FirstSaleDate,
               CAST(last_sale_date      AS DATE)    AS LastSaleDate,
               CAST(sale_lines          AS INTEGER) AS SaleLines,
               CAST(sold_quantity_packs AS INTEGER) AS SoldQuantityPacks,
               CAST(net_sales_usd       AS DOUBLE)  AS NetSalesUSD
        FROM read_csv(?, header = true, all_varchar = true, quote = '"', escape = '"')
    """, [str(path)])
    n = duck.execute("SELECT count(*) FROM recall_sales").fetchone()[0]
    path.unlink(missing_ok=True)
    return n


BUILD = """
CREATE OR REPLACE TABLE agg_recall_impact AS
WITH cover AS (
    -- the lot's medicine, at the latest month: packs per day of demand
    SELECT MedicineID,
           CASE WHEN DemandPacks > 0 THEN DemandPacks / DaysInMonth END AS DemandPerDay
    FROM agg_inventory_360_month
    WHERE YearMonth = (SELECT max(YearMonth) FROM agg_inventory_360_month)
)
SELECT s.WarehouseLotID,
       s.ProductionBatchID,
       s.MedicineID,
       s.GenericName,
       s.PharmacyID,
       s.PharmacyName,
       s.PharmacyCity,
       s.PharmacyState,
       s.FirstSaleDate,
       s.LastSaleDate,
       s.SaleLines,

       -- what a recall cannot reach
       s.SoldQuantityPacks                             AS UnrecoverablePacks,
       s.NetSalesUSD                                   AS UnrecoverableValueUSD,

       -- what it can (a lot-level balance, repeated per pharmacy row)
       t.ClosingQuantityPacks                          AS InterceptablePacks,

       -- the cold chain's three verdicts, carried through unchanged
       CASE WHEN t.WarehouseLotID IS NULL              THEN 'no trace'
            WHEN NOT t.ColdChainIntact                 THEN 'BREACHED'
            WHEN t.StorageReadings > 0
             AND t.TransitReadings > 0                 THEN 'verified'
            ELSE 'never measured' END                  AS ColdChainVerdict,
       t.StorageReadings,
       t.TransitReadings,
       t.ExpiryDate,

       -- what withdrawing the lot costs, in days of cover
       CASE WHEN c.DemandPerDay > 0
            THEN t.ClosingQuantityPacks / c.DemandPerDay END AS CoverDaysLostIfWithdrawn
FROM recall_sales s
LEFT JOIN agg_lot_trace t ON t.WarehouseLotID = s.WarehouseLotID
LEFT JOIN cover c         ON c.MedicineID     = s.MedicineID;
"""


def run_recall_load() -> dict:
    """Build agg_recall_impact. Runs after the 360 table, which it reads for cover."""
    t0 = time.perf_counter()
    with duck_connect() as duck:
        have = {r[0] for r in duck.execute(
            "SELECT table_name FROM duckdb_tables()"
            " UNION ALL SELECT view_name FROM duckdb_views()").fetchall()}
        missing = [t for t in ("agg_lot_trace", "agg_inventory_360_month") if t not in have]
        if missing:
            raise RuntimeError("the recall table needs " + ", ".join(missing) + " first")

        staged = _stage_sales_by_pharmacy(duck)
        duck.execute(BUILD)
        rows, lots, pharmacies = duck.execute(
            "SELECT count(*), count(DISTINCT WarehouseLotID), count(DISTINCT PharmacyID)"
            " FROM agg_recall_impact").fetchone()
        verdicts = dict(duck.execute(
            "SELECT ColdChainVerdict, count(DISTINCT WarehouseLotID)"
            " FROM agg_recall_impact GROUP BY 1").fetchall())
        worst = duck.execute("""
            SELECT WarehouseLotID, GenericName,
                   sum(UnrecoverablePacks),
                   count(DISTINCT PharmacyID)
            FROM agg_recall_impact GROUP BY 1, 2
            ORDER BY 3 DESC LIMIT 1""").fetchone()

    summary = {
        "staged_rows": staged, "rows": rows, "lots": lots, "pharmacies": pharmacies,
        "lots_by_verdict": verdicts,
        "widest_lot": {"lot": worst[0], "medicine": worst[1],
                       "unrecoverable_packs": int(worst[2] or 0),
                       "pharmacies": worst[3]} if worst else None,
        "seconds": round(time.perf_counter() - t0, 2),
    }
    log.info("recall impact: %s rows, %s lots across %s pharmacies", rows, lots, pharmacies)
    return summary