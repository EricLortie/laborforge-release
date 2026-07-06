"""Unit tests for the activity bus (best-effort, fail-open fan-out)."""
import asyncio

from modules.conversations import stream_events
from modules.conversations.activity_bus import ActivityBus
from modules.redis_pubsub import get_activity_channel


class FakeManager:
    """RedisPubSubManager-like double recording publishes/subscribes."""

    def __init__(self, fail: bool = False):
        self.published = []
        self.subscribed = []
        self._fail = fail

    async def publish(self, channel, message):
        if self._fail:
            raise RuntimeError("redis down")
        self.published.append((channel, message))
        return True

    async def subscribe(self, channel, callback):
        self.subscribed.append((channel, callback))


def _bus_with(manager):
    async def provider():
        return manager

    return ActivityBus(manager_provider=provider)


def _run(coro):
    return asyncio.run(coro)


def test_get_activity_channel_format():
    assert get_activity_channel("s1") == "session:s1:activity"


def test_publish_event_uses_activity_channel():
    mgr = FakeManager()
    bus = _bus_with(mgr)
    ok = _run(bus.publish_event("s1", {"type": "x", "v": 1}))
    assert ok is True
    assert mgr.published == [("session:s1:activity", {"type": "x", "v": 1})]


def test_publish_event_no_manager_is_noop():
    async def provider():
        return None

    bus = ActivityBus(manager_provider=provider)
    assert _run(bus.publish_event("s1", {"type": "x"})) is False


def test_publish_event_swallows_publish_error():
    mgr = FakeManager(fail=True)
    bus = _bus_with(mgr)
    # Must not raise; returns False.
    assert _run(bus.publish_event("s1", {"type": "x"})) is False


def test_publish_event_rejects_bad_input():
    mgr = FakeManager()
    bus = _bus_with(mgr)
    assert _run(bus.publish_event("", {"type": "x"})) is False
    assert _run(bus.publish_event("s1", "not-a-dict")) is False
    assert mgr.published == []


def test_publish_frame_builds_viewport_event():
    mgr = FakeManager()
    bus = _bus_with(mgr)
    _run(bus.publish_frame("s1", "frame://1", width=10, height=20, seq=0))
    assert len(mgr.published) == 1
    channel, ev = mgr.published[0]
    assert channel == "session:s1:activity"
    assert ev["type"] == stream_events.VIEWPORT_FRAME
    assert ev["frame_ref"] == "frame://1"


def test_tap_reyields_all_and_publishes_dict_copies():
    mgr = FakeManager()
    bus = _bus_with(mgr)

    async def source():
        for c in [{"type": "message", "content": "hi"}, {"type": "tool_executing"}, "skip-non-dict"]:
            yield c

    async def collect():
        return [c async for c in bus.tap("s1", source())]

    out = _run(collect())
    # Every chunk re-yielded unchanged, including the non-dict.
    assert out == [{"type": "message", "content": "hi"}, {"type": "tool_executing"}, "skip-non-dict"]
    # Only dict chunks were published to the bus.
    assert [m[1] for m in mgr.published] == [
        {"type": "message", "content": "hi"},
        {"type": "tool_executing"},
    ]


def test_tap_survives_publish_failure():
    mgr = FakeManager(fail=True)
    bus = _bus_with(mgr)

    async def source():
        yield {"type": "message"}
        yield {"type": "end"}

    async def collect():
        return [c async for c in bus.tap("s1", source())]

    out = _run(collect())
    assert out == [{"type": "message"}, {"type": "end"}]  # stream intact despite bus failure


def test_subscribe_registers_callback_on_activity_channel():
    mgr = FakeManager()
    bus = _bus_with(mgr)

    async def cb(_):
        return None

    ok = _run(bus.subscribe("s1", cb))
    assert ok is True
    assert mgr.subscribed and mgr.subscribed[0][0] == "session:s1:activity"


def test_activity_bus_enabled_default_off(monkeypatch):
    from modules.conversations.activity_bus import activity_bus_enabled

    monkeypatch.delenv("LIVE_VIEW_ACTIVITY_BUS", raising=False)
    assert activity_bus_enabled() is False


def test_activity_bus_enabled_truthy_and_falsy(monkeypatch):
    from modules.conversations.activity_bus import activity_bus_enabled

    for v in ["1", "true", "TRUE", "yes", "on"]:
        monkeypatch.setenv("LIVE_VIEW_ACTIVITY_BUS", v)
        assert activity_bus_enabled() is True
    for v in ["", "0", "false", "off", "no", "  "]:
        monkeypatch.setenv("LIVE_VIEW_ACTIVITY_BUS", v)
        assert activity_bus_enabled() is False
