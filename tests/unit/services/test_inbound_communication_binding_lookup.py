"""Unit tests for ``InboundCommunicationService._find_binding`` (D-2 in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

Before D-2, the permissive workspace filter
(``workspace_id == X OR workspace_id IS NULL``) could let a NULL-
workspace "wildcard" binding mask a more-specific exact-workspace one
when the (is_primary, created_at) ordering happened to favor the
wildcard row. The two-step lookup makes the precedence explicit: exact
match first, NULL fallback only when no exact match exists.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from modules.communication_providers.base import InboundCommunicationMessage
from modules.services.inbound_communication_service import (
    InboundCommunicationService,
)


def _make_inbound(workspace_id=None) -> InboundCommunicationMessage:
    return InboundCommunicationMessage(
        provider_name="discord",
        channel_id="ch-1",
        text="hello",
        message_id="msg-1",
        workspace_id=workspace_id,
    )


def _service_with_query_chain(*first_returns):
    """Return ``(service, query_chain, first_mock)``.

    ``first_mock.side_effect`` is populated with the supplied results
    so the test can drive what each ``.order_by().first()`` returns in
    sequence."""
    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.order_by.return_value = chain
    chain.first.side_effect = list(first_returns)
    db.query.return_value = chain
    service = InboundCommunicationService(db=db, ecosystem_id=1)
    return service, chain, chain.first


def test_exact_workspace_match_wins_over_null_fallback():
    """When an exact-workspace binding exists, return it without ever
    issuing the NULL-fallback query."""
    exact = MagicMock(name="exact-workspace binding")
    service, chain, first = _service_with_query_chain(exact)

    result = service._find_binding(MagicMock(id=1), _make_inbound("guild-9"))

    assert result is exact
    # Only ONE first() call — we should not have re-queried for the
    # NULL fallback because the exact match was already found.
    assert first.call_count == 1


def test_null_fallback_used_when_no_exact_match():
    """When no exact-workspace binding exists, the NULL fallback wins."""
    null_binding = MagicMock(name="NULL-workspace binding")
    service, chain, first = _service_with_query_chain(None, null_binding)

    result = service._find_binding(MagicMock(id=1), _make_inbound("guild-9"))

    assert result is null_binding
    # Two first() calls — exact returned None, then NULL fallback.
    assert first.call_count == 2


def test_no_workspace_uses_single_unfiltered_query():
    """Inbounds without a workspace_id (e.g. DMs) hit the base
    query without either of the workspace-specific filters."""
    binding = MagicMock(name="binding")
    service, chain, first = _service_with_query_chain(binding)

    result = service._find_binding(MagicMock(id=1), _make_inbound(workspace_id=None))

    assert result is binding
    # One first() call — no two-step exact/NULL lookup.
    assert first.call_count == 1


def test_returns_none_when_neither_exact_nor_null_matches():
    service, chain, first = _service_with_query_chain(None, None)

    result = service._find_binding(MagicMock(id=1), _make_inbound("guild-9"))

    assert result is None
    assert first.call_count == 2
