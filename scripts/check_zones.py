"""Why do some IoT readings land on StorageZoneKey 0?

Compares the storage zones the sensor feed reports against the zones
Dim_StorageZone actually holds (built in Phase 2 from the warehouse snapshot
feed), and checks whether the zones that DO match cover the readings' dates.

    docker compose exec -w /opt/airflow/project airflow python scripts/check_zones.py
"""
from __future__ import annotations

from pipeline.db import duck_connect, pg_connect


def show(title: str, rows, headers) -> None:
    print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")
    if not rows:
        print("  (none)")
        return
    widths = [max(len(str(h)), max((len(str(r[i])) for r in rows), default=0))
              for i, h in enumerate(headers)]
    print("  " + "  ".join(str(h).ljust(w) for h, w in zip(headers, widths)))
    print("  " + "  ".join("-" * w for w in widths))
    for r in rows[:40]:
        print("  " + "  ".join(str(v).ljust(w) for v, w in zip(r, widths)))
    if len(rows) > 40:
        print(f"  ... {len(rows) - 40} more")


def main() -> None:
    with pg_connect() as pg:
        sensor = pg.execute("""
            SELECT warehouse_id, storage_zone_id,
                   min(storage_min_temp_c), max(storage_max_temp_c),
                   count(*), min(event_timestamp_utc)::date, max(event_timestamp_utc)::date
            FROM staging.stg_iot_reading
            WHERE storage_zone_id IS NOT NULL
            GROUP BY 1, 2 ORDER BY 1, 2""").fetchall()

    with duck_connect() as duck:
        dim = duck.execute("""
            SELECT StorageZoneID, WarehouseID, StorageCondition, EffectiveFrom, EffectiveTo,
                   IsCurrent
            FROM dim_storage_zone WHERE StorageZoneKey <> 0
            ORDER BY WarehouseID, StorageZoneID""").fetchall()

    dim_ids = {r[0] for r in dim}
    sensor_ids = {r[1] for r in sensor}

    show("1. Zones the SENSOR feed reports",
         [(w, z, f"{lo}-{hi} C", f"{n:,}", str(d0), str(d1),
           "in Dim_StorageZone" if z in dim_ids else "*** MISSING ***")
          for w, z, lo, hi, n, d0, d1 in sensor],
         ["Warehouse", "Zone", "Limits", "Readings", "First", "Last", "Status"])

    show("2. Zones Dim_StorageZone holds (built from the warehouse snapshot feed)",
         [(z, w, c, str(f), str(t), cur,
           "also in sensor feed" if z in sensor_ids else "snapshot only")
          for z, w, c, f, t, cur in dim],
         ["Zone", "Warehouse", "Condition", "From", "To", "Current", "Status"])

    missing = sorted(sensor_ids - dim_ids)
    extra = sorted(dim_ids - sensor_ids)
    print(f"\n{'=' * 72}\n3. Summary\n{'=' * 72}")
    print(f"  zones in the sensor feed      : {len(sensor_ids)}")
    print(f"  zones in Dim_StorageZone      : {len(dim_ids)}")
    print(f"  sensor zones NOT in the dim   : {len(missing)}  {missing[:12]}")
    print(f"  dim zones with no sensor      : {len(extra)}  {extra[:12]}")

    print("\n  StorageCondition values already in the dimension, so a derived")
    print("  label can be checked for an exact match:")
    with duck_connect() as duck:
        for cond, n in duck.execute(
                "SELECT StorageCondition, count(*) FROM dim_storage_zone "
                "WHERE StorageZoneKey <> 0 GROUP BY 1 ORDER BY 1").fetchall():
            print(f"    {cond!r:<14} {n} zone version(s)")


if __name__ == "__main__":
    main()