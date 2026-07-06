"""
Tests for agent execution metrics and telemetry.

Tests cover:
- ToolExecutionMetrics - Tool execution tracking
- LLMCallMetrics - LLM call tracking
- AgentExecutionMetrics - Comprehensive execution metrics
- MetricsCollector - Metrics collection and export
- ExecutionTimer - Context manager for timing
"""

import pytest
import time
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch


class TestToolExecutionMetrics:
    """Tests for ToolExecutionMetrics dataclass."""

    def test_create_successful_tool_execution(self):
        """Test creating metrics for successful tool execution."""
        from modules.telemetry.agent_metrics import ToolExecutionMetrics

        metrics = ToolExecutionMetrics(
            tool_name="search_documents",
            execution_ms=150.5,
            success=True,
        )

        assert metrics.tool_name == "search_documents"
        assert metrics.execution_ms == 150.5
        assert metrics.success is True
        assert metrics.error_type is None
        assert metrics.error_message is None

    def test_create_failed_tool_execution(self):
        """Test creating metrics for failed tool execution."""
        from modules.telemetry.agent_metrics import ToolExecutionMetrics

        metrics = ToolExecutionMetrics(
            tool_name="api_call",
            execution_ms=50.0,
            success=False,
            error_type="TimeoutError",
            error_message="Request timed out",
        )

        assert metrics.tool_name == "api_call"
        assert metrics.success is False
        assert metrics.error_type == "TimeoutError"
        assert metrics.error_message == "Request timed out"

    def test_tool_metrics_with_size_info(self):
        """Test tool metrics with input/output size tracking."""
        from modules.telemetry.agent_metrics import ToolExecutionMetrics

        metrics = ToolExecutionMetrics(
            tool_name="process_document",
            execution_ms=500.0,
            success=True,
            input_size_bytes=10240,
            output_size_bytes=2048,
        )

        assert metrics.input_size_bytes == 10240
        assert metrics.output_size_bytes == 2048


class TestLLMCallMetrics:
    """Tests for LLMCallMetrics dataclass."""

    def test_create_successful_llm_call(self):
        """Test creating metrics for successful LLM call."""
        from modules.telemetry.agent_metrics import LLMCallMetrics

        metrics = LLMCallMetrics(
            provider="anthropic",
            model="claude-3-sonnet",
            latency_ms=1500.0,
            prompt_tokens=500,
            completion_tokens=200,
            total_tokens=700,  # total_tokens must be explicitly set
        )

        assert metrics.provider == "anthropic"
        assert metrics.model == "claude-3-sonnet"
        assert metrics.latency_ms == 1500.0
        assert metrics.prompt_tokens == 500
        assert metrics.completion_tokens == 200
        assert metrics.total_tokens == 700
        assert metrics.success is True

    def test_create_llm_call_with_retry(self):
        """Test creating metrics for LLM call with retry."""
        from modules.telemetry.agent_metrics import LLMCallMetrics

        metrics = LLMCallMetrics(
            provider="openai",
            model="gpt-4",
            latency_ms=3000.0,
            prompt_tokens=1000,
            completion_tokens=500,
            retry_count=2,
            fallback_used=True,
        )

        assert metrics.retry_count == 2
        assert metrics.fallback_used is True

    def test_create_llm_call_with_reasoning_tokens(self):
        """Test creating metrics for LLM call with reasoning tokens (o1, o3, DeepSeek R1)."""
        from modules.telemetry.agent_metrics import LLMCallMetrics

        metrics = LLMCallMetrics(
            provider="openai",
            model="o1",
            latency_ms=5000.0,
            prompt_tokens=1000,
            completion_tokens=2000,
            total_tokens=3000,
            reasoning_tokens=1500,  # 75% of completion was reasoning
        )

        assert metrics.provider == "openai"
        assert metrics.model == "o1"
        assert metrics.reasoning_tokens == 1500
        assert metrics.completion_tokens == 2000
        # Reasoning tokens are part of completion tokens


class TestAgentExecutionMetrics:
    """Tests for AgentExecutionMetrics dataclass."""

    def test_create_execution_metrics(self):
        """Test creating agent execution metrics."""
        from modules.telemetry.agent_metrics import AgentExecutionMetrics

        metrics = AgentExecutionMetrics(
            conversation_id=1,
            ecosystem_id=1,
            agent_id=10,
            user_id=42,
        )

        assert metrics.conversation_id == 1
        assert metrics.ecosystem_id == 1
        assert metrics.agent_id == 10
        assert metrics.user_id == 42
        assert metrics.total_latency_ms == 0.0
        assert metrics.tools_called == 0
        assert metrics.tool_metrics == []
        assert metrics.llm_metrics == []
        assert metrics.success is True

    def test_add_tool_execution(self):
        """Test adding tool execution to metrics."""
        from modules.telemetry.agent_metrics import AgentExecutionMetrics

        metrics = AgentExecutionMetrics(
            conversation_id=1,
            ecosystem_id=1,
            agent_id=10,
        )

        metrics.add_tool_execution(
            tool_name="search",
            execution_ms=100.0,
            success=True,
        )

        assert metrics.tools_called == 1
        assert metrics.tool_execution_ms == 100.0
        assert len(metrics.tool_metrics) == 1
        assert metrics.tool_metrics[0].tool_name == "search"

    def test_add_multiple_tool_executions(self):
        """Test adding multiple tool executions."""
        from modules.telemetry.agent_metrics import AgentExecutionMetrics

        metrics = AgentExecutionMetrics(
            conversation_id=1,
            ecosystem_id=1,
            agent_id=10,
        )

        metrics.add_tool_execution("tool1", 50.0, True)
        metrics.add_tool_execution("tool2", 75.0, True)
        metrics.add_tool_execution("tool3", 100.0, False, "Error", "Failed")

        assert metrics.tools_called == 3
        assert metrics.tool_execution_ms == 225.0

    def test_add_llm_call(self):
        """Test adding LLM call to metrics."""
        from modules.telemetry.agent_metrics import AgentExecutionMetrics

        metrics = AgentExecutionMetrics(
            conversation_id=1,
            ecosystem_id=1,
            agent_id=10,
        )

        metrics.add_llm_call(
            provider="anthropic",
            model="claude-3-sonnet",
            latency_ms=1000.0,
            prompt_tokens=500,
            completion_tokens=200,
        )

        assert len(metrics.llm_metrics) == 1
        assert metrics.llm_latency_ms == 1000.0
        assert metrics.prompt_tokens == 500
        assert metrics.completion_tokens == 200
        assert metrics.total_tokens == 700

    def test_add_llm_call_with_fallback(self):
        """Test adding LLM call with fallback usage."""
        from modules.telemetry.agent_metrics import AgentExecutionMetrics

        metrics = AgentExecutionMetrics(
            conversation_id=1,
            ecosystem_id=1,
            agent_id=10,
        )

        metrics.add_llm_call(
            provider="anthropic",
            model="claude-3-sonnet",
            latency_ms=2000.0,
            prompt_tokens=100,
            completion_tokens=50,
            retry_count=2,
            fallback_used=True,
        )

        assert metrics.retries == 2
        assert metrics.fallbacks_used == 1

    def test_add_llm_call_with_reasoning_tokens(self):
        """Test adding LLM call with reasoning tokens for reasoning models."""
        from modules.telemetry.agent_metrics import AgentExecutionMetrics

        metrics = AgentExecutionMetrics(
            conversation_id=1,
            ecosystem_id=1,
            agent_id=10,
        )

        # Add a reasoning model call (e.g., o1, o3, DeepSeek R1)
        metrics.add_llm_call(
            provider="openai",
            model="o1",
            latency_ms=5000.0,
            prompt_tokens=1000,
            completion_tokens=2000,
            reasoning_tokens=1500,
        )

        assert len(metrics.llm_metrics) == 1
        assert metrics.llm_metrics[0].reasoning_tokens == 1500
        assert metrics.reasoning_tokens == 1500
        assert metrics.completion_tokens == 2000
        assert metrics.total_tokens == 3000

    def test_add_multiple_llm_calls_with_reasoning_tokens(self):
        """Test that reasoning tokens accumulate correctly across multiple calls."""
        from modules.telemetry.agent_metrics import AgentExecutionMetrics

        metrics = AgentExecutionMetrics(
            conversation_id=1,
            ecosystem_id=1,
            agent_id=10,
        )

        # First reasoning model call
        metrics.add_llm_call(
            provider="openai",
            model="o1",
            latency_ms=3000.0,
            prompt_tokens=500,
            completion_tokens=1000,
            reasoning_tokens=800,
        )

        # Second reasoning model call (different model)
        metrics.add_llm_call(
            provider="deepseek",
            model="deepseek-r1",
            latency_ms=2000.0,
            prompt_tokens=300,
            completion_tokens=600,
            reasoning_tokens=500,
        )

        # Reasoning tokens should accumulate
        assert metrics.reasoning_tokens == 1300  # 800 + 500
        assert metrics.completion_tokens == 1600  # 1000 + 600
        assert len(metrics.llm_metrics) == 2

    def test_finalize_metrics(self):
        """Test finalizing metrics calculates total latency."""
        from modules.telemetry.agent_metrics import AgentExecutionMetrics

        metrics = AgentExecutionMetrics(
            conversation_id=1,
            ecosystem_id=1,
            agent_id=10,
            started_at=datetime.now(timezone.utc),
        )

        # Simulate some elapsed time
        time.sleep(0.01)  # 10ms

        metrics.finalize()

        assert metrics.completed_at is not None
        assert metrics.total_latency_ms >= 10.0  # At least 10ms elapsed

    def test_to_dict(self):
        """Test converting metrics to dictionary."""
        from modules.telemetry.agent_metrics import AgentExecutionMetrics

        metrics = AgentExecutionMetrics(
            conversation_id=1,
            ecosystem_id=1,
            agent_id=10,
            user_id=42,
            provider="anthropic",
            model="claude-3-sonnet",
        )
        metrics.add_tool_execution("search", 100.0, True)
        metrics.add_llm_call("anthropic", "claude-3-sonnet", 1000.0, 500, 200)

        result = metrics.to_dict()

        assert result["conversation_id"] == 1
        assert result["ecosystem_id"] == 1
        assert result["agent_id"] == 10
        assert result["user_id"] == 42
        assert result["provider"] == "anthropic"
        assert result["model"] == "claude-3-sonnet"
        assert result["tools_called"] == 1
        assert len(result["tool_metrics"]) == 1
        assert len(result["llm_metrics"]) == 1

    def test_to_dict_includes_reasoning_tokens(self):
        """Test that to_dict includes reasoning_tokens field."""
        from modules.telemetry.agent_metrics import AgentExecutionMetrics

        metrics = AgentExecutionMetrics(
            conversation_id=1,
            ecosystem_id=1,
            agent_id=10,
            provider="openai",
            model="o1",
        )
        metrics.add_llm_call(
            provider="openai",
            model="o1",
            latency_ms=5000.0,
            prompt_tokens=1000,
            completion_tokens=2000,
            reasoning_tokens=1500,
        )

        result = metrics.to_dict()

        assert "reasoning_tokens" in result
        assert result["reasoning_tokens"] == 1500
        assert result["prompt_tokens"] == 1000
        assert result["completion_tokens"] == 2000
        assert result["total_tokens"] == 3000


class TestExecutionTimer:
    """Tests for ExecutionTimer context manager."""

    def test_timer_measures_elapsed_time(self):
        """Test that timer measures elapsed time correctly."""
        from modules.telemetry.agent_metrics import ExecutionTimer

        with ExecutionTimer("test_phase") as timer:
            time.sleep(0.01)  # 10ms

        assert timer.phase_name == "test_phase"
        assert timer.elapsed_ms >= 10.0

    def test_timer_works_with_zero_time(self):
        """Test timer works even with no wait."""
        from modules.telemetry.agent_metrics import ExecutionTimer

        with ExecutionTimer("instant") as timer:
            pass

        assert timer.elapsed_ms >= 0.0

    @pytest.mark.asyncio
    async def test_async_timer(self):
        """Test timer works as async context manager."""
        from modules.telemetry.agent_metrics import ExecutionTimer
        import asyncio

        async with ExecutionTimer("async_phase") as timer:
            await asyncio.sleep(0.01)

        assert timer.elapsed_ms >= 10.0


class TestMetricsCollector:
    """Tests for MetricsCollector class."""

    def test_start_execution(self):
        """Test starting execution tracking."""
        from modules.telemetry.agent_metrics import MetricsCollector

        collector = MetricsCollector()

        metrics = collector.start_execution(
            conversation_id=1,
            ecosystem_id=1,
            agent_id=10,
            user_id=42,
            provider="anthropic",
            model="claude-3-sonnet",
        )

        assert metrics.conversation_id == 1
        assert metrics.ecosystem_id == 1
        assert metrics.agent_id == 10
        assert metrics.user_id == 42
        assert metrics.provider == "anthropic"
        assert metrics.model == "claude-3-sonnet"
        assert metrics.started_at is not None
        assert metrics.execution_id is not None

    def test_get_metrics_collector_singleton(self):
        """Test that get_metrics_collector returns singleton."""
        from modules.telemetry.agent_metrics import get_metrics_collector

        collector1 = get_metrics_collector()
        collector2 = get_metrics_collector()

        assert collector1 is collector2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
