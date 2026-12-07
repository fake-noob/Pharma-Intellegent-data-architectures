"""IER refresh: bring one new batch of Inventory, Expiry & Replenishment data through
the whole pipeline.

    generate -> deliver -> stage -> validate -> load_sales -> load_ier -> verify -> publish

The project plan asks for the daily snapshot extraction to be automated in Airflow, so
this DAG is **scheduled daily** rather than triggered by hand. Every task is idempotent:
generation reuses files that already exist, staging skips file content it has already
seen, validation only handles batches not yet validated, and both mart loads only read
batches not yet recorded in ``etl_batch_load``. A daily tick with nothing new to do is
therefore a no-op that still proves the schedule is live, and the demo can additionally
trigger the DAG by hand for refresh 1 and refresh 2.

``04_warehouse_data`` is a periodic snapshot, so the files for a refresh must be staged
in order: production batches, then the shipments that carry them, then the warehouse lots
they become. ``pipeline/tasks.refresh_files`` fixes that order.

Each task is one function in ``pipeline/tasks.py``, so this file only wires them. The
warehouse steps share the ``warehouse`` pool (1 slot) because DuckDB allows one writer.
"""
from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.decorators import dag, task
from airflow.models.param import Param

DEFAULTS = {"owner": "ier-team", "retries": 1, "retry_delay": timedelta(seconds=30)}


@dag(
    dag_id="ier_refresh",
    description="Generate, ingest, validate, load, verify and publish one IER refresh",
    schedule="@daily",                   # the plan's "automate daily snapshot extraction"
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
    tags=["ier", "phase2"],
    doc_md=__doc__,
)
def ier_refresh():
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
    publish_to_bi(verify_warehouse(ier_loaded))


ier_refresh()