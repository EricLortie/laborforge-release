"""Unit tests for live-agent-view stream event constants."""
from modules.conversations import stream_events


def test_live_view_event_values():
    assert stream_events.VIEWPORT_FRAME == "viewport_frame"
    assert stream_events.AGENT_ACTION == "agent_action"
    assert stream_events.AGENT_STATE == "agent_state"
    assert stream_events.INTERACTION_REQUEST == "interaction_request"


def test_live_view_events_are_distinct_and_aggregated():
    events = {
        stream_events.VIEWPORT_FRAME,
        stream_events.AGENT_ACTION,
        stream_events.AGENT_STATE,
        stream_events.INTERACTION_REQUEST,
    }
    assert len(events) == 4  # all distinct
    assert stream_events.ALL_LIVE_VIEW_EVENTS == frozenset(events)


def test_live_view_events_not_content_or_lifecycle():
    # Frames/actions must never be mistaken for streamed message text or a
    # terminal lifecycle signal by existing consumers.
    for ev in stream_events.ALL_LIVE_VIEW_EVENTS:
        assert ev not in stream_events.ALL_CONTENT_EVENTS
        assert ev not in stream_events.ALL_LIFECYCLE_EVENTS
