"""
Agent Execution Metrics

Structured metrics collection for agent execution in the LangGraph framework.
Tracks performance, resource usage, and quality metrics for observability.

These metrics are designed to be:
- Lightweight: Minimal overhead during execution
- Structured: Easily queryable and dashboardable
- Exportable: Compatible with Prometheus, LangSmith, and internal analytics
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class ToolExecutionMetrics:
    """Metrics for a single tool execution."""
    tool_name: str
    execution_ms: float
    success: bool
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    input_size_bytes: int = 0
    output_size_bytes: int = 0
    started_at: Optional[datetime] = None


@dataclass
class LLMCallMetrics:
    """Metrics for a single LLM invocation."""
    provider: str
    model: str
    latency_ms: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    reasoning_tokens: int = 0  # Reasoning tokens for models like o1, o3, DeepSeek R1
    success: bool = True
    retry_count: int = 0
    fallback_used: bool = False
    error_type: Optional[str] = None


@dataclass
class AgentExecutionMetrics:
    """
    Comprehensive metrics for a single agent execution turn.

    These metrics capture the full lifecycle of an agent's response to a user message,
    including prompt building, LLM calls, tool executions, and any retries.
    """
    # Identifiers
    conversation_id: int
    ecosystem_id: int
    agent_id: int
    user_id: Optional[int] = None
    execution_id: Optional[str] = None

    # Timing metrics (in milliseconds)
    total_latency_ms: float = 0.0
    prompt_build_ms: float = 0.0
    llm_latency_ms: float = 0.0
    tool_execution_ms: float = 0.0
    state_update_ms: float = 0.0

    # Token metrics
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    reasoning_tokens: int = 0  # Reasoning tokens for models like o1, o3, DeepSeek R1

    # Execution counts
    iterations: int = 0
    tools_called: int = 0
    retries: int = 0
    fallbacks_used: int = 0

    # Tool details
    tool_metrics: List[ToolExecutionMetrics] = field(default_factory=list)

    # LLM call details
    llm_metrics: List[LLMCallMetrics] = field(default_factory=list)

    # Quality metrics (optional, from reflection)
    quality_score: Optional[float] = None
    reflection_count: int = 0

    # Context
    provider: Optional[str] = None
    model: Optional[str] = None
    semantic_tool_refinement_used: bool = False
    tools_refined_count: Optional[int] = None

    # Timestamps
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    # Status
    success: bool = True
    error_type: Optional[str] = None
    error_message: Optional[str] = None

    # Multi-agent coordination metrics (from research: "Towards a Science of Scaling Agent Systems")
    # These track coordination efficiency, overhead, and error amplification
    coordination_pattern: Optional[str] = None  # "single", "centralized", "decentralized", "hybrid"
    agent_count: int = 1  # Number of agents in coordination
    coordination_time_ms: float = 0.0  # Time spent on coordination overhead
    coordination_overhead_ratio: float = 0.0  # coordination_time / total_time
    error_amplification_factor: float = 1.0  # How much errors multiplied (1.0 = no amplification)
    coordination_efficiency_score: float = 0.0  # Net benefit of coordination
    capability_saturation_status: Optional[str] = None  # "above_threshold", "below_threshold"

    def add_tool_execution(
        self,
        tool_name: str,
        execution_ms: float,
        success: bool,
        error_type: Optional[str] = None,
        error_message: Optional[str] = None,
        input_size_bytes: int = 0,
        output_size_bytes: int = 0,
    ) -> None:
        """Record a tool execution."""
        metric = ToolExecutionMetrics(
            tool_name=tool_name,
            execution_ms=execution_ms,
            success=success,
            error_type=error_type,
            error_message=error_message,
            input_size_bytes=input_size_bytes,
            output_size_bytes=output_size_bytes,
            started_at=datetime.now(timezone.utc),
        )
        self.tool_metrics.append(metric)
        self.tools_called += 1
        self.tool_execution_ms += execution_ms

    def add_llm_call(
        self,
        provider: str,
        model: str,
        latency_ms: float,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        reasoning_tokens: int = 0,
        success: bool = True,
        retry_count: int = 0,
        fallback_used: bool = False,
        error_type: Optional[str] = None,
    ) -> None:
        """Record an LLM call."""
        total_tokens = prompt_tokens + completion_tokens
        metric = LLMCallMetrics(
            provider=provider,
            model=model,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            reasoning_tokens=reasoning_tokens,
            success=success,
            retry_count=retry_count,
            fallback_used=fallback_used,
            error_type=error_type,
        )
        self.llm_metrics.append(metric)
        self.llm_latency_ms += latency_ms
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.total_tokens += total_tokens
        self.reasoning_tokens += reasoning_tokens
        self.retries += retry_count
        if fallback_used:
            self.fallbacks_used += 1

    def finalize(self) -> None:
        """Finalize metrics calculation after execution completes."""
        self.completed_at = datetime.now(timezone.utc)
        if self.started_at and self.completed_at:
            self.total_latency_ms = (
                self.completed_at - self.started_at
            ).total_seconds() * 1000

    def to_dict(self) -> Dict[str, Any]:
        """Convert metrics to a dictionary for export."""
        return {
            "conversation_id": self.conversation_id,
            "ecosystem_id": self.ecosystem_id,
            "agent_id": self.agent_id,
            "user_id": self.user_id,
            "execution_id": self.execution_id,
            "total_latency_ms": self.total_latency_ms,
            "prompt_build_ms": self.prompt_build_ms,
            "llm_latency_ms": self.llm_latency_ms,
            "tool_execution_ms": self.tool_execution_ms,
            "state_update_ms": self.state_update_ms,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "iterations": self.iterations,
            "tools_called": self.tools_called,
            "retries": self.retries,
            "fallbacks_used": self.fallbacks_used,
            "quality_score": self.quality_score,
            "reflection_count": self.reflection_count,
            "provider": self.provider,
            "model": self.model,
            "semantic_tool_refinement_used": self.semantic_tool_refinement_used,
            "tools_refined_count": self.tools_refined_count,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "success": self.success,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "tool_metrics": [
                {
                    "tool_name": t.tool_name,
                    "execution_ms": t.execution_ms,
                    "success": t.success,
                    "error_type": t.error_type,
                }
                for t in self.tool_metrics
            ],
            "llm_metrics": [
                {
                    "provider": l.provider,
                    "model": l.model,
                    "latency_ms": l.latency_ms,
                    "tokens": l.total_tokens,
                    "retry_count": l.retry_count,
                }
                for l in self.llm_metrics
            ],
            # Multi-agent coordination metrics
            "coordination_pattern": self.coordination_pattern,
            "agent_count": self.agent_count,
            "coordination_time_ms": self.coordination_time_ms,
            "coordination_overhead_ratio": round(self.coordination_overhead_ratio, 4),
            "error_amplification_factor": round(self.error_amplification_factor, 4),
            "coordination_efficiency_score": round(self.coordination_efficiency_score, 4),
            "capability_saturation_status": self.capability_saturation_status,
        }


class MetricsCollector:
    """
    Collects and exports agent execution metrics.

    Supports multiple export destinations:
    - Internal database (for analytics dashboard)
    - OpenTelemetry (for distributed tracing)
    - LangSmith (for LangGraph-specific observability)
    """

    def __init__(self):
        self._langsmith_enabled = os.getenv("LANGSMITH_TRACING", "false").lower() == "true"
        self._langsmith_project = os.getenv("LANGSMITH_PROJECT", "laborforge")

    def start_execution(
        self,
        conversation_id: int,
        ecosystem_id: int,
        agent_id: int,
        user_id: Optional[int] = None,
        execution_id: Optional[str] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
    ) -> AgentExecutionMetrics:
        """Start tracking a new agent execution."""
        import uuid

        metrics = AgentExecutionMetrics(
            conversation_id=conversation_id,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            user_id=user_id,
            execution_id=execution_id or str(uuid.uuid4()),
            provider=provider,
            model=model,
            started_at=datetime.now(timezone.utc),
        )
        return metrics

    async def record_metrics(
        self,
        metrics: AgentExecutionMetrics,
        db: Optional[Any] = None,
    ) -> None:
        """
        Record metrics to all configured destinations.

        Args:
            metrics: The execution metrics to record
            db: Optional database session for internal storage
        """
        metrics.finalize()

        # Log summary
        logger.info(
            f"Agent execution completed: "
            f"conversation={metrics.conversation_id}, "
            f"total_ms={metrics.total_latency_ms:.1f}, "
            f"llm_ms={metrics.llm_latency_ms:.1f}, "
            f"tools={metrics.tools_called}, "
            f"tokens={metrics.total_tokens}, "
            f"retries={metrics.retries}, "
            f"success={metrics.success}"
        )

        # Export to OpenTelemetry
        await self._export_to_otel(metrics)

        # Export to LangSmith if enabled
        if self._langsmith_enabled:
            await self._export_to_langsmith(metrics)

        # Export to internal analytics
        if db:
            await self._export_to_database(metrics, db)

    async def _export_to_otel(self, metrics: AgentExecutionMetrics) -> None:
        """Export metrics to OpenTelemetry."""
        try:
            from opentelemetry import trace

            tracer = trace.get_tracer(__name__)
            with tracer.start_as_current_span("agent.execution.metrics") as span:
                span.set_attribute("agent.conversation_id", metrics.conversation_id)
                span.set_attribute("agent.ecosystem_id", metrics.ecosystem_id)
                span.set_attribute("agent.agent_id", metrics.agent_id)
                span.set_attribute("agent.total_latency_ms", metrics.total_latency_ms)
                span.set_attribute("agent.llm_latency_ms", metrics.llm_latency_ms)
                span.set_attribute("agent.tool_execution_ms", metrics.tool_execution_ms)
                span.set_attribute("agent.prompt_tokens", metrics.prompt_tokens)
                span.set_attribute("agent.completion_tokens", metrics.completion_tokens)
                span.set_attribute("agent.reasoning_tokens", metrics.reasoning_tokens)
                span.set_attribute("agent.tools_called", metrics.tools_called)
                span.set_attribute("agent.iterations", metrics.iterations)
                span.set_attribute("agent.retries", metrics.retries)
                span.set_attribute("agent.success", metrics.success)
                if metrics.provider:
                    span.set_attribute("agent.provider", metrics.provider)
                if metrics.model:
                    span.set_attribute("agent.model", metrics.model)
                # Multi-agent coordination metrics
                if metrics.coordination_pattern:
                    span.set_attribute("agent.coordination_pattern", metrics.coordination_pattern)
                span.set_attribute("agent.agent_count", metrics.agent_count)
                span.set_attribute("agent.coordination_time_ms", metrics.coordination_time_ms)
                span.set_attribute("agent.coordination_overhead_ratio", metrics.coordination_overhead_ratio)
                span.set_attribute("agent.error_amplification_factor", metrics.error_amplification_factor)
                span.set_attribute("agent.coordination_efficiency_score", metrics.coordination_efficiency_score)
                if metrics.capability_saturation_status:
                    span.set_attribute("agent.capability_saturation_status", metrics.capability_saturation_status)
        except Exception as e:
            logger.debug(f"Failed to export metrics to OpenTelemetry: {e}")

    async def _export_to_langsmith(self, metrics: AgentExecutionMetrics) -> None:
        """Export metrics to LangSmith."""
        try:
            from langsmith import Client

            client = Client()
            # LangSmith integration would go here
            # This is a placeholder for proper LangSmith run creation
            logger.debug(
                f"LangSmith metrics export: {metrics.execution_id} "
                f"(project={self._langsmith_project})"
            )
        except ImportError:
            logger.debug("LangSmith not installed, skipping export")
        except Exception as e:
            logger.debug(f"Failed to export metrics to LangSmith: {e}")

    async def _export_to_database(
        self,
        metrics: AgentExecutionMetrics,
        db: Any,
    ) -> None:
        """Export metrics to internal database for analytics."""
        try:
            # Store in analytics_collector for dashboard aggregation
            from modules.analytics_collector import AnalyticsCollector

            collector = AnalyticsCollector(db)
            await collector.record_event_async(
                event_type="agent_execution",
                ecosystem_id=metrics.ecosystem_id,
                user_id=metrics.user_id,
                agent_id=metrics.agent_id,
                event_data=metrics.to_dict(),
            )
        except Exception as e:
            logger.debug(f"Failed to export metrics to database: {e}")


# Global metrics collector instance
_metrics_collector: Optional[MetricsCollector] = None


def get_metrics_collector() -> MetricsCollector:
    """Get the global metrics collector instance."""
    global _metrics_collector
    if _metrics_collector is None:
        _metrics_collector = MetricsCollector()
    return _metrics_collector


class ExecutionTimer:
    """Context manager for timing execution phases."""

    def __init__(self, phase_name: str):
        self.phase_name = phase_name
        self.start_time: Optional[float] = None
        self.elapsed_ms: float = 0.0

    def __enter__(self) -> "ExecutionTimer":
        self.start_time = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self.start_time:
            self.elapsed_ms = (time.perf_counter() - self.start_time) * 1000

    async def __aenter__(self) -> "ExecutionTimer":
        return self.__enter__()

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        self.__exit__(exc_type, exc_val, exc_tb)
