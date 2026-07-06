"""Regression test: graph_executor distinguishes onboarding from disabled.

The May 2026 reset audit captured 37 `[CONVERSATION_BLOCKED] Agent 'X' is
currently disabled` error log entries during a 12-minute window after the
admin ecosystem came online. Every named agent was `is_active=False` at the
moment of the error and `is_active=True` minutes later — they were in
onboarding (awaiting_onboarding=True) and the onboarding service was
chatting with them to drive the consent dialog while their activation
transaction was still committing.

Both halves of this fix matter:

1. An onboarding turn (metadata onboarding_turn=True) chatting with an
   agent that is awaiting_onboarding=True must pass through cleanly — no
   error chunk, no log spam. That's the path the onboarding service uses.

2. Any OTHER caller hitting an agent that is awaiting_onboarding=True must
   get a distinct, info-level result with `code=AGENT_AWAITING_ONBOARDING`,
   not the misleading `AGENT_DISABLED` ("this usually means the agent
   failed integrity checks"), which made operators chase phantom integrity
   failures.

This test exercises both paths with a mock DB so we can assert behavior
without spinning up the full graph executor stack.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.conversations.graph_executor import ConversationGraphExecutor


def _make_conversation(agent_id: int = 50, ecosystem_id: int = 8):
    return SimpleNamespace(id=99, agent_id=agent_id, ecosystem_id=ecosystem_id)


def _make_ecosystem(is_active: bool = True):
    eco = SimpleNamespace(id=8, name="POLYGONE", is_active=is_active)
    return eco


def _make_agent(*, enabled: bool, awaiting_onboarding: bool):
    return SimpleNamespace(
        id=50,
        name="VERTEX",
        enabled=enabled,
        awaiting_onboarding=awaiting_onboarding,
    )


def _executor_with_db(*, ecosystem, agent):
    """Return an executor whose self.db.query routes the two model lookups
    used by _check_ecosystem_agent_active to the supplied mocks."""
    # The function does:
    #   self.db.query(Ecosystem).filter(...).first()
    #   self.db.query(AgentModel).filter(...).first()
    # We don't need richer behavior than that.
    from modules.models import Ecosystem as RealEcosystem, Agent as RealAgent

    eco_query = MagicMock()
    eco_query.filter.return_value.first.return_value = ecosystem

    agent_query = MagicMock()
    agent_query.filter.return_value.first.return_value = agent

    def query_router(model):
        if model is RealEcosystem:
            return eco_query
        if model is RealAgent:
            return agent_query
        raise AssertionError(f"Unexpected model in test: {model!r}")

    db = MagicMock()
    db.query.side_effect = query_router

    executor = ConversationGraphExecutor.__new__(ConversationGraphExecutor)
    executor.db = db
    return executor


def test_onboarding_turn_passes_through_inactive_onboarding_agent():
    """The onboarding service's chat turn against an inactive,
    awaiting_onboarding agent must be allowed — that's the whole point of
    onboarding turns. Otherwise consent dialogs can't run."""
    executor = _executor_with_db(
        ecosystem=_make_ecosystem(is_active=True),
        agent=_make_agent(enabled=False, awaiting_onboarding=True),
    )

    result = executor._check_ecosystem_agent_active(
        _make_conversation(),
        turn_metadata={"onboarding_turn": True},
    )

    assert result is None, (
        "Onboarding turn against an awaiting_onboarding agent must return "
        "None (proceed). Got: %r" % (result,)
    )


def test_non_onboarding_turn_against_onboarding_agent_returns_deferred_code():
    """A non-onboarding caller (workflow, scheduler, ambient task) hitting
    an agent that is still in onboarding must get the new info-level
    AGENT_AWAITING_ONBOARDING code, not the misleading AGENT_DISABLED."""
    executor = _executor_with_db(
        ecosystem=_make_ecosystem(is_active=True),
        agent=_make_agent(enabled=False, awaiting_onboarding=True),
    )

    result = executor._check_ecosystem_agent_active(
        _make_conversation(),
        turn_metadata=None,
    )

    assert result is not None
    assert result["code"] == "AGENT_AWAITING_ONBOARDING", (
        "Awaiting-onboarding agents must surface a distinct code so "
        "callers don't think the agent failed integrity checks."
    )
    assert "onboarding" in result["error"].lower(), (
        "The error message must mention onboarding so operators don't "
        "chase phantom integrity failures."
    )


def test_genuinely_disabled_agent_still_blocked_with_disabled_code():
    """An agent that's NOT awaiting_onboarding but is disabled must still
    hit AGENT_DISABLED — we haven't relaxed the real integrity gate."""
    executor = _executor_with_db(
        ecosystem=_make_ecosystem(is_active=True),
        agent=_make_agent(enabled=False, awaiting_onboarding=False),
    )

    result = executor._check_ecosystem_agent_active(
        _make_conversation(),
        turn_metadata=None,
    )

    assert result is not None
    assert result["code"] == "AGENT_DISABLED", (
        "A genuinely disabled agent (not in onboarding) must still be "
        "blocked with the original AGENT_DISABLED code."
    )


def test_active_agent_proceeds_regardless_of_onboarding_flag():
    """Once an agent is enabled, the onboarding flag is irrelevant — the
    check must let the turn proceed in all combinations."""
    executor = _executor_with_db(
        ecosystem=_make_ecosystem(is_active=True),
        agent=_make_agent(enabled=True, awaiting_onboarding=False),
    )

    assert executor._check_ecosystem_agent_active(
        _make_conversation(), turn_metadata=None
    ) is None
    assert executor._check_ecosystem_agent_active(
        _make_conversation(), turn_metadata={"onboarding_turn": True}
    ) is None


def test_inactive_ecosystem_blocks_before_onboarding_carveout():
    """An inactive ecosystem must block the turn regardless of the agent's
    onboarding state — ecosystem integrity has precedence."""
    executor = _executor_with_db(
        ecosystem=_make_ecosystem(is_active=False),
        agent=_make_agent(enabled=False, awaiting_onboarding=True),
    )

    result = executor._check_ecosystem_agent_active(
        _make_conversation(),
        turn_metadata={"onboarding_turn": True},
    )

    assert result is not None
    assert result["code"] == "ECOSYSTEM_INACTIVE"
