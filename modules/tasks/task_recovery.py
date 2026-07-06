"""
Stuck Task Recovery Module

Provides automated detection and recovery of stuck tasks through:
1. Deterministic timeout enforcement (cancel tasks stuck beyond their timeout)
2. Agent-as-code analysis (use Guard agent to analyze patterns and root causes)
3. Self-healing actions (retry, reassign, or permanently fail tasks)

This module bridges the gap between detection (platform_integrity_service)
and the self-healing system (self_healing_tasks).
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional, Tuple
from sqlalchemy.orm import Session

import uuid

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask
from modules.models import (
    Task,
    Agent,
    Conversation,
    Content,
    DegradationState,
    DegradationEvent,
    LogEntry,
    MemoryExtractionTracking,
    OntologyExtractionLog,
    SocialRoomEvent,
)

logger = logging.getLogger(__name__)

# =============================================================================
# Configuration
# =============================================================================
#
# Module-level constants below are last-resort fallbacks. Authoritative values
# live in cascading_config under `task_recovery.*` and are resolved lazily by
# `_recovery_tuning()` (called once per process and cached). Operators can
# tune per-ecosystem; the recovery sweep is process-wide so the admin
# ecosystem's settings drive global behavior.

# Task timeout thresholds (in seconds)
DEFAULT_TASK_TIMEOUT = 3600
JOB_SCHEDULED_WORK_TIMEOUT = 1800
CONVERSATION_TASK_TIMEOUT = 1200
WORKFLOW_TASK_TIMEOUT = 7200

# Threshold for scheduled tasks that never got picked up
SCHEDULED_TASK_STUCK_THRESHOLD = 1800
PENDING_TASK_STUCK_THRESHOLD = 1800

# Thresholds for agent analysis
MIN_STUCK_TASKS_FOR_ANALYSIS = 3
ANALYSIS_COOLDOWN_MINUTES = 60
SAME_PATTERN_COOLDOWN_HOURS = 6  # Not surfaced in cascading_config — distinct concept

# Recovery action limits
MAX_RECOVERY_RETRIES = 2  # Internal retry behavior, not user-tunable
MAX_TASKS_PER_RUN = 50

# LF-3: a task deferred this many consecutive times by the LLM-backbone-down
# guard (`deferred_backbone_down`) WITHOUT ever executing is escalated to an
# operator review signal — it is effectively abandoned. At the 30-minute defer
# cadence this is ~24h, mirroring STALE_ONESHOT_REAP_HOURS (the one-shot
# staleness horizon). The task is NEVER failed; it keeps deferring so it resumes
# when the backbone recovers. Override via cascading_config
# `task_recovery.chronic_deferral_count`; 0 disables the escalation.
CHRONIC_DEFERRAL_COUNT = 48

# Stale one-shot reaper: a one-shot (non-recurring) scheduled/pending/queued task
# still un-runnable this many hours past its due time is stale debris (a fresh
# cadence task supersedes it) and is terminalized to 'expired' so the backlog
# cannot grow without bound. Maintenance-hygiene default; override per-ecosystem
# via cascading_config `task_recovery.stale_oneshot_reap_hours`. Recurring tasks
# are EXEMPT (they self-reschedule). A value <= 0 disables the reaper.
STALE_ONESHOT_REAP_HOURS = 24
STALE_REAP_MAX_PER_RUN = 1000
# Non-terminal statuses the reaper considers (mirrors the dispatcher's eligible
# set; terminal states like completed/failed/skipped/cancelled/expired are left
# alone).
STALE_REAP_STATUSES = ["scheduled", "pending", "queued"]

# Domain-specific stale thresholds (not part of the generic group above).
SOCIAL_EVENT_STALE_SECONDS = 600
MEMORY_EXTRACTION_STALE_SECONDS = 900
ONTOLOGY_EXTRACTION_STALE_SECONDS = 1800


def _recovery_tuning() -> Dict[str, Any]:
    """Process-cached resolver for the task_recovery config group.

    Delegates to ``modules.runtime_tuning.cached_admin_runtime_config`` so
    the cache + DB-session lifecycle is shared across all admin-scoped
    runtime resolvers.
    """
    from modules.runtime_tuning import cached_admin_runtime_config

    return cached_admin_runtime_config(
        "task_recovery",
        default={
            "default_timeout_seconds": DEFAULT_TASK_TIMEOUT,
            "scheduled_work_timeout_seconds": JOB_SCHEDULED_WORK_TIMEOUT,
            "conversation_timeout_seconds": CONVERSATION_TASK_TIMEOUT,
            "workflow_timeout_seconds": WORKFLOW_TASK_TIMEOUT,
            "stuck_threshold_seconds": SCHEDULED_TASK_STUCK_THRESHOLD,
            "min_stuck_for_analysis": MIN_STUCK_TASKS_FOR_ANALYSIS,
            "analysis_cooldown_minutes": ANALYSIS_COOLDOWN_MINUTES,
            "max_per_run": MAX_TASKS_PER_RUN,
            "stale_oneshot_reap_hours": STALE_ONESHOT_REAP_HOURS,
            "stale_reap_max_per_run": STALE_REAP_MAX_PER_RUN,
            "chronic_deferral_count": CHRONIC_DEFERRAL_COUNT,
        },
    )


def _chronic_deferral_count() -> int:
    """Resolved escalation threshold for consecutive outage deferrals (LF-3).

    0 (or negative) disables the chronic-deferral escalation.
    """
    try:
        return int(_recovery_tuning().get("chronic_deferral_count", CHRONIC_DEFERRAL_COUNT))
    except (TypeError, ValueError):
        return CHRONIC_DEFERRAL_COUNT


def _escalate_chronic_deferral(db: Session, task: Task) -> bool:
    """Raise an operator review signal for a task deferred past the chronic
    threshold (LF-3).

    The task is NOT failed — it keeps deferring so it resumes when the backbone
    recovers; this only surfaces that outage-blocked work is piling up (the
    20-day-overdue compliance jobs the audit flagged would have tripped this).
    The incident-review service deduplicates by fingerprint, so re-emitting for
    the same task is safe; we additionally only call this once, on the crossing.
    """
    try:
        from modules.services.incident_review_service import (
            IncidentReviewSignal,
            create_incident_review_signal,
        )

        create_incident_review_signal(
            db,
            IncidentReviewSignal(
                incident_type="chronic_task_deferral",
                affected_subsystem="task-recovery",
                scope="platform",
                recovery_state="active",
                severity="high",
                title="Task chronically deferred (provider outage)",
                summary=(
                    f"Task {task.task_id} ({task.task_type or 'unknown'}) has been "
                    f"deferred {task.deferral_count} times by the LLM-backbone-down "
                    f"guard without executing. It is still deferring (not failed); the "
                    f"backbone outage is abnormally long or this task is abandoned."
                ),
                source_type="celery_task",
                source_id=str(task.task_id),
                evidence={
                    "task_id": task.task_id,
                    "task_type": task.task_type,
                    "function_name": task.function_name,
                    "deferral_count": task.deferral_count,
                    "ecosystem_id": task.ecosystem_id,
                },
                created_by="task_recovery",
            ),
        )
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "[TASK_RECOVERY] chronic-deferral escalation failed for %s: %s",
            task.task_id, e,
        )
        return False


# =============================================================================
# Deterministic Recovery Functions
# =============================================================================

def complete_redundant_rag_task_if_done(db: Session, task: Task, now: datetime) -> Optional[Dict[str, Any]]:
    """Mark stuck RAG work complete when the target content is already vectorized."""
    if task.function_name != "rag_document_processing":
        return None
    input_data = task.input_data if isinstance(task.input_data, dict) else {}
    content_id = input_data.get("content_id")
    if not content_id:
        return None
    content = db.query(Content).filter(Content.id == int(content_id)).first()
    if not content:
        return None
    if content.vector_processing_status != "completed" or not content.vector_document_id:
        return None

    previous_status = task.status
    task.status = "completed"
    task.error = None
    task.last_error = "Recovered: target content is already vectorized"
    task.result = json.dumps(
        {
            "success": True,
            "already_processed": True,
            "content_id": int(content_id),
            "recovered_at": now.isoformat(),
        }
    )
    task.updated_at = now
    db.commit()
    return {
        "task_id": task.task_id,
        "task_type": task.task_type,
        "previous_status": previous_status,
        "action": "completed_already_processed",
        "success": True,
        "content_id": int(content_id),
    }


def reconcile_autonomy_backlogs(db: Session, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Recover stale autonomy queues that are not represented as regular Task rows."""
    now = now or datetime.now(timezone.utc)
    result: Dict[str, Any] = {
        "social_events_requeued": 0,
        "social_events_failed": 0,
        "memory_trackers_requeued": 0,
        "ontology_logs_failed": 0,
        "duplicate_tasks_completed": 0,
    }

    social_cutoff = now - timedelta(seconds=SOCIAL_EVENT_STALE_SECONDS)
    stale_processing_events = (
        db.query(SocialRoomEvent)
        .filter(SocialRoomEvent.status == "processing")
        .filter(SocialRoomEvent.created_at < social_cutoff)
        .limit(MAX_TASKS_PER_RUN)
        .all()
    )
    for event in stale_processing_events:
        event.status = "pending"
        payload = dict(event.processing_result or {})
        payload["recovered_from"] = "stale_processing"
        payload["recovered_at"] = now.isoformat()
        event.processing_result = payload
        result["social_events_requeued"] += 1

    missing_conversation_events = (
        db.query(SocialRoomEvent)
        .outerjoin(Conversation, Conversation.id == SocialRoomEvent.conversation_id)
        .filter(SocialRoomEvent.status.in_(["pending", "processing"]))
        .filter(Conversation.id.is_(None))
        .limit(MAX_TASKS_PER_RUN)
        .all()
    )
    for event in missing_conversation_events:
        event.status = "failed"
        event.processing_result = {
            "error": "Missing conversation for social room event",
            "failed_by_recovery_at": now.isoformat(),
        }
        result["social_events_failed"] += 1

    memory_cutoff = now - timedelta(seconds=MEMORY_EXTRACTION_STALE_SECONDS)
    stale_memory_trackers = (
        db.query(MemoryExtractionTracking)
        .filter(MemoryExtractionTracking.extraction_status == "extracting")
        .filter(
            (MemoryExtractionTracking.updated_at == None)  # noqa: E711
            | (MemoryExtractionTracking.updated_at < memory_cutoff)
        )
        .limit(MAX_TASKS_PER_RUN)
        .all()
    )
    for tracking in stale_memory_trackers:
        tracking.extraction_status = "pending"
        tracking.last_error = "Recovered: stale extracting state reset to pending"
        tracking.updated_at = now
        result["memory_trackers_requeued"] += 1

    ontology_cutoff = now - timedelta(seconds=ONTOLOGY_EXTRACTION_STALE_SECONDS)
    stale_ontology_logs = (
        db.query(OntologyExtractionLog)
        .filter(OntologyExtractionLog.status == "running")
        .filter(OntologyExtractionLog.started_at < ontology_cutoff)
        .limit(MAX_TASKS_PER_RUN)
        .all()
    )
    for log in stale_ontology_logs:
        log.status = "failed"
        log.error_message = "Recovered: ontology extraction exceeded recovery timeout"
        log.completed_at = now
        result["ontology_logs_failed"] += 1

    active_subject_tasks = (
        db.query(Task)
        .filter(Task.status.in_(["scheduled", "pending", "queued"]))
        .filter(Task.function_name.in_(["rag_document_processing", "conversation_analysis"]))
        .order_by(Task.created_at.asc())
        .limit(MAX_TASKS_PER_RUN * 4)
        .all()
    )
    seen_keys: set[tuple[Any, ...]] = set()
    for task in active_subject_tasks:
        input_data = task.input_data if isinstance(task.input_data, dict) else {}
        if task.function_name == "rag_document_processing":
            key = (task.function_name, input_data.get("content_id"))
        else:
            key = (task.function_name, input_data.get("subject_type"), str(input_data.get("subject_id")))
        if not all(key):
            continue
        if key not in seen_keys:
            seen_keys.add(key)
            continue
        previous_status = task.status
        task.status = "completed"
        task.error = None
        task.last_error = "Recovered: duplicate active task completed in favor of oldest active task"
        task.result = json.dumps(
            {
                "success": True,
                "duplicate_reconciled": True,
                "previous_status": previous_status,
                "recovered_at": now.isoformat(),
            }
        )
        task.updated_at = now
        result["duplicate_tasks_completed"] += 1

    if any(result.values()):
        db.commit()

    return result

def get_task_timeout(task: Task) -> int:
    """
    Get the appropriate timeout for a task based on its type and configuration.

    Priority:
    1. Task's explicit execution_timeout
    2. Task type-specific default
    3. Global default
    """
    # Use explicit timeout if set
    if task.execution_timeout:
        return task.execution_timeout

    # Type-specific defaults
    task_action = task.action_type or ""
    task_type = task.task_type or ""

    if task_action == "job_scheduled_work":
        return JOB_SCHEDULED_WORK_TIMEOUT
    elif task_action in ("chat", "conversation", "agent_outreach"):
        return CONVERSATION_TASK_TIMEOUT
    elif task_type == "workflow" or task_action == "workflow_execution":
        return WORKFLOW_TASK_TIMEOUT

    return DEFAULT_TASK_TIMEOUT


def find_stuck_tasks(db: Session, max_tasks: int = MAX_TASKS_PER_RUN) -> List[Task]:
    """
    Find tasks that are stuck in 'running' state beyond their timeout.

    Returns tasks ordered by how long they've been stuck (oldest first).

    Note: Excludes system recovery/analysis tasks to prevent recovery loops.
    """
    now = datetime.now(timezone.utc)
    stuck_tasks = []

    # Exclude system tasks that handle their own recovery
    system_action_types = ['task_recovery', 'stuck_task_analysis', 'system_monitoring']

    # Find all running tasks (excluding system recovery tasks)
    running_tasks = (
        db.query(Task)
        .filter(
            Task.status == "running",
            Task.action_type.notin_(system_action_types)
        )
        .order_by(Task.updated_at.asc())
        .limit(max_tasks * 2)  # Get more than needed to filter
        .all()
    )

    for task in running_tasks:
        timeout = get_task_timeout(task)

        # Use last_run if available (when task started executing), otherwise updated_at
        # Task model has: last_run, created_at, updated_at (no started_at)
        check_time = task.last_run or task.updated_at or task.created_at
        if not check_time:
            continue

        # Ensure timezone-aware comparison
        if check_time.tzinfo is None:
            check_time = check_time.replace(tzinfo=timezone.utc)

        elapsed = (now - check_time).total_seconds()

        if elapsed > timeout:
            stuck_tasks.append(task)

        if len(stuck_tasks) >= max_tasks:
            break

    return stuck_tasks


def find_stuck_scheduled_tasks(
    db: Session,
    max_tasks: int = MAX_TASKS_PER_RUN,
    threshold_seconds: int = SCHEDULED_TASK_STUCK_THRESHOLD
) -> List[Task]:
    """
    Find tasks stuck in 'scheduled' or 'queued' status past their due time.

    These are tasks that should have been picked up by workers but weren't,
    possibly due to:
    - Worker capacity exhaustion
    - Database transaction errors
    - Celery queue issues
    - Silent dispatch failure (apply_async returned but the task never
      reached a worker; common cause of "phantom queued" rows)

    Returns tasks ordered by how long they've been overdue (oldest first).

    Note: Excludes system recovery/analysis tasks to prevent recovery loops.

    Detection criteria — a task is stuck if EITHER:
      (a) `scheduled_for` is set and was due before the cutoff, OR
      (b) `status='queued'` and `updated_at` is older than the cutoff.

    Case (b) catches the phantom-queued pattern: tasks with NULL
    `scheduled_for` (e.g. recurring `comms_strategy_lane` workflows
    that only set `next_run`) that got marked `queued` by the scheduler
    but never picked up by a worker — a worker would have transitioned
    them to `running` within seconds, so a multi-minute-old `queued`
    row with no progress is invisible-to-old-recovery dead weight.
    """
    from sqlalchemy import and_, func, or_

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=threshold_seconds)

    # Exclude system tasks that handle their own recovery
    system_action_types = ['task_recovery', 'stuck_task_analysis', 'system_monitoring']

    stuck_tasks = (
        db.query(Task)
        .filter(
            Task.status.in_(["scheduled", "queued"]),
            or_(
                # Standard case: scheduled_for is set and past due.
                and_(Task.scheduled_for.isnot(None), Task.scheduled_for < cutoff),
                # Phantom-queued case: status='queued' for too long with no
                # worker transition. updated_at gets bumped when status flips
                # to 'queued', so an old updated_at means no worker ever ran it.
                and_(Task.status == "queued", Task.updated_at < cutoff),
            ),
            Task.action_type.notin_(system_action_types),
        )
        .order_by(
            # Order by whichever timestamp is available (NULL-safe).
            func.coalesce(Task.scheduled_for, Task.updated_at).asc()
        )
        .limit(max_tasks)
        .all()
    )

    return stuck_tasks


def find_stuck_pending_tasks(
    db: Session,
    max_tasks: int = MAX_TASKS_PER_RUN,
    threshold_seconds: int = PENDING_TASK_STUCK_THRESHOLD,
) -> List[Task]:
    """
    Find tasks stuck in 'pending' state beyond threshold.

    These tasks were enqueued but never transitioned to running/completed.
    """
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=threshold_seconds)

    # Exclude system tasks that handle their own recovery to avoid loops.
    system_action_types = ['task_recovery', 'stuck_task_analysis', 'system_monitoring']

    candidates = (
        db.query(Task)
        .filter(
            Task.status == "pending",
            Task.action_type.notin_(system_action_types),
        )
        .order_by(Task.created_at.asc())
        .limit(max_tasks * 2)
        .all()
    )

    stuck: List[Task] = []
    for task in candidates:
        created_at = task.created_at
        if not created_at:
            continue
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        if created_at < cutoff:
            stuck.append(task)
        if len(stuck) >= max_tasks:
            break

    return stuck


def reset_stuck_pending_task(
    db: Session,
    task: Task,
    reason: str = "pending_not_picked_up",
) -> Dict[str, Any]:
    """
    Recover a task stuck in pending state.

    Strategy:
    - Retry if retry budget remains (move to scheduled with short delay)
    - Otherwise fail the task
    """
    result = {
        "task_id": task.task_id,
        "task_type": task.task_type,
        "previous_status": task.status,
        "action": None,
        "success": False,
        "reason": reason,
    }

    try:
        now = datetime.now(timezone.utc)
        redundant_result = complete_redundant_rag_task_if_done(db, task, now)
        if redundant_result:
            return {**result, **redundant_result, "reason": reason}

        created_at = task.created_at
        if created_at:
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            elapsed_seconds = (now - created_at).total_seconds()
            result["pending_seconds"] = int(elapsed_seconds)
            result["pending_human"] = f"{int(elapsed_seconds // 3600)}h {int((elapsed_seconds % 3600) // 60)}m"

        if task.retry_count is None:
            task.retry_count = 0
        task.retry_count += 1

        max_retries = task.max_retries or MAX_RECOVERY_RETRIES
        if task.retry_count <= max_retries:
            task.status = "scheduled"
            task.scheduled_for = now + timedelta(minutes=5)
            task.error = None
            task.last_error = f"Retry {task.retry_count}/{max_retries}: recovered from pending queue stall"
            task.updated_at = now
            result["action"] = "retry_scheduled"
            result["next_run"] = task.scheduled_for.isoformat()
        else:
            task.status = "failed"
            task.error = f"Exceeded max retries ({max_retries}) while stuck in pending queue"
            task.last_error = task.error
            task.updated_at = now
            result["action"] = "failed"

        db.commit()
        result["success"] = True
    except Exception as e:
        db.rollback()
        result["error"] = str(e)
        logger.error(f"[TASK_RECOVERY] Failed to reset pending task {task.task_id}: {e}")

    return result


def reset_stuck_scheduled_task(
    db: Session,
    task: Task,
    reason: str = "never_picked_up"
) -> Dict[str, Any]:
    """
    Reset a stuck scheduled task for retry or mark as failed.

    For recurring tasks: Reschedule to next occurrence
    For one-time tasks: Mark as failed after max retries
    """
    result = {
        "task_id": task.task_id,
        "task_type": task.task_type,
        "previous_status": task.status,
        "action": None,
        "success": False,
        "reason": reason,
    }

    try:
        now = datetime.now(timezone.utc)
        redundant_result = complete_redundant_rag_task_if_done(db, task, now)
        if redundant_result:
            return {**result, **redundant_result, "reason": reason}

        # Defer RAG recovery churn when embeddings are misconfigured — retrying
        # stuck queue rows does not fix a cloud embed route without API keys.
        if task.function_name == "rag_document_processing":
            try:
                from modules.launch.convergence_policy import diagnose_vectorization_blocker

                block = diagnose_vectorization_blocker(
                    db, ecosystem_id=int(task.ecosystem_id) if task.ecosystem_id else None
                )
                if block.get("blocked"):
                    defer_until = now + timedelta(minutes=30)
                    task.deferral_count = (task.deferral_count or 0) + 1
                    task.status = "scheduled"
                    task.scheduled_for = defer_until
                    task.next_run = defer_until
                    task.error = None
                    reason_text = str(block.get("reason") or "vectorization blocked")[:200]
                    task.last_error = (
                        f"activity_blocked: deferred x{task.deferral_count} "
                        f"(vectorization blocked: {reason_text}); no retry consumed"
                    )
                    task.updated_at = now
                    db.commit()
                    result["action"] = "deferred_vectorization_blocked"
                    result["next_run"] = defer_until.isoformat()
                    result["success"] = True
                    logger.info(
                        "[TASK_RECOVERY] Deferred stuck RAG task %s — vectorization blocked",
                        task.task_id,
                    )
                    return result
            except Exception:
                pass

        # Calculate how long it was stuck
        if task.scheduled_for:
            scheduled_for = task.scheduled_for
            if scheduled_for.tzinfo is None:
                scheduled_for = scheduled_for.replace(tzinfo=timezone.utc)
            elapsed_seconds = (now - scheduled_for).total_seconds()
            result["overdue_seconds"] = int(elapsed_seconds)
            result["overdue_human"] = f"{int(elapsed_seconds // 3600)}h {int((elapsed_seconds % 3600) // 60)}m"

        # Provider-outage deferral. If the shared LLM backbone is account-down,
        # this task is stuck because NOTHING can dispatch — not because the task
        # failed. Consuming a retry here (and ultimately marking it failed) is
        # why outage-blocked autonomous work — social engagement, content, PM,
        # memory extraction — died permanently after every credit outage instead
        # of resuming. 314 of 319 task failures this iteration were exactly this.
        # Defer WITHOUT consuming a retry; the next sweep re-checks and it
        # dispatches for real once the circuit closes. Mirrors the autonomy /
        # check-in managers, which already pause on activity_blocked.
        try:
            from modules.tasks._llm_gate import llm_backbone_blocked
            _backbone_blocked, _backbone_reason = llm_backbone_blocked(db=db)
        except Exception:
            _backbone_blocked, _backbone_reason = False, ""
        if _backbone_blocked:
            defer_until = now + timedelta(minutes=30)
            # LF-3: count consecutive outage deferrals so a task blocked across
            # many cycles can be escalated (it is effectively abandoned) WITHOUT
            # being marked failed. Reset to 0 when the task next runs
            # (_reset_failure_tracking).
            task.deferral_count = (task.deferral_count or 0) + 1
            task.status = "scheduled"
            task.scheduled_for = defer_until
            task.next_run = defer_until
            task.error = None
            task.last_error = (
                f"activity_blocked: deferred x{task.deferral_count} (LLM backbone down: "
                f"{(_backbone_reason or '')[:80]}); not a task failure, no retry consumed"
            )
            task.updated_at = now
            result["action"] = "deferred_backbone_down"
            result["deferral_count"] = task.deferral_count
            result["next_run"] = defer_until.isoformat()
            result["success"] = True

            # Escalate ONCE, on the crossing — the task keeps deferring so it
            # resumes when the backbone recovers; this only raises an operator
            # review signal so chronically-abandoned work is visible instead of
            # silently piling up. 0 disables.
            chronic = _chronic_deferral_count()
            escalated = bool(chronic) and task.deferral_count == chronic
            if escalated:
                escalated = _escalate_chronic_deferral(db, task)
                result["escalated"] = escalated

            db.commit()
            logger.info(
                "[TASK_RECOVERY] Deferred stuck task %s (x%d) — LLM backbone down; "
                "will retry after recovery (no retry consumed)%s",
                task.task_id, task.deferral_count,
                " [ESCALATED: chronic]" if escalated else "",
            )
            return result

        # Increment retry count
        if task.retry_count is None:
            task.retry_count = 0
        task.retry_count += 1

        # Determine action based on task type and retry count
        max_retries = task.max_retries or MAX_RECOVERY_RETRIES

        if task.schedule and task.retry_count <= max_retries:
            # Recurring task - reschedule to next occurrence.
            # Use the module-level `_compute_next_run_for_task` helper rather
            # than `UnifiedTaskScheduler._compute_next_run` because the helper
            # catches croniter parse errors and returns None gracefully.
            # Some recurring tasks carry non-cron schedule markers (e.g. the
            # comms_strategy_lane workflows where `schedule="comms_strategy"`
            # is a category tag, not a cron expression). The brittle path
            # raised CroniterBadCronError here and dropped the whole batch
            # mid-recovery; the resilient helper returns None and we fall
            # through to the "mark failed" branch below.
            from modules.tasks.scheduled_tasks import _compute_next_run_for_task

            next_run = _compute_next_run_for_task(task.schedule, now, now)

            if next_run:
                task.scheduled_for = next_run
                task.next_run = next_run
                task.status = "scheduled"
                task.error = None
                task.last_error = f"Rescheduled: stuck in queue for {result.get('overdue_human', 'unknown')}"
                task.updated_at = now
                result["action"] = "rescheduled"
                result["next_run"] = next_run.isoformat()
                logger.info(
                    f"[TASK_RECOVERY] Rescheduled stuck task {task.task_id} to {next_run}"
                )
            else:
                # Can't compute next run - mark as failed.
                # Tag as activity_blocked so the threshold monitor's
                # `_is_graceful_task_block` excludes this from the
                # ecosystem's task_failure_rate. These aren't real
                # execution failures (the task never ran) — they're
                # housekeeping for unparseable schedule data, and
                # counting them was tripping the degradation threshold.
                task.status = "failed"
                task.error = "activity_blocked: stuck in queue, schedule unparseable, cannot reschedule"
                task.last_error = task.error
                task.updated_at = now
                result["action"] = "failed"
                logger.warning(
                    f"[TASK_RECOVERY] Failed stuck task {task.task_id} - could not compute next run"
                )
        elif task.retry_count <= max_retries:
            # One-time task with retries left - retry immediately
            task.status = "scheduled"
            task.scheduled_for = now + timedelta(minutes=5)  # Retry in 5 minutes
            task.error = None
            task.last_error = f"Retry {task.retry_count}/{max_retries}: stuck in queue"
            task.updated_at = now
            result["action"] = "retry_scheduled"
            result["next_run"] = task.scheduled_for.isoformat()
            logger.info(
                f"[TASK_RECOVERY] Scheduled retry for stuck task {task.task_id} "
                f"(attempt {task.retry_count}/{max_retries})"
            )
        else:
            # No more retries - mark as failed.
            # Same rationale as the unparseable-schedule branch: the
            # task never had a real execution attempt, just got stuck
            # in the dispatch pipeline. Don't pollute the failure-rate
            # signal with these.
            task.status = "failed"
            task.error = (
                f"activity_blocked: exceeded max retries ({max_retries}) "
                "while stuck in queue, never dispatched"
            )
            task.last_error = task.error
            task.updated_at = now
            result["action"] = "failed"
            logger.warning(
                f"[TASK_RECOVERY] Failed stuck task {task.task_id} - exceeded max retries"
            )

        db.commit()
        result["success"] = True

    except Exception as e:
        db.rollback()
        result["error"] = str(e)
        result["success"] = False
        logger.error(f"[TASK_RECOVERY] Failed to reset stuck task {task.task_id}: {e}")

    return result


def cancel_stuck_task(db: Session, task: Task, reason: str = "timeout") -> Dict[str, Any]:
    """
    Cancel a stuck task and log the action.

    Returns result dict with action taken and any errors.
    """
    result = {
        "task_id": task.task_id,
        "action": "cancelled",
        "previous_status": task.status,
        "reason": reason,
        "success": False,
    }

    try:
        # Calculate how long it was stuck
        # Task model has: last_run, created_at, updated_at (no started_at/completed_at)
        check_time = task.last_run or task.updated_at or task.created_at
        if check_time:
            if check_time.tzinfo is None:
                check_time = check_time.replace(tzinfo=timezone.utc)
            elapsed_seconds = (datetime.now(timezone.utc) - check_time).total_seconds()
            result["stuck_duration_seconds"] = int(elapsed_seconds)
            result["stuck_duration_human"] = f"{int(elapsed_seconds // 3600)}h {int((elapsed_seconds % 3600) // 60)}m"

        # Update task status
        task.status = "failed"
        task.error = f"Cancelled by recovery system: {reason}"
        task.last_error = task.error
        task.updated_at = datetime.now(timezone.utc)
        # No completed_at field - use last_run to track completion time
        task.last_run = datetime.now(timezone.utc)

        # Increment retry count for tracking
        if task.retry_count is None:
            task.retry_count = 0
        task.retry_count += 1

        db.commit()

        result["success"] = True
        logger.info(
            f"[TASK_RECOVERY] Cancelled stuck task {task.task_id} "
            f"(action={task.action_type}, stuck for {result.get('stuck_duration_human', 'unknown')})"
        )

    except Exception as e:
        db.rollback()
        result["error"] = str(e)
        logger.error(f"[TASK_RECOVERY] Failed to cancel task {task.task_id}: {e}")

    return result


def analyze_stuck_patterns(db: Session, stuck_tasks: List[Task]) -> Dict[str, Any]:
    """
    Analyze patterns in stuck tasks to identify systemic issues.

    Returns analysis dict with patterns, affected agents, and recommendations.
    """
    analysis = {
        "total_stuck": len(stuck_tasks),
        "patterns": {},
        "affected_agents": {},
        "affected_providers": {},
        "recommendations": [],
    }

    for task in stuck_tasks:
        # Count by task action
        action = task.action_type or "unknown"
        analysis["patterns"][action] = analysis["patterns"].get(action, 0) + 1

        # Count by target agent
        if task.target_agent_id:
            agent = db.query(Agent).filter(Agent.id == task.target_agent_id).first()
            if agent:
                key = f"{agent.slug} ({agent.id})"
                if key not in analysis["affected_agents"]:
                    analysis["affected_agents"][key] = {
                        "count": 0,
                        "agent_id": agent.id,
                        "agent_slug": agent.slug,
                        "provider": agent.provider,
                        "model": agent.model,
                        "enabled": agent.enabled,
                    }
                analysis["affected_agents"][key]["count"] += 1

                # Track provider
                provider = agent.provider or "unknown"
                analysis["affected_providers"][provider] = (
                    analysis["affected_providers"].get(provider, 0) + 1
                )

    # Generate recommendations
    if analysis["patterns"]:
        most_common_action = max(analysis["patterns"], key=analysis["patterns"].get)
        if analysis["patterns"][most_common_action] > 2:
            analysis["recommendations"].append(
                f"Task type '{most_common_action}' has multiple stuck instances - investigate execution code"
            )

    if analysis["affected_providers"]:
        most_common_provider = max(analysis["affected_providers"], key=analysis["affected_providers"].get)
        if analysis["affected_providers"][most_common_provider] > 2:
            analysis["recommendations"].append(
                f"Provider '{most_common_provider}' has multiple stuck tasks - check API status and rate limits"
            )

    return analysis


def generate_pattern_fingerprint(analysis: Dict[str, Any]) -> str:
    """
    Generate a fingerprint for a stuck task pattern.

    The fingerprint captures the essence of the pattern so we can detect
    when we're seeing the same issue repeatedly.

    Components:
    - Top 3 task types by frequency
    - Top 3 affected agents by frequency
    - Top 2 providers by frequency
    """
    import hashlib

    components = []

    # Get top task patterns
    patterns = analysis.get("patterns", {})
    top_patterns = sorted(patterns.items(), key=lambda x: x[1], reverse=True)[:3]
    components.extend([f"pattern:{p[0]}" for p in top_patterns])

    # Get top affected agents
    agents = analysis.get("affected_agents", {})
    top_agents = sorted(
        [(k, v.get("count", 0)) for k, v in agents.items()],
        key=lambda x: x[1],
        reverse=True
    )[:3]
    components.extend([f"agent:{a[0].split()[0]}" for a in top_agents])  # Just slug, not ID

    # Get top providers
    providers = analysis.get("affected_providers", {})
    top_providers = sorted(providers.items(), key=lambda x: x[1], reverse=True)[:2]
    components.extend([f"provider:{p[0]}" for p in top_providers])

    # Create stable fingerprint
    fingerprint_str = "|".join(sorted(components))
    return hashlib.sha256(fingerprint_str.encode()).hexdigest()[:12]


def should_trigger_agent_analysis(
    db: Session,
    stuck_count: int,
    analysis: Optional[Dict[str, Any]] = None
) -> Tuple[bool, Optional[str]]:
    """
    Determine if we should trigger Guard agent analysis based on:
    - Number of stuck tasks exceeds threshold
    - Haven't analyzed this SAME PATTERN recently (pattern-based deduplication)
    - General cooldown hasn't triggered

    Returns:
        Tuple of (should_trigger, reason_if_not)
    """
    if stuck_count < MIN_STUCK_TASKS_FOR_ANALYSIS:
        return False, f"Only {stuck_count} stuck tasks (threshold: {MIN_STUCK_TASKS_FOR_ANALYSIS})"

    # Generate fingerprint for current pattern
    current_fingerprint = None
    if analysis:
        current_fingerprint = generate_pattern_fingerprint(analysis)

    # Check for recent analysis with same pattern
    pattern_cooldown_time = datetime.now(timezone.utc) - timedelta(hours=SAME_PATTERN_COOLDOWN_HOURS)
    general_cooldown_time = datetime.now(timezone.utc) - timedelta(minutes=ANALYSIS_COOLDOWN_MINUTES)

    recent_analyses = (
        db.query(LogEntry)
        .filter(
            LogEntry.category == "task_recovery_analysis",
            LogEntry.timestamp > pattern_cooldown_time
        )
        .order_by(LogEntry.timestamp.desc())
        .limit(10)
        .all()
    )

    for log_entry in recent_analyses:
        context = log_entry.context or {}
        stored_fingerprint = context.get("pattern_fingerprint")

        # If this exact pattern was analyzed recently, skip
        if stored_fingerprint and current_fingerprint and stored_fingerprint == current_fingerprint:
            time_since = datetime.now(timezone.utc) - log_entry.timestamp.replace(tzinfo=timezone.utc)
            hours_since = time_since.total_seconds() / 3600
            return False, (
                f"Same pattern (fingerprint {current_fingerprint}) analyzed "
                f"{hours_since:.1f}h ago. Cooldown: {SAME_PATTERN_COOLDOWN_HOURS}h"
            )

        # General cooldown - any analysis within the cooldown window
        if log_entry.timestamp.replace(tzinfo=timezone.utc) > general_cooldown_time:
            # Different pattern but too soon - allow if pattern is different enough
            if stored_fingerprint and current_fingerprint and stored_fingerprint != current_fingerprint:
                # New pattern, allow analysis even within general cooldown
                logger.info(
                    f"[TASK_RECOVERY] New pattern detected ({current_fingerprint} vs {stored_fingerprint}), "
                    f"allowing analysis despite general cooldown"
                )
                continue
            else:
                minutes_since = (datetime.now(timezone.utc) - log_entry.timestamp.replace(tzinfo=timezone.utc)).total_seconds() / 60
                return False, f"Recent analysis {minutes_since:.0f}min ago. Cooldown: {ANALYSIS_COOLDOWN_MINUTES}min"

    return True, None


def create_guard_analysis_task(db: Session, analysis: Dict[str, Any]) -> Optional[Task]:
    """
    Create a task for Guard agent to analyze stuck task patterns.

    This is the "agent-as-code" approach - using an AI agent to diagnose
    issues that deterministic checks can't fully understand.
    """
    from modules.models import Agent, Ecosystem
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.services.entity_management.agent_service import AgentService

    # Resolve the Guard agent (admin system diagnostic), falling back to the
    # admin ecosystem's primary agent on single-agent / solo installs.
    guard = AgentService(db, ecosystem_id=ADMIN_ECOSYSTEM_ID).resolve_role_agent("guard")
    if not guard:
        logger.warning("[TASK_RECOVERY] Guard agent not found, skipping agent analysis")
        return None

    # Find admin ecosystem
    admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    if not admin_eco:
        return None

    # Build analysis prompt
    prompt_parts = [
        "SYSTEM DIAGNOSTIC REQUEST: Analyze stuck task patterns",
        "",
        f"Total stuck tasks: {analysis['total_stuck']}",
        "",
        "Task type distribution:",
    ]
    for action, count in analysis.get("patterns", {}).items():
        prompt_parts.append(f"  - {action}: {count}")

    prompt_parts.append("")
    prompt_parts.append("Affected agents:")
    for agent_key, info in analysis.get("affected_agents", {}).items():
        prompt_parts.append(
            f"  - {agent_key}: {info['count']} stuck tasks "
            f"(provider={info.get('provider')}, model={info.get('model')}, enabled={info.get('enabled')})"
        )

    prompt_parts.append("")
    prompt_parts.append("Provider distribution:")
    for provider, count in analysis.get("affected_providers", {}).items():
        prompt_parts.append(f"  - {provider}: {count}")

    prompt_parts.extend([
        "",
        "Please analyze these patterns and provide:",
        "1. Root cause assessment",
        "2. Whether specific agents should be disabled",
        "3. Recommended immediate actions",
        "4. Long-term fixes to prevent recurrence",
    ])

    # Create the analysis task
    # Task model required fields: task_id, created_by, provider, action_type, description
    #
    # ``function_name`` is REQUIRED by the scheduler dispatcher
    # (``modules/scheduler/__init__.py::_execute_task``). Without it
    # the task fails with "Unrecognized function_name: 'None'" before
    # any work happens — observed twice during the 2026-06-01 seed
    # (tasks 895 and 897). Use ``execute_agent_task``: Guard reads
    # the prompt from ``input_data['prompt']`` and analyzes via LLM,
    # which matches the universal agent-task executor's contract.
    # This bug-class has hit at least three times historically
    # (bootstrap task, check-in task, this one); when adding new
    # Task() callsites with status='scheduled', always set
    # ``function_name`` explicitly.
    from modules.services.task_service import TaskService, DedupeStrategy

    # Idempotent creation via the centralized dedup spine: at most ONE pending
    # self-healing diagnostic at a time (FUNCTION_SINGLETON = task_type +
    # function_name + task_category + ecosystem, among non-terminal statuses).
    # This is the STRUCTURAL fix for the stuck_task_analysis pile-up — the old
    # path used a random task_id + db.add() with only a racy log-based cooldown,
    # so 200+ identical rows accumulated when exactly one was intended. The
    # LogEntry fingerprint below remains a secondary pattern-level signal.
    create_result = TaskService(db).create_task(
        task_type="system_diagnostic",
        ecosystem_id=admin_eco.id,
        created_by="system",
        description="Analyze stuck task patterns and provide diagnostic insights",
        dedupe_strategy=DedupeStrategy.FUNCTION_SINGLETON,
        provider="internal",
        action_type="stuck_task_analysis",
        task_category="self_healing",
        priority="high",
        target_agent_id=guard.id,
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": guard.id,
            "target_agent_name": guard.name,
            "task_type": "system_diagnostic",
        },
        input_data={
            "prompt": "\n".join(prompt_parts),
            "analysis_data": analysis,
            "triggered_at": datetime.now(timezone.utc).isoformat(),
        },
        scheduled_for=datetime.now(timezone.utc),
        execution_timeout=300,  # 5 minutes
        max_retries=1,
    )

    if not create_result.created:
        logger.info(
            "[TASK_RECOVERY] stuck_task_analysis already pending — skipping duplicate (%s)",
            create_result.skip_reason,
        )
        return create_result.task  # the existing pending task (or None)

    task = create_result.task
    logger.info(f"[TASK_RECOVERY] Created Guard analysis task: {task.task_id}")

    # Generate fingerprint for deduplication
    pattern_fingerprint = generate_pattern_fingerprint(analysis)

    # Log that we did analysis (with fingerprint for deduplication)
    # LogEntry fields: log_id, level (int), message, logger, category, context
    log_entry = LogEntry(
        log_id=str(uuid.uuid4()),
        timestamp=datetime.now(timezone.utc),
        ecosystem_id=admin_eco.id,
        log_scope="ecosystem",
        tenant_isolated=True,
        level=20,  # INFO
        logger="modules.tasks.task_recovery",
        category="task_recovery_analysis",
        message=f"Triggered Guard agent analysis for {analysis['total_stuck']} stuck tasks (pattern: {pattern_fingerprint})",
        has_details=True,
        context={
            "task_id": task.task_id,
            "pattern_fingerprint": pattern_fingerprint,
            "analysis": analysis,
        },
    )
    db.add(log_entry)
    db.commit()

    return task


def _maybe_trigger_guard_analysis(
    db: Session, total_stuck: int, analysis: Dict[str, Any]
) -> Dict[str, Any]:
    """Decide whether to spawn the Guard self-healing analysis task.

    Two gates, in order:

    1. **Backbone health (loop-break).** While the shared LLM backbone is down,
       the tasks are "stuck" BECAUSE inference is unavailable — not a real
       anomaly to diagnose — and Guard itself needs the LLM to run. Spawning
       analysis then just piles up un-runnable tasks (the exact feedback cycle
       that produced 200+ duplicate ``stuck_task_analysis`` rows). Skip until
       the backbone recovers; deterministic recovery still runs.
    2. **Pattern cooldown.** The existing ``should_trigger_agent_analysis`` rate
       gate. Creation itself is also idempotent (FUNCTION_SINGLETON dedup in
       ``create_guard_analysis_task``).

    Returns ``{triggered, skipped_reason, task_id}`` for the caller to merge.
    """
    from modules.tasks._llm_gate import llm_backbone_blocked

    backbone_down, backbone_reason = llm_backbone_blocked(db)
    if backbone_down:
        logger.info(
            "[TASK_RECOVERY] Skipping Guard analysis — LLM backbone down (%s); "
            "deterministic recovery still ran",
            backbone_reason,
        )
        return {"triggered": False, "skipped_reason": "llm_backbone_down", "task_id": None}

    should_analyze, skip_reason = should_trigger_agent_analysis(db, total_stuck, analysis)
    if not should_analyze:
        return {"triggered": False, "skipped_reason": skip_reason, "task_id": None}

    guard_task = create_guard_analysis_task(db, analysis)
    if guard_task:
        return {"triggered": True, "skipped_reason": None, "task_id": guard_task.task_id}
    return {"triggered": False, "skipped_reason": "guard_unavailable", "task_id": None}


def log_recovery_action(
    db: Session,
    action: str,
    results: List[Dict[str, Any]],
    analysis: Optional[Dict[str, Any]] = None
) -> None:
    """Log recovery actions for audit trail."""
    from modules.models import Ecosystem

    admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    if not admin_eco:
        return

    successful = sum(1 for r in results if r.get("success"))
    failed = len(results) - successful

    # LogEntry fields: log_id, level (int), message, logger, category, context
    log_entry = LogEntry(
        log_id=str(uuid.uuid4()),
        timestamp=datetime.now(timezone.utc),
        ecosystem_id=admin_eco.id,
        log_scope="ecosystem",
        tenant_isolated=True,
        level=20 if failed == 0 else 30,  # 20=INFO, 30=WARNING
        logger="modules.tasks.task_recovery",
        category="task_recovery",
        message=f"Task recovery {action}: {successful} succeeded, {failed} failed",
        has_details=True,
        context={
            "action": action,
            "results": results[:20],  # Limit stored results
            "analysis": analysis,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )
    db.add(log_entry)
    db.commit()


# Action types excluded from automatic failed-task recovery to avoid loops.
SYSTEM_RECOVERY_ACTION_TYPES = ("task_recovery", "stuck_task_analysis", "system_monitoring")


def find_retriable_failed_tasks(db: Session, max_tasks: int = 25) -> List[Task]:
    """Find terminal failed tasks that still have retry budget remaining."""
    return (
        db.query(Task)
        .filter(
            Task.status == "failed",
            Task.retry_count < Task.max_retries,
            Task.circuit_breaker_status != "open",
            Task.action_type.notin_(SYSTEM_RECOVERY_ACTION_TYPES),
        )
        .order_by(Task.id.asc())
        .limit(max_tasks)
        .all()
    )


def should_skip_retriable_failed_recovery(db: Session, task: Task) -> Optional[str]:
    """Return a skip reason when a failed task should not be auto-requeued."""
    from modules.services.behavioral_interview_service import skip_failed_interview_recovery

    interview_skip = skip_failed_interview_recovery(db, task)
    if interview_skip:
        return interview_skip
    return None


def prepare_retriable_failed_task_retry(db: Session, task: Task) -> int:
    """Apply type-specific prep and return retry delay seconds."""
    from modules.services.behavioral_interview_service import prepare_failed_interview_recovery_retry

    prepare_failed_interview_recovery_retry(task)

    tool_results = task.tool_results if isinstance(task.tool_results, dict) else {}
    conversation_id = tool_results.get("conversation_id")
    if conversation_id and task.function_name == "execute_agent_task":
        conversation = (
            db.query(Conversation)
            .filter(Conversation.id == conversation_id)
            .first()
        )
        if conversation is not None:
            conversation.langgraph_thread_id = str(uuid.uuid4())

    try:
        task_delay = int(task.retry_delay or 0)
    except (TypeError, ValueError):
        task_delay = 0
    return max(30, task_delay or 300)


def requeue_retriable_failed_task(
    db: Session,
    task: Task,
    *,
    now: Optional[datetime] = None,
    reason: str = "failed_recovery",
) -> Dict[str, Any]:
    """Reset a retriable failed task to scheduled with backoff."""
    result: Dict[str, Any] = {
        "task_id": task.task_id,
        "task_type": task.task_type,
        "previous_status": task.status,
        "action": None,
        "success": False,
        "reason": reason,
    }

    now = now or datetime.now(timezone.utc)

    try:
        skip_reason = should_skip_retriable_failed_recovery(db, task)
        if skip_reason:
            result["action"] = "skipped"
            result["skip_reason"] = skip_reason
            result["success"] = True
            return result

        delay_seconds = prepare_retriable_failed_task_retry(db, task)
        task.status = "scheduled"
        task.scheduled_for = now + timedelta(seconds=delay_seconds)
        task.next_run = task.scheduled_for
        task.error = task.last_error
        task.updated_at = now
        result["action"] = "rescheduled"
        result["next_run"] = task.scheduled_for.isoformat()
        result["success"] = True
        return result
    except Exception as exc:
        result["error"] = str(exc)
        logger.warning(
            "[TASK_RECOVERY] Failed to requeue retriable failed task %s: %s",
            task.task_id,
            exc,
        )
        return result


def recover_retriable_failed_tasks_batch(
    db: Session,
    *,
    max_tasks: int = 25,
) -> Dict[str, Any]:
    """Sweep failed tasks with remaining retry budget back to scheduled."""
    from modules.tasks._llm_gate import skip_if_backbone_down

    backbone_gate = skip_if_backbone_down("recover_retriable_failed_tasks")
    if backbone_gate is not None:
        return {**backbone_gate, "recovered": 0, "skipped": 0, "errors": 0, "candidates": 0}

    now = datetime.now(timezone.utc)
    candidates = find_retriable_failed_tasks(db, max_tasks=max_tasks)
    recovered = 0
    skipped = 0
    errors = 0
    results: List[Dict[str, Any]] = []

    for task in candidates:
        task_result = requeue_retriable_failed_task(db, task, now=now)
        results.append(task_result)
        if not task_result.get("success"):
            errors += 1
        elif task_result.get("action") == "rescheduled":
            recovered += 1
        else:
            skipped += 1

    if recovered:
        db.commit()

    return {
        "success": True,
        "recovered": recovered,
        "skipped": skipped,
        "errors": errors,
        "candidates": len(candidates),
        "results": results[:10],
    }


# =============================================================================
# Celery Tasks
# =============================================================================

def _is_stale_oneshot(task: Any, cutoff: datetime) -> bool:
    """True when ``task`` is a one-shot (non-recurring) task whose effective due
    time (``scheduled_for`` else ``next_run`` else ``created_at``) is older than
    ``cutoff``.

    Pure decision behind the reaper: recurring tasks (which self-reschedule) and
    future-dated one-shots are never stale.
    """
    if getattr(task, "schedule", None) or getattr(task, "cron_expression", None):
        return False
    due = task.scheduled_for or task.next_run or task.created_at
    if due is None:
        return False
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    return due < cutoff


def reap_stale_oneshot_tasks(
    db: Session, *, now: Optional[datetime] = None, reap_hours: Optional[int] = None
) -> Dict[str, Any]:
    """Terminalize one-shot (non-recurring) tasks that have stayed un-runnable
    past the stale TTL, moving them to a terminal ``expired`` status.

    This is the structural age-bound on the scheduled-task backlog: regardless of
    which creator made a task, whether dedup caught it, or how long the LLM
    backbone was down, one-shot debris cannot accumulate forever. Recurring tasks
    (``schedule``/``cron_expression``) are EXEMPT — they self-reschedule. Only
    tasks whose effective due time (``scheduled_for`` else ``next_run`` else
    ``created_at``) is older than the cutoff are reaped, so legitimately
    future-dated one-shots are never touched. Bounded per run; only commits when
    it actually reaped something.
    """
    from sqlalchemy import or_, and_

    now = now or datetime.now(timezone.utc)
    tuning = _recovery_tuning()
    if reap_hours is None:
        reap_hours = int(tuning.get("stale_oneshot_reap_hours", STALE_ONESHOT_REAP_HOURS))
    if reap_hours <= 0:
        return {"reaped": 0, "disabled": True, "cutoff_hours": reap_hours, "by_action": {}}

    cutoff = now - timedelta(hours=reap_hours)
    max_per_run = int(tuning.get("stale_reap_max_per_run", STALE_REAP_MAX_PER_RUN))

    rows = (
        db.query(Task)
        .filter(
            Task.status.in_(STALE_REAP_STATUSES),
            # one-shot only — recurring tasks self-reschedule and are exempt
            Task.schedule.is_(None),
            Task.cron_expression.is_(None),
            # overdue beyond the cutoff (future-dated one-shots are not touched)
            or_(
                and_(Task.scheduled_for.isnot(None), Task.scheduled_for < cutoff),
                and_(
                    Task.scheduled_for.is_(None),
                    Task.next_run.isnot(None),
                    Task.next_run < cutoff,
                ),
                and_(
                    Task.scheduled_for.is_(None),
                    Task.next_run.is_(None),
                    Task.created_at < cutoff,
                ),
            ),
        )
        .order_by(Task.id.asc())
        .limit(max_per_run)
        .all()
    )

    by_action: Dict[str, int] = {}
    reaped = 0
    reason = (
        f"Reaped: one-shot task left un-runnable >{reap_hours}h past due "
        f"(stale-backlog hygiene)"
    )
    for t in rows:
        # Defensive re-check: the SQL filter and the pure predicate must agree
        # before a row is terminalized (guards against filter drift).
        if not _is_stale_oneshot(t, cutoff):
            continue
        t.status = "expired"
        t.last_error = reason
        t.error = reason
        t.updated_at = now
        by_action[t.action_type] = by_action.get(t.action_type, 0) + 1
        reaped += 1

    if reaped:
        db.commit()
        logger.info(
            "[TASK_REAPER] expired %s stale one-shot task(s) (cutoff=%sh) by_action=%s",
            reaped,
            reap_hours,
            by_action,
        )
    return {
        "reaped": reaped,
        "cutoff_hours": reap_hours,
        "by_action": by_action,
        "capped": len(rows) >= max_per_run,
    }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.task_recovery.reap_stale_tasks",
    max_retries=1,
    soft_time_limit=120,
    time_limit=150,
)
def reap_stale_tasks(self) -> Dict[str, Any]:
    """Beat entry: reap the stale one-shot task backlog. Runs independently of
    stuck-task recovery so the backlog stays bounded even when recovery is busy
    or backing off. See ``reap_stale_oneshot_tasks``."""
    return reap_stale_oneshot_tasks(self.db)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.task_recovery.recover_stuck_tasks",
    max_retries=2,
    default_retry_delay=300,
    soft_time_limit=300,
    time_limit=330,
)
def recover_stuck_tasks(self) -> Dict[str, Any]:
    """
    Main recovery task - runs periodically to find and recover stuck tasks.

    This combines deterministic cleanup with optional agent-as-code analysis:
    1. Find tasks stuck in 'running' state beyond their timeout (cancel)
    2. Find tasks stuck in 'scheduled'/'queued' state past due (reschedule/retry)
    3. Analyze patterns to identify systemic issues
    4. Optionally trigger Guard agent for deeper analysis
    """
    db = self.db
    result = {
        "success": True,
        "stuck_running": 0,
        "stuck_scheduled": 0,
        "stuck_pending": 0,
        "recovered": 0,
        "rescheduled": 0,
        "failed": 0,
        "analysis_triggered": False,
        "autonomy_backlog_reconciliation": {},
        "errors": [],
    }

    try:
        # Skip during seeding/warmup. Tasks rightly stuck because the provider
        # / MCP / checkpoint stack is still settling are NOT genuine failures —
        # marking them failed here is what created the long-lived
        # "stuck-in-queue" rows that kept flapping the admin task_failure_rate
        # threshold post-bootstrap. Recovery resumes the moment warmup ends.
        from modules.seeding_gate import (
            is_seeding_in_progress,
            is_in_warmup_period,
            get_warmup_remaining_seconds,
        )
        if is_seeding_in_progress():
            logger.debug("[TASK_RECOVERY] Seeding in progress - skipping stuck task recovery")
            result["skipped"] = True
            result["reason"] = "seeding_in_progress"
            return result
        if is_in_warmup_period():
            remaining = get_warmup_remaining_seconds()
            logger.debug(
                "[TASK_RECOVERY] Post-seed warmup active (%.0fs remaining) - skipping stuck task recovery",
                remaining or 0,
            )
            result["skipped"] = True
            result["reason"] = "warmup_period"
            result["warmup_remaining_seconds"] = remaining
            return result

        logger.info("[TASK_RECOVERY] Starting stuck task recovery run")

        autonomy_reconciliation = reconcile_autonomy_backlogs(db)
        result["autonomy_backlog_reconciliation"] = autonomy_reconciliation
        result["recovered"] += int(autonomy_reconciliation.get("social_events_requeued", 0) or 0)
        result["recovered"] += int(autonomy_reconciliation.get("memory_trackers_requeued", 0) or 0)
        result["recovered"] += int(autonomy_reconciliation.get("duplicate_tasks_completed", 0) or 0)
        result["failed"] += int(autonomy_reconciliation.get("social_events_failed", 0) or 0)
        result["failed"] += int(autonomy_reconciliation.get("ontology_logs_failed", 0) or 0)

        # === Phase 1: Recover tasks stuck in 'running' state ===
        stuck_running = find_stuck_tasks(db)
        result["stuck_running"] = len(stuck_running)

        if stuck_running:
            logger.info(f"[TASK_RECOVERY] Found {len(stuck_running)} tasks stuck in 'running'")

        recovery_results = []
        for task in stuck_running:
            cancel_result = cancel_stuck_task(
                db, task,
                reason=f"Running beyond timeout ({get_task_timeout(task)}s)"
            )
            recovery_results.append(cancel_result)

            if cancel_result["success"]:
                result["recovered"] += 1
            else:
                result["failed"] += 1
                if cancel_result.get("error"):
                    result["errors"].append(cancel_result["error"])

        # === Phase 2: Recover tasks stuck in 'scheduled'/'queued' state ===
        stuck_scheduled = find_stuck_scheduled_tasks(db)
        result["stuck_scheduled"] = len(stuck_scheduled)

        if stuck_scheduled:
            logger.info(f"[TASK_RECOVERY] Found {len(stuck_scheduled)} tasks stuck in 'scheduled'/'queued'")

        scheduled_results = []
        for task in stuck_scheduled:
            reset_result = reset_stuck_scheduled_task(
                db, task,
                reason="Never picked up by worker"
            )
            scheduled_results.append(reset_result)

            if reset_result["success"]:
                if reset_result.get("action") in ("rescheduled", "retry_scheduled"):
                    result["rescheduled"] += 1
                else:
                    result["recovered"] += 1
            else:
                result["failed"] += 1
                if reset_result.get("error"):
                    result["errors"].append(reset_result["error"])

        # === Phase 3: Recover tasks stuck in 'pending' state ===
        stuck_pending = find_stuck_pending_tasks(db)
        result["stuck_pending"] = len(stuck_pending)

        if stuck_pending:
            logger.info(f"[TASK_RECOVERY] Found {len(stuck_pending)} tasks stuck in 'pending'")

        pending_results = []
        for task in stuck_pending:
            pending_result = reset_stuck_pending_task(
                db,
                task,
                reason="Pending task never picked up by worker",
            )
            pending_results.append(pending_result)

            if pending_result["success"]:
                if pending_result.get("action") == "retry_scheduled":
                    result["rescheduled"] += 1
                else:
                    result["recovered"] += 1
            else:
                result["failed"] += 1
                if pending_result.get("error"):
                    result["errors"].append(pending_result["error"])

        # Combine all stuck tasks for analysis
        all_stuck = stuck_running + stuck_scheduled + stuck_pending
        total_stuck = len(all_stuck)

        # === Phase 4: Re-queue retriable failed tasks ===
        failed_recovery = recover_retriable_failed_tasks_batch(db)
        result["retriable_failed"] = failed_recovery
        result["recovered"] += int(failed_recovery.get("recovered", 0) or 0)
        result["rescheduled"] += int(failed_recovery.get("recovered", 0) or 0)
        result["failed"] += int(failed_recovery.get("errors", 0) or 0)
        if failed_recovery.get("errors"):
            result["errors"].append(
                f"retriable_failed_recovery_errors={failed_recovery.get('errors')}"
            )

        if (
            total_stuck == 0
            and not any(autonomy_reconciliation.values())
            and not failed_recovery.get("recovered")
            and not failed_recovery.get("skipped")
        ):
            logger.info("[TASK_RECOVERY] No stuck or retriable failed tasks found")
            return result

        if total_stuck == 0 and not any(autonomy_reconciliation.values()):
            logger.info(
                "[TASK_RECOVERY] Requeued %s retriable failed task(s)",
                failed_recovery.get("recovered", 0),
            )
            return result

        # Analyze patterns
        analysis = analyze_stuck_patterns(db, all_stuck)

        # Spawn the Guard self-healing analysis (gated on backbone health — the
        # loop-break — and the existing pattern cooldown). See
        # _maybe_trigger_guard_analysis.
        spawn = _maybe_trigger_guard_analysis(db, total_stuck, analysis)
        if spawn["triggered"]:
            result["analysis_triggered"] = True
            result["analysis_task_id"] = spawn["task_id"]
        elif spawn["skipped_reason"]:
            result["analysis_skipped"] = spawn["skipped_reason"]
            logger.debug("[TASK_RECOVERY] analysis not triggered: %s", spawn["skipped_reason"])

        # Log the recovery action
        all_results = recovery_results + scheduled_results + pending_results
        log_recovery_action(db, "stuck_task_cleanup", all_results, analysis)

        if total_stuck >= 3 or result["recovered"] >= 3 or result["rescheduled"] >= 3:
            try:
                from modules.services.incident_review_service import (
                    IncidentReviewSignal,
                    create_incident_review_signal,
                )

                create_incident_review_signal(
                    db,
                    IncidentReviewSignal(
                        incident_type="stuck_task_recovery",
                        affected_subsystem="task-recovery",
                        scope="platform",
                        recovery_state="recovered",
                        severity="medium" if total_stuck < 10 else "high",
                        title="Stuck task recovery review",
                        summary=(
                            f"Task recovery handled {total_stuck} stuck task(s): "
                            f"recovered={result['recovered']} rescheduled={result['rescheduled']} failed={result['failed']}."
                        ),
                        source_type="celery_task",
                        source_id=None,
                        evidence={
                            "result": result,
                            "analysis": analysis,
                            "recovery_results": all_results[:25],
                        },
                        created_by="task_recovery",
                    ),
                )
            except Exception as review_error:
                logger.warning(
                    "[TASK_RECOVERY] Failed to create incident review signal: %s",
                    review_error,
                )

        logger.info(
            f"[TASK_RECOVERY] Recovery complete: "
            f"running={result['stuck_running']}, scheduled={result['stuck_scheduled']}, pending={result['stuck_pending']}, "
            f"recovered={result['recovered']}, rescheduled={result['rescheduled']}, "
            f"failed={result['failed']}"
        )

    except Exception as e:
        result["success"] = False
        result["errors"].append(str(e))
        logger.error(f"[TASK_RECOVERY] Recovery failed: {e}")

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.task_recovery.check_task_health",
    max_retries=1,
    soft_time_limit=60,
    time_limit=90,
)
def check_task_health(self) -> Dict[str, Any]:
    """
    Quick health check for the task system - runs frequently.

    Returns metrics about task queue health without taking recovery actions.
    Useful for monitoring dashboards and alerting.
    """
    db = self.db
    now = datetime.now(timezone.utc)

    result = {
        "timestamp": now.isoformat(),
        "running_tasks": 0,
        "pending_tasks": 0,
        "scheduled_tasks": 0,
        "stuck_running": 0,
        "stuck_scheduled": 0,
        "recently_failed": 0,
        "health_status": "healthy",
    }

    try:
        # Count running tasks
        result["running_tasks"] = db.query(Task).filter(Task.status == "running").count()

        # Count pending tasks
        result["pending_tasks"] = db.query(Task).filter(Task.status == "pending").count()

        # Count scheduled tasks
        result["scheduled_tasks"] = db.query(Task).filter(Task.status == "scheduled").count()

        # Count stuck running tasks (running for > 1 hour)
        one_hour_ago = now - timedelta(hours=1)
        result["stuck_running"] = (
            db.query(Task)
            .filter(
                Task.status == "running",
                Task.updated_at < one_hour_ago
            )
            .count()
        )

        # Count stuck scheduled tasks (past due by > 30 minutes)
        thirty_mins_ago = now - timedelta(minutes=30)
        result["stuck_scheduled"] = (
            db.query(Task)
            .filter(
                Task.status.in_(["scheduled", "queued"]),
                Task.scheduled_for < thirty_mins_ago
            )
            .count()
        )

        # Count recently failed tasks
        result["recently_failed"] = (
            db.query(Task)
            .filter(
                Task.status == "failed",
                Task.updated_at > now - timedelta(hours=1)
            )
            .count()
        )

        # Determine health status (include stuck scheduled in assessment)
        total_stuck = result["stuck_running"] + result["stuck_scheduled"]
        if total_stuck > 10:
            result["health_status"] = "critical"
        elif total_stuck > 5 or result["pending_tasks"] > 100:
            result["health_status"] = "degraded"
        elif total_stuck > 0 or result["recently_failed"] > 10:
            result["health_status"] = "warning"

    except Exception as e:
        result["health_status"] = "error"
        result["error"] = str(e)
        logger.error(f"[TASK_RECOVERY] Health check failed: {e}")

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.task_recovery.cancel_tasks_for_agent",
    max_retries=1,
    soft_time_limit=120,
    time_limit=150,
)
def cancel_tasks_for_agent(self, agent_id: int, reason: str = "agent_disabled") -> Dict[str, Any]:
    """
    Cancel all pending/running tasks for a specific agent.

    Called when an agent is disabled or experiencing severe issues.
    """
    db = self.db
    result = {
        "agent_id": agent_id,
        "cancelled": 0,
        "errors": [],
    }

    try:
        tasks_to_cancel = (
            db.query(Task)
            .filter(
                Task.target_agent_id == agent_id,
                Task.status.in_(["pending", "running"])
            )
            .all()
        )

        for task in tasks_to_cancel:
            cancel_result = cancel_stuck_task(db, task, reason=reason)
            if cancel_result["success"]:
                result["cancelled"] += 1
            else:
                result["errors"].append(cancel_result.get("error"))

        logger.info(
            f"[TASK_RECOVERY] Cancelled {result['cancelled']} tasks for agent {agent_id}"
        )

    except Exception as e:
        result["errors"].append(str(e))
        logger.error(f"[TASK_RECOVERY] Failed to cancel tasks for agent {agent_id}: {e}")

    return result


# =============================================================================
# Manual Recovery Functions (for admin use)
# =============================================================================

def emergency_cancel_all_stuck(db: Session, max_age_hours: int = 1) -> Dict[str, Any]:
    """
    Emergency function to cancel all tasks stuck beyond the specified hours.

    For manual use during incidents.
    """
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=max_age_hours)

    stuck_tasks = (
        db.query(Task)
        .filter(
            Task.status == "running",
            Task.updated_at < cutoff
        )
        .all()
    )

    results = []
    for task in stuck_tasks:
        result = cancel_stuck_task(
            db, task,
            reason=f"Emergency cleanup: running for >{max_age_hours} hours"
        )
        results.append(result)

    return {
        "total_found": len(stuck_tasks),
        "cancelled": sum(1 for r in results if r.get("success") is True),
        "failed": sum(1 for r in results if r.get("success") is False),
        "results": results,
    }


def get_task_health_summary(db: Session) -> Dict[str, Any]:
    """
    Get a summary of task system health for dashboards.
    """
    now = datetime.now(timezone.utc)

    # Status counts
    status_counts = {}
    for status in ["pending", "running", "completed", "failed", "cancelled"]:
        status_counts[status] = db.query(Task).filter(Task.status == status).count()

    # Stuck task details
    stuck_tasks = find_stuck_tasks(db, max_tasks=20)
    stuck_details = []
    for task in stuck_tasks:
        # Task model has: last_run, created_at, updated_at (no started_at)
        check_time = task.last_run or task.updated_at
        if check_time:
            if check_time.tzinfo is None:
                check_time = check_time.replace(tzinfo=timezone.utc)
            elapsed = (now - check_time).total_seconds()
        else:
            elapsed = 0

        stuck_details.append({
            "task_id": task.task_id,
            "action": task.action_type,
            "target_agent_id": task.target_agent_id,
            "stuck_seconds": int(elapsed),
            "stuck_human": f"{int(elapsed // 3600)}h {int((elapsed % 3600) // 60)}m",
        })

    return {
        "timestamp": now.isoformat(),
        "status_counts": status_counts,
        "stuck_count": len(stuck_tasks),
        "stuck_tasks": stuck_details,
        "health": "critical" if len(stuck_tasks) > 10 else "degraded" if len(stuck_tasks) > 0 else "healthy",
    }
