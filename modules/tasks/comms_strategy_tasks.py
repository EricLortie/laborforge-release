"""
Scheduled tasks for launch communications strategy evaluation.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask, acquire_task_lock, release_task_lock

logger = logging.getLogger(__name__)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.comms_strategy_tasks.run_due_comms_strategies",
    max_retries=1,
    soft_time_limit=120,
    time_limit=180,
)
def run_due_comms_strategies(
    self,
    ecosystem_ids: Optional[List[int]] = None,
    dispatch: bool = True,
) -> Dict[str, Any]:
    """
    Evaluate communications strategies and queue direct/workflow execution for due lanes.

    Skips during/right-after reset so dispatch attempts don't race the workflow
    seeder (which caused "Workflow 'scheduled-digest-fanout' not found" spam on
    earlier resets).
    """
    # Seeding-gate first — database may not yet have all comms workflows.
    try:
        from modules.seeding_gate import is_seeding_in_progress, is_in_warmup_period
        if is_seeding_in_progress():
            logger.info("[COMMS] Skipping strategy run: database seeding in progress")
            return {"skipped": True, "reason": "seeding_in_progress"}
        if is_in_warmup_period():
            logger.info("[COMMS] Skipping strategy run: post-seed warmup period")
            return {"skipped": True, "reason": "in_warmup"}
    except Exception as gate_err:
        # If the gate module itself fails, don't block — fall through.
        logger.debug("[COMMS] Seeding gate check failed (non-fatal): %s", gate_err)

    lock_acquired, lock_key = acquire_task_lock("comms_strategy_runner", ttl=240)
    if not lock_acquired:
        logger.info("[COMMS] Strategy runner already active, skipping")
        return {"skipped": True, "reason": "lock_held"}

    try:
        from modules.services.comms_strategy_service import CommsStrategyService

        service = CommsStrategyService(self.db)
        result = asyncio.run(
            service.run_due_strategies(
                ecosystem_ids=ecosystem_ids,
                dispatch=dispatch,
            )
        )
        logger.info("[COMMS] Evaluated communications strategies: %s results", result.get("result_count", 0))
        return result
    finally:
        release_task_lock(lock_key)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.comms_strategy_tasks.preview_due_comms_strategies",
    max_retries=0,
    soft_time_limit=60,
    time_limit=90,
)
def preview_due_comms_strategies(
    self,
    ecosystem_id: int,
) -> Dict[str, Any]:
    """Preview due strategy intents for a single ecosystem without dispatching them."""
    from modules.services.comms_strategy_service import CommsStrategyService

    service = CommsStrategyService(self.db)
    return service.preview_due_intents(ecosystem_id=ecosystem_id)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.comms_strategy_tasks.dispatch_event_driven_comms",
    max_retries=2,
    default_retry_delay=30,
    soft_time_limit=60,
    time_limit=90,
)
def dispatch_event_driven_comms(self, event_id: int) -> Dict[str, Any]:
    """Fire transition-driven comms lanes for one DegradationEvent.

    Enqueued by `DegradationActionService._record_event` immediately after
    a degradation transition is recorded. Replaces the prior pattern where
    `event_or_threshold` lanes fired on every 15-min cadence cycle while a
    state was active — which produced 700+ rows per lane during a single
    flap day. Now we fire once on the actual transition.

    Idempotency: the comms_strategy_dispatch_log unique constraint on
    (ecosystem_id, lane_key, window_key) prevents duplicate dispatches if
    this task is retried or the same event is re-enqueued.
    """
    # Seeding/warmup gates: don't fire transition lanes during reset windows.
    try:
        from modules.seeding_gate import is_seeding_in_progress, is_in_warmup_period
        if is_seeding_in_progress():
            logger.info("[COMMS_EVENT] Skipping event %s: seeding in progress", event_id)
            return {"skipped": True, "reason": "seeding_in_progress", "event_id": event_id}
        if is_in_warmup_period():
            logger.info("[COMMS_EVENT] Skipping event %s: post-seed warmup", event_id)
            return {"skipped": True, "reason": "in_warmup", "event_id": event_id}
    except Exception as gate_err:
        logger.debug("[COMMS_EVENT] Gate check failed (non-fatal): %s", gate_err)

    from modules.models import DegradationEvent
    from modules.services.comms_strategy_service import CommsStrategyService

    event = self.db.query(DegradationEvent).filter(DegradationEvent.id == event_id).first()
    if not event:
        logger.warning("[COMMS_EVENT] DegradationEvent %s not found; nothing to dispatch", event_id)
        return {"skipped": True, "reason": "event_not_found", "event_id": event_id}

    service = CommsStrategyService(self.db)
    try:
        result = asyncio.run(service.dispatch_for_event(event))
        logger.info(
            "[COMMS_EVENT] Event %s (%s/%s): dispatched=%s, evaluated=%s",
            event_id,
            event.scope,
            event.event_type,
            result.get("lanes_dispatched", 0),
            result.get("ecosystems_evaluated", 0),
        )
        return result
    except Exception as exc:
        # Clear any failed-transaction state on the shared task session before
        # retry. The base `DatabaseTask.after_return` also rolls back on the
        # way out, but doing it here means the retry attempt picks up a clean
        # connection rather than inheriting PendingRollbackError state from
        # the partially-completed dispatch fanout above.
        try:
            self.db.rollback()
        except Exception as rollback_exc:
            logger.debug(
                "[COMMS_EVENT] Rollback before retry raised (continuing): %s",
                rollback_exc,
            )
        logger.error(
            "[COMMS_EVENT] Failed to dispatch for event %s: %s", event_id, exc, exc_info=True
        )
        # Retry: transient DB / provider issues should self-heal. After
        # max_retries, the failure is logged but doesn't crash the
        # threshold monitor that enqueued us.
        raise self.retry(exc=exc)
