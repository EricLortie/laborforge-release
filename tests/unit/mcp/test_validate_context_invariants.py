"""Context invariant rules for MCP tool execution."""

from unittest.mock import MagicMock

from modules.models import Agent, Conversation, User, UserEcosystemMembership
from modules.mcp.tool_execution import validate_context_invariants


def _chain(first_value):
    q = MagicMock()
    q.filter.return_value = q
    q.first.return_value = first_value
    return q


def test_superuser_skips_ecosystem_membership_check():
    """Discover chat for superuser must not require UserEcosystemMembership in agent ecosystem."""
    agent = MagicMock()
    agent.is_platform_agent = True
    agent.ecosystem_id = 1

    su = MagicMock()
    su.is_superuser = True

    def query_side(model):
        if model is Agent:
            return _chain(agent)
        if model is User:
            return _chain(su)
        raise AssertionError(f"Unexpected query: {model}")

    db = MagicMock()
    db.query.side_effect = query_side

    ok, err = validate_context_invariants(
        agent_id=1,
        ecosystem_id=5,
        user_id=1,
        conversation_id=None,
        db=db,
    )
    assert ok is True
    assert err is None


def test_non_superuser_still_requires_membership():
    agent = MagicMock()
    agent.is_platform_agent = True
    agent.ecosystem_id = 1

    regular = MagicMock()
    regular.is_superuser = False

    def query_side(model):
        if model is Agent:
            return _chain(agent)
        if model is User:
            return _chain(regular)
        if model is UserEcosystemMembership:
            q = MagicMock()
            q.filter.return_value = q
            q.first.return_value = None
            return q
        if model is Conversation:
            return _chain(None)
        raise AssertionError(f"Unexpected query: {model}")

    db = MagicMock()
    db.query.side_effect = query_side

    ok, err = validate_context_invariants(
        agent_id=1,
        ecosystem_id=5,
        user_id=2,
        conversation_id=None,
        db=db,
    )
    assert ok is False
    assert "not a member" in (err or "")
