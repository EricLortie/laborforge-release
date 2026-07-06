"""Perf-tier-1 contract guards for dashboard snapshot generation.

Background — June 2026 snapshot perf audit
------------------------------------------

The snapshot generator was taking ~160 seconds per run with very
little data, because the query COUNT was the bottleneck (~300-500
round-trips per snapshot) rather than individual query speed.

Two Tier-1 changes:

  1. ``_normalize_windows`` default reduced from ["1d", "7d", "30d"]
     to ["7d"]. Every per-window aggregation in the generator ran 3
     times under the old default; only 7d is consumed by /status and
     the default dashboard view. Callers needing other windows pass
     them explicitly.

  2. The per-ecosystem windowed-metrics block (line ~2214 of
     ``dashboard_snapshot_service.py``) was N+1: ``for window in
     normalized_windows: for eco in ecosystems: 2 COUNTs``. 3×18×2
     = 108 round-trips for an 18-ecosystem stack. Replaced with one
     GROUP BY per (metric, window) → 2 queries per window regardless
     of ecosystem count.

These tests pin both invariants so a future "let's give it a richer
default for power users" PR can't silently re-introduce the
regression.
"""

from __future__ import annotations

import inspect
import os
import re
from unittest.mock import MagicMock, patch

import pytest

from modules.services.dashboard_snapshot_service import DashboardSnapshotService


# ---------------------------------------------------------------------------
# _normalize_windows default + env override
# ---------------------------------------------------------------------------


class TestNormalizeWindowsDefault:
    """``_normalize_windows`` returns only 7d by default; respects env
    override; preserves caller-supplied lists.
    """

    def _service(self) -> DashboardSnapshotService:
        return DashboardSnapshotService(db=MagicMock())

    def test_default_is_seven_day_only(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LABORFORGE_SNAPSHOT_DEFAULT_WINDOWS", None)
            svc = self._service()
            assert svc._normalize_windows(None) == ["7d"], (
                "Default snapshot windows must be ``['7d']`` only. The "
                "previous default of ``['1d', '7d', '30d']`` tripled the "
                "per-window work in the snapshot generator and dominated "
                "the 160s wall-clock observed in the audit. If you want "
                "extra windows, pass them explicitly or set "
                "LABORFORGE_SNAPSHOT_DEFAULT_WINDOWS in env."
            )

    def test_default_is_seven_day_for_empty_list(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LABORFORGE_SNAPSHOT_DEFAULT_WINDOWS", None)
            svc = self._service()
            assert svc._normalize_windows([]) == ["7d"]

    def test_caller_supplied_windows_pass_through(self):
        svc = self._service()
        assert svc._normalize_windows(["1d", "7d", "30d"]) == ["1d", "7d", "30d"]

    def test_env_override_supplies_default(self):
        """Operators who want the pre-refactor behaviour can set
        ``LABORFORGE_SNAPSHOT_DEFAULT_WINDOWS=1d,7d,30d`` in env.
        """
        with patch.dict(os.environ, {"LABORFORGE_SNAPSHOT_DEFAULT_WINDOWS": "1d,7d,30d"}):
            svc = self._service()
            assert svc._normalize_windows(None) == ["1d", "7d", "30d"]

    def test_env_override_filters_unknown_values(self):
        with patch.dict(os.environ, {"LABORFORGE_SNAPSHOT_DEFAULT_WINDOWS": "1d,bogus,30d"}):
            svc = self._service()
            assert svc._normalize_windows(None) == ["1d", "30d"]

    def test_env_override_empty_falls_back_to_seven_day(self):
        with patch.dict(os.environ, {"LABORFORGE_SNAPSHOT_DEFAULT_WINDOWS": "  ,  "}):
            svc = self._service()
            assert svc._normalize_windows(None) == ["7d"]

    def test_invalid_window_strings_dropped(self):
        svc = self._service()
        # "5d" isn't in the allowed set; "7d" is.
        result = svc._normalize_windows(["7d", "5d", "30d"])
        assert "5d" not in result
        assert "7d" in result
        assert "30d" in result


# ---------------------------------------------------------------------------
# N+1 → GROUP BY contract
# ---------------------------------------------------------------------------


class TestPerEcosystemWindowedMetricsIsNotNPlusOne:
    """Source-inspection guard: the per-ecosystem windowed-metrics
    block must use GROUP BY (``group_by(WorkflowExecution.ecosystem_id)``
    et al), NOT a ``for ecosystem in ecosystems:`` loop of single-row
    COUNT() calls.

    The unit suite has no DB; we can't measure round-trip count
    directly. Source structure is the right proxy: the old shape
    contained ``for ecosystem in ecosystems`` inside the windowed
    block. If that string ever comes back, the test fires.
    """

    def _platform_snapshot_source(self) -> str:
        return inspect.getsource(DashboardSnapshotService.generate_platform_snapshot)

    def test_no_per_ecosystem_count_loop_inside_window_loop(self):
        src = self._platform_snapshot_source()
        # Locate the per-ecosystem-windowed-metrics block. It's
        # anchored by the "1a." comment header in the generator.
        section_start = src.find("1a. Per-ecosystem windowed activity")
        if section_start == -1:
            pytest.skip(
                "Anchor comment for per-ecosystem windowed-metrics block "
                "moved; update this test's anchor."
            )
        # The block ends before the next numbered comment ("2." or so).
        section_end = src.find("# 2.", section_start)
        if section_end == -1:
            section_end = section_start + 4000
        block = src[section_start:section_end]

        # The N+1 telltale: ``for ecosystem in ecosystems:`` directly
        # inside the per-window loop. If this string reappears, someone
        # reintroduced the regression.
        assert "for ecosystem in ecosystems:" not in block, (
            "Per-ecosystem windowed-metrics block contains a per-"
            "ecosystem for-loop again — that's the N+1 pattern (3 "
            "windows × N ecosystems × 2 metrics = 6N round-trips) "
            "the perf-tier-1 PR replaced with GROUP BY. If you need "
            "per-ecosystem custom logic, do it after a single GROUP "
            "BY pulls the totals."
        )

    def test_block_uses_group_by(self):
        src = self._platform_snapshot_source()
        section_start = src.find("1a. Per-ecosystem windowed activity")
        if section_start == -1:
            pytest.skip("anchor moved")
        section_end = src.find("# 2.", section_start)
        if section_end == -1:
            section_end = section_start + 4000
        block = src[section_start:section_end]
        assert "group_by(WorkflowExecution.ecosystem_id)" in block, (
            "Per-ecosystem windowed-metrics block should aggregate "
            "workflow executions via ``group_by(WorkflowExecution."
            "ecosystem_id)``. If you replaced the GROUP BY with "
            "something else, update this test."
        )
        assert "group_by(MCPToolCallLog.ecosystem_id)" in block, (
            "Per-ecosystem windowed-metrics block should aggregate "
            "tool calls via ``group_by(MCPToolCallLog.ecosystem_id)``."
        )

    def test_block_uses_ecosystem_id_in_clause(self):
        """The GROUP BY should be bounded by an ``IN (...)`` clause on
        ecosystem_id so we don't scan rows from deactivated/deleted
        ecosystems.
        """
        src = self._platform_snapshot_source()
        section_start = src.find("1a. Per-ecosystem windowed activity")
        if section_start == -1:
            pytest.skip("anchor moved")
        section_end = src.find("# 2.", section_start)
        if section_end == -1:
            section_end = section_start + 4000
        block = src[section_start:section_end]
        assert "ecosystem_id.in_(eco_ids)" in block, (
            "GROUP BY should be filtered by ``ecosystem_id.in_(eco_ids)`` "
            "to bound the scan to active ecosystems only — otherwise "
            "the perf win is partially undone by reading rows from "
            "soft-deleted/inactive ecosystems we'll discard anyway."
        )


# ---------------------------------------------------------------------------
# Data-shape regression guards (the output structure must be unchanged)
# ---------------------------------------------------------------------------


class TestDataShapeIsPreserved:
    """The Tier-1 perf changes must NOT alter the snapshot output shape.
    Consumers (frontend dashboards, /status) read ``ecosystem_metrics``
    and ``ecosystem_metrics_by_window`` with specific key names.
    """

    def test_per_ecosystem_metrics_shape_seven_day(self):
        """``ecosystem_metrics`` (back-compat top-level alias) must
        carry ``workflow_executions_7d`` and ``tool_calls_7d`` per eco.

        Verified via source-inspection of the dict-comprehension
        because actually running the snapshot needs a DB.
        """
        src = inspect.getsource(DashboardSnapshotService.generate_platform_snapshot)
        # The 7d back-compat dict comprehension must still produce
        # these keys.
        assert "workflow_executions_7d" in src, (
            "Back-compat alias ``workflow_executions_7d`` removed from "
            "the ecosystem_metrics dict — frontend dashboards that "
            "read this key will silently see 0."
        )
        assert "tool_calls_7d" in src, (
            "Back-compat alias ``tool_calls_7d`` removed."
        )

    def test_by_window_dict_shape_preserved(self):
        src = inspect.getsource(DashboardSnapshotService.generate_platform_snapshot)
        # The per-window dict must keep the inner ``workflow_executions``
        # / ``tool_calls`` shape consumers depend on.
        assert '"workflow_executions": int(' in src or "'workflow_executions':" in src, (
            "The per-window dict's inner shape changed — must still "
            "include ``workflow_executions`` as an int field."
        )
        assert '"tool_calls": int(' in src or "'tool_calls':" in src, (
            "The per-window dict's inner shape changed — must still "
            "include ``tool_calls`` as an int field."
        )
