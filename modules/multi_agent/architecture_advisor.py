"""
Multi-Agent Architecture Selection Advisor

Recommends optimal architecture based on:
1. Task classification (parallelizable vs sequential)
2. Agent capability saturation
3. Historical performance data
4. Coordination overhead estimates

Research-backed architecture selection:
- Single: Best for sequential tasks or when agent above 45% saturation
- Centralized (supervised-group): Best for complex parallelizable tasks
- Decentralized (network-group): Best for highly independent subtasks
- Hybrid (mixed-group): Best for tasks with both parallel and sequential phases

The predictive model from research achieves R²=0.513 for architecture selection.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional

from modules.multi_agent.coordination_metrics import (
    CoordinationPattern,
    calculate_coordination_overhead,
    calculate_error_amplification,
)
from modules.multi_agent.task_classifier import (
    TaskType,
    TaskClassification,
    TaskClassifier,
)
from modules.multi_agent.capability_tracker import (
    CapabilityMetrics,
    CapabilitySaturationTracker,
    SATURATION_THRESHOLD,
    get_capability_tracker,
)

logger = logging.getLogger(__name__)


class ArchitectureType(str, Enum):
    """Multi-agent architecture types."""
    SINGLE = "single"  # user-agent
    CENTRALIZED = "centralized"  # supervised-group
    DECENTRALIZED = "decentralized"  # network-group
    HYBRID = "hybrid"  # mixed-group


# Map to LaborForge conversation types
ARCHITECTURE_TO_CONVERSATION_TYPE = {
    ArchitectureType.SINGLE: "user-agent",
    ArchitectureType.CENTRALIZED: "supervised-group",
    ArchitectureType.DECENTRALIZED: "network-group",
    ArchitectureType.HYBRID: "mixed-group",
}

CONVERSATION_TYPE_TO_ARCHITECTURE = {v: k for k, v in ARCHITECTURE_TO_CONVERSATION_TYPE.items()}


@dataclass
class ArchitectureRecommendation:
    """
    Architecture recommendation with full reasoning.

    Provides transparency into the decision-making process.
    """
    recommended_architecture: ArchitectureType
    confidence: float  # 0-1 confidence in recommendation
    recommended_agent_count: int
    expected_performance: float  # Expected success rate (0-1)
    expected_speedup: float  # Expected time improvement factor

    # Decision factors
    task_classification: TaskClassification
    capability_metrics: Optional[CapabilityMetrics]
    coordination_overhead: float
    error_amplification: float

    # Reasoning
    reasoning: List[str]
    alternatives: List[Dict[str, Any]]

    @property
    def conversation_type(self) -> str:
        """Get LaborForge conversation type for this architecture."""
        return ARCHITECTURE_TO_CONVERSATION_TYPE[self.recommended_architecture]

    @property
    def is_multi_agent(self) -> bool:
        """Whether recommendation is for multi-agent."""
        return self.recommended_architecture != ArchitectureType.SINGLE

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for storage and logging."""
        return {
            "recommended_architecture": self.recommended_architecture.value,
            "conversation_type": self.conversation_type,
            "confidence": round(self.confidence, 3),
            "recommended_agent_count": self.recommended_agent_count,
            "expected_performance": round(self.expected_performance, 3),
            "expected_speedup": round(self.expected_speedup, 3),
            "task_type": self.task_classification.task_type.value,
            "task_confidence": round(self.task_classification.confidence, 3),
            "capability_above_saturation": (
                self.capability_metrics.above_saturation_threshold
                if self.capability_metrics else None
            ),
            "coordination_overhead": round(self.coordination_overhead, 3),
            "error_amplification": round(self.error_amplification, 3),
            "reasoning": self.reasoning,
            "alternatives": self.alternatives,
        }


class ArchitectureAdvisor:
    """
    Advises on optimal multi-agent architecture selection.

    Combines task classification, capability tracking, and coordination
    metrics to recommend the best architecture for a given task.
    """

    def __init__(
        self,
        task_classifier: Optional[TaskClassifier] = None,
        capability_tracker: Optional[CapabilitySaturationTracker] = None,
    ):
        """
        Initialize advisor.

        Args:
            task_classifier: Optional custom task classifier
            capability_tracker: Optional custom capability tracker
        """
        self.task_classifier = task_classifier or TaskClassifier()
        self.capability_tracker = capability_tracker or get_capability_tracker()

    def recommend(
        self,
        task_description: str,
        agent_id: int,
        ecosystem_id: int,
        available_agents: Optional[List[int]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> ArchitectureRecommendation:
        """
        Recommend optimal architecture for a task.

        Args:
            task_description: Natural language task description
            agent_id: Primary agent ID
            ecosystem_id: Ecosystem context
            available_agents: Optional list of available agent IDs
            context: Optional additional context

        Returns:
            ArchitectureRecommendation with full analysis
        """
        context = context or {}
        reasoning: List[str] = []
        alternatives: List[Dict[str, Any]] = []

        # Step 1: Classify the task
        task_classification = self.task_classifier.classify(task_description, context)
        reasoning.append(
            f"Task classified as {task_classification.task_type.value} "
            f"(confidence: {task_classification.confidence:.0%})"
        )

        # Step 2: Check agent capability saturation
        capability_metrics = self.capability_tracker.get_metrics(agent_id, ecosystem_id)
        if capability_metrics and capability_metrics.sample_size >= 10:
            if capability_metrics.above_saturation_threshold:
                reasoning.append(
                    f"Agent above {SATURATION_THRESHOLD:.0%} saturation threshold "
                    f"(success_rate: {capability_metrics.success_rate:.0%})"
                )
            else:
                reasoning.append(
                    f"Agent below saturation threshold "
                    f"(success_rate: {capability_metrics.success_rate:.0%}), "
                    f"multi-agent may benefit"
                )
        else:
            reasoning.append("Insufficient capability data for agent")

        # Step 3: Determine architecture based on task type and capability
        recommended_arch, arch_reasoning = self._select_architecture(
            task_classification,
            capability_metrics,
            available_agents,
        )
        reasoning.extend(arch_reasoning)

        # Step 4: Calculate recommended agent count
        if recommended_arch == ArchitectureType.SINGLE:
            agent_count = 1
        else:
            agent_count = self._calculate_agent_count(
                task_classification,
                available_agents,
            )
        reasoning.append(f"Recommended agent count: {agent_count}")

        # Step 5: Calculate coordination metrics
        pattern = self._architecture_to_pattern(recommended_arch)
        task_complexity = context.get("task_complexity", 0.5)

        coordination_overhead = calculate_coordination_overhead(
            agent_count=agent_count,
            pattern=pattern,
            task_complexity=task_complexity,
        )

        base_error_rate = (
            1.0 - capability_metrics.success_rate
            if capability_metrics and capability_metrics.success_rate
            else 0.1
        )
        error_amplification = calculate_error_amplification(
            pattern=pattern,
            base_error_rate=base_error_rate,
            agent_count=agent_count,
        )

        # Step 6: Estimate expected performance
        expected_performance = self._estimate_performance(
            task_classification,
            capability_metrics,
            recommended_arch,
            coordination_overhead,
        )

        expected_speedup = self._estimate_speedup(
            task_classification,
            agent_count,
            coordination_overhead,
        )

        # Step 7: Calculate overall confidence
        confidence = self._calculate_confidence(
            task_classification,
            capability_metrics,
        )

        # Step 8: Generate alternatives
        alternatives = self._generate_alternatives(
            task_classification,
            capability_metrics,
            recommended_arch,
        )

        return ArchitectureRecommendation(
            recommended_architecture=recommended_arch,
            confidence=confidence,
            recommended_agent_count=agent_count,
            expected_performance=expected_performance,
            expected_speedup=expected_speedup,
            task_classification=task_classification,
            capability_metrics=capability_metrics,
            coordination_overhead=coordination_overhead,
            error_amplification=error_amplification,
            reasoning=reasoning,
            alternatives=alternatives,
        )

    def _select_architecture(
        self,
        task_classification: TaskClassification,
        capability_metrics: Optional[CapabilityMetrics],
        available_agents: Optional[List[int]],
    ) -> tuple[ArchitectureType, List[str]]:
        """Select architecture based on task and capability."""
        reasoning = []

        # Rule 1: Sequential tasks -> Single agent
        if task_classification.task_type == TaskType.SEQUENTIAL:
            reasoning.append(
                "Sequential task detected - multi-agent would reduce performance by 39-70%"
            )
            return ArchitectureType.SINGLE, reasoning

        # Rule 2: Above saturation threshold -> Single agent (unless highly parallel)
        if capability_metrics and capability_metrics.above_saturation_threshold:
            if capability_metrics.saturation_confidence >= 0.7:
                if task_classification.task_type == TaskType.PARALLELIZABLE:
                    if task_classification.confidence >= 0.8:
                        reasoning.append(
                            "Highly parallelizable task - multi-agent despite saturation"
                        )
                        return ArchitectureType.CENTRALIZED, reasoning

                reasoning.append(
                    "Agent above saturation - single agent preferred"
                )
                return ArchitectureType.SINGLE, reasoning

        # Rule 3: Highly parallelizable with multiple available agents -> Decentralized
        if (
            task_classification.task_type == TaskType.PARALLELIZABLE
            and task_classification.confidence >= 0.7
            and available_agents
            and len(available_agents) >= 3
        ):
            reasoning.append(
                "Highly parallelizable with multiple agents - decentralized architecture"
            )
            return ArchitectureType.DECENTRALIZED, reasoning

        # Rule 4: Parallelizable -> Centralized (orchestrated)
        if task_classification.task_type == TaskType.PARALLELIZABLE:
            reasoning.append(
                "Parallelizable task - centralized orchestration recommended"
            )
            return ArchitectureType.CENTRALIZED, reasoning

        # Rule 5: Hybrid tasks -> Hybrid architecture
        if task_classification.task_type == TaskType.HYBRID:
            reasoning.append(
                "Hybrid task with parallel and sequential phases"
            )
            return ArchitectureType.HYBRID, reasoning

        # Rule 6: Unknown -> Conservative single agent
        reasoning.append("Uncertain classification - defaulting to single agent")
        return ArchitectureType.SINGLE, reasoning

    def _calculate_agent_count(
        self,
        task_classification: TaskClassification,
        available_agents: Optional[List[int]],
    ) -> int:
        """Calculate optimal agent count."""
        # Start with task-suggested count
        suggested = task_classification.suggested_agent_count

        # Cap by available agents
        if available_agents:
            suggested = min(suggested, len(available_agents))

        # Research shows diminishing returns beyond 4-5 agents
        # Error amplification increases significantly
        return min(max(1, suggested), 5)

    def _architecture_to_pattern(self, arch: ArchitectureType) -> CoordinationPattern:
        """Map architecture type to coordination pattern."""
        mapping = {
            ArchitectureType.SINGLE: CoordinationPattern.SINGLE,
            ArchitectureType.CENTRALIZED: CoordinationPattern.CENTRALIZED,
            ArchitectureType.DECENTRALIZED: CoordinationPattern.DECENTRALIZED,
            ArchitectureType.HYBRID: CoordinationPattern.HYBRID,
        }
        return mapping.get(arch, CoordinationPattern.SINGLE)

    def _estimate_performance(
        self,
        task_classification: TaskClassification,
        capability_metrics: Optional[CapabilityMetrics],
        architecture: ArchitectureType,
        coordination_overhead: float,
    ) -> float:
        """Estimate expected performance for the recommended architecture."""
        # Base performance from capability metrics or default
        if capability_metrics and capability_metrics.success_rate:
            base_performance = capability_metrics.success_rate
        else:
            base_performance = 0.5  # Assume moderate baseline

        if architecture == ArchitectureType.SINGLE:
            return base_performance

        # Multi-agent adjustment
        task_impact = task_classification.expected_performance_impact

        # Apply task-based impact
        adjusted = base_performance * (1 + task_impact)

        # Subtract coordination overhead penalty
        adjusted -= coordination_overhead * 0.5

        # Clamp to valid range
        return max(0.1, min(0.95, adjusted))

    def _estimate_speedup(
        self,
        task_classification: TaskClassification,
        agent_count: int,
        coordination_overhead: float,
    ) -> float:
        """Estimate time speedup factor."""
        if agent_count == 1:
            return 1.0

        if task_classification.task_type == TaskType.PARALLELIZABLE:
            # Theoretical speedup capped by coordination overhead
            theoretical = agent_count
            actual = theoretical * (1 - coordination_overhead)
            return max(1.0, actual)

        elif task_classification.task_type == TaskType.SEQUENTIAL:
            # Sequential tasks slow down with multi-agent
            return max(0.5, 1.0 - coordination_overhead)

        else:
            # Hybrid/unknown: modest speedup
            return max(1.0, 1.0 + (agent_count - 1) * 0.2)

    def _calculate_confidence(
        self,
        task_classification: TaskClassification,
        capability_metrics: Optional[CapabilityMetrics],
    ) -> float:
        """Calculate overall recommendation confidence."""
        confidence_factors = []

        # Task classification confidence
        confidence_factors.append(task_classification.confidence)

        # Capability data confidence
        if capability_metrics:
            confidence_factors.append(capability_metrics.saturation_confidence)
        else:
            confidence_factors.append(0.3)  # Low confidence without data

        # Average confidence
        return sum(confidence_factors) / len(confidence_factors)

    def _generate_alternatives(
        self,
        task_classification: TaskClassification,
        capability_metrics: Optional[CapabilityMetrics],
        recommended: ArchitectureType,
    ) -> List[Dict[str, Any]]:
        """Generate alternative architecture options."""
        alternatives = []

        for arch in ArchitectureType:
            if arch == recommended:
                continue

            # Calculate rough suitability score
            if arch == ArchitectureType.SINGLE:
                if task_classification.task_type == TaskType.SEQUENTIAL:
                    score = 0.9
                elif capability_metrics and capability_metrics.above_saturation_threshold:
                    score = 0.8
                else:
                    score = 0.4
            elif arch == ArchitectureType.CENTRALIZED:
                if task_classification.task_type == TaskType.PARALLELIZABLE:
                    score = 0.8
                else:
                    score = 0.5
            elif arch == ArchitectureType.DECENTRALIZED:
                if task_classification.task_type == TaskType.PARALLELIZABLE:
                    score = 0.7
                else:
                    score = 0.3
            else:  # HYBRID
                score = 0.5

            alternatives.append({
                "architecture": arch.value,
                "conversation_type": ARCHITECTURE_TO_CONVERSATION_TYPE[arch],
                "suitability_score": round(score, 2),
            })

        # Sort by suitability
        alternatives.sort(key=lambda x: x["suitability_score"], reverse=True)
        return alternatives


def recommend_architecture(
    task_description: str,
    agent_id: int,
    ecosystem_id: int,
    available_agents: Optional[List[int]] = None,
    context: Optional[Dict[str, Any]] = None,
) -> ArchitectureRecommendation:
    """
    Convenience function to get architecture recommendation.

    Args:
        task_description: Natural language task description
        agent_id: Primary agent ID
        ecosystem_id: Ecosystem context
        available_agents: Optional list of available agent IDs
        context: Optional additional context

    Returns:
        ArchitectureRecommendation

    Example:
        >>> rec = recommend_architecture(
        ...     "Compare AWS, GCP, and Azure pricing",
        ...     agent_id=1,
        ...     ecosystem_id=1,
        ... )
        >>> rec.recommended_architecture
        ArchitectureType.CENTRALIZED
        >>> rec.conversation_type
        "supervised-group"
    """
    advisor = ArchitectureAdvisor()
    return advisor.recommend(
        task_description=task_description,
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        available_agents=available_agents,
        context=context,
    )
