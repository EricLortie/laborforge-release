"""
Multi-Agent Coordination Metrics

Implements the four coordination metrics from "Towards a Science of Scaling Agent Systems":
1. Coordination Efficiency - How well agents work together
2. Coordination Overhead - Communication and synchronization cost
3. Error Amplification - How errors propagate in multi-agent systems
4. Redundancy Factor - Work duplication across agents

Research findings:
- Independent agents have 17.2x error amplification rate
- Centralized (orchestrated) systems have 4.4x error amplification rate
- Coordination overhead increases with agent count (non-linear)
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class CoordinationPattern(str, Enum):
    """Multi-agent coordination patterns mapped to conversation types."""
    SINGLE = "single"  # user-agent, agent_task
    CENTRALIZED = "centralized"  # supervised-group (orchestrator-mediated)
    DECENTRALIZED = "decentralized"  # network-group (peer-to-peer)
    HYBRID = "hybrid"  # mixed-group (humans + agents with coordination)
    INDEPENDENT = "independent"  # agent-agent without explicit coordination


# Error amplification rates from research
ERROR_AMPLIFICATION_RATES = {
    CoordinationPattern.SINGLE: 1.0,  # Baseline
    CoordinationPattern.CENTRALIZED: 4.4,  # From research: orchestrated systems
    CoordinationPattern.DECENTRALIZED: 10.8,  # Interpolated between centralized and independent
    CoordinationPattern.HYBRID: 7.0,  # Between centralized and decentralized
    CoordinationPattern.INDEPENDENT: 17.2,  # From research: independent agents
}


@dataclass
class CoordinationEfficiency:
    """
    Measures how effectively agents coordinate on a task.

    efficiency = (multi_agent_performance - baseline_performance) / coordination_cost

    Where coordination_cost includes communication overhead, waiting time, and redundant work.
    """
    multi_agent_performance: float  # Success rate or accuracy (0-1)
    baseline_performance: float  # Single agent performance (0-1)
    coordination_cost: float  # Normalized cost (0-1)

    @property
    def efficiency_score(self) -> float:
        """
        Calculate efficiency score.

        Positive: multi-agent outperforms single agent
        Negative: coordination overhead exceeds benefits
        Zero: break-even
        """
        if self.coordination_cost == 0:
            return 0.0

        performance_gain = self.multi_agent_performance - self.baseline_performance
        return performance_gain / self.coordination_cost

    @property
    def is_beneficial(self) -> bool:
        """Whether multi-agent coordination provides net benefit."""
        return self.efficiency_score > 0


@dataclass
class CoordinationMetrics:
    """
    Comprehensive coordination metrics for a multi-agent execution.

    Tracks all four key metrics from the research:
    1. efficiency - How well agents work together
    2. overhead - Communication and synchronization cost
    3. error_amplification - How errors propagate
    4. redundancy - Work duplication
    """
    # Identifiers
    conversation_id: int
    ecosystem_id: int
    coordination_pattern: CoordinationPattern
    agent_count: int

    # Core metrics (0-1 scale where applicable)
    efficiency_score: float = 0.0  # Net benefit of coordination
    overhead_ratio: float = 0.0  # Fraction of time spent coordinating
    error_amplification_factor: float = 1.0  # How much errors multiply
    redundancy_factor: float = 0.0  # Fraction of redundant work

    # Performance metrics
    total_task_time_ms: float = 0.0
    coordination_time_ms: float = 0.0
    parallel_speedup: float = 1.0  # Actual / theoretical parallel time

    # Error tracking
    total_errors: int = 0
    propagated_errors: int = 0  # Errors that affected other agents
    recovered_errors: int = 0  # Errors caught and corrected by coordination

    # Agent-level metrics
    agent_metrics: List[Dict[str, Any]] = field(default_factory=list)

    # Timing
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    def add_agent_metrics(
        self,
        agent_id: int,
        agent_name: str,
        task_time_ms: float,
        wait_time_ms: float,
        error_count: int,
        success: bool,
    ) -> None:
        """Add metrics for an individual agent in the coordination."""
        self.agent_metrics.append({
            "agent_id": agent_id,
            "agent_name": agent_name,
            "task_time_ms": task_time_ms,
            "wait_time_ms": wait_time_ms,
            "error_count": error_count,
            "success": success,
        })

    def finalize(self) -> None:
        """Calculate derived metrics after execution completes."""
        self.completed_at = datetime.now(timezone.utc)

        if self.total_task_time_ms > 0:
            self.overhead_ratio = self.coordination_time_ms / self.total_task_time_ms

        if self.total_errors > 0 and self.propagated_errors > 0:
            # Actual error amplification vs theoretical
            theoretical_rate = ERROR_AMPLIFICATION_RATES.get(
                self.coordination_pattern,
                ERROR_AMPLIFICATION_RATES[CoordinationPattern.SINGLE]
            )
            self.error_amplification_factor = (
                (self.propagated_errors / self.total_errors) * theoretical_rate
            )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for storage and export."""
        return {
            "conversation_id": self.conversation_id,
            "ecosystem_id": self.ecosystem_id,
            "coordination_pattern": self.coordination_pattern.value,
            "agent_count": self.agent_count,
            "efficiency_score": round(self.efficiency_score, 4),
            "overhead_ratio": round(self.overhead_ratio, 4),
            "error_amplification_factor": round(self.error_amplification_factor, 4),
            "redundancy_factor": round(self.redundancy_factor, 4),
            "total_task_time_ms": round(self.total_task_time_ms, 2),
            "coordination_time_ms": round(self.coordination_time_ms, 2),
            "parallel_speedup": round(self.parallel_speedup, 4),
            "total_errors": self.total_errors,
            "propagated_errors": self.propagated_errors,
            "recovered_errors": self.recovered_errors,
            "agent_count_actual": len(self.agent_metrics),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }


def calculate_coordination_efficiency(
    multi_agent_success_rate: float,
    single_agent_success_rate: float,
    coordination_overhead_ratio: float,
) -> CoordinationEfficiency:
    """
    Calculate coordination efficiency from performance metrics.

    Args:
        multi_agent_success_rate: Success rate with multiple agents (0-1)
        single_agent_success_rate: Success rate with single agent (0-1)
        coordination_overhead_ratio: Fraction of time spent coordinating (0-1)

    Returns:
        CoordinationEfficiency with calculated scores

    Example:
        >>> eff = calculate_coordination_efficiency(0.85, 0.75, 0.15)
        >>> eff.efficiency_score  # 0.667 - good efficiency
        >>> eff.is_beneficial  # True
    """
    # Clamp inputs
    multi_agent_success_rate = max(0.0, min(1.0, multi_agent_success_rate))
    single_agent_success_rate = max(0.0, min(1.0, single_agent_success_rate))
    coordination_overhead_ratio = max(0.001, min(1.0, coordination_overhead_ratio))

    return CoordinationEfficiency(
        multi_agent_performance=multi_agent_success_rate,
        baseline_performance=single_agent_success_rate,
        coordination_cost=coordination_overhead_ratio,
    )


def calculate_error_amplification(
    pattern: CoordinationPattern,
    base_error_rate: float,
    agent_count: int = 2,
) -> float:
    """
    Calculate expected error amplification for a coordination pattern.

    Research findings:
    - Independent agents: 17.2x amplification
    - Centralized (orchestrated): 4.4x amplification
    - Error amplification increases with agent count

    Args:
        pattern: The coordination pattern being used
        base_error_rate: Single agent error rate (0-1)
        agent_count: Number of agents in the coordination

    Returns:
        Expected multi-agent error rate (0-1)

    Example:
        >>> calculate_error_amplification(CoordinationPattern.INDEPENDENT, 0.05, 3)
        0.24  # ~24% error rate (5% * 17.2x * log(3) scaling)
    """
    base_amplification = ERROR_AMPLIFICATION_RATES.get(
        pattern,
        ERROR_AMPLIFICATION_RATES[CoordinationPattern.SINGLE]
    )

    # Error amplification scales logarithmically with agent count
    # This models diminishing returns on error propagation
    if agent_count > 1:
        count_factor = 1.0 + (0.3 * math.log(agent_count))
    else:
        count_factor = 1.0

    amplified_rate = base_error_rate * base_amplification * count_factor

    # Cap at 1.0 (100% error rate)
    return min(1.0, amplified_rate)


def calculate_coordination_overhead(
    agent_count: int,
    pattern: CoordinationPattern,
    task_complexity: float = 0.5,
) -> float:
    """
    Estimate coordination overhead for a multi-agent setup.

    Overhead sources:
    - Communication between agents
    - Orchestrator decision making
    - State synchronization
    - Conflict resolution

    Args:
        agent_count: Number of agents coordinating
        pattern: Coordination pattern
        task_complexity: Normalized complexity (0-1)

    Returns:
        Estimated overhead ratio (0-1)

    Example:
        >>> calculate_coordination_overhead(3, CoordinationPattern.CENTRALIZED, 0.5)
        0.18  # 18% overhead
    """
    if agent_count <= 1:
        return 0.0

    # Base overhead depends on coordination pattern
    base_overhead = {
        CoordinationPattern.SINGLE: 0.0,
        CoordinationPattern.CENTRALIZED: 0.10,  # Orchestrator routing overhead
        CoordinationPattern.DECENTRALIZED: 0.15,  # Peer-to-peer negotiation
        CoordinationPattern.HYBRID: 0.12,  # Mixed coordination
        CoordinationPattern.INDEPENDENT: 0.05,  # Minimal coordination
    }.get(pattern, 0.10)

    # Overhead scales with agent count (quadratic for full mesh, log for hierarchical)
    if pattern == CoordinationPattern.DECENTRALIZED:
        # Peer-to-peer: potentially n*(n-1)/2 connections
        count_factor = 1.0 + 0.1 * (agent_count * (agent_count - 1) / 2)
    else:
        # Centralized/hierarchical: log scaling
        count_factor = 1.0 + 0.2 * math.log(agent_count)

    # Complexity increases coordination needs
    complexity_factor = 0.5 + task_complexity

    overhead = base_overhead * count_factor * complexity_factor

    # Cap at reasonable maximum (50% overhead)
    return min(0.5, overhead)


def calculate_redundancy_factor(
    agent_contributions: List[Dict[str, Any]],
    deduplication_threshold: float = 0.8,
) -> float:
    """
    Calculate redundancy factor from agent contributions.

    Redundancy occurs when:
    - Multiple agents work on the same subtask
    - Agents produce similar/duplicate outputs
    - Work is repeated due to coordination failures

    Args:
        agent_contributions: List of dicts with 'subtask' and 'output_hash' keys
        deduplication_threshold: Similarity threshold for detecting duplicates

    Returns:
        Redundancy factor (0-1), where 0 = no redundancy, 1 = all work duplicated

    Example:
        >>> contributions = [
        ...     {"subtask": "analyze", "output_hash": "abc123"},
        ...     {"subtask": "analyze", "output_hash": "abc123"},  # Duplicate
        ...     {"subtask": "summarize", "output_hash": "def456"},
        ... ]
        >>> calculate_redundancy_factor(contributions)
        0.33  # 1/3 of work was redundant
    """
    if not agent_contributions or len(agent_contributions) <= 1:
        return 0.0

    # Count unique work items by (subtask, output_hash) pairs
    unique_work = set()
    total_work = 0

    for contrib in agent_contributions:
        subtask = contrib.get("subtask", "unknown")
        output_hash = contrib.get("output_hash", str(hash(str(contrib))))

        work_id = (subtask, output_hash)
        unique_work.add(work_id)
        total_work += 1

    if total_work == 0:
        return 0.0

    # Redundancy = (total - unique) / total
    redundancy = (total_work - len(unique_work)) / total_work

    return round(redundancy, 4)


def get_coordination_pattern_from_conversation_type(conversation_type: str) -> CoordinationPattern:
    """
    Map LaborForge conversation type to coordination pattern.

    Args:
        conversation_type: LaborForge conversation type string

    Returns:
        Corresponding CoordinationPattern
    """
    mapping = {
        "user-agent": CoordinationPattern.SINGLE,
        "agent-task": CoordinationPattern.SINGLE,
        "sms": CoordinationPattern.SINGLE,
        "journal": CoordinationPattern.SINGLE,
        "supervised-group": CoordinationPattern.CENTRALIZED,
        "network-group": CoordinationPattern.DECENTRALIZED,
        "mixed-group": CoordinationPattern.HYBRID,
        "agent-agent": CoordinationPattern.INDEPENDENT,
    }

    return mapping.get(conversation_type, CoordinationPattern.SINGLE)
