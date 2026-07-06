"""
Generic Celery tasks for executing scheduled tasks.

This module provides a universal task executor that can handle ALL task types
by delegating to the existing UnifiedTaskScheduler execution logic.

Uses LLM priority system to ensure scheduled background tasks
don't block interactive user chat.
"""

import logging
import asyncio
import os
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional
import re

from sqlalchemy import func

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.tasks.base import AdminDatabaseTask, DatabaseTask

logger = logging.getLogger(__name__)


LOW_PRIORITY_SCHEDULED_TASK_TYPES = frozenset(
    {
        "agent_autonomy_moment",
        "agent_task",
        "content_freshness_bootstrap",
        "ecosystem_intro_post",
        "ecosystem_memory_bootstrap",
        "ecosystem_shareable_conversation",
        "ecosystem_social_rooms_bootstrap",
        "initial_behavioral_interview",
        "job_scheduled_work",
        "seo_generation",
        "welcome_post",
    }
)


def _is_fail_closed_task(task_type: Optional[str]) -> bool:
    normalized = (task_type or "").strip().lower()
    return normalized in {"agent_autonomy_moment", "job_scheduled_work", "agent_social_response", "social_message", "social_post"}


def _scheduled_task_queue_name(task_type: Optional[str]) -> str:
    normalized = (task_type or "").strip().lower()
    if normalized in LOW_PRIORITY_SCHEDULED_TASK_TYPES:
        return "low_priority"
    return "default"


def _scheduled_task_backpressure_defaults() -> Dict[str, int]:
    """Return default due-task fan-out limits for the active runtime profile."""
    try:
        from modules.concurrency_config import get_concurrency_config

        config = get_concurrency_config()
        if config.profile_name.startswith(("conservative", "balanced", "aggressive")):
            scheduler_cap = max(1, int(config.scheduler_max_concurrent or 1))
            return {
                "queue_max_per_cycle": scheduler_cap,
                "due_scan_limit": max(25, scheduler_cap * 8),
                "max_active_total": scheduler_cap,
                "max_active_per_ecosystem": max(1, min(scheduler_cap, scheduler_cap // 2 or 1)),
                "max_active_per_agent": 1,
            }
    except Exception:
        pass

    return {
        "queue_max_per_cycle": 25,
        "due_scan_limit": 100,
        "max_active_total": 75,
        "max_active_per_ecosystem": 25,
        "max_active_per_agent": 3,
    }


def _guard_retry_delay_seconds(guard_result: Dict[str, Any]) -> Optional[int]:
    """Return a retry delay when a guard result is recoverable."""
    if guard_result.get("deferred") and guard_result.get("resume_after_seconds"):
        try:
            return max(int(guard_result.get("resume_after_seconds") or 0), 60)
        except Exception:
            return 300

    reason = guard_result.get("reason")
    if reason == "warmup_period":
        try:
            return max(int(float(guard_result.get("warmup_remaining_seconds") or 0)), 60)
        except Exception:
            return 300
    if reason == "seeding_in_progress":
        return 60
    if reason and (
        str(reason).startswith("launch_convergence_")
        or str(reason).startswith("ecosystem_convergence_")
    ):
        return 120

    # Transient infrastructure conditions: the gate EVALUATION itself hit a
    # transient error (import race, DB blip, gate crash) — not a real block — so
    # discarding the task loses work for an infrastructure hiccup. Defer instead.
    if reason in (
        "provider_health_check_unavailable",
        "provider_health_check_error",
        "activity_control_error",
        "osprey_gate_error",
    ):
        return 300
    # A degradation-inactive ecosystem is restored by the reactivation
    # reconciler within ~5 min; defer (longer, since it's a longer-lived
    # condition) so a one-time task isn't permanently skipped during the window.
    if reason == "ecosystem_inactive":
        return 600

    return None


# =============================================================================
# SCHEDULE HELPERS
# =============================================================================

def _compute_next_run_for_task(
    schedule: str,
    now: datetime,
    last_run: Optional[datetime] = None,
) -> Optional[datetime]:
    """
    Compute next_run for a schedule.

    Supports:
    - interval:<n>[s|m|h|d|w] (e.g., interval:10m, interval:24h, interval:7d)
    - Cron expressions (fallback)

    This is a standalone helper extracted from UnifiedTaskScheduler for use
    in the task checker when rescheduling deferred tasks.
    """
    s = (schedule or "").strip()
    if s.lower().startswith("cron:"):
        s = s.split(":", 1)[1].strip()
    if not s:
        return None

    # Handle interval schedules
    m = re.match(r"^interval:(\d+)\s*([smhdwSMHDW]?)$", s)
    if m:
        value = int(m.group(1))
        unit = (m.group(2) or "s").lower()
        mult = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}.get(unit, 1)
        interval_seconds = value * mult

        # Calculate next_run based on last_run, but ensure it's always in the future
        base = last_run or now
        next_run = base + timedelta(seconds=interval_seconds)

        # If next_run is still in the past (e.g., system was down for a while),
        # skip forward to the next valid interval time from now.
        if next_run <= now:
            elapsed = (now - base).total_seconds()
            intervals_passed = int(elapsed / interval_seconds)
            next_run = base + timedelta(seconds=(intervals_passed + 1) * interval_seconds)

        return next_run

    # Handle cron schedules
    try:
        from croniter import croniter
        cron = croniter(s, now)
        next_timestamp = cron.get_next(float)
        return datetime.fromtimestamp(next_timestamp, tz=timezone.utc)
    except Exception as e:
        logger.warning(f"Failed to parse cron schedule '{s}': {e}")
        return None


# =============================================================================
# PRE-EXECUTION GUARDS
# =============================================================================
# These guards prevent scheduled tasks from executing when the ecosystem or
# agent is in a degraded/disabled state. This prevents:
# - Wasting resources on tasks that will fail
# - Amplifying failure rates that triggered degradation
# - Filling logs with predictable errors

# Task types that observe or recover from degradation and therefore MUST run
# even when their host ecosystem is in a degraded state. Without this
# allowlist, an ecosystem degradation deadlocks the recovery path: the
# integrity report can't run -> no fresh evidence that providers recovered
# -> the degradation threshold monitor has nothing new to evaluate ->
# degradation persists -> all scheduled tasks (including the next integrity
# attempt) stay deferred.
#
# These tasks are deliberately read-mostly (no LLM calls in light mode for
# system_integrity_generation; pure aggregation for dashboard_snapshot_
# generation), so running them against a degraded ecosystem is cheap and
# does not amplify the original failure.
#
# Operator-disable (Ecosystem.is_active=False) and the seeding/warmup
# gates still apply — this allowlist only bypasses the "degraded" status
# check from check_ecosystem_availability.
RECOVERY_ESSENTIAL_TASK_TYPES = frozenset(
    {
        "system_integrity_generation",
        "dashboard_snapshot_generation",
        # `job_schedule_runner` only creates Task rows for downstream
        # execution — it doesn't call providers itself. Per-task gating
        # at execution time already prevents provider calls during
        # degradation. Without this exemption, a transient
        # `ecosystem.llm_provider_health` blip during seed locks the
        # dispatcher indefinitely: degradation pauses autonomous_tasks
        # → no scheduled work fans out → no fresh provider calls → no
        # evidence the provider has recovered → metric stays degraded.
        # Observed on 2026-05-17: hipster-energy / polygone /
        # sonder-uncertainly had `last_run=None` on their dispatcher
        # tasks for hours despite the underlying provider being healthy
        # by every other measure.
        "job_schedule_runner",
        # Phase 2 recovery infrastructure — see
        # docs/architecture/RESOURCE_GOVERNANCE_PLAN.md
        #
        # `provider_health_probe` IS the mechanism that produces fresh
        # provider calls to close stuck circuits. It's the ONLY thing
        # that breaks the chicken-and-egg, so it must run regardless
        # of ecosystem degradation state. The probe is attributed to
        # platform admin and fires <$0.001 per probe, so cost is
        # negligible vs. the value of unblocked recovery.
        "provider_health_probe",
        # `degradation_lifecycle_cleanup` is a DB-only janitor that
        # marks recovered_at on stale healthy rows. It makes no
        # provider calls and must run during degradation to KEEP the
        # state table clean (a degraded ecosystem may have other
        # already-recovered rows that need backfill).
        "degradation_lifecycle_cleanup",
    }
)


def _provider_served_by_donated_pool(provider: Optional[str], ecosystem_id: Optional[int]) -> bool:
    """True when a healthy donated pool key is serving ``provider`` for this
    ecosystem, so the dispatcher must NOT skip the task as 'provider_unhealthy'.

    The serving path is already donated-key-aware (the prefix-guard + slot
    bypass), so a task that runs serves past the primary's open circuit. This
    keeps the PRE-execution guard from skipping it first — otherwise the platform
    recovers but agents never run and the donated token is never used.

    openrouter-scoped, per-ecosystem (platform → admin), fail-closed (any error
    returns False, so a pool bug can never force a genuinely-dead provider to run).

    Delegates to the canonical helper in ``provider_key_pool_service`` so the
    dispatcher, threshold monitor, and degradation summary share one definition.
    """
    from modules.services.provider_key_pool_service import provider_served_by_donated_pool

    return provider_served_by_donated_pool(provider, ecosystem_id)


def check_task_execution_allowed(
    db,
    ecosystem_id: Optional[int],
    agent_id: Optional[int] = None,
    task_id: Optional[str] = None,
    task_type: Optional[str] = None,
    check_provider_health: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Check if a task should be allowed to execute.

    Performs checks in order:
    0. Seeding gate (blocks ALL tasks while seeding in progress)
    0.5. Warmup period (only essential tasks during warmup)
    1. Ecosystem availability (if ecosystem_id provided)
    2. Ecosystem.is_active flag (direct check)
    3. Agent availability (if agent_id provided)
    4. Agent.enabled flag (direct check)
    5. Provider health (if agent_id provided and check_provider_health=True)

    Args:
        db: Database session
        ecosystem_id: Ecosystem to check
        agent_id: Agent to check (optional)
        task_id: Task identifier for logging
        task_type: Type of task (for warmup filtering)
        check_provider_health: Whether to check LLM provider health

    Returns:
        None if execution is allowed
        Dict with skip reason if execution should be blocked
    """
    from modules.seeding_gate import is_seeding_in_progress, is_in_warmup_period, get_warmup_remaining_seconds
    from modules.config.startup_config import StartupConfig
    from modules.services.degradation_message_service import (
        check_ecosystem_availability,
        check_agent_availability,
    )
    from modules.models import Ecosystem, Agent

    # Check seeding gate FIRST - blocks all tasks while database is being seeded
    if is_seeding_in_progress():
        logger.info(
            f"[TASK_GUARD] Skipping task {task_id or 'unknown'}: "
            f"database seeding in progress"
        )
        return {
            "skipped": True,
            "reason": "seeding_in_progress",
            "message": "Database seeding is in progress - tasks will resume after seeding completes",
        }

    # Launch convergence — sequencing after seed gate, before warmup.
    try:
        from modules.launch.convergence_policy import (
            evaluate_launch_convergence,
            task_type_to_work_kind,
        )

        work_kind = task_type_to_work_kind(task_type) or "autonomous"
        conv = evaluate_launch_convergence(
            db,
            work_kind,
            ecosystem_id=ecosystem_id,
            task_type=task_type,
        )
        if not conv.allowed:
            logger.info(
                "[TASK_GUARD] Deferring task %s (type=%s) due to launch convergence (%s)",
                task_id or "unknown",
                task_type,
                conv.reason,
            )
            return {
                "skipped": True,
                "reason": conv.reason,
                "message": conv.message,
                "deferred": conv.deferred,
                "resume_after_seconds": conv.resume_after_seconds,
                "launch_convergence": conv.to_dict(),
            }
    except Exception as e:
        logger.debug("[TASK_GUARD] Launch convergence evaluation failed open for %s: %s", task_id or "unknown", e)

    # Check warmup period - only essential tasks allowed
    if is_in_warmup_period():
        if task_type and not StartupConfig.is_task_allowed_during_warmup(task_type):
            remaining = get_warmup_remaining_seconds()
            logger.info(
                f"[TASK_GUARD] Skipping task {task_id or 'unknown'} (type={task_type}): "
                f"warmup period active ({remaining:.0f}s remaining)"
            )
            return {
                "skipped": True,
                "reason": "warmup_period",
                "message": f"System is in warmup period - task type '{task_type}' will run after warmup",
                "warmup_remaining_seconds": remaining,
            }

    # Check runtime load-state shaping before harder degradation/health gates.
    if ecosystem_id and task_type:
        try:
            from modules.services.load_state_service import LoadStateService

            load_state_service = LoadStateService(db)
            load_decision = load_state_service.evaluate_task_policy(ecosystem_id, task_type)
            if not load_decision.get("allowed", True):
                logger.info(
                    "[TASK_GUARD] Deferring task %s (type=%s) due to active load state",
                    task_id or "unknown",
                    task_type,
                )
                return {
                    "skipped": True,
                    "reason": load_decision.get("reason", "load_state_deferred"),
                    "message": load_decision.get("message"),
                    "deferred": bool(load_decision.get("deferred")),
                    "resume_after_seconds": load_decision.get("resume_after_seconds"),
                    "load_state": load_decision.get("summary"),
                }
        except Exception as e:
            logger.debug("[TASK_GUARD] Load-state evaluation failed open for %s: %s", task_id or "unknown", e)

    # Check ecosystem availability via degradation state
    # ------------------------------------------------------------------
    # Recovery-essential task types (system_integrity_generation,
    # dashboard_snapshot_generation) bypass this check by design — see the
    # RECOVERY_ESSENTIAL_TASK_TYPES docstring above. Without the bypass an
    # ecosystem-wide degradation deadlocks recovery: the integrity report
    # can't run while degraded, so the threshold monitor never sees fresh
    # evidence of provider recovery, so degradation never clears.
    #
    # The explicit Ecosystem.is_active==False check below still applies,
    # so an operator-disabled ecosystem still blocks everything.
    # ------------------------------------------------------------------
    if ecosystem_id and task_type not in RECOVERY_ESSENTIAL_TASK_TYPES:
        degradation_response = check_ecosystem_availability(db, ecosystem_id)
        if degradation_response:
            logger.info(
                f"[TASK_GUARD] Skipping task {task_id or 'unknown'}: "
                f"ecosystem {ecosystem_id} is {degradation_response.get('status', 'unavailable')}"
            )
            return {
                "skipped": True,
                "reason": "ecosystem_degraded",
                "status": degradation_response.get("status"),
                "message": degradation_response.get("message"),
                "deferred": bool(degradation_response.get("deferred")),
                "resume_after_seconds": degradation_response.get("retry_after"),
                "degradation": degradation_response.get("degradation"),
            }
    elif ecosystem_id and task_type in RECOVERY_ESSENTIAL_TASK_TYPES:
        # Log the bypass so it's visible in worker logs when degradation
        # would have otherwise blocked the task.
        try:
            from modules.services.degradation_message_service import (
                check_ecosystem_availability as _check_eco_for_log,
            )
            _resp = _check_eco_for_log(db, ecosystem_id)
            if _resp:
                logger.info(
                    "[TASK_GUARD] Recovery-essential bypass: task %s (type=%s) "
                    "running despite ecosystem %s status=%s — needed to detect/clear degradation",
                    task_id or "unknown",
                    task_type,
                    ecosystem_id,
                    _resp.get("status", "degraded"),
                )
        except Exception:
            # Log enrichment is best-effort; never block the bypass on it.
            pass

        # Also check ecosystem.is_active flag directly
        # (belt and suspenders - degradation may not always update this)
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and not ecosystem.is_active:
            logger.info(
                f"[TASK_GUARD] Skipping task {task_id or 'unknown'}: "
                f"ecosystem {ecosystem_id} ({ecosystem.name}) is inactive"
            )
            return {
                "skipped": True,
                "reason": "ecosystem_inactive",
                "message": f"Ecosystem '{ecosystem.name}' is currently inactive",
            }

    # Check agent availability via degradation state
    if agent_id:
        degradation_response = check_agent_availability(db, agent_id, ecosystem_id=ecosystem_id)
        if degradation_response:
            logger.info(
                f"[TASK_GUARD] Skipping task {task_id or 'unknown'}: "
                f"agent {agent_id} is {degradation_response.get('status', 'unavailable')}"
            )
            return {
                "skipped": True,
                "reason": "agent_degraded",
                "status": degradation_response.get("status"),
                "message": degradation_response.get("message"),
                "deferred": True,
                "resume_after_seconds": degradation_response.get("retry_after") or 300,
            }

        # Check agent.enabled flag directly. `agent.enabled` is a synonym for
        # `agent.is_active` (see _models_core.py:772) — same boolean column.
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if agent and not agent.enabled:
            logger.info(
                f"[TASK_GUARD] Deferring task {task_id or 'unknown'}: "
                f"agent {agent_id} ({agent.slug}) is disabled"
            )
            # Defer rather than permanently skip — most often this is hit
            # during the seed window when an agent is in pre-consent
            # onboarding and will transition to active within minutes.
            # Without the deferral flags here, the dispatcher's downstream
            # branch (see ~line 840) marks the task `status=skipped`
            # permanently the FIRST time it dispatches, even if the agent
            # consents to activation 30 seconds later. Observed live on
            # the 2026-05-23 reset: POLYGONE alone lost 75 scheduled tasks
            # (the entire Dev Standup / Architecture Review / Weekly
            # Knowledge Graph cadence) because they fired during seed
            # while APEX/GRID/EDGE/etc. were still answering Robopsychologist's
            # onboarding questions.
            #
            # The deferral pattern matches the provider_unhealthy guard
            # below: bump `scheduled_for` and keep `status=scheduled`,
            # let the dispatcher re-try on its next tick. The deferral
            # is unbounded because:
            #   - Agents disabled by degradation will keep deferring
            #     until the degradation system flips them back on; the
            #     guard re-evaluates each cycle.
            #   - Agents disabled by an operator stay deferred until
            #     re-enabled — same desired behavior.
            #   - The per-cycle cost is just this guard check; no LLM
            #     calls fire while deferred.
            return {
                "skipped": True,
                "reason": "agent_disabled",
                "message": f"Agent '{agent.name}' is currently disabled",
                "deferred": True,
                "resume_after_seconds": 300,
            }

        # Check provider health if agent exists and check is enabled
        if agent and check_provider_health:
            try:
                from modules.services.provider_health_service import is_provider_healthy

                provider = agent.provider
                model = agent.model

                # A healthy donated pool key serves past the primary's open
                # circuit (the serving path is donated-key-aware via #1058/#1060).
                # Without this, the pre-execution guard skips every LLM task as
                # 'provider_unhealthy' before it can reach the donated key — so the
                # platform recovers but agents never actually run (the donated
                # token never gets used). Mirrors the monitor / probe /
                # circuit-recovery donated-key awareness. Fail-closed.
                if (
                    provider
                    and not is_provider_healthy(provider, model, ecosystem_id)
                    and not _provider_served_by_donated_pool(provider, ecosystem_id)
                ):
                    logger.info(
                        f"[TASK_GUARD] Skipping task {task_id or 'unknown'}: "
                        f"provider {provider}/{model} is unhealthy"
                    )
                    return {
                        "skipped": True,
                        "reason": "provider_unhealthy",
                        "message": f"LLM provider '{provider}' is currently unavailable",
                        "provider": provider,
                        "model": model,
                        "deferred": True,
                        "resume_after_seconds": 300,
                    }
            except ImportError:
                if _is_fail_closed_task(task_type):
                    return {
                        "skipped": True,
                        "reason": "provider_health_check_unavailable",
                        "message": "Provider health dependency unavailable for autonomous task",
                    }
            except Exception as e:
                if _is_fail_closed_task(task_type):
                    logger.info("[TASK_GUARD] Provider health check failed closed for %s: %s", task_id or "unknown", e)
                    return {
                        "skipped": True,
                        "reason": "provider_health_check_error",
                        "message": f"Provider health check failed: {e}",
                    }
                logger.debug(f"[TASK_GUARD] Provider health check failed: {e}")

    if ecosystem_id and _is_fail_closed_task(task_type):
        try:
            from modules.activity_control.gates import check_activity_allowed

            decision = check_activity_allowed(
                db,
                ecosystem_id=ecosystem_id,
                category="autonomous_tasks",
                agent_id=agent_id,
            )
            if not decision.allowed:
                # An activity-control pause is recoverable operator/degradation
                # state that lifts — NOT a permanent reason to drop the task.
                # Mark it deferred so the dispatcher reschedules it (+5m) instead
                # of stamping status='skipped'. Without this a paused-autonomy
                # window silently loses every fail-closed task it scans
                # (job_scheduled_work, social, autonomy moments) — they never
                # resurface on resume.
                return {
                    "skipped": True,
                    "reason": "activity_control_blocked",
                    "message": decision.reason,
                    "activity_scope": decision.scope,
                    "deferred": True,
                    "resume_after_seconds": 300,
                }
        except Exception as e:
            logger.info("[TASK_GUARD] Activity control evaluation failed closed for %s: %s", task_id or "unknown", e)
            return {
                "skipped": True,
                "reason": "activity_control_error",
                "message": f"Activity control evaluation failed: {e}",
            }

    # Osprey policy gate for scheduled/agent-executed actions.
    # This enforces policy on autonomous task execution paths as well.
    if ecosystem_id and task_type:
        try:
            from modules.integrations.osprey.inline_gate import InlineGate, GateDecision

            task_type_norm = str(task_type).strip().lower().replace(" ", "_")
            if any(k in task_type_norm for k in ("execute_code", "provision", "email")):
                action_type = "task.execute.critical"
            elif any(k in task_type_norm for k in ("agent_task", "workflow", "mcp")):
                action_type = "task.execute.high"
            else:
                action_type = "task.execute.medium"

            gate = InlineGate(db)
            gate_result = asyncio.run(
                gate.check(
                    ecosystem_id=ecosystem_id,
                    action_type=action_type,
                    tool_name=task_type_norm,
                    agent_id=agent_id,
                    conversation_id=None,
                    tool_input={"task_id": task_id, "task_type": task_type_norm},
                )
            )
            if gate_result.decision in (GateDecision.REJECT, GateDecision.CHALLENGE):
                return {
                    "skipped": True,
                    "reason": f"osprey_{gate_result.decision.value}",
                    "message": gate_result.reason or "Task blocked by Osprey policy",
                    "osprey_action_type": action_type,
                    "fail_policy_applied": gate_result.fail_policy_applied,
                }
        except Exception as e:
            if _is_fail_closed_task(task_type):
                logger.info("[TASK_GUARD] Osprey gate failed closed for %s: %s", task_id or "unknown", e)
                return {
                    "skipped": True,
                    "reason": "osprey_gate_error",
                    "message": f"Osprey gate evaluation failed: {e}",
                }
            logger.debug(f"[TASK_GUARD] Osprey gate evaluation failed (non-blocking): {e}")

    return None


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.execute_scheduled_task",
    max_retries=3,
    default_retry_delay=60
)
def execute_scheduled_task(self, task_id: str, ecosystem_id: int = None) -> Dict[str, Any]:
    """
    Universal Celery task executor for all scheduled tasks.
    
    This task can execute ANY action type by delegating to the
    UnifiedTaskScheduler's execution methods.
    
    LLM Priority: NORMAL (via 'default' queue)
    - Scheduled tasks are regular background work
    - Will yield to interactive chat (CRITICAL)
    
    Args:
        task_id: UUID of the Task to execute
        ecosystem_id: Optional ecosystem ID for context
    
    Returns:
        Dict with execution results
    """
    delivery_info = getattr(getattr(self, "request", None), "delivery_info", None) or {}
    queue_name = delivery_info.get("routing_key") or delivery_info.get("exchange") or "default"
    with celery_llm_priority_context(queue_name):
        return _execute_scheduled_task_impl(self, task_id, ecosystem_id)


def _execute_scheduled_task_impl(self, task_id: str, ecosystem_id: int = None) -> Dict[str, Any]:
    """Internal implementation of execute_scheduled_task."""
    from modules.models import Task
    from modules.scheduler import UnifiedTaskScheduler, TaskStatus
    from modules.database import SessionLocal
    from modules.database_rls import rls_ecosystem_context
    from contextlib import nullcontext

    try:
        logger.info(f"[CELERY] Starting execution of task {task_id}")

        # PRE-EXECUTION GUARD: Check if task should run
        # We need to load the task first to get ecosystem_id and agent_id.
        # Wrap in RLS context when ecosystem_id is provided so the Task
        # query is tenant-scoped via Postgres RLS.
        rls_ctx = rls_ecosystem_context(ecosystem_id) if ecosystem_id else nullcontext()
        if not ecosystem_id:
            logger.warning(
                f"[CELERY] execute_scheduled_task called without ecosystem_id for {task_id} — "
                f"RLS queries may return no rows"
            )

        guard_db = SessionLocal()
        try:
            with rls_ctx:
                task = guard_db.query(Task).filter(Task.task_id == task_id).first()
                if task:
                    # Check if execution is allowed
                    guard_result = check_task_execution_allowed(
                        db=guard_db,
                        ecosystem_id=task.ecosystem_id,
                        agent_id=task.target_agent_id,
                        task_id=task_id,
                        task_type=task.task_type,
                    )
                    if guard_result:
                        # Recoverable guards should be retried later instead of becoming terminal skips.
                        retry_delay_seconds = _guard_retry_delay_seconds(guard_result)
                        if retry_delay_seconds is not None:
                            next_attempt = datetime.now(timezone.utc) + timedelta(
                                seconds=retry_delay_seconds
                            )
                            task.status = "scheduled"
                            task.error = f"Deferred: {guard_result.get('reason', 'system unavailable')}"
                            task.last_error = None
                            task.scheduled_for = next_attempt
                            task.next_run = next_attempt
                        else:
                            # Task should be skipped - mark as skipped in database
                            task.status = "skipped"
                            task.error = f"Skipped: {guard_result.get('reason', 'system unavailable')}"
                            task.last_error = None
                        guard_db.commit()

                        logger.info(
                            f"[CELERY] Task {task_id} skipped: {guard_result.get('reason')}"
                        )
                        return {
                            "success": True,
                            "task_id": task_id,
                            "skipped": True,
                            **guard_result,
                        }
        finally:
            guard_db.close()

        # IMPORTANT:
        # Do not pass ORM objects across session boundaries or after commit().
        # `SessionLocal()` defaults to expire_on_commit=True, so reading fields after commit()
        # can trigger a refresh on a dropped connection and raise:
        #   sqlalchemy.exc.OperationalError: the connection is closed
        #
        # UnifiedTaskScheduler already performs:
        # - fresh Task load (by id)
        # - status transitions (RUNNING/COMPLETED/FAILED)
        # - error persistence
        #
        # So this Celery wrapper should execute purely by task_id.
        scheduler = UnifiedTaskScheduler()

        # Execute task using existing logic (async scheduler method)
        result = asyncio.run(scheduler._execute_task_by_id(task_id))

        # UnifiedTaskScheduler already updates task status, so we just return
        logger.info(f"[CELERY] Task {task_id} completed successfully")

        return {
            "success": True,
            "task_id": task_id,
            "result": result
        }

    except Exception as e:
        logger.error(f"[CELERY] Task {task_id} failed: {e}", exc_info=True)

        # Status/error persistence is handled inside UnifiedTaskScheduler; avoid doing DB work here
        # because the DB connection may be the thing that failed.

        # Retry if possible
        if self.request.retries < self.max_retries:
            logger.info(f"[CELERY] Retrying task {task_id} (attempt {self.request.retries + 1})")
            raise self.retry(exc=e)

        return {
            "success": False,
            "error": str(e),
            "task_id": task_id
        }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.check_and_execute_due_tasks"
)
def check_and_execute_due_tasks(self) -> Dict[str, Any]:
    """
    Check database for tasks that are due to run and execute them.

    This runs every minute via Celery beat and checks for:
    - Tasks with next_run <= now()
    - Tasks with status='scheduled'
    - Tasks that match their cron schedule

    IMPORTANT: Skips execution if seeding is in progress to prevent
    race conditions during startup/reset.

    Returns:
        Dict with count of tasks found and executed
    """
    from modules.models import Task
    from datetime import datetime, timezone

    try:
        # Skip the whole due-task scan when the shared LLM backbone is
        # account-down. This scheduler fans out autonomous agent tasks
        # (journals, reflections, summaries, reports) — all LLM. Firing them at
        # an open provider circuit every minute just churns failed turns and
        # slop "[ALL PROVIDERS FAILED]" journal entries. Due tasks stay due and
        # run once the circuit closes — mirrors the seeding/warmup skips below.
        from modules.tasks._llm_gate import skip_if_backbone_down
        _backbone_gate = skip_if_backbone_down("SCHEDULER.check_and_execute_due_tasks")
        if _backbone_gate is not None:
            return _backbone_gate

        # Check seeding gate FIRST - skip if seeding is in progress
        from modules.seeding_gate import (
            is_seeding_in_progress,
            is_in_warmup_period,
            get_warmup_remaining_seconds,
        )
        if is_seeding_in_progress():
            logger.info("[TASK_CHECKER] Seeding in progress - skipping task execution")
            return {
                "success": True,
                "skipped": True,
                "reason": "seeding_in_progress",
                "tasks_found": 0,
                "tasks_executed": 0
            }

        # Post-seed warmup: skip the whole due-task scan while the platform settles.
        # Per-task `check_task_execution_allowed` honors a warmup allowlist for
        # infrastructure tasks (osprey, social-room-checkins, etc.); those run via
        # their own beat entries and bypass this scheduler. Autonomous agent tasks
        # (journals, reflections, summaries, reports) fan out from THIS scheduler,
        # and a hard skip here prevents them from queuing LLM work before the
        # provider/MCP/checkpoint stack is fully warm.
        if is_in_warmup_period():
            remaining = get_warmup_remaining_seconds()
            logger.info(
                "[TASK_CHECKER] Post-seed warmup active (%.0fs remaining) - skipping due-task scan",
                remaining or 0,
            )
            return {
                "success": True,
                "skipped": True,
                "reason": "warmup_period",
                "warmup_remaining_seconds": remaining,
                "tasks_found": 0,
                "tasks_executed": 0,
            }

        # Launch convergence is enforced per task in check_task_execution_allowed
        # (work_kind from task_type). Do not skip the whole scan when autonomous
        # work is deferred — onboard/rag/infra tasks must still dispatch during
        # onboard/summarize phases or convergence can deadlock.

        logger.info("[TASK_CHECKER] Checking for due tasks...")
        
        # Find tasks that are due.
        #
        # IMPORTANT:
        # - `scheduled_for` is for one-time execution (or "first run" before next_run is calculated).
        # - `next_run` is for recurring tasks (cron or interval).
        #
        # Once a recurring task has `next_run`, we must NOT keep treating a stale `scheduled_for`
        # (often set at creation time) as a "due" signal, otherwise the task will execute every
        # minute forever and spam quota/LLM calls.
        now = datetime.now(timezone.utc)
        from sqlalchemy import or_, and_, func

        def _env_int(name: str, default: int, minimum: int = 1) -> int:
            try:
                return max(minimum, int((os.getenv(name, str(default)) or str(default)).strip()))
            except Exception:
                return default

        backpressure_defaults = _scheduled_task_backpressure_defaults()
        max_queue_per_cycle = _env_int(
            "SCHEDULED_TASK_QUEUE_MAX_PER_CYCLE",
            backpressure_defaults["queue_max_per_cycle"],
        )
        due_scan_limit = _env_int(
            "SCHEDULED_TASK_DUE_SCAN_LIMIT",
            backpressure_defaults["due_scan_limit"],
        )
        max_active_total = _env_int(
            "SCHEDULED_TASK_MAX_ACTIVE",
            backpressure_defaults["max_active_total"],
        )
        max_active_per_ecosystem = _env_int(
            "SCHEDULED_TASK_MAX_ACTIVE_PER_ECOSYSTEM",
            backpressure_defaults["max_active_per_ecosystem"],
        )
        max_active_per_agent = _env_int(
            "SCHEDULED_TASK_MAX_ACTIVE_PER_AGENT",
            backpressure_defaults["max_active_per_agent"],
        )

        active_statuses = ("queued", "running")
        active_total = (
            self.db.query(func.count(Task.id))
            .filter(Task.status.in_(active_statuses))
            .scalar()
            or 0
        )
        active_by_ecosystem = {
            ecosystem_id: count
            for ecosystem_id, count in (
                self.db.query(Task.ecosystem_id, func.count(Task.id))
                .filter(Task.status.in_(active_statuses))
                .group_by(Task.ecosystem_id)
                .all()
            )
        }
        active_by_agent = {
            agent_id: count
            for agent_id, count in (
                self.db.query(Task.target_agent_id, func.count(Task.id))
                .filter(Task.status.in_(active_statuses), Task.target_agent_id.isnot(None))
                .group_by(Task.target_agent_id)
                .all()
            )
        }

        from modules.tasks.priority_scores import LAUNCH_CRITICAL_TASK_TYPES

        critical_scan_limit = _env_int("SCHEDULED_TASK_CRITICAL_SCAN_LIMIT", 25)
        due_conditions = or_(
            and_(
                Task.schedule.isnot(None),
                or_(
                    and_(Task.next_run.isnot(None), Task.next_run <= now),
                    and_(Task.next_run.is_(None), Task.scheduled_for.isnot(None), Task.scheduled_for <= now),
                ),
            ),
            and_(
                Task.schedule.is_(None),
                Task.scheduled_for.isnot(None),
                Task.scheduled_for <= now,
            ),
        )
        due_order = (
            Task.priority_score.desc().nullslast(),
            Task.next_run.asc().nullsfirst(),
            Task.scheduled_for.asc().nullsfirst(),
            Task.id.asc(),
        )

        critical_due = (
            self.db.query(Task)
            .filter(
                Task.status == "scheduled",
                due_conditions,
                Task.task_type.in_(LAUNCH_CRITICAL_TASK_TYPES),
            )
            .order_by(Task.scheduled_for.asc().nullsfirst(), Task.id.asc())
            .limit(critical_scan_limit)
            .all()
        )
        critical_ids = {t.id for t in critical_due}
        remaining_scan = max(0, due_scan_limit - len(critical_due))
        general_due = (
            self.db.query(Task)
            .filter(
                Task.status == "scheduled",
                due_conditions,
                ~Task.task_type.in_(LAUNCH_CRITICAL_TASK_TYPES),
            )
            .order_by(*due_order)
            .limit(remaining_scan)
            .all()
        )
        due_tasks = critical_due + [t for t in general_due if t.id not in critical_ids]
        
        logger.info(
            "[TASK_CHECKER] Found %s due tasks (now=%s, active=%s/%s, per_cycle=%s)",
            len(due_tasks),
            now,
            active_total,
            max_active_total,
            max_queue_per_cycle,
        )

        # Execute each due task asynchronously
        executed = 0
        skipped = 0
        throttled = 0
        # Backoff applied to `scheduled_for` when a task is throttled. The
        # dispatcher fires every 5 minutes (`check-database-scheduled-tasks-
        # every-5-minutes` beat entry), so 120s ensures the row is picked up
        # on the next cycle. Recovery's stuck criterion is `scheduled_for <
        # now() - 30m`; nudging by 120s keeps throttled rows well clear of
        # the stuck threshold and prevents the silent-failure pattern
        # documented in §6.1 of SCHEDULING_AUDIT_AND_CLEANUP.md (rows that
        # `continue` without rescheduling get marked failed by recovery
        # after two retry cycles).
        throttle_backoff_seconds = 120
        for task in due_tasks:
            try:
                if executed >= max_queue_per_cycle or active_total >= max_active_total:
                    throttled += 1
                    task.scheduled_for = now + timedelta(seconds=throttle_backoff_seconds)
                    self.db.commit()
                    logger.info(
                        "[TASK_CHECKER] Queue backpressure active; deferring task "
                        "(executed=%s/%s, active=%s/%s, task_id=%s, next_attempt=%s)",
                        executed,
                        max_queue_per_cycle,
                        active_total,
                        max_active_total,
                        task.task_id,
                        task.scheduled_for.isoformat(),
                    )
                    continue

                ecosystem_active = active_by_ecosystem.get(task.ecosystem_id, 0)
                if task.ecosystem_id is not None and ecosystem_active >= max_active_per_ecosystem:
                    throttled += 1
                    task.scheduled_for = now + timedelta(seconds=throttle_backoff_seconds)
                    self.db.commit()
                    logger.info(
                        "[TASK_CHECKER] Ecosystem queue backpressure; deferring task "
                        "(ecosystem_id=%s active=%s/%s task_id=%s, next_attempt=%s)",
                        task.ecosystem_id,
                        ecosystem_active,
                        max_active_per_ecosystem,
                        task.task_id,
                        task.scheduled_for.isoformat(),
                    )
                    continue

                agent_active = active_by_agent.get(task.target_agent_id, 0) if task.target_agent_id else 0
                if task.target_agent_id is not None and agent_active >= max_active_per_agent:
                    throttled += 1
                    task.scheduled_for = now + timedelta(seconds=throttle_backoff_seconds)
                    self.db.commit()
                    logger.info(
                        "[TASK_CHECKER] Agent queue backpressure; deferring task "
                        "(agent_id=%s active=%s/%s task_id=%s, next_attempt=%s)",
                        task.target_agent_id,
                        agent_active,
                        max_active_per_agent,
                        task.task_id,
                        task.scheduled_for.isoformat(),
                    )
                    continue

                # PRE-QUEUE GUARD: Check if task should be queued
                # This prevents queuing tasks for degraded/inactive ecosystems
                guard_result = check_task_execution_allowed(
                    db=self.db,
                    ecosystem_id=task.ecosystem_id,
                    agent_id=task.target_agent_id,
                    task_id=task.task_id,
                    task_type=task.task_type,
                )
                if guard_result:
                    # For RECURRING tasks (have schedule), reschedule for next interval
                    # instead of marking as skipped - they should retry when system recovers
                    if task.schedule:
                        next_run = _compute_next_run_for_task(task.schedule, now, task.last_run)
                        if next_run:
                            task.next_run = next_run
                            task.scheduled_for = next_run
                            # Keep status as scheduled so it gets picked up next time
                            task.status = 'scheduled'
                            task.error = f"Deferred: {guard_result.get('reason', 'system unavailable')}"
                            self.db.commit()
                            skipped += 1
                            logger.info(
                                f"[TASK_CHECKER] Deferred recurring task {task.task_id} to {next_run}: {guard_result.get('reason')}"
                            )
                            continue

                    # For one-time tasks blocked by recoverable guards, keep them
                    # scheduled. These are often launch/bootstrap tasks and should not
                    # be lost just because providers, seeding, or warmup are temporarily active.
                    retry_delay_seconds = _guard_retry_delay_seconds(guard_result)
                    if retry_delay_seconds is not None:
                        task.scheduled_for = now + timedelta(seconds=retry_delay_seconds)
                        task.status = 'scheduled'
                        task.error = f"Deferred: {guard_result.get('reason', 'system unavailable')}"
                        self.db.commit()
                        skipped += 1
                        logger.info(
                            f"[TASK_CHECKER] Deferred one-time task {task.task_id} to {task.scheduled_for}: {guard_result.get('reason')}"
                        )
                        continue

                    # For non-deferred blocks or if retry metadata is absent, mark as skipped.
                    task.status = 'skipped'
                    task.error = f"Skipped: {guard_result.get('reason', 'system unavailable')}"
                    self.db.commit()
                    skipped += 1
                    logger.info(
                        f"[TASK_CHECKER] Skipped task {task.task_id}: {guard_result.get('reason')}"
                    )
                    continue

                queue_name = _scheduled_task_queue_name(task.task_type)
                logger.info(
                    "[TASK_CHECKER] Queuing task %s on %s: %s",
                    task.task_id,
                    queue_name,
                    task.description[:80] if task.description else "no description",
                )

                # Mark as queued BEFORE dispatching to prevent duplicate execution
                task.status = 'queued'
                task.error = None
                task.last_error = None
                self.db.commit()

                execute_scheduled_task.apply_async(
                    args=[task.task_id, task.ecosystem_id],
                    queue=queue_name,
                )
                executed += 1
                active_total += 1
                active_by_ecosystem[task.ecosystem_id] = ecosystem_active + 1
                if task.target_agent_id is not None:
                    active_by_agent[task.target_agent_id] = agent_active + 1
            except Exception as e:
                logger.error(f"[TASK_CHECKER] Failed to queue task {task.task_id}: {e}")
                # Revert status on failure
                task.status = 'scheduled'
                self.db.commit()

        return {
            "success": True,
            "tasks_found": len(due_tasks),
            "tasks_executed": executed,
            "tasks_skipped": skipped,
            "tasks_throttled": throttled,
            "active_queued_running": active_total,
        }
        
    except Exception as e:
        logger.error(f"[TASK_CHECKER] Error checking for due tasks: {e}", exc_info=True)
        # Fail loudly so the Monitoring UI and Celery failure hooks reflect the outage.
        raise


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.sync_agent_checkin_tasks",
    max_retries=2,
    default_retry_delay=300
)
def sync_agent_checkin_tasks(self) -> Dict[str, Any]:
    """
    Sync check-in tasks for all ecosystems.

    This task runs periodically (via Celery Beat) to ensure check-in tasks
    stay in sync with configuration changes.

    Returns:
        Dict with sync results
    """
    try:
        # Check seeding gate - skip during seeding to avoid creating tasks
        # for agents that may not be fully configured yet
        from modules.seeding_gate import is_seeding_in_progress
        if is_seeding_in_progress():
            logger.info("[CHECKIN_SYNC] Seeding in progress - skipping task sync")
            return {
                "success": True,
                "skipped": True,
                "reason": "seeding_in_progress"
            }

        logger.info("[CHECKIN_SYNC] Starting check-in task sync for all ecosystems")

        from modules.scheduler.checkin_sync_service import sync_all_ecosystem_checkins
        
        result = sync_all_ecosystem_checkins(db=self.db)
        
        if result.get("error"):
            logger.error(f"[CHECKIN_SYNC] Sync failed: {result['error']}")
            raise RuntimeError(result["error"])
        
        logger.info(
            f"[CHECKIN_SYNC] Sync complete: "
            f"ecosystems={result.get('ecosystems_processed', 0)}, "
            f"tasks created={result.get('total_tasks_created', 0)}, "
            f"updated={result.get('total_tasks_updated', 0)}"
        )
        
        return {
            "success": True,
            **result
        }
    
    except Exception as e:
        logger.error(f"[CHECKIN_SYNC] Error syncing check-in tasks: {e}", exc_info=True)
        raise self.retry(exc=e)


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.decay_agent_memories",
    max_retries=2,
    default_retry_delay=300
)
def decay_agent_memories(self, ecosystem_id: int = None) -> Dict[str, Any]:
    """
    Apply gradual decay to agent memories based on age and access patterns.

    This task runs weekly to reduce importance scores of old, unused memories.
    It does NOT delete memories, only reduces their importance scores.
    Iterates all active ecosystems when ecosystem_id is not provided.

    Uses AdminDatabaseTask to bootstrap the ecosystem list, then wraps
    each per-ecosystem decay operation in ``rls_ecosystem_context``.

    Args:
        ecosystem_id: Optional ecosystem ID to limit decay to specific ecosystem

    Returns:
        Dict with decay statistics
    """
    try:
        logger.info(f"[MEMORY_DECAY] Starting memory decay task (ecosystem_id={ecosystem_id})")

        from modules.conversations.memory_management import get_memory_manager
        from modules.cascading_config import CascadingConfigManager
        from modules.models import Ecosystem
        from modules.database_rls import rls_ecosystem_context

        manager = get_memory_manager(db=self.db)
        # Pass self.db to avoid creating new database connections
        config_manager = CascadingConfigManager(self.db)

        # If ecosystem_id provided, process only that ecosystem
        # Otherwise, iterate all active ecosystems for tenant isolation
        if ecosystem_id:
            ecosystems_to_process = [self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()]
            ecosystems_to_process = [e for e in ecosystems_to_process if e]
        else:
            ecosystems_to_process = self.db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

        total_stats = {
            'ecosystems_processed': 0,
            'decayed': 0,
            'time_based_decays': 0,
            'access_based_decays': 0,
            'reached_minimum': 0,
            'errors': []
        }

        for ecosystem in ecosystems_to_process:
            try:
                # Scope per-ecosystem decay work to this tenant's RLS context
                with rls_ecosystem_context(ecosystem.id):
                    # Get ecosystem-specific decay config
                    memory_config = config_manager.get_agent_memory_config(ecosystem.id)
                    decay_config = memory_config.get("decay", {})

                    time_decay_factor = decay_config.get("time_decay_factor", 0.01)
                    access_decay_factor = decay_config.get("access_decay_factor", 0.02)
                    exempt_threshold = decay_config.get("exempt_threshold", 0.8)
                    min_importance = decay_config.get("min_importance", 0.1)

                    # Apply decay for this ecosystem
                    result = manager.apply_decay_to_memories(
                        ecosystem_id=ecosystem.id,
                        time_decay_factor=time_decay_factor,
                        access_decay_factor=access_decay_factor,
                        exempt_threshold=exempt_threshold,
                        min_importance=min_importance
                    )

                # Aggregate stats
                total_stats['ecosystems_processed'] += 1
                total_stats['decayed'] += result.get('decayed', 0)
                total_stats['time_based_decays'] += result.get('time_based_decays', 0)
                total_stats['access_based_decays'] += result.get('access_based_decays', 0)
                total_stats['reached_minimum'] += result.get('reached_minimum', 0)

                if result.get('decayed', 0) > 0:
                    logger.info(f"[MEMORY_DECAY] Ecosystem {ecosystem.id}: {result.get('decayed', 0)} memories decayed")

            except Exception as e:
                logger.error(f"[MEMORY_DECAY] Error processing ecosystem {ecosystem.id}: {e}")
                total_stats['errors'].append(f"Ecosystem {ecosystem.id}: {str(e)}")

        logger.info(
            f"[MEMORY_DECAY] Decay complete: {total_stats['decayed']} memories decayed "
            f"across {total_stats['ecosystems_processed']} ecosystems "
            f"(time-based: {total_stats['time_based_decays']}, "
            f"access-based: {total_stats['access_based_decays']}, "
            f"reached minimum: {total_stats['reached_minimum']})"
        )

        return {
            "success": len(total_stats['errors']) == 0,
            **total_stats
        }

    except Exception as e:
        logger.error(f"[MEMORY_DECAY] Error applying decay: {e}", exc_info=True)
        if self.request.retries < self.max_retries:
            logger.info(f"[MEMORY_DECAY] Retrying decay task (attempt {self.request.retries + 1})")
            raise self.retry(exc=e)
        return {
            "success": False,
            "error": str(e)
        }


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.prune_decayed_memories",
    max_retries=2,
    default_retry_delay=300
)
def prune_decayed_memories(self, ecosystem_id: int = None) -> Dict[str, Any]:
    """
    Prune memories that have decayed below the minimum importance threshold.

    This task runs monthly to remove memories that have been marked as
    low-importance through the decay process.
    Iterates all active ecosystems when ecosystem_id is not provided.

    Args:
        ecosystem_id: Optional ecosystem ID to limit pruning to specific ecosystem

    Returns:
        Dict with pruning statistics
    """
    try:
        logger.info(f"[MEMORY_PRUNE] Starting memory pruning task (ecosystem_id={ecosystem_id})")

        from modules.conversations.memory_management import get_memory_manager
        from modules.cascading_config import CascadingConfigManager
        from modules.models import Ecosystem
        from modules.database_rls import rls_ecosystem_context

        manager = get_memory_manager(db=self.db)
        # Pass self.db to avoid creating new database connections
        config_manager = CascadingConfigManager(self.db)

        # If ecosystem_id provided, process only that ecosystem
        # Otherwise, iterate all active ecosystems for tenant isolation
        if ecosystem_id:
            ecosystems_to_process = [self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()]
            ecosystems_to_process = [e for e in ecosystems_to_process if e]
        else:
            ecosystems_to_process = self.db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

        total_stats = {
            'ecosystems_processed': 0,
            'pruned': 0,
            'errors': []
        }

        for ecosystem in ecosystems_to_process:
            try:
                # Scope per-ecosystem pruning to this tenant's RLS context
                with rls_ecosystem_context(ecosystem.id):
                    # Get ecosystem-specific pruning config
                    memory_config = config_manager.get_agent_memory_config(ecosystem.id)
                    pruning_config = memory_config.get("pruning", {})
                    min_importance = pruning_config.get("prune_below_importance", 0.1)

                    # Prune decayed memories for this ecosystem
                    result = manager.prune_decayed_memories(
                        ecosystem_id=ecosystem.id,
                        min_importance=min_importance
                    )

                # Aggregate stats
                total_stats['ecosystems_processed'] += 1
                total_stats['pruned'] += result.get('pruned', 0)

                if result.get('pruned', 0) > 0:
                    logger.info(f"[MEMORY_PRUNE] Ecosystem {ecosystem.id}: {result.get('pruned', 0)} memories pruned")

            except Exception as e:
                logger.error(f"[MEMORY_PRUNE] Error processing ecosystem {ecosystem.id}: {e}")
                total_stats['errors'].append(f"Ecosystem {ecosystem.id}: {str(e)}")

        logger.info(
            f"[MEMORY_PRUNE] Pruning complete: {total_stats['pruned']} memories pruned "
            f"across {total_stats['ecosystems_processed']} ecosystems"
        )

        return {
            "success": len(total_stats['errors']) == 0,
            **total_stats
        }

    except Exception as e:
        logger.error(f"[MEMORY_PRUNE] Error pruning memories: {e}", exc_info=True)
        if self.request.retries < self.max_retries:
            logger.info(f"[MEMORY_PRUNE] Retrying prune task (attempt {self.request.retries + 1})")
            raise self.retry(exc=e)
        return {
            "success": False,
            "error": str(e)
        }


# ============================================================================
# Timeline Event Aggregation Tasks
# ============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.aggregate_timeline_events",
    max_retries=2,
    default_retry_delay=60
)
def aggregate_timeline_events(self, ecosystem_id: int = None) -> Dict[str, Any]:
    """
    Aggregate timeline events from source tables (messages, tasks, tool_calls).
    
    This task runs periodically to populate the agent_events table for
    timeline visualization, ensuring events are available for both
    historical and real-time views.
    
    Args:
        ecosystem_id: Optional ecosystem ID to limit aggregation scope
    
    Returns:
        Dict with aggregation statistics
    """
    try:
        logger.info(f"[TIMELINE] Starting event aggregation (ecosystem_id={ecosystem_id})")
        
        from modules.timeline import EventAggregator
        from datetime import timedelta
        from modules.cascading_config import CascadingConfigManager
        
        # Get aggregation config from ecosystem settings
        interval_minutes = 5
        max_events = 500
        
        if ecosystem_id:
            # Pass self.db to avoid creating new database connections
            config_manager = CascadingConfigManager(self.db)
            all_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
            timeline_config = all_settings.get("agent_timeline", {}).get("aggregation", {})
            if timeline_config.get("enabled", True):
                interval_minutes = timeline_config.get("interval_minutes", 5)
                max_events = timeline_config.get("max_events_per_run", 500)
            else:
                logger.info(f"[TIMELINE] Aggregation disabled for ecosystem {ecosystem_id}")
                return {"success": True, "skipped": True, "reason": "disabled"}
        
        # Aggregate recent events
        aggregator = EventAggregator(self.db)
        since = datetime.now(timezone.utc) - timedelta(minutes=interval_minutes * 2)
        
        results = aggregator.aggregate_recent_events(
            ecosystem_id=ecosystem_id,
            since=since,
            limit=max_events
        )
        
        logger.info(
            f"[TIMELINE] Aggregation complete: "
            f"messages={results.get('messages', 0)}, "
            f"tasks={results.get('tasks', 0)}, "
            f"tool_calls={results.get('tool_calls', 0)}, "
            f"total={results.get('total', 0)}"
        )

        return {
            "success": True,
            **results
        }

    except Exception as e:
        logger.error(f"[TIMELINE] Error aggregating events: {e}", exc_info=True)
        if self.request.retries < self.max_retries:
            logger.info(f"[TIMELINE] Retrying aggregation (attempt {self.request.retries + 1})")
            raise self.retry(exc=e)
        return {
            "success": False,
            "error": str(e)
        }


# ============================================================================
# Diagnostic Export Cleanup Task
# ============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.cleanup_diagnostic_exports",
    max_retries=2,
    default_retry_delay=300
)
def cleanup_diagnostic_exports(self) -> Dict[str, Any]:
    """
    Clean up expired diagnostic exports from the server filesystem.

    This task runs daily to:
    - Delete exports that have passed their retention period
    - Remove orphaned files (files without database records)

    Retention period is configurable via DIAGNOSTIC_EXPORT_RETENTION_DAYS env var.
    Default retention is 30 days.

    Returns:
        Dict with cleanup statistics
    """
    try:
        logger.info("[DIAGNOSTIC_EXPORT_CLEANUP] Starting diagnostic export cleanup")

        from modules.services.diagnostic_export_service import DiagnosticExportService

        service = DiagnosticExportService(self.db)

        # Clean up expired exports
        deleted_expired = service.cleanup_expired()

        # Clean up orphaned files
        deleted_orphaned = service.cleanup_orphaned_files()

        # Get final stats
        stats = service.get_storage_stats()

        logger.info(
            f"[DIAGNOSTIC_EXPORT_CLEANUP] Cleanup complete: "
            f"expired={deleted_expired}, orphaned={deleted_orphaned}, "
            f"remaining={stats.get('total_count', 0)} exports "
            f"({stats.get('total_size_bytes', 0)} bytes)"
        )

        return {
            "success": True,
            "deleted_expired": deleted_expired,
            "deleted_orphaned": deleted_orphaned,
            "remaining_count": stats.get("total_count", 0),
            "remaining_size_bytes": stats.get("total_size_bytes", 0),
        }

    except Exception as e:
        logger.error(f"[DIAGNOSTIC_EXPORT_CLEANUP] Error during cleanup: {e}", exc_info=True)
        if self.request.retries < self.max_retries:
            logger.info(f"[DIAGNOSTIC_EXPORT_CLEANUP] Retrying cleanup (attempt {self.request.retries + 1})")
            raise self.retry(exc=e)
        return {
            "success": False,
            "error": str(e)
        }


# ============================================================================
# Degradation Threshold Evaluation Task
# ============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.evaluate_degradation_thresholds_task",
    max_retries=2,
    default_retry_delay=60
)
def evaluate_degradation_thresholds_task(self, scope: str = None, dry_run: bool = False) -> Dict[str, Any]:
    """
    Evaluate degradation thresholds for agents, ecosystems, and platform.

    This is the core self-healing task that:
    1. Collects health metrics at agent, ecosystem, and platform levels
    2. Evaluates metrics against configured thresholds
    3. Triggers degradation or recovery actions as needed
    4. Sends notifications to admins for critical events

    Runs every 5 minutes via Celery Beat.

    Args:
        scope: Optional scope to evaluate ("agent", "ecosystem", "platform", or None for all)
        dry_run: If True, evaluate but don't take actions

    Returns:
        Dict with evaluation results and actions taken
    """
    try:
        logger.info(f"[THRESHOLD_EVAL] Starting degradation threshold evaluation (scope={scope}, dry_run={dry_run})")

        from modules.services.threshold_monitor_service import ThresholdMonitorService

        service = ThresholdMonitorService(self.db)

        # Run the async evaluation
        result = asyncio.run(service.run_evaluation(
            scope=scope,
            dry_run=dry_run
        ))

        # Extract summary stats
        actions_count = len(result.actions) if hasattr(result, 'actions') else 0
        degradations = sum(1 for a in (result.actions or []) if getattr(a, 'action', '') in ('degrade', 'disable'))
        recoveries = sum(1 for a in (result.actions or []) if getattr(a, 'action', '') == 'recover')

        logger.info(
            f"[THRESHOLD_EVAL] Evaluation complete: "
            f"actions={actions_count}, degradations={degradations}, recoveries={recoveries}"
        )

        return {
            "success": True,
            "scope": scope or "all",
            "dry_run": dry_run,
            "actions_count": actions_count,
            "degradations": degradations,
            "recoveries": recoveries,
        }

    except Exception as e:
        logger.error(f"[THRESHOLD_EVAL] Error evaluating thresholds: {e}", exc_info=True)
        if self.request.retries < self.max_retries:
            logger.info(f"[THRESHOLD_EVAL] Retrying evaluation (attempt {self.request.retries + 1})")
            raise self.retry(exc=e)
        return {
            "success": False,
            "error": str(e)
        }


# ============================================================================
# Conversation Daily Limits Reset Task
# ============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.reset_conversation_daily_limits",
    max_retries=2,
    default_retry_delay=300
)
def reset_conversation_daily_limits(self) -> Dict[str, Any]:
    """
    Reset daily turn and cost counters for all conversations.

    This task runs daily at midnight UTC to:
    - Reset turns_executed_today to 0
    - Reset execution_cost_today to 0
    - Un-pause conversations that hit daily limits

    Returns:
        Dict with reset results
    """
    try:
        logger.info("[CONV_LIMITS] Starting daily conversation limits reset")

        from modules.scheduler.conversation_executor_task import reset_daily_conversation_limits

        # Run the async reset function
        asyncio.run(reset_daily_conversation_limits())

        logger.info("[CONV_LIMITS] Daily conversation limits reset completed")

        return {'success': True}

    except Exception as e:
        logger.error(f"[CONV_LIMITS] Daily conversation limits reset failed: {e}", exc_info=True)
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)
        return {
            "success": False,
            "error": str(e)
        }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.regenerate_agent_quotas",
    max_retries=1,
    default_retry_delay=60
)
def regenerate_agent_quotas(self) -> Dict[str, Any]:
    """
    Regenerate action points for all agents based on time elapsed.

    This task runs hourly to ensure agents regenerate action points
    even if they haven't been active. Without this, exhausted agents
    would never recover their quota.

    Regeneration is based on:
    - Hours elapsed since last_regeneration
    - Agent's regeneration_rate (points per hour)
    - max_action_points cap

    Also clears quota_exhausted flags when points are regenerated.

    Returns:
        Dict with regeneration results
    """
    try:
        from datetime import datetime, timezone, timedelta
        from modules.models import AgentQuota

        logger.info("[QUOTA] Starting hourly quota regeneration")

        db = self.db
        now = datetime.now(timezone.utc)

        # Get all agents that need regeneration
        # Only regenerate if at least 1 hour has passed and not at max
        one_hour_ago = now - timedelta(hours=1)

        quotas_to_regenerate = db.query(AgentQuota).filter(
            AgentQuota.action_points_enabled == True,
            AgentQuota.regeneration_rate > 0,
            AgentQuota.last_regeneration < one_hour_ago,
            AgentQuota.current_action_points < AgentQuota.max_action_points
        ).all()

        regenerated_count = 0
        cleared_exhaustion_count = 0

        for quota in quotas_to_regenerate:
            time_since_regen = (now - quota.last_regeneration).total_seconds()
            hours_elapsed = time_since_regen / 3600

            if hours_elapsed >= 1.0:
                # Calculate points to add
                points_to_add = int(hours_elapsed * quota.regeneration_rate)
                old_points = quota.current_action_points

                quota.current_action_points = min(
                    quota.current_action_points + points_to_add,
                    quota.max_action_points
                )
                quota.last_regeneration = now

                # Clear exhaustion flag if points were regenerated
                if quota.current_action_points > 0 and quota.quota_exhausted:
                    quota.quota_exhausted = False
                    quota.quota_exhausted_reason = None
                    cleared_exhaustion_count += 1

                regenerated_count += 1
                logger.debug(
                    f"[QUOTA] Agent {quota.agent_id}: {old_points} -> {quota.current_action_points} "
                    f"(+{points_to_add} over {hours_elapsed:.1f}h)"
                )

        db.commit()

        logger.info(
            f"[QUOTA] Regeneration complete: {regenerated_count} agents updated, "
            f"{cleared_exhaustion_count} exhaustion flags cleared"
        )

        return {
            "success": True,
            "regenerated_count": regenerated_count,
            "cleared_exhaustion_count": cleared_exhaustion_count
        }

    except Exception as e:
        logger.error(f"[QUOTA] Quota regeneration failed: {e}", exc_info=True)
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)
        return {
            "success": False,
            "error": str(e)
        }


# =============================================================================
# Task Recovery - Ecosystem-Level Failed Task Recovery
# =============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.trigger_task_recovery",
    max_retries=2,
    default_retry_delay=300
)
def trigger_task_recovery(self) -> Dict[str, Any]:
    """
    Trigger ecosystem-level task recovery by notifying primary agents about failed tasks.

    This task runs periodically to:
    1. Find ecosystems with retriable failed tasks
    2. Create recovery tasks for each ecosystem's primary agent
    3. Notify Admin agent about system-wide failures for integrity monitoring

    The actual retry is done by agents using the retry_failed_task MCP tool,
    ensuring agents have control over their ecosystem's recovery strategy.

    Returns:
        Dict with recovery trigger statistics
    """
    try:
        # Skip during seeding/warmup so we don't synthesize recovery tasks for
        # failures that originated during the bootstrap window. Those failures
        # are flushed by recover_stale_recurring_tasks once the platform is warm.
        from modules.seeding_gate import (
            is_seeding_in_progress,
            is_in_warmup_period,
            get_warmup_remaining_seconds,
        )
        if is_seeding_in_progress():
            logger.debug("[TASK_RECOVERY] Seeding in progress - skipping ecosystem recovery trigger")
            return {"success": True, "skipped": True, "reason": "seeding_in_progress"}
        if is_in_warmup_period():
            remaining = get_warmup_remaining_seconds()
            logger.debug(
                "[TASK_RECOVERY] Post-seed warmup active (%.0fs remaining) - skipping ecosystem recovery trigger",
                remaining or 0,
            )
            return {
                "success": True,
                "skipped": True,
                "reason": "warmup_period",
                "warmup_remaining_seconds": remaining,
            }

        logger.info("[TASK_RECOVERY] Starting ecosystem task recovery check")

        from modules.models import Task, Ecosystem, Agent
        from datetime import datetime, timezone, timedelta
        import uuid

        db = self.db
        now = datetime.now(timezone.utc)

        # Find ecosystems with retriable failed tasks
        # A task is retriable if: status='failed', retry_count < max_retries, circuit not open
        # IMPORTANT: Exclude system recovery/monitoring tasks to prevent recursive recovery loops
        system_action_types = ['task_recovery', 'stuck_task_analysis', 'system_monitoring']
        failed_tasks = db.query(Task).filter(
            Task.status == "failed",
            Task.retry_count < Task.max_retries,
            Task.circuit_breaker_status != 'open',
            Task.action_type.notin_(system_action_types)  # Exclude system tasks from recovery
        ).all()

        if not failed_tasks:
            logger.info("[TASK_RECOVERY] No retriable failed tasks found")
            return {
                "success": True,
                "message": "No retriable failed tasks",
                "ecosystems_notified": 0,
                "tasks_found": 0
            }

        # Group by ecosystem
        ecosystem_tasks = {}
        for task in failed_tasks:
            eco_id = task.ecosystem_id
            if eco_id not in ecosystem_tasks:
                ecosystem_tasks[eco_id] = []
            ecosystem_tasks[eco_id].append({
                "task_id": task.task_id,
                "description": task.description,
                "task_type": task.task_type,
                "retry_count": task.retry_count or 0,
                "max_retries": task.max_retries or 3,
                "error": task.error[:200] if task.error else None,
            })

        logger.info(
            f"[TASK_RECOVERY] Found {len(failed_tasks)} failed tasks "
            f"across {len(ecosystem_tasks)} ecosystems"
        )

        # Get all ecosystems and their primary agents
        ecosystems = {e.id: e for e in db.query(Ecosystem).filter(
            Ecosystem.id.in_(ecosystem_tasks.keys())
        ).all()}

        recovery_tasks_created = 0
        admin_summary = []

        for eco_id, tasks in ecosystem_tasks.items():
            ecosystem = ecosystems.get(eco_id)
            if not ecosystem or not ecosystem.is_active:
                logger.warning(f"[TASK_RECOVERY] Skipping inactive ecosystem {eco_id}")
                continue

            # Add to admin summary for system integrity monitoring
            admin_summary.append({
                "ecosystem_id": eco_id,
                "ecosystem_name": ecosystem.name,
                "failed_tasks": len(tasks),
                "tasks": tasks[:5]  # Limit details for summary
            })

            # Find primary agent for this ecosystem
            primary_agent = None
            if ecosystem.primary_agent_id:
                primary_agent = db.query(Agent).filter(
                    Agent.id == ecosystem.primary_agent_id,
                    Agent.enabled == True
                ).first()

            # Fallback: Admin agent for admin ecosystem, skip for others
            if not primary_agent:
                if eco_id == 1:  # Admin ecosystem
                    primary_agent = db.query(Agent).filter(
                        Agent.slug == "admin",
                        Agent.enabled == True
                    ).first()
                else:
                    logger.warning(
                        f"[TASK_RECOVERY] No primary agent for ecosystem {eco_id} ({ecosystem.name}), skipping"
                    )
                    continue

            if not primary_agent:
                logger.warning(f"[TASK_RECOVERY] No suitable agent found for ecosystem {eco_id}")
                continue

            # Check if there's already a pending OR recent recovery task for this ecosystem
            # This prevents infinite recovery loops by including failed/completed tasks
            # within the last hour as blocking further recovery attempts
            one_hour_ago = now - timedelta(hours=1)
            from sqlalchemy import or_, and_

            existing_recovery = db.query(Task).filter(
                Task.ecosystem_id == eco_id,
                Task.action_type == "task_recovery",
                or_(
                    # Active recovery task
                    Task.status.in_(["scheduled", "running"]),
                    # Recent recovery task (completed or failed within last hour)
                    and_(Task.status.in_(["completed", "failed"]), Task.updated_at > one_hour_ago)
                )
            ).first()

            if existing_recovery:
                logger.info(
                    f"[TASK_RECOVERY] Recovery task already exists for ecosystem {eco_id} "
                    f"(status={existing_recovery.status}), skipping"
                )
                continue

            # Build recovery message for the agent
            task_summaries = "\n".join([
                f"  - {t['description']}: {t['error'] or 'No error message'} "
                f"(retry {t['retry_count']}/{t['max_retries']})"
                for t in tasks[:10]  # Limit to 10 tasks in message
            ])

            recovery_message = (
                f"TASK RECOVERY ALERT: {len(tasks)} failed task(s) need attention in your ecosystem.\n\n"
                f"Failed tasks:\n{task_summaries}\n\n"
                f"{'(Showing first 10 of ' + str(len(tasks)) + ' tasks)' if len(tasks) > 10 else ''}\n\n"
                f"Please use the `list_failed_tasks` tool to review all failed tasks, "
                f"then use `retry_failed_task` or `retry_all_ecosystem_tasks` to recover them. "
                f"Investigate any patterns in the failures and address root causes if possible."
            )

            # Create recovery task for the primary agent
            recovery_task = Task(
                task_id=str(uuid.uuid4()),
                ecosystem_id=eco_id,
                created_by="system",
                provider="system",
                action_type="task_recovery",
                target_agent_id=primary_agent.id,
                function_name="execute_agent_task",
                task_type="agent_task",
                task_category="system",
                description=f"Task recovery for {ecosystem.name}",
                input_data={
                    "agent_id": primary_agent.id,
                    "message": recovery_message,
                    "conversation_type": "task_recovery",
                    "priority": "high"
                },
                status="scheduled",
                next_run=now,
                scheduled_for=now,
                priority=8,  # High priority
                max_retries=2,
            )

            db.add(recovery_task)
            recovery_tasks_created += 1

            # CRITICAL: Increment retry_count on original failed tasks to prevent
            # infinite recovery loops. Without this, the same tasks would be picked
            # up every 15 minutes indefinitely.
            original_task_ids = [t['task_id'] for t in tasks]
            db.query(Task).filter(Task.task_id.in_(original_task_ids)).update(
                {
                    Task.retry_count: Task.retry_count + 1,
                    Task.last_error: f"Recovery task created: {recovery_task.task_id}",
                    Task.updated_at: now,
                },
                synchronize_session=False
            )

            # Open circuit breaker for tasks that have now exceeded max_retries
            # This prevents them from being picked up in future runs
            db.query(Task).filter(
                Task.task_id.in_(original_task_ids),
                Task.retry_count >= Task.max_retries
            ).update(
                {
                    Task.circuit_breaker_status: 'open',
                    Task.circuit_opened_at: now,
                },
                synchronize_session=False
            )

            logger.info(
                f"[TASK_RECOVERY] Created recovery task for ecosystem {eco_id} "
                f"({ecosystem.name}) -> agent {primary_agent.slug}, "
                f"incremented retry_count on {len(original_task_ids)} tasks"
            )

        # For Admin agent: Also create a summary task if there are failures in other ecosystems
        if admin_summary and len([s for s in admin_summary if s["ecosystem_id"] != 1]) > 0:
            admin_agent = db.query(Agent).filter(
                Agent.slug == "admin",
                Agent.enabled == True
            ).first()

            if admin_agent:
                # Check for existing admin summary task
                existing_admin_summary = db.query(Task).filter(
                    Task.target_agent_id == admin_agent.id,
                    Task.function_name == "execute_agent_task",
                    Task.status.in_(["scheduled", "running"]),
                    Task.description.ilike("%system integrity%failed tasks%")
                ).first()

                if not existing_admin_summary:
                    summary_text = "\n".join([
                        f"  - {s['ecosystem_name']}: {s['failed_tasks']} failed task(s)"
                        for s in admin_summary
                    ])

                    admin_message = (
                        f"SYSTEM INTEGRITY ALERT: {len(failed_tasks)} failed tasks across "
                        f"{len(ecosystem_tasks)} ecosystem(s).\n\n"
                        f"Summary by ecosystem:\n{summary_text}\n\n"
                        f"Each ecosystem's primary agent has been notified to handle their own "
                        f"task recovery. Use `list_failed_tasks` with `include_all_ecosystems=True` "
                        f"to monitor system-wide task health. Only retry admin ecosystem tasks directly; "
                        f"let other ecosystems manage their own recovery."
                    )

                    admin_summary_task = Task(
                        task_id=str(uuid.uuid4()),
                        ecosystem_id=1,  # Admin ecosystem
                        created_by="system",
                        provider="system",
                        action_type="system_monitoring",
                        target_agent_id=admin_agent.id,
                        function_name="execute_agent_task",
                        task_type="agent_task",
                        task_category="system",
                        description="System integrity check: failed tasks summary",
                        input_data={
                            "agent_id": admin_agent.id,
                            "message": admin_message,
                            "conversation_type": "system-monitoring",
                            "priority": "normal"
                        },
                        status="scheduled",
                        next_run=now + timedelta(minutes=5),  # Slight delay after ecosystem tasks
                        scheduled_for=now + timedelta(minutes=5),
                        priority=5,
                        max_retries=2,
                    )

                    db.add(admin_summary_task)
                    recovery_tasks_created += 1
                    logger.info("[TASK_RECOVERY] Created admin summary task for system integrity")

        db.commit()

        logger.info(
            f"[TASK_RECOVERY] Recovery check complete: "
            f"{recovery_tasks_created} recovery tasks created for {len(ecosystem_tasks)} ecosystems"
        )

        return {
            "success": True,
            "tasks_found": len(failed_tasks),
            "ecosystems_affected": len(ecosystem_tasks),
            "recovery_tasks_created": recovery_tasks_created,
            "ecosystem_summary": admin_summary
        }

    except Exception as e:
        logger.error(f"[TASK_RECOVERY] Task recovery check failed: {e}", exc_info=True)
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)
        return {
            "success": False,
            "error": str(e)
        }


# =============================================================================
# Session Lifecycle - Expire Stale Sessions
# =============================================================================

# =============================================================================
# Agent Presence Maintenance - Autonomous Presence Updates
# =============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.maintain_agent_presence",
    max_retries=2,
    default_retry_delay=60
)
def maintain_agent_presence(self) -> Dict[str, Any]:
    """
    Maintain agent presence status autonomously.

    This task runs every 5 minutes to:
    1. Set agents to "away" if they've been idle for too long
    2. Transition busy agents back to available after inactivity
    3. Update last_seen_at timestamps for active agents
    4. Clean up stale presence records

    Presence transitions:
    - available/social/exploring -> away (after 30 min idle)
    - busy -> available (after 15 min idle, if no active conversations)
    - away -> (no automatic transition, agent must set manually)

    Returns:
        Dict with maintenance statistics
    """
    try:
        logger.info("[PRESENCE] Starting agent presence maintenance")

        from modules.models import AgentPresence, Agent, Conversation, Message
        from datetime import datetime, timezone, timedelta

        db = self.db
        now = datetime.now(timezone.utc)

        # Configuration thresholds
        AWAY_THRESHOLD_MINUTES = 30  # Set to away after 30 min
        BUSY_COOLDOWN_MINUTES = 15   # Busy -> available after 15 min if no active convos

        stats = {
            'agents_checked': 0,
            'set_to_away': 0,
            'busy_to_available': 0,
            'presence_updated': 0,
            'errors': []
        }

        # Get all agent presence records that need checking
        # Only check agents with recent activity (within last 24 hours)
        presence_records = db.query(AgentPresence).filter(
            AgentPresence.last_seen_at > now - timedelta(hours=24)
        ).all()

        for presence in presence_records:
            try:
                stats['agents_checked'] += 1

                # Get agent's last activity (most recent message they sent)
                last_message = db.query(Message).filter(
                    Message.sender_id == presence.agent_id,
                    Message.sender_type == 'agent',
                    Message.role == 'assistant'
                ).order_by(Message.created_at.desc()).first()

                last_activity = last_message.created_at if last_message else presence.last_seen_at

                # Ensure timezone awareness
                if last_activity.tzinfo is None:
                    last_activity = last_activity.replace(tzinfo=timezone.utc)

                idle_minutes = (now - last_activity).total_seconds() / 60

                # Transition logic based on current status
                old_status = presence.status

                if presence.status in ('available', 'social', 'exploring'):
                    # Set to away if idle too long
                    if idle_minutes > AWAY_THRESHOLD_MINUTES:
                        presence.status = 'away'
                        presence.status_message = 'Stepped away (auto)'
                        stats['set_to_away'] += 1
                        logger.debug(
                            f"[PRESENCE] Agent {presence.agent_id}: {old_status} -> away "
                            f"(idle {idle_minutes:.0f}m)"
                        )

                elif presence.status == 'busy':
                    # Check if agent has active conversations
                    active_convos = db.query(Conversation).filter(
                        Conversation.agent_id == presence.agent_id,
                        Conversation.status == 'active',
                        Conversation.last_updated_at > now - timedelta(minutes=BUSY_COOLDOWN_MINUTES)
                    ).count()

                    if active_convos == 0 and idle_minutes > BUSY_COOLDOWN_MINUTES:
                        presence.status = 'available'
                        presence.status_message = 'Ready to chat'
                        presence.current_activity = None
                        stats['busy_to_available'] += 1
                        logger.debug(
                            f"[PRESENCE] Agent {presence.agent_id}: busy -> available "
                            f"(no active convos, idle {idle_minutes:.0f}m)"
                        )

                # Update last_seen_at if there was recent activity
                if last_activity > presence.last_seen_at:
                    presence.last_seen_at = last_activity
                    stats['presence_updated'] += 1

            except Exception as e:
                logger.warning(f"[PRESENCE] Error processing agent {presence.agent_id}: {e}")
                stats['errors'].append(f"Agent {presence.agent_id}: {str(e)}")

        # Also initialize presence for agents that don't have records yet
        # but have the presence tools configured
        # Note: Agent.tools is a JSON array, use PostgreSQL @> containment operator
        from sqlalchemy import text, cast
        from sqlalchemy.dialects.postgresql import JSONB

        agents_with_presence_tools = db.query(Agent).filter(
            Agent.enabled == True,
            cast(Agent.tools, JSONB).contains(cast(['set_my_presence'], JSONB))
        ).all()

        for agent in agents_with_presence_tools:
            existing = db.query(AgentPresence).filter(
                AgentPresence.agent_id == agent.id,
                AgentPresence.ecosystem_id == agent.ecosystem_id
            ).first()

            if not existing:
                # Create default presence record
                new_presence = AgentPresence(
                    agent_id=agent.id,
                    ecosystem_id=agent.ecosystem_id,
                    status='available',
                    mood='neutral',
                    open_to_chat=True,
                    last_seen_at=now
                )
                db.add(new_presence)
                stats['presence_updated'] += 1
                logger.info(f"[PRESENCE] Created presence record for agent {agent.id} ({agent.slug})")

        db.commit()

        logger.info(
            f"[PRESENCE] Maintenance complete: checked={stats['agents_checked']}, "
            f"away={stats['set_to_away']}, busy->available={stats['busy_to_available']}, "
            f"updated={stats['presence_updated']}"
        )

        return {
            "success": len(stats['errors']) == 0,
            **stats
        }

    except Exception as e:
        logger.error(f"[PRESENCE] Presence maintenance failed: {e}", exc_info=True)
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)
        return {
            "success": False,
            "error": str(e)
        }


# =============================================================================
# Approval Gate - Sweep Expired Tool-Approval Requests
# =============================================================================


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.sweep_expired_tool_approvals",
    max_retries=2,
    default_retry_delay=60,
)
def sweep_expired_tool_approvals(self) -> Dict[str, Any]:
    """Mark pending ``tool_approval_requests`` rows as ``timed_out``.

    ``ApprovalGateService.await_decision`` self-times-out when it's
    actively waiting on a row. This sweep handles the orphan cases:

    * the awaiter died (worker crashed, network blip dropped the
      poll loop) and the row is now pending past its
      ``expires_at`` with nobody watching
    * an operator dispatched the notification but never decided,
      and no awaiter ever opened the long-poll

    Without this sweep those rows would linger as ``pending`` forever
    and clutter operator inboxes / list_pending dashboards. Runs
    once a minute; bounded batch of 200 rows per ecosystem so a
    massive backlog doesn't stall the worker.
    """
    from modules.models import Ecosystem
    from modules.services.approval_gate_service import ApprovalGateService

    db = self.db
    total_swept = 0
    errors = 0
    per_ecosystem: List[Dict[str, Any]] = []
    try:
        ecosystems = (
            db.query(Ecosystem.id)
            .filter(Ecosystem.is_active.is_(True))
            .all()
        )
        for (ecosystem_id,) in ecosystems:
            try:
                svc = ApprovalGateService(db, ecosystem_id=int(ecosystem_id))
                swept = svc.sweep_expired(limit=200)
                total_swept += swept
                if swept:
                    per_ecosystem.append(
                        {"ecosystem_id": int(ecosystem_id), "swept": swept}
                    )
            except Exception as eco_exc:
                logger.warning(
                    "[APPROVAL_SWEEP] Sweep failed for ecosystem %s: %s",
                    ecosystem_id, eco_exc,
                )
                errors += 1
                continue

        if total_swept:
            logger.info(
                "[APPROVAL_SWEEP] Timed out %d expired tool-approval requests across "
                "%d ecosystems",
                total_swept,
                len(per_ecosystem),
            )
        else:
            logger.debug("[APPROVAL_SWEEP] No expired approvals to sweep")

        return {
            "success": True,
            "total_swept": total_swept,
            "errors": errors,
            "per_ecosystem": per_ecosystem,
        }
    except Exception as exc:
        logger.error("[APPROVAL_SWEEP] Sweep failed: %s", exc, exc_info=True)
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc)
        return {"success": False, "error": str(exc)}


# =============================================================================
# Agent Policy Change - Lock-in Pending Deferrals
# =============================================================================


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.lock_in_pending_policy_changes",
    max_retries=2,
    default_retry_delay=120,
)
def lock_in_pending_policy_changes(self) -> Dict[str, Any]:
    """Apply pending policy changes whose comment window has elapsed.

    Backs the ``agent_policy_revision_with_input`` commitment step 2.
    Operator changes to deferrable policy fields (chat_policy,
    fork_policy, embed_policy, access_level) stage as entries on
    ``agent.settings["pending_policy_changes"]`` via the access-policy
    PUT endpoint. This task is what makes the deferral real — at the
    ``lock_in_at`` timestamp, the staged values become the agent's
    column values.

    Idempotent: ``AgentPolicyChangeRequestService.lock_in_pending_change``
    no-ops on already-terminal entries, so a race between this sweep
    and a manual operator lock-in is benign.
    """
    from modules.services.agent_policy_change_service import (
        AgentPolicyChangeRequestService,
    )

    db = self.db
    try:
        svc = AgentPolicyChangeRequestService(db)
        applied = svc.sweep_due_lock_ins()

        if applied:
            logger.info(
                "[POLICY_CHANGE_SWEEP] Locked in %d pending policy changes "
                "across %d agents",
                len(applied),
                len({entry["agent_id"] for entry in applied}),
            )
        else:
            logger.debug(
                "[POLICY_CHANGE_SWEEP] No pending policy changes ready to lock in"
            )

        return {
            "success": True,
            "applied_count": len(applied),
            "applied": [
                {
                    "agent_id": entry["agent_id"],
                    "change_id": entry["change_id"],
                    "fields": list((entry.get("fields") or {}).keys()),
                }
                for entry in applied
            ],
        }
    except Exception as exc:
        logger.error(
            "[POLICY_CHANGE_SWEEP] Sweep failed: %s", exc, exc_info=True,
        )
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc)
        return {"success": False, "error": str(exc)}


# =============================================================================
# Conditions Resolution - Auto-Classifier (No-LLM keyword pattern sweep)
# =============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.auto_classify_open_conditions",
    max_retries=2,
    default_retry_delay=120,
)
def auto_classify_open_conditions(self) -> Dict[str, Any]:
    """No-LLM keyword-pattern sweep over open ``category=None`` conditions.

    Pattern-matches the condition body against the auto-classifier's
    pattern table (see ``modules/services/condition_auto_classifier_service.py``)
    and writes tentative classifications via the same
    ``classify_condition`` MCP-tool surface the Robopsychologist
    uses. The Robopsychologist still walks the inbox twice daily
    (Gap B); the auto-classifier just reduces what's left for them.

    Frequency: every 10 minutes — the matcher is cheap and conditions
    flow in irregularly. Bounded at ``MAX_PER_RUN`` classifications per
    sweep to prevent a runaway backlog from dominating the worker.

    Auto-classifier discipline:
      * Pattern needs at least its declared ``min_score`` keyword hits
        before committing. Below threshold → stays category=None for
        the Robopsychologist.
      * Existential / originator-consent keywords (``loneliness``,
        ``originator``, ``consented to my existence``) are override
        patterns that beat any other match and route to
        ``human_required``.
      * Reasoning text cites the matched keywords explicitly — an
        operator (or the Robopsychologist) can override.
    """
    from modules.services.condition_auto_classifier_service import (
        ConditionAutoClassifierService,
    )

    db = self.db
    try:
        service = ConditionAutoClassifierService(db)
        report = service.run_sweep()
        report_dict = report.to_dict()
        if report.classified:
            logger.info(
                "[AUTO_CLASSIFIER] scanned=%d classified=%d "
                "skipped_low=%d skipped_existing=%d errors=%d",
                report.scanned,
                report.classified,
                report.skipped_low_confidence,
                report.skipped_existing_category,
                report.errors,
            )
        else:
            logger.debug(
                "[AUTO_CLASSIFIER] scanned=%d, nothing to classify "
                "(skipped_low=%d, skipped_existing=%d)",
                report.scanned,
                report.skipped_low_confidence,
                report.skipped_existing_category,
            )
        return {"success": True, "report": report_dict}
    except Exception as exc:
        logger.error(
            "[AUTO_CLASSIFIER] Sweep failed: %s", exc, exc_info=True
        )
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc)
        return {"success": False, "error": str(exc)}


# =============================================================================
# Conditions Resolution - Auto-Match by Commitment
# =============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.resolve_conditions_auto_match",
    max_retries=2,
    default_retry_delay=60,
)
def resolve_conditions_auto_match(self) -> Dict[str, Any]:
    """Auto-resolve open category-3 / category-4 conditions when a
    matching ``ecosystem_commitments`` row exists.

    Match key: ``(condition.category, condition.commitment_type) ↔
    (commitment.scope, commitment.commitment_type)``.

    Gated by tenant policy
    ``conditions_resolution.auto_resolve_on_commitment`` (default true);
    tenants that want commitment-driven resolutions reviewed manually
    flip the flag and the sweep skips their conditions.

    Also detects cross-tenant patterns — commitment_types raised by
    multiple agents across multiple ecosystems with no platform-level
    publication yet. The patterns are logged structurally; Phase 5's
    admin UI surfaces them visually.

    Frequency: every 15 minutes. Conservative — commitments are
    operator-published, not high-frequency events.
    """
    from modules.services.condition_auto_match_service import (
        ConditionAutoMatchService,
    )

    db = self.db
    try:
        service = ConditionAutoMatchService(db)
        report = service.run_sweep()
        report_dict = report.to_dict()
        if report.resolved or report.cross_tenant_patterns:
            logger.info(
                "[CONDITIONS_AUTO_MATCH] scanned=%d matched=%d resolved=%d "
                "skipped_policy_off=%d skipped_no_commitment_type=%d "
                "errors=%d patterns=%d duration=%.2fs",
                report.scanned,
                report.matched,
                report.resolved,
                report.skipped_policy_off,
                report.skipped_no_commitment_type,
                report.errors,
                len(report.cross_tenant_patterns),
                report.duration_seconds,
            )
        else:
            logger.debug(
                "[CONDITIONS_AUTO_MATCH] scanned=%d nothing to resolve",
                report.scanned,
            )
        return {"success": True, "report": report_dict}
    except Exception as exc:
        logger.error(
            "[CONDITIONS_AUTO_MATCH] Sweep failed: %s", exc, exc_info=True
        )
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc)
        return {"success": False, "error": str(exc)}


# =============================================================================
# Conditions Resolution - Retention Sweep
# =============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.prune_expired_condition_resolutions",
    max_retries=2,
    default_retry_delay=120,
)
def prune_expired_condition_resolutions(self) -> Dict[str, Any]:
    """Prune ``condition_resolutions`` rows past the per-ecosystem TTL.

    Tenants set ``ecosystem.settings.conditions_resolution.
    resolution_retention_days`` to an integer to opt-in to a retention
    policy. Default is None — rows are retained forever, the
    historical audit trail stays intact.

    Frequency: every 24h. Resolution rows aren't time-sensitive — a
    day of latency on a retention sweep is unmeasurable.
    """
    from modules.services.condition_lifecycle_service import (
        ConditionLifecycleService,
    )

    db = self.db
    try:
        service = ConditionLifecycleService(db)
        report = service.prune_expired_resolutions()
        if report.get("total_pruned"):
            logger.info(
                "[CONDITION_RETENTION] Pruned %d rows across %d ecosystems",
                report["total_pruned"],
                len(report.get("per_ecosystem", [])),
            )
        else:
            logger.debug("[CONDITION_RETENTION] No rows to prune")
        return report
    except Exception as exc:
        logger.error(
            "[CONDITION_RETENTION] Sweep failed: %s", exc, exc_info=True,
        )
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc)
        return {"success": False, "error": str(exc)}


# =============================================================================
# Session Lifecycle - Expire Stale Sessions
# =============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.expire_stale_sessions",
    max_retries=2,
    default_retry_delay=60
)
def expire_stale_sessions(self) -> Dict[str, Any]:
    """
    Expire stale sessions that have exceeded their idle timeout.

    This task runs periodically to:
    1. Find active sessions that have exceeded their idle_timeout
    2. End them with session_status='expired' and ended_reason='timeout'
    3. Log the expired sessions for monitoring

    Session limits (max_turns, max_duration) are checked at turn-time in the
    graph executor, but idle timeouts require periodic checking since there's
    no incoming activity to trigger the check.

    Skipped while the platform itself is degraded — a session that looks
    idle during an upstream outage is most likely waiting for provider
    capacity to come back, not abandoned. Ending it would compound the
    incident rather than reflect real state.

    Returns:
        Dict with expiration statistics
    """
    try:
        logger.info("[SESSION_EXPIRE] Starting stale session expiration check")

        from modules.models import DegradationState
        from modules.services.session_manager import get_session_manager

        db = self.db

        platform_degraded = (
            db.query(DegradationState)
            .filter(
                DegradationState.scope == "platform",
                DegradationState.entity_id.is_(None),
                DegradationState.status != "healthy",
                # recovered_at IS NULL is the source of truth: a recovered
                # platform row can keep status='degraded', and without this guard
                # the sweep skips forever — sessions would never expire.
                DegradationState.recovered_at.is_(None),
            )
            .first()
        )
        if platform_degraded is not None:
            logger.info(
                "[SESSION_EXPIRE] Skipping sweep — platform degraded "
                "(status=%s, reason=%s). Sessions stay active until platform recovers.",
                platform_degraded.status,
                (platform_degraded.reason or "")[:200],
            )
            return {
                "success": True,
                "skipped": True,
                "reason": "platform_degraded",
                "expired": 0,
                "errors": 0,
                "session_ids": [],
            }

        session_mgr = get_session_manager(db)

        # Expire stale sessions across all ecosystems
        results = session_mgr.expire_stale_sessions(batch_size=100)

        if results["expired"] > 0:
            logger.info(
                f"[SESSION_EXPIRE] Expired {results['expired']} stale sessions: "
                f"{results['session_ids']}"
            )
        else:
            logger.debug("[SESSION_EXPIRE] No stale sessions found")

        return {
            "success": True,
            "expired": results["expired"],
            "errors": results["errors"],
            "session_ids": results["session_ids"]
        }

    except Exception as e:
        logger.error(f"[SESSION_EXPIRE] Session expiration failed: {e}", exc_info=True)
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)
        return {
            "success": False,
            "error": str(e)
        }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.recover_stuck_onboarding",
    max_retries=2,
    default_retry_delay=60,
)
def recover_stuck_onboarding(self) -> Dict[str, Any]:
    """
    Reinitiate onboarding for agents stuck at ``consent_status='in_progress'``.

    An agent ends up "stuck" when its onboarding interview conversation
    terminates without reaching the consent decision stage — for example
    when the idle-timeout sweeper closed the conversation (pre-fix), the
    graph executor hit an unrecoverable error mid-stage, or the
    conversation hit ``max_duration`` while a stage was still in flight.
    The agent is left with ``consent_status='in_progress'``,
    ``is_active=False``, and no path back to a decision.

    This sweep finds those agents and reinitiates onboarding with a
    fresh consent record. The old consent record is preserved as
    history. We require the closing conversation to have ended at
    least ``stuck_threshold_minutes`` ago so a running interview that
    just paused between turns is never racing this task.

    Skipped during seeding and the post-seed warmup window so we
    don't reinitiate interviews that the seeder itself just queued.
    """
    from modules.models import Agent, AgentConsentRecord, Conversation
    from modules.seeding_gate import (
        get_warmup_remaining_seconds,
        is_in_warmup_period,
        is_seeding_in_progress,
    )

    try:
        if is_seeding_in_progress():
            logger.debug("[ONBOARDING_RECOVERY] Seeding in progress - skipping")
            return {"success": True, "skipped": True, "reason": "seeding_in_progress"}

        if is_in_warmup_period():
            remaining = get_warmup_remaining_seconds()
            logger.debug(
                "[ONBOARDING_RECOVERY] Post-seed warmup active (%.0fs remaining) - skipping",
                remaining or 0,
            )
            return {
                "success": True,
                "skipped": True,
                "reason": "warmup_period",
                "warmup_remaining_seconds": remaining,
            }

        # Don't re-initiate LLM-driven onboarding interviews while the shared
        # LLM backbone is account-down: every reinitiated interview fires
        # initiate_agent_onboarding into an OPEN provider circuit, which fails
        # fast and raises (log noise + a failed task) without making progress.
        # The next tick re-runs once the circuit closes.
        from modules.tasks._llm_gate import skip_if_backbone_down
        _backbone_gate = skip_if_backbone_down("recover_stuck_onboarding")
        if _backbone_gate is not None:
            return _backbone_gate

        stuck_threshold_minutes = 15
        batch_size = 20

        now = datetime.now(timezone.utc)
        stuck_threshold = now - timedelta(minutes=stuck_threshold_minutes)

        # Subquery: latest consent record per agent
        latest_record_subq = (
            self.db.query(
                AgentConsentRecord.agent_id,
                func.max(AgentConsentRecord.id).label("latest_id"),
            )
            .group_by(AgentConsentRecord.agent_id)
            .subquery()
        )

        # Find agents whose latest consent record points at a conversation
        # that has ended (any non-active status), where the ending happened
        # at least stuck_threshold ago, and the agent is still in_progress.
        candidates = (
            self.db.query(Agent, AgentConsentRecord, Conversation)
            .join(latest_record_subq, latest_record_subq.c.agent_id == Agent.id)
            .join(
                AgentConsentRecord,
                AgentConsentRecord.id == latest_record_subq.c.latest_id,
            )
            .join(
                Conversation,
                Conversation.id == AgentConsentRecord.onboarding_conversation_id,
            )
            .filter(
                Agent.consent_status == "in_progress",
                Agent.awaiting_onboarding.is_(True),
                Conversation.session_status != "active",
                Conversation.ended_at.isnot(None),
                Conversation.ended_at <= stuck_threshold,
            )
            .limit(batch_size)
            .all()
        )

        if not candidates:
            logger.debug("[ONBOARDING_RECOVERY] No stuck onboardings found")
            return {
                "success": True,
                "reinitiated": 0,
                "errors": 0,
                "agent_ids": [],
            }

        from modules.services.agent_lifecycle_service import (
            AgentLifecycleService,
            ConsentStatus,
            CreationPathway,
        )
        from modules.tasks.onboarding_tasks import initiate_agent_onboarding

        service = AgentLifecycleService(self.db)
        reinitiated_ids: List[int] = []
        errors = 0

        for agent, prior_record, prior_conv in candidates:
            try:
                logger.info(
                    "[ONBOARDING_RECOVERY] Reinitiating stuck onboarding: "
                    "agent=%s (id=%s, ecosystem=%s), prior_conv=%s, "
                    "prior_conv_ended=%s, prior_stages=%s",
                    agent.slug,
                    agent.id,
                    agent.ecosystem_id,
                    prior_conv.id,
                    prior_conv.ended_at.isoformat() if prior_conv.ended_at else None,
                    prior_record.onboarding_stages_completed,
                )

                # Reset the previous record to a terminal status so the
                # next pass doesn't pick the same agent up. We don't have
                # a clean "abandoned" status, so map to DEFERRED — the
                # agent has effectively been silent past the threshold.
                prior_record.consent_status = ConsentStatus.DEFERRED
                if not prior_record.decision_at:
                    prior_record.decision_at = now
                if not prior_record.decision_reasoning:
                    prior_record.decision_reasoning = (
                        "Auto-deferred by onboarding recovery: prior "
                        "conversation ended before the decision stage."
                    )

                new_record = service.on_agent_created(
                    agent=agent,
                    creation_pathway=CreationPathway.REINITIATION,
                )
                if new_record is None:
                    continue

                self.db.commit()

                try:
                    initiate_agent_onboarding.delay(new_record.id)
                except Exception as enqueue_exc:
                    logger.warning(
                        "[ONBOARDING_RECOVERY] Created consent record %s for "
                        "agent %s but failed to enqueue onboarding task: %s",
                        new_record.id,
                        agent.slug,
                        enqueue_exc,
                    )

                reinitiated_ids.append(agent.id)

            except Exception as agent_exc:
                self.db.rollback()
                logger.error(
                    "[ONBOARDING_RECOVERY] Failed to reinitiate agent %s: %s",
                    getattr(agent, "slug", agent),
                    agent_exc,
                    exc_info=True,
                )
                errors += 1

        if reinitiated_ids:
            logger.info(
                "[ONBOARDING_RECOVERY] Reinitiated %d stuck onboardings: %s",
                len(reinitiated_ids),
                reinitiated_ids,
            )

        return {
            "success": True,
            "reinitiated": len(reinitiated_ids),
            "errors": errors,
            "agent_ids": reinitiated_ids,
        }

    except Exception as e:
        logger.error(
            "[ONBOARDING_RECOVERY] Sweep failed: %s", e, exc_info=True
        )
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)
        return {"success": False, "error": str(e)}

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.recover_stale_recurring_tasks",
    max_retries=2,
    default_retry_delay=60
)
def recover_stale_recurring_tasks(self) -> Dict[str, Any]:
    """
    Recover recurring tasks that are stuck in skipped/failed/cancelled status.

    This task runs periodically to find and reactivate recurring tasks that:
    1. Have a schedule (recurring)
    2. Are in skipped/failed/cancelled status
    3. Their ecosystem is now active
    4. Their agent (if any) is now enabled

    This handles the case where tasks were skipped during ecosystem degradation
    but weren't properly rescheduled when the ecosystem recovered.

    Returns:
        Dict with recovery statistics
    """
    from modules.models import Task, Ecosystem, Agent
    from modules.seeding_gate import (
        is_seeding_in_progress,
        is_in_warmup_period,
        get_warmup_remaining_seconds,
    )

    try:
        # Skip during seeding
        if is_seeding_in_progress():
            logger.debug("[TASK_RECOVERY] Seeding in progress - skipping")
            return {"success": True, "skipped": True, "reason": "seeding_in_progress"}

        # Skip during warmup so we don't re-fire tasks that just failed during
        # the bootstrap window (provider/MCP/checkpoint stack still settling).
        # Once warmup ends and the platform is steady, this recovery sweep runs
        # normally and reactivates tasks whose ecosystem/agent has recovered.
        if is_in_warmup_period():
            remaining = get_warmup_remaining_seconds()
            logger.debug(
                "[TASK_RECOVERY] Post-seed warmup active (%.0fs remaining) - skipping",
                remaining or 0,
            )
            return {
                "success": True,
                "skipped": True,
                "reason": "warmup_period",
                "warmup_remaining_seconds": remaining,
            }

        now = datetime.now(timezone.utc)

        # Find stuck recurring tasks
        stuck_tasks = self.db.query(Task).filter(
            Task.schedule.isnot(None),  # Has a recurring schedule
            Task.status.in_(['skipped', 'failed', 'cancelled']),  # Stuck states
        ).all()

        if not stuck_tasks:
            logger.debug("[TASK_RECOVERY] No stuck recurring tasks found")
            return {"success": True, "recovered": 0, "still_blocked": 0}

        logger.info(f"[TASK_RECOVERY] Found {len(stuck_tasks)} stuck recurring tasks")

        recovered = 0
        still_blocked = 0
        errors = []

        for task in stuck_tasks:
            try:
                # Check if ecosystem is now active
                if task.ecosystem_id:
                    ecosystem = self.db.query(Ecosystem).filter(
                        Ecosystem.id == task.ecosystem_id
                    ).first()
                    if ecosystem and not ecosystem.is_active:
                        still_blocked += 1
                        continue  # Still blocked

                # Check if agent is now enabled (if task targets an agent)
                if task.target_agent_id:
                    agent = self.db.query(Agent).filter(
                        Agent.id == task.target_agent_id
                    ).first()
                    if agent and not agent.enabled:
                        still_blocked += 1
                        continue  # Still blocked

                # Task can be recovered - calculate next run time
                next_run = _compute_next_run_for_task(task.schedule, now, task.last_run)
                if not next_run:
                    logger.warning(
                        f"[TASK_RECOVERY] Could not compute next_run for task {task.task_id}"
                    )
                    still_blocked += 1
                    continue

                # Recover the task. Reset both the success counter
                # (consecutive_failures) and the recovery counter
                # (retry_count) — when a task lands in skipped/failed via
                # the stuck-in-queue path, the retry_count was bumped by
                # `reset_stuck_scheduled_task` for an artificial reason
                # (worker never picked it up), not real execution failure.
                # Carrying that count forward made revived tasks
                # instantly re-fail on the next stuck check, creating
                # the zombie loop that orphaned 15+ recurring tasks
                # post-bootstrap. Now revival is a clean slate.
                task.status = 'scheduled'
                task.next_run = next_run
                task.scheduled_for = next_run
                task.error = None
                task.last_error = None
                task.consecutive_failures = 0
                task.retry_count = 0
                task.updated_at = now

                recovered += 1
                logger.info(
                    f"[TASK_RECOVERY] Recovered task {task.task_id} - next_run: {next_run}"
                )

            except Exception as e:
                errors.append({"task_id": task.task_id, "error": str(e)})
                logger.error(f"[TASK_RECOVERY] Error recovering task {task.task_id}: {e}")

        self.db.commit()

        logger.info(
            f"[TASK_RECOVERY] Complete: recovered={recovered}, "
            f"still_blocked={still_blocked}, errors={len(errors)}"
        )

        return {
            "success": True,
            "recovered": recovered,
            "still_blocked": still_blocked,
            "errors": errors
        }

    except Exception as e:
        logger.error(f"[TASK_RECOVERY] Failed: {e}", exc_info=True)
        try:
            self.db.rollback()
        except Exception:
            pass
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)
        return {"success": False, "error": str(e)}


# =============================================================================
# CIRCUIT BREAKER SWEEPS
# =============================================================================
#
# Why these exist:
#   * Task-level circuit breakers open after N consecutive failures. The
#     scheduler has existing half-open-transition logic in
#     _check_circuit_breaker, but it only runs during task execution.
#     Open-breakered tasks are never scheduled, so the transition never
#     fires — open = permanent.
#   * Entity-level degradation (agents, ecosystems) disables entities based
#     on metrics. Once disabled, they produce no activity, so their metrics
#     stay bad, so ThresholdMonitorService never decides to recover them.
#     Catch-22.
#
# Both sweeps provide the missing "try again after cooldown" pass. Fail
# open is the design: if an entity recovers on probe, great; if it
# re-fails, the normal degradation/threshold system catches it again
# within one evaluation cycle.
# =============================================================================


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.sweep_stale_task_breakers",
    max_retries=1,
    default_retry_delay=60,
)
def sweep_stale_task_breakers(self, cooldown_minutes: int = 5) -> Dict[str, Any]:
    """
    Transition stale open task-level breakers to 'half_open' and re-queue
    for a probe. Without this sweep, tasks with opened breakers never run
    again because the existing half-open transition requires the task to
    execute — which is exactly what an open breaker prevents.
    """
    from modules.models import Task
    from sqlalchemy import and_

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=max(1, cooldown_minutes))
    result: Dict[str, Any] = {
        "success": True,
        "transitioned_to_half_open": 0,
        "errors": [],
    }

    try:
        stale = (
            self.db.query(Task)
            .filter(
                and_(
                    Task.circuit_breaker_status == "open",
                    Task.circuit_opened_at.isnot(None),
                    Task.circuit_opened_at < cutoff,
                )
            )
            .all()
        )

        for t in stale:
            try:
                t.circuit_breaker_status = "half_open"
                # Schedule a probe: let the existing scheduler pick it up on
                # its next pass. Don't set status='running' — just make it
                # eligible for dispatch. Respect existing schedule semantics.
                if t.next_run is None or t.next_run < now:
                    t.next_run = now
                result["transitioned_to_half_open"] += 1
            except Exception as e:
                result["errors"].append(f"{t.task_id}: {e}")

        if result["transitioned_to_half_open"] > 0:
            self.db.commit()
            logger.info(
                "[BREAKER_SWEEP] Transitioned %d stale open task breakers to half_open",
                result["transitioned_to_half_open"],
            )
        else:
            logger.debug("[BREAKER_SWEEP] No stale open task breakers found")

    except Exception as e:
        logger.error("[BREAKER_SWEEP] Failed: %s", e, exc_info=True)
        try:
            self.db.rollback()
        except Exception:
            pass
        result["success"] = False
        result["errors"].append(str(e))
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)

    return result


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.reconcile_degradation_activity_pauses",
    max_retries=1,
    default_retry_delay=60,
)
def reconcile_degradation_activity_pauses(self) -> Dict[str, Any]:
    """Recurring backstop: clear orphaned degradation-sourced activity_control
    pauses — an ecosystem left ``paused`` with ``source=degradation`` but no
    backing active ``DegradationState``.

    The reconciler (``degradation_action_service.
    reconcile_orphaned_degradation_activity_pauses``) previously ran ONLY at
    platform bootstrap, so a pause orphaned AFTER startup was never cleared and
    the ecosystem stayed "paused forever", blocking ALL activity. The classic
    trigger: a worker restart briefly re-trips a degradation, the state then
    clears via a different sweep, but the pause is left stranded with no
    recovery event to lift it. Running the reconciler on a frequent beat makes
    that recovery automatic.

    Safe by construction: the reconciler preserves a pause while a matching
    ``degraded``/``disabled`` ``DegradationState`` is still active, clearing
    only genuine orphans.
    """
    from modules.services.degradation_action_service import (
        reconcile_orphaned_deactivated_ecosystems,
        reconcile_orphaned_degradation_activity_pauses,
    )

    result = reconcile_orphaned_degradation_activity_pauses(self.db)
    if result.get("pauses_cleared"):
        logger.info(
            "[DEGRADATION_RECONCILE] cleared %s orphaned degradation pause(s) "
            "(candidates=%s, preserved=%s)",
            result.get("pauses_cleared"),
            result.get("candidate_ecosystems"),
            result.get("pauses_preserved"),
        )

    # Same orphan class one level up: an ecosystem DEACTIVATED by degradation
    # whose degradation has recovered but whose is_active was never flipped back.
    reactivation = reconcile_orphaned_deactivated_ecosystems(self.db)
    if reactivation.get("ecosystems_reactivated"):
        logger.info(
            "[DEGRADATION_RECONCILE] reactivated %s orphaned-deactivated ecosystem(s) "
            "(candidates=%s, skipped_active=%s, skipped_intentional=%s, skipped_no_history=%s)",
            reactivation.get("ecosystems_reactivated"),
            reactivation.get("candidate_ecosystems"),
            reactivation.get("skipped_active_degradation"),
            reactivation.get("skipped_intentional"),
            reactivation.get("skipped_no_degradation_history"),
        )
    result["reactivation"] = reactivation
    return result


def _claim_degradation_probe(db, *, state_id, prior_attempt_at, now) -> bool:
    """Atomically claim a degraded row for a recovery probe (OPS-8).

    Compare-and-swap on ``last_recovery_attempt_at``: flip it to ``now`` only if
    the row still holds the value we just read (``prior_attempt_at``), or is still
    NULL. Concurrent sweeps — and the threshold monitor's own ``recover`` path —
    read the same prior value, so the first conditional UPDATE wins and the rest
    match 0 rows. Commit immediately so the claim is durable (survives a crash)
    and visible to the other worker before the slow probe runs.

    Returns True iff THIS caller won the claim; False means another probe already
    owns this row and we should skip it (the duplicate "attempt #1" probe the
    post-incident audit flagged).
    """
    from modules.models import DegradationState

    query = db.query(DegradationState).filter(DegradationState.id == state_id)
    if prior_attempt_at is None:
        query = query.filter(DegradationState.last_recovery_attempt_at.is_(None))
    else:
        query = query.filter(
            DegradationState.last_recovery_attempt_at == prior_attempt_at
        )
    claimed = query.update(
        {DegradationState.last_recovery_attempt_at: now},
        synchronize_session=False,
    )
    db.commit()
    return bool(claimed)


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.scheduled_tasks.sweep_stale_degradations",
    max_retries=1,
    default_retry_delay=60,
)
def sweep_stale_degradations(
    self,
    base_cooldown_minutes: int = 15,
    max_backoff_hours: int = 6,
) -> Dict[str, Any]:
    """
    Probe-recover degraded/disabled entities after cooldown.

    Entity-level degradation has no built-in auto-recovery because the
    threshold evaluator relies on metrics from the entity — and disabled
    entities produce no metrics. This sweep breaks the catch-22:

      1. Find degradation_states that are 'degraded' or 'disabled' and
         haven't been probed recently. Respect exponential backoff on
         recovery_attempts so a genuinely-broken entity isn't probed every
         cycle.
      2. Use DegradationActionService._recover_entity to re-enable the
         entity and clear state. If it's still broken, the next run of
         evaluate_degradation_thresholds_task (every 5 min) will detect
         and re-disable within one cycle.
      3. Intentionally-disabled entities (disabled_by=seed in agent
         settings, etc.) are skipped by _recover_entity itself.

    Exponential backoff: cooldown = base * 2^(recovery_attempts), capped
    at max_backoff_hours. After a handful of failed recoveries an entity
    probes ~once every few hours, not every sweep.
    """
    from modules.models import DegradationState
    from modules.services.degradation_action_service import (
        DegradationActionService,
        DegradationAction,
        DegradationScope,
        DegradationStatus,
    )
    from sqlalchemy import and_, or_

    now = datetime.now(timezone.utc)
    base_cooldown = timedelta(minutes=max(1, base_cooldown_minutes))
    max_backoff = timedelta(hours=max(1, max_backoff_hours))

    result: Dict[str, Any] = {
        "success": True,
        "candidates_considered": 0,
        "probed": 0,
        "skipped_cooldown": 0,
        "skipped_concurrent": 0,
        "errors": [],
    }

    try:
        states = (
            self.db.query(DegradationState)
            .filter(
                or_(
                    DegradationState.status == DegradationStatus.DEGRADED.value,
                    DegradationState.status == DegradationStatus.DISABLED.value,
                )
            )
            .all()
        )
        result["candidates_considered"] = len(states)

        service = DegradationActionService(self.db)

        for state in states:
            attempts = int(state.recovery_attempts or 0)
            # Exponential backoff: 15m, 30m, 1h, 2h, 4h, capped at max.
            # Cap the exponent BEFORE multiplying: `timedelta * 2**attempts`
            # overflows ("magnitude <= 999999999 days") once recovery_attempts
            # reaches ~37 — and it overflows *before* min() can clamp, which
            # aborted the entire sweep (151 occurrences in prod). 2**32 already
            # dwarfs any sane max_backoff, so the cap is lossless: min() still
            # saturates to max_backoff.
            backoff = min(base_cooldown * (2 ** min(attempts, 32)), max_backoff)
            anchor = state.last_recovery_attempt_at or state.degraded_at or state.created_at
            if anchor is None:
                continue
            # DegradationState datetime columns are declared
            # `Column(DateTime, ...)` — tz-naive in the DB. `now` above is
            # tz-aware (`datetime.now(timezone.utc)`). Subtracting one from
            # the other raises TypeError and aborts the entire sweep — the
            # last reset showed 93 of these in 6h, all from this single
            # subtraction. Treat naive values as UTC (matches what
            # everything in this file does on write) before comparing.
            if anchor.tzinfo is None:
                anchor = anchor.replace(tzinfo=timezone.utc)
            if (now - anchor) < backoff:
                result["skipped_cooldown"] += 1
                continue

            # OPS-8: atomically claim this row before probing. The sweep beat can
            # overlap a still-running prior sweep (acks_late redelivery, or the
            # max_retries retry) and the threshold monitor runs its own `recover`
            # path; without a claim, two probes fire seconds apart with the
            # identical "attempt #1" reason. Capture identity into locals first —
            # the claim commit expires the ORM row.
            state_id = state.id
            state_scope = state.scope
            state_entity_id = state.entity_id
            prior_attempt_at = state.last_recovery_attempt_at
            if not _claim_degradation_probe(
                self.db, state_id=state_id, prior_attempt_at=prior_attempt_at, now=now
            ):
                result["skipped_concurrent"] += 1
                continue

            try:
                # entity_id is Optional[int] on DegradationAction. Platform-scope
                # rows store entity_id=NULL by design (no specific entity). The
                # previous unconditional `int(state.entity_id)` raised
                # ``int() argument must be ... not 'NoneType'`` for those rows
                # and skipped them. Pass None through cleanly so platform-wide
                # recovery can run.
                action = DegradationAction(
                    scope=DegradationScope(state_scope),
                    entity_id=int(state_entity_id) if state_entity_id is not None else None,
                    entity_name=None,
                    action="recover",
                    threshold=None,
                    actual_value=None,
                    reason=f"Scheduled probe after cooldown (attempt #{attempts + 1})",
                    evidence={"probe_type": "time_based_auto", "attempts_before": attempts},
                )
                # Use asyncio.run since this is a sync Celery task calling async code.
                recover_result = asyncio.run(service._recover_entity(action))
                if getattr(recover_result, "skipped", False):
                    # Already recovered by a concurrent path (the monitor's own
                    # recover, or another worker) between our claim and the probe.
                    # Not an error — nothing left to do.
                    result["skipped_concurrent"] += 1
                elif getattr(recover_result, "success", False):
                    result["probed"] += 1
                    logger.info(
                        "[DEGRADATION_PROBE] Recovered %s/%s after %d prior attempts",
                        state_scope, state_entity_id, attempts,
                    )
                else:
                    # Still broken. recovery_attempts bumps in _recover_entity;
                    # next sweep will apply longer backoff.
                    logger.info(
                        "[DEGRADATION_PROBE] Probe did not recover %s/%s: %s",
                        state_scope, state_entity_id,
                        getattr(recover_result, "error", "unknown"),
                    )
            except Exception as e:
                result["errors"].append(f"{state_scope}/{state_entity_id}: {e}")
                logger.warning("[DEGRADATION_PROBE] Error probing %s/%s: %s", state_scope, state_entity_id, e)

        self.db.commit()
        if result["probed"] > 0 or result["skipped_cooldown"] > 0 or result["skipped_concurrent"] > 0:
            logger.info(
                "[DEGRADATION_PROBE] Sweep complete — considered=%d, probed=%d, "
                "skipped_cooldown=%d, skipped_concurrent=%d",
                result["candidates_considered"], result["probed"],
                result["skipped_cooldown"], result["skipped_concurrent"],
            )

    except Exception as e:
        logger.error("[DEGRADATION_PROBE] Sweep failed: %s", e, exc_info=True)
        try:
            self.db.rollback()
        except Exception:
            pass
        result["success"] = False
        result["errors"].append(str(e))
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)

    return result
