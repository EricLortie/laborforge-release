"""
Tests for Multi-Agent Coordination Metrics

Tests the coordination metrics calculations based on research findings from
"Towards a Science of Scaling Agent Systems".
"""

import pytest
from datetime import datetime, timezone

from modules.multi_agent.coordination_metrics import (
    CoordinationMetrics,
    CoordinationEfficiency,
    CoordinationPattern,
    ERROR_AMPLIFICATION_RATES,
    calculate_coordination_efficiency,
    calculate_error_amplification,
    calculate_coordination_overhead,
    calculate_redundancy_factor,
    get_coordination_pattern_from_conversation_type,
)


class TestCoordinationPattern:
    """Tests for coordination pattern mapping."""

    def test_conversation_type_to_pattern_single_agent(self):
        """Test single-agent conversation types map to SINGLE pattern."""
        assert get_coordination_pattern_from_conversation_type("user-agent") == CoordinationPattern.SINGLE
        assert get_coordination_pattern_from_conversation_type("agent_task") == CoordinationPattern.SINGLE
        assert get_coordination_pattern_from_conversation_type("sms") == CoordinationPattern.SINGLE
        assert get_coordination_pattern_from_conversation_type("journal") == CoordinationPattern.SINGLE

    def test_conversation_type_to_pattern_multi_agent(self):
        """Test multi-agent conversation types map correctly."""
        assert get_coordination_pattern_from_conversation_type("supervised-group") == CoordinationPattern.CENTRALIZED
        assert get_coordination_pattern_from_conversation_type("network-group") == CoordinationPattern.DECENTRALIZED
        assert get_coordination_pattern_from_conversation_type("mixed-group") == CoordinationPattern.HYBRID
        assert get_coordination_pattern_from_conversation_type("agent-agent") == CoordinationPattern.INDEPENDENT

    def test_unknown_conversation_type_defaults_to_single(self):
        """Test unknown conversation types default to SINGLE."""
        assert get_coordination_pattern_from_conversation_type("unknown-type") == CoordinationPattern.SINGLE
        assert get_coordination_pattern_from_conversation_type("") == CoordinationPattern.SINGLE


class TestCoordinationEfficiency:
    """Tests for coordination efficiency calculations."""

    def test_efficiency_positive_when_multi_agent_better(self):
        """Test positive efficiency when multi-agent outperforms single agent."""
        eff = CoordinationEfficiency(
            multi_agent_performance=0.85,
            baseline_performance=0.70,
            coordination_cost=0.15,
        )
        assert eff.efficiency_score > 0
        assert eff.is_beneficial

    def test_efficiency_negative_when_overhead_exceeds_benefit(self):
        """Test negative efficiency when coordination overhead too high."""
        eff = CoordinationEfficiency(
            multi_agent_performance=0.72,
            baseline_performance=0.70,
            coordination_cost=0.30,
        )
        # Small gain (0.02) / high cost (0.30) = 0.067 - still positive but barely
        assert eff.is_beneficial  # Still positive

        # Test clearly negative case
        eff_bad = CoordinationEfficiency(
            multi_agent_performance=0.65,  # Worse than single
            baseline_performance=0.70,
            coordination_cost=0.20,
        )
        assert eff_bad.efficiency_score < 0
        assert not eff_bad.is_beneficial

    def test_efficiency_zero_when_no_difference(self):
        """Test zero efficiency when performance unchanged."""
        eff = CoordinationEfficiency(
            multi_agent_performance=0.70,
            baseline_performance=0.70,
            coordination_cost=0.15,
        )
        assert eff.efficiency_score == 0

    def test_calculate_coordination_efficiency_function(self):
        """Test the convenience function."""
        eff = calculate_coordination_efficiency(
            multi_agent_success_rate=0.85,
            single_agent_success_rate=0.70,
            coordination_overhead_ratio=0.15,
        )
        assert isinstance(eff, CoordinationEfficiency)
        assert eff.multi_agent_performance == 0.85
        assert eff.baseline_performance == 0.70
        assert eff.coordination_cost == 0.15


class TestErrorAmplification:
    """Tests for error amplification calculations based on research."""

    def test_single_agent_no_amplification(self):
        """Test single agent pattern has 1.0 amplification (baseline)."""
        rate = calculate_error_amplification(
            pattern=CoordinationPattern.SINGLE,
            base_error_rate=0.10,
            agent_count=1,
        )
        assert rate == pytest.approx(0.10, rel=0.01)

    def test_independent_agents_high_amplification(self):
        """Test independent agents have 17.2x amplification (from research)."""
        rate = calculate_error_amplification(
            pattern=CoordinationPattern.INDEPENDENT,
            base_error_rate=0.05,
            agent_count=2,
        )
        # 0.05 * 17.2 * count_factor (~1.21 for 2 agents) ≈ 1.04
        # Capped at 1.0
        assert rate == pytest.approx(1.0, rel=0.01)  # Capped at 100%

    def test_centralized_lower_amplification(self):
        """Test centralized pattern has lower amplification (4.4x from research)."""
        rate = calculate_error_amplification(
            pattern=CoordinationPattern.CENTRALIZED,
            base_error_rate=0.05,
            agent_count=2,
        )
        # Should be lower than independent pattern
        independent_rate = calculate_error_amplification(
            pattern=CoordinationPattern.INDEPENDENT,
            base_error_rate=0.05,
            agent_count=2,
        )
        assert rate < independent_rate or rate == independent_rate  # Both may be capped

    def test_error_amplification_increases_with_agent_count(self):
        """Test error amplification scales with agent count."""
        rate_2_agents = calculate_error_amplification(
            pattern=CoordinationPattern.CENTRALIZED,
            base_error_rate=0.02,
            agent_count=2,
        )
        rate_5_agents = calculate_error_amplification(
            pattern=CoordinationPattern.CENTRALIZED,
            base_error_rate=0.02,
            agent_count=5,
        )
        assert rate_5_agents > rate_2_agents

    def test_error_rate_capped_at_one(self):
        """Test error rate never exceeds 1.0 (100%)."""
        rate = calculate_error_amplification(
            pattern=CoordinationPattern.INDEPENDENT,
            base_error_rate=0.50,  # High base error
            agent_count=10,
        )
        assert rate <= 1.0


class TestCoordinationOverhead:
    """Tests for coordination overhead calculations."""

    def test_single_agent_no_overhead(self):
        """Test single agent has zero coordination overhead."""
        overhead = calculate_coordination_overhead(
            agent_count=1,
            pattern=CoordinationPattern.SINGLE,
            task_complexity=0.5,
        )
        assert overhead == 0.0

    def test_centralized_has_overhead(self):
        """Test centralized pattern has coordination overhead."""
        overhead = calculate_coordination_overhead(
            agent_count=3,
            pattern=CoordinationPattern.CENTRALIZED,
            task_complexity=0.5,
        )
        assert overhead > 0
        assert overhead < 0.5  # Should be reasonable

    def test_decentralized_higher_overhead_than_centralized(self):
        """Test decentralized has higher overhead due to peer coordination."""
        centralized = calculate_coordination_overhead(
            agent_count=4,
            pattern=CoordinationPattern.CENTRALIZED,
            task_complexity=0.5,
        )
        decentralized = calculate_coordination_overhead(
            agent_count=4,
            pattern=CoordinationPattern.DECENTRALIZED,
            task_complexity=0.5,
        )
        assert decentralized > centralized

    def test_overhead_increases_with_agent_count(self):
        """Test overhead increases with more agents."""
        overhead_2 = calculate_coordination_overhead(
            agent_count=2,
            pattern=CoordinationPattern.CENTRALIZED,
            task_complexity=0.5,
        )
        overhead_5 = calculate_coordination_overhead(
            agent_count=5,
            pattern=CoordinationPattern.CENTRALIZED,
            task_complexity=0.5,
        )
        assert overhead_5 > overhead_2

    def test_overhead_increases_with_task_complexity(self):
        """Test overhead increases with task complexity."""
        simple = calculate_coordination_overhead(
            agent_count=3,
            pattern=CoordinationPattern.CENTRALIZED,
            task_complexity=0.2,
        )
        complex_task = calculate_coordination_overhead(
            agent_count=3,
            pattern=CoordinationPattern.CENTRALIZED,
            task_complexity=0.8,
        )
        assert complex_task > simple

    def test_overhead_capped_at_reasonable_maximum(self):
        """Test overhead doesn't exceed 50%."""
        overhead = calculate_coordination_overhead(
            agent_count=10,
            pattern=CoordinationPattern.DECENTRALIZED,
            task_complexity=1.0,
        )
        assert overhead <= 0.5


class TestRedundancyFactor:
    """Tests for redundancy factor calculations."""

    def test_no_redundancy_with_unique_work(self):
        """Test zero redundancy when all work is unique."""
        contributions = [
            {"subtask": "analyze", "output_hash": "abc123"},
            {"subtask": "summarize", "output_hash": "def456"},
            {"subtask": "format", "output_hash": "ghi789"},
        ]
        redundancy = calculate_redundancy_factor(contributions)
        assert redundancy == 0.0

    def test_full_redundancy_with_duplicates(self):
        """Test redundancy calculated correctly with duplicates."""
        contributions = [
            {"subtask": "analyze", "output_hash": "abc123"},
            {"subtask": "analyze", "output_hash": "abc123"},  # Duplicate
            {"subtask": "summarize", "output_hash": "def456"},
        ]
        redundancy = calculate_redundancy_factor(contributions)
        assert redundancy == pytest.approx(1/3, rel=0.01)  # 1 of 3 is redundant

    def test_empty_contributions_no_redundancy(self):
        """Test empty contributions returns zero."""
        assert calculate_redundancy_factor([]) == 0.0

    def test_single_contribution_no_redundancy(self):
        """Test single contribution has no redundancy."""
        contributions = [{"subtask": "analyze", "output_hash": "abc123"}]
        assert calculate_redundancy_factor(contributions) == 0.0


class TestCoordinationMetrics:
    """Tests for the CoordinationMetrics dataclass."""

    def test_metrics_initialization(self):
        """Test metrics can be initialized."""
        metrics = CoordinationMetrics(
            conversation_id=1,
            ecosystem_id=1,
            coordination_pattern=CoordinationPattern.CENTRALIZED,
            agent_count=3,
        )
        assert metrics.conversation_id == 1
        assert metrics.coordination_pattern == CoordinationPattern.CENTRALIZED
        assert metrics.agent_count == 3
        assert metrics.efficiency_score == 0.0  # Default

    def test_add_agent_metrics(self):
        """Test adding individual agent metrics."""
        metrics = CoordinationMetrics(
            conversation_id=1,
            ecosystem_id=1,
            coordination_pattern=CoordinationPattern.CENTRALIZED,
            agent_count=2,
        )
        metrics.add_agent_metrics(
            agent_id=1,
            agent_name="Agent A",
            task_time_ms=1000,
            wait_time_ms=200,
            error_count=0,
            success=True,
        )
        assert len(metrics.agent_metrics) == 1
        assert metrics.agent_metrics[0]["agent_name"] == "Agent A"

    def test_finalize_calculates_overhead(self):
        """Test finalize calculates derived metrics."""
        metrics = CoordinationMetrics(
            conversation_id=1,
            ecosystem_id=1,
            coordination_pattern=CoordinationPattern.CENTRALIZED,
            agent_count=2,
            total_task_time_ms=1000,
            coordination_time_ms=200,
        )
        metrics.finalize()
        assert metrics.overhead_ratio == pytest.approx(0.2, rel=0.01)
        assert metrics.completed_at is not None

    def test_to_dict_serialization(self):
        """Test metrics can be serialized to dict."""
        metrics = CoordinationMetrics(
            conversation_id=1,
            ecosystem_id=1,
            coordination_pattern=CoordinationPattern.CENTRALIZED,
            agent_count=3,
            started_at=datetime.now(timezone.utc),
        )
        metrics.finalize()
        data = metrics.to_dict()
        assert data["conversation_id"] == 1
        assert data["coordination_pattern"] == "centralized"
        assert data["agent_count"] == 3
        assert "started_at" in data
        assert "completed_at" in data
