"""
Tests for ProviderRetryPolicy.execute_async method.

Tests cover:
- execute_async() - Async retry execution without fallback chain
- Retry behavior with exponential backoff
- Success and failure scenarios
"""

import pytest
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch


@pytest.mark.unit
class TestProviderRetryPolicyExecuteAsync:
    """Tests for ProviderRetryPolicy.execute_async() method."""

    def test_execute_async_method_exists(self):
        """Test that execute_async method exists on ProviderRetryPolicy."""
        from modules.providers.retry import ProviderRetryPolicy

        policy = ProviderRetryPolicy()

        assert hasattr(policy, "execute_async")
        assert callable(getattr(policy, "execute_async"))

    def test_execute_async_signature(self):
        """Test that execute_async has correct signature."""
        import inspect
        from modules.providers.retry import ProviderRetryPolicy

        sig = inspect.signature(ProviderRetryPolicy.execute_async)
        params = list(sig.parameters.keys())

        # Expected parameters: self, func, provider, model, ecosystem_id
        assert "self" in params
        assert "func" in params
        assert "provider" in params
        assert "model" in params

    @pytest.mark.asyncio
    async def test_execute_async_success_first_try(self):
        """Test execute_async succeeds on first try."""
        from modules.providers.retry import ProviderRetryPolicy

        policy = ProviderRetryPolicy(
            max_retries=3,
            base_delay_s=0.01,  # Very short for testing
        )

        async def successful_func():
            return "success result"

        result = await policy.execute_async(
            func=successful_func,
            provider="test_provider",
            model="test_model",
        )

        assert result.success is True
        assert result.result == "success result"
        assert len(result.attempts) == 1
        assert result.attempts[0].attempt == 0

    @pytest.mark.asyncio
    async def test_execute_async_retries_on_failure(self):
        """Test execute_async retries on transient failure."""
        from modules.providers.retry import ProviderRetryPolicy
        from modules.providers.llm_errors import LLMTransientError

        policy = ProviderRetryPolicy(
            max_retries=3,
            base_delay_s=0.001,  # Very short for testing
        )

        call_count = 0

        async def fail_then_succeed():
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                # Use LLMTransientError which is retryable
                raise LLMTransientError("Transient error", provider="test")
            return "success after retry"

        result = await policy.execute_async(
            func=fail_then_succeed,
            provider="test_provider",
            model="test_model",
        )

        assert result.success is True
        assert result.result == "success after retry"
        assert call_count == 2  # Failed once, then succeeded

    @pytest.mark.asyncio
    async def test_execute_async_exhausts_retries(self):
        """Test execute_async raises AllProvidersFailedError after exhausting retries."""
        from modules.providers.retry import ProviderRetryPolicy, AllProvidersFailedError
        from modules.providers.llm_errors import LLMTransientError

        policy = ProviderRetryPolicy(
            max_retries=2,
            base_delay_s=0.001,
        )

        async def always_fails():
            # Use LLMTransientError which is retryable
            raise LLMTransientError("Persistent failure", provider="test")

        with pytest.raises(AllProvidersFailedError) as exc_info:
            await policy.execute_async(
                func=always_fails,
                provider="test_provider",
                model="test_model",
            )

        # Should have attempted max_retries times (max_retries is the ceiling)
        # The implementation uses retry_count < max_for_error where max_for_error defaults to max_retries
        assert len(exc_info.value.attempts) >= 2  # At least initial + 1 retry
        assert exc_info.value.last_error is not None

    @pytest.mark.asyncio
    async def test_execute_async_tracks_latency(self):
        """Test execute_async tracks total latency."""
        from modules.providers.retry import ProviderRetryPolicy

        policy = ProviderRetryPolicy(max_retries=1, base_delay_s=0.001)

        async def slow_func():
            await asyncio.sleep(0.01)  # 10ms
            return "done"

        result = await policy.execute_async(
            func=slow_func,
            provider="test_provider",
            model="test_model",
        )

        assert result.success is True
        assert result.total_latency_ms >= 10.0  # At least 10ms elapsed

    @pytest.mark.asyncio
    async def test_execute_async_records_provider_model(self):
        """Test execute_async records provider and model in result."""
        from modules.providers.retry import ProviderRetryPolicy

        policy = ProviderRetryPolicy()

        async def simple_func():
            return "result"

        result = await policy.execute_async(
            func=simple_func,
            provider="anthropic",
            model="claude-3-sonnet",
        )

        assert result.provider == "anthropic"
        assert result.model == "claude-3-sonnet"

    @pytest.mark.asyncio
    async def test_execute_async_handles_sync_callable(self):
        """Test execute_async handles regular (sync) callables."""
        from modules.providers.retry import ProviderRetryPolicy

        policy = ProviderRetryPolicy()

        def sync_func():
            return "sync result"

        result = await policy.execute_async(
            func=sync_func,
            provider="test",
            model="test",
        )

        assert result.success is True
        assert result.result == "sync result"


@pytest.mark.unit
class TestExecutionResult:
    """Tests for ExecutionResult returned by execute_async."""

    def test_execution_result_structure(self):
        """Test that ExecutionResult has expected fields."""
        from modules.providers.retry import ExecutionResult, RetryAttempt

        result = ExecutionResult(
            success=True,
            result="test",
            candidate_index=0,
            provider="test",
            model="test",
            attempts=[
                RetryAttempt(
                    candidate_index=0,
                    provider="test",
                    model="test",
                    attempt=0,
                    success=True,
                    latency_ms=100.0,
                )
            ],
            total_latency_ms=100.0,
        )

        assert result.success is True
        assert result.result == "test"
        assert result.provider == "test"
        assert result.model == "test"
        assert len(result.attempts) == 1
        assert result.total_latency_ms == 100.0


@pytest.mark.unit
class TestProviderRetryClassification:
    def test_budget_errors_win_over_generic_quota_keyword(self):
        from modules.providers.retry import ProviderRetryPolicy

        policy = ProviderRetryPolicy()

        error_type, retry_after_s, is_provider_error = policy._classify_error(  # pylint: disable=protected-access
            Exception("402 payment required - insufficient credits despite quota messaging")
        )

        assert error_type == "budget"
        assert retry_after_s is None
        assert is_provider_error is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
