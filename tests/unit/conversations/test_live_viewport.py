"""Unit tests for live_viewport builders + the screencast cadence helper."""
import asyncio

from modules.conversations import stream_events
from modules.conversations.live_viewport import (
    DISPLAY_TYPE_LIVE_VIEWPORT,
    SOURCE_BROWSER,
    build_agent_action_event,
    build_agent_state_event,
    build_live_viewport_artifact,
    build_viewport_frame_event,
    screencast,
)


def _run(coro):
    return asyncio.run(coro)


# --- builders --------------------------------------------------------------

def test_build_viewport_frame_event_shape():
    ev = build_viewport_frame_event("s1", "frame://abc", width=800, height=600, seq=3, ts=123)
    assert ev["type"] == stream_events.VIEWPORT_FRAME
    assert ev["session_id"] == "s1"
    assert ev["frame_ref"] == "frame://abc"
    assert ev["width"] == 800 and ev["height"] == 600
    assert ev["seq"] == 3 and ev["ts"] == 123
    assert ev["source"] == SOURCE_BROWSER


def test_build_viewport_frame_event_defaults_timestamp():
    ev = build_viewport_frame_event("s1", "f")
    assert isinstance(ev["ts"], int) and ev["ts"] > 0


def test_build_agent_action_event_coords_listified():
    ev = build_agent_action_event("s1", "click", target="Submit", coords=(12, 34), element="#btn")
    assert ev["type"] == stream_events.AGENT_ACTION
    assert ev["action"] == "click"
    assert ev["coords"] == [12, 34]
    assert ev["target"] == "Submit" and ev["element"] == "#btn"


def test_build_agent_state_event_shape():
    ev = build_agent_state_event("s1", "blocked", detail="captcha")
    assert ev["type"] == stream_events.AGENT_STATE
    assert ev["status"] == "blocked" and ev["detail"] == "captcha"


def test_build_live_viewport_artifact_shape():
    art = build_live_viewport_artifact("s1", title="Watch", source="computer")
    assert art["display_type"] == DISPLAY_TYPE_LIVE_VIEWPORT == "live_viewport"
    assert art["title"] == "Watch"
    assert art["data"]["session_id"] == "s1"
    assert art["data"]["source"] == "computer"
    assert art["artifact_id"]


def test_build_live_viewport_artifact_unique_ids():
    a = build_live_viewport_artifact("s1")
    b = build_live_viewport_artifact("s1")
    assert a["artifact_id"] != b["artifact_id"]


# --- screencast ------------------------------------------------------------

def test_screencast_publishes_max_frames_then_stops():
    calls = []

    async def fake_publish(session_id, frame_ref, *, source, seq):
        calls.append((session_id, frame_ref, source, seq))

    async def fake_sleep(_):
        return None

    shots = iter(["f0", "f1", "f2", "f3", "f4"])

    def shot():
        return next(shots, "fX")

    n = _run(screencast("s1", shot, fake_publish, fps=10, max_frames=3, sleep=fake_sleep))
    assert n == 3
    assert [c[1] for c in calls] == ["f0", "f1", "f2"]
    assert [c[3] for c in calls] == [0, 1, 2]  # seq increments per published frame


def test_screencast_skips_failed_and_empty_frames():
    published = []

    async def fake_publish(session_id, frame_ref, *, source, seq):
        published.append(frame_ref)

    async def fake_sleep(_):
        return None

    values = iter([None, "f1", "RAISE", "f2"])

    def shot():
        v = next(values)
        if v == "RAISE":
            raise RuntimeError("boom")
        return v

    n = _run(screencast("s1", shot, fake_publish, fps=10, max_frames=2, sleep=fake_sleep))
    assert n == 2
    assert published == ["f1", "f2"]  # None and the raised tick were skipped


def test_screencast_honors_stop_event():
    class Stop:
        def __init__(self):
            self._n = 0

        def is_set(self):
            self._n += 1
            return self._n > 2  # allow ~2 iterations, then halt

    async def fake_publish(session_id, frame_ref, *, source, seq):
        return None

    async def fake_sleep(_):
        return None

    n = _run(screencast("s1", lambda: "f", fake_publish, fps=10, stop=Stop(), sleep=fake_sleep))
    assert n <= 2
