"""
Builders for the live agent view (viewport frames, actions, state) and the
``live_viewport`` chat artifact, plus a cadence-driven screencast helper.

Transport-light: builders return plain dicts shaped for the SSE stream and the
activity bus; ``screencast`` drives a screenshot callable at a target fps and
publishes a frame per capture. No DB, no migration — v0 keeps the bus
ephemeral.

See docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Awaitable, Callable, Dict, Optional, Union

from modules.conversations import stream_events

logger = logging.getLogger(__name__)

# Artifact display_type (mirrors DisplayType.LIVE_VIEWPORT in response_schemas
# and 'live_viewport' in frontend/src/types/artifacts.ts).
DISPLAY_TYPE_LIVE_VIEWPORT = "live_viewport"

# Known frame sources (informational; not enforced).
SOURCE_BROWSER = "browser"
SOURCE_COMPUTER = "computer"

# Coarse agent states for AGENT_STATE events.
STATE_WORKING = "working"
STATE_BLOCKED = "blocked"
STATE_WAITING = "waiting"
STATE_DONE = "done"


def _now_ms() -> int:
    return int(time.time() * 1000)


def build_viewport_frame_event(
    session_id: str,
    frame_ref: Any,
    *,
    width: Optional[int] = None,
    height: Optional[int] = None,
    source: str = SOURCE_BROWSER,
    seq: Optional[int] = None,
    ts: Optional[int] = None,
) -> Dict[str, Any]:
    """A single still from the agent's viewport. ``frame_ref`` is a reference
    (URL/blob id), never inline bytes — the hot path stays cheap."""
    return {
        "type": stream_events.VIEWPORT_FRAME,
        "session_id": str(session_id),
        "frame_ref": frame_ref,
        "width": width,
        "height": height,
        "source": source,
        "seq": seq,
        "ts": ts if ts is not None else _now_ms(),
    }


def build_agent_action_event(
    session_id: str,
    action: str,
    *,
    target: Optional[str] = None,
    coords: Optional[Any] = None,
    element: Optional[str] = None,
    ts: Optional[int] = None,
) -> Dict[str, Any]:
    """A discrete action with optional spatial metadata for overlay rendering."""
    return {
        "type": stream_events.AGENT_ACTION,
        "session_id": str(session_id),
        "action": action,
        "target": target,
        "coords": list(coords) if coords is not None else None,
        "element": element,
        "ts": ts if ts is not None else _now_ms(),
    }


def build_agent_state_event(
    session_id: str,
    status: str,
    *,
    detail: Optional[str] = None,
    ts: Optional[int] = None,
) -> Dict[str, Any]:
    """Coarse agent state for watcher cues (working/blocked/waiting/done)."""
    return {
        "type": stream_events.AGENT_STATE,
        "session_id": str(session_id),
        "status": status,
        "detail": detail,
        "ts": ts if ts is not None else _now_ms(),
    }


def build_live_viewport_artifact(
    session_id: str,
    *,
    title: str = "Live agent view",
    source: str = SOURCE_BROWSER,
    description: Optional[str] = None,
    width: Optional[int] = None,
    height: Optional[int] = None,
    artifact_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Build the ``live_viewport`` artifact that tells the frontend a watchable
    session exists. Frames arrive separately as VIEWPORT_FRAME events keyed by
    the same ``session_id``."""
    return {
        "artifact_id": artifact_id or f"live-viewport-{uuid.uuid4().hex[:12]}",
        "display_type": DISPLAY_TYPE_LIVE_VIEWPORT,
        "title": title,
        "description": description,
        "data": {
            "session_id": str(session_id),
            "source": source,
            "width": width,
            "height": height,
        },
    }


# A screenshot source returns a frame reference (sync or async). Returning a
# falsy value skips that tick; raising is logged and skipped.
ScreenshotFn = Callable[[], Union[Any, Awaitable[Any]]]
# A publisher: ``async (session_id, frame_ref, *, source, seq) -> Any`` —
# e.g. ``ActivityBus.publish_frame``.
PublishFn = Callable[..., Awaitable[Any]]
SleepFn = Callable[[float], Awaitable[Any]]


async def _maybe_await(value: Any) -> Any:
    if asyncio.iscoroutine(value):
        return await value
    return value


async def screencast(
    session_id: str,
    screenshot_fn: ScreenshotFn,
    publish: PublishFn,
    *,
    fps: float = 1.0,
    max_frames: Optional[int] = None,
    stop: Optional[Any] = None,
    source: str = SOURCE_BROWSER,
    sleep: Optional[SleepFn] = None,
) -> int:
    """Drive ``screenshot_fn`` at ``fps``, publishing a VIEWPORT_FRAME per
    successful capture.

    Args:
        screenshot_fn: returns a frame reference (sync or async). Falsy =
            skip this tick; exceptions are logged and skipped.
        publish: async ``(session_id, frame_ref, *, source, seq)`` publisher.
        fps: target frames per second (>0; defaults to 1).
        max_frames: stop after this many *published* frames (None = unbounded).
        stop: optional object with ``is_set()`` (e.g. ``asyncio.Event``).
        sleep: injectable async sleep (defaults to ``asyncio.sleep``).

    Returns the number of frames published. Per-frame errors never raise.
    """
    _sleep: SleepFn = sleep or asyncio.sleep
    interval = 1.0 / fps if fps and fps > 0 else 1.0
    published = 0
    seq = 0
    while True:
        if stop is not None and stop.is_set():
            break
        if max_frames is not None and published >= max_frames:
            break
        try:
            frame_ref = await _maybe_await(screenshot_fn())
        except Exception as e:
            logger.debug("screencast screenshot_fn failed for %s: %s", session_id, e)
            frame_ref = None
        if frame_ref:
            try:
                await publish(session_id, frame_ref, source=source, seq=seq)
                published += 1
                seq += 1
            except Exception as e:  # pragma: no cover - publish is best-effort
                logger.debug("screencast publish failed for %s: %s", session_id, e)
        if max_frames is not None and published >= max_frames:
            break
        await _sleep(interval)
    return published
