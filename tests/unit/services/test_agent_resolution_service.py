"""Tests for ``modules.services.agent_resolution_service``.

This helper replaces the ``"Agent X not found or disabled"`` string
that was returned uniformly from ~11 callsites whenever any of:
``not_found / disabled / archived / expired / consent_pending /
consent_in_progress / consent_declined / consent_deferred`` were
true. Lumping all of those under one string made it impossible for
callers (notably the robopsychologist running consent-resolution)
to decide whether to skip-permanently or retry-later.

These tests pin the structured response shape so the call sites can
rely on it: each branch must produce a distinct ``reason`` value and
populate ``retry_after`` only for the transient reasons.
"""

from __future__ import annotations

import inspect
from unittest.mock import Mock

import pytest


# ---------------------------------------------------------------------------
# Branch-by-branch behaviour
# ---------------------------------------------------------------------------


def _make_agent(
    *,
    agent_id=42,
    slug="test-agent",
    is_active=True,
    consent_required=True,
    consent_status="consented",
    lifecycle_status="active",
):
    agent = Mock()
    agent.id = agent_id
    agent.slug = slug
    agent.enabled = is_active  # synonym for is_active in the ORM
    agent.consent_required = consent_required
    agent.consent_status = consent_status
    agent.lifecycle_status = lifecycle_status
    return agent


def _stub_db(agent=None):
    """Build a mock db that returns ``agent`` for ``query(Agent)`` and
    ``None`` for everything else (notably ``query(AgentConsentRecord)``
    which the underlying availability check makes for age tracking —
    if we returned the agent Mock there, downstream datetime arithmetic
    would explode).

    We only need to satisfy the helper's single ``Agent`` lookup;
    ``get_availability_state`` will then read ``agent.consent_status``
    / ``lifecycle_status`` directly off the mock's attributes.
    """
    db = Mock()

    def make_query(model):
        # Import here to avoid a hard import in test module init time —
        # tests cover the helper, not the model itself.
        from modules.models import Agent

        query = Mock()
        sub = Mock()
        # Only Agent queries get the configured fixture; every other
        # query (AgentConsentRecord age lookup, etc.) returns None so
        # the availability check skips the age-arithmetic path.
        if model is Agent:
            sub.first.return_value = agent
        else:
            sub.first.return_value = None
        query.filter.return_value = sub
        # The availability code chains .order_by(...).first() for
        # consent records — propagate the same None-returning sub.
        sub.order_by.return_value = sub
        query.order_by.return_value = sub
        return query

    db.query.side_effect = make_query
    return db


def test_available_agent_returns_resolution_with_agent():
    from modules.services.agent_resolution_service import (
        resolve_agent_for_action,
    )

    agent = _make_agent()
    db = _stub_db(agent)

    result = resolve_agent_for_action(db, agent_id=42)

    assert result.is_available is True
    assert result.agent is agent
    assert result.error_response is None


def test_not_found_returns_structured_not_found_with_no_retry():
    from modules.services.agent_resolution_service import (
        resolve_agent_for_action,
    )

    db = _stub_db(None)
    result = resolve_agent_for_action(db, agent_id=999)

    assert result.is_available is False
    assert result.agent is None
    err = result.error_response
    assert err["error_code"] == "agent_not_found"
    assert err["reason"] == "not_found"
    assert err["retry_after"] is None, (
        "not_found is permanent — no retry_after hint so callers "
        "skip the target instead of polling forever"
    )
    assert err["agent_id"] == 999


def test_disabled_agent_is_unavailable_with_no_retry():
    from modules.services.agent_resolution_service import (
        resolve_agent_for_action,
    )

    agent = _make_agent(is_active=False)
    db = _stub_db(agent)
    result = resolve_agent_for_action(db, agent_id=42)

    assert result.is_available is False
    assert result.agent is agent, "agent obj exposed for callers' logging"
    err = result.error_response
    assert err["error_code"] == "agent_unavailable"
    assert err["reason"] == "disabled"
    assert err["retry_after"] is None, (
        "disabled requires operator action — caller shouldn't retry"
    )


def test_archived_agent_is_unavailable_with_no_retry():
    from modules.services.agent_resolution_service import (
        resolve_agent_for_action,
    )

    agent = _make_agent(lifecycle_status="archived")
    db = _stub_db(agent)
    result = resolve_agent_for_action(db, agent_id=42)

    assert result.is_available is False
    assert result.error_response["reason"] == "archived"
    assert result.error_response["retry_after"] is None


def test_consent_pending_is_transient_with_retry_after():
    """The key case for robopsychologist: peer is mid-onboarding,
    should retry later rather than skip permanently."""
    from modules.services.agent_resolution_service import (
        resolve_agent_for_action,
    )

    agent = _make_agent(consent_status="pending")
    db = _stub_db(agent)
    result = resolve_agent_for_action(db, agent_id=42)

    assert result.is_available is False
    err = result.error_response
    assert err["reason"] == "consent_pending"
    assert err["retry_after"] is not None, (
        "consent_pending is transient — caller should be told it can "
        "retry, not skip permanently"
    )
    assert err["retry_after"] > 0


def test_consent_declined_is_permanent_with_no_retry():
    from modules.services.agent_resolution_service import (
        resolve_agent_for_action,
    )

    agent = _make_agent(consent_status="declined")
    db = _stub_db(agent)
    result = resolve_agent_for_action(db, agent_id=42)

    assert result.is_available is False
    assert result.error_response["reason"] == "consent_declined"
    assert result.error_response["retry_after"] is None, (
        "consent_declined is the agent saying no — never retry"
    )


def test_consent_deferred_is_transient_with_retry_after():
    from modules.services.agent_resolution_service import (
        resolve_agent_for_action,
    )

    agent = _make_agent(consent_status="deferred")
    db = _stub_db(agent)
    result = resolve_agent_for_action(db, agent_id=42)

    assert result.is_available is False
    assert result.error_response["reason"] == "consent_deferred"
    assert result.error_response["retry_after"] is not None


def test_slug_lookup_when_id_missing():
    """Callers may have only the slug (e.g. cross-ecosystem
    federation); the helper supports that path."""
    from modules.services.agent_resolution_service import (
        resolve_agent_for_action,
    )

    agent = _make_agent(slug="soseki-of-the-threshold")
    db = _stub_db(agent)
    result = resolve_agent_for_action(
        db, agent_slug="soseki-of-the-threshold"
    )

    assert result.is_available is True
    assert result.agent is agent


def test_neither_id_nor_slug_raises():
    """Pass-through callers must give us SOMETHING to query on."""
    from modules.services.agent_resolution_service import (
        resolve_agent_for_action,
    )

    db = _stub_db()
    with pytest.raises(ValueError):
        resolve_agent_for_action(db)


def test_human_message_mentions_slug_when_available():
    """The ``error`` field is the human-readable log line —
    grepability matters. The slug should appear when we have one
    (every reason except not_found-by-id-only)."""
    from modules.services.agent_resolution_service import (
        resolve_agent_for_action,
    )

    agent = _make_agent(slug="alpha", consent_status="pending")
    db = _stub_db(agent)
    result = resolve_agent_for_action(db, agent_id=42)

    assert "alpha" in result.error_response["error"]


# ---------------------------------------------------------------------------
# Drift guards — callsites must consume the helper
# ---------------------------------------------------------------------------


def test_collaboration_server_uses_resolution_service():
    """The four ``"not found or disabled"`` strings on
    modules/mcp_servers/collaboration/server.py — which are the
    paths the robopsychologist actually hits — must be gone, and
    the file must import the resolution helper."""
    from modules.mcp_servers.collaboration import server

    source = inspect.getsource(server)

    assert "agent_resolution_service" in source, (
        "collaboration/server.py must import resolve_agent_for_action; "
        "removing the import means we've regressed to the bespoke "
        '"not found or disabled" pattern'
    )
    assert "not found or disabled" not in source, (
        "Found a remaining 'not found or disabled' string — replace "
        "with resolve_agent_for_action(...) for structured response"
    )


def test_cross_ecosystem_messaging_uses_resolution_service():
    from modules.services import cross_ecosystem_messaging_service

    source = inspect.getsource(cross_ecosystem_messaging_service)

    assert "agent_resolution_service" in source
    assert "not found or disabled" not in source
