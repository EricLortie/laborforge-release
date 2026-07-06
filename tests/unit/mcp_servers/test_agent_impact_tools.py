"""Tests for the diagnostics MCP server's agent-impact tools mixin.

These tests pin the MCP-surface contract:

  - Each tool dispatches to AgentImpactService and returns
    {"status": "ok", ...} on success.
  - ValueError from the service surfaces as
    {"status": "error", "error": <msg>} (NOT an unhandled exception).
  - The DB session is always closed in finally.
  - list_consumption_signals returns the registered descriptors.

We instantiate the mixin via __new__ so we don't need to spin up a real
BaseMCPServer / FastMCP runtime — the tools are async methods that only
depend on ``self._get_db_session()``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from modules.services.agent_impact_service import (
    ImpactReport,
    InterventionDelta,
    OrphanOutput,
    PeerComparison,
    ROIReport,
    RepetitionGroup,
)


# ---------------------------------------------------------------------------
# Mixin instantiation helper
# ---------------------------------------------------------------------------


def _mixin_with_db(db) -> Any:
    from modules.mcp_servers.diagnostics.tools.agent_impact import (
        AgentImpactToolsMixin,
    )

    inst = AgentImpactToolsMixin.__new__(AgentImpactToolsMixin)
    inst._get_db_session = MagicMock(return_value=db)  # type: ignore[attr-defined]
    return inst


def _fake_db():
    db = MagicMock()
    db.close = MagicMock()
    return db


# ---------------------------------------------------------------------------
# list_consumption_signals
# ---------------------------------------------------------------------------


class TestListConsumptionSignals:
    @pytest.mark.asyncio
    async def test_returns_registered_signals(self):
        inst = _mixin_with_db(_fake_db())
        result = await inst.list_consumption_signals()
        assert result["status"] == "ok"
        names = {s["name"] for s in result["signals"]}
        assert "human_reply" in names
        assert "cost" in names
        # Each entry has the documented keys
        sample = result["signals"][0]
        for key in ("name", "description", "sign", "default_weight"):
            assert key in sample


# ---------------------------------------------------------------------------
# measure_agent_impact
# ---------------------------------------------------------------------------


class TestMeasureAgentImpactTool:
    @pytest.mark.asyncio
    async def test_dispatches_to_service_and_returns_report(self):
        db = _fake_db()
        inst = _mixin_with_db(db)

        fake_report = ImpactReport(
            agent_id=7,
            window_start=datetime(2026, 5, 1, tzinfo=timezone.utc),
            window_end=datetime(2026, 5, 2, tzinfo=timezone.utc),
            signals=[],
            total_score=12.5,
            raw_message_count=99,
        )

        with patch(
            "modules.services.agent_impact_service.AgentImpactService.measure",
            return_value=fake_report,
        ) as measure_call:
            result = await inst.measure_agent_impact(
                target_agent_id=7, window_hours=24, signal_names=["human_reply"]
            )

        assert result["status"] == "ok"
        assert result["report"]["agent_id"] == 7
        assert result["report"]["total_score"] == 12.5
        assert result["report"]["raw_message_count"] == 99
        # Service was called with the right primary arg
        measure_call.assert_called_once()
        args, kwargs = measure_call.call_args
        assert args[0] == 7
        assert kwargs["window_hours"] == 24
        assert kwargs["signal_names"] == ["human_reply"]
        # DB session was closed
        db.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_value_error_returns_error_envelope(self):
        db = _fake_db()
        inst = _mixin_with_db(db)
        with patch(
            "modules.services.agent_impact_service.AgentImpactService.measure",
            side_effect=ValueError("unknown signal x"),
        ):
            result = await inst.measure_agent_impact(target_agent_id=1)
        assert result["status"] == "error"
        assert "unknown signal x" in result["error"]
        db.close.assert_called_once()


# ---------------------------------------------------------------------------
# compute_agent_roi
# ---------------------------------------------------------------------------


class TestComputeAgentROITool:
    @pytest.mark.asyncio
    async def test_returns_roi_payload(self):
        db = _fake_db()
        inst = _mixin_with_db(db)

        roi = ROIReport(
            agent_id=3,
            window_start=datetime(2026, 5, 1, tzinfo=timezone.utc),
            window_end=datetime(2026, 5, 2, tzinfo=timezone.utc),
            impact_score=20.0,
            cost_usd=2.50,
            cost_per_consumption_event=0.5,
            consumption_events=5,
            pricing_known_pct=0.9,
        )
        with patch(
            "modules.services.agent_impact_service.AgentImpactService.compute_roi",
            return_value=roi,
        ):
            result = await inst.compute_agent_roi(target_agent_id=3, window_hours=24)
        assert result["status"] == "ok"
        assert result["roi"]["consumption_events"] == 5
        assert result["roi"]["cost_per_consumption_event"] == 0.5
        assert result["roi"]["cost_usd"] == 2.5
        db.close.assert_called_once()


# ---------------------------------------------------------------------------
# find_orphan_agent_output
# ---------------------------------------------------------------------------


class TestFindOrphanAgentOutputTool:
    @pytest.mark.asyncio
    async def test_returns_orphan_list(self):
        db = _fake_db()
        inst = _mixin_with_db(db)
        orphans = [
            OrphanOutput(
                message_id=10,
                conversation_id=5,
                created_at=datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc),
                isolation_minutes=120.5,
                reasons=["no_user_reply", "no_agent_reply", "no_positive_reaction"],
                excerpt="hello world",
            )
        ]
        with patch(
            "modules.services.agent_impact_service.AgentImpactService.find_orphans",
            return_value=orphans,
        ):
            result = await inst.find_orphan_agent_output(
                target_agent_id=1, window_hours=24, min_isolation_minutes=60
            )
        assert result["status"] == "ok"
        assert result["orphan_count"] == 1
        item = result["orphans"][0]
        assert item["message_id"] == 10
        assert item["isolation_minutes"] == 120.5
        assert item["reasons"] == ["no_user_reply", "no_agent_reply", "no_positive_reaction"]
        assert item["excerpt"] == "hello world"
        db.close.assert_called_once()


# ---------------------------------------------------------------------------
# detect_agent_repetition
# ---------------------------------------------------------------------------


class TestDetectAgentRepetitionTool:
    @pytest.mark.asyncio
    async def test_returns_groups(self):
        db = _fake_db()
        inst = _mixin_with_db(db)
        groups = [
            RepetitionGroup(
                representative_id=1,
                representative_excerpt="hi",
                member_ids=[1, 2, 3],
                similarity=0.92,
                method="text",
            )
        ]
        with patch(
            "modules.services.agent_impact_service.AgentImpactService.detect_repetition",
            return_value=groups,
        ):
            result = await inst.detect_agent_repetition(
                target_agent_id=1, window_hours=24, method="text"
            )
        assert result["status"] == "ok"
        assert result["group_count"] == 1
        assert result["groups"][0]["member_ids"] == [1, 2, 3]
        assert result["groups"][0]["similarity"] == 0.92
        db.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_invalid_method_returns_error(self):
        db = _fake_db()
        inst = _mixin_with_db(db)
        with patch(
            "modules.services.agent_impact_service.AgentImpactService.detect_repetition",
            side_effect=ValueError("unknown method 'bogus'"),
        ):
            result = await inst.detect_agent_repetition(
                target_agent_id=1, method="bogus"
            )
        assert result["status"] == "error"
        assert "unknown method" in result["error"]


# ---------------------------------------------------------------------------
# compare_agent_to_peers
# ---------------------------------------------------------------------------


class TestCompareAgentToPeersTool:
    @pytest.mark.asyncio
    async def test_returns_peer_comparison(self):
        db = _fake_db()
        inst = _mixin_with_db(db)

        target = ImpactReport(
            agent_id=1,
            window_start=datetime(2026, 5, 1, tzinfo=timezone.utc),
            window_end=datetime(2026, 5, 2, tzinfo=timezone.utc),
            signals=[],
            total_score=10.0,
            raw_message_count=4,
        )
        peers = [
            ImpactReport(
                agent_id=2,
                window_start=target.window_start,
                window_end=target.window_end,
                signals=[],
                total_score=5.0,
                raw_message_count=1,
            ),
            ImpactReport(
                agent_id=3,
                window_start=target.window_start,
                window_end=target.window_end,
                signals=[],
                total_score=15.0,
                raw_message_count=8,
            ),
        ]
        comparison = PeerComparison(target=target, peers=peers, target_percentile=50.0)
        with patch(
            "modules.services.agent_impact_service.AgentImpactService.compare_to_peers",
            return_value=comparison,
        ):
            result = await inst.compare_agent_to_peers(
                target_agent_id=1, peer_agent_ids=[2, 3]
            )
        assert result["status"] == "ok"
        assert result["target"]["agent_id"] == 1
        assert len(result["peers"]) == 2
        assert result["target_percentile"] == 50.0
        assert result["peer_count"] == 2
        db.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_missing_agent_returns_error(self):
        db = _fake_db()
        inst = _mixin_with_db(db)
        with patch(
            "modules.services.agent_impact_service.AgentImpactService.compare_to_peers",
            side_effect=ValueError("agent 999 not found"),
        ):
            result = await inst.compare_agent_to_peers(target_agent_id=999)
        assert result["status"] == "error"
        assert "not found" in result["error"]


# ---------------------------------------------------------------------------
# audit_intervention_effectiveness
# ---------------------------------------------------------------------------


class TestAuditInterventionEffectivenessTool:
    @pytest.mark.asyncio
    async def test_returns_deltas(self):
        db = _fake_db()
        inst = _mixin_with_db(db)
        deltas = [
            InterventionDelta(
                target_agent_id=20,
                metric="human_reply",
                baseline_value=2.0,
                post_value=5.0,
                delta=3.0,
                delta_pct=150.0,
            ),
            InterventionDelta(
                target_agent_id=20,
                metric="__total__",
                baseline_value=2.0,
                post_value=5.0,
                delta=3.0,
                delta_pct=150.0,
            ),
        ]
        with patch(
            "modules.services.agent_impact_service.AgentImpactService.audit_intervention",
            return_value=deltas,
        ):
            result = await inst.audit_intervention_effectiveness(
                intervener_agent_id=10,
                target_agent_id=20,
                window_hours=720,
                baseline_window_hours=720,
            )
        assert result["status"] == "ok"
        assert result["delta_count"] == 2
        metrics = {d["metric"] for d in result["deltas"]}
        assert metrics == {"human_reply", "__total__"}
        db.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_invalid_iso_marker_returns_error(self):
        db = _fake_db()
        inst = _mixin_with_db(db)
        result = await inst.audit_intervention_effectiveness(
            intervener_agent_id=1,
            intervention_marker_iso="not-a-date",
        )
        assert result["status"] == "error"
        assert "invalid intervention_marker_iso" in result["error"]
        # Service was never reached, but db wasn't acquired either — so no close check.

    @pytest.mark.asyncio
    async def test_valid_iso_marker_parsed_and_passed(self):
        db = _fake_db()
        inst = _mixin_with_db(db)
        with patch(
            "modules.services.agent_impact_service.AgentImpactService.audit_intervention",
            return_value=[],
        ) as audit_call:
            result = await inst.audit_intervention_effectiveness(
                intervener_agent_id=1,
                intervention_marker_iso="2026-05-01T12:00:00+00:00",
            )
        assert result["status"] == "ok"
        # Marker was parsed
        kwargs = audit_call.call_args.kwargs
        assert kwargs["intervention_marker"] == datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc)
        db.close.assert_called_once()
