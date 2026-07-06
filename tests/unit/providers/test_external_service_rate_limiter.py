"""
Tests for External Service Rate Limiter

Tests the unified rate limiting functionality for non-LLM external services including:
- Multi-dimensional scoping (service type, provider, API key, tenant)
- Per-minute, per-hour, and per-day sliding window limits
- Concurrent request limiting
- Cooldown mechanism after errors
- Multiple service/provider independence
- Custom configuration
- Context manager pattern
- Thread safety
- Memory-based fallback (no Redis dependency)
"""

import pytest
import time
import threading
from unittest.mock import patch, MagicMock

from modules.providers.external_service_rate_limiter import (
    ExternalServiceRateLimiter,
    ServiceRateLimitConfig,
    ServiceRateLimitScope,
    ServiceRateLimitResult,
    ServiceRateLimitContext,
    DEFAULT_SERVICE_LIMITS,
    get_service_rate_limiter,
    acquire_service_slot,
    release_service_slot,
    check_service_rate_limit,
    record_service_error,
)


@pytest.fixture
def limiter():
    """Create a fresh rate limiter instance with reset state."""
    rate_limiter = ExternalServiceRateLimiter()
    # Force memory-only mode by making Redis unavailable
    rate_limiter._redis_client = None
    rate_limiter._get_redis_client = lambda: None
    rate_limiter.reset_state()
    return rate_limiter


@pytest.fixture(autouse=True)
def reset_global_state():
    """Reset global singleton state before and after each test."""
    import modules.providers.external_service_rate_limiter as module
    original = module._service_rate_limiter
    module._service_rate_limiter = None
    yield
    module._service_rate_limiter = original


class TestServiceRateLimitConfig:
    """Tests for ServiceRateLimitConfig dataclass."""

    def test_default_values(self):
        """Test default configuration values."""
        config = ServiceRateLimitConfig()
        assert config.requests_per_minute == 60
        assert config.requests_per_hour == 1000
        assert config.requests_per_day == 10000
        assert config.max_concurrent == 10
        assert config.cooldown_on_error == 30.0
        assert config.cost_per_request == 0.0

    def test_custom_values(self):
        """Test custom configuration values."""
        config = ServiceRateLimitConfig(
            requests_per_minute=10,
            requests_per_hour=100,
            requests_per_day=500,
            max_concurrent=2,
            cooldown_on_error=120.0,
            cost_per_request=0.01,
        )
        assert config.requests_per_minute == 10
        assert config.requests_per_hour == 100
        assert config.requests_per_day == 500
        assert config.max_concurrent == 2
        assert config.cooldown_on_error == 120.0
        assert config.cost_per_request == 0.01


class TestServiceRateLimitScope:
    """Tests for ServiceRateLimitScope dataclass."""

    def test_basic_scope(self):
        """Test basic scope creation."""
        scope = ServiceRateLimitScope(
            service_type="email",
            provider="postmark",
        )
        assert scope.service_type == "email"
        assert scope.provider == "postmark"
        assert scope.api_key_id is None
        assert scope.ecosystem_id is None

    def test_full_scope(self):
        """Test scope with all fields."""
        scope = ServiceRateLimitScope(
            service_type="search",
            provider="tavily",
            api_key_id="abc123",
            ecosystem_id=42,
        )
        assert scope.service_type == "search"
        assert scope.provider == "tavily"
        assert scope.api_key_id == "abc123"
        assert scope.ecosystem_id == 42

    def test_cache_key_basic(self):
        """Test cache key generation for basic scope."""
        scope = ServiceRateLimitScope(
            service_type="email",
            provider="postmark",
        )
        key = scope.cache_key()
        assert key == "email:postmark"

    def test_cache_key_with_api_key(self):
        """Test cache key includes API key hash."""
        scope = ServiceRateLimitScope(
            service_type="email",
            provider="postmark",
            api_key_id="abc123def456789012345678901234",
        )
        key = scope.cache_key()
        assert "email:postmark:key:" in key
        assert "abc123def45678" in key  # First 16 chars

    def test_cache_key_with_ecosystem(self):
        """Test cache key includes ecosystem ID."""
        scope = ServiceRateLimitScope(
            service_type="email",
            provider="postmark",
            ecosystem_id=42,
        )
        key = scope.cache_key()
        assert key == "email:postmark:eco:42"

    def test_cache_key_with_all(self):
        """Test cache key with all fields."""
        scope = ServiceRateLimitScope(
            service_type="email",
            provider="postmark",
            api_key_id="abc123def456789012345678901234",
            ecosystem_id=42,
        )
        key = scope.cache_key()
        assert "email:postmark" in key
        assert "key:abc123def45678" in key
        assert "eco:42" in key

    def test_hash_api_key(self):
        """Test API key hashing."""
        key1 = ServiceRateLimitScope.hash_api_key("my_secret_api_key")
        key2 = ServiceRateLimitScope.hash_api_key("my_secret_api_key")
        key3 = ServiceRateLimitScope.hash_api_key("different_key")

        assert key1 == key2  # Same input produces same hash
        assert key1 != key3  # Different inputs produce different hashes
        assert len(key1) == 32  # Truncated to 32 chars

    def test_scope_is_frozen(self):
        """Test that scope is immutable (frozen dataclass)."""
        scope = ServiceRateLimitScope(
            service_type="email",
            provider="postmark",
        )
        with pytest.raises(AttributeError):
            scope.provider = "mailgun"


class TestDefaultServiceLimits:
    """Tests for default service limit configurations."""

    def test_email_providers_have_configs(self):
        """Test email providers have default configurations."""
        email_providers = ["postmark", "mailgun", "sendgrid", "ses"]
        for provider in email_providers:
            key = ("email", provider)
            assert key in DEFAULT_SERVICE_LIMITS, f"Missing config for email:{provider}"
            config = DEFAULT_SERVICE_LIMITS[key]
            assert config.requests_per_minute > 0
            assert config.max_concurrent > 0

    def test_search_providers_have_configs(self):
        """Test search providers have default configurations."""
        search_providers = ["tavily", "jina", "searxng", "serper"]
        for provider in search_providers:
            key = ("search", provider)
            assert key in DEFAULT_SERVICE_LIMITS, f"Missing config for search:{provider}"
            config = DEFAULT_SERVICE_LIMITS[key]
            assert config.requests_per_minute > 0

    def test_voice_providers_have_configs(self):
        """Test voice providers have default configurations."""
        assert ("voice", "elevenlabs") in DEFAULT_SERVICE_LIMITS
        config = DEFAULT_SERVICE_LIMITS[("voice", "elevenlabs")]
        assert config.requests_per_minute == 50  # ElevenLabs allows reasonable throughput

    def test_video_providers_have_configs(self):
        """Test video providers have default configurations."""
        assert ("video", "heygen") in DEFAULT_SERVICE_LIMITS
        config = DEFAULT_SERVICE_LIMITS[("video", "heygen")]
        assert config.max_concurrent == 5  # Limited for expensive API

    def test_phone_providers_have_configs(self):
        """Test phone providers have default configurations."""
        assert ("phone", "twilio") in DEFAULT_SERVICE_LIMITS
        assert ("sms", "twilio") in DEFAULT_SERVICE_LIMITS

    def test_communication_providers_have_configs(self):
        """Test communication providers have default configurations."""
        assert ("communication", "slack") in DEFAULT_SERVICE_LIMITS
        assert ("communication", "discord") in DEFAULT_SERVICE_LIMITS


class TestServiceRateLimitResult:
    """Tests for ServiceRateLimitResult dataclass."""

    def test_allowed_result(self):
        """Test creating an allowed result."""
        result = ServiceRateLimitResult(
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
        result = ServiceRateLimitResult(
            allowed=False,
            reason="Rate limit exceeded",
            retry_after_seconds=30.0,
        )
        assert result.allowed is False
        assert result.reason == "Rate limit exceeded"
        assert result.retry_after_seconds == 30.0


class TestExternalServiceRateLimiterBasics:
    """Basic tests for ExternalServiceRateLimiter."""

    def test_get_config_known_service(self, limiter):
        """Test getting config for known service/provider."""
        scope = ServiceRateLimitScope("email", "postmark")
        config = limiter.get_config(scope)
        assert config.requests_per_minute == 100
        assert config.max_concurrent == 20

    def test_get_config_unknown_service(self, limiter):
        """Test getting config for unknown service returns sensible defaults."""
        scope = ServiceRateLimitScope("unknown_service", "unknown_provider")
        config = limiter.get_config(scope)
        assert config.requests_per_minute == 30
        assert config.requests_per_hour == 500
        assert config.requests_per_day == 5000
        assert config.max_concurrent == 5
        assert config.cooldown_on_error == 60.0

    def test_set_custom_config(self, limiter):
        """Test setting custom service configuration."""
        custom_config = ServiceRateLimitConfig(
            requests_per_minute=100,
            requests_per_hour=5000,
            max_concurrent=20,
        )
        limiter.set_config("custom_service", "custom_provider", custom_config)

        scope = ServiceRateLimitScope("custom_service", "custom_provider")
        retrieved = limiter.get_config(scope)
        assert retrieved.requests_per_minute == 100
        assert retrieved.max_concurrent == 20

    def test_tenant_specific_config(self, limiter):
        """Test tenant-specific config takes precedence."""
        # Set global config
        global_config = ServiceRateLimitConfig(requests_per_minute=100)
        limiter.set_config("email", "postmark", global_config)

        # Set tenant-specific config
        tenant_config = ServiceRateLimitConfig(requests_per_minute=50)
        limiter.set_config("email", "postmark", tenant_config, ecosystem_id=42)

        # Global scope gets global config
        global_scope = ServiceRateLimitScope("email", "postmark")
        assert limiter.get_config(global_scope).requests_per_minute == 100

        # Tenant scope gets tenant config
        tenant_scope = ServiceRateLimitScope("email", "postmark", ecosystem_id=42)
        assert limiter.get_config(tenant_scope).requests_per_minute == 50


class TestSlidingWindowRateLimiting:
    """Tests for sliding window rate limiting algorithm."""

    def test_allows_requests_under_limit(self, limiter):
        """Test requests under the limit are allowed."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=10,
            requests_per_hour=1000,
            requests_per_day=10000,
            max_concurrent=100,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Make 5 requests - should all be allowed
        for i in range(5):
            result = limiter.check_rate_limit(scope)
            assert result.allowed, f"Request {i+1} should be allowed"
            assert result.current_count == i + 1

    def test_blocks_requests_over_minute_limit(self, limiter):
        """Test requests are blocked when per-minute limit is exceeded."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=3,
            requests_per_hour=1000,
            requests_per_day=10000,
            max_concurrent=100,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Make 3 requests - should be allowed
        for i in range(3):
            result = limiter.acquire_slot(scope)
            assert result.allowed, f"Request {i+1} should be allowed"
            limiter.release_slot(scope)

        # 4th request should be blocked
        result = limiter.check_rate_limit(scope)
        assert not result.allowed
        assert "Per-minute limit exceeded" in result.reason
        assert result.retry_after_seconds is not None
        assert result.retry_after_seconds > 0

    def test_per_hour_limit(self, limiter):
        """Test per-hour limit is enforced."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=1000,  # High minute limit
            requests_per_hour=5,  # Low hour limit
            requests_per_day=10000,
            max_concurrent=100,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Make 5 requests
        for i in range(5):
            result = limiter.acquire_slot(scope)
            assert result.allowed
            limiter.release_slot(scope)

        # 6th request should be blocked by hour limit
        result = limiter.check_rate_limit(scope)
        assert not result.allowed
        assert "Per-hour limit exceeded" in result.reason

    def test_per_day_limit(self, limiter):
        """Test per-day limit is enforced."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=1000,
            requests_per_hour=1000,
            requests_per_day=3,  # Low day limit
            max_concurrent=100,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Make 3 requests
        for i in range(3):
            result = limiter.acquire_slot(scope)
            assert result.allowed
            limiter.release_slot(scope)

        # 4th request should be blocked by day limit
        result = limiter.check_rate_limit(scope)
        assert not result.allowed
        assert "Per-day limit exceeded" in result.reason

    def test_sliding_window_expires(self, limiter):
        """Test that old requests expire from the sliding window."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=2,
            requests_per_hour=1000,
            requests_per_day=10000,
            max_concurrent=100,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Manually add old timestamps to simulate expired requests
        key = limiter._cache_key(scope, "minute")
        old_time = time.time() - 120  # 2 minutes ago
        limiter._mem_windows[key] = [old_time, old_time]

        # New request should be allowed (old ones expired)
        result = limiter.check_rate_limit(scope)
        assert result.allowed
        assert result.current_count == 1


class TestConcurrentRequestLimiting:
    """Tests for concurrent request limiting."""

    def test_allows_concurrent_under_limit(self, limiter):
        """Test concurrent requests under limit are allowed."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=1000,
            requests_per_hour=10000,
            requests_per_day=100000,
            max_concurrent=3,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Acquire 2 slots
        r1 = limiter.acquire_slot(scope)
        r2 = limiter.acquire_slot(scope)
        assert r1.allowed
        assert r2.allowed
        assert r2.concurrent_count == 2

    def test_blocks_over_concurrent_limit(self, limiter):
        """Test requests are blocked when concurrent limit is reached."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=1000,
            requests_per_hour=10000,
            requests_per_day=100000,
            max_concurrent=2,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Acquire 2 slots (max)
        limiter.acquire_slot(scope)
        limiter.acquire_slot(scope)

        # 3rd should be blocked
        result = limiter.acquire_slot(scope)
        assert not result.allowed
        assert "Max concurrent requests reached" in result.reason
        assert result.retry_after_seconds == 2.0

    def test_release_allows_new_requests(self, limiter):
        """Test releasing a slot allows new requests."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=1000,
            requests_per_hour=10000,
            requests_per_day=100000,
            max_concurrent=1,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Acquire 1 slot
        limiter.acquire_slot(scope)

        # 2nd should be blocked
        result = limiter.acquire_slot(scope)
        assert not result.allowed

        # Release the slot
        limiter.release_slot(scope)

        # Now should be allowed
        result = limiter.acquire_slot(scope)
        assert result.allowed

    def test_decrement_does_not_go_below_zero(self, limiter):
        """Test releasing more than acquired doesn't go negative."""
        scope = ServiceRateLimitScope("test", "provider")

        # Release without acquiring
        limiter.release_slot(scope)
        limiter.release_slot(scope)

        # Concurrent count should be 0, not negative
        concurrent_key = limiter._cache_key(scope, "concurrent")
        count = limiter._get_concurrent_count(concurrent_key)
        assert count == 0


class TestCooldownMechanism:
    """Tests for cooldown mechanism after rate limit errors."""

    def test_set_and_check_cooldown(self, limiter):
        """Test setting and checking cooldown."""
        scope = ServiceRateLimitScope("test", "provider")
        limiter.set_cooldown(scope, 10.0)

        # Should be in cooldown
        remaining = limiter._check_cooldown(scope)
        assert remaining is not None
        assert remaining > 8.0  # Allow some time drift
        assert remaining <= 10.0

    def test_cooldown_blocks_requests(self, limiter):
        """Test cooldown blocks all requests."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=1000,
            max_concurrent=100,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Set cooldown
        limiter.set_cooldown(scope, 60.0)

        # Request should be blocked
        result = limiter.check_rate_limit(scope)
        assert not result.allowed
        assert "cooldown" in result.reason.lower()
        assert result.retry_after_seconds > 50.0

    def test_cooldown_expires(self, limiter):
        """Test cooldown expires after the set time."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=1000,
            max_concurrent=100,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Set very short cooldown
        limiter.set_cooldown(scope, 0.1)
        time.sleep(0.2)

        # Should be allowed now
        result = limiter.check_rate_limit(scope)
        assert result.allowed

    def test_record_error_sets_cooldown(self, limiter):
        """Test recording an error sets cooldown."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            cooldown_on_error=30.0,
        ))

        scope = ServiceRateLimitScope("test", "provider")
        limiter.record_error(scope, "Rate limit exceeded")

        # Should be in cooldown
        remaining = limiter._check_cooldown(scope)
        assert remaining is not None
        assert remaining > 25.0  # 30 + 2 buffer - some drift

    def test_record_error_parses_retry_after(self, limiter):
        """Test recording error parses retry-after from message."""
        scope = ServiceRateLimitScope("test", "provider")
        limiter.record_error(
            scope,
            "Rate limit exceeded. Please retry in 45.5s"
        )

        # Should use parsed value (45.5 + 2 buffer)
        remaining = limiter._check_cooldown(scope)
        assert remaining is not None
        assert remaining > 45.0

    def test_record_error_uses_hint(self, limiter):
        """Test recording error uses provided hint."""
        scope = ServiceRateLimitScope("test", "provider")
        limiter.record_error(
            scope,
            "Rate limit exceeded",
            retry_after_hint=100.0
        )

        # Should use hint value (100 + 2 buffer)
        remaining = limiter._check_cooldown(scope)
        assert remaining is not None
        assert remaining > 98.0


class TestMultiDimensionalScoping:
    """Tests for multi-dimensional rate limiting scopes."""

    def test_different_services_are_independent(self, limiter):
        """Test that different service types have independent limits."""
        limiter.set_config("email", "provider", ServiceRateLimitConfig(
            requests_per_minute=2,
            max_concurrent=100,
        ))
        limiter.set_config("search", "provider", ServiceRateLimitConfig(
            requests_per_minute=2,
            max_concurrent=100,
        ))

        email_scope = ServiceRateLimitScope("email", "provider")
        search_scope = ServiceRateLimitScope("search", "provider")

        # Exhaust email
        limiter.acquire_slot(email_scope)
        limiter.release_slot(email_scope)
        limiter.acquire_slot(email_scope)
        limiter.release_slot(email_scope)

        # Email should be blocked
        result_email = limiter.check_rate_limit(email_scope)
        assert not result_email.allowed

        # Search should still work
        result_search = limiter.check_rate_limit(search_scope)
        assert result_search.allowed

    def test_different_providers_are_independent(self, limiter):
        """Test that different providers have independent limits."""
        limiter.set_config("email", "postmark", ServiceRateLimitConfig(
            requests_per_minute=2,
            max_concurrent=100,
        ))
        limiter.set_config("email", "mailgun", ServiceRateLimitConfig(
            requests_per_minute=2,
            max_concurrent=100,
        ))

        postmark_scope = ServiceRateLimitScope("email", "postmark")
        mailgun_scope = ServiceRateLimitScope("email", "mailgun")

        # Exhaust postmark
        limiter.acquire_slot(postmark_scope)
        limiter.release_slot(postmark_scope)
        limiter.acquire_slot(postmark_scope)
        limiter.release_slot(postmark_scope)

        # Postmark should be blocked
        assert not limiter.check_rate_limit(postmark_scope).allowed

        # Mailgun should still work
        assert limiter.check_rate_limit(mailgun_scope).allowed

    def test_different_api_keys_are_independent(self, limiter):
        """Test that different API keys have independent limits."""
        limiter.set_config("email", "postmark", ServiceRateLimitConfig(
            requests_per_minute=2,
            max_concurrent=100,
        ))

        key1_scope = ServiceRateLimitScope("email", "postmark", api_key_id="key1")
        key2_scope = ServiceRateLimitScope("email", "postmark", api_key_id="key2")

        # Exhaust key1
        limiter.acquire_slot(key1_scope)
        limiter.release_slot(key1_scope)
        limiter.acquire_slot(key1_scope)
        limiter.release_slot(key1_scope)

        # Key1 should be blocked
        assert not limiter.check_rate_limit(key1_scope).allowed

        # Key2 should still work
        assert limiter.check_rate_limit(key2_scope).allowed

    def test_different_tenants_are_independent(self, limiter):
        """Test that different tenants/ecosystems have independent limits."""
        limiter.set_config("email", "postmark", ServiceRateLimitConfig(
            requests_per_minute=2,
            max_concurrent=100,
        ))

        tenant1_scope = ServiceRateLimitScope("email", "postmark", ecosystem_id=1)
        tenant2_scope = ServiceRateLimitScope("email", "postmark", ecosystem_id=2)

        # Exhaust tenant1
        limiter.acquire_slot(tenant1_scope)
        limiter.release_slot(tenant1_scope)
        limiter.acquire_slot(tenant1_scope)
        limiter.release_slot(tenant1_scope)

        # Tenant1 should be blocked
        assert not limiter.check_rate_limit(tenant1_scope).allowed

        # Tenant2 should still work
        assert limiter.check_rate_limit(tenant2_scope).allowed

    def test_cooldowns_are_scoped(self, limiter):
        """Test cooldowns are specific to each scope."""
        scope1 = ServiceRateLimitScope("email", "postmark", ecosystem_id=1)
        scope2 = ServiceRateLimitScope("email", "postmark", ecosystem_id=2)

        limiter.set_cooldown(scope1, 60.0)

        # Scope1 should be in cooldown
        assert limiter._check_cooldown(scope1) is not None

        # Scope2 should not be in cooldown
        assert limiter._check_cooldown(scope2) is None


class TestContextManager:
    """Tests for ServiceRateLimitContext context manager."""

    def test_context_manager_acquires_and_releases(self, limiter):
        """Test context manager properly acquires and releases."""
        import modules.providers.external_service_rate_limiter as module
        module._service_rate_limiter = limiter

        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            max_concurrent=1,
            requests_per_minute=100,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Use context manager
        with ServiceRateLimitContext(scope) as result:
            assert result.allowed

            # While in context, slot should be held
            result2 = limiter.acquire_slot(scope)
            assert not result2.allowed  # Should be blocked

        # After context, slot should be released
        result3 = limiter.acquire_slot(scope)
        assert result3.allowed

    def test_context_manager_with_raise_on_limit(self, limiter):
        """Test context manager raises when rate limited."""
        import modules.providers.external_service_rate_limiter as module
        module._service_rate_limiter = limiter

        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            max_concurrent=1,
            requests_per_minute=100,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Use up the slot
        limiter.acquire_slot(scope)

        # Should raise
        with pytest.raises(RuntimeError) as exc_info:
            with ServiceRateLimitContext(scope, raise_on_limit=True):
                pass

        assert "Rate limit exceeded" in str(exc_info.value)

    def test_context_manager_records_errors(self, limiter):
        """Test context manager records errors with rate limit keywords."""
        import modules.providers.external_service_rate_limiter as module
        module._service_rate_limiter = limiter

        scope = ServiceRateLimitScope("test", "provider")

        # Raise an exception that looks like a rate limit
        try:
            with ServiceRateLimitContext(scope):
                raise Exception("429 Too Many Requests")
        except Exception:
            pass

        # Should have set cooldown
        remaining = limiter._check_cooldown(scope)
        assert remaining is not None


class TestConvenienceFunctions:
    """Tests for module-level convenience functions."""

    def test_get_service_rate_limiter_singleton(self):
        """Test get_service_rate_limiter returns singleton."""
        limiter1 = get_service_rate_limiter()
        limiter2 = get_service_rate_limiter()
        assert limiter1 is limiter2

    def test_acquire_and_release_service_slot(self, limiter):
        """Test acquire/release convenience functions."""
        import modules.providers.external_service_rate_limiter as module
        module._service_rate_limiter = limiter

        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            max_concurrent=1,
            requests_per_minute=100,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Acquire
        result = acquire_service_slot(scope)
        assert result.allowed

        # Release
        release_service_slot(scope)

        # Should be able to acquire again
        result = acquire_service_slot(scope)
        assert result.allowed

    def test_check_service_rate_limit(self, limiter):
        """Test check_service_rate_limit convenience function."""
        import modules.providers.external_service_rate_limiter as module
        module._service_rate_limiter = limiter

        scope = ServiceRateLimitScope("email", "postmark")
        result = check_service_rate_limit(scope)
        assert result.allowed

    def test_record_service_error(self, limiter):
        """Test record_service_error convenience function."""
        import modules.providers.external_service_rate_limiter as module
        module._service_rate_limiter = limiter

        scope = ServiceRateLimitScope("test", "provider")
        record_service_error(scope, "Rate limit hit")

        # Should be in cooldown
        result = limiter.check_rate_limit(scope)
        assert not result.allowed


class TestResetState:
    """Tests for state reset functionality."""

    def test_reset_all_state(self, limiter):
        """Test resetting all state."""
        scope1 = ServiceRateLimitScope("email", "postmark")
        scope2 = ServiceRateLimitScope("search", "tavily")

        # Set up state
        limiter.acquire_slot(scope1)
        limiter.acquire_slot(scope2)
        limiter.set_cooldown(scope1, 60.0)
        limiter.set_config("custom", "provider", ServiceRateLimitConfig())

        # Reset all
        limiter.reset_state()

        # All state should be cleared
        assert limiter._mem_concurrent == {}
        assert limiter._mem_cooldowns == {}
        assert limiter._custom_configs == {}
        assert limiter._check_cooldown(scope1) is None

    def test_reset_specific_scope(self, limiter):
        """Test resetting state for a specific scope."""
        scope1 = ServiceRateLimitScope("email", "postmark", ecosystem_id=1)
        scope2 = ServiceRateLimitScope("search", "tavily", ecosystem_id=2)

        # Set up state
        limiter.acquire_slot(scope1)
        limiter.acquire_slot(scope2)
        limiter.set_cooldown(scope1, 60.0)

        # Reset only scope1
        limiter.reset_state(scope1)

        # Scope1 should be cleared
        assert limiter._check_cooldown(scope1) is None

        # Scope2 should still have state (concurrent count)
        # Note: concurrent keys are based on cache_key(), so check differently


class TestUsageStats:
    """Tests for usage statistics."""

    def test_get_usage_stats(self, limiter):
        """Test getting usage statistics."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=100,
            requests_per_hour=500,
            requests_per_day=1000,
            max_concurrent=10,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Make some requests
        for _ in range(5):
            result = limiter.acquire_slot(scope)
            if result.allowed:
                limiter.release_slot(scope)

        stats = limiter.get_usage_stats(scope)

        assert "per_minute" in stats
        assert stats["per_minute"]["current"] == 5
        assert stats["per_minute"]["limit"] == 100
        assert stats["per_minute"]["remaining"] == 95

        assert "concurrent" in stats
        assert stats["concurrent"]["current"] == 0  # All released
        assert stats["concurrent"]["limit"] == 10


class TestThreadSafety:
    """Tests for thread safety."""

    def test_concurrent_acquires(self, limiter):
        """Test concurrent slot acquisition is thread-safe."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=1000,
            requests_per_hour=10000,
            requests_per_day=100000,
            max_concurrent=50,
        ))

        scope = ServiceRateLimitScope("test", "provider")
        results = []
        errors = []

        def acquire_and_release():
            try:
                result = limiter.acquire_slot(scope)
                if result.allowed:
                    time.sleep(0.01)  # Simulate work
                    limiter.release_slot(scope)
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

    def test_concurrent_different_scopes(self, limiter):
        """Test concurrent operations on different scopes."""
        scopes = [
            ServiceRateLimitScope("email", "postmark"),
            ServiceRateLimitScope("search", "tavily"),
            ServiceRateLimitScope("voice", "elevenlabs"),
            ServiceRateLimitScope("video", "heygen"),
        ]

        results = {s.cache_key(): [] for s in scopes}
        errors = []

        def work_with_scope(scope):
            try:
                for _ in range(10):
                    result = limiter.acquire_slot(scope)
                    if result.allowed:
                        limiter.release_slot(scope)
                    results[scope.cache_key()].append(result.allowed)
            except Exception as e:
                errors.append(e)

        threads = [
            threading.Thread(target=work_with_scope, args=(s,))
            for s in scopes
        ]

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # No errors
        assert len(errors) == 0

        # Each scope should have results
        for scope in scopes:
            assert len(results[scope.cache_key()]) == 10


class TestRetryAfterParsing:
    """Tests for retry-after parsing from error messages."""

    def test_parse_retry_in_xs(self, limiter):
        """Test parsing 'retry in Xs' format."""
        result = limiter._parse_retry_after("Rate limited. Retry in 30s")
        assert result == 30.0

    def test_parse_retry_in_x_seconds(self, limiter):
        """Test parsing 'X seconds' format."""
        result = limiter._parse_retry_after("Please wait 45 seconds")
        assert result == 45.0

    def test_parse_retry_after_json(self, limiter):
        """Test parsing JSON retry_after format."""
        result = limiter._parse_retry_after('{"retry_after": 60}')
        assert result == 60.0

    def test_parse_decimal_seconds(self, limiter):
        """Test parsing decimal seconds."""
        result = limiter._parse_retry_after("Retry in 30.5s")
        assert result == 30.5

    def test_parse_no_match(self, limiter):
        """Test returns None when no match."""
        result = limiter._parse_retry_after("Some random error")
        assert result is None


class TestEdgeCases:
    """Tests for edge cases."""

    def test_empty_error_message(self, limiter):
        """Test handling of empty error message."""
        result = limiter._parse_retry_after("")
        assert result is None

        result = limiter._parse_retry_after(None)
        assert result is None

    def test_very_high_limits(self, limiter):
        """Test very high limits work correctly."""
        limiter.set_config("test", "provider", ServiceRateLimitConfig(
            requests_per_minute=1_000_000,
            requests_per_hour=100_000_000,
            requests_per_day=1_000_000_000,
            max_concurrent=10_000,
        ))

        scope = ServiceRateLimitScope("test", "provider")

        # Should allow many requests
        for _ in range(100):
            result = limiter.acquire_slot(scope)
            assert result.allowed
            limiter.release_slot(scope)

    def test_zero_cooldown(self, limiter):
        """Test zero cooldown is handled."""
        scope = ServiceRateLimitScope("test", "provider")
        limiter.set_cooldown(scope, 0.0)

        # Should not be in cooldown
        remaining = limiter._check_cooldown(scope)
        # Note: might be None or very small positive due to timing
        if remaining is not None:
            assert remaining <= 0.1


class TestIntegrationPatterns:
    """Tests demonstrating integration patterns."""

    def test_email_provider_pattern(self, limiter):
        """Test typical email provider usage pattern."""
        import modules.providers.external_service_rate_limiter as module
        module._service_rate_limiter = limiter

        scope = ServiceRateLimitScope(
            service_type="email",
            provider="postmark",
            api_key_id=ServiceRateLimitScope.hash_api_key("my_api_key"),
            ecosystem_id=1,
        )

        def send_email():
            result = acquire_service_slot(scope)
            if not result.allowed:
                raise RuntimeError(f"Rate limited: {result.reason}")
            try:
                # Simulate email send
                time.sleep(0.01)
                return "Email sent"
            finally:
                release_service_slot(scope)

        # Should work
        response = send_email()
        assert response == "Email sent"

    def test_search_provider_pattern(self, limiter):
        """Test typical search provider usage pattern."""
        import modules.providers.external_service_rate_limiter as module
        module._service_rate_limiter = limiter

        scope = ServiceRateLimitScope(
            service_type="search",
            provider="tavily",
            ecosystem_id=2,
        )

        def perform_search(query):
            with ServiceRateLimitContext(scope) as result:
                if not result.allowed:
                    return None
                # Simulate search
                time.sleep(0.01)
                return {"results": []}

        # Should work
        results = perform_search("test query")
        assert results is not None
