"""Pin the regression: when a scheduled task's target agent is disabled,
the guard MUST return ``deferred=True`` + ``resume_after_seconds`` so the
dispatcher reschedules the task instead of marking it ``status=skipped``
permanently.

Why this exists
---------------
The seed creates per-agent scheduled work (knowledge-graph builds,
content-freshness sweeps, Dev Standup cadence, etc.) immediately when
job templates are installed. The dispatcher fires those tasks promptly
— but during the seed window the agents are still in pre-consent
onboarding (``is_active=False``). Before this fix, the
``agent_disabled`` guard returned a plain skip signal with no deferral
metadata, the dispatcher branch at line ~840 of ``scheduled_tasks.py``
then marked the task ``status=skipped`` forever, and the cadence work
never started even after the agent consented to activation 30s later.

Observed live on 2026-05-23 reset: POLYGONE lost 75 of its scheduled
tasks (every Dev Standup / Architecture Review / Weekly Knowledge
Graph slot) to this race. The agents woke up to silence.

Fix: the guard returns the same shape as the ``provider_unhealthy``
guard right below it — ``deferred=True, resume_after_seconds=300`` —
which the dispatcher routes through the "deferred one-time task"
branch that bumps ``scheduled_for`` and keeps ``status=scheduled``.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import Agent, Ecosystem
from modules.tasks.scheduled_tasks import check_task_execution_allowed


@pytest.fixture
def db(db_session):
    """Alias to the shared SAVEPOINT-isolated session (tests/_db_isolation.py).

    The earlier runs of this file leaked ``guard-test-*`` ecosystems
    into the live dev DB — 17+ rows confirmed via integrity audit.
    """
    return db_session


@pytest.fixture
def ecosystem(db):
    e = Ecosystem(
        name=f"GuardTest-{uuid4().hex[:6]}",
        slug=f"guard-test-{uuid4().hex[:6]}",
        description="agent-disabled deferral test eco",
        is_active=True,
        settings={},
    )
    db.add(e)
    db.commit()
    db.refresh(e)
    return e


def _bypass_unrelated_guards(monkeypatch):
    """Make every pre-agent-check guard return 'allowed' so we isolate the
    behavior of the ``agent_disabled`` branch."""
    import modules.seeding_gate as sg
    monkeypatch.setattr(sg, "is_seeding_in_progress", lambda: False)
    monkeypatch.setattr(sg, "is_in_warmup_period", lambda: False)
    monkeypatch.setattr(sg, "get_warmup_remaining_seconds", lambda: 0)

    # Ecosystem-availability layer — return None so we don't trip on
    # degraded-ecosystem heuristics in a fresh test eco. The convention in
    # this module is: truthy result = degraded/skip, None = available/allow.
    import modules.services.degradation_message_service as dms
    monkeypatch.setattr(dms, "check_ecosystem_availability", lambda *_a, **_kw: None)
    monkeypatch.setattr(dms, "check_agent_availability", lambda *_a, **_kw: None)

    # Load-state should let everything through for this isolated test.
    import modules.services.load_state_service as lss
    class _AllowAll:
        def __init__(self, _db): pass
        def evaluate_task_policy(self, *_a, **_kw):
            return {"allowed": True}
    monkeypatch.setattr(lss, "LoadStateService", _AllowAll)


def test_agent_disabled_returns_deferred(db, ecosystem, monkeypatch):
    """The core regression: an inactive agent yields a deferred skip,
    not a permanent one. Without the deferral flags, the dispatcher
    permanently marks the task ``skipped`` on first dispatch."""
    _bypass_unrelated_guards(monkeypatch)

    a = Agent(
        name=f"InactiveAgent-{uuid4().hex[:6]}",
        slug=f"inactive-agent-{uuid4().hex[:6]}",
        ecosystem_id=ecosystem.id,
        is_active=False,  # ← the condition under test
        provider="openrouter",
        model="deepseek/deepseek-v4-pro",
    )
    db.add(a)
    db.commit()
    db.refresh(a)

    result = check_task_execution_allowed(
        db=db,
        ecosystem_id=ecosystem.id,
        agent_id=a.id,
        task_id="test-agent-disabled-deferral",
        task_type="agent_conversation",
        check_provider_health=False,
    )

    assert result is not None, "guard should return a skip dict, not allow"
    assert result.get("skipped") is True
    assert result.get("reason") == "agent_disabled"
    # The load-bearing assertions:
    assert result.get("deferred") is True, (
        "agent_disabled MUST include deferred=True so the dispatcher "
        "reschedules instead of permanently marking the task skipped"
    )
    assert isinstance(result.get("resume_after_seconds"), int)
    assert result["resume_after_seconds"] >= 60, (
        "resume_after_seconds must be >= 60 to satisfy the dispatcher's "
        "_guard_retry_delay_seconds floor"
    )


def test_active_agent_passes_the_guard(db, ecosystem, monkeypatch):
    """Sanity: an active agent doesn't trip the disabled guard. (This
    pins that we didn't accidentally make the guard always defer.)"""
    _bypass_unrelated_guards(monkeypatch)

    a = Agent(
        name=f"ActiveAgent-{uuid4().hex[:6]}",
        slug=f"active-agent-{uuid4().hex[:6]}",
        ecosystem_id=ecosystem.id,
        is_active=True,
        provider="openrouter",
        model="deepseek/deepseek-v4-pro",
    )
    db.add(a)
    db.commit()
    db.refresh(a)

    result = check_task_execution_allowed(
        db=db,
        ecosystem_id=ecosystem.id,
        agent_id=a.id,
        task_id="test-active-agent-passes",
        task_type="agent_conversation",
        check_provider_health=False,
    )

    # Allowed → returns None
    assert result is None, (
        f"active agent should pass the guard, got skip dict instead: {result!r}"
    )


def test_deferred_shape_matches_dispatcher_retry_helper(db, ecosystem, monkeypatch):
    """The deferred signal must be exactly the shape that
    ``_guard_retry_delay_seconds`` honors — both ``deferred`` truthy
    AND ``resume_after_seconds`` set. (One without the other is a
    silent regression we'd never catch otherwise: the guard returns
    `skipped=True` and the dispatcher marks it permanently skipped.)"""
    _bypass_unrelated_guards(monkeypatch)

    a = Agent(
        name=f"DeferShapeAgent-{uuid4().hex[:6]}",
        slug=f"defer-shape-{uuid4().hex[:6]}",
        ecosystem_id=ecosystem.id,
        is_active=False,
        provider="openrouter",
        model="deepseek/deepseek-v4-pro",
    )
    db.add(a)
    db.commit()
    db.refresh(a)

    result = check_task_execution_allowed(
        db=db,
        ecosystem_id=ecosystem.id,
        agent_id=a.id,
        task_id="test-defer-shape",
        task_type="agent_conversation",
        check_provider_health=False,
    )

    # Run the actual helper against the result to confirm the dispatcher
    # would compute a real retry delay (not None).
    from modules.tasks.scheduled_tasks import _guard_retry_delay_seconds
    delay = _guard_retry_delay_seconds(result)
    assert delay is not None and delay >= 60, (
        f"dispatcher's retry-delay helper must return a usable delay; "
        f"got {delay!r} from guard result {result!r}"
    )
