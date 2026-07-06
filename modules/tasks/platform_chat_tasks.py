"""
Celery tasks for the platform chat feature.

Two responsibilities:

  1. ``self_heal_platform_chat`` — hourly idempotent re-seed of the
     admin-ecosystem rooms + re-subscription to MonitoringEventBus.
     Catches the case where:
       - The admin ecosystem was reseeded after the API came up
         (rooms now exist but the bridge subscription went stale);
       - A worker crashed and a new prefork child needs to subscribe;
       - Operator manually deleted/renamed a room and we need to put it
         back. The seeder is additive, so any operator tweaks survive.

  2. ``post_to_platform_chat_task`` — generic Celery wrapper around the
     publisher for code paths that want fire-and-forget posting from a
     beat task or signal handler. Useful when posting inline would block
     the caller (e.g., a request handler) on the DB write.

Both tasks are admin-scoped; they do not take an ecosystem_id parameter.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Optional

from modules.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    name="modules.tasks.platform_chat_tasks.self_heal_platform_chat",
    bind=True,
    max_retries=2,
    default_retry_delay=300,
)
def self_heal_platform_chat(self) -> Dict[str, Any]:
    """Hourly self-heal: re-seed rooms + re-subscribe the bridge.

    Idempotent. Returns the bootstrap summary so the result is visible
    in Flower / Celery result backend.
    """
    try:
        from modules.services.platform_chat.bootstrap import abootstrap_platform_chat

        result = asyncio.run(abootstrap_platform_chat())
        seed = result.get("seed") or {}
        bridge = result.get("bridge") or {}
        logger.info(
            "platform_chat self-heal: rooms_created=%s rooms_existing=%s "
            "participants_added=%s bridge=%s",
            seed.get("rooms_created"),
            seed.get("rooms_existing"),
            seed.get("participants_added"),
            bridge.get("running"),
        )
        return result
    except Exception as e:
        logger.exception("platform_chat self-heal failed: %s", e)
        # Retry once after backoff — transient DB blips shouldn't kill
        # the room reconciliation loop, but we don't want to retry
        # forever on a real config issue.
        try:
            raise self.retry(exc=e)
        except self.MaxRetriesExceededError:
            return {"error": str(e), "retried": False}


@celery_app.task(
    name="modules.tasks.platform_chat_tasks.post_to_platform_chat_task",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
)
def post_to_platform_chat_task(
    self,
    *,
    room: str,
    content: str,
    sender_kind: str = "system",
    sender_id: Optional[int] = None,
    event_type: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    source_ecosystem_id: Optional[int] = None,
    source_agent_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Background-post to a platform chat room.

    Mirrors the signature of ``post_platform_chat_message`` so call sites
    can drop in either function depending on whether they want the post
    inline or off the request thread.
    """
    try:
        from modules.services.platform_chat import post_platform_chat_message

        return post_platform_chat_message(
            room=room,
            content=content,
            sender_kind=sender_kind,  # type: ignore[arg-type]
            sender_id=sender_id,
            event_type=event_type,
            metadata=metadata,
            source_ecosystem_id=source_ecosystem_id,
            source_agent_id=source_agent_id,
        )
    except Exception as e:
        logger.warning("post_to_platform_chat_task failed: %s", e)
        try:
            raise self.retry(exc=e)
        except self.MaxRetriesExceededError:
            return {"error": str(e), "retried": False}


@celery_app.task(
    name="modules.tasks.platform_chat_tasks.emit_test_monitoring_event",
    bind=False,
)
def emit_test_monitoring_event(
    *,
    event_type: str,
    ecosystem_id: Optional[int] = 1,
    agent_id: Optional[int] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Emit a MonitoringEvent from inside a Celery worker process.

    Used by ``tests/smoke_test_platform_chat.py`` to verify the
    MonitoringEventBus → chat bridge end-to-end. The worker process has
    the bridge subscribed (via ``worker_process_init`` in
    ``modules/celery_app.py``); a one-shot ``python tests/...`` subprocess
    does NOT, so emitting from a subprocess never reaches a subscriber.

    Not a feature flag, not used by production code paths — keep it
    narrow. The emitted event runs through the regular routing table,
    rate limiter, and per-event-class burst-coalescing logic, so the
    bridge sees this exactly like any production event.
    """
    import asyncio

    from modules.monitoring.event_bus import (
        MonitoringEvent,
        MonitoringEventType,
        event_bus,
    )

    try:
        et = MonitoringEventType(event_type)
    except ValueError:
        return {"emitted": False, "error": f"unknown event_type: {event_type!r}"}

    event = MonitoringEvent(
        event_type=et,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        data=data or {},
    )

    async def _publish() -> None:
        await event_bus.publish(event)

    asyncio.run(_publish())
    return {"emitted": True, "event_type": event_type}
