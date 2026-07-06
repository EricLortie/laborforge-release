"""LF-3: bound the unbounded LLM-backbone-down deferral.

`deferred_backbone_down` defers a stuck task 30 min and consumes no retry, so a
task could be deferred forever with no operator signal — the 20-day-overdue
compliance jobs the audit flagged. The fix counts consecutive deferrals
(`Task.deferral_count`, reset on a successful run) and, once the count crosses a
configurable chronic threshold, raises ONE operator review signal — while the
task keeps deferring (never failed), preserving outage resilience.

Hermetic: no DB, no LLM.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import modules.tasks.task_recovery as tr
from modules.scheduler import UnifiedTaskScheduler


def _stuck_task(**kw):
    defaults = dict(
        task_id="t-1",
        task_type="agent_conversation",
        function_name="execute_agent_task",  # not a RAG task -> redundant check is a no-op
        status="scheduled",
        scheduled_for=None,
        next_run=None,
        error=None,
        last_error=None,
        updated_at=None,
        deferral_count=0,
        ecosystem_id=1,
    )
    defaults.update(kw)
    return SimpleNamespace(**defaults)


def _force_backbone_down(monkeypatch):
    # llm_backbone_blocked is imported inside the function from _llm_gate.
    monkeypatch.setattr(
        "modules.tasks._llm_gate.llm_backbone_blocked",
        lambda db=None: (True, "Provider credits exhausted"),
    )


def test_backbone_deferral_increments_count(monkeypatch):
    _force_backbone_down(monkeypatch)
    monkeypatch.setattr(tr, "_chronic_deferral_count", lambda: 0)  # escalation disabled
    escalate = Mock()
    monkeypatch.setattr(tr, "_escalate_chronic_deferral", escalate)

    task = _stuck_task(deferral_count=0)
    res = tr.reset_stuck_scheduled_task(MagicMock(), task)

    assert res["action"] == "deferred_backbone_down"
    assert task.deferral_count == 1
    assert res["deferral_count"] == 1
    assert res["success"] is True
    escalate.assert_not_called()  # 0 disables escalation
    assert "escalated" not in res


def test_no_escalation_before_threshold(monkeypatch):
    _force_backbone_down(monkeypatch)
    monkeypatch.setattr(tr, "_chronic_deferral_count", lambda: 3)
    escalate = Mock(return_value=True)
    monkeypatch.setattr(tr, "_escalate_chronic_deferral", escalate)

    task = _stuck_task(deferral_count=0)
    tr.reset_stuck_scheduled_task(MagicMock(), task)  # 0 -> 1

    assert task.deferral_count == 1
    escalate.assert_not_called()


def test_escalation_fires_once_on_crossing(monkeypatch):
    _force_backbone_down(monkeypatch)
    monkeypatch.setattr(tr, "_chronic_deferral_count", lambda: 3)
    escalate = Mock(return_value=True)
    monkeypatch.setattr(tr, "_escalate_chronic_deferral", escalate)

    task = _stuck_task(deferral_count=2)

    # 2 -> 3 == threshold: escalate exactly once.
    res = tr.reset_stuck_scheduled_task(MagicMock(), task)
    assert task.deferral_count == 3
    assert res["escalated"] is True
    assert escalate.call_count == 1

    # 3 -> 4: past the threshold, no second escalation (no per-cycle spam).
    res2 = tr.reset_stuck_scheduled_task(MagicMock(), task)
    assert task.deferral_count == 4
    assert escalate.call_count == 1
    assert "escalated" not in res2


def test_successful_run_resets_deferral_count():
    scheduler = UnifiedTaskScheduler.__new__(UnifiedTaskScheduler)
    task = SimpleNamespace(
        deferral_count=7,
        consecutive_failures=3,
        circuit_breaker_status="open",
        circuit_opened_at=object(),
        error="x",
        last_error="y",
    )
    scheduler._reset_failure_tracking(task)
    assert task.deferral_count == 0
    assert task.consecutive_failures == 0
