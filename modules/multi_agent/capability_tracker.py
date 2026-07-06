"""
Capability Saturation Tracker

Tracks agent performance to detect capability saturation.

Key Research Finding from "Towards a Science of Scaling Agent Systems":
- 45% Capability Saturation Threshold: When a single agent achieves >45% accuracy
  on a task, adding more agents provides diminishing returns
- Above this threshold, coordination overhead often exceeds benefits
- Below this threshold, multi-agent approaches can significantly improve performance

This module:
1. Tracks agent success rates over time
2. Detects when agents hit the saturation threshold
3. Recommends single vs multi-agent approaches based on capability levels
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from collections import deque

logger = logging.getLogger(__name__)

# The critical threshold from research
SATURATION_THRESHOLD = 0.45  # 45%

# Window for calculating rolling metrics
DEFAULT_WINDOW_SIZE = 100  # Number of recent executions to consider


@dataclass
class ExecutionRecord:
    """Record of a single agent execution for capability tracking."""
    agent_id: int
    ecosystem_id: int
    timestamp: datetime
    success: bool
    task_complexity: float = 0.5  # 0-1 normalized
    response_quality: Optional[float] = None  # 0-1 if evaluated
    error_type: Optional[str] = None


@dataclass
class CapabilityMetrics:
    """
    Capability metrics for an agent or agent group.

    Tracks performance relative to the saturation threshold.
    """
    agent_id: int
    ecosystem_id: int

    # Core metrics
    success_rate: float = 0.0  # Rolling success rate (0-1)
    sample_size: int = 0  # Number of executions in window
    weighted_accuracy: float = 0.0  # Complexity-weighted accuracy

    # Threshold analysis
    above_saturation_threshold: bool = False
    distance_from_threshold: float = 0.0  # Positive = above, negative = below
    saturation_confidence: float = 0.0  # Confidence in threshold determination

    # Performance trends
    trend_direction: str = "stable"  # "improving", "declining", "stable"
    trend_magnitude: float = 0.0  # Rate of change

    # Time window
    window_start: Optional[datetime] = None
    window_end: Optional[datetime] = None

    @property
    def recommends_single_agent(self) -> bool:
        """Whether metrics suggest single agent is sufficient."""
        return (
            self.above_saturation_threshold
            and self.saturation_confidence >= 0.7
            and self.trend_direction != "declining"
        )

    @property
    def multi_agent_benefit_estimate(self) -> float:
        """
        Estimate benefit of multi-agent approach.

        Returns:
            Estimated performance improvement factor (1.0 = no change)
            - >1.0: Multi-agent likely beneficial
            - <1.0: Multi-agent likely detrimental
        """
        if self.above_saturation_threshold:
            # Above threshold: diminishing returns
            # Research shows minimal gains, potential 10-20% overhead
            return 0.9 - (self.distance_from_threshold * 0.5)
        else:
            # Below threshold: potential for significant improvement
            # Further from threshold = more potential benefit
            potential_gain = abs(self.distance_from_threshold) * 1.5
            return min(1.8, 1.0 + potential_gain)  # Cap at 80% improvement

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for storage."""
        return {
            "agent_id": self.agent_id,
            "ecosystem_id": self.ecosystem_id,
            "success_rate": round(self.success_rate, 4),
            "sample_size": self.sample_size,
            "weighted_accuracy": round(self.weighted_accuracy, 4),
            "above_saturation_threshold": self.above_saturation_threshold,
            "distance_from_threshold": round(self.distance_from_threshold, 4),
            "saturation_confidence": round(self.saturation_confidence, 4),
            "trend_direction": self.trend_direction,
            "trend_magnitude": round(self.trend_magnitude, 4),
            "recommends_single_agent": self.recommends_single_agent,
            "multi_agent_benefit_estimate": round(self.multi_agent_benefit_estimate, 4),
            "window_start": self.window_start.isoformat() if self.window_start else None,
            "window_end": self.window_end.isoformat() if self.window_end else None,
        }


class CapabilitySaturationTracker:
    """
    Tracks agent capabilities and detects saturation threshold.

    Maintains rolling windows of execution records per agent to calculate
    capability metrics and make recommendations.
    """

    def __init__(
        self,
        window_size: int = DEFAULT_WINDOW_SIZE,
        saturation_threshold: float = SATURATION_THRESHOLD,
    ):
        """
        Initialize tracker.

        Args:
            window_size: Number of recent executions to consider
            saturation_threshold: Threshold for capability saturation (default 0.45)
        """
        self.window_size = window_size
        self.saturation_threshold = saturation_threshold

        # Per-agent execution windows: {(agent_id, ecosystem_id): deque[ExecutionRecord]}
        self._execution_windows: Dict[tuple, deque] = {}

        # Cached metrics: {(agent_id, ecosystem_id): CapabilityMetrics}
        self._cached_metrics: Dict[tuple, CapabilityMetrics] = {}

    def record_execution(
        self,
        agent_id: int,
        ecosystem_id: int,
        success: bool,
        task_complexity: float = 0.5,
        response_quality: Optional[float] = None,
        error_type: Optional[str] = None,
    ) -> CapabilityMetrics:
        """
        Record an execution and update capability metrics.

        Args:
            agent_id: Agent that executed the task
            ecosystem_id: Ecosystem context
            success: Whether execution succeeded
            task_complexity: Normalized task complexity (0-1)
            response_quality: Optional quality score (0-1)
            error_type: Type of error if failed

        Returns:
            Updated CapabilityMetrics for this agent
        """
        key = (agent_id, ecosystem_id)

        # Initialize window if needed
        if key not in self._execution_windows:
            self._execution_windows[key] = deque(maxlen=self.window_size)

        # Create and add record
        record = ExecutionRecord(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            timestamp=datetime.now(timezone.utc),
            success=success,
            task_complexity=task_complexity,
            response_quality=response_quality,
            error_type=error_type,
        )
        self._execution_windows[key].append(record)

        # Recalculate metrics
        metrics = self._calculate_metrics(key)
        self._cached_metrics[key] = metrics

        # Log threshold crossings
        if metrics.sample_size >= 10:  # Minimum sample size
            if metrics.above_saturation_threshold and metrics.saturation_confidence >= 0.7:
                logger.info(
                    f"Agent {agent_id} above saturation threshold: "
                    f"success_rate={metrics.success_rate:.2%}, "
                    f"distance={metrics.distance_from_threshold:+.2%}"
                )
            elif not metrics.above_saturation_threshold and metrics.saturation_confidence >= 0.7:
                logger.debug(
                    f"Agent {agent_id} below saturation threshold: "
                    f"success_rate={metrics.success_rate:.2%}, "
                    f"multi-agent may benefit"
                )

        return metrics

    def get_metrics(
        self,
        agent_id: int,
        ecosystem_id: int,
    ) -> Optional[CapabilityMetrics]:
        """
        Get current capability metrics for an agent.

        Args:
            agent_id: Agent to get metrics for
            ecosystem_id: Ecosystem context

        Returns:
            CapabilityMetrics or None if no data
        """
        key = (agent_id, ecosystem_id)

        # Return cached if available and recent
        if key in self._cached_metrics:
            return self._cached_metrics[key]

        # Calculate if we have data
        if key in self._execution_windows and self._execution_windows[key]:
            metrics = self._calculate_metrics(key)
            self._cached_metrics[key] = metrics
            return metrics

        return None

    def should_use_multi_agent(
        self,
        agent_id: int,
        ecosystem_id: int,
        task_complexity: float = 0.5,
    ) -> tuple[bool, str]:
        """
        Determine if multi-agent approach is recommended.

        Args:
            agent_id: Primary agent for the task
            ecosystem_id: Ecosystem context
            task_complexity: Complexity of the task (0-1)

        Returns:
            Tuple of (should_use_multi_agent, reasoning)
        """
        metrics = self.get_metrics(agent_id, ecosystem_id)

        if metrics is None or metrics.sample_size < 10:
            return (
                False,
                f"Insufficient data (need 10+ samples, have {metrics.sample_size if metrics else 0})",
            )

        # Above saturation threshold - single agent preferred
        if metrics.above_saturation_threshold and metrics.saturation_confidence >= 0.7:
            return (
                False,
                f"Agent above {self.saturation_threshold:.0%} saturation threshold "
                f"(success_rate={metrics.success_rate:.1%}). "
                f"Multi-agent would add overhead without significant benefit.",
            )

        # Well below threshold - multi-agent may help
        if metrics.success_rate < (self.saturation_threshold - 0.15):
            benefit = metrics.multi_agent_benefit_estimate
            return (
                True,
                f"Agent at {metrics.success_rate:.1%} success rate, "
                f"well below {self.saturation_threshold:.0%} threshold. "
                f"Multi-agent could improve performance by ~{(benefit-1)*100:.0f}%.",
            )

        # Near threshold - depends on task complexity
        if task_complexity > 0.7:
            return (
                True,
                f"Complex task (complexity={task_complexity:.1f}) with agent near "
                f"saturation threshold ({metrics.success_rate:.1%}). "
                f"Multi-agent recommended for reliability.",
            )

        return (
            False,
            f"Agent near saturation threshold ({metrics.success_rate:.1%}). "
            f"Single agent sufficient for moderate complexity tasks.",
        )

    def _calculate_metrics(self, key: tuple) -> CapabilityMetrics:
        """Calculate capability metrics from execution window."""
        agent_id, ecosystem_id = key
        records = list(self._execution_windows.get(key, []))

        if not records:
            return CapabilityMetrics(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )

        # Basic success rate
        successes = sum(1 for r in records if r.success)
        success_rate = successes / len(records) if records else 0.0

        # Complexity-weighted accuracy
        total_weight = sum(r.task_complexity for r in records)
        if total_weight > 0:
            weighted_successes = sum(
                r.task_complexity for r in records if r.success
            )
            weighted_accuracy = weighted_successes / total_weight
        else:
            weighted_accuracy = success_rate

        # Threshold analysis
        distance = success_rate - self.saturation_threshold
        above_threshold = distance > 0

        # Confidence based on sample size and variance
        sample_size = len(records)
        if sample_size >= 50:
            confidence = 0.9
        elif sample_size >= 20:
            confidence = 0.7
        elif sample_size >= 10:
            confidence = 0.5
        else:
            confidence = 0.3

        # Trend analysis (compare recent vs older)
        if sample_size >= 20:
            mid_point = sample_size // 2
            older_records = records[:mid_point]
            recent_records = records[mid_point:]

            older_rate = sum(1 for r in older_records if r.success) / len(older_records)
            recent_rate = sum(1 for r in recent_records if r.success) / len(recent_records)

            trend_magnitude = recent_rate - older_rate

            if trend_magnitude > 0.05:
                trend_direction = "improving"
            elif trend_magnitude < -0.05:
                trend_direction = "declining"
            else:
                trend_direction = "stable"
        else:
            trend_direction = "stable"
            trend_magnitude = 0.0

        # Time window
        timestamps = [r.timestamp for r in records if r.timestamp]
        window_start = min(timestamps) if timestamps else None
        window_end = max(timestamps) if timestamps else None

        return CapabilityMetrics(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            success_rate=success_rate,
            sample_size=sample_size,
            weighted_accuracy=weighted_accuracy,
            above_saturation_threshold=above_threshold,
            distance_from_threshold=distance,
            saturation_confidence=confidence,
            trend_direction=trend_direction,
            trend_magnitude=trend_magnitude,
            window_start=window_start,
            window_end=window_end,
        )

    def get_all_metrics(self) -> Dict[tuple, CapabilityMetrics]:
        """Get all cached metrics."""
        return dict(self._cached_metrics)

    def clear_agent_data(self, agent_id: int, ecosystem_id: int) -> None:
        """Clear data for a specific agent."""
        key = (agent_id, ecosystem_id)
        self._execution_windows.pop(key, None)
        self._cached_metrics.pop(key, None)


# Global tracker instance
_global_tracker: Optional[CapabilitySaturationTracker] = None


def get_capability_tracker() -> CapabilitySaturationTracker:
    """Get the global capability saturation tracker."""
    global _global_tracker
    if _global_tracker is None:
        _global_tracker = CapabilitySaturationTracker()
    return _global_tracker
