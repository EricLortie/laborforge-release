import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from modules.email_providers.base import EmailResult
from modules.services.agent_email_routing_service import (
    find_inbound_email_route,
    resolve_outbound_email_route,
)
from modules.services.email_service import EmailService


def _binding(binding_id: int, agent, *, mailbox_id: str, email_address: str, is_primary: bool):
    return SimpleNamespace(
        id=binding_id,
        agent=agent,
        agent_id=agent.id,
        mailbox_id=mailbox_id,
        email_address=email_address,
        is_primary=is_primary,
        created_at=datetime.now(timezone.utc),
        effective_provider_id=binding_id,
    )


def _provider(provider_id: int, *, provider_name: str = "smtp", ecosystem_id: int = 7):
    return SimpleNamespace(
        id=provider_id,
        provider_name=provider_name,
        ecosystem_id=ecosystem_id,
        is_active=True,
    )


def _mock_binding_query(db: MagicMock, bindings):
    query = MagicMock()
    db.query.return_value = query
    query.join.return_value.filter.return_value.order_by.return_value.all.return_value = bindings


def test_find_inbound_email_route_matches_mailbox_address(monkeypatch):
    db = MagicMock()
    agent = SimpleNamespace(id=11, slug="mail-agent")
    primary = _binding(1, agent, mailbox_id="primary", email_address="primary@example.com", is_primary=True)
    support = _binding(2, agent, mailbox_id="support", email_address="support@example.com", is_primary=False)
    _mock_binding_query(db, [primary, support])

    providers = {1: _provider(1), 2: _provider(2)}
    monkeypatch.setattr(
        "modules.services.agent_email_routing_service.get_effective_email_provider",
        lambda _db, binding: providers[binding.id],
    )

    route = find_inbound_email_route(db, 7, "support@example.com", provider_name="smtp")

    assert route is not None
    assert route.binding.id == 2
    assert route.agent.id == agent.id
    assert route.provider.id == 2


def test_resolve_outbound_email_route_prefers_explicit_mailbox_over_primary(monkeypatch):
    db = MagicMock()
    agent = SimpleNamespace(id=11, slug="mail-agent")
    primary = _binding(1, agent, mailbox_id="primary", email_address="primary@example.com", is_primary=True)
    support = _binding(2, agent, mailbox_id="support", email_address="support@example.com", is_primary=False)
    _mock_binding_query(db, [primary, support])

    providers = {1: _provider(1), 2: _provider(2)}
    monkeypatch.setattr(
        "modules.services.agent_email_routing_service.get_effective_email_provider",
        lambda _db, binding: providers[binding.id],
    )

    route = resolve_outbound_email_route(
        db,
        7,
        11,
        mailbox_address="support@example.com",
    )

    assert route is not None
    assert route.binding.id == 2
    assert route.provider.id == 2


def test_send_from_agent_binding_uses_resolved_provider_and_mailbox(monkeypatch):
    db = MagicMock()
    service = EmailService(db, ecosystem_id=7)

    agent = SimpleNamespace(id=11)
    binding = _binding(2, agent, mailbox_id="support", email_address="support@example.com", is_primary=True)
    provider = _provider(42)
    route = SimpleNamespace(agent=agent, binding=binding, provider=provider)

    monkeypatch.setattr(
        "modules.services.email_service.resolve_outbound_email_route",
        lambda *args, **kwargs: route,
    )

    mocked_send = AsyncMock(return_value=EmailResult(success=True, message_id="msg-1"))
    monkeypatch.setattr(service, "send_email", mocked_send)

    result = asyncio.run(
        service.send_from_agent_binding(
            agent_id=11,
            to=["user@example.com"],
            subject="Hello",
            body="World",
        )
    )

    assert result.success is True
    mocked_send.assert_awaited_once()
    kwargs = mocked_send.await_args.kwargs
    assert kwargs["provider_id"] == 42
    assert kwargs["from_address"] == "support@example.com"
    assert kwargs["reply_to"] == "support@example.com"
