"""Unit tests for the LLM-breaker gate in ``InboundCommunicationService``.

Before B-7, the circuit-breaker check lived inside
``_find_or_create_conversation`` and only fired when a NEW conversation
was about to be created. Existing conversations skipped it — a Message
row was appended and the LLM call inside ``_trigger_agent_response``
would raise on the breaker, leaving an orphan inbound with no reply.
And the new-conversation path raised ``RuntimeError`` (→ HTTP 500 →
provider webhook retry), trapping the inbound in a tight loop until the
dedupe path caught up.

The fix relocates the check to the top of ``process_inbound_message``,
after the cheap read-only dedupe but before any DB mutation. On open it
logs, emits a ``MonitoringEventType.LLM_BREAKER_OPEN`` event, and
returns None — so the webhook responds 200 OK and the provider does
NOT retry.

Plan reference:
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`` §"Bugs and slop" → B-7.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.communication_providers.base import InboundCommunicationMessage
from modules.services.inbound_communication_service import InboundCommunicationService


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_inbound(**overrides) -> InboundCommunicationMessage:
    defaults = dict(
        provider_name="discord",
        channel_id="ch-1",
        text="hello",
        message_id="msg-1",
        sender_id="user-1",
    )
    defaults.update(overrides)
    return InboundCommunicationMessage(**defaults)


def _fake_db(*, agent, duplicate):
    """Return a MagicMock ``db`` whose ``.query(Model).filter(...).first()``
    chain answers the two early-cheap queries in
    ``process_inbound_message``.

    Order of queries inside the function:
      1. ``self.db.query(Agent).filter(...).first()`` → agent lookup
      2. ``self.db.query(Message).filter(...).first()`` → dedupe lookup
    """
    db = MagicMock()

    def query_side_effect(model_cls):
        chain = MagicMock()
        chain.filter.return_value = chain
        model_name = getattr(model_cls, "__name__", str(model_cls))
        if "Agent" in model_name:
            chain.first.return_value = agent
        elif "Message" in model_name:
            chain.first.return_value = duplicate
        else:
            # Anything else (e.g. Ecosystem when _llm_breaker_state runs
            # for real) is intercepted by patching _llm_breaker_state.
            chain.first.return_value = None
        return chain

    db.query.side_effect = query_side_effect
    return db


def _make_service(*, db):
    return InboundCommunicationService(db=db, ecosystem_id=1)


# ---------------------------------------------------------------------------
# process_inbound_message: gate behavior
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_breaker_open_returns_none_without_conversation_create():
    """B-7: when the LLM breaker is open, the dispatcher returns None
    BEFORE ``_find_or_create_conversation`` is invoked. No Conversation
    or Message rows are persisted."""
    binding = MagicMock(id=10, agent_id=2, binding_config={})
    agent = MagicMock(id=2, ecosystem_id=1)
    db = _fake_db(agent=agent, duplicate=None)
    service = _make_service(db=db)

    with patch.object(service, "_find_binding", return_value=binding), patch.object(
        service,
        "_llm_breaker_state",
        return_value=(
            True,
            {"provider": "openrouter", "model": "x", "error_type": "rate_limit"},
        ),
    ), patch.object(service, "_find_or_create_conversation") as fcc, patch.object(
        service, "_add_message"
    ) as add_msg, patch.object(service, "_trigger_agent_response") as trigger:
        result = await service.process_inbound_message(MagicMock(), _make_inbound())

    assert result is None
    fcc.assert_not_called()
    add_msg.assert_not_called()
    trigger.assert_not_called()


@pytest.mark.asyncio
async def test_breaker_closed_proceeds_past_the_gate():
    """When the breaker reports closed, the dispatcher continues to the
    conversation path. We use a channel-style inbound
    (``is_direct=False``) to skip the DM-pairing complexity — the goal
    is to verify the gate doesn't short-circuit, not to exercise
    pairing here."""
    binding = MagicMock(id=10, agent_id=2, binding_config={}, can_read=True)
    agent = MagicMock(id=2, ecosystem_id=1)
    db = _fake_db(agent=agent, duplicate=None)
    service = _make_service(db=db)

    fake_conversation = MagicMock(id=99)
    provider = MagicMock(provider_config={})

    inbound = _make_inbound(is_direct=False, mentions_bot=True)

    with patch.object(service, "_find_binding", return_value=binding), patch.object(
        service,
        "_llm_breaker_state",
        return_value=(
            False,
            {"provider": "openrouter", "model": "x", "state": "closed"},
        ),
    ), patch.object(
        service,
        "_find_or_create_conversation",
        return_value=(fake_conversation, False),
    ) as fcc, patch.object(
        service, "_should_accept_message", return_value=True
    ), patch.object(service, "_add_message", return_value=MagicMock()), patch.object(
        service, "_trigger_agent_response", new_callable=AsyncMock
    ) as trigger:
        result = await service.process_inbound_message(provider, inbound)

    assert result is fake_conversation
    fcc.assert_called_once()
    trigger.assert_awaited_once()


@pytest.mark.asyncio
async def test_breaker_check_happens_after_dedupe():
    """A duplicate inbound short-circuits at the message_id dedupe
    BEFORE the breaker check runs — so retried provider webhooks don't
    spam the LLM_BREAKER_OPEN emit when the breaker happens to be open."""
    binding = MagicMock(id=10, agent_id=2, binding_config={})
    agent = MagicMock(id=2, ecosystem_id=1)
    existing_message = MagicMock()  # duplicate present
    db = _fake_db(agent=agent, duplicate=existing_message)
    service = _make_service(db=db)

    with patch.object(service, "_find_binding", return_value=binding), patch.object(
        service, "_llm_breaker_state"
    ) as breaker_check, patch.object(service, "_find_or_create_conversation") as fcc:
        result = await service.process_inbound_message(MagicMock(), _make_inbound())

    assert result is None
    breaker_check.assert_not_called()
    fcc.assert_not_called()


@pytest.mark.asyncio
async def test_emit_failure_does_not_break_short_circuit():
    """If ``event_bus.emit`` raises, the dispatcher still returns None
    gracefully — observability failures must not break inbound
    handling."""
    binding = MagicMock(id=10, agent_id=2, binding_config={})
    agent = MagicMock(id=2, ecosystem_id=1)
    db = _fake_db(agent=agent, duplicate=None)
    service = _make_service(db=db)

    with patch.object(service, "_find_binding", return_value=binding), patch.object(
        service,
        "_llm_breaker_state",
        return_value=(True, {"provider": "openrouter", "model": "x", "error_type": "rl"}),
    ), patch(
        "modules.monitoring.event_bus.event_bus.emit",
        side_effect=RuntimeError("event bus down"),
    ), patch.object(service, "_find_or_create_conversation") as fcc:
        result = await service.process_inbound_message(MagicMock(), _make_inbound())

    assert result is None
    fcc.assert_not_called()


# ---------------------------------------------------------------------------
# _llm_breaker_state helper shape
# ---------------------------------------------------------------------------


def test_breaker_helper_returns_false_when_no_ecosystem_row():
    """Absence of an ecosystem row is treated as 'we don't know, proceed'
    — not a degraded state."""
    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.first.return_value = None
    db.query.return_value = chain
    service = _make_service(db=db)

    is_open, info = service._llm_breaker_state()
    assert is_open is False
    assert info.get("reason") == "no_ecosystem_settings"


def test_breaker_helper_returns_false_when_no_llm_provider_configured():
    """An ecosystem without ``model_config.text_generation.provider``
    is treated as healthy — no provider, no breaker to evaluate."""
    eco = MagicMock(settings={"model_config": {}})
    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.first.return_value = eco
    db.query.return_value = chain
    service = _make_service(db=db)

    is_open, info = service._llm_breaker_state()
    assert is_open is False
    assert info.get("reason") == "no_llm_provider_configured"


def test_breaker_helper_returns_true_when_circuit_open():
    eco = MagicMock(
        settings={
            "model_config": {
                "text_generation": {"provider": "openrouter", "model": "claude"}
            }
        }
    )
    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.first.return_value = eco
    db.query.return_value = chain
    service = _make_service(db=db)

    fake_circuit = MagicMock()
    fake_circuit.state.value = "open"
    fake_circuit.last_error_type = "rate_limit"

    with patch(
        "modules.services.provider_health_service.ProviderHealthService"
    ) as Cls:
        Cls.return_value.get_circuit_state.return_value = fake_circuit
        is_open, info = service._llm_breaker_state()

    assert is_open is True
    assert info["provider"] == "openrouter"
    assert info["model"] == "claude"
    assert info["error_type"] == "rate_limit"


def test_breaker_helper_returns_false_when_circuit_closed():
    eco = MagicMock(
        settings={
            "model_config": {
                "text_generation": {"provider": "openrouter", "model": "claude"}
            }
        }
    )
    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.first.return_value = eco
    db.query.return_value = chain
    service = _make_service(db=db)

    fake_circuit = MagicMock()
    fake_circuit.state.value = "closed"
    fake_circuit.last_error_type = None

    with patch(
        "modules.services.provider_health_service.ProviderHealthService"
    ) as Cls:
        Cls.return_value.get_circuit_state.return_value = fake_circuit
        is_open, info = service._llm_breaker_state()

    assert is_open is False
    assert info["state"] == "closed"
    assert info["provider"] == "openrouter"
