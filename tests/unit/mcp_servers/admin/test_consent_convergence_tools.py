"""Tests for the admin MCP server's consent convergence tools.

Two tools — read + write. Both are thin adapters over
``modules.services.consent_convergence_service``; the service's own
behaviour is covered by tests/unit/services/test_consent_convergence_service.py.
This file pins:

  - ``get_consent_convergence_state`` returns the breakdown shape
    callers expect, with ``needs_attention`` true iff outstanding > 0
  - ``trigger_consent_convergence`` threads kwargs through to the
    service and surfaces the structured report
  - The write tool reports a service crash as ``success=False`` with
    a structured error rather than raising
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import patch, AsyncMock

import pytest


# ---------------------------------------------------------------------------
# Stand-ins for the underlying service + DB
# ---------------------------------------------------------------------------

class _FakeQuery:
    def __init__(self, rows):
        self._rows = list(rows)
        self._filters: List[Any] = []

    def filter(self, *args, **kwargs):
        self._filters.extend(args)
        return self

    def group_by(self, *args, **kwargs):
        return self

    def count(self) -> int:
        return len(self._apply())

    def all(self):
        # group_by tests: pair (status, count) when grouping by status
        clauses = [str(c) for c in self._filters]
        any_status_filter = any("consent_status" in c for c in clauses)
        if not any_status_filter:
            # No status filter — emulate group_by output
            from collections import Counter
            counter: Counter = Counter()
            for r in self._rows:
                counter[getattr(r, "consent_status", "unknown")] += 1
            return [(status, count) for status, count in counter.items()]
        return self._apply()

    def _apply(self):
        rows = list(self._rows)
        for clause in self._filters:
            text = str(clause).lower()
            try:
                right = clause.right.value
            except AttributeError:
                right = None
            if "consent_status" in text and right is not None and "==" in text:
                rows = [r for r in rows if getattr(r, "consent_status", None) == right]
            elif "updated_at" in text and right is not None and "<" in text:
                rows = [r for r in rows if getattr(r, "updated_at", None) and r.updated_at < right]
            elif "enabled" in text and right is not None:
                rows = [r for r in rows if getattr(r, "enabled", None) is right]
        return rows


class _FakeDB:
    def __init__(self, agents=(), consent_records=()):
        self._by_model: Dict[str, List[Any]] = {
            "Agent": list(agents),
            "AgentConsentRecord": list(consent_records),
        }
        self.closed = False

    def query(self, model, *args, **kwargs):
        name = getattr(model, "__name__", str(model))
        # SQLAlchemy func.count(...) gets passed alongside the column;
        # we don't actually use it — the FakeQuery's all() emits pairs.
        for key in self._by_model:
            if key in name:
                return _FakeQuery(self._by_model[key])
        return _FakeQuery([])

    def close(self):
        self.closed = True


def _make_agent(eid: int, enabled: bool) -> SimpleNamespace:
    return SimpleNamespace(id=eid, enabled=enabled)


def _make_record(
    rid: int, status: str, updated_at: Optional[datetime] = None
) -> SimpleNamespace:
    return SimpleNamespace(
        id=rid,
        consent_status=status,
        updated_at=updated_at or datetime.now(timezone.utc),
    )


def _server():
    """Bare ConsentConvergenceToolsMixin instance — no MCP framework wiring."""
    from modules.mcp_servers.admin.tools.consent_convergence_tools import (
        ConsentConvergenceToolsMixin,
    )
    return ConsentConvergenceToolsMixin.__new__(ConsentConvergenceToolsMixin)


# ---------------------------------------------------------------------------
# get_consent_convergence_state
# ---------------------------------------------------------------------------

def _make_mock_db(
    total_agents: int,
    active_agents: int,
    by_status: Dict[str, int],
    stalled_count: int = 0,
):
    """Build a MagicMock that emulates the query chains used by
    ``_get_consent_convergence_state``.

    The production code makes exactly four DB calls in order:
      1. db.query(Agent).count()                    → total_agents
      2. db.query(Agent).filter(...).count()        → active_agents
      3. db.query(...).group_by(...).all()          → [(status, count), ...]
      4. db.query(...).filter(...).count()          → stalled_count

    We pre-build each call's chain so `count()` returns the right
    value in order. Avoids the brittle clause-string heuristic the
    earlier version of this fixture used.
    """
    from unittest.mock import MagicMock

    db = MagicMock()
    db.close = MagicMock()

    # Build four pre-canned chains, queued via side_effect on db.query.
    chain_1 = MagicMock()
    chain_1.count.return_value = total_agents

    chain_2 = MagicMock()
    chain_2.filter.return_value = chain_2
    chain_2.count.return_value = active_agents

    chain_3 = MagicMock()
    chain_3.group_by.return_value = chain_3
    chain_3.all.return_value = [(status, count) for status, count in by_status.items()]

    chain_4 = MagicMock()
    chain_4.filter.return_value = chain_4
    chain_4.count.return_value = stalled_count

    db.query.side_effect = [chain_1, chain_2, chain_3, chain_4]
    return db


class TestGetConvergenceState:

    @pytest.mark.asyncio
    async def test_returns_breakdown_with_no_outstanding(self):
        db = _make_mock_db(
            total_agents=5, active_agents=5,
            by_status={"exempt": 2, "consented": 3},
            stalled_count=0,
        )
        with patch("modules.database.SessionLocal", return_value=db):
            result = await _server()._get_consent_convergence_state()

        assert result["success"] is True
        assert result["total_agents"] == 5
        assert result["active"] == 5
        assert result["inactive"] == 0
        assert result["outstanding"] == 0
        assert result["stalled"] == 0
        assert result["needs_attention"] is False
        assert result["recommendation"] is None
        assert result["by_consent_status"]["consented"] == 3

    @pytest.mark.asyncio
    async def test_flags_outstanding_with_recommendation(self):
        db = _make_mock_db(
            total_agents=6, active_agents=3,
            by_status={"exempt": 1, "consented": 2, "pending": 2, "in_progress": 1},
            stalled_count=0,
        )
        with patch("modules.database.SessionLocal", return_value=db):
            result = await _server()._get_consent_convergence_state()

        assert result["total_agents"] == 6
        assert result["active"] == 3
        assert result["inactive"] == 3
        assert result["outstanding"] == 3  # 2 pending + 1 in_progress
        assert result["stalled"] == 0
        assert result["needs_attention"] is True
        assert "trigger_consent_convergence" in (result["recommendation"] or "")

    @pytest.mark.asyncio
    async def test_stalled_count_surfaced(self):
        db = _make_mock_db(
            total_agents=10, active_agents=4,
            by_status={"exempt": 4, "in_progress": 6},
            stalled_count=2,
        )
        with patch("modules.database.SessionLocal", return_value=db):
            result = await _server()._get_consent_convergence_state()

        assert result["stalled"] == 2
        assert result["needs_attention"] is True
        assert "stalled" in (result["recommendation"] or "").lower()


# ---------------------------------------------------------------------------
# trigger_consent_convergence
# ---------------------------------------------------------------------------

class TestTriggerConvergence:

    @pytest.mark.asyncio
    async def test_threads_kwargs_to_service(self):
        # Mock the underlying service; assert it gets called with our args
        mock_report = SimpleNamespace(
            success=True,
            to_dict=lambda: {
                "total_candidates": 3,
                "processed": 3,
                "consented": 2,
                "deferred": 1,
                "stalled": 0,
                "failed": 0,
                "success": True,
            },
        )

        target = "modules.services.consent_convergence_service.converge_pending_consents"
        with patch(target, AsyncMock(return_value=mock_report)) as mock_converge:
            result = await _server()._trigger_consent_convergence(
                max_concurrent=8,
                time_budget_seconds=600,
                per_record_budget_seconds=120,
                stall_threshold_seconds=300,
            )

        mock_converge.assert_awaited_once()
        kwargs = mock_converge.await_args.kwargs
        assert kwargs["max_concurrent"] == 8
        assert kwargs["time_budget_seconds"] == 600
        assert kwargs["per_record_budget_seconds"] == 120
        assert kwargs["stall_threshold_seconds"] == 300

        assert result["success"] is True
        assert result["report"]["consented"] == 2

    @pytest.mark.asyncio
    async def test_service_crash_returns_structured_error(self):
        target = "modules.services.consent_convergence_service.converge_pending_consents"
        with patch(target, AsyncMock(side_effect=RuntimeError("oops"))):
            result = await _server()._trigger_consent_convergence()

        assert result["success"] is False
        assert "oops" in result["error"]
        assert "hint" in result

    @pytest.mark.asyncio
    async def test_partial_run_surfaces_success_false_from_report(self):
        # Service ran but had stalled/failed records — report.success is False
        mock_report = SimpleNamespace(
            success=False,
            to_dict=lambda: {
                "total_candidates": 5,
                "processed": 5,
                "consented": 2,
                "deferred": 1,
                "stalled": 1,
                "failed": 1,
                "success": False,
            },
        )

        target = "modules.services.consent_convergence_service.converge_pending_consents"
        with patch(target, AsyncMock(return_value=mock_report)):
            result = await _server()._trigger_consent_convergence()

        assert result["success"] is False  # Report's success bubbled up
        assert result["report"]["stalled"] == 1
        assert result["report"]["failed"] == 1
