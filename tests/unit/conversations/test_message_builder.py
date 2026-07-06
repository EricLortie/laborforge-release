"""Tests for the canonical MessageBuilder.

These pin down the field shapes every Message-write path will share
once the migration in Phase 2B lands. Each test asserts the exact set
of (sender, sender_type, sender_id, role, source_agent_id,
conversation_type) values the builder emits, so a regression in any
one method is loud.
"""
from types import SimpleNamespace

from modules.conversations.message_builder import (
    SENDER_AGENT,
    SENDER_EXTERNAL_CHAT,
    SENDER_EXTERNAL_MESSAGING,
    SENDER_SYSTEM,
    SENDER_USER,
    MessageBuilder,
)


def _user(id=42):
    return SimpleNamespace(id=id, username="alice")


def _agent(id=7, slug="harmonizer", provider="openrouter", model="anthropic/claude-sonnet-4.5"):
    return SimpleNamespace(id=id, slug=slug, name="Harmonizer", provider=provider, model=model)


def _conv(id=100, conversation_type="user-agent"):
    return SimpleNamespace(id=id, conversation_type=conversation_type)


# ---------------------------------------------------------------------------
# from_user
# ---------------------------------------------------------------------------


def test_from_user_sets_canonical_user_fields():
    user = _user(42)
    conv = _conv(100, "user-agent")

    msg = MessageBuilder.from_user(user, "hello", conversation=conv)

    assert msg.conversation_id == 100
    assert msg.content == "hello"
    assert msg.role == "user"
    assert msg.sender == SENDER_USER
    assert msg.sender_type == SENDER_USER
    assert msg.sender_id == 42
    assert msg.source_agent_id is None
    assert msg.conversation_type == "user-agent"
    # Legacy renderers find user_id on the metadata blob
    assert msg.message_metadata["user_id"] == 42


def test_from_user_inherits_conversation_type_from_supervised_group():
    """Every Message-write path needs to propagate the parent's type."""
    user = _user()
    conv = _conv(100, "supervised-group")

    msg = MessageBuilder.from_user(user, "hi", conversation=conv)

    assert msg.conversation_type == "supervised-group"


def test_from_user_falls_back_to_user_agent_when_conv_type_missing():
    """Defensive: if the parent conversation has no conversation_type,
    user-agent is the safest default for LLM context construction."""
    user = _user()
    conv = SimpleNamespace(id=1, conversation_type=None)

    msg = MessageBuilder.from_user(user, "hi", conversation=conv)

    assert msg.conversation_type == "user-agent"


def test_from_user_preserves_caller_metadata():
    user = _user()
    conv = _conv()

    msg = MessageBuilder.from_user(
        user, "hi", conversation=conv,
        message_metadata={"is_voice_message": True},
    )

    assert msg.message_metadata["is_voice_message"] is True
    assert msg.message_metadata["user_id"] == 42  # builder still injected this


# ---------------------------------------------------------------------------
# from_agent
# ---------------------------------------------------------------------------


def test_from_agent_sets_both_source_agent_id_and_sender_id():
    """Multi-agent surfaces read source_agent_id; single-agent surfaces
    read sender_id. Both must be the agent's id."""
    agent = _agent(7)
    conv = _conv()

    msg = MessageBuilder.from_agent(agent, "reply", conversation=conv)

    assert msg.sender == SENDER_AGENT
    assert msg.sender_type == SENDER_AGENT
    assert msg.sender_id == 7
    assert msg.source_agent_id == 7
    assert msg.role == "assistant"


def test_from_agent_carries_provider_and_model_from_agent():
    agent = _agent(7, provider="openrouter", model="anthropic/claude-sonnet-4.5")
    conv = _conv()

    msg = MessageBuilder.from_agent(agent, "reply", conversation=conv)

    assert msg.provider_used == "openrouter"
    assert msg.model_used == "anthropic/claude-sonnet-4.5"


def test_from_agent_explicit_provider_overrides_agent_default():
    """Some call sites resolve a different provider/model per-turn (cost
    routing, A/B testing). Explicit kwargs win."""
    agent = _agent(7, provider="openrouter", model="default-model")
    conv = _conv()

    msg = MessageBuilder.from_agent(
        agent, "reply", conversation=conv,
        provider_used="anthropic", model_used="anthropic/claude-opus-4",
    )

    assert msg.provider_used == "anthropic"
    assert msg.model_used == "anthropic/claude-opus-4"


def test_from_agent_role_can_be_overridden():
    """Tool-driven flows (tools/conversation_actions.py) deliberately
    write agent rows with role='user' so the graph treats them as
    input. The builder should support that without complaint."""
    agent = _agent()
    conv = _conv()

    msg = MessageBuilder.from_agent(agent, "trigger", conversation=conv, role="user")

    assert msg.sender == SENDER_AGENT  # still an agent message
    assert msg.role == "user"  # but treated as input by the graph


# ---------------------------------------------------------------------------
# from_system
# ---------------------------------------------------------------------------


def test_from_system_sets_no_sender_id_no_source_agent_id():
    conv = _conv()

    msg = MessageBuilder.from_system("the conversation has been moderated", conversation=conv)

    assert msg.sender == SENDER_SYSTEM
    assert msg.sender_type == SENDER_SYSTEM
    assert msg.sender_id is None
    assert msg.source_agent_id is None
    assert msg.role == "system"


def test_from_system_role_can_be_overridden_for_scripted_user_input():
    """The scheduler's autonomous-task path writes role='system' messages
    that the graph treats as instructions to the agent. role override
    keeps that flow clean."""
    conv = _conv()

    msg = MessageBuilder.from_system("execute task", conversation=conv, role="user")

    assert msg.role == "user"
    assert msg.sender == SENDER_SYSTEM


# ---------------------------------------------------------------------------
# from_external
# ---------------------------------------------------------------------------


def test_from_external_messaging_kind_uses_external_messaging_sender_type():
    """SMS / Telegram / WhatsApp / etc. — asynchronous messaging."""
    conv = _conv()

    msg = MessageBuilder.from_external(
        "sms", "yo", conversation=conv, kind="messaging", external_address="+1555"
    )

    assert msg.sender == SENDER_USER  # external humans are users for LLM context
    assert msg.sender_type == SENDER_EXTERNAL_MESSAGING
    assert msg.sender_id is None
    assert msg.role == "user"
    assert msg.message_metadata["channel"] == "sms"
    assert msg.message_metadata["external_address"] == "+1555"


def test_from_external_chat_kind_uses_external_chat_sender_type():
    """Slack / Discord / Teams / Mattermost — synchronous chat."""
    conv = _conv()

    msg = MessageBuilder.from_external("slack", "yo", conversation=conv, kind="chat")

    assert msg.sender_type == SENDER_EXTERNAL_CHAT
    assert msg.message_metadata["channel"] == "slack"


def test_from_external_kind_defaults_to_messaging():
    """The historically more-common case is async messaging, so omit-
    ting kind picks that bucket. Forces chat-bucket callers (Slack
    etc.) to be explicit."""
    conv = _conv()

    msg = MessageBuilder.from_external("telegram", "yo", conversation=conv)

    assert msg.sender_type == SENDER_EXTERNAL_MESSAGING


def test_from_external_rejects_invalid_kind():
    """Typos in kind should fail loud, not silently fall back."""
    import pytest

    conv = _conv()
    with pytest.raises(ValueError, match="kind must be"):
        MessageBuilder.from_external("sms", "yo", conversation=conv, kind="invalid")
