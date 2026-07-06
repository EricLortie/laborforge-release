"""
Tests for Capability Saturation Tracker

Tests the 45% saturation threshold detection and multi-agent recommendations
based on research findings.
"""

import pytest

from modules.multi_agent.capability_tracker import (
    CapabilityMetrics,
    CapabilitySaturationTracker,
    SATURATION_THRESHOLD,
    get_capability_tracker,
)


class TestSaturationThreshold:
    """Tests for the saturation threshold constant."""

    def test_threshold_is_45_percent(self):
        """Test the saturation threshold is 45% as per research."""
        assert SATURATION_THRESHOLD == 0.45


class TestCapabilityMetrics:
    """Tests for CapabilityMetrics dataclass."""

    def test_recommends_single_agent_above_threshold(self):
        """Test above threshold with high confidence recommends single agent."""
        metrics = CapabilityMetrics(
            agent_id=1,
            ecosystem_id=1,
            success_rate=0.75,  # Above 45%
            sample_size=50,
            above_saturation_threshold=True,
            distance_from_threshold=0.30,
            saturation_confidence=0.9,
            trend_direction="stable",
        )
        assert metrics.recommends_single_agent

    def test_does_not_recommend_single_agent_below_threshold(self):
        """Test below threshold doesn't recommend single agent."""
        metrics = CapabilityMetrics(
            agent_id=1,
            ecosystem_id=1,
            success_rate=0.35,  # Below 45%
            sample_size=50,
            above_saturation_threshold=False,
            distance_from_threshold=-0.10,
            saturation_confidence=0.9,
            trend_direction="stable",
        )
        assert not metrics.recommends_single_agent

    def test_low_confidence_does_not_recommend_single(self):
        """Test low confidence doesn't recommend single agent."""
        metrics = CapabilityMetrics(
            agent_id=1,
            ecosystem_id=1,
            success_rate=0.75,
            sample_size=8,  # Low sample
            above_saturation_threshold=True,
            distance_from_threshold=0.30,
            saturation_confidence=0.3,  # Low confidence
            trend_direction="stable",
        )
        assert not metrics.recommends_single_agent

    def test_declining_trend_does_not_recommend_single(self):
        """Test declining trend prevents single agent recommendation."""
        metrics = CapabilityMetrics(
            agent_id=1,
            ecosystem_id=1,
            success_rate=0.50,
            sample_size=50,
            above_saturation_threshold=True,
            distance_from_threshold=0.05,
            saturation_confidence=0.9,
            trend_direction="declining",  # Declining
        )
        assert not metrics.recommends_single_agent

    def test_multi_agent_benefit_below_threshold(self):
        """Test multi-agent benefit estimate is >1 below threshold."""
        metrics = CapabilityMetrics(
            agent_id=1,
            ecosystem_id=1,
            success_rate=0.30,
            sample_size=50,
            above_saturation_threshold=False,
            distance_from_threshold=-0.15,  # Well below
            saturation_confidence=0.9,
        )
        assert metrics.multi_agent_benefit_estimate > 1.0

    def test_multi_agent_benefit_above_threshold(self):
        """Test multi-agent benefit estimate is <1 above threshold."""
        metrics = CapabilityMetrics(
            agent_id=1,
            ecosystem_id=1,
            success_rate=0.70,
            sample_size=50,
            above_saturation_threshold=True,
            distance_from_threshold=0.25,  # Well above
            saturation_confidence=0.9,
        )
        assert metrics.multi_agent_benefit_estimate < 1.0

    def test_to_dict_serialization(self):
        """Test metrics can be serialized."""
        metrics = CapabilityMetrics(
            agent_id=1,
            ecosystem_id=1,
            success_rate=0.75,
            sample_size=50,
            above_saturation_threshold=True,
            distance_from_threshold=0.30,
            saturation_confidence=0.9,
        )
        data = metrics.to_dict()
        assert data["agent_id"] == 1
        assert data["success_rate"] == 0.75
        assert data["above_saturation_threshold"] is True
        assert "recommends_single_agent" in data
        assert "multi_agent_benefit_estimate" in data


class TestCapabilitySaturationTracker:
    """Tests for CapabilitySaturationTracker."""

    @pytest.fixture
    def tracker(self):
        """Create a fresh tracker for each test."""
        return CapabilitySaturationTracker(window_size=50)

    def test_record_execution_returns_metrics(self, tracker):
        """Test recording execution returns capability metrics."""
        metrics = tracker.record_execution(
            agent_id=1,
            ecosystem_id=1,
            success=True,
            task_complexity=0.5,
        )
        assert isinstance(metrics, CapabilityMetrics)
        assert metrics.agent_id == 1
        assert metrics.sample_size == 1

    def test_record_execution_accumulates(self, tracker):
        """Test multiple recordings accumulate."""
        for _ in range(10):
            tracker.record_execution(
                agent_id=1,
                ecosystem_id=1,
                success=True,
            )
        metrics = tracker.get_metrics(1, 1)
        assert metrics.sample_size == 10
        assert metrics.success_rate == 1.0  # All successful

    def test_success_rate_calculation(self, tracker):
        """Test success rate is calculated correctly."""
        # 7 successes, 3 failures
        for i in range(10):
            tracker.record_execution(
                agent_id=1,
                ecosystem_id=1,
                success=i < 7,
            )
        metrics = tracker.get_metrics(1, 1)
        assert metrics.success_rate == pytest.approx(0.7, rel=0.01)

    def test_saturation_threshold_detection(self, tracker):
        """Test saturation threshold is correctly detected."""
        # Record 50% success rate - above threshold
        for i in range(20):
            tracker.record_execution(
                agent_id=1,
                ecosystem_id=1,
                success=i < 10,  # 50% success
            )
        metrics = tracker.get_metrics(1, 1)
        assert metrics.success_rate == 0.5
        assert metrics.above_saturation_threshold is True  # 50% > 45%

        # Record low success rate - below threshold
        for i in range(20):
            tracker.record_execution(
                agent_id=2,
                ecosystem_id=1,
                success=i < 6,  # 30% success
            )
        metrics2 = tracker.get_metrics(2, 1)
        assert metrics2.success_rate == pytest.approx(0.3, rel=0.01)
        assert metrics2.above_saturation_threshold is False

    def test_confidence_increases_with_samples(self, tracker):
        """Test confidence increases with more samples."""
        # Low sample count
        for _ in range(5):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=True)
        metrics_low = tracker.get_metrics(1, 1)

        # High sample count
        for _ in range(45):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=True)
        metrics_high = tracker.get_metrics(1, 1)

        assert metrics_high.saturation_confidence > metrics_low.saturation_confidence

    def test_trend_detection_improving(self, tracker):
        """Test improving trend is detected."""
        # First half: 30% success (6/20)
        for i in range(20):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=i < 6)

        # Second half: 80% success (16/20)
        for i in range(20):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=i < 16)

        metrics = tracker.get_metrics(1, 1)
        assert metrics.trend_direction == "improving"

    def test_trend_detection_declining(self, tracker):
        """Test declining trend is detected."""
        # First half: 80% success
        for i in range(20):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=i < 16)

        # Second half: 30% success
        for i in range(20):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=i < 6)

        metrics = tracker.get_metrics(1, 1)
        assert metrics.trend_direction == "declining"

    def test_should_use_multi_agent_below_threshold(self, tracker):
        """Test multi-agent recommended when below threshold."""
        # Record 30% success rate - well below threshold
        for i in range(20):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=i < 6)

        should_use, reasoning = tracker.should_use_multi_agent(1, 1)
        assert should_use is True
        assert "below" in reasoning.lower() or "multi-agent" in reasoning.lower()

    def test_should_not_use_multi_agent_above_threshold(self, tracker):
        """Test multi-agent not recommended when above threshold."""
        # Record 70% success rate - above threshold
        for i in range(50):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=i < 35)

        should_use, reasoning = tracker.should_use_multi_agent(1, 1)
        assert should_use is False
        assert "threshold" in reasoning.lower() or "overhead" in reasoning.lower()

    def test_insufficient_data_returns_false(self, tracker):
        """Test insufficient data returns false recommendation."""
        # Only 5 samples - not enough
        for _ in range(5):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=True)

        should_use, reasoning = tracker.should_use_multi_agent(1, 1)
        assert should_use is False
        assert "insufficient" in reasoning.lower()

    def test_window_size_limits_data(self, tracker):
        """Test window size limits tracked data."""
        tracker_small = CapabilitySaturationTracker(window_size=10)

        # Record more than window size
        for _ in range(20):
            tracker_small.record_execution(agent_id=1, ecosystem_id=1, success=True)

        metrics = tracker_small.get_metrics(1, 1)
        assert metrics.sample_size == 10  # Capped at window size

    def test_clear_agent_data(self, tracker):
        """Test clearing agent data."""
        for _ in range(10):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=True)

        tracker.clear_agent_data(1, 1)
        metrics = tracker.get_metrics(1, 1)
        assert metrics is None

    def test_separate_tracking_per_agent(self, tracker):
        """Test agents tracked separately."""
        # Agent 1: high success
        for _ in range(10):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=True)

        # Agent 2: low success
        for _ in range(10):
            tracker.record_execution(agent_id=2, ecosystem_id=1, success=False)

        metrics1 = tracker.get_metrics(1, 1)
        metrics2 = tracker.get_metrics(2, 1)

        assert metrics1.success_rate == 1.0
        assert metrics2.success_rate == 0.0

    def test_separate_tracking_per_ecosystem(self, tracker):
        """Test ecosystems tracked separately."""
        # Same agent, different ecosystems
        for _ in range(10):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=True)
            tracker.record_execution(agent_id=1, ecosystem_id=2, success=False)

        metrics1 = tracker.get_metrics(1, 1)
        metrics2 = tracker.get_metrics(1, 2)

        assert metrics1.success_rate == 1.0
        assert metrics2.success_rate == 0.0


class TestGlobalTracker:
    """Tests for the global tracker instance."""

    def test_get_capability_tracker_returns_instance(self):
        """Test get_capability_tracker returns a tracker instance."""
        tracker = get_capability_tracker()
        assert isinstance(tracker, CapabilitySaturationTracker)

    def test_get_capability_tracker_returns_same_instance(self):
        """Test get_capability_tracker returns the same instance."""
        tracker1 = get_capability_tracker()
        tracker2 = get_capability_tracker()
        assert tracker1 is tracker2
