"""
Multi-Agent Analytics Integration

Integrates multi-agent coordination metrics with the existing analytics system.
Uses existing JSON columns in analytics tables to avoid schema migrations.

Integration points:
1. ConversationAnalytics - coordination_metrics in metadata
2. AgentAnalytics - capability_metrics in tools_usage
3. EcosystemAnalytics - multi_agent_summary in metadata
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from modules.multi_agent.coordination_metrics import (
    CoordinationMetrics,
    CoordinationPattern,
    get_coordination_pattern_from_conversation_type,
    calculate_coordination_efficiency,
    calculate_coordination_overhead,
    calculate_error_amplification,
)
from modules.multi_agent.capability_tracker import (
    CapabilitySaturationTracker,
    CapabilityMetrics,
    SATURATION_THRESHOLD,
    get_capability_tracker,
)
from modules.multi_agent.architecture_advisor import (
    ArchitectureAdvisor,
    ArchitectureRecommendation,
)
from modules.multi_agent.task_classifier import TaskClassification, classify_task

logger = logging.getLogger(__name__)


class MultiAgentAnalyticsIntegration:
    """
    Integrates multi-agent metrics with the existing analytics system.

    Hooks into:
    - Conversation execution for coordination metrics
    - Analytics collection for aggregated metrics
    - Logging for observability
    """

    def __init__(
        self,
        db: Session,
        capability_tracker: Optional[CapabilitySaturationTracker] = None,
    ):
        """
        Initialize integration.

        Args:
            db: Database session
            capability_tracker: Optional custom capability tracker
        """
        self.db = db
        self.capability_tracker = capability_tracker or get_capability_tracker()

    def record_conversation_execution(
        self,
        conversation_id: int,
        ecosystem_id: int,
        conversation_type: str,
        agent_ids: List[int],
        success: bool,
        total_time_ms: float,
        coordination_time_ms: float = 0.0,
        error_count: int = 0,
        propagated_errors: int = 0,
    ) -> Dict[str, Any]:
        """
        Record multi-agent coordination metrics for a conversation execution.

        Args:
            conversation_id: Conversation ID
            ecosystem_id: Ecosystem ID
            conversation_type: LaborForge conversation type
            agent_ids: List of participating agent IDs
            success: Whether execution succeeded
            total_time_ms: Total execution time
            coordination_time_ms: Time spent on coordination
            error_count: Total errors
            propagated_errors: Errors that propagated between agents

        Returns:
            Dict of recorded metrics
        """
        pattern = get_coordination_pattern_from_conversation_type(conversation_type)
        agent_count = len(agent_ids)

        # Create coordination metrics
        metrics = CoordinationMetrics(
            conversation_id=conversation_id,
            ecosystem_id=ecosystem_id,
            coordination_pattern=pattern,
            agent_count=agent_count,
            total_task_time_ms=total_time_ms,
            coordination_time_ms=coordination_time_ms,
            total_errors=error_count,
            propagated_errors=propagated_errors,
            started_at=datetime.now(timezone.utc),
        )

        # Calculate derived metrics
        metrics.finalize()

        # Calculate efficiency if multi-agent
        if agent_count > 1 and total_time_ms > 0:
            # Estimate single-agent baseline (would need historical data for accuracy)
            single_agent_time = total_time_ms * 0.8  # Conservative estimate
            single_agent_success = 0.7  # Baseline assumption

            efficiency = calculate_coordination_efficiency(
                multi_agent_success_rate=1.0 if success else 0.0,
                single_agent_success_rate=single_agent_success,
                coordination_overhead_ratio=metrics.overhead_ratio,
            )
            metrics.efficiency_score = efficiency.efficiency_score

        # Record capability metrics for each agent
        for agent_id in agent_ids:
            self.capability_tracker.record_execution(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=success,
                task_complexity=0.5,  # Default; could be enhanced with actual complexity
            )

        # Log for observability
        self._log_coordination_metrics(metrics)

        return metrics.to_dict()

    def get_agent_capability_report(
        self,
        agent_id: int,
        ecosystem_id: int,
    ) -> Dict[str, Any]:
        """
        Get capability report for an agent.

        Args:
            agent_id: Agent ID
            ecosystem_id: Ecosystem ID

        Returns:
            Capability report dict
        """
        metrics = self.capability_tracker.get_metrics(agent_id, ecosystem_id)

        if metrics is None:
            return {
                "agent_id": agent_id,
                "ecosystem_id": ecosystem_id,
                "status": "insufficient_data",
                "message": "Need at least 10 executions for capability assessment",
            }

        # Get multi-agent recommendation
        use_multi, reasoning = self.capability_tracker.should_use_multi_agent(
            agent_id, ecosystem_id
        )

        return {
            "agent_id": agent_id,
            "ecosystem_id": ecosystem_id,
            "status": "available",
            "metrics": metrics.to_dict(),
            "saturation_threshold": SATURATION_THRESHOLD,
            "recommendations": {
                "use_multi_agent": use_multi,
                "reasoning": reasoning,
                "expected_benefit": metrics.multi_agent_benefit_estimate,
            },
        }

    def get_architecture_recommendation(
        self,
        task_description: str,
        agent_id: int,
        ecosystem_id: int,
        available_agents: Optional[List[int]] = None,
    ) -> Dict[str, Any]:
        """
        Get architecture recommendation for a task.

        Args:
            task_description: Natural language task description
            agent_id: Primary agent ID
            ecosystem_id: Ecosystem ID
            available_agents: Optional list of available agent IDs

        Returns:
            Architecture recommendation dict
        """
        advisor = ArchitectureAdvisor(
            capability_tracker=self.capability_tracker,
        )

        recommendation = advisor.recommend(
            task_description=task_description,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            available_agents=available_agents,
        )

        # Log recommendation
        logger.info(
            f"Architecture recommendation for agent {agent_id}: "
            f"{recommendation.recommended_architecture.value} "
            f"(confidence={recommendation.confidence:.0%})"
        )

        return recommendation.to_dict()

    def get_ecosystem_multi_agent_summary(
        self,
        ecosystem_id: int,
    ) -> Dict[str, Any]:
        """
        Get multi-agent analytics summary for an ecosystem.

        Aggregates coordination metrics across all agents and conversations.

        Args:
            ecosystem_id: Ecosystem ID

        Returns:
            Summary dict for ecosystem analytics
        """
        # Get all capability metrics for this ecosystem
        all_metrics = self.capability_tracker.get_all_metrics()
        ecosystem_metrics = [
            m for (agent_id, eco_id), m in all_metrics.items()
            if eco_id == ecosystem_id
        ]

        if not ecosystem_metrics:
            return {
                "ecosystem_id": ecosystem_id,
                "status": "no_data",
                "agent_count": 0,
            }

        # Aggregate metrics
        total_agents = len(ecosystem_metrics)
        above_threshold = sum(
            1 for m in ecosystem_metrics if m.above_saturation_threshold
        )
        avg_success_rate = (
            sum(m.success_rate for m in ecosystem_metrics) / total_agents
        )

        # Trend analysis
        improving = sum(1 for m in ecosystem_metrics if m.trend_direction == "improving")
        declining = sum(1 for m in ecosystem_metrics if m.trend_direction == "declining")

        return {
            "ecosystem_id": ecosystem_id,
            "status": "available",
            "total_agents_tracked": total_agents,
            "agents_above_saturation": above_threshold,
            "agents_below_saturation": total_agents - above_threshold,
            "saturation_threshold": SATURATION_THRESHOLD,
            "avg_success_rate": round(avg_success_rate, 4),
            "trend_summary": {
                "improving": improving,
                "declining": declining,
                "stable": total_agents - improving - declining,
            },
            "multi_agent_recommendation": (
                "Most agents above saturation - single-agent preferred"
                if above_threshold > total_agents / 2
                else "Multi-agent may benefit ecosystem performance"
            ),
        }

    def _log_coordination_metrics(self, metrics: CoordinationMetrics) -> None:
        """Log coordination metrics for observability."""
        if metrics.agent_count > 1:
            logger.info(
                f"[MULTI_AGENT_METRICS] conversation={metrics.conversation_id}, "
                f"pattern={metrics.coordination_pattern.value}, "
                f"agents={metrics.agent_count}, "
                f"efficiency={metrics.efficiency_score:.3f}, "
                f"overhead={metrics.overhead_ratio:.1%}, "
                f"error_amplification={metrics.error_amplification_factor:.2f}"
            )


def record_multi_agent_execution(
    db: Session,
    conversation_id: int,
    ecosystem_id: int,
    conversation_type: str,
    agent_ids: List[int],
    success: bool,
    total_time_ms: float,
    coordination_time_ms: float = 0.0,
    error_count: int = 0,
    propagated_errors: int = 0,
) -> Dict[str, Any]:
    """
    Convenience function to record multi-agent execution metrics.

    Args:
        db: Database session
        conversation_id: Conversation ID
        ecosystem_id: Ecosystem ID
        conversation_type: LaborForge conversation type
        agent_ids: List of participating agent IDs
        success: Whether execution succeeded
        total_time_ms: Total execution time
        coordination_time_ms: Time spent on coordination
        error_count: Total errors
        propagated_errors: Errors that propagated between agents

    Returns:
        Dict of recorded metrics
    """
    integration = MultiAgentAnalyticsIntegration(db)
    return integration.record_conversation_execution(
        conversation_id=conversation_id,
        ecosystem_id=ecosystem_id,
        conversation_type=conversation_type,
        agent_ids=agent_ids,
        success=success,
        total_time_ms=total_time_ms,
        coordination_time_ms=coordination_time_ms,
        error_count=error_count,
        propagated_errors=propagated_errors,
    )


def record_agent_execution(
    agent_id: int,
    ecosystem_id: int,
    success: bool,
    task_complexity: float = 0.5,
) -> Optional[CapabilityMetrics]:
    """
    Simple hook to record a single agent execution for capability tracking.

    This is the primary integration point for graph_executor.py.
    Call this after each successful or failed agent turn.

    Args:
        agent_id: Agent that executed
        ecosystem_id: Ecosystem context
        success: Whether execution succeeded
        task_complexity: Task complexity (0-1), default 0.5

    Returns:
        Updated CapabilityMetrics or None if tracking failed

    Example:
        # In graph_executor.py after successful execution:
        from modules.multi_agent.analytics_integration import record_agent_execution
        record_agent_execution(agent.id, conversation.ecosystem_id, success=True)
    """
    try:
        tracker = get_capability_tracker()
        metrics = tracker.record_execution(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            success=success,
            task_complexity=task_complexity,
        )

        # Log saturation threshold crossings for observability
        if metrics.sample_size >= 10:
            status = "above" if metrics.above_saturation_threshold else "below"
            logger.debug(
                f"[CAPABILITY_TRACKING] agent={agent_id} ecosystem={ecosystem_id} "
                f"success={success} rate={metrics.success_rate:.1%} "
                f"status={status}_threshold samples={metrics.sample_size}"
            )

        return metrics
    except Exception as e:
        # Fail silently - capability tracking should never break execution
        logger.debug(f"Failed to record agent execution for capability tracking: {e}")
        return None


def get_agent_saturation_status(
    agent_id: int,
    ecosystem_id: int,
) -> Optional[str]:
    """
    Get agent's capability saturation status for telemetry.

    Args:
        agent_id: Agent ID
        ecosystem_id: Ecosystem ID

    Returns:
        "above_threshold", "below_threshold", or None if insufficient data
    """
    try:
        tracker = get_capability_tracker()
        metrics = tracker.get_metrics(agent_id, ecosystem_id)

        if metrics is None or metrics.sample_size < 10:
            return None

        return "above_threshold" if metrics.above_saturation_threshold else "below_threshold"
    except Exception:
        return None
