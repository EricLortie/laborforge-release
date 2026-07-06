"""Budget (402 / insufficient-credits) errors must never enter a retry ladder.

Provider-side credit exhaustion is account-level state: every retry against
the same provider is a guaranteed failure that only adds backoff latency in
front of the caller's degraded path. The June 2026 zero-credit launch
contract is ONE fast attempt, then degrade loudly. Transient errors keep
their retry ladder (fail-open).
"""

from __future__ import annotations

import time

import pytest

from modules.providers.llm_errors import LLMBudgetError, LLMTransientError
from modules.providers.retry import (
    AllProvidersFailedError,
    ProviderRetryPolicy,
    RetryConfig,
)

OPENROUTER_402 = (
    'litellm.APIError: APIError: OpenrouterException - {"error":{"message":'
    '"Insufficient credits. Add more using https://openrouter.ai/settings/credits",'
    '"code":402}}'
)


class _Candidate:
    def __init__(self, provider: str = "openrouter", model: str = "test-embed"):
        self.provider = provider
        self.model = model


class TestBudgetClassification:
    def test_llm_budget_error_is_not_retryable(self):
        policy = ProviderRetryPolicy()
        error_type, _retry_after, should_retry = policy._classify_error(
            LLMBudgetError(
                message=f"LLM embeddings budget exhausted: {OPENROUTER_402}",
                provider="openrouter",
                model="test-embed",
            )
        )
        assert error_type == "budget"
        assert should_retry is False

    def test_unwrapped_402_message_is_not_retryable(self):
        """Raw litellm errors that bypass the LLMBudgetError wrapper carry
        the budget signal only in the message — same classification."""
        policy = ProviderRetryPolicy()
        error_type, _retry_after, should_retry = policy._classify_error(
            Exception(OPENROUTER_402)
        )
        assert error_type == "budget"
        assert should_retry is False

    def test_spend_limit_message_is_not_retryable(self):
        policy = ProviderRetryPolicy()
        error_type, _retry_after, should_retry = policy._classify_error(
            Exception("Request rejected: spend limit reached for this key")
        )
        assert error_type == "budget"
        assert should_retry is False


def _hermetic_policy(monkeypatch, **config_kwargs) -> ProviderRetryPolicy:
    """Policy with health-metric recording neutralised: record_provider_call
    runs the real ProviderHealthService (DB writes + live balance probe),
    which is not what these tests measure."""
    policy = ProviderRetryPolicy(
        config=RetryConfig(max_retries=3, base_delay_s=0.01, **config_kwargs)
    )
    monkeypatch.setattr(policy, "_record_health_metric", lambda *a, **k: None)
    return policy


class TestSingleFastAttempt:
    def test_budget_failure_makes_exactly_one_attempt_per_candidate(self, monkeypatch):
        calls = []

        def fail(provider, model):
            calls.append((provider, model))
            raise LLMBudgetError(
                message=OPENROUTER_402, provider=provider, model=model
            )

        policy = _hermetic_policy(monkeypatch)
        start = time.time()
        with pytest.raises(AllProvidersFailedError):
            policy.execute_with_fallback_sync(func=fail, candidates=[_Candidate()])
        elapsed = time.time() - start

        # ONE attempt — no retry ladder — and fast enough that the caller's
        # degraded path (stored_without_embedding / SearchDiagnostics) is
        # reached well inside any tool-call timeout.
        assert calls == [("openrouter", "test-embed")]
        assert elapsed < 2.0

    def test_budget_failure_still_moves_to_next_candidate(self, monkeypatch):
        """No same-provider retry, but the fallback chain still advances —
        a different provider may have credits."""
        calls = []

        def fail_then_succeed(provider, model):
            calls.append(provider)
            if provider == "openrouter":
                raise LLMBudgetError(
                    message=OPENROUTER_402, provider=provider, model=model
                )
            return "vector"

        policy = _hermetic_policy(monkeypatch)
        result = policy.execute_with_fallback_sync(
            func=fail_then_succeed,
            candidates=[_Candidate("openrouter"), _Candidate("openai", "fallback")],
        )
        assert result.success is True
        assert calls == ["openrouter", "openai"]

    def test_transient_failure_still_retries(self, monkeypatch):
        """Fail-open pin: transient errors keep their retry ladder."""
        calls = []

        def flaky(provider, model):
            calls.append(1)
            if len(calls) < 2:
                raise LLMTransientError(
                    message="connection reset by peer", provider=provider, model=model
                )
            return "ok"

        policy = _hermetic_policy(monkeypatch)
        result = policy.execute_with_fallback_sync(
            func=flaky, candidates=[_Candidate()]
        )
        assert result.success is True
        assert len(calls) == 2
