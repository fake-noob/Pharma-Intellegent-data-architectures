"""Clear the EET facts so the next mart run rebuilds them from staging.

Only the Phase 3 facts and their batch bookkeeping are removed. Staging is
untouched, so nothing has to be re-ingested or re-validated, and the Phase 1
and Phase 2 stars are left alone. Dimensions are left in place too: SCD Type 2
and the junk builder both skip members that already match.

    docker compose exec -w /opt/airflow/project airflow python scripts/reset_eet.py
"""
from __future__ import annotations

from pipeline.db import duck_connect


def main() -> None:
    with duck_connect() as duck:
        before = {t: duck.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                  for t in ("fact_sensor_reading", "fact_lot_trace")}
        duck.execute("BEGIN TRANSACTION")
        try:
            duck.execute("DELETE FROM fact_sensor_reading")
            duck.execute("DELETE FROM fact_lot_trace")
            removed = duck.execute(
                "DELETE FROM etl_batch_load WHERE SourceName = 'iot_reading'").fetchone()[0]
            duck.execute("COMMIT")
        except Exception:
            duck.execute("ROLLBACK")
            raise
    for t, n in before.items():
        print(f"  cleared {t}: {n:,} rows")
    print(f"  cleared etl_batch_load: {removed} iot_reading batch record(s)")
    print("\n  now re-run:  python -m pipeline.run_phase3 mart")


if __name__ == "__main__":
    main()