"""
Unit tests for Rate Limiting

Tests:
- RateLimit configuration
- Rate limit enforcement
- Redis and in-memory fallback
"""

import pytest
from unittest.mock import MagicMock, patch
import time

from modules.auth.rate_limiter import RateLimit, enforce_rate_limit, _mem_counters


class TestRateLimit:
    """Test RateLimit dataclass."""

    def test_rate_limit_creation(self):
        """Test creating a rate limit configuration."""
        limit = RateLimit(limit=10, window_seconds=60)

        assert limit.limit == 10
        assert limit.window_seconds == 60

    def test_rate_limit_immutable(self):
        """Test that RateLimit is immutable (frozen)."""
        limit = RateLimit(limit=10, window_seconds=60)

        with pytest.raises(AttributeError):
            limit.limit = 20  # type: ignore

    def test_rate_limit_hashable(self):
        """Test that RateLimit is hashable (can be used in sets/dicts)."""
        limit1 = RateLimit(limit=10, window_seconds=60)
        limit2 = RateLimit(limit=10, window_seconds=60)
        limit3 = RateLimit(limit=5, window_seconds=30)

        # Same values should be equal
        assert limit1 == limit2
        # Different values should not be equal
        assert limit1 != limit3
        # Should be hashable
        limits = {limit1, limit2, limit3}
        assert len(limits) == 2  # limit1 and limit2 are duplicates


class TestEnforceRateLimit:
    """Test enforce_rate_limit function."""

    def setup_method(self):
        """Clear in-memory counters before each test."""
        _mem_counters.clear()

    def test_first_request_allowed(self):
        """Test first request is allowed."""
        rl = RateLimit(limit=5, window_seconds=60)

        # Should not raise
        with patch("modules.auth.rate_limiter._try_redis_incr", return_value=None):
            enforce_rate_limit("test_key", rl)

    def test_requests_under_limit_allowed(self):
        """Test requests under limit are allowed."""
        rl = RateLimit(limit=5, window_seconds=60)

        with patch("modules.auth.rate_limiter._try_redis_incr", return_value=None):
            # Make 5 requests (at limit)
            for _ in range(5):
                enforce_rate_limit("test_under_limit", rl)

    def test_requests_over_limit_rejected(self):
        """Test requests over limit raise HTTPException."""
        from fastapi import HTTPException

        rl = RateLimit(limit=3, window_seconds=60)

        with patch("modules.auth.rate_limiter._try_redis_incr", return_value=None):
            # Make requests up to limit
            for _ in range(3):
                enforce_rate_limit("test_over_limit", rl)

            # Next request should fail
            with pytest.raises(HTTPException) as exc_info:
                enforce_rate_limit("test_over_limit", rl)

            assert exc_info.value.status_code == 429
            assert "too many requests" in exc_info.value.detail.lower()

    def test_different_keys_independent(self):
        """Test different keys are tracked independently."""
        rl = RateLimit(limit=2, window_seconds=60)

        with patch("modules.auth.rate_limiter._try_redis_incr", return_value=None):
            # Key 1: 2 requests (at limit)
            enforce_rate_limit("key1", rl)
            enforce_rate_limit("key1", rl)

            # Key 2: should still be allowed
            enforce_rate_limit("key2", rl)
            enforce_rate_limit("key2", rl)

    def test_redis_integration(self):
        """Test Redis integration when available."""
        rl = RateLimit(limit=5, window_seconds=60)

        # Simulate Redis returning count under limit
        with patch("modules.auth.rate_limiter._try_redis_incr", return_value=3):
            enforce_rate_limit("redis_test", rl)  # Should pass

        # Simulate Redis returning count over limit
        from fastapi import HTTPException

        with patch("modules.auth.rate_limiter._try_redis_incr", return_value=6):
            with pytest.raises(HTTPException) as exc_info:
                enforce_rate_limit("redis_test", rl)
            assert exc_info.value.status_code == 429

    def test_redis_fallback_to_memory(self):
        """Test fallback to memory when Redis unavailable."""
        rl = RateLimit(limit=2, window_seconds=60)

        # Redis returns None (unavailable)
        with patch("modules.auth.rate_limiter._try_redis_incr", return_value=None):
            enforce_rate_limit("fallback_test", rl)
            enforce_rate_limit("fallback_test", rl)

            # Verify in-memory counter was used
            # The key format includes bucket, so check any key with our prefix
            matching_keys = [k for k in _mem_counters.keys() if k[0] == "fallback_test"]
            assert len(matching_keys) == 1
            assert _mem_counters[matching_keys[0]] == 2


class TestOAuthRateLimits:
    """Test OAuth-specific rate limits."""

    def test_sso_auth_rate_limit_config(self):
        """Test SSO auth rate limit is configured correctly."""
        from modules.api.sso import RL_SSO_AUTH

        assert RL_SSO_AUTH.limit == 20
        assert RL_SSO_AUTH.window_seconds == 60

    def test_sso_callback_rate_limit_config(self):
        """Test SSO callback rate limit is configured correctly."""
        from modules.api.sso import RL_SSO_CALLBACK

        assert RL_SSO_CALLBACK.limit == 10
        assert RL_SSO_CALLBACK.window_seconds == 60


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
