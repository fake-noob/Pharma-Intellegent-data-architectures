"""EET refresh: bring one new batch of End-to-End Traceability data through the whole
pipeline.

    generate -> deliver -> stage -> validate -> load_sales -> load_ier -> load_eet
             -> verify -> publish

The project plan asks for micro-batch, high-frequency execution (every 1-5 minutes) for
the sensor stream, so this DAG is **scheduled every five minutes** rather than triggered
by hand: a telemetry feed that is only read once a day is not a cold-chain control. Every task is idempotent -- generation reuses
files that already exist, staging skips file content it has already seen, validation
only handles batches not yet validated, and the mart loads only read batches not yet
recorded in ``etl_batch_load`` -- so a five-minute tick with nothing new to do is a no-op
that still proves the schedule is live. The demo additionally triggers the DAG by hand
for refresh 1 and refresh 2.

Order matters twice over. ``pipeline/tasks.refresh_files`` stages production batches
before the shipments that carry them, then the warehouse lots they become, and finally
the sensor readings that name those shipments and zones. And ``load_eet`` runs after
``load_ier`` because FactLotTrace is an accumulating snapshot built from the Phase 2
facts: it can only describe a lot's journey once that journey is in the warehouse.

Each task is one function in ``pipeline/tasks.py``, so this file only wires them. The
warehouse steps share the ``warehouse`` pool (1 slot) because DuckDB allows one writer.
"""
from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.decorators import dag, task
from airflow.models.param import Param

DEFAULTS = {"owner": "eet-team", "retries": 1, "retry_delay": timedelta(seconds=30)}


@dag(
    dag_id="eet_refresh",
    description="Generate, ingest, validate, load, verify and publish one EET refresh",
    # The plan asks for micro-batch / high-frequency execution (every 1-5 minutes) for the
    # sensor stream. Five minutes rather than one: a run takes ~30s end to end, and a one
    # minute tick would queue behind itself the moment a refresh carries real work.
    schedule="*/5 * * * *",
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
    tags=["eet", "phase3"],
    doc_md=__doc__,
)
def eet_refresh():
    @task
    def generate_data(params=None):
        from pipeline import tasks
        return tasks.generate(params["refresh_number"], params["regenerate"])

    @task
    def deliver_files(generated: dict):
        from pipeline import tasks
        return tasks.deliver(generated["refresh"])

    @task(pool="warehouse", execution_timeout=timedelta(minutes=20))
    def stage_files(delivered: dict):
        from pipeline import tasks
        return tasks.stage()

    @task(pool="warehouse", execution_timeout=timedelta(minutes=30))
    def validate_batches(staged: dict):
        from pipeline import tasks
        return tasks.validate()

    @task(pool="warehouse", execution_timeout=timedelta(minutes=20))
    def load_sales_warehouse(validated: dict):
        from pipeline import tasks
        return tasks.load()

    @task(pool="warehouse", execution_timeout=timedelta(minutes=20))
    def load_ier_warehouse(loaded: dict):
        from pipeline import tasks
        return tasks.load_ier()

    @task(pool="warehouse", execution_timeout=timedelta(minutes=30))
    def load_eet_warehouse(loaded: dict):
        from pipeline import tasks
        return tasks.load_eet()

    @task(pool="warehouse", execution_timeout=timedelta(minutes=20))
    def verify_warehouse(loaded: dict):
        from pipeline import tasks
        return tasks.verify()

    @task(pool="warehouse", execution_timeout=timedelta(minutes=20))
    def publish_to_bi(verified: dict):
        from pipeline import tasks
        return tasks.publish()

    generated = generate_data()
    delivered = deliver_files(generated)
    staged = stage_files(delivered)
    validated = validate_batches(staged)
    sales_loaded = load_sales_warehouse(validated)
    ier_loaded = load_ier_warehouse(sales_loaded)
    eet_loaded = load_eet_warehouse(ier_loaded)
    publish_to_bi(verify_warehouse(eet_loaded))


eet_refresh()