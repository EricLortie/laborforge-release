"""Unit tests for EventBusErrorHandler off-loop scheduling.

Regression: the no-running-loop fallback used to call ``asyncio.create_task()``
after creating (but never running) a fresh loop. ``create_task`` needs a
*running* loop, so it raised "no running event loop" for every WARNING+ logged
from a thread without a loop (e.g. the OpenTelemetry OTLP exporter's gRPC
thread) — silently dropping the monitoring event AND printing a stderr line
each time (a flood whenever the exporter could not reach Phoenix).

These tests lock in the fixed behavior:
  * off-loop with no captured main loop drops quietly (no raise, no stderr),
  * off-loop WITH a captured running main loop delivers via that loop,
  * on-loop emits schedule on the running loop.
"""
import asyncio
import contextlib
import io
import logging
import threading

from modules.monitoring.event_bus import event_bus
from modules.log_handlers.event_bus_handler import EventBusErrorHandler


def _record(level: int = logging.ERROR, msg: str = "boom") -> logging.LogRecord:
    return logging.LogRecord(
        name="test.event_bus_handler",
        level=level,
        pathname=__file__,
        lineno=1,
        msg=msg,
        args=(),
        exc_info=None,
    )


def test_offloop_without_main_loop_drops_quietly(monkeypatch):
    published = []

    async def fake_publish(event):
        published.append(event)

    monkeypatch.setattr(event_bus, "publish", fake_publish)

    handler = EventBusErrorHandler()
    handler._main_loop = None  # simulate "no loop ever captured"

    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        handler.emit(_record())  # must not raise

    captured = err.getvalue()
    assert "no running event loop" not in captured
    assert "Failed to emit to event bus" not in captured
    assert published == []  # dropped, not crashed


def test_offloop_with_main_loop_delivers(monkeypatch):
    delivered = threading.Event()
    published = []

    async def fake_publish(event):
        published.append(event)
        delivered.set()

    monkeypatch.setattr(event_bus, "publish", fake_publish)

    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    try:
        handler = EventBusErrorHandler()
        handler._main_loop = loop  # captured, running, on another thread

        # Emitted from this (loop-less) thread → must hand off to `loop`.
        handler.emit(_record())

        assert delivered.wait(timeout=2.0), "publish was not scheduled on the main loop"
        assert len(published) == 1
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=2.0)
        loop.close()


def test_onloop_schedules_and_captures_loop(monkeypatch):
    published = []

    async def fake_publish(event):
        published.append(event)

    monkeypatch.setattr(event_bus, "publish", fake_publish)

    handler = EventBusErrorHandler()

    async def scenario():
        handler.emit(_record())
        await asyncio.sleep(0.05)  # let the scheduled publish task run

    asyncio.run(scenario())

    assert len(published) == 1
    # The running loop was captured for future cross-thread emits.
    assert handler._main_loop is not None
