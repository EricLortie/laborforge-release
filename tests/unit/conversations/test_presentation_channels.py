"""Unit tests for the deterministic, fail-closed channel policy gate."""
from modules.conversations import stream_events
from modules.conversations.presentation_channels import (
    Channel,
    ChannelPolicy,
    apply_channel_policy,
    audit_channel,
    end_user_channel,
    operator_channel,
    project_to_channels,
    public_channel,
    with_dropped_fields,
)


def _frame(sensitive: bool = False):
    return {"type": stream_events.VIEWPORT_FRAME, "session_id": "s1", "frame_ref": "f", "sensitive": sensitive}


def _tool_details():
    return {
        "type": stream_events.TOOL_USAGE_DETAILS,
        "tool_name": "browser_click",
        "status": "completed",
        "tool_input": {"selector": "#login"},
        "tool_output": "secret-token-123",
    }


# --- operator: full firehose ----------------------------------------------

def test_operator_sees_frames_sensitive_frames_and_tool_internals():
    ch = operator_channel("s1")
    assert apply_channel_policy(_frame(), ch) is not None
    assert apply_channel_policy(_frame(sensitive=True), ch) is not None
    tool = apply_channel_policy(_tool_details(), ch)
    assert tool is not None and tool.get("tool_output") == "secret-token-123"
    assert apply_channel_policy({"type": stream_events.REASONING, "reasoning": "x"}, ch) is not None


# --- end-user: narration + non-sensitive frames ----------------------------

def test_end_user_blocks_sensitive_frames_but_allows_normal_frames():
    ch = end_user_channel("s1")
    assert apply_channel_policy(_frame(), ch) is not None
    assert apply_channel_policy(_frame(sensitive=True), ch) is None  # fail-closed on sensitive


def test_end_user_suppresses_tool_and_reasoning_events():
    ch = end_user_channel("s1")
    assert apply_channel_policy(_tool_details(), ch) is None
    assert apply_channel_policy({"type": stream_events.REASONING, "reasoning": "x"}, ch) is None
    # but narration passes
    assert apply_channel_policy({"type": stream_events.AGENT_ACTION, "action": "click"}, ch) is not None


# --- public: no pixels, no internals ---------------------------------------

def test_public_blocks_all_frames_and_tools_keeps_narration():
    ch = public_channel("s1")
    assert apply_channel_policy(_frame(), ch) is None
    assert apply_channel_policy(_tool_details(), ch) is None
    assert apply_channel_policy({"type": stream_events.AGENT_STATE, "status": "working"}, ch) is not None


# --- audit: structured record, no pixels -----------------------------------

def test_audit_keeps_tool_internals_and_reasoning_but_no_frames():
    ch = audit_channel("s1")
    assert apply_channel_policy(_frame(), ch) is None  # no pixels in audit
    tool = apply_channel_policy(_tool_details(), ch)
    assert tool is not None and tool.get("tool_output") == "secret-token-123"
    assert apply_channel_policy({"type": stream_events.REASONING, "reasoning": "x"}, ch) is not None


# --- internals stripping (custom channel that allows the type, not internals) --

def test_tool_internals_stripped_when_type_allowed_but_internals_not():
    policy = ChannelPolicy(
        allowed_event_types=frozenset({stream_events.TOOL_USAGE_DETAILS}),
        allow_tool_internals=False,
    )
    ch = Channel("c", "custom", "x", policy)
    out = apply_channel_policy(_tool_details(), ch)
    assert out is not None
    assert "tool_output" not in out and "tool_input" not in out
    assert out["tool_name"] == "browser_click"  # non-internal fields kept


# --- fail-closed behavior ---------------------------------------------------

def test_unknown_type_and_disallowed_type_are_suppressed():
    ch = end_user_channel("s1")
    assert apply_channel_policy({"type": "totally_unknown"}, ch) is None
    assert apply_channel_policy({"type": stream_events.DEBUG_CONTEXT, "x": 1}, ch) is None


def test_empty_policy_channel_sees_nothing():
    ch = Channel("c", "unknown_audience", "x", ChannelPolicy())
    for ev in (_frame(), _tool_details(), {"type": stream_events.AGENT_ACTION, "action": "click"}):
        assert apply_channel_policy(ev, ch) is None


def test_gate_never_raises_on_malformed_input():
    ch = operator_channel("s1")
    assert apply_channel_policy(None, ch) is None  # type: ignore[arg-type]
    assert apply_channel_policy("not-a-dict", ch) is None  # type: ignore[arg-type]
    assert apply_channel_policy({}, ch) is None  # no type
    assert apply_channel_policy({"type": None}, ch) is None


# --- helpers ----------------------------------------------------------------

def test_project_to_channels_returns_only_permitted_channels():
    frame = _frame()
    channels = [operator_channel("s1"), end_user_channel("s1"), public_channel("s1"), audit_channel("s1")]
    out = project_to_channels(frame, channels)
    # operator + end_user may see a (non-sensitive) frame; public + audit may not.
    assert set(out.keys()) == {"s1:operator", "s1:end_user"}


def test_with_dropped_fields_adds_redaction():
    ch = with_dropped_fields(operator_channel("s1"), frozenset({"frame_ref"}))
    out = apply_channel_policy(_frame(), ch)
    assert out is not None and "frame_ref" not in out
    assert out["type"] == stream_events.VIEWPORT_FRAME  # other fields intact
