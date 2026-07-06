"""Unit tests for the task-metasystem hardening (systemic fix for backlog
pile-ups). Three pillars:

* age-bound  — the stale one-shot reaper (`reap_stale_oneshot_tasks` +
  `_is_stale_oneshot`),
* loop-break — backbone-gated self-healing spawn (`_maybe_trigger_guard_analysis`),
* count-bound — idempotent Guard creation via the dedup spine
  (`create_guard_analysis_task` routes through `TaskService.create_task` with
  FUNCTION_SINGLETON).

All logic is exercised with fakes/mocks — no database.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import modules.tasks.task_recovery as tr

NOW = datetime(2026, 6, 20, 12, 0, tzinfo=timezone.utc)
OLD = NOW - timedelta(days=3)
FUTURE = NOW + timedelta(days=1)
CUTOFF = NOW - timedelta(hours=24)


def mk(**kw):
    base = dict(
        task_id="t",
        action_type="agent_conversation",
        status="scheduled",
        schedule=None,
        cron_expression=None,
        scheduled_for=None,
        next_run=None,
        created_at=NOW - timedelta(hours=1),
        last_error=None,
        error=None,
        updated_at=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


# --------------------------------------------------------------------------- #
# _is_stale_oneshot — the pure reaper predicate
# --------------------------------------------------------------------------- #
class TestIsStaleOneshot:
    def test_overdue_oneshot_is_stale(self):
        assert tr._is_stale_oneshot(mk(scheduled_for=OLD), CUTOFF) is True

    def test_recurring_is_exempt(self):
        assert tr._is_stale_oneshot(mk(schedule="0 9 * * *", scheduled_for=OLD), CUTOFF) is False
        assert tr._is_stale_oneshot(mk(cron_expression="0 9 * * *", scheduled_for=OLD), CUTOFF) is False

    def test_future_oneshot_not_stale(self):
        assert tr._is_stale_oneshot(mk(scheduled_for=FUTURE), CUTOFF) is False

    def test_fresh_oneshot_not_stale(self):
        assert tr._is_stale_oneshot(mk(created_at=NOW - timedelta(hours=1)), CUTOFF) is False

    def test_due_time_precedence(self):
        # scheduled_for absent -> next_run -> created_at
        assert tr._is_stale_oneshot(mk(scheduled_for=None, next_run=OLD), CUTOFF) is True
        assert tr._is_stale_oneshot(
            mk(scheduled_for=None, next_run=None, created_at=OLD), CUTOFF
        ) is True

    def test_naive_datetime_treated_as_utc(self):
        assert tr._is_stale_oneshot(mk(scheduled_for=OLD.replace(tzinfo=None)), CUTOFF) is True


# --------------------------------------------------------------------------- #
# reap_stale_oneshot_tasks — the age-bound reaper
# --------------------------------------------------------------------------- #
class _FakeQuery:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *a, **k):
        return self

    def order_by(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    def all(self):
        return self._rows


class _FakeSession:
    def __init__(self, rows):
        self._rows = rows
        self.committed = False

    def query(self, *a, **k):
        return _FakeQuery(self._rows)

    def commit(self):
        self.committed = True


@pytest.fixture(autouse=True)
def _patch_tuning(monkeypatch):
    # Avoid the cascading-config / DB resolver in unit tests.
    monkeypatch.setattr(
        tr, "_recovery_tuning",
        lambda: {"stale_oneshot_reap_hours": 24, "stale_reap_max_per_run": 1000},
    )


class TestReaper:
    def test_expires_only_stale_oneshots(self):
        rows = [
            mk(task_id="stale", scheduled_for=OLD),                       # -> expire
            mk(task_id="recurring", schedule="0 9 * * *", scheduled_for=OLD),  # exempt
            mk(task_id="future", scheduled_for=FUTURE),                   # skip
            mk(task_id="fresh", created_at=NOW - timedelta(hours=1)),     # skip
            mk(task_id="by_next", scheduled_for=None, next_run=OLD),      # -> expire
        ]
        db = _FakeSession(rows)
        res = tr.reap_stale_oneshot_tasks(db, now=NOW)

        assert res["reaped"] == 2
        expired = {r.task_id for r in rows if r.status == "expired"}
        assert expired == {"stale", "by_next"}
        # the recurring/future/fresh rows are untouched (defensive predicate)
        assert all(r.status == "scheduled" for r in rows if r.task_id not in expired)
        assert db.committed is True
        assert res["by_action"] == {"agent_conversation": 2}

    def test_sets_terminal_status_and_reason(self):
        row = mk(task_id="stale", action_type="stuck_task_analysis", scheduled_for=OLD)
        db = _FakeSession([row])
        tr.reap_stale_oneshot_tasks(db, now=NOW)
        assert row.status == "expired"
        assert "Reaped" in (row.last_error or "")
        assert row.updated_at == NOW

    def test_disabled_when_hours_nonpositive(self):
        db = _FakeSession([mk(task_id="x", scheduled_for=OLD)])
        res = tr.reap_stale_oneshot_tasks(db, reap_hours=0)
        assert res["reaped"] == 0 and res.get("disabled") is True
        assert db.committed is False

    def test_no_commit_when_nothing_reaped(self):
        db = _FakeSession([mk(task_id="future", scheduled_for=FUTURE)])
        res = tr.reap_stale_oneshot_tasks(db, now=NOW)
        assert res["reaped"] == 0
        assert db.committed is False


# --------------------------------------------------------------------------- #
# _maybe_trigger_guard_analysis — the backbone loop-break
# --------------------------------------------------------------------------- #
class TestBackboneGate:
    def test_skips_spawn_when_backbone_down(self, monkeypatch):
        import modules.tasks._llm_gate as gate
        monkeypatch.setattr(gate, "llm_backbone_blocked", lambda db=None: (True, "circuit open"))
        calls = {"create": 0}
        monkeypatch.setattr(
            tr, "create_guard_analysis_task",
            lambda db, a: calls.__setitem__("create", calls["create"] + 1),
        )
        out = tr._maybe_trigger_guard_analysis(db=object(), total_stuck=10, analysis={})
        assert out["triggered"] is False
        assert out["skipped_reason"] == "llm_backbone_down"
        assert calls["create"] == 0  # never spawned during an outage (loop-break)

    def test_spawns_when_healthy_and_warranted(self, monkeypatch):
        import modules.tasks._llm_gate as gate
        monkeypatch.setattr(gate, "llm_backbone_blocked", lambda db=None: (False, ""))
        monkeypatch.setattr(tr, "should_trigger_agent_analysis", lambda db, n, a: (True, None))
        monkeypatch.setattr(
            tr, "create_guard_analysis_task", lambda db, a: SimpleNamespace(task_id="guard-1")
        )
        out = tr._maybe_trigger_guard_analysis(db=object(), total_stuck=10, analysis={})
        assert out["triggered"] is True and out["task_id"] == "guard-1"

    def test_respects_pattern_cooldown(self, monkeypatch):
        import modules.tasks._llm_gate as gate
        monkeypatch.setattr(gate, "llm_backbone_blocked", lambda db=None: (False, ""))
        monkeypatch.setattr(
            tr, "should_trigger_agent_analysis", lambda db, n, a: (False, "cooldown 30min")
        )
        out = tr._maybe_trigger_guard_analysis(db=object(), total_stuck=10, analysis={})
        assert out["triggered"] is False and out["skipped_reason"] == "cooldown 30min"


# --------------------------------------------------------------------------- #
# create_guard_analysis_task — idempotent via the dedup spine (count-bound)
# --------------------------------------------------------------------------- #
class TestGuardDedup:
    def test_routes_through_function_singleton_and_skips_duplicate(self, monkeypatch):
        from modules.services.task_service import DedupeStrategy, TaskCreationResult

        guard = SimpleNamespace(id=15, name="Guard", slug="guard")
        admin = SimpleNamespace(id=1, slug="admin")

        class _Q:
            def __init__(self, result):
                self._r = result

            def filter(self, *a, **k):
                return self

            def first(self):
                return self._r

        class _DB:
            def query(self, model):
                name = getattr(model, "__name__", str(model))
                return _Q(guard if "Agent" in name else admin)

        captured = {}

        class _FakeService:
            def __init__(self, db):
                pass

            def create_task(self, **kw):
                captured.update(kw)
                # Simulate an already-pending diagnostic -> dedup skip.
                return TaskCreationResult(
                    task=SimpleNamespace(task_id="existing"), created=False
                )

        monkeypatch.setattr("modules.services.task_service.TaskService", _FakeService)

        analysis = {
            "total_stuck": 3, "patterns": {}, "affected_agents": {}, "affected_providers": {},
        }
        task = tr.create_guard_analysis_task(_DB(), analysis)

        # The structural fix: dedup on the FUNCTION_SINGLETON key, and a second
        # call while one is pending returns the existing task (no new row).
        assert captured["dedupe_strategy"] == DedupeStrategy.FUNCTION_SINGLETON
        assert captured["action_type"] == "stuck_task_analysis"
        assert captured["function_name"] == "execute_agent_task"
        assert task.task_id == "existing"
