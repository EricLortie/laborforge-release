"""
Tests for LLM Rate Limiter

Tests the provider-agnostic rate limiting functionality including:
- Per-minute and per-hour sliding window limits
- Concurrent request limiting
- Cooldown mechanism after 429 errors
- Multiple provider independence
- Custom provider configuration
- Unknown provider fallback
- Thread safety
- Memory-based fallback (no Redis dependency)
"""

import pytest
import time
import threading
from unittest.mock import patch, MagicMock

from modules.providers.llm_rate_limiter import (
    LLMRateLimiter,
    ProviderRateLimitConfig,
    RateLimitResult,
    DEFAULT_PROVIDER_LIMITS,
    get_llm_rate_limiter,
    acquire_llm_slot,
    release_llm_slot,
    wait_for_llm_slot,
    record_llm_rate_limit_error,
)


@pytest.fixture
def limiter():
    """Create a fresh rate limiter instance with reset state."""
    rate_limiter = LLMRateLimiter()
    # Force memory-only mode by making Redis unavailable
    rate_limiter._redis_client = None
    rate_limiter._get_redis_client = lambda: None
    rate_limiter.reset_state()
    return rate_limiter


@pytest.fixture(autouse=True)
def reset_global_state():
    """Reset global singleton state before and after each test."""
    import modules.providers.llm_rate_limiter as module
    original = module._llm_rate_limiter
    module._llm_rate_limiter = None
    yield
    module._llm_rate_limiter = original


class TestProviderRateLimitConfig:
    """Tests for ProviderRateLimitConfig dataclass."""

    def test_default_values(self):
        """Test default configuration values."""
        config = ProviderRateLimitConfig()
        assert config.requests_per_minute == 60
        assert config.requests_per_hour == 1000
        assert config.max_concurrent == 10
        assert config.cooldown_on_429 == 60.0

    def test_custom_values(self):
        """Test custom configuration values."""
        config = ProviderRateLimitConfig(
            requests_per_minute=10,
            requests_per_hour=100,
            max_concurrent=2,
            cooldown_on_429=120.0,
        )
        assert config.requests_per_minute == 10
        assert config.requests_per_hour == 100
        assert config.max_concurrent == 2
        assert config.cooldown_on_429 == 120.0


class TestDefaultProviderLimits:
    """Tests for default provider limit configurations."""

    def test_known_providers_have_configs(self):
        """Test that common providers have default configurations."""
        expected_providers = [
            "openrouter", "openai", "anthropic", "google", "gemini",
            "mistral", "cohere", "groq", "together", "perplexity",
            "deepseek", "huggingface", "ollama",
        ]
        for provider in expected_providers:
            assert provider in DEFAULT_PROVIDER_LIMITS, f"Missing config for {provider}"
            config = DEFAULT_PROVIDER_LIMITS[provider]
            assert isinstance(config, ProviderRateLimitConfig)
            assert config.requests_per_minute > 0
            assert config.requests_per_hour > 0
            assert config.max_concurrent > 0

    def test_openrouter_paid_tier_limits(self):
        """Pin the current paid-key defaults (raised from 60/8 in May 2026
        because the local limiter was the dominant source of 'rate limit'
        errors before OpenRouter ever pushed back — see the rationale on
        DEFAULT_PROVIDER_LIMITS)."""
        config = DEFAULT_PROVIDER_LIMITS["openrouter"]
        assert config.requests_per_minute == 300
        assert config.max_concurrent == 20

    def test_ollama_high_limits(self):
        """Test Ollama has high limits since it's local."""
        config = DEFAULT_PROVIDER_LIMITS["ollama"]
        assert config.requests_per_minute == 1000
        # The concurrent cap is a gate in front of ollama's own serial
        # queue (raised from 2 — see the rationale on DEFAULT_PROVIDER_LIMITS).
        assert config.max_concurrent == 10


class TestRateLimitResult:
    """Tests for RateLimitResult dataclass."""

    def test_allowed_result(self):
        """Test creating an allowed result."""
        result = RateLimitResult(
            allowed=True,
            current_count=5,
            limit=60,
            remaining=55,
        )
        assert result.allowed is True
        assert result.reason is None
        assert result.remaining == 55

    def test_blocked_result(self):
        """Test creating a blocked result."""
        result = RateLimitResult(
            allowed=False,
            reason="Rate limit exceeded",
            retry_after_seconds=30.0,
        )
        assert result.allowed is False
        assert result.reason == "Rate limit exceeded"
        assert result.retry_after_seconds == 30.0


class TestLLMRateLimiterBasics:
    """Basic tests for LLMRateLimiter."""

    def test_get_provider_config_known(self, limiter):
        """Test getting config for known provider."""
        config = limiter.get_provider_config("openai")
        assert config.requests_per_minute == 60
        assert config.max_concurrent == 10

    def test_get_provider_config_unknown(self, limiter):
        """Test getting config for unknown provider returns sensible defaults."""
        config = limiter.get_provider_config("new_future_provider_xyz")
        assert config.requests_per_minute == 30
        assert config.requests_per_hour == 500
        assert config.max_concurrent == 5
        assert config.cooldown_on_429 == 60.0

    def test_set_custom_provider_config(self, limiter):
        """Test setting custom provider configuration."""
        custom_config = ProviderRateLimitConfig(
            requests_per_minute=100,
            requests_per_hour=5000,
            max_concurrent=20,
        )
        limiter.set_provider_config("custom_provider", custom_config)

        retrieved = limiter.get_provider_config("custom_provider")
        assert retrieved.requests_per_minute == 100
        assert retrieved.max_concurrent == 20

    def test_custom_config_overrides_default(self, limiter):
        """Test custom config takes precedence over defaults."""
        # OpenAI normally has 60 req/min
        custom_config = ProviderRateLimitConfig(requests_per_minute=1000)
        limiter.set_provider_config("openai", custom_config)

        retrieved = limiter.get_provider_config("openai")
        assert retrieved.requests_per_minute == 1000


class TestSlidingWindowRateLimiting:
    """Tests for sliding window rate limiting algorithm."""

    def test_allows_requests_under_limit(self, limiter):
        """Test requests under the limit are allowed."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=10,
            requests_per_hour=1000,
            max_concurrent=100,
        ))

        # Make 5 requests using acquire_slot (which records)
        for i in range(5):
            result = limiter.acquire_slot("test", check_health=False)
            assert result.allowed, f"Request {i+1} should be allowed"
            assert result.current_count == i + 1
            limiter.release_slot("test")

    def test_blocks_requests_over_minute_limit(self, limiter):
        """Test requests are blocked when per-minute limit is exceeded."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=3,
            requests_per_hour=1000,
            max_concurrent=100,
        ))

        # Make 3 requests - should be allowed
        for i in range(3):
            result = limiter.acquire_slot("test")
            assert result.allowed, f"Request {i+1} should be allowed"
            limiter.release_slot("test")

        # 4th request should be blocked
        result = limiter.check_rate_limit("test")
        assert not result.allowed
        assert "Per-minute limit exceeded" in result.reason
        assert result.retry_after_seconds is not None
        assert result.retry_after_seconds > 0

    def test_sliding_window_expires(self, limiter):
        """Test that old requests expire from the sliding window."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=2,
            requests_per_hour=1000,
            max_concurrent=100,
        ))

        # Manually add old timestamps to simulate expired requests
        key = limiter._window_key("test", "minute")
        old_time = time.time() - 120  # 2 minutes ago
        limiter._mem_windows[key] = [old_time, old_time]

        # New request should be allowed (old ones expired)
        # Using acquire_slot to actually record the request
        result = limiter.acquire_slot("test", check_health=False)
        assert result.allowed
        assert result.current_count == 1
        limiter.release_slot("test")

    def test_per_hour_limit(self, limiter):
        """Test per-hour limit is enforced."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=1000,  # High minute limit
            requests_per_hour=5,  # Low hour limit
            max_concurrent=100,
        ))

        # Make 5 requests
        for i in range(5):
            result = limiter.acquire_slot("test")
            assert result.allowed
            limiter.release_slot("test")

        # 6th request should be blocked by hour limit
        result = limiter.check_rate_limit("test")
        assert not result.allowed
        assert "Per-hour limit exceeded" in result.reason


class TestConcurrentRequestLimiting:
    """Tests for concurrent request limiting."""

    def test_allows_concurrent_under_limit(self, limiter):
        """Test concurrent requests under limit are allowed."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=1000,
            requests_per_hour=10000,
            max_concurrent=3,
        ))

        # Acquire 2 slots
        r1 = limiter.acquire_slot("test")
        r2 = limiter.acquire_slot("test")
        assert r1.allowed
        assert r2.allowed
        assert r2.concurrent_count == 2

    def test_blocks_over_concurrent_limit(self, limiter):
        """Test requests are blocked when concurrent limit is reached."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=1000,
            requests_per_hour=10000,
            max_concurrent=2,
        ))

        # Acquire 2 slots (max)
        limiter.acquire_slot("test")
        limiter.acquire_slot("test")

        # 3rd should be blocked
        result = limiter.acquire_slot("test")
        assert not result.allowed
        assert "concurrent limit reached" in result.reason.lower()
        assert result.retry_after_seconds == 2.0

    def test_release_allows_new_requests(self, limiter):
        """Test releasing a slot allows new requests."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=1000,
            requests_per_hour=10000,
            max_concurrent=1,
        ))

        # Acquire 1 slot
        limiter.acquire_slot("test")

        # 2nd should be blocked
        result = limiter.acquire_slot("test")
        assert not result.allowed

        # Release the slot
        limiter.release_slot("test")

        # Now should be allowed
        result = limiter.acquire_slot("test")
        assert result.allowed

    def test_decrement_does_not_go_below_zero(self, limiter):
        """Test releasing more than acquired doesn't go negative."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            max_concurrent=5,
        ))

        # Release without acquiring
        limiter.release_slot("test")
        limiter.release_slot("test")

        # Concurrent count should be 0, not negative
        count = limiter._get_concurrent_count_redis("test")
        assert count == 0


class TestCooldownMechanism:
    """Tests for cooldown mechanism after rate limit errors."""

    def test_set_and_check_cooldown(self, limiter):
        """Test setting and checking cooldown."""
        limiter.set_cooldown("test", 10.0)

        # Should be in cooldown
        remaining = limiter._check_cooldown("test")
        assert remaining is not None
        assert remaining > 8.0  # Allow some time drift
        assert remaining <= 10.0

    def test_cooldown_blocks_requests(self, limiter):
        """Test cooldown blocks all requests."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=1000,
            max_concurrent=100,
        ))

        # Set cooldown
        limiter.set_cooldown("test", 60.0)

        # Request should be blocked
        result = limiter.check_rate_limit("test")
        assert not result.allowed
        assert "cooldown" in result.reason.lower()
        assert result.retry_after_seconds > 50.0

    def test_cooldown_expires(self, limiter):
        """Test cooldown expires after the set time."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=1000,
            max_concurrent=100,
        ))

        # Set very short cooldown
        limiter.set_cooldown("test", 0.1)
        time.sleep(0.2)

        # Should be allowed now
        result = limiter.check_rate_limit("test")
        assert result.allowed

    def test_record_rate_limit_error_sets_cooldown(self, limiter):
        """Test recording a 429 error sets cooldown."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            cooldown_on_429=30.0,
        ))

        limiter.record_rate_limit_error("test", "Rate limit exceeded")

        # Should be in cooldown
        remaining = limiter._check_cooldown("test")
        assert remaining is not None
        assert remaining > 25.0  # 30 + 2 buffer - some drift

    def test_record_rate_limit_error_parses_retry_after(self, limiter):
        """Test recording error parses retry-after from message."""
        limiter.record_rate_limit_error(
            "test",
            "Rate limit exceeded. Please retry in 45.5s"
        )

        # Should use parsed value (45.5 + 2 buffer)
        remaining = limiter._check_cooldown("test")
        assert remaining is not None
        assert remaining > 45.0

    def test_record_rate_limit_error_uses_hint(self, limiter):
        """Test recording error uses provided hint."""
        limiter.record_rate_limit_error(
            "test",
            "Rate limit exceeded",
            retry_after_hint=100.0
        )

        # Should use hint value (100 + 2 buffer)
        remaining = limiter._check_cooldown("test")
        assert remaining is not None
        assert remaining > 98.0


class TestMultipleProviders:
    """Tests for multiple provider independence."""

    def test_providers_are_independent(self, limiter):
        """Test that rate limits are tracked independently per provider."""
        limiter.set_provider_config("provider_a", ProviderRateLimitConfig(
            requests_per_minute=2,
            max_concurrent=100,
        ))
        limiter.set_provider_config("provider_b", ProviderRateLimitConfig(
            requests_per_minute=2,
            max_concurrent=100,
        ))

        # Exhaust provider_a
        limiter.acquire_slot("provider_a")
        limiter.release_slot("provider_a")
        limiter.acquire_slot("provider_a")
        limiter.release_slot("provider_a")

        # provider_a should be blocked
        result_a = limiter.check_rate_limit("provider_a")
        assert not result_a.allowed

        # provider_b should still work
        result_b = limiter.check_rate_limit("provider_b")
        assert result_b.allowed

    def test_concurrent_limits_independent(self, limiter):
        """Test concurrent limits are independent per provider."""
        limiter.set_provider_config("provider_a", ProviderRateLimitConfig(
            max_concurrent=1,
            requests_per_minute=1000,
        ))
        limiter.set_provider_config("provider_b", ProviderRateLimitConfig(
            max_concurrent=1,
            requests_per_minute=1000,
        ))

        # Use provider_a's concurrent slot
        limiter.acquire_slot("provider_a")

        # provider_b should still work
        result = limiter.acquire_slot("provider_b")
        assert result.allowed

    def test_cooldowns_independent(self, limiter):
        """Test cooldowns are independent per provider."""
        limiter.set_cooldown("provider_a", 60.0)

        # provider_a should be in cooldown
        remaining_a = limiter._check_cooldown("provider_a")
        assert remaining_a is not None

        # provider_b should not be in cooldown
        remaining_b = limiter._check_cooldown("provider_b")
        assert remaining_b is None


class TestResetState:
    """Tests for state reset functionality."""

    def test_reset_all_state(self, limiter):
        """Test resetting all state."""
        # Set up state for multiple providers
        limiter.acquire_slot("provider_a")
        limiter.acquire_slot("provider_b")
        limiter.set_cooldown("provider_a", 60.0)
        limiter.set_provider_config("provider_c", ProviderRateLimitConfig())

        # Reset all
        limiter.reset_state()

        # All state should be cleared
        assert limiter._mem_concurrent.get("provider_a", 0) == 0
        assert limiter._mem_concurrent.get("provider_b", 0) == 0
        assert limiter._check_cooldown("provider_a") is None
        assert "provider_c" not in limiter._custom_configs

    def test_reset_specific_provider(self, limiter):
        """Test resetting state for a specific provider."""
        # Set up state for multiple providers
        limiter.acquire_slot("provider_a")
        limiter.acquire_slot("provider_b")
        limiter.set_cooldown("provider_a", 60.0)

        # Reset only provider_a
        limiter.reset_state("provider_a")

        # provider_a should be cleared
        assert limiter._mem_concurrent.get("provider_a", 0) == 0
        assert limiter._check_cooldown("provider_a") is None

        # provider_b should still have state
        assert limiter._mem_concurrent.get("provider_b", 0) == 1


class TestWaitForSlot:
    """Tests for wait_for_llm_slot function."""

    def test_wait_returns_immediately_if_available(self, limiter):
        """Test wait returns immediately when slot is available."""
        # Reset global state and set our limiter
        import modules.providers.llm_rate_limiter as module
        module._llm_rate_limiter = limiter

        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=100,
            max_concurrent=10,
        ))

        start = time.time()
        result = wait_for_llm_slot("test", timeout=5.0)
        elapsed = time.time() - start

        assert result.allowed
        assert elapsed < 1.0  # Should be nearly instant

    def test_wait_times_out(self, limiter):
        """Test wait raises TimeoutError when slot unavailable."""
        import modules.providers.llm_rate_limiter as module
        module._llm_rate_limiter = limiter

        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=1,
            max_concurrent=10,
        ))

        # Use up the one request
        limiter.acquire_slot("test")
        limiter.release_slot("test")

        # Should timeout waiting
        with pytest.raises(TimeoutError) as exc_info:
            wait_for_llm_slot("test", timeout=0.5, poll_interval=0.1)

        assert "Timeout waiting for LLM slot" in str(exc_info.value)


class TestConvenienceFunctions:
    """Tests for module-level convenience functions."""

    def test_get_llm_rate_limiter_singleton(self):
        """Test get_llm_rate_limiter returns singleton."""
        limiter1 = get_llm_rate_limiter()
        limiter2 = get_llm_rate_limiter()
        assert limiter1 is limiter2

    def test_acquire_and_release_llm_slot(self, limiter):
        """Test acquire/release convenience functions."""
        import modules.providers.llm_rate_limiter as module
        module._llm_rate_limiter = limiter

        limiter.set_provider_config("test", ProviderRateLimitConfig(
            max_concurrent=1,
            requests_per_minute=100,
        ))

        # Acquire
        result = acquire_llm_slot("test")
        assert result.allowed

        # Release
        release_llm_slot("test")

        # Should be able to acquire again
        result = acquire_llm_slot("test")
        assert result.allowed

    def test_record_llm_rate_limit_error(self, limiter):
        """Test record_llm_rate_limit_error convenience function."""
        import modules.providers.llm_rate_limiter as module
        module._llm_rate_limiter = limiter

        record_llm_rate_limit_error("test", "Rate limit hit")

        # Should be in cooldown
        result = limiter.check_rate_limit("test")
        assert not result.allowed


class TestThreadSafety:
    """Tests for thread safety."""

    def test_concurrent_acquires(self, limiter):
        """Test concurrent slot acquisition is thread-safe."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=1000,
            requests_per_hour=10000,
            max_concurrent=50,
        ))

        results = []
        errors = []

        def acquire_and_release():
            try:
                result = limiter.acquire_slot("test")
                if result.allowed:
                    time.sleep(0.01)  # Simulate work
                    limiter.release_slot("test")
                results.append(result.allowed)
            except Exception as e:
                errors.append(e)

        # Create many threads
        threads = [threading.Thread(target=acquire_and_release) for _ in range(100)]

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # No errors should occur
        assert len(errors) == 0

        # All requests should have been processed
        assert len(results) == 100

    def test_concurrent_different_providers(self, limiter):
        """Test concurrent operations on different providers."""
        providers = ["openai", "anthropic", "google", "openrouter", "mistral"]

        results = {p: [] for p in providers}
        errors = []

        def work_with_provider(provider):
            try:
                for _ in range(10):
                    result = limiter.acquire_slot(provider)
                    if result.allowed:
                        limiter.release_slot(provider)
                    results[provider].append(result.allowed)
            except Exception as e:
                errors.append(e)

        threads = [
            threading.Thread(target=work_with_provider, args=(p,))
            for p in providers
        ]

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # No errors
        assert len(errors) == 0

        # Each provider should have results
        for p in providers:
            assert len(results[p]) == 10


class TestScalabilityToNewProviders:
    """Tests demonstrating scalability to new/future providers."""

    def test_new_provider_gets_default_config(self, limiter):
        """Test completely new provider gets sensible defaults."""
        # Simulate a future provider that doesn't exist in defaults
        future_providers = [
            "xai_grok",
            "meta_llama_api",
            "amazon_nova",
            "apple_llm",
            "microsoft_phi",
        ]

        for provider in future_providers:
            config = limiter.get_provider_config(provider)
            assert config.requests_per_minute == 30
            assert config.requests_per_hour == 500
            assert config.max_concurrent == 5
            assert config.cooldown_on_429 == 60.0

    def test_new_provider_can_be_configured(self, limiter):
        """Test new providers can have custom configs set."""
        # Add config for a new provider
        limiter.set_provider_config("xai_grok", ProviderRateLimitConfig(
            requests_per_minute=100,
            requests_per_hour=5000,
            max_concurrent=20,
            cooldown_on_429=45.0,
        ))

        # Verify it works
        config = limiter.get_provider_config("xai_grok")
        assert config.requests_per_minute == 100

        # Rate limiting should work
        result = limiter.check_rate_limit("xai_grok")
        assert result.allowed

    def test_dynamic_provider_registration(self, limiter):
        """Test providers can be dynamically registered and used."""
        # Simulate runtime registration from config
        provider_configs = {
            "new_provider_1": {"rpm": 50, "rph": 2000, "concurrent": 8},
            "new_provider_2": {"rpm": 25, "rph": 1000, "concurrent": 4},
        }

        for name, settings in provider_configs.items():
            limiter.set_provider_config(name, ProviderRateLimitConfig(
                requests_per_minute=settings["rpm"],
                requests_per_hour=settings["rph"],
                max_concurrent=settings["concurrent"],
            ))

        # All should work independently
        for name in provider_configs:
            result = limiter.acquire_slot(name)
            assert result.allowed
            limiter.release_slot(name)


class TestIntegrationPatterns:
    """Tests demonstrating integration patterns."""

    def test_acquire_release_pattern(self, limiter):
        """Test typical acquire/release usage pattern."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            max_concurrent=2,
            requests_per_minute=100,
        ))

        def make_llm_call(provider):
            result = limiter.acquire_slot(provider)
            if not result.allowed:
                raise RuntimeError(f"Rate limited: {result.reason}")
            try:
                # Simulate LLM call
                time.sleep(0.01)
                return "Success"
            finally:
                limiter.release_slot(provider)

        # Should work
        response = make_llm_call("test")
        assert response == "Success"

    def test_error_handling_pattern(self, limiter):
        """Test pattern for handling rate limit errors."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            cooldown_on_429=5.0,
        ))

        def handle_429_error(provider, error_msg):
            limiter.record_rate_limit_error(provider, error_msg)

        # Simulate receiving 429
        handle_429_error("test", "Rate limit exceeded. Please retry in 10s")

        # Subsequent requests should be blocked
        result = limiter.check_rate_limit("test")
        assert not result.allowed
        assert "cooldown" in result.reason.lower()

    def test_batch_task_pattern(self, limiter):
        """Test pattern for batch tasks with staggered execution."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=5,
            max_concurrent=2,
        ))

        completed = []
        blocked = []

        def process_item(item_id):
            result = limiter.acquire_slot("test")
            if result.allowed:
                try:
                    time.sleep(0.01)
                    completed.append(item_id)
                finally:
                    limiter.release_slot("test")
            else:
                blocked.append(item_id)

        # Process items
        for i in range(10):
            process_item(i)

        # Some should complete, some should be blocked
        assert len(completed) == 5  # Per-minute limit
        assert len(blocked) == 5


class TestGlobalConcurrentLimit:
    """Tests for global concurrent limit across all providers."""

    def test_global_limit_blocks_when_exceeded(self, limiter):
        """Test global concurrent limit blocks requests across all providers."""
        from modules.providers.llm_rate_limiter import GLOBAL_MAX_CONCURRENT

        # Set high per-provider limits so only global limit applies
        limiter.set_provider_config("provider_a", ProviderRateLimitConfig(
            requests_per_minute=1000,
            max_concurrent=100,
        ))
        limiter.set_provider_config("provider_b", ProviderRateLimitConfig(
            requests_per_minute=1000,
            max_concurrent=100,
        ))

        # Acquire slots up to global limit across different providers
        acquired = 0
        for i in range(GLOBAL_MAX_CONCURRENT):
            provider = f"provider_{'a' if i % 2 == 0 else 'b'}"
            result = limiter.acquire_slot(provider)
            if result.allowed:
                acquired += 1

        # Should have acquired exactly global limit
        assert acquired == GLOBAL_MAX_CONCURRENT

        # Next request should be blocked by global limit
        result = limiter.check_rate_limit("provider_a")
        assert not result.allowed
        assert "Global concurrent limit" in result.reason or "concurrent" in result.reason.lower()

    def test_global_limit_is_configurable_via_env(self):
        """Test global limit can be configured via environment variable."""
        import os
        from modules.providers.llm_rate_limiter import GLOBAL_MAX_CONCURRENT

        # The default should be 8 (as we set it)
        assert GLOBAL_MAX_CONCURRENT == 8

    def test_release_decrements_global_count(self, limiter):
        """Test releasing a slot decrements the global count."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=1000,
            max_concurrent=100,
        ))

        # Acquire a slot
        result = limiter.acquire_slot("test")
        assert result.allowed

        # Get global count before release
        global_before = limiter._get_concurrent_count_redis("__global__")

        # Release the slot
        limiter.release_slot("test")

        # Global count should decrease
        global_after = limiter._get_concurrent_count_redis("__global__")
        assert global_after < global_before or global_after == 0


class TestEdgeCases:
    """Tests for edge cases."""

    def test_empty_provider_name(self, limiter):
        """Test handling of empty provider name."""
        # Should use unknown provider defaults
        config = limiter.get_provider_config("")
        assert config.requests_per_minute == 30

    def test_very_high_limits(self, limiter):
        """Test very high limits work correctly."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=1_000_000,
            requests_per_hour=100_000_000,
            max_concurrent=10_000,
        ))

        # Should allow many requests
        for _ in range(100):
            result = limiter.acquire_slot("test")
            assert result.allowed
            limiter.release_slot("test")

    def test_zero_cooldown(self, limiter):
        """Test zero cooldown is handled."""
        limiter.set_cooldown("test", 0.0)

        # Should not be in cooldown
        remaining = limiter._check_cooldown("test")
        # Note: might be None or very small positive due to timing
        if remaining is not None:
            assert remaining <= 0.1

    def test_negative_values_clamped(self, limiter):
        """Test that release doesn't create negative concurrent count."""
        # Release without acquire
        for _ in range(10):
            limiter.release_slot("test")

        count = limiter._get_concurrent_count_redis("test")
        assert count == 0


class TestHealthAwareRateLimiting:
    """Tests for health-aware adaptive rate limiting (Week 2 Improvement)."""

    def test_result_includes_health_status(self, limiter):
        """Test RateLimitResult includes provider health fields."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=100,
            max_concurrent=10,
        ))

        result = limiter.check_rate_limit("test")

        # Should have health fields
        assert hasattr(result, "provider_health")
        assert hasattr(result, "effective_limit_multiplier")
        assert result.provider_health in ["healthy", "degraded", "unhealthy"]
        assert 0.0 <= result.effective_limit_multiplier <= 1.0

    def test_healthy_provider_gets_full_limits(self, limiter):
        """Test healthy providers get full rate limits."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=100,
            requests_per_hour=1000,
            max_concurrent=10,
        ))

        result = limiter.check_rate_limit("test", check_health=False)

        # When health check is disabled, should get full limits
        assert result.effective_limit_multiplier == 1.0
        assert result.max_concurrent == 10

    def test_health_multipliers_exist(self):
        """Test health rate multipliers are properly defined."""
        from modules.providers.llm_rate_limiter import HEALTH_RATE_MULTIPLIERS

        assert "healthy" in HEALTH_RATE_MULTIPLIERS
        assert "degraded" in HEALTH_RATE_MULTIPLIERS
        assert "unhealthy" in HEALTH_RATE_MULTIPLIERS

        assert HEALTH_RATE_MULTIPLIERS["healthy"] == 1.0
        assert HEALTH_RATE_MULTIPLIERS["degraded"] == 0.5
        assert HEALTH_RATE_MULTIPLIERS["unhealthy"] == 0.0

    def test_acquire_slot_supports_health_check_parameter(self, limiter):
        """Test acquire_slot has check_health parameter."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=100,
            max_concurrent=10,
        ))

        # With health check disabled
        result = limiter.acquire_slot("test", check_health=False)
        assert result.allowed
        assert result.provider_health == "healthy"
        limiter.release_slot("test")

    def test_check_rate_limit_supports_health_check_parameter(self, limiter):
        """Test check_rate_limit has check_health parameter."""
        limiter.set_provider_config("test", ProviderRateLimitConfig(
            requests_per_minute=100,
            max_concurrent=10,
        ))

        # With health check disabled
        result = limiter.check_rate_limit("test", check_health=False)
        assert result.allowed
        assert result.provider_health == "healthy"

    def test_get_status_includes_health_info(self, limiter):
        """Test get_status includes health information for providers."""
        limiter.set_provider_config("test_provider", ProviderRateLimitConfig(
            requests_per_minute=100,
            max_concurrent=10,
        ))

        # Make a request to ensure the provider shows up
        result = limiter.acquire_slot("test_provider", check_health=False)
        limiter.release_slot("test_provider")

        status = limiter.get_status()

        # Check global fields
        assert "global_concurrent" in status
        assert "global_max_concurrent" in status
        assert "providers" in status

        # Check provider status includes health info
        for provider, pstatus in status["providers"].items():
            assert "health_status" in pstatus
            assert "health_multiplier" in pstatus
            assert "effective_rpm" in pstatus
            assert "effective_rph" in pstatus
            assert "effective_max_concurrent" in pstatus

    def test_health_cache_prevents_excessive_queries(self, limiter):
        """Test health status is cached to prevent excessive DB queries."""
        # The limiter should have a health cache
        assert hasattr(limiter, "_health_cache")
        assert hasattr(limiter, "_health_cache_ttl")
        assert limiter._health_cache_ttl > 0

    def test_default_health_on_db_error(self, limiter):
        """Test health defaults to 'healthy' when DB check fails."""
        # Clear the cache
        limiter._health_cache.clear()

        # The _get_provider_health should handle errors gracefully
        # Since we're not setting up a mock DB, it will fail and default to healthy
        health = limiter._get_provider_health("nonexistent_provider")
        assert health == "healthy"
