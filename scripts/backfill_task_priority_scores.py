#!/usr/bin/env python3
"""
One-time / operator backfill: Task.priority_score from Task.priority label.

Seeded tasks created before priority_score wiring often have priority_score=0,
which breaks scheduler ordering (due tasks sort by priority_score DESC).

  docker exec laborforge-dev-api-1 python scripts/backfill_task_priority_scores.py --apply

Default is dry-run (prints counts only).
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import or_

from modules.database import SessionLocal
from modules.models import Task
from modules.tasks.priority_scores import priority_score_for_task

_SCORES = {
    "critical": 100.0,
    "high": 75.0,
    "normal": 50.0,
    "low": 25.0,
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write updates; omit for dry-run.",
    )
    args = parser.parse_args()

    db = SessionLocal()
    try:
        q = db.query(Task).filter(
            or_(Task.priority_score.is_(None), Task.priority_score == 0.0),
            Task.priority.isnot(None),
        )
        rows = q.all()
        would_update = []
        for t in rows:
            label = (t.priority or "").strip().lower()
            score = priority_score_for_task(t.priority, t.task_type)
            if label in _SCORES or (t.task_type or "").strip().lower() in {
                "initial_behavioral_interview",
                "ontology_initialization",
                "system_readiness_check",
            }:
                would_update.append((t.id, label or t.task_type, score))

        print(f"candidates: {len(would_update)} (of {len(rows)} rows with null/zero score)")
        for tid, lab, sc in would_update[:20]:
            print(f"  task id={tid} priority={lab} -> priority_score={sc}")
        if len(would_update) > 20:
            print(f"  ... and {len(would_update) - 20} more")

        if args.apply and would_update:
            for t in rows:
                score = priority_score_for_task(t.priority, t.task_type)
                label = (t.priority or "").strip().lower()
                if label in _SCORES or (t.task_type or "").strip().lower() in {
                    "initial_behavioral_interview",
                    "ontology_initialization",
                    "system_readiness_check",
                }:
                    t.priority_score = score
            db.commit()
            print("committed.")
        elif args.apply:
            print("nothing to update.")
        else:
            print("dry-run only; pass --apply to write.")

        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
