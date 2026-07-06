"""Celery tasks for the external-comms reliability layer.

Three periodic jobs:

  drain_comms_dlq               — every 5 minutes, retries due DLQ entries.
  comms_health_check_all        — hourly, re-runs the 4-step ProviderValidator
                                  on every enabled CommsProviderInstance.
  reclaim_orphaned_dlq_retries  — hourly, resets rows stuck in 'retrying'
                                  state from a Celery shutdown mid-batch.

All three are channel-agnostic: they dispatch to per-channel retry
handlers / validators registered through the helpers below. Phase 1+
each channel registers its handler; Phase 0 ships the orchestration
with no handlers, so the tasks no-op gracefully on entries for unknown
channels.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Dict, Optional

from modules.celery_app import celery_app
from modules.comms.reliability import DLQEntry, DeadLetterQueue
from modules.database import SessionLocal
from modules.models import CommsProviderInstance

logger = logging.getLogger(__name__)


# ============================================================================
# Channel handler registry — Phase 1+ providers register here.
# ============================================================================


# Retry handler: given the original payload + provider instance, attempt the
# send. Returns (success, error_message). May raise — caller wraps.
RetryHandler = Callable[[DLQEntry], Awaitable[bool]]
_retry_handlers: Dict[str, RetryHandler] = {}


# Health-check handler: given a CommsProviderInstance row, run the
# ProviderValidator and return the resulting state string.
HealthCheckHandler = Callable[[CommsProviderInstance], Awaitable[str]]
_health_handlers: Dict[str, HealthCheckHandler] = {}


def register_retry_handler(channel: str, handler: RetryHandler) -> None:
    """Register a per-channel DLQ retry handler.

    Channels with no handler get a warn log on every drain — the entry stays
    in pending state with retry_count incremented, which is the right
    failure mode (nothing silently lost).
    """
    _retry_handlers[channel] = handler


def register_health_check_handler(channel: str, handler: HealthCheckHandler) -> None:
    """Register a per-channel ProviderValidator runner."""
    _health_handlers[channel] = handler


def _run_async(coro: Awaitable[Any]) -> Any:
    """Run an async coroutine from a Celery worker context.

    Workers don't have a running loop; using ``asyncio.run`` per task keeps
    each task self-contained and avoids loop-binding bugs the platform has
    seen elsewhere (see commit d6d7f846).
    """
    return asyncio.run(coro)  # type: ignore[arg-type]


# ============================================================================
# DLQ drain
# ============================================================================


@celery_app.task(
    name="modules.tasks.comms_tasks.drain_comms_dlq",
    bind=True,
    max_retries=0,
)
def drain_comms_dlq(self, *, batch_size: int = 50) -> Dict[str, int]:
    """Pop due DLQ entries and re-attempt them.

    Returns counts for observability: ``{claimed, resolved, failed,
    no_handler, permanently_failed}``. Per-entry exceptions never abort the
    drain — a bad row gets bumped and the next entry runs.
    """
    db = SessionLocal()
    stats = {
        "claimed": 0, "resolved": 0, "failed": 0,
        "no_handler": 0, "permanently_failed": 0,
    }
    try:
        dlq = DeadLetterQueue(db)
        entries = dlq.claim_due(limit=batch_size)
        stats["claimed"] = len(entries)

        for entry in entries:
            handler = _retry_handlers.get(entry.channel)
            if handler is None:
                stats["no_handler"] += 1
                logger.warning(
                    "[COMMS_DLQ] no retry handler registered for channel %r; "
                    "entry %d will stay pending until handler ships.",
                    entry.channel, entry.id,
                )
                continue

            dlq.mark_retrying(entry.id)
            db.commit()  # release the lock so siblings see the state change

            try:
                success = _run_async(handler(entry))
            except Exception as e:
                logger.exception(
                    "[COMMS_DLQ] retry handler for %s/%s/%d raised",
                    entry.channel, entry.provider_name, entry.id,
                )
                dlq.reschedule_after_failure(entry.id, str(e))
                db.commit()
                stats["failed"] += 1
                if entry.retry_count + 1 >= entry.max_retries:
                    stats["permanently_failed"] += 1
                    _emit_permanent_failure(entry, str(e))
                continue

            if success:
                dlq.mark_resolved(entry.id)
                db.commit()
                stats["resolved"] += 1
            else:
                dlq.reschedule_after_failure(entry.id, "handler returned False")
                db.commit()
                stats["failed"] += 1
                if entry.retry_count + 1 >= entry.max_retries:
                    stats["permanently_failed"] += 1
                    _emit_permanent_failure(entry, "handler returned False")
        return stats
    finally:
        db.close()


def _emit_permanent_failure(entry: DLQEntry, reason: str) -> None:
    """Best-effort emit of COMMS_PERMANENT_FAILURE for ops dashboards.

    Wrapped in try/except so a missing event-bus consumer never breaks the
    drain — observability is downstream of correctness here.
    """
    try:
        from modules.monitoring.event_bus import (
            MonitoringEvent,
            MonitoringEventBus,
            MonitoringEventType,
        )

        evt = MonitoringEvent(
            event_type=MonitoringEventType.COMMS_PERMANENT_FAILURE,
            ecosystem_id=entry.ecosystem_id,
            agent_id=None,
            data={
                "channel": entry.channel,
                "provider_name": entry.provider_name,
                "idempotency_key": entry.idempotency_key,
                "retry_count": entry.retry_count + 1,
                "reason": reason,
            },
        )
        bus = MonitoringEventBus()
        # publish is async; fire-and-forget without awaiting from sync context.
        try:
            asyncio.run(bus.publish(evt))
        except RuntimeError:
            # If a loop is somehow already running in this worker, skip.
            pass
    except Exception:
        logger.exception("[COMMS_DLQ] failed to emit permanent-failure event")


# ============================================================================
# Hourly health check across all enabled provider instances
# ============================================================================


@celery_app.task(
    name="modules.tasks.comms_tasks.comms_health_check_all",
    bind=True,
    max_retries=0,
)
def comms_health_check_all(self) -> Dict[str, int]:
    """Re-validate every enabled CommsProviderInstance.

    Returns ``{checked, healthy, degraded, unreachable, misconfigured,
    no_handler}`` for dashboards.
    """
    db = SessionLocal()
    stats = {
        "checked": 0, "healthy": 0, "degraded": 0,
        "unreachable": 0, "misconfigured": 0, "no_handler": 0,
    }
    try:
        instances = (
            db.query(CommsProviderInstance)
            .filter(CommsProviderInstance.enabled.is_(True))
            .all()
        )
        for inst in instances:
            stats["checked"] += 1
            handler = _health_handlers.get(str(inst.channel))
            if handler is None:
                stats["no_handler"] += 1
                continue
            try:
                state = _run_async(handler(inst))
            except Exception as e:
                logger.exception(
                    "[COMMS_HEALTH] check raised for %s/%s/%s",
                    inst.ecosystem_id, inst.channel, inst.provider_name,
                )
                state = "unreachable"
                inst.last_error = str(e)
            stats[state] = stats.get(state, 0) + 1
        db.commit()
        return stats
    finally:
        db.close()


# ============================================================================
# Orphaned-retrying sweeper (P2-2)
# ============================================================================


@celery_app.task(
    name="modules.tasks.comms_tasks.reclaim_orphaned_dlq_retries",
    bind=True,
    max_retries=0,
)
def reclaim_orphaned_dlq_retries(self, *, stale_after_minutes: int = 30) -> Dict[str, int]:
    """Reset DLQ rows stuck in 'retrying' state back to 'pending'.

    When Celery shuts down mid-batch (deploy, pod eviction, OOM during
    a retry attempt), rows that ``claim_due`` flipped to ``retrying``
    never get the follow-up ``mark_resolved`` / ``mark_permanently_failed``
    call. Without this sweeper, those rows are invisible to future drains
    — the messages sit in limbo forever.

    Runs hourly via Celery beat. Conservative stale threshold of 30
    minutes is well past any legitimate retry attempt (provider timeouts
    max out at a couple of minutes).

    Returns ``{reclaimed: N}`` for telemetry.
    """
    db = SessionLocal()
    try:
        n = DeadLetterQueue(db).reclaim_orphaned_retrying(
            stale_after_minutes=stale_after_minutes,
        )
        db.commit()
        return {"reclaimed": n}
    finally:
        db.close()
