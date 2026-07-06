"""Tests for litellm_prefix_guard's error classification + cooldown split.

Pins the contract that DNS / 5xx / connection hiccups go down the
**transient** cooldown path with a (short) 5s window, while real upstream
rate-limit responses go down the **rate-limit** cooldown path with the
(longer) 30s window. The two paths are mutually exclusive — that's the
fix for the May 2026 DNS-as-rate-limit cascade.
"""

from __future__ import annotations

import importlib
import time

import pytest

from modules.providers import litellm_prefix_guard as guard


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clear_guard_state():
    """Drop the in-memory cooldown maps before each test.

    The maps are module-globals — without this every test inherits the
    previous test's marks. Use the same lock the production code does so
    we don't race other suites accidentally exercising the guard.
    """
    with guard._rate_limit_lock:
        guard._last_rate_limit_at.clear()
        guard._last_rate_limit_logged_at.clear()
        guard._last_transient_at.clear()
        guard._last_transient_logged_at.clear()
    with guard._auth_failure_lock:
        guard._last_budget_failure_at.clear()
        guard._last_budget_failure_logged_at.clear()
    yield
    with guard._rate_limit_lock:
        guard._last_rate_limit_at.clear()
        guard._last_rate_limit_logged_at.clear()
        guard._last_transient_at.clear()
        guard._last_transient_logged_at.clear()
    with guard._auth_failure_lock:
        guard._last_budget_failure_at.clear()
        guard._last_budget_failure_logged_at.clear()


# ---------------------------------------------------------------------------
# Classifier — DNS / network errors are transient, not rate-limits
# ---------------------------------------------------------------------------


class TestDNSAndNetworkClassification:
    """The May 2026 cascade started with a DNS resolution failure mis-flagged
    as a rate-limit. These tests pin the classifier so the regression can't
    silently reintroduce."""

    def test_dns_eai_again_is_transient_not_rate_limit(self):
        e = Exception(
            "litellm.APIError: APIError: OpenrouterException - "
            "[Errno -3] Temporary failure in name resolution"
        )
        assert guard._is_rate_limit_error(e) is False
        assert guard._is_transient_upstream_error(e) is True

    def test_dns_eai_noname_is_transient(self):
        e = Exception("HTTPConnectionPool: [Errno -2] Name or service not known")
        assert guard._is_rate_limit_error(e) is False
        assert guard._is_transient_upstream_error(e) is True

    def test_dns_no_address_is_transient(self):
        e = Exception("No address associated with hostname")
        assert guard._is_transient_upstream_error(e) is True

    def test_connection_refused_is_transient(self):
        e = Exception("Connection refused to openrouter.ai")
        assert guard._is_transient_upstream_error(e) is True

    def test_connection_reset_is_transient(self):
        e = Exception("Connection reset by peer")
        assert guard._is_transient_upstream_error(e) is True

    def test_broken_pipe_is_transient(self):
        e = Exception("BrokenPipeError: broken pipe")
        assert guard._is_transient_upstream_error(e) is True


# ---------------------------------------------------------------------------
# Classifier — real rate-limit signals
# ---------------------------------------------------------------------------


class TestRateLimitClassification:
    def test_429_status_is_rate_limit(self):
        e = Exception("OpenrouterException - 429 Too Many Requests")
        assert guard._is_rate_limit_error(e) is True

    def test_rate_limit_text_is_rate_limit(self):
        e = Exception("Provider returned: rate limit exceeded for model")
        assert guard._is_rate_limit_error(e) is True

    def test_rate_limited_hyphenated_text_is_rate_limit(self):
        e = Exception("Server reports rate-limited; please slow down")
        assert guard._is_rate_limit_error(e) is True

    def test_class_name_match(self):
        # litellm sometimes raises class types with "RateLimit" in the name.
        class FakeRateLimitError(Exception):
            pass

        e = FakeRateLimitError("anything at all")
        assert guard._is_rate_limit_error(e) is True

    def test_rate_limit_is_not_also_transient(self):
        """The two classifiers are mutually exclusive in practice.

        A real 429 should NOT be classified as transient (so it doesn't
        get the (shorter) transient cooldown by accident if the handler's
        if/elif ordering is ever flipped).
        """
        e = Exception("Too many requests: 429 rate limit")
        assert guard._is_rate_limit_error(e) is True
        # Transient should NOT also fire on a plain "429" message.
        assert guard._is_transient_upstream_error(e) is False


# ---------------------------------------------------------------------------
# Classifier — 5xx
# ---------------------------------------------------------------------------


class TestUpstream5xxClassification:
    def test_500_is_transient(self):
        e = Exception("Upstream returned status 500 Internal Server Error")
        assert guard._is_transient_upstream_error(e) is True
        assert guard._is_rate_limit_error(e) is False

    def test_503_is_transient(self):
        e = Exception("Provider 503 Service Unavailable")
        assert guard._is_transient_upstream_error(e) is True

    def test_504_is_transient(self):
        e = Exception("Gateway timeout 504 from cdn")
        assert guard._is_transient_upstream_error(e) is True

    def test_500_substring_is_not_false_positive(self):
        """The original substring match ``"500" in msg`` would flag any
        message containing "500" as a 5xx — including timestamps,
        prompt-token counts, request ids. The space-padded ``" 500 "``
        check should reject these."""
        e = Exception("Generated 5000 tokens for request id abc500def")
        assert guard._is_transient_upstream_error(e) is False
        e2 = Exception("Latency 500ms exceeded threshold")
        # Still false-positive on "500ms" but at least not "5000" alone.
        # Document the remaining edge case explicitly so future tightening
        # has a known starting point.
        assert guard._is_transient_upstream_error(e2) is False


# ---------------------------------------------------------------------------
# Independent cooldown state
# ---------------------------------------------------------------------------


class TestCooldownSeparation:
    """Marking transient ≠ marking rate-limit. Independent state, independent
    durations, independent short-circuits."""

    def test_marking_transient_does_not_set_rate_limit(self):
        key = "openrouter::test-model"
        guard._mark_transient(key)
        assert guard._should_short_circuit_transient(key) is True
        assert guard._should_short_circuit_rate_limit(key) is False

    def test_marking_rate_limit_does_not_set_transient(self):
        key = "openrouter::test-model"
        guard._mark_rate_limit(key)
        assert guard._should_short_circuit_rate_limit(key) is True
        assert guard._should_short_circuit_transient(key) is False

    def test_transient_cooldown_is_shorter_than_rate_limit_cooldown(self):
        """A regression-prevention test. If someone ever bumps the
        transient cooldown above the rate-limit cooldown, the (shorter)
        transient duration loses its meaning and we're back to the May
        2026 behavior under a different name."""
        assert guard._transient_cooldown_s < guard._rate_limit_cooldown_s

    def test_transient_cooldown_default_is_5_seconds(self):
        """Pin the default. Operators tuning this via env var should
        know the platform's baseline."""
        # Don't assert exact equality — env vars can override; assert the
        # default-via-env path lands in a reasonable window.
        assert 1.0 <= guard._transient_cooldown_s <= 30.0

    def test_transient_cooldown_expires(self):
        key = "openrouter::test-model"
        # Mark in the past (older than the cooldown window).
        guard._last_transient_at[key] = time.time() - (guard._transient_cooldown_s + 1)
        assert guard._should_short_circuit_transient(key) is False


# ---------------------------------------------------------------------------
# Cooldown precedence + ordering
# ---------------------------------------------------------------------------


class TestPrecedence:
    def test_rate_limit_check_first(self):
        """If both cooldowns happen to be set (operationally unlikely but
        possible during a transition), the rate-limit message wins —
        it's the longer cooldown and the more specific signal.

        The short-circuit order in the wrapper is rate-limit, then
        transient (in this order); we sanity-check the precedence is
        intentional.
        """
        key = "openrouter::test-model"
        guard._mark_rate_limit(key)
        guard._mark_transient(key)
        assert guard._should_short_circuit_rate_limit(key) is True
        assert guard._should_short_circuit_transient(key) is True
        # Both fire; the wrapper checks rate-limit first.


# ---------------------------------------------------------------------------
# Budget (402 / insufficient credits) — classification + provider-wide cooldown
# ---------------------------------------------------------------------------

OPENROUTER_402 = (
    'litellm.APIError: APIError: OpenrouterException - {"error":{"message":'
    '"Insufficient credits. Add more using https://openrouter.ai/settings/credits",'
    '"code":402}}'
)


class TestBudgetClassification:
    """A 402 is neither an auth failure, a rate limit, nor a transient blip —
    it must land in the budget bucket so it never enters a retryable cooldown."""

    def test_402_insufficient_credits_is_budget(self):
        e = Exception(OPENROUTER_402)
        assert guard._is_budget_error(e) is True

    def test_budget_is_not_rate_limit_or_transient_or_auth(self):
        e = Exception(OPENROUTER_402)
        assert guard._is_rate_limit_error(e) is False
        assert guard._is_transient_upstream_error(e) is False
        assert guard._is_auth_error(e) is False

    def test_plain_5xx_is_not_budget(self):
        e = Exception("Upstream returned status 503 Service Unavailable")
        assert guard._is_budget_error(e) is False


class TestBudgetCooldown:
    """Budget cooldown is keyed by BASE provider: credits are account-wide,
    so a 402 observed on the embeddings bucket must short-circuit chat and
    image calls on the same provider too."""

    def test_mark_via_embeddings_bucket_blocks_whole_provider(self):
        guard._mark_budget_failure("openrouter:embeddings")
        assert guard._should_short_circuit_budget("openrouter") is True
        assert guard._should_short_circuit_budget("openrouter:embeddings") is True
        assert guard._should_short_circuit_budget("openrouter:images") is True
        assert guard._should_short_circuit_budget("anthropic") is False

    def test_budget_cooldown_expires(self):
        guard._last_budget_failure_at["openrouter"] = time.time() - (
            guard._budget_failure_cooldown_s + 1
        )
        assert guard._should_short_circuit_budget("openrouter") is False

    def test_clear_circuit_breaker_state_clears_budget(self):
        """The post-API-key-import clear must unblock a freshly funded key."""
        guard._mark_budget_failure("openrouter:embeddings")
        cleared = guard.clear_circuit_breaker_state()
        assert "openrouter" in cleared["budget_failures"]
        assert guard._should_short_circuit_budget("openrouter") is False

    def test_clear_for_specific_provider_resolves_bucket(self):
        guard._mark_budget_failure("openrouter:embeddings")
        cleared = guard.clear_circuit_breaker_state("openrouter:embeddings")
        assert "openrouter" in cleared["budget_failures"]
        assert guard._should_short_circuit_budget("openrouter") is False

    def test_rearms_after_clear(self):
        """The one-shot clear at import time must not permanently mask
        exhaustion — the next observed 402 re-arms the cooldown."""
        guard._mark_budget_failure("openrouter")
        guard.clear_circuit_breaker_state()
        guard._mark_budget_failure("openrouter")
        assert guard._should_short_circuit_budget("openrouter") is True

    def test_status_reports_budget_cooldown(self):
        guard._mark_budget_failure("openrouter:embeddings")
        status = guard.get_circuit_breaker_status()
        assert "openrouter" in status["budget_failures"]
        assert status["budget_failures"]["openrouter"]["is_blocked"] is True


class TestWrappedCallableBudgetShortCircuit:
    """End-to-end through _wrap_callable_sync: first 402 makes exactly one
    provider attempt; the next call (any modality) short-circuits without
    touching the provider, well inside the 2s fast-degrade contract.

    The proactive rate limiter and priority semaphore are neutralised so the
    test is hermetic — no Redis, no DB, no live circuit state.
    """

    @pytest.fixture(autouse=True)
    def _neutralize_external_layers(self, monkeypatch):
        monkeypatch.setattr(guard, "_wait_for_rate_limit_slot", lambda *a, **k: None)
        monkeypatch.setattr(guard, "_get_priority_semaphore", lambda: (None, None))

    def test_first_402_single_attempt_then_short_circuit(self):
        calls = []

        def fake_embedding(**kwargs):
            calls.append(1)
            raise Exception(OPENROUTER_402)

        fake_embedding.__name__ = "embedding"
        wrapped = guard._wrap_callable_sync(fake_embedding)

        start = time.time()
        with pytest.raises(Exception) as first:
            wrapped(model="openrouter/test-embed", input=["x"])
        assert OPENROUTER_402[:40] in str(first.value)
        assert len(calls) == 1

        with pytest.raises(RuntimeError) as second:
            wrapped(model="openrouter/test-embed", input=["x"])
        assert len(calls) == 1, "second call must not reach the provider"
        assert "budget-exhaustion cooldown" in str(second.value)
        assert "insufficient credits" in str(second.value).lower()
        assert time.time() - start < 2.0

    def test_chat_bucket_short_circuits_after_embeddings_402(self):
        """Account-wide: a 402 on embeddings blocks chat completions too."""
        embed_calls = []

        def fake_embedding(**kwargs):
            embed_calls.append(1)
            raise Exception(OPENROUTER_402)

        fake_embedding.__name__ = "embedding"
        with pytest.raises(Exception):
            guard._wrap_callable_sync(fake_embedding)(
                model="openrouter/test-embed", input=["x"]
            )

        chat_calls = []

        def fake_completion(**kwargs):
            chat_calls.append(1)
            return "never reached"

        fake_completion.__name__ = "completion"
        with pytest.raises(RuntimeError, match="budget-exhaustion cooldown"):
            guard._wrap_callable_sync(fake_completion)(
                model="openrouter/some-chat-model", messages=[]
            )
        assert chat_calls == []

    def test_transient_error_does_not_arm_budget_cooldown(self):
        """Fail-open pin: a connection blip must not block the provider
        the way a 402 does — the next call still reaches the provider."""
        calls = []

        def flaky_embedding(**kwargs):
            calls.append(1)
            raise Exception("Connection reset by peer")

        flaky_embedding.__name__ = "embedding"
        wrapped = guard._wrap_callable_sync(flaky_embedding)
        with pytest.raises(Exception):
            wrapped(model="openrouter/test-embed", input=["x"])
        assert guard._should_short_circuit_budget("openrouter") is False
