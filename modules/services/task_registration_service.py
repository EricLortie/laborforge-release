# modules/services/task_registration_service.py
"""
Task Registration Service

Syncs Celery Beat schedule to PlatformTaskDefinition records,
enabling per-ecosystem configuration of platform tasks.
"""

import logging
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timezone
from sqlalchemy import inspect as sa_inspect, literal_column, or_ as sa_or
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from modules.models import PlatformTaskDefinition

logger = logging.getLogger(__name__)

# Task category mappings based on task path patterns
TASK_CATEGORIES = {
    "memory": [
        "memory_extraction",
        "memory_consolidation",
        "memory_decay",
        "memory_pruning",
        "memory_service",
    ],
    "rag": [
        "rag_tasks",
        "content_processing",
        "vector",
        "embedding",
        "chroma",
    ],
    "diagnostics": [
        "diagnostic",
        "health_check",
        "integrity",
        "circuit_breaker",
        "degradation",
    ],
    "analytics": [
        "analytics",
        "metrics",
        "stats",
        "dashboard",
        "snapshot",
    ],
    "social": [
        "social_room",
        "checkin",
        "social_post",
    ],
    "federation": [
        "federation",
        "federated",
    ],
    "workflow": [
        "workflow",
        "langgraph",
    ],
    "scheduler": [
        "scheduled_tasks",
        "task_cleanup",
        "sync_agent",
    ],
    "cache": [
        "cache",
        "invalidate",
        "warmup",
    ],
    "content": [
        "content_",
        "seo_",
        "sitemap",
    ],
    "agents": [
        "agent_",
        "a2a_",
        "onboarding",
    ],
    "system": [
        "cleanup",
        "maintenance",
        "prune",
        "archive",
    ],
}

# Tasks that should NOT be overridable (critical system tasks)
NON_OVERRIDABLE_TASKS = [
    "circuit-breaker",
    "integrity-check",
    "degradation-recovery",
    "health-monitor",
    "celery-heartbeat",
]

# Tasks that should NOT be disableable (essential for platform operation)
NON_DISABLEABLE_TASKS = [
    "circuit-breaker",
    "integrity-check",
    "degradation-recovery",
    "health-monitor",
]

# Critical tasks (always run, cannot be modified)
CRITICAL_TASKS = [
    "circuit-breaker-recovery",
    "system-integrity-check",
]


def _categorize_task(task_path: str, task_name: str) -> str:
    """Determine category based on task path and name."""
    combined = f"{task_path} {task_name}".lower()

    for category, patterns in TASK_CATEGORIES.items():
        for pattern in patterns:
            if pattern in combined:
                return category

    return "system"


def _parse_schedule(schedule_config: Dict[str, Any]) -> Tuple[str, Optional[int], Optional[int]]:
    """
    Parse Celery Beat schedule config into cron expression and bounds.

    Returns: (cron_or_interval_str, min_interval_seconds, max_interval_seconds)
    """
    schedule = schedule_config.get("schedule")

    if schedule is None:
        return "unknown", None, None

    # Handle crontab schedules
    if hasattr(schedule, "minute") and hasattr(schedule, "hour"):
        # It's a crontab object
        minute = getattr(schedule, "_orig_minute", "*")
        hour = getattr(schedule, "_orig_hour", "*")
        day_of_week = getattr(schedule, "_orig_day_of_week", "*")
        day_of_month = getattr(schedule, "_orig_day_of_month", "*")
        month = getattr(schedule, "_orig_month_of_year", "*")

        cron = f"{minute} {hour} {day_of_month} {month} {day_of_week}"
        return cron, None, None

    # Handle timedelta/interval schedules
    if hasattr(schedule, "total_seconds"):
        seconds = int(schedule.total_seconds())
        # Convert to readable interval
        if seconds < 60:
            interval_str = f"every {seconds} seconds"
        elif seconds < 3600:
            interval_str = f"every {seconds // 60} minutes"
        else:
            interval_str = f"every {seconds // 3600} hours"

        # Set reasonable bounds (50% to 200% of default)
        min_interval = max(30, seconds // 2)
        max_interval = seconds * 2

        return interval_str, min_interval, max_interval

    return str(schedule), None, None


def _humanize_task_name(task_name: str) -> str:
    """Convert task name to human-readable display name."""
    # Remove common prefixes/suffixes
    name = task_name.replace("-", " ").replace("_", " ")
    # Title case
    name = " ".join(word.capitalize() for word in name.split())
    return name


def _task_requires_llm(task_path: str) -> bool:
    """Check if task requires LLM calls."""
    llm_indicators = [
        "memory_extraction",
        "memory_consolidation",
        "agent_checkin",
        "social_room",
        "content_generation",
        "seo_generation",
        "summariz",
    ]
    return any(indicator in task_path.lower() for indicator in llm_indicators)


def _task_requires_agent(task_path: str) -> bool:
    """Check if task operates on specific agents."""
    agent_indicators = [
        "agent_checkin",
        "agent_task",
        "a2a_",
        "social_room",
    ]
    return any(indicator in task_path.lower() for indicator in agent_indicators)


class TaskRegistrationService:
    """
    Syncs Celery Beat schedule to PlatformTaskDefinition records.

    This enables:
    - Per-ecosystem schedule overrides
    - Task enable/disable at ecosystem level
    - Rate limiting and scheduling policies
    """

    def __init__(self, db: Session):
        self.db = db

    def _platform_task_table_available(self) -> bool:
        """Return True once migrations have created platform task tables."""
        try:
            inspector = sa_inspect(self.db.bind)
            return bool(inspector.has_table("platform_task_definitions"))
        except Exception as e:
            logger.debug("Could not inspect platform task tables: %s", e)
            return False

    def sync_platform_tasks(self, beat_schedule: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        """
        Sync Celery Beat schedule to PlatformTaskDefinition table.

        Args:
            beat_schedule: The celery_app.conf.beat_schedule dict

        Returns:
            Summary of sync operation

        Concurrency note: each task is upserted atomically via Postgres
        ``INSERT ... ON CONFLICT DO UPDATE`` and isolated in its own
        SAVEPOINT, so:

          - Two API workers starting simultaneously cannot race into a
            duplicate-key violation (the previous check-then-insert
            pattern was TOCTOU-racy).
          - A failure on one task can no longer poison earlier tasks in
            the same outer transaction (the previous code rolled back
            the whole session on any single error).
        """
        if not self._platform_task_table_available():
            logger.info("Platform task table not available yet; skipping task registration sync")
            return {
                "total_tasks": len(beat_schedule),
                "created": 0,
                "updated": 0,
                "unchanged": 0,
                "errors": [],
                "skipped": True,
                "reason": "platform_task_definitions_missing",
                "synced_at": datetime.now(timezone.utc).isoformat(),
            }

        created = 0
        updated = 0
        unchanged = 0
        errors = []

        for task_name, config in beat_schedule.items():
            # Per-task SAVEPOINT so a failure on one task doesn't undo
            # the work done for earlier tasks in this same transaction.
            sp = self.db.begin_nested()
            try:
                result = self._sync_single_task(task_name, config)
                sp.commit()
                if result == "created":
                    created += 1
                elif result == "updated":
                    updated += 1
                else:
                    unchanged += 1
            except Exception as e:
                sp.rollback()
                logger.error("Error syncing task %s: %s", task_name, e)
                errors.append({"task": task_name, "error": str(e)})

        self.db.commit()

        summary = {
            "total_tasks": len(beat_schedule),
            "created": created,
            "updated": updated,
            "unchanged": unchanged,
            "errors": errors,
            "synced_at": datetime.now(timezone.utc).isoformat(),
        }

        logger.info(
            "Platform task sync complete: %d created, %d updated, %d unchanged, %d errors",
            created, updated, unchanged, len(errors),
        )
        return summary

    def _sync_single_task(self, task_name: str, config: Dict[str, Any]) -> str:
        """
        Sync a single task to the database via atomic upsert.

        Returns: "created", "updated", or "unchanged".

        We use Postgres ``INSERT ... ON CONFLICT (task_name) DO UPDATE``
        so concurrent callers (e.g., multiple API/uvicorn workers
        starting at once) never collide on the unique constraint. The
        ``xmax = 0`` returning trick distinguishes a fresh insert from
        a conflict-driven update — Postgres sets ``xmax`` to the current
        transaction id only when the visible row was an UPDATE target;
        a freshly inserted row has ``xmax = 0``.

        Change detection ("updated" vs "unchanged") is preserved by
        using a WHERE clause on the DO UPDATE: the UPDATE only fires
        when a tracked field actually differs, so unchanged rows show
        up as conflicts-without-update (xmax stays 0 after the no-op).
        """
        task_path = config.get("task", "")
        queue = config.get("options", {}).get("queue", "default")

        default_schedule, min_interval, max_interval = _parse_schedule(config)

        category = _categorize_task(task_path, task_name)
        display_name = _humanize_task_name(task_name)

        is_overridable = not any(p in task_name.lower() for p in NON_OVERRIDABLE_TASKS)
        is_disableable = not any(p in task_name.lower() for p in NON_DISABLEABLE_TASKS)
        is_critical = any(p in task_name.lower() for p in CRITICAL_TASKS)

        requires_llm = _task_requires_llm(task_path)
        requires_agent = _task_requires_agent(task_path)

        values = {
            "task_name": task_name,
            "celery_task_path": task_path,
            "display_name": display_name,
            "description": f"Platform task: {task_path}",
            "category": category,
            "default_schedule": default_schedule,
            "default_queue": queue,
            "default_priority": 5,
            "is_overridable": is_overridable,
            "is_disableable": is_disableable,
            "is_critical": is_critical,
            "min_interval_seconds": min_interval,
            "max_interval_seconds": max_interval,
            "requires_agent": requires_agent,
            "requires_llm": requires_llm,
        }

        stmt = pg_insert(PlatformTaskDefinition).values(**values)

        # Fields we let DO UPDATE rewrite. Leaving task_name out is
        # required (it's the conflict key); leaving id/created_at out
        # preserves the original row's identity + insertion timestamp.
        update_set_keys = (
            "celery_task_path",
            "display_name",
            "description",
            "category",
            "default_schedule",
            "default_queue",
            "default_priority",
            "is_overridable",
            "is_disableable",
            "is_critical",
            "min_interval_seconds",
            "max_interval_seconds",
            "requires_agent",
            "requires_llm",
        )
        update_set = {k: stmt.excluded[k] for k in update_set_keys}

        # Suppress UPDATE when nothing changed — preserves the historic
        # "unchanged" counter and avoids touching updated_at unnecessarily.
        # Cast both sides to text so NULL comparisons behave (any IS DISTINCT
        # FROM works here too; using a column-level comparison keeps the
        # generated SQL readable).
        change_clauses = [
            getattr(PlatformTaskDefinition, k).is_distinct_from(stmt.excluded[k])
            for k in update_set_keys
        ]
        stmt = stmt.on_conflict_do_update(
            index_elements=["task_name"],
            set_=update_set,
            where=sa_or(*change_clauses),
        ).returning(
            PlatformTaskDefinition.id,
            literal_column("xmax = 0").label("inserted"),
        )

        result = self.db.execute(stmt)
        row = result.first()
        if row is None:
            # WHERE clause filtered out the UPDATE on a no-op conflict —
            # Postgres returns nothing in that case. Treat as unchanged.
            return "unchanged"
        return "created" if row.inserted else "updated"

    def get_ecosystem_effective_tasks(
        self,
        ecosystem_id: int,
        category: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Get all platform tasks with ecosystem-specific effective configuration.

        Args:
            ecosystem_id: The ecosystem to get config for
            category: Optional category filter

        Returns:
            List of tasks with effective configuration
        """
        from modules.models import EcosystemTaskConfig

        query = self.db.query(PlatformTaskDefinition)
        if category:
            query = query.filter(PlatformTaskDefinition.category == category)

        tasks = query.all()
        result = []

        for task in tasks:
            # Get ecosystem override if exists
            override = self.db.query(EcosystemTaskConfig).filter(
                EcosystemTaskConfig.ecosystem_id == ecosystem_id,
                EcosystemTaskConfig.platform_task_id == task.id,
            ).first()

            effective = {
                "task_name": task.task_name,
                "display_name": task.display_name,
                "category": task.category,
                "celery_task_path": task.celery_task_path,
                "default_schedule": task.default_schedule,
                "is_overridable": task.is_overridable,
                "is_disableable": task.is_disableable,
                "is_critical": task.is_critical,
                "requires_llm": task.requires_llm,
                "requires_agent": task.requires_agent,
                # Effective values (override or default)
                "enabled": override.enabled if override else True,
                "effective_schedule": override.schedule_override if override and override.schedule_override else task.default_schedule,
                "effective_priority": override.priority_override if override and override.priority_override else task.default_priority,
                "has_override": override is not None,
            }
            result.append(effective)

        return result

    def is_task_enabled_for_ecosystem(
        self,
        task_name: str,
        ecosystem_id: int,
    ) -> bool:
        """
        Check if a platform task is enabled for a specific ecosystem.

        Falls back to True if no override exists (default enabled).
        """
        from modules.models import EcosystemTaskConfig

        task = self.db.query(PlatformTaskDefinition).filter(
            PlatformTaskDefinition.task_name == task_name
        ).first()

        if not task:
            return True  # Unknown tasks run by default

        if task.is_critical:
            return True  # Critical tasks always run

        override = self.db.query(EcosystemTaskConfig).filter(
            EcosystemTaskConfig.ecosystem_id == ecosystem_id,
            EcosystemTaskConfig.platform_task_id == task.id,
        ).first()

        if override:
            return override.enabled

        return True  # Default enabled


def sync_platform_tasks_on_startup():
    """
    Called during application startup to sync tasks.

    Usage:
        from modules.services.task_registration_service import sync_platform_tasks_on_startup
        sync_platform_tasks_on_startup()
    """
    from modules.database import SessionLocal
    from modules.celery_app import celery_app

    db = SessionLocal()
    try:
        service = TaskRegistrationService(db)
        result = service.sync_platform_tasks(celery_app.conf.beat_schedule)
        logger.info(f"Platform tasks synced: {result}")
        return result
    except Exception as e:
        logger.error(f"Failed to sync platform tasks: {e}")
        raise
    finally:
        db.close()
