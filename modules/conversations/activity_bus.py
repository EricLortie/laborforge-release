"""
Activity bus — fan-out transport for the live agent view.

The bus is the *source-of-truth* stream for a watchable session: every event
yielded during an agent turn (content, reasoning, tool lifecycle, viewport
frames, actions) can be copied onto a named Redis channel so additional
watchers, the producer agent, and downstream presentation channels can
subscribe without touching the operator's direct SSE path.

v0 is a thin wrapper over ``RedisPubSubManager`` (the existing cross-worker
fan-out substrate). It is **best-effort and fail-open**: if Redis is
unavailable, publishing is a no-op and the direct SSE path is unaffected.
Nothing in the hot path may raise because of the bus.

See docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md.
"""
from __future__ import annotations

import logging
import os
from typing import (
    Any,
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Dict,
    Optional,
)

from modules.redis_pubsub import get_activity_channel

logger = logging.getLogger(__name__)

# An async provider returning a publisher (a RedisPubSubManager-like object
# exposing ``async publish(channel, dict)`` / ``async subscribe(channel, cb)``),
# or None when no transport is available. Injectable for tests.
ManagerProvider = Callable[[], Awaitable[Optional[Any]]]


async def _default_manager_provider() -> Optional[Any]:
    """Resolve the shared Redis pub/sub manager, or None if unavailable."""
    try:
        from modules.redis_pubsub import RedisPubSubManager

        mgr = await RedisPubSubManager.get_instance()
        if await mgr.connect():
            return mgr
        return None
    except Exception as e:  # pragma: no cover - defensive
        logger.debug("ActivityBus: Redis manager unavailable (%s)", e)
        return None


class ActivityBus:
    """Best-effort publish/subscribe for a live-view session's activity."""

    def __init__(self, manager_provider: Optional[ManagerProvider] = None) -> None:
        self._manager_provider: ManagerProvider = (
            manager_provider or _default_manager_provider
        )

    async def _manager(self) -> Optional[Any]:
        try:
            return await self._manager_provider()
        except Exception as e:  # pragma: no cover - defensive
            logger.debug("ActivityBus: manager provider failed (%s)", e)
            return None

    async def publish_event(self, session_id: str, event: Dict[str, Any]) -> bool:
        """Publish one activity event to the session's bus channel.

        Returns True if it reached the bus, False otherwise. **Never raises** —
        a bus failure must not break the turn it is mirroring.
        """
        if not session_id or not isinstance(event, dict):
            return False
        mgr = await self._manager()
        if mgr is None:
            return False
        try:
            return bool(await mgr.publish(get_activity_channel(str(session_id)), event))
        except Exception as e:
            logger.debug("ActivityBus publish failed for %s: %s", session_id, e)
            return False

    async def publish_frame(
        self,
        session_id: str,
        frame_ref: Any,
        *,
        width: Optional[int] = None,
        height: Optional[int] = None,
        source: str = "browser",
        seq: Optional[int] = None,
        ts: Optional[int] = None,
    ) -> bool:
        from modules.conversations.live_viewport import build_viewport_frame_event

        return await self.publish_event(
            session_id,
            build_viewport_frame_event(
                session_id,
                frame_ref,
                width=width,
                height=height,
                source=source,
                seq=seq,
                ts=ts,
            ),
        )

    async def publish_action(
        self,
        session_id: str,
        action: str,
        *,
        target: Optional[str] = None,
        coords: Optional[Any] = None,
        element: Optional[str] = None,
        ts: Optional[int] = None,
    ) -> bool:
        from modules.conversations.live_viewport import build_agent_action_event

        return await self.publish_event(
            session_id,
            build_agent_action_event(
                session_id,
                action,
                target=target,
                coords=coords,
                element=element,
                ts=ts,
            ),
        )

    async def publish_state(
        self,
        session_id: str,
        status: str,
        *,
        detail: Optional[str] = None,
        ts: Optional[int] = None,
    ) -> bool:
        from modules.conversations.live_viewport import build_agent_state_event

        return await self.publish_event(
            session_id,
            build_agent_state_event(session_id, status, detail=detail, ts=ts),
        )

    async def tap(
        self,
        session_id: str,
        source: AsyncIterator[Dict[str, Any]],
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Pass-through wrapper around a turn's chunk iterator.

        Re-yields every chunk unchanged (so the direct operator SSE path is
        byte-for-byte identical) while publishing a copy of each *dict* chunk
        to the bus for fan-out. Best-effort — a publish failure never
        interrupts the stream.
        """
        async for chunk in source:
            try:
                if isinstance(chunk, dict):
                    await self.publish_event(session_id, chunk)
            except Exception as e:  # pragma: no cover - defensive
                logger.debug("ActivityBus tap publish failed: %s", e)
            yield chunk

    async def subscribe(
        self,
        session_id: str,
        callback: Callable[[Dict[str, Any]], Any],
    ) -> bool:
        """Subscribe a callback to a session's activity channel (best-effort)."""
        mgr = await self._manager()
        if mgr is None:
            return False
        try:
            await mgr.subscribe(get_activity_channel(str(session_id)), callback)
            return True
        except Exception as e:
            logger.debug("ActivityBus subscribe failed for %s: %s", session_id, e)
            return False


def activity_bus_enabled() -> bool:
    """Whether the live-view activity tap is active.

    Default **off** so normal chat pays nothing for the bus; the stack/e2e
    (or a future per-tenant setting) opts in via the ``LIVE_VIEW_ACTIVITY_BUS``
    env var.
    """
    return os.getenv("LIVE_VIEW_ACTIVITY_BUS", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


# Module-level singleton used by producers (the SSE tap) and consumers
# (the producer agent / channel subscribers).
activity_bus = ActivityBus()
