"""Unit tests for pull-style external agent detection in ExternalAgentRouter.

Pull agents (interaction_mode="mcp_direct", e.g. the bootstrapped Local Coding
Agent with provider="external") must be recognized as a class distinct from the
push/A2A external providers (openclaw, elevenlabs, ...). A user-facing chat turn
routes pull agents to the no-LLM "awaiting" handler instead of the A2A path or
the local LLM path — the latter has no "external" provider client and would
raise "Provider external is not supported".
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.conversations.external_agent_router import (
    EXTERNAL_PROVIDERS,
    PULL_EXTERNAL_PROVIDERS,
    ExternalAgentRouter,
)


def _agent(provider=None, settings=None):
    return SimpleNamespace(id=63, slug="local-coding-agent-test", provider=provider, settings=settings or {})


def _router(access_row="unset"):
    """Router with a mocked session.

    ``access_row`` controls what the ExternalAgentAccess fallback lookup
    returns when a NULL-provider agent is checked: an object (row found),
    None (no row), or the default sentinel when the test doesn't care.
    """
    db = MagicMock()
    if access_row != "unset":
        db.query.return_value.filter.return_value.first.return_value = access_row
    return ExternalAgentRouter(db)


def test_local_coding_agent_is_pull_not_push():
    """provider="external" (the Local Coding Agent) is a pull agent, not A2A."""
    router = _router()
    agent = _agent(provider="external")
    assert router.is_pull_external_agent(agent) is True
    # Must NOT be treated as a push/A2A external provider.
    assert router.is_external_agent(agent) is False
    # The canonical-provider path must not touch the DB.
    router.db.query.assert_not_called()


def test_push_providers_are_not_pull():
    """openclaw/elevenlabs/etc. are A2A push providers, never pull agents."""
    router = _router()
    for provider in EXTERNAL_PROVIDERS:
        agent = _agent(provider=provider)
        assert router.is_external_agent(agent) is True
        assert router.is_pull_external_agent(agent) is False


def test_normal_llm_agent_is_neither():
    """A normal LLM agent is neither pull nor push external — with NO DB cost."""
    router = _router()
    agent = _agent(provider="openrouter")
    assert router.is_pull_external_agent(agent) is False
    assert router.is_external_agent(agent) is False
    # Real-provider agents short-circuit before the access-row fallback, so
    # ordinary chat turns never pay an extra query for pull detection.
    router.db.query.assert_not_called()


def test_pull_detection_is_case_insensitive():
    router = _router()
    assert router.is_pull_external_agent(_agent(provider="External")) is True
    assert router.is_pull_external_agent(_agent(provider="EXTERNAL")) is True


def test_null_provider_with_mcp_direct_access_is_pull():
    """NULL provider falls back to the ExternalAgentAccess ground truth.

    Covers legacy bootstrap rows and rows whose provider was cleared by the
    heal_misconfigured_agent_providers sweep before it exempted external-agent
    providers — both shapes exist in real dev databases.
    """
    access = SimpleNamespace(interaction_mode="mcp_direct", enabled=True)
    router = _router(access_row=access)
    assert router.is_pull_external_agent(_agent(provider=None)) is True
    router.db.query.assert_called_once()


def test_null_provider_without_access_row_is_not_pull():
    """NULL provider with no enabled mcp_direct access row stays non-pull."""
    router = _router(access_row=None)
    assert router.is_pull_external_agent(_agent(provider=None)) is False


def test_null_provider_lookup_failure_fails_closed():
    """A broken DB lookup must not crash the chat turn — detection returns False."""
    router = _router()
    router.db.query.side_effect = RuntimeError("db down")
    assert router.is_pull_external_agent(_agent(provider=None)) is False


def test_pull_and_push_provider_sets_are_disjoint():
    """A provider can't be simultaneously a pull agent and an A2A push provider."""
    assert PULL_EXTERNAL_PROVIDERS.isdisjoint(EXTERNAL_PROVIDERS)
