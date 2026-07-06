"""Unit tests for AutonomyAuditService.

The raw DB fetches (`_fetch_status_histogram`, `_fetch_audited_rows`) and the
name/autonomy lookups are isolated, so the aggregation + slop-signal logic is
tested against fabricated Task-like rows with no database — mirroring the real
prod backlog (a Guard `stuck_task_analysis` pile-up, provider-degraded
`agent_conversation` failures, and a clean recurring cadence).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from modules.services.autonomy_audit_service import (
    AutonomyAuditService,
    render_audit_summary,
)

NOW = datetime.now(timezone.utc)


def mk(**kw):
    """A Task-like row with sensible defaults."""
    base = dict(
        task_id="t",
        ecosystem_id=1,
        status="scheduled",
        task_type="job_scheduled_work",
        task_category="workflow",
        action_type="agent_conversation",
        priority="normal",
        created_by="system",
        target_agent_id=None,
        created_by_agent_id=None,
        schedule=None,
        cron_expression=None,
        scheduled_for=None,
        next_run=None,
        last_error=None,
        error=None,
        consecutive_failures=0,
        total_failures=0,
        circuit_breaker_status="closed",
    )
    base.update(kw)
    return SimpleNamespace(**base)


class _FakeAudit(AutonomyAuditService):
    """Feeds fabricated rows; overrides every method that touches self.db."""

    def __init__(self, rows, histogram=None, eco_names=None, agent_names=None, autonomy=None):
        self._rows = rows
        self._hist = histogram or {}
        self._eco = eco_names or {1: "Admin Ecosystem", 7: "Hipster Energy"}
        self._agents = agent_names or {15: "Guard", 22: "Robopsychologist"}
        self._auto = autonomy or {
            "success": True, "mode": "paused", "source": "operator",
            "blocked": ["autonomous_tasks"],
        }

    def _fetch_status_histogram(self, ecosystem_id, platform):
        return dict(self._hist)

    def _fetch_audited_rows(self, ecosystem_id, statuses, platform):
        rows = [r for r in self._rows if r.status in statuses]
        if not platform:
            rows = [r for r in rows if r.ecosystem_id == ecosystem_id]
        return rows

    def _ecosystem_names(self):
        return dict(self._eco)

    def _agent_names(self):
        return dict(self._agents)

    def _autonomy_status(self, ecosystem_id):
        return dict(self._auto)


def _as_dict(items):
    return {d["key"]: d["count"] for d in items}


def _label_counts(items):
    return {d["label"]: d["count"] for d in items}


def test_buckets_and_cadence():
    rows = [
        mk(action_type="agent_conversation", schedule="0 9 * * *", task_type="agent_check_in"),
        mk(action_type="agent_conversation", scheduled_for=NOW + timedelta(hours=1)),
        mk(action_type="stuck_task_analysis", task_type="system_diagnostic"),  # no cadence
    ]
    snap = _FakeAudit(rows).build_snapshot()
    sched = snap["by_status"]["scheduled"]
    assert sched["count"] == 3
    assert _as_dict(sched["by_action_type"]) == {
        "agent_conversation": 2, "stuck_task_analysis": 1
    }
    assert sched["cadence"] == {"recurring": 1, "oneshot": 1, "none": 1}


def test_overdue_detection():
    rows = [
        mk(task_id="old", next_run=NOW - timedelta(days=3)),
        mk(task_id="future", next_run=NOW + timedelta(hours=2)),
        mk(task_id="nodate"),
    ]
    sched = _FakeAudit(rows).build_snapshot()["by_status"]["scheduled"]
    assert sched["overdue"]["count"] == 1
    assert sched["overdue"]["worst"][0]["task_id"] == "old"
    assert sched["overdue"]["worst"][0]["overdue_days"] == 3.0
    # the future-dated one shows in next_to_fire, not overdue
    assert sched["next_to_fire"]["future_dated"] == 1
    assert sched["next_to_fire"]["soonest"][0]["task_id"] == "future"


def test_failing_reason_buckets():
    rows = [
        mk(last_error="activity_blocked: deferred (LLM backbone down: provider-level)"),
        mk(last_error="circuit breaker is OPEN — failing fast"),
        mk(total_failures=4, last_error="ValueError: boom"),
        mk(),  # healthy
    ]
    sched = _FakeAudit(rows).build_snapshot()["by_status"]["scheduled"]
    assert sched["failing"]["count"] == 3
    assert sched["failing"]["provider_degraded"] == 2  # backbone + circuit
    assert sched["failing"]["other_error"] == 1


def test_duplicate_pileup_signal_high_severity():
    # 55 identical one-shot stuck_task_analysis by Guard#15 in eco 1 (the prod shape)
    rows = [
        mk(task_id=f"stuck{i}", action_type="stuck_task_analysis",
           task_type="system_diagnostic", target_agent_id=15,
           next_run=NOW - timedelta(days=2))
        for i in range(55)
    ]
    snap = _FakeAudit(rows).build_snapshot()
    dups = snap["by_status"]["scheduled"]["duplicates"]
    assert dups["signature_count"] == 1
    assert dups["rows_covered"] == 55
    assert dups["top"][0]["count"] == 55
    assert dups["top"][0]["action_type"] == "stuck_task_analysis"

    pileups = [s for s in snap["slop_signals"] if s["signal"] == "duplicate_pileup"]
    assert pileups and pileups[0]["severity"] == "high"
    assert pileups[0]["count"] == 55
    # overdue backlog also flagged (55 >= CLUSTER_FLAG_MIN)
    assert any(s["signal"] == "overdue_backlog" for s in snap["slop_signals"])
    assert snap["recommendations"]  # non-empty, severity-ordered


def test_no_dup_signal_below_threshold():
    rows = [mk(task_id=f"x{i}", action_type="agent_conversation", target_agent_id=22) for i in range(3)]
    snap = _FakeAudit(rows).build_snapshot()
    # 3 identical < DUP_SIGNATURE_MIN(5): duplicates tracked but NOT a slop signal
    assert snap["by_status"]["scheduled"]["duplicates"]["rows_covered"] == 3
    assert not [s for s in snap["slop_signals"] if s["signal"] == "duplicate_pileup"]


def test_platform_scope_includes_ecosystem_bucket_and_all_rows():
    rows = [mk(ecosystem_id=1), mk(ecosystem_id=7), mk(ecosystem_id=7)]
    snap = _FakeAudit(rows).build_snapshot(ecosystem_id=None)
    assert snap["scope"]["platform_wide"] is True
    sched = snap["by_status"]["scheduled"]
    assert sched["count"] == 3
    assert "by_ecosystem" in sched
    assert _label_counts(sched["by_ecosystem"])["Hipster Energy (7)"] == 2


def test_ecosystem_scope_filters_rows_and_omits_ecosystem_bucket():
    rows = [mk(ecosystem_id=1), mk(ecosystem_id=7), mk(ecosystem_id=7)]
    snap = _FakeAudit(rows).build_snapshot(ecosystem_id=7)
    assert snap["scope"]["platform_wide"] is False
    sched = snap["by_status"]["scheduled"]
    assert sched["count"] == 2  # only eco 7
    assert "by_ecosystem" not in sched


def test_empty_backlog_is_healthy():
    snap = _FakeAudit([]).build_snapshot()
    assert snap["by_status"]["scheduled"]["count"] == 0
    assert snap["slop_signals"] == []
    assert "healthy" in snap["recommendations"][0].lower()


def test_paused_block_has_no_overdue_or_next_fire():
    rows = [mk(status="paused", schedule="0 9 * * *", task_type="agent_check_in",
               next_run=NOW - timedelta(days=5))]
    snap = _FakeAudit(rows).build_snapshot()
    paused = snap["by_status"]["paused"]
    assert paused["count"] == 1
    # overdue/next_to_fire are scheduled-only concepts
    assert paused["overdue"]["count"] == 0
    assert "next_to_fire" not in paused


def test_autonomy_status_and_summary_render():
    rows = [mk(action_type="agent_conversation", next_run=NOW - timedelta(days=1)),
            mk(status="paused", schedule="0 9 * * *")]
    snap = _FakeAudit(rows).build_snapshot()
    assert snap["autonomy_status"]["mode"] == "paused"
    summary = render_audit_summary(snap)
    assert "Autonomy/task audit" in summary
    assert "paused" in summary
    assert "scheduled" in summary
