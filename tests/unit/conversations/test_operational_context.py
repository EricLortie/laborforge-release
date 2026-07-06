"""Unit tests for operational_context (autonomous-turn platform snapshot)."""

from unittest.mock import MagicMock, Mock, patch

import pytest

from modules.conversations.operational_context import (
    build_operational_snapshot,
    conversation_type_is_autonomous,
    _scheduler_env_summary,
)


def test_conversation_type_is_autonomous():
    assert conversation_type_is_autonomous("agent-task")
    assert conversation_type_is_autonomous("journal")
    assert not conversation_type_is_autonomous("user-agent")
    assert not conversation_type_is_autonomous(None)


def test_scheduler_env_summary_includes_keys():
    s = _scheduler_env_summary()
    assert "queue_per_cycle=" in s
    assert "max_active_agent=" in s


@patch("modules.conversations.instance_context.get_instance_config_dict", return_value={})
@patch("modules.seeding_gate.is_in_warmup_period", return_value=False)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
def test_build_operational_snapshot_composes_lines(_seed, _warm, _inst):
    """Uses mocked ORM chain to avoid DB."""
    eco = Mock()
    eco.is_active = True
    eco.slug = "brand"

    agent = Mock()
    agent.enabled = True

    d1 = Mock()
    d1.scope = "ecosystem"
    d1.status = "degraded"
    d1.reason = "rate limit"

    n = 0

    def query(_model):
        nonlocal n
        n += 1
        qm = MagicMock()
        if n == 1:
            qm.filter.return_value.first.return_value = eco
        elif n == 2:
            qm.filter.return_value.first.return_value = agent
        elif n == 3:
            qm.filter.return_value.scalar.return_value = 0
        elif n == 4:
            qm.filter.return_value.all.return_value = [d1]
        else:
            pytest.fail(f"unexpected query call {n}")
        return qm

    db = MagicMock()
    db.query.side_effect = query

    out = build_operational_snapshot(db, ecosystem_id=2, agent_id=9)
    assert "## Operational snapshot" in out
    assert "Ecosystem `brand`" in out
    assert "Degradation (non-healthy)" in out
    assert "ecosystem: degraded" in out
    assert "rate limit" in out
    assert "Scheduler env caps" in out
    assert n == 4
