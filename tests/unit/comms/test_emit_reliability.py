"""Unit tests for the P0-2 fix: emit tasks must not be GC'd before they run.

Without strong references, ``loop.create_task(coro)`` returns a Task
that the garbage collector can collect before the coroutine ever
executes. Symptom: silent observability loss + Python 3.10+ "Task was
destroyed but it is pending" warnings under load.

The fix lives in ``modules.comms.instrumented_send._emit`` —
in-flight tasks are added to a module-level set and discarded on
completion via ``add_done_callback``.
"""

from __future__ import annotations

import asyncio
import gc
from unittest.mock import MagicMock, patch

import pytest

from modules.comms import instrumented_send as wrapper_mod
from modules.monitoring.event_bus import MonitoringEventType


@pytest.fixture(autouse=True)
def _clear_pending_tasks():
    wrapper_mod._pending_emit_tasks.clear()
    yield
    wrapper_mod._pending_emit_tasks.clear()


@pytest.mark.asyncio
async def test_emit_in_async_context_holds_strong_ref_to_task():
    """When called inside a running loop, _emit creates a task and
    holds a strong reference until the publish completes. Without the
    ref, GC could collect the pending task and the event would silently
    drop."""
    publish_calls = {"n": 0}

    async def slow_publish(event):
        # Yield control so the test can observe the task mid-flight.
        await asyncio.sleep(0)
        publish_calls["n"] += 1

    fake_bus = MagicMock()
    fake_bus.publish = slow_publish

    with patch(
        "modules.comms.instrumented_send.MonitoringEventBus",
        return_value=fake_bus,
    ):
        # Fire 50 emits — under load the GC bug shows up because tasks
        # accumulate then get collected before completing.
        for _ in range(50):
            wrapper_mod._emit(
                event_type=MonitoringEventType.COMMS_SEND_SUCCEEDED,
                ecosystem_id=1, agent_id=None,
                channel="email", provider_name="sendgrid",
                data={},
            )

        # Force a GC cycle while tasks are pending — without the strong
        # ref, this would collect them.
        gc.collect()

        # Drain pending tasks.
        pending = list(wrapper_mod._pending_emit_tasks)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    # All 50 publishes must have run — none silently dropped.
    assert publish_calls["n"] == 50
    # Set should be empty after the done-callback fired.
    assert len(wrapper_mod._pending_emit_tasks) == 0


@pytest.mark.asyncio
async def test_emit_clears_pending_set_via_done_callback():
    """Each completed task must remove itself from the pending set so
    the set doesn't grow unbounded over the lifetime of the worker."""
    async def fast_publish(event):
        return None

    fake_bus = MagicMock()
    fake_bus.publish = fast_publish

    with patch(
        "modules.comms.instrumented_send.MonitoringEventBus",
        return_value=fake_bus,
    ):
        wrapper_mod._emit(
            event_type=MonitoringEventType.COMMS_SEND_SUCCEEDED,
            ecosystem_id=1, agent_id=None,
            channel="email", provider_name="sendgrid",
            data={},
        )
        # Drain the in-flight task.
        pending = list(wrapper_mod._pending_emit_tasks)
        await asyncio.gather(*pending, return_exceptions=True)

    assert len(wrapper_mod._pending_emit_tasks) == 0


def test_emit_in_sync_context_runs_to_completion():
    """When called outside any running loop, _emit must run the publish
    synchronously rather than scheduling-and-leaking. This path is hit
    by the sync wrapper (instrumented_send_sync) and from Celery worker
    handlers."""
    publish_calls = {"n": 0}

    async def publish(event):
        publish_calls["n"] += 1

    fake_bus = MagicMock()
    fake_bus.publish = publish

    with patch(
        "modules.comms.instrumented_send.MonitoringEventBus",
        return_value=fake_bus,
    ):
        wrapper_mod._emit(
            event_type=MonitoringEventType.COMMS_SEND_SUCCEEDED,
            ecosystem_id=1, agent_id=None,
            channel="email", provider_name="sendgrid",
            data={},
        )

    assert publish_calls["n"] == 1


def test_emit_swallows_bus_exceptions():
    """The bus blowing up must never bubble out of _emit — observability
    failures don't break the actual send path."""
    fake_bus = MagicMock()
    fake_bus.publish = MagicMock(side_effect=RuntimeError("bus down"))

    with patch(
        "modules.comms.instrumented_send.MonitoringEventBus",
        return_value=fake_bus,
    ):
        # Must not raise.
        wrapper_mod._emit(
            event_type=MonitoringEventType.COMMS_SEND_SUCCEEDED,
            ecosystem_id=1, agent_id=None,
            channel="email", provider_name="sendgrid",
            data={},
        )
