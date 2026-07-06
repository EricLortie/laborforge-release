"""Unit tests for public shared conversation message serialization."""

from datetime import datetime, timezone
from types import SimpleNamespace

from modules.api.public.shared_conversation_serialize import (
    build_public_message_payload,
    collect_tool_names,
    enrich_public_conversation_envelope,
    resolve_sender_label,
)


def _msg(**kwargs):
    base = dict(
        id=1,
        role="assistant",
        sender="agent",
        content="hello",
        content_type="text",
        created_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
        tools_used=None,
        tool_usage_details=None,
        tool_calls=None,
        message_metadata=None,
        reasoning_details=None,
        reasoning=None,
        response_type=None,
        artifacts=None,
        display_hints=None,
        source_agent_id=None,
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_build_public_message_payload_truncates_tool_output():
    long = "x" * 600
    m = _msg(
        tool_usage_details=[{"tool_name": "t1", "status": "ok", "tool_output": long}],
    )
    row = build_public_message_payload(m, sender_label="Agent A", tool_names=["t1"])
    assert row["tool_usage_details"][0]["tool_output"].endswith("...")
    assert len(row["tool_usage_details"][0]["tool_output"]) <= 503


def test_artifacts_hidden_when_display_hints_hide():
    m = _msg(
        artifacts=[{"type": "x", "data": "y"}],
        display_hints={"hide_in_transcript": True},
    )
    row = build_public_message_payload(m, sender_label="Agent", tool_names=[])
    assert "artifacts" not in row


def test_collect_tool_names_dedupes():
    m = _msg(
        tools_used=["a"],
        tool_usage_details=[{"tool_name": "a"}],
        tool_calls=[{"name": "b"}],
    )
    names = collect_tool_names(m)
    assert "a" in names and "b" in names


def test_enrich_public_conversation_envelope_adds_slug_and_type():
    conv = SimpleNamespace(
        slug="abc123",
        conversation_type="agent-agent",
    )
    out = enrich_public_conversation_envelope({"id": 1, "title": "T"}, conv)
    assert out["slug"] == "abc123"
    assert out["conversation_type"] == "agent-agent"


def test_resolve_sender_label_multi_agent():
    conv = SimpleNamespace(
        created_by_user=None,
        agent=SimpleNamespace(name="Primary"),
    )
    ag = SimpleNamespace(id=99, name="Other Bot")
    msg = _msg(sender="agent", source_agent_id=99)
    label = resolve_sender_label(
        msg,
        conversation=conv,
        conversation_config={"show_participants": True, "anonymize_participants": False},
        agent_by_id={99: ag},
    )
    assert label == "Other Bot"


def test_resolve_sender_label_uses_source_even_when_anonymized():
    """Shared transcripts should still name the true speaker when source_agent_id is set."""
    conv = SimpleNamespace(
        created_by_user=None,
        agent=SimpleNamespace(name="Primary"),
    )
    ag = SimpleNamespace(id=99, name="Other Bot")
    msg = _msg(sender="agent", source_agent_id=99)
    label = resolve_sender_label(
        msg,
        conversation=conv,
        conversation_config={"show_participants": False, "anonymize_participants": True},
        agent_by_id={99: ag},
    )
    assert label == "Other Bot"


