"""Unit tests for modules/services/agent_impact_service.py.

These tests cover:

  1. The consumption-signal registry (register/unregister/list, duplicate
     guard, replace semantics).
  2. Helper functions (_resolve_window, _resolve_signals, _resolve_weights).
  3. AgentImpactService orchestration — signals are dispatched, exceptions
     are caught, weights apply correctly, ROI math is right.
  4. detect_repetition over an in-memory message corpus (no SQL exercised
     beyond the query mock).
  5. compare_to_peers percentile math.
  6. audit_intervention delta math.

Everything is mocked at the DB layer so the unit suite stays fast and
DB-free. Heavy SQL paths are covered in the integration suite (separate
file).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Tuple
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Imports under test (lazy — the module touches modules.models at registry
# time only for actual queries, but importing is safe).
# ---------------------------------------------------------------------------


from modules.services import agent_impact_service as ais
from modules.services.agent_impact_service import (
    AgentImpactService,
    ConsumptionSignal,
    HumanReplySignal,
    AgentHandoffSignal,
    ToolCallSignal,
    PositiveReactionSignal,
    ConversationContinuedSignal,
    MentionSignal,
    CostSignal,
    ImpactReport,
    ROIReport,
    OrphanOutput,
    PeerComparison,
    RepetitionGroup,
    SignalDescriptor,
    SignalReading,
    get_consumption_signal,
    list_consumption_signals,
    register_consumption_signal,
    unregister_consumption_signal,
)


# ---------------------------------------------------------------------------
# 1. Signal registry
# ---------------------------------------------------------------------------


class _FakeSignal:
    """Minimal ConsumptionSignal implementation for registry tests."""

    def __init__(self, name: str, sign: int = 1, default_weight: float = 1.0, returns: int = 0):
        self.descriptor = SignalDescriptor(
            name=name, description=f"fake {name}", sign=sign, default_weight=default_weight
        )
        self._returns = returns
        self.calls: List[tuple] = []

    def count(self, db, agent_id, window_start, window_end):
        self.calls.append((agent_id, window_start, window_end))
        return self._returns


class TestSignalRegistry:
    def test_builtins_are_registered(self):
        names = {d.name for d in list_consumption_signals()}
        # The eight built-ins from _register_builtins().
        assert {
            "human_reply",
            "agent_handoff",
            "tool_call",
            "reaction_positive",
            "conversation_continued",
            "mention",
            "cost",
        }.issubset(names)


class TestCostSignalScale:
    """Pins the invariant that cost's weighted contribution is in dollars.

    Without this, the cost signal returns micro-USD as ``count`` and ends
    up dwarfing every event-counting signal in the aggregate score (a
    few dollars of burn looks like millions of negative impact). The
    default_weight=1e-6 scaling brings cost back onto the same order of
    magnitude as the positive signals.

    Discovered live by calling measure_agent_impact against
    Robopsychologist post-merge: she had ~$2.65 of burn but total_score
    came out at -2,650,060 — internally correct, externally unusable.
    """

    def test_default_weight_makes_one_dollar_contribute_negative_one(self):
        # $1 of cost → 1_000_000 micro-USD → weighted = 1_000_000 * 1e-6 * -1 = -1.0
        cost_sig = next(s for s in list_consumption_signals() if s.name == "cost")
        assert cost_sig.default_weight == pytest.approx(1e-6)
        # Mock the SQL chain to return $1
        from modules.services.agent_impact_service import CostSignal

        cs = CostSignal()
        db = MagicMock()
        db.query.return_value.filter.return_value.scalar.return_value = 1.0
        count = cs.count(db, agent_id=1, window_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
                         window_end=datetime(2026, 1, 2, tzinfo=timezone.utc))
        assert count == 1_000_000  # micro-USD
        # Apply the default weight + sign as the service aggregator would
        weighted = count * cs.descriptor.default_weight * cs.descriptor.sign
        assert weighted == pytest.approx(-1.0)

    def test_fractional_dollar_cost_preserved(self):
        # $2.65 → 2_650_000 micro-USD → weighted = -2.65
        from modules.services.agent_impact_service import CostSignal

        cs = CostSignal()
        db = MagicMock()
        db.query.return_value.filter.return_value.scalar.return_value = 2.65
        count = cs.count(db, agent_id=1, window_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
                         window_end=datetime(2026, 1, 2, tzinfo=timezone.utc))
        assert count == 2_650_000
        weighted = count * cs.descriptor.default_weight * cs.descriptor.sign
        assert weighted == pytest.approx(-2.65)

    def test_zero_cost_yields_zero_weight(self):
        from modules.services.agent_impact_service import CostSignal

        cs = CostSignal()
        db = MagicMock()
        db.query.return_value.filter.return_value.scalar.return_value = None
        count = cs.count(db, agent_id=1, window_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
                         window_end=datetime(2026, 1, 2, tzinfo=timezone.utc))
        assert count == 0
        assert count * cs.descriptor.default_weight * cs.descriptor.sign == 0.0

    def test_register_and_get_custom_signal(self):
        sig = _FakeSignal("custom_test_signal_a")
        register_consumption_signal(sig)
        try:
            assert get_consumption_signal("custom_test_signal_a") is sig
            assert "custom_test_signal_a" in {d.name for d in list_consumption_signals()}
        finally:
            assert unregister_consumption_signal("custom_test_signal_a") is True

    def test_unregister_unknown_returns_false(self):
        assert unregister_consumption_signal("does_not_exist") is False

    def test_register_duplicate_raises(self):
        sig1 = _FakeSignal("custom_test_signal_b")
        sig2 = _FakeSignal("custom_test_signal_b")
        register_consumption_signal(sig1)
        try:
            with pytest.raises(ValueError, match="already registered"):
                register_consumption_signal(sig2)
        finally:
            unregister_consumption_signal("custom_test_signal_b")

    def test_register_duplicate_with_replace_succeeds(self):
        sig1 = _FakeSignal("custom_test_signal_c")
        sig2 = _FakeSignal("custom_test_signal_c")
        register_consumption_signal(sig1)
        register_consumption_signal(sig2, replace=True)
        try:
            assert get_consumption_signal("custom_test_signal_c") is sig2
        finally:
            unregister_consumption_signal("custom_test_signal_c")

    def test_register_empty_name_raises(self):
        sig = _FakeSignal("")
        with pytest.raises(ValueError, match="non-empty"):
            register_consumption_signal(sig)


# ---------------------------------------------------------------------------
# 2. Helpers — window / signal / weight resolution
# ---------------------------------------------------------------------------


class TestWindowResolution:
    def test_default_window_end_is_now(self):
        now_before = datetime.now(timezone.utc)
        win = AgentImpactService._resolve_window(window_hours=24.0)
        now_after = datetime.now(timezone.utc)
        # End is "now-ish", start is exactly 24h before end.
        assert now_before <= win.end <= now_after
        assert (win.end - win.start) == timedelta(hours=24)

    def test_explicit_end_honoured(self):
        end = datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc)
        win = AgentImpactService._resolve_window(window_hours=48.0, end=end)
        assert win.end == end
        assert win.start == end - timedelta(hours=48)


class TestSignalResolution:
    def test_none_returns_all_registered(self):
        sigs = AgentImpactService._resolve_signals(None)
        names = {s.descriptor.name for s in sigs}
        assert "human_reply" in names
        assert "cost" in names

    def test_explicit_subset_returned_in_order(self):
        sigs = AgentImpactService._resolve_signals(["tool_call", "cost"])
        assert [s.descriptor.name for s in sigs] == ["tool_call", "cost"]

    def test_unknown_signal_name_raises(self):
        with pytest.raises(ValueError, match="Unknown consumption signal"):
            AgentImpactService._resolve_signals(["definitely_not_a_signal"])


class TestWeightResolution:
    def test_defaults_used_when_no_overrides(self):
        sigs = AgentImpactService._resolve_signals(["tool_call", "human_reply"])
        w = AgentImpactService._resolve_weights(sigs, None)
        assert w["tool_call"] == ToolCallSignal.descriptor.default_weight
        assert w["human_reply"] == HumanReplySignal.descriptor.default_weight

    def test_overrides_applied(self):
        sigs = AgentImpactService._resolve_signals(["tool_call"])
        w = AgentImpactService._resolve_weights(sigs, {"tool_call": 9.9})
        assert w["tool_call"] == 9.9

    def test_override_for_inactive_signal_raises(self):
        sigs = AgentImpactService._resolve_signals(["tool_call"])
        with pytest.raises(ValueError, match="unknown signal"):
            AgentImpactService._resolve_weights(sigs, {"human_reply": 1.0})


# ---------------------------------------------------------------------------
# 3. AgentImpactService.measure — orchestration
# ---------------------------------------------------------------------------


class TestMeasureOrchestration:
    def test_measure_aggregates_signal_readings_with_weights_and_signs(self):
        # Build a clean registry slice: one positive sig returning 4, one
        # cost sig returning 2_000_000 (= $2 in micro-USD).
        pos = _FakeSignal("test_pos", sign=1, default_weight=2.0, returns=4)
        cost = _FakeSignal("test_cost", sign=-1, default_weight=1.0, returns=2_000_000)
        register_consumption_signal(pos)
        register_consumption_signal(cost)
        try:
            db = MagicMock()
            # The service also queries Message for raw_message_count; mock that.
            db.query.return_value.filter.return_value.scalar.return_value = 7

            svc = AgentImpactService(db)
            report = svc.measure(
                agent_id=42,
                window_hours=24,
                signal_names=["test_pos", "test_cost"],
            )

            assert report.agent_id == 42
            assert len(report.signals) == 2

            pos_reading = next(r for r in report.signals if r.name == "test_pos")
            cost_reading = next(r for r in report.signals if r.name == "test_cost")
            assert pos_reading.count == 4
            assert pos_reading.weighted == 4 * 2.0 * 1  # = 8
            assert cost_reading.count == 2_000_000
            assert cost_reading.weighted == 2_000_000 * 1.0 * -1  # = -2_000_000

            assert report.total_score == 8 - 2_000_000
            # Each signal was called exactly once with the same window
            assert len(pos.calls) == 1
            assert pos.calls[0][0] == 42
        finally:
            unregister_consumption_signal("test_pos")
            unregister_consumption_signal("test_cost")

    def test_measure_catches_signal_exceptions(self):
        class _Boom:
            descriptor = SignalDescriptor(
                name="test_boom", description="explodes", sign=1, default_weight=1.0
            )

            def count(self, db, agent_id, window_start, window_end):
                raise RuntimeError("kapow")

        register_consumption_signal(_Boom())
        try:
            db = MagicMock()
            db.query.return_value.filter.return_value.scalar.return_value = 0

            svc = AgentImpactService(db)
            report = svc.measure(agent_id=1, window_hours=1, signal_names=["test_boom"])
            assert report.signals[0].count == 0
            assert report.total_score == 0
        finally:
            unregister_consumption_signal("test_boom")

    def test_measure_report_to_dict_shape(self):
        sig = _FakeSignal("test_to_dict", returns=3)
        register_consumption_signal(sig)
        try:
            db = MagicMock()
            db.query.return_value.filter.return_value.scalar.return_value = 5
            svc = AgentImpactService(db)
            report = svc.measure(agent_id=9, window_hours=1, signal_names=["test_to_dict"])
            payload = report.to_dict()
            assert payload["agent_id"] == 9
            assert payload["raw_message_count"] == 5
            assert payload["total_score"] == 3.0
            assert isinstance(payload["window_start"], str)
            assert isinstance(payload["window_end"], str)
            assert len(payload["signals"]) == 1
            assert payload["signals"][0]["name"] == "test_to_dict"
        finally:
            unregister_consumption_signal("test_to_dict")


# ---------------------------------------------------------------------------
# 4. compute_roi — math
# ---------------------------------------------------------------------------


class TestComputeROI:
    def _make_svc_with_known_cost(
        self,
        *,
        positive_count: int,
        cost_usd: float,
        pricing_known_pct: float,
    ):
        pos = _FakeSignal("test_roi_pos", sign=1, default_weight=1.0, returns=positive_count)
        register_consumption_signal(pos)

        db = MagicMock()
        # measure() asks for raw_message_count via .scalar()
        db.query.return_value.filter.return_value.scalar.return_value = positive_count

        svc = AgentImpactService(db)
        # Stub out the cost-sum helper so we don't have to mock the UCR chain.
        svc._sum_cost_usd = MagicMock(return_value=(cost_usd, pricing_known_pct))
        return svc, "test_roi_pos"

    def test_roi_when_consumption_positive(self):
        svc, name = self._make_svc_with_known_cost(
            positive_count=5, cost_usd=2.50, pricing_known_pct=0.8
        )
        try:
            roi = svc.compute_roi(agent_id=1, window_hours=1, signal_names=[name])
            assert roi.consumption_events == 5
            assert roi.cost_usd == 2.5
            assert roi.cost_per_consumption_event == pytest.approx(0.5)
            assert roi.pricing_known_pct == 0.8
        finally:
            unregister_consumption_signal(name)

    def test_roi_cost_per_event_is_none_when_no_consumption(self):
        svc, name = self._make_svc_with_known_cost(
            positive_count=0, cost_usd=1.0, pricing_known_pct=1.0
        )
        try:
            roi = svc.compute_roi(agent_id=1, window_hours=1, signal_names=[name])
            assert roi.consumption_events == 0
            assert roi.cost_per_consumption_event is None
        finally:
            unregister_consumption_signal(name)

    def test_roi_to_dict_shape(self):
        svc, name = self._make_svc_with_known_cost(
            positive_count=2, cost_usd=1.0, pricing_known_pct=0.5
        )
        try:
            payload = svc.compute_roi(agent_id=1, window_hours=1, signal_names=[name]).to_dict()
            assert payload["consumption_events"] == 2
            assert payload["pricing_known_pct"] == 0.5
            assert "window_start" in payload
            assert "window_end" in payload
        finally:
            unregister_consumption_signal(name)


# ---------------------------------------------------------------------------
# 5. detect_repetition — clustering logic
# ---------------------------------------------------------------------------


class TestDetectRepetition:
    def _build_msgs_query_mock(self, rows: List[Tuple[int, str]]):
        """Build a MagicMock db where db.query(...).filter().order_by().limit().all() returns rows."""

        db = MagicMock()
        q = db.query.return_value
        q.filter.return_value = q
        q.order_by.return_value = q
        q.limit.return_value = q
        q.all.return_value = rows
        return db

    def test_hash_method_groups_exact_duplicates(self):
        rows = [
            (1, "Hello world"),
            (2, "hello   world"),  # whitespace + case differ
            (3, "Different message"),
            (4, "Hello world"),
        ]
        db = self._build_msgs_query_mock(rows)
        svc = AgentImpactService(db)
        groups = svc.detect_repetition(
            agent_id=1, window_hours=1, method="hash"
        )
        # ids 1, 2, 4 should cluster together
        assert len(groups) == 1
        assert sorted(groups[0].member_ids) == [1, 2, 4]
        assert groups[0].similarity == 1.0
        assert groups[0].method == "hash"

    def test_text_method_clusters_paraphrases_above_threshold(self):
        rows = [
            (1, "the quick brown fox jumps over the lazy dog"),
            (2, "the quick brown fox jumps over a lazy dog"),  # near-dup
            (3, "completely different content here"),
        ]
        db = self._build_msgs_query_mock(rows)
        svc = AgentImpactService(db)
        groups = svc.detect_repetition(
            agent_id=1, window_hours=1, method="text", similarity_threshold=0.8
        )
        assert len(groups) == 1
        assert sorted(groups[0].member_ids) == [1, 2]
        assert groups[0].similarity >= 0.8

    def test_text_method_skips_singletons(self):
        rows = [
            (1, "alpha beta gamma"),
            (2, "completely orthogonal vocabulary used"),
        ]
        db = self._build_msgs_query_mock(rows)
        svc = AgentImpactService(db)
        groups = svc.detect_repetition(agent_id=1, window_hours=1, method="text")
        assert groups == []

    def test_invalid_method_raises(self):
        db = self._build_msgs_query_mock([])
        svc = AgentImpactService(db)
        with pytest.raises(ValueError, match="unknown method"):
            svc.detect_repetition(agent_id=1, window_hours=1, method="bogus")


# ---------------------------------------------------------------------------
# 6. compare_to_peers — percentile math
# ---------------------------------------------------------------------------


class TestCompareToPeers:
    def test_percentile_with_explicit_peers(self):
        # Patch measure() to return synthetic ImpactReports for target + peers.
        from modules.services.agent_impact_service import AgentImpactService as Svc

        db = MagicMock()
        agent_row = MagicMock()
        agent_row.ecosystem_id = 99
        db.query.return_value.filter.return_value.first.return_value = agent_row

        svc = Svc(db)
        # target_score=10, peer_scores=[1, 5, 20]; below=2/3=66.67%
        scores = {1: 10.0, 2: 1.0, 3: 5.0, 4: 20.0}

        def fake_measure(agent_id, **kwargs):
            return ImpactReport(
                agent_id=agent_id,
                window_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
                window_end=datetime(2026, 1, 2, tzinfo=timezone.utc),
                signals=[],
                total_score=scores[agent_id],
                raw_message_count=0,
            )

        svc.measure = fake_measure  # type: ignore[assignment]
        cmp = svc.compare_to_peers(agent_id=1, peer_agent_ids=[2, 3, 4])
        assert cmp.target.agent_id == 1
        assert len(cmp.peers) == 3
        assert cmp.target_percentile == pytest.approx(66.67, abs=0.01)

    def test_percentile_100_when_no_peers(self):
        from modules.services.agent_impact_service import AgentImpactService as Svc

        db = MagicMock()
        agent_row = MagicMock()
        agent_row.ecosystem_id = 99
        db.query.return_value.filter.return_value.first.return_value = agent_row

        svc = Svc(db)
        svc.measure = lambda agent_id, **kw: ImpactReport(
            agent_id=agent_id,
            window_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
            window_end=datetime(2026, 1, 2, tzinfo=timezone.utc),
            signals=[],
            total_score=0.0,
            raw_message_count=0,
        )  # type: ignore[assignment]
        cmp = svc.compare_to_peers(agent_id=1, peer_agent_ids=[])
        assert cmp.target_percentile == 100.0

    def test_compare_to_peers_raises_on_missing_target(self):
        from modules.services.agent_impact_service import AgentImpactService as Svc

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        svc = Svc(db)
        with pytest.raises(ValueError, match="not found"):
            svc.compare_to_peers(agent_id=999, peer_agent_ids=[1])


# ---------------------------------------------------------------------------
# 7. audit_intervention — delta math
# ---------------------------------------------------------------------------


class TestAuditIntervention:
    def test_deltas_computed_per_signal_plus_total(self):
        from modules.services.agent_impact_service import AgentImpactService as Svc

        db = MagicMock()
        svc = Svc(db)

        # Two synthetic reports for the same target: baseline (weighted=2) then post (weighted=5).
        def fake_measure(agent_id, **kwargs):
            window_end = kwargs.get("window_end")
            if window_end == datetime(2026, 1, 1, tzinfo=timezone.utc):
                # baseline
                return ImpactReport(
                    agent_id=agent_id,
                    window_start=datetime(2025, 12, 1, tzinfo=timezone.utc),
                    window_end=window_end,
                    signals=[
                        SignalReading(
                            name="test_metric",
                            count=2,
                            weighted=2.0,
                            sign=1,
                            weight=1.0,
                            description="baseline",
                        )
                    ],
                    total_score=2.0,
                    raw_message_count=2,
                )
            else:
                # post
                return ImpactReport(
                    agent_id=agent_id,
                    window_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    window_end=window_end,
                    signals=[
                        SignalReading(
                            name="test_metric",
                            count=5,
                            weighted=5.0,
                            sign=1,
                            weight=1.0,
                            description="post",
                        )
                    ],
                    total_score=5.0,
                    raw_message_count=5,
                )

        svc.measure = fake_measure  # type: ignore[assignment]

        marker = datetime(2026, 1, 1, tzinfo=timezone.utc)
        deltas = svc.audit_intervention(
            intervener_agent_id=10,
            target_agent_id=20,
            window_hours=24,
            baseline_window_hours=24,
            intervention_marker=marker,
        )

        # One per-metric delta plus the aggregate __total__
        names = {d.metric for d in deltas}
        assert names == {"test_metric", "__total__"}
        metric = next(d for d in deltas if d.metric == "test_metric")
        assert metric.baseline_value == 2.0
        assert metric.post_value == 5.0
        assert metric.delta == 3.0
        assert metric.delta_pct == pytest.approx(150.0)

    def test_delta_pct_is_none_when_baseline_zero(self):
        from modules.services.agent_impact_service import AgentImpactService as Svc

        db = MagicMock()
        svc = Svc(db)

        def fake_measure(agent_id, **kwargs):
            window_end = kwargs.get("window_end")
            return ImpactReport(
                agent_id=agent_id,
                window_start=window_end - timedelta(hours=1) if window_end else datetime.now(timezone.utc),
                window_end=window_end or datetime.now(timezone.utc),
                signals=[
                    SignalReading(
                        name="zero_metric",
                        count=0 if window_end == datetime(2026, 1, 1, tzinfo=timezone.utc) else 3,
                        weighted=0.0 if window_end == datetime(2026, 1, 1, tzinfo=timezone.utc) else 3.0,
                        sign=1,
                        weight=1.0,
                        description="x",
                    )
                ],
                total_score=0.0 if window_end == datetime(2026, 1, 1, tzinfo=timezone.utc) else 3.0,
                raw_message_count=0,
            )

        svc.measure = fake_measure  # type: ignore[assignment]
        deltas = svc.audit_intervention(
            intervener_agent_id=1,
            target_agent_id=2,
            window_hours=1,
            baseline_window_hours=1,
            intervention_marker=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        for d in deltas:
            # Both metrics had baseline=0 so delta_pct must be None
            assert d.delta_pct is None
