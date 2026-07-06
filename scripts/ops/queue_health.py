#!/usr/bin/env python
"""Emit Celery/queue health as compact JSON — a single, dependency-free accessor
so operators (and tooling) don't have to hand-assemble redis-cli + docker-exec.

Usage:
    docker exec laborforge-api-1 python scripts/ops/queue_health.py
    docker exec laborforge-api-1 python scripts/ops/queue_health.py --watch 5   # repeat every 5s

Reports:
  - queues_pending: backlog length per queue (tasks waiting to be picked up)
  - in_flight:      active / reserved / scheduled task counts (across workers)
  - workers:        worker node names currently online

Uses the app's own broker connection (so it picks up the configured redis URL +
password automatically) for queue depths, and celery control.inspect for the
in-flight/worker view. Fail-soft: any sub-probe that errors is reported inline
rather than aborting the whole report.
"""
import argparse
import json
import sys
import time

# Queue names are the routing keys configured in modules/celery_app.py.
QUEUES = ("high_priority", "default", "low_priority")


def collect() -> dict:
    from modules.celery_app import celery_app

    out = {"queues_pending": {}, "in_flight": {}, "workers": []}

    # Pending backlog: for a redis broker each queue is a redis list keyed by the
    # queue name. Use the app's broker connection so credentials come from config.
    try:
        with celery_app.connection_or_acquire() as conn:
            client = conn.default_channel.client
            for q in QUEUES:
                try:
                    out["queues_pending"][q] = client.llen(q)
                except Exception as e:  # noqa: BLE001
                    out["queues_pending"][q] = f"err:{type(e).__name__}"
    except Exception as e:  # noqa: BLE001
        out["queues_pending"]["_error"] = f"{type(e).__name__}: {e}"

    # In-flight + workers via control.inspect (no broker auth needed).
    try:
        insp = celery_app.control.inspect(timeout=10)
        for label, fn in (("active", insp.active), ("reserved", insp.reserved), ("scheduled", insp.scheduled)):
            try:
                data = fn() or {}
                out["in_flight"][label] = sum(len(v) for v in data.values())
                if data and not out["workers"]:
                    out["workers"] = sorted(data.keys())
            except Exception as e:  # noqa: BLE001
                out["in_flight"][label] = f"err:{type(e).__name__}"
    except Exception as e:  # noqa: BLE001
        out["in_flight"]["_error"] = f"{type(e).__name__}: {e}"

    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Celery/queue health as JSON")
    ap.add_argument("--watch", type=int, default=0, help="repeat every N seconds (0 = once)")
    args = ap.parse_args()

    while True:
        print(json.dumps(collect()))
        sys.stdout.flush()
        if args.watch <= 0:
            return 0
        time.sleep(args.watch)


if __name__ == "__main__":
    raise SystemExit(main())
