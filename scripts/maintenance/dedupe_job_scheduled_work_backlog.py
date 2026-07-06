"""Collapse stacked job_scheduled_work backlog rows for the same agent slot.

Why:
  The job schedule runner dedupes on full task_id (includes cron window_id).
  When LLM execution is blocked, tasks stay ``scheduled`` and each new cron
  window creates another row for the same (ecosystem, install, schedule_key,
  agent). This script marks older stacked windows as ``skipped``.

  After deploying the backlog-aware runner guard in
  ``modules/jobs/scheduling.py``, run this once to clean existing prod/dev
  backlogs.

Usage:
  # Dry-run (default)
  docker exec laborforge-dev-api-1 python \\
      scripts/maintenance/dedupe_job_scheduled_work_backlog.py

  # Apply
  docker exec laborforge-dev-api-1 python \\
      scripts/maintenance/dedupe_job_scheduled_work_backlog.py --apply

  # Scope to one ecosystem, keep oldest window instead
  docker exec laborforge-dev-api-1 python \\
      scripts/maintenance/dedupe_job_scheduled_work_backlog.py \\
      --apply --ecosystem-id 1 --keep oldest
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.jobs.schedule_backlog import (
    KeepPolicy,
    fetch_scheduled_job_backlog_tasks,
    partition_scheduled_job_backlog,
    select_tasks_to_supersede,
    supersede_tasks,
)
from modules.models import Task


logger = logging.getLogger(__name__)


def _summarize_groups(
    groups: Dict[Tuple[int, int, str, int], List[Task]],
) -> Dict[str, int]:
    by_job_schedule: Dict[str, int] = defaultdict(int)
    duplicate_groups = 0
    duplicate_rows = 0

    for group_tasks in groups.values():
        if len(group_tasks) <= 1:
            continue
        duplicate_groups += 1
        duplicate_rows += len(group_tasks) - 1
        payload = group_tasks[0].input_data if isinstance(group_tasks[0].input_data, dict) else {}
        job_slug = str(payload.get("job_slug") or "(missing)")
        schedule_key = str(payload.get("schedule_key") or "(missing)")
        by_job_schedule[f"{job_slug}/{schedule_key}"] += len(group_tasks) - 1

    return {
        "duplicate_groups": duplicate_groups,
        "duplicate_rows": duplicate_rows,
        "by_job_schedule": dict(
            sorted(by_job_schedule.items(), key=lambda item: (-item[1], item[0]))
        ),
    }


def _print_samples(to_supersede: List[Task], limit: int = 8) -> None:
    if not to_supersede:
        return
    logger.info("Sample rows to supersede (first %d):", min(limit, len(to_supersede)))
    for task in to_supersede[:limit]:
        payload = task.input_data if isinstance(task.input_data, dict) else {}
        logger.info(
            "  task_id=%s eco=%s agent=%s job=%s schedule=%s window=%s created_at=%s",
            task.task_id,
            task.ecosystem_id,
            task.target_agent_id,
            payload.get("job_slug"),
            payload.get("schedule_key"),
            payload.get("schedule_window_id"),
            task.created_at,
        )


def run(
    db: Session,
    *,
    apply: bool,
    ecosystem_id: Optional[int],
    keep: KeepPolicy,
) -> int:
    before_count = db.execute(
        text(
            """
            SELECT count(*) FROM tasks
            WHERE task_type = 'job_scheduled_work' AND status = 'scheduled'
            """
            + (" AND ecosystem_id = :eco_id" if ecosystem_id is not None else "")
        ),
        {"eco_id": ecosystem_id} if ecosystem_id is not None else {},
    ).scalar()

    tasks = fetch_scheduled_job_backlog_tasks(db, ecosystem_id=ecosystem_id)
    groups = partition_scheduled_job_backlog(tasks)
    summary = _summarize_groups(groups)
    to_keep, to_supersede = select_tasks_to_supersede(groups, keep=keep)

    logger.info("=== JOB SCHEDULED WORK BACKLOG DEDUPE ===")
    logger.info("mode=%s keep=%s ecosystem_id=%s", "APPLY" if apply else "DRY-RUN", keep, ecosystem_id)
    logger.info("scheduled_before=%s", before_count)
    logger.info("groups_total=%s duplicate_groups=%s rows_to_supersede=%s", len(groups), summary["duplicate_groups"], len(to_supersede))
    logger.info("rows_to_keep=%s", len(to_keep))

    if summary["by_job_schedule"]:
        logger.info("--- top duplicate job/schedule offenders ---")
        for label, count in list(summary["by_job_schedule"].items())[:20]:
            logger.info("  %4d  %s", count, label)

    _print_samples(to_supersede)

    if not to_supersede:
        logger.info("No duplicate backlog rows found.")
        return 0

    if not apply:
        logger.info(
            "Dry-run complete. Re-run with --apply to mark %d rows as skipped.",
            len(to_supersede),
        )
        return 0

    superseded = supersede_tasks(db, to_supersede)
    db.commit()

    after_count = db.execute(
        text(
            """
            SELECT count(*) FROM tasks
            WHERE task_type = 'job_scheduled_work' AND status = 'scheduled'
            """
            + (" AND ecosystem_id = :eco_id" if ecosystem_id is not None else "")
        ),
        {"eco_id": ecosystem_id} if ecosystem_id is not None else {},
    ).scalar()

    logger.info("Applied: superseded=%s scheduled_after=%s", superseded, after_count)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Collapse duplicate pending job_scheduled_work backlog rows.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Mark duplicate rows as skipped (default is dry-run).",
    )
    parser.add_argument(
        "--ecosystem-id",
        type=int,
        default=None,
        help="Limit cleanup to a single ecosystem.",
    )
    parser.add_argument(
        "--keep",
        choices=("newest", "oldest"),
        default="newest",
        help="Which pending window to keep per duplicate group (default: newest).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Verbose logging.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    db = SessionLocal()
    try:
        return run(
            db,
            apply=bool(args.apply),
            ecosystem_id=args.ecosystem_id,
            keep=args.keep,
        )
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
