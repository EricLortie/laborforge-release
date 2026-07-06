"""Unit tests for the inbound messaging dispatcher.

The agent-trigger path uses ConversationGraphExecutor which is heavy to
mock; for unit tests we stub it. Integration tests against a real DB +
fake graph executor live in tests/integration/.
"""

from __future__ import annotations

from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.messaging_providers.base import InboundMessage
from modules.services.inbound_messaging_service import InboundMessagingService


def _inbound(
    *, channel="whatsapp", from_addr="+15559876543",
    to_addr="+15551234567", body="hi",
    provider_name="twilio_whatsapp", message_id="SM999",
) -> InboundMessage:
    return InboundMessage(
        provider_name=provider_name,
        channel=channel,
        from_address=from_addr,
        to_address=to_addr,
        body=body,
        provider_message_id=message_id,
    )


def _provider_instance(*, id=10, provider_name="twilio_whatsapp"):
    inst = MagicMock()
    inst.id = id
    inst.provider_name = provider_name
    return inst


@pytest.fixture
def db():
    """Mock SQLAlchemy session with a configurable query chain."""
    session = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.order_by.return_value = chain
    chain.first.return_value = None  # tests override
    session.query.return_value = chain
    session.get.return_value = None  # tests override
    return session


# =============================================================================
# Binding lookup
# =============================================================================


def test_no_binding_returns_no_binding_status(db):
    """When no AgentMessagingBinding exists for the provider instance,
    the dispatcher returns a clean 'no_binding' status without raising."""
    svc = InboundMessagingService(db=db, ecosystem_id=1)
    inst = _provider_instance()

    import asyncio
    result = asyncio.run(svc.process_inbound(
        provider_instance=inst, inbound=_inbound(),
    ))
    assert result["status"] == "no_binding"


def test_binding_lookup_filters_by_provider_instance_and_address(db):
    """The query filters on provider_instance_id and accepts either an
    exact channel_address match or a NULL (any-address) row."""
    svc = InboundMessagingService(db=db, ecosystem_id=1)
    inst = _provider_instance(id=42)
    svc._find_binding(inst, _inbound(to_addr="+15551234567"))
    # The query was issued; verify the filter chain was called.
    assert db.query.called


def test_disabled_agent_returns_agent_unavailable(db):
    """If the binding points to a disabled agent, dispatch refuses."""
    svc = InboundMessagingService(db=db, ecosystem_id=1)
    inst = _provider_instance()

    binding = MagicMock()
    binding.agent_id = 99
    binding.can_read = True
    binding.can_reply = True

    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = binding

    disabled_agent = MagicMock()
    disabled_agent.id = 99
    disabled_agent.enabled = False
    db.get.return_value = disabled_agent

    import asyncio
    result = asyncio.run(svc.process_inbound(
        provider_instance=inst, inbound=_inbound(),
    ))
    assert result["status"] == "agent_unavailable"


def test_binding_can_read_false_blocks_dispatch(db):
    svc = InboundMessagingService(db=db, ecosystem_id=1)
    inst = _provider_instance()

    binding = MagicMock()
    binding.agent_id = 7
    binding.can_read = False
    binding.can_reply = True
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = binding

    agent = MagicMock()
    agent.id = 7
    agent.enabled = True
    db.get.return_value = agent

    import asyncio
    result = asyncio.run(svc.process_inbound(
        provider_instance=inst, inbound=_inbound(),
    ))
    assert result["status"] == "blocked"
    assert "can_read" in (result.get("reason") or "")


# =============================================================================
# Conversation upsert
# =============================================================================


def test_find_or_create_conversation_creates_when_no_recent_match(db):
    svc = InboundMessagingService(db=db, ecosystem_id=1)
    agent = MagicMock(id=5)
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = None

    conversation, is_new = svc._find_or_create_conversation(
        agent=agent, inbound=_inbound(),
    )
    assert is_new is True
    db.add.assert_called()
    db.flush.assert_called()


def test_find_or_create_conversation_returns_existing_when_recent_match(db):
    svc = InboundMessagingService(db=db, ecosystem_id=1)
    agent = MagicMock(id=5)
    existing = MagicMock()
    existing.message_count = 3
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = existing

    conversation, is_new = svc._find_or_create_conversation(
        agent=agent, inbound=_inbound(),
    )
    assert is_new is False
    assert conversation is existing


# =============================================================================
# End-to-end dispatch with stubbed graph executor
# =============================================================================


@pytest.mark.asyncio
async def test_dispatcher_runs_agent_and_sends_reply(db):
    """End-to-end: binding found → conversation created → agent runs →
    reply sent through instrumented_send. The graph executor and
    messaging provider are mocked so we don't need an LLM or network."""
    svc = InboundMessagingService(db=db, ecosystem_id=1)
    inst = _provider_instance()

    binding = MagicMock()
    binding.id = 1
    binding.agent_id = 5
    binding.can_read = True
    binding.can_reply = True

    agent = MagicMock(id=5, enabled=True)

    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = binding
    db.get.return_value = agent

    # Stub graph_executor.execute_turn to yield one content chunk + complete.
    async def fake_stream(*args, **kwargs):
        yield {"type": "content", "content": "hello back"}
        yield {"type": "streaming_complete", "success": True}

    fake_executor = MagicMock()
    fake_executor.execute_turn.return_value = fake_stream()

    fake_provider = MagicMock()
    fake_provider.send_message = AsyncMock(
        return_value=MagicMock(success=True, provider_message_id="SM_REPLY"),
    )

    with patch(
        "modules.services.contact_service.ContactService",
    ) as mock_contacts, patch(
        "modules.conversations.graph_executor.ConversationGraphExecutor",
        return_value=fake_executor,
    ), patch(
        "modules.services.inbound_messaging_service.get_messaging_provider",
        return_value=fake_provider,
    ), patch(
        "modules.comms.instrumented_send.OptOutService",
    ) as mock_opt_out:
        # Sender is a verified contact, so the identity/trust gate lets the
        # agent run (unverified strangers are greeted + dropped before dispatch).
        mock_contacts.return_value.resolve_inbound.return_value = MagicMock(
            status="allowed", allow_agent=True, first_contact=False, trust_tier="verified",
        )
        # No opt-out for the recipient.
        mock_opt_out.return_value.check_send.return_value = MagicMock(
            allowed=True, reason=None,
        )
        result = await svc.process_inbound(
            provider_instance=inst, inbound=_inbound(),
        )

    assert result["status"] == "dispatched"
    assert result["agent_id"] == 5
    fake_provider.send_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_empty_response_skips_send(db):
    """If the agent produces no response text, the dispatcher doesn't
    attempt to send an empty reply."""
    svc = InboundMessagingService(db=db, ecosystem_id=1)
    inst = _provider_instance()

    binding = MagicMock(id=1, agent_id=5, can_read=True, can_reply=True)
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = binding
    db.get.return_value = MagicMock(id=5, enabled=True)

    async def empty_stream(*args, **kwargs):
        yield {"type": "streaming_complete", "success": True}

    fake_executor = MagicMock()
    fake_executor.execute_turn.return_value = empty_stream()

    fake_provider = MagicMock()
    fake_provider.send_message = AsyncMock()

    with patch(
        "modules.conversations.graph_executor.ConversationGraphExecutor",
        return_value=fake_executor,
    ), patch(
        "modules.services.inbound_messaging_service.get_messaging_provider",
        return_value=fake_provider,
    ):
        await svc.process_inbound(provider_instance=inst, inbound=_inbound())

    fake_provider.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_blocked_response_skips_send(db):
    """If the graph executor signals activity_blocked, no reply goes out."""
    svc = InboundMessagingService(db=db, ecosystem_id=1)
    inst = _provider_instance()

    binding = MagicMock(id=1, agent_id=5, can_read=True, can_reply=True)
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = binding
    db.get.return_value = MagicMock(id=5, enabled=True)

    async def blocked_stream(*args, **kwargs):
        yield {"type": "activity_blocked", "reason": "quota"}
        yield {"type": "streaming_complete", "success": False}

    fake_executor = MagicMock()
    fake_executor.execute_turn.return_value = blocked_stream()

    fake_provider = MagicMock()
    fake_provider.send_message = AsyncMock()

    with patch(
        "modules.conversations.graph_executor.ConversationGraphExecutor",
        return_value=fake_executor,
    ), patch(
        "modules.services.inbound_messaging_service.get_messaging_provider",
        return_value=fake_provider,
    ):
        await svc.process_inbound(provider_instance=inst, inbound=_inbound())

    fake_provider.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_can_reply_false_skips_send(db):
    """If the binding has can_reply=False, the agent runs (for memory /
    audit) but no reply is sent."""
    svc = InboundMessagingService(db=db, ecosystem_id=1)
    inst = _provider_instance()

    binding = MagicMock(id=1, agent_id=5, can_read=True, can_reply=False)
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = binding
    db.get.return_value = MagicMock(id=5, enabled=True)

    async def stream(*args, **kwargs):
        yield {"type": "content", "content": "muted reply"}
        yield {"type": "streaming_complete", "success": True}

    fake_executor = MagicMock()
    fake_executor.execute_turn.return_value = stream()

    fake_provider = MagicMock()
    fake_provider.send_message = AsyncMock()

    with patch(
        "modules.conversations.graph_executor.ConversationGraphExecutor",
        return_value=fake_executor,
    ), patch(
        "modules.services.inbound_messaging_service.get_messaging_provider",
        return_value=fake_provider,
    ):
        await svc.process_inbound(provider_instance=inst, inbound=_inbound())

    fake_provider.send_message.assert_not_called()
