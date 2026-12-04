"""Command-line entry point for the Phase 2 IER pipeline.

    python -m pipeline.run_phase2                  # ingest -> validate -> mart -> publish
    python -m pipeline.run_phase2 ingest           # stage the three IER extracts only
    python -m pipeline.run_phase2 landing validate mart   # refresh from the landing zone

Phase 2 reuses every Phase 1 mechanism: the same raw/typed staging tables, the
same validation engine, the same batch bookkeeping. Only the source list
differs, so the data engineering dashboards pick up IER batches without any
change to them.

Publishing copies the IER dimensions, the two small facts and the five IER
aggregates into the Postgres ``mart`` schema that Grafana reads.
"""
from __future__ import annotations

import argparse
import json
import logging
import time

DEFAULT_STEPS = ("ingest", "validate", "mart", "publish")
STEPS = DEFAULT_STEPS + ("landing",)


def run_step(name: str):
    if name == "ingest":
        from .ingest import run_ingest
        from .sources import PHASE2_SOURCES
        return run_ingest(PHASE2_SOURCES)
    if name == "landing":
        from .watcher import process_landing
        return process_landing()
    if name == "validate":
        from .validate import run_validate
        return run_validate()
    if name == "mart":
        from .mart_ier import run_ier_mart_load
        return run_ier_mart_load()
    if name == "publish":
        from .publish import run_publish
        return run_publish()
    raise ValueError(name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("steps", nargs="*", choices=STEPS, default=list(DEFAULT_STEPS))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for step in args.steps:
        t0 = time.perf_counter()
        result = run_step(step)
        logging.info("step %s finished in %.1fs", step, time.perf_counter() - t0)
        print(json.dumps({"step": step, "result": result}, default=str, indent=2))


if __name__ == "__main__":
    main()