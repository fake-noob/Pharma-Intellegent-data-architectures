"""Phase 4: the master orchestrated workflow.

    generate -> deliver -> stage -> validate
             -> [ SDI ] -> [ IER ] -> [ EET ] -> [ AI ] -> verify -> publish

The three phase DAGs each run their own mart in isolation, which is what they were for:
a Phase 2 refresh should not wait on the sensor stream. This DAG is the other view of the
same pipeline -- one run that takes every feed from file to published mart in dependency
order, and the only DAG that can build the 360 table, because that table needs all three
marts present at once.

CROSS-MART DEPENDENCIES ARE REAL, NOT DECORATIVE. They are not a convenience ordering:

  * ``load_ier`` after ``load_sdi``       - both extend Dim_Date and Dim_Medicine, and
                                            DuckDB allows one writer at a time.
  * ``load_eet`` after ``load_ier``       - FactLotTrace is an accumulating snapshot
                                            built from the Phase 2 facts. It can only
                                            describe a lot's journey once that journey
                                            is in the warehouse.
  * ``load_ai``  after all three          - agg_inventory_360_month reads the serving
                                            layer of every mart. Run early it does not
                                            produce a wrong number, it fails loudly.

SLAs. Each task carries an ``sla`` stating how long it should take. Airflow 2.10 checks
SLAs only on DAGs with a schedule, so while this DAG is trigger-only no SLA miss is ever
recorded; the limit that does act is ``execution_timeout`` on the warehouse tasks. Giving
the DAG a schedule would switch the SLA checks on. The figures come from the measured timings in the Milestone 3 and 4
reports with headroom: staging the 293,425-row IoT extract takes 11.8 s and validating it
34.8 s, so a five-minute SLA on those is generous without being meaningless. ``verify``
and ``publish`` are given longer because they touch every table.

RETRIES. Two retries with exponential backoff, because the failures worth retrying here
are transient -- Postgres not yet accepting connections after a restart, or the DuckDB
file briefly locked by a reader. A genuine data fault fails the same way three times and
the retries cost thirty seconds.

This DAG is NOT scheduled. The sensor stream's five-minute tick belongs to eet_refresh;
running the whole estate every five minutes would be waste. This one is triggered for a
full rebuild and for the demo.
"""
from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.decorators import dag, task
from airflow.models.param import Param

DEFAULTS = {
    "owner": "ida-team",
    "retries": 2,
    "retry_delay": timedelta(seconds=20),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=5),
}


@dag(
    dag_id="enterprise_refresh",
    description="One orchestrated run: every feed, all three marts, then the 360 table",
    schedule=None,
    start_date=pendulum.datetime(2026, 12, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    params={
        "refresh_number": Param(1, type="integer", enum=[1, 2],
                                description="Which planned refresh to run"),
        "regenerate": Param(False, type="boolean",
                            description="Regenerate the refresh files even if they exist"),
    },
    default_args=DEFAULTS,
    tags=["ai", "phase4", "master"],
    doc_md=__doc__,
)
def enterprise_refresh():
    @task(sla=timedelta(minutes=10))
    def generate_data(params=None):
        from pipeline import tasks
        return tasks.generate(params["refresh_number"], params["regenerate"])

    @task(sla=timedelta(minutes=2))
    def deliver_files(generated: dict):
        from pipeline import tasks
        return tasks.deliver(generated["refresh"])

    @task(pool="warehouse", sla=timedelta(minutes=5), execution_timeout=timedelta(minutes=20))
    def stage_files(delivered: dict):
        from pipeline import tasks
        return tasks.stage()

    @task(pool="warehouse", sla=timedelta(minutes=5), execution_timeout=timedelta(minutes=30))
    def validate_batches(staged: dict):
        from pipeline import tasks
        return tasks.validate()

    @task(pool="warehouse", sla=timedelta(minutes=10), execution_timeout=timedelta(minutes=30))
    def load_sdi(validated: dict):
        """Phase 1: sales and hospital demand."""
        from pipeline import tasks
        return tasks.load()

    @task(pool="warehouse", sla=timedelta(minutes=10), execution_timeout=timedelta(minutes=30))
    def load_ier(sdi: dict):
        """Phase 2: inventory, expiry and replenishment. Needs the conformed dimensions
        Phase 1 has just extended."""
        from pipeline import tasks
        return tasks.load_ier()

    @task(pool="warehouse", sla=timedelta(minutes=10), execution_timeout=timedelta(minutes=30))
    def load_eet(ier: dict):
        """Phase 3: traceability and cold chain. The lot trace is built from the Phase 2
        facts, so this cannot run before them."""
        from pipeline import tasks
        return tasks.load_eet()

    @task(pool="warehouse", sla=timedelta(minutes=5), execution_timeout=timedelta(minutes=15))
    def load_ai(eet: dict):
        """Phase 4: the 360 table. Fails loudly if any mart is absent."""
        from pipeline import tasks
        return tasks.load_ai()

    @task(pool="warehouse", sla=timedelta(minutes=10), execution_timeout=timedelta(minutes=20))
    def verify_warehouse(ai: dict):
        from pipeline import tasks
        return tasks.verify()

    @task(pool="warehouse", sla=timedelta(minutes=15), execution_timeout=timedelta(minutes=30))
    def publish_to_bi(verified: dict):
        from pipeline import tasks
        return tasks.publish()

    @task
    def report(published: dict):
        """One line in the log saying what the run actually changed, so a failed demo can
        be told apart from a run with nothing to do."""
        tables = published.get("tables", {}) if isinstance(published, dict) else {}
        n = tables.get("agg_inventory_360_month")
        print(f"published {len(tables)} tables; agg_inventory_360_month = {n} rows")
        return published

    generated = generate_data()
    delivered = deliver_files(generated)
    staged = stage_files(delivered)
    validated = validate_batches(staged)
    sdi = load_sdi(validated)
    ier = load_ier(sdi)
    eet = load_eet(ier)
    ai = load_ai(eet)
    report(publish_to_bi(verify_warehouse(ai)))


enterprise_refresh()
