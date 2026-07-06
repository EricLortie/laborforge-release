from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy.orm import Session

from modules.models import Ecosystem, Task
from modules.seeding.profile_schedule_overrides import (
    resolve_job_schedule_runner_interval,
    resolve_job_schedule_runner_max_fanout,
)
from modules.services.task_service import TaskService, DedupeStrategy

logger = logging.getLogger(__name__)


def seed_job_schedule_runner_tasks(db: Session) -> Dict[str, Any]:
    """
    Seed one recurring job schedule runner task per ecosystem.

    The runner task evaluates installed jobs and their scheduled_tasks, then fans out
    per-agent work tasks for agents assigned those jobs.

    The returned dict carries enough detail for operators to spot the
    structural failure mode where an active ecosystem ends up WITHOUT a
    runner row (every downstream agent in that ecosystem then produces
    no scheduled work). Specifically:

    - ``inactive_skipped``: list of ``{ecosystem_id, ecosystem_slug}``
      for ecosystems excluded by the ``is_active == True`` filter.
      Distinct from "task already existed" — these never got considered.
      If an ecosystem later flips active via degradation recovery, it
      needs its runner seeded by the recovery path (or by a future
      reset) — otherwise it stays activity-less and the comms-strategy
      filter (``_ecosystem_has_real_activity``) will continue to skip it.
    - ``without_runner``: list of ``{ecosystem_id, ecosystem_slug}`` for
      ecosystems that ARE active but ended this run without a runner
      Task. Should always be empty after a successful seed; non-empty
      means the seeder errored partway and the operator should
      investigate before relying on the seed.
    """
    results: Dict[str, Any] = {
        "created": 0,
        "skipped": 0,
        "errors": [],
        "inactive_skipped": [],
        "without_runner": [],
    }

    service = TaskService(db)
    runner_interval = resolve_job_schedule_runner_interval()
    runner_max_fanout = resolve_job_schedule_runner_max_fanout()
    all_ecosystems = db.query(Ecosystem).all()
    active_ecosystems: list = []
    for eco in all_ecosystems:
        if eco.is_active:
            active_ecosystems.append(eco)
        else:
            results["inactive_skipped"].append({
                "ecosystem_id": eco.id,
                "ecosystem_slug": eco.slug,
            })

    for eco in active_ecosystems:
        try:
            # Deterministic task ID for idempotency
            task_id = f"job_schedule_runner_{eco.id}"

            result = service.create_task(
                task_id=task_id,
                task_type="job_schedule_runner",
                dedupe_strategy=DedupeStrategy.TASK_ID,
                ecosystem_id=int(eco.id),
                created_by="system",
                provider="system",
                action_type="system_maintenance",
                description=f"Job schedule runner for ecosystem {eco.slug}",
                scheduled_for=datetime.now(timezone.utc),
                status="scheduled",
                schedule=runner_interval,
                cron_expression=runner_interval,
                priority="normal",
                task_category="workflow",
                function_name="run_job_schedules",
                function_params={"ecosystem_id": int(eco.id)},
                input_data={
                    "ecosystem_id": int(eco.id),
                    "max_fanout_tasks": runner_max_fanout,
                },
                max_retries=1,
                retry_delay=60,
                execution_timeout=300,
            )

            if result.skipped:
                results["skipped"] += 1
                continue

            if not result.created:
                raise ValueError(f"Failed to create task: {result.skip_reason}")

            results["created"] += 1
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            logger.error("Failed to seed job schedule runner for ecosystem %s: %s", eco.slug, e, exc_info=True)
            results["errors"].append({"ecosystem_id": eco.id, "ecosystem_slug": eco.slug, "error": str(e)})

    # Post-seed audit: which active ecosystems lack a runner Task?
    # Should always be empty for a successful run — non-empty means an
    # error path landed earlier in this loop and the operator should
    # investigate before assuming the seed is complete. Single COUNT
    # query keeps this cheap; we only enumerate names on a mismatch.
    if active_ecosystems:
        eco_ids = [int(eco.id) for eco in active_ecosystems]
        runner_rows = (
            db.query(Task.ecosystem_id)
            .filter(Task.task_type == "job_schedule_runner")
            .filter(Task.ecosystem_id.in_(eco_ids))
            .all()
        )
        ecosystems_with_runner = {int(row[0]) for row in runner_rows if row[0] is not None}
        for eco in active_ecosystems:
            if int(eco.id) not in ecosystems_with_runner:
                results["without_runner"].append({
                    "ecosystem_id": eco.id,
                    "ecosystem_slug": eco.slug,
                })

    if results["without_runner"]:
        logger.warning(
            "Job schedule runner seed completed but %d active ecosystem(s) have "
            "no runner Task: %s. Downstream incident-comms filter will skip "
            "them until a runner is seeded; check this run's errors list and "
            "the platform-integrity ``scheduled_runner_health`` check.",
            len(results["without_runner"]),
            ", ".join(e["ecosystem_slug"] for e in results["without_runner"]),
        )

    if results["inactive_skipped"]:
        logger.info(
            "Job schedule runner seed skipped %d inactive ecosystem(s): %s. "
            "These will not produce scheduled work until they're re-activated "
            "AND a runner is seeded for them.",
            len(results["inactive_skipped"]),
            ", ".join(e["ecosystem_slug"] for e in results["inactive_skipped"]),
        )

    return results


