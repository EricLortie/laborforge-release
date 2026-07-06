"""Tests for self_healing_tasks.heal_misconfigured_agent_providers.

Covers the auto-heal path that clears non-LLM provider names (heygen, tavily,
sendgrid, …) from agents.provider when they land there via a misrouted
fallback. Verifies idempotency, audit trail, and DegradationState linkage.
"""

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import Agent, DegradationEvent, DegradationState, Ecosystem
from modules.tasks.self_healing_tasks import heal_misconfigured_agent_providers


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def _seed_ecosystem(db, slug_suffix: str) -> Ecosystem:
    eco = Ecosystem(
        name=f"HealTest-{slug_suffix}",
        slug=f"heal-test-{slug_suffix}",
        description="provider self-heal test ecosystem",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


def _seed_agent(db, eco: Ecosystem, *, provider: str, model: str, slug: str) -> Agent:
    agent = Agent(
        slug=slug,
        name=f"Agent-{slug}",
        ecosystem_id=eco.id,
        enabled=True,
        provider=provider,
        model=model,
        settings={},
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


def test_heal_skips_text_generation_providers(db):
    """Agents with valid LLM providers are untouched (idempotent)."""
    suffix = uuid4().hex[:8]
    eco = _seed_ecosystem(db, suffix)
    agent = _seed_agent(
        db, eco,
        provider="openrouter",
        model="anthropic/claude-3.5-sonnet",
        slug=f"clean-{suffix}",
    )

    result = heal_misconfigured_agent_providers()

    assert result["checked"] >= 1
    # This specific agent is not in the healed list.
    healed_ids = {h["agent_id"] for h in result["healed"]}
    assert agent.id not in healed_ids

    db.refresh(agent)
    assert agent.provider == "openrouter"
    assert agent.model == "anthropic/claude-3.5-sonnet"


def test_heal_clears_non_llm_provider_from_agent(db):
    """The polluted-row repro: agent with provider='heygen' gets cleaned."""
    suffix = uuid4().hex[:8]
    eco = _seed_ecosystem(db, suffix)
    agent = _seed_agent(
        db, eco,
        provider="heygen",
        model="some-stale-model",
        slug=f"polluted-{suffix}",
    )

    result = heal_misconfigured_agent_providers()

    healed_ids = {h["agent_id"] for h in result["healed"]}
    assert agent.id in healed_ids
    healed_entry = next(h for h in result["healed"] if h["agent_id"] == agent.id)
    assert healed_entry["bad_provider"] == "heygen"

    db.refresh(agent)
    assert agent.provider is None, "provider must be nulled so cascade can re-resolve"
    assert agent.model is None, "stale model must also be cleared"


def test_heal_records_history_and_event(db):
    """Audit trail: provider_switch_history entry + DegradationEvent row."""
    suffix = uuid4().hex[:8]
    eco = _seed_ecosystem(db, suffix)
    agent = _seed_agent(
        db, eco,
        provider="tavily",
        model="tavily-search",
        slug=f"audit-{suffix}",
    )

    heal_misconfigured_agent_providers()

    db.refresh(agent)
    history = (agent.settings or {}).get("provider_switch_history", [])
    assert len(history) == 1
    entry = history[0]
    assert entry["original"] == "tavily"
    assert entry["original_model"] == "tavily-search"
    assert entry["new"] is None
    assert entry["reason"] == "self_healed_misconfigured_provider"

    events = (
        db.query(DegradationEvent)
        .filter(
            DegradationEvent.scope == "agent",
            DegradationEvent.entity_id == agent.id,
            DegradationEvent.triggered_by == "self_healing",
        )
        .all()
    )
    assert len(events) >= 1
    event = events[-1]
    assert event.event_type == "recovery"
    assert "tavily" in (event.reason or "")
    assert (event.metrics_snapshot or {}).get("bad_provider") == "tavily"


def test_heal_marks_open_degradation_state_recovered(db):
    """If the agent has an open DegradationState, mark it recovered."""
    suffix = uuid4().hex[:8]
    eco = _seed_ecosystem(db, suffix)
    agent = _seed_agent(
        db, eco,
        provider="sendgrid",
        model=None,
        slug=f"degraded-{suffix}",
    )
    state = DegradationState(
        scope="agent",
        entity_id=agent.id,
        status="disabled",
        reason="ghost from prior fallback bug",
        triggered_by="threshold_monitor",
        disabled_at=datetime.now(timezone.utc),
        recovery_mode="auto",
    )
    db.add(state)
    db.commit()

    heal_misconfigured_agent_providers()

    db.refresh(state)
    assert state.status == "healthy"
    assert state.recovered_by == "self_healing"
    assert state.recovered_at is not None


def test_heal_is_idempotent_after_run(db):
    """Running a second time over a healed agent does nothing more."""
    suffix = uuid4().hex[:8]
    eco = _seed_ecosystem(db, suffix)
    agent = _seed_agent(
        db, eco,
        provider="heygen",
        model="stale",
        slug=f"idempotent-{suffix}",
    )

    heal_misconfigured_agent_providers()
    db.refresh(agent)
    history_after_first = list((agent.settings or {}).get("provider_switch_history", []))

    second = heal_misconfigured_agent_providers()
    db.refresh(agent)
    history_after_second = list((agent.settings or {}).get("provider_switch_history", []))

    healed_ids_second = {h["agent_id"] for h in second["healed"]}
    assert agent.id not in healed_ids_second
    assert history_after_second == history_after_first
