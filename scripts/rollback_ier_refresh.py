"""Roll one IER refresh back out of staging and rebuild the IER mart from what is left.

    python scripts/rollback_ier_refresh.py 1

Only Phase 2 is touched: Phase 1's sales and hospital-demand batches for the same
refresh are left exactly as they are. The IER mart is emptied rather than surgically
edited, because an SCD Type 2 dimension cannot be unwound row by row once later
versions have been closed against it -- it is rebuilt from validated staging, which
is the real source of truth, and ``pending_batches`` then reloads every IER batch
that is still staged.

After this, re-run:  python -m pipeline.run_phase2 mart publish
"""
from __future__ import annotations

import sys

from pipeline.db import duck_connect, pg_connect

IER_SOURCES = ("production_batch", "inbound_delivery", "warehouse_snapshot")
RAW = {"production_batch": "staging.raw_production_batch",
       "inbound_delivery": "staging.raw_inbound_delivery",
       "warehouse_snapshot": "staging.raw_warehouse_snapshot"}
STG = {"production_batch": "staging.stg_production_batch",
       "inbound_delivery": "staging.stg_inbound_delivery",
       "warehouse_snapshot": "staging.stg_warehouse_snapshot"}
IER_FACTS = ("fact_inventory_snapshot", "fact_inbound_delivery", "fact_production_batch")
IER_DIMS = ("dim_warehouse", "dim_storage_zone", "dim_lot", "dim_plant", "dim_carrier",
            "dim_inventory_context", "dim_delivery_context", "dim_production_context")
IER_AGGS = ("agg_inventory_daily", "agg_expiry_bucket_daily", "agg_lot_latest",
            "agg_inbound_delivery_month", "agg_production_month")


def main(refresh: int) -> None:
    suffix = f"_refresh{refresh}.csv"
    with pg_connect() as pg:
        rows = pg.execute(
            "SELECT batch_id, source_name, file_name, rows_valid FROM staging.ingest_batch "
            "WHERE source_name = ANY(%s) AND file_name LIKE %s ORDER BY batch_id",
            (list(IER_SOURCES), f"%{suffix}")).fetchall()
        if not rows:
            print(f"nothing staged for IER refresh {refresh}")
        for batch_id, source, name, valid in rows:
            print(f"  removing batch {batch_id}: {source} / {name} ({valid} valid rows)")
            pg.execute(f"DELETE FROM {STG[source]} WHERE batch_id = %s", (batch_id,))
            pg.execute(f"DELETE FROM {RAW[source]} WHERE _batch_id = %s", (batch_id,))
            pg.execute("DELETE FROM staging.dq_issue WHERE batch_id = %s", (batch_id,))
            pg.execute("DELETE FROM staging.ingest_batch WHERE batch_id = %s", (batch_id,))
        pg.commit()

    with duck_connect() as duck:
        duck.execute("BEGIN TRANSACTION")
        try:
            for table in IER_FACTS + IER_DIMS:
                duck.execute(f"DELETE FROM {table}")
            for table in IER_AGGS:
                duck.execute(f"DROP TABLE IF EXISTS {table}")
            duck.execute("DELETE FROM etl_batch_load WHERE SourceName IN "
                         "('production_batch', 'inbound_delivery', 'warehouse_snapshot')")
            duck.execute("COMMIT")
        except Exception:
            duck.execute("ROLLBACK")
            raise
    print("IER mart emptied. Now run: python -m pipeline.run_phase2 mart publish")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 1)