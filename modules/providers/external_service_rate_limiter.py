"""
External Service Rate Limiter

Unified rate limiting for non-LLM external API calls including:
- Email providers (Postmark, Mailgun, SendGrid)
- Search providers (Tavily, Jina, SearXNG)
- Voice/TTS providers (ElevenLabs)
- Video providers (HeyGen)
- Phone/SMS providers (Twilio)
- Communication providers (Slack)

Features:
- Multi-dimensional rate limiting: by service type, provider, API key, and tenant
- Sliding window algorithm for smooth rate limiting
- Redis-backed for multi-process/container deployments
- In-memory fallback for single-process deployments
- Configurable per-provider with sensible defaults
- Cooldown handling after errors with retry-after parsing

Usage:
    from modules.providers.external_service_rate_limiter import (
        get_service_rate_limiter,
        acquire_service_slot,
        release_service_slot,
        ServiceRateLimitScope,
    )

    # Define scope for rate limiting
    scope = ServiceRateLimitScope(
        service_type="email",
        provider="postmark",
        api_key_id="key_123",  # Optional - for per-key limits
        ecosystem_id=1,  # Optional - for tenant isolation
    )

    # Acquire slot before making call
    result = acquire_service_slot(scope)
    if result.allowed:
        try:
            # Make external API call
            pass
        finally:
            release_service_slot(scope)
"""

from __future__ import annotations

import hashlib
import logging
import os
from modules.redis_url import resolve_redis_url
import re
import time
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any, Tuple

logger = logging.getLogger(__name__)


@dataclass
class ServiceRateLimitConfig:
    """Configuration for a service's rate limits."""
    requests_per_minute: int = 60
    requests_per_hour: int = 1000
    requests_per_day: int = 10000
    max_concurrent: int = 10
    cooldown_on_error: float = 30.0  # Default cooldown when errors occur
    cost_per_request: float = 0.0  # For cost tracking (optional)


@dataclass(frozen=True)
class ServiceRateLimitScope:
    """
    Defines the scope for rate limiting.

    Rate limits can be applied at multiple levels:
    - Global: Just service_type + provider
    - Per API key: + api_key_id (for shared API keys across tenants)
    - Per tenant: + ecosystem_id (for tenant isolation)
    - Per tenant + key: Both api_key_id and ecosystem_id
    """
    service_type: str  # email, search, voice, video, phone, communication
    provider: str  # postmark, tavily, elevenlabs, heygen, twilio, slack
    api_key_id: Optional[str] = None  # Hash of API key for per-key limits
    ecosystem_id: Optional[int] = None  # For tenant isolation

    def cache_key(self) -> str:
        """Generate a unique cache key for this scope."""
        parts = [self.service_type, self.provider]
        if self.api_key_id:
            parts.append(f"key:{self.api_key_id[:16]}")
        if self.ecosystem_id:
            parts.append(f"eco:{self.ecosystem_id}")
        return ":".join(parts)

    @classmethod
    def hash_api_key(cls, api_key: str) -> str:
        """Hash an API key for use in rate limiting without exposing the key."""
        return hashlib.sha256(api_key.encode()).hexdigest()[:32]


# Default rate limit configurations for known services
# These are conservative defaults based on typical API limits
DEFAULT_SERVICE_LIMITS: Dict[Tuple[str, str], ServiceRateLimitConfig] = {
    # Email providers
    ("email", "postmark"): ServiceRateLimitConfig(
        requests_per_minute=100,  # Postmark allows 500/sec but we're conservative
        requests_per_hour=5000,
        requests_per_day=50000,
        max_concurrent=20,
        cooldown_on_error=30.0,
        cost_per_request=0.001,  # ~$1/1000 emails
    ),
    ("email", "mailgun"): ServiceRateLimitConfig(
        requests_per_minute=100,
        requests_per_hour=3000,
        requests_per_day=50000,
        max_concurrent=20,
        cooldown_on_error=30.0,
        cost_per_request=0.0008,
    ),
    ("email", "sendgrid"): ServiceRateLimitConfig(
        requests_per_minute=100,
        requests_per_hour=3000,
        requests_per_day=100000,
        max_concurrent=20,
        cooldown_on_error=30.0,
        cost_per_request=0.001,
    ),
    ("email", "ses"): ServiceRateLimitConfig(
        requests_per_minute=50,  # SES has lower default limits
        requests_per_hour=1000,
        requests_per_day=50000,
        max_concurrent=10,
        cooldown_on_error=60.0,
        cost_per_request=0.0001,
    ),

    # Search providers
    ("search", "tavily"): ServiceRateLimitConfig(
        requests_per_minute=60,  # Paid tier (free is only 10)
        requests_per_hour=1000,
        requests_per_day=10000,
        max_concurrent=10,
        cooldown_on_error=30.0,
        cost_per_request=0.01,
    ),
    ("search", "jina"): ServiceRateLimitConfig(
        requests_per_minute=20,
        requests_per_hour=200,
        requests_per_day=1000,
        max_concurrent=5,
        cooldown_on_error=30.0,
        cost_per_request=0.005,
    ),
    ("search", "searxng"): ServiceRateLimitConfig(
        requests_per_minute=30,  # Depends on instance
        requests_per_hour=500,
        requests_per_day=5000,
        max_concurrent=5,
        cooldown_on_error=30.0,
        cost_per_request=0.0,  # Self-hosted
    ),
    ("search", "serper"): ServiceRateLimitConfig(
        requests_per_minute=50,
        requests_per_hour=1000,
        requests_per_day=2500,  # Free tier
        max_concurrent=10,
        cooldown_on_error=30.0,
        cost_per_request=0.001,
    ),

    # Voice/TTS providers
    ("voice", "elevenlabs"): ServiceRateLimitConfig(
        requests_per_minute=50,  # Paid tier (Starter+); free is very limited
        requests_per_hour=500,
        requests_per_day=5000,
        max_concurrent=10,
        cooldown_on_error=30.0,
        cost_per_request=0.03,  # ~$0.03/1000 chars
    ),
    ("voice", "openai_tts"): ServiceRateLimitConfig(
        requests_per_minute=50,
        requests_per_hour=500,
        requests_per_day=5000,
        max_concurrent=10,
        cooldown_on_error=30.0,
        cost_per_request=0.015,
    ),

    # Video providers
    ("video", "heygen"): ServiceRateLimitConfig(
        requests_per_minute=20,  # Paid tier; still conservative due to cost
        requests_per_hour=100,
        requests_per_day=500,
        max_concurrent=5,
        cooldown_on_error=60.0,
        cost_per_request=0.12,  # ~$0.12/min
    ),

    # Phone/SMS providers
    ("phone", "twilio"): ServiceRateLimitConfig(
        requests_per_minute=100,
        requests_per_hour=1000,
        requests_per_day=10000,
        max_concurrent=20,
        cooldown_on_error=30.0,
        cost_per_request=0.01,  # ~$0.01/SMS
    ),
    ("sms", "twilio"): ServiceRateLimitConfig(
        requests_per_minute=100,
        requests_per_hour=1000,
        requests_per_day=10000,
        max_concurrent=20,
        cooldown_on_error=30.0,
        cost_per_request=0.01,
    ),

    # Communication providers
    ("communication", "slack"): ServiceRateLimitConfig(
        requests_per_minute=50,  # Slack rate limits by tier
        requests_per_hour=1000,
        requests_per_day=10000,
        max_concurrent=10,
        cooldown_on_error=30.0,
        cost_per_request=0.0,
    ),
    ("communication", "discord"): ServiceRateLimitConfig(
        requests_per_minute=30,
        requests_per_hour=500,
        requests_per_day=5000,
        max_concurrent=5,
        cooldown_on_error=60.0,
        cost_per_request=0.0,
    ),

    # Image generation (non-LLM)
    ("image", "stability"): ServiceRateLimitConfig(
        requests_per_minute=10,
        requests_per_hour=100,
        requests_per_day=500,
        max_concurrent=3,
        cooldown_on_error=60.0,
        cost_per_request=0.02,
    ),

    # Federation/peer communication
    ("federation", "peer"): ServiceRateLimitConfig(
        requests_per_minute=30,
        requests_per_hour=500,
        requests_per_day=5000,
        max_concurrent=5,
        cooldown_on_error=60.0,
        cost_per_request=0.0,
    ),

    # Webhook delivery
    ("webhook", "outbound"): ServiceRateLimitConfig(
        requests_per_minute=100,
        requests_per_hour=2000,
        requests_per_day=20000,
        max_concurrent=20,
        cooldown_on_error=30.0,
        cost_per_request=0.0,
    ),
}


@dataclass
class ServiceRateLimitResult:
    """Result of a rate limit check."""
    allowed: bool
    reason: Optional[str] = None
    current_count: int = 0
    limit: int = 0
    remaining: int = 0
    retry_after_seconds: Optional[float] = None
    concurrent_count: int = 0
    max_concurrent: int = 0
    scope: Optional[ServiceRateLimitScope] = None


class ExternalServiceRateLimiter:
    """
    Unified rate limiter for external service API calls.

    Supports multi-dimensional rate limiting by:
    - Service type (email, search, voice, etc.)
    - Provider (postmark, tavily, elevenlabs, etc.)
    - API key (for shared keys)
    - Tenant/ecosystem (for multi-tenant isolation)
    """

    # In-memory storage (process-local)
    _mem_windows: Dict[str, List[float]] = {}
    _mem_concurrent: Dict[str, int] = {}
    _mem_cooldowns: Dict[str, float] = {}
    _mem_lock = threading.Lock()

    # Custom configs (can be updated at runtime)
    _custom_configs: Dict[Tuple[str, str], ServiceRateLimitConfig] = {}

    # Per-tenant config overrides
    _tenant_configs: Dict[Tuple[int, str, str], ServiceRateLimitConfig] = {}

    def __init__(self):
        self._redis_client = None

    def _get_redis_client(self):
        """Get Redis client for distributed rate limiting."""
        if self._redis_client is not None:
            return self._redis_client

        try:
            import redis
            redis_url = resolve_redis_url()
            self._redis_client = redis.from_url(redis_url, decode_responses=True)
            self._redis_client.ping()
            return self._redis_client
        except Exception as e:
            logger.debug(f"Redis not available for service rate limiting: {e}")
            return None

    def get_config(self, scope: ServiceRateLimitScope) -> ServiceRateLimitConfig:
        """Get rate limit config for a scope.

        Priority:
        1. Environment variables (SERVICE_RATE_LIMIT_{TYPE}_{PROVIDER}_RPM, etc.)
        2. Tenant-specific configs
        3. Custom configs
        4. Default configs
        5. Generic fallback
        """
        key = (scope.service_type, scope.provider)

        # Check tenant-specific config first
        if scope.ecosystem_id:
            tenant_key = (scope.ecosystem_id, scope.service_type, scope.provider)
            if tenant_key in self._tenant_configs:
                base_config = self._tenant_configs[tenant_key]
            elif key in self._custom_configs:
                base_config = self._custom_configs[key]
            elif key in DEFAULT_SERVICE_LIMITS:
                base_config = DEFAULT_SERVICE_LIMITS[key]
            else:
                base_config = None
        elif key in self._custom_configs:
            base_config = self._custom_configs[key]
        elif key in DEFAULT_SERVICE_LIMITS:
            base_config = DEFAULT_SERVICE_LIMITS[key]
        else:
            base_config = None

        # Fallback generic config
        if base_config is None:
            base_config = ServiceRateLimitConfig(
                requests_per_minute=30,
                requests_per_hour=500,
                requests_per_day=5000,
                max_concurrent=5,
                cooldown_on_error=60.0,
                cost_per_request=0.0,
            )

        # Apply environment variable overrides
        # Example: SERVICE_RATE_LIMIT_VOICE_ELEVENLABS_RPM=100
        env_prefix = f"SERVICE_RATE_LIMIT_{scope.service_type.upper()}_{scope.provider.upper()}"
        rpm_override = os.getenv(f"{env_prefix}_RPM")
        rph_override = os.getenv(f"{env_prefix}_RPH")
        rpd_override = os.getenv(f"{env_prefix}_RPD")
        concurrent_override = os.getenv(f"{env_prefix}_CONCURRENT")

        if rpm_override or rph_override or rpd_override or concurrent_override:
            return ServiceRateLimitConfig(
                requests_per_minute=int(rpm_override) if rpm_override else base_config.requests_per_minute,
                requests_per_hour=int(rph_override) if rph_override else base_config.requests_per_hour,
                requests_per_day=int(rpd_override) if rpd_override else base_config.requests_per_day,
                max_concurrent=int(concurrent_override) if concurrent_override else base_config.max_concurrent,
                cooldown_on_error=base_config.cooldown_on_error,
                cost_per_request=base_config.cost_per_request,
            )

        return base_config

    def set_config(
        self,
        service_type: str,
        provider: str,
        config: ServiceRateLimitConfig,
        ecosystem_id: Optional[int] = None,
    ) -> None:
        """Set custom rate limit config."""
        if ecosystem_id:
            self._tenant_configs[(ecosystem_id, service_type, provider)] = config
        else:
            self._custom_configs[(service_type, provider)] = config

    def _cache_key(self, scope: ServiceRateLimitScope, suffix: str) -> str:
        """Generate a unique cache key."""
        return f"svc:{scope.cache_key()}:{suffix}"

    def _check_cooldown(self, scope: ServiceRateLimitScope) -> Optional[float]:
        """Check if scope is in cooldown. Returns seconds remaining or None."""
        key = self._cache_key(scope, "cooldown")
        redis_client = self._get_redis_client()
        now = time.time()

        if redis_client:
            try:
                cooldown_until = redis_client.get(key)
                if cooldown_until:
                    remaining = float(cooldown_until) - now
                    if remaining > 0:
                        return remaining
            except Exception:
                pass

        # Check memory fallback
        with self._mem_lock:
            cooldown_until = self._mem_cooldowns.get(key, 0)
            remaining = cooldown_until - now
            if remaining > 0:
                return remaining

        return None

    def set_cooldown(self, scope: ServiceRateLimitScope, seconds: float) -> None:
        """Set a cooldown period for a scope."""
        key = self._cache_key(scope, "cooldown")
        redis_client = self._get_redis_client()
        cooldown_until = time.time() + seconds

        if redis_client:
            try:
                redis_client.setex(key, int(seconds) + 1, str(cooldown_until))
                logger.info(f"Set Redis cooldown for {scope.cache_key()}: {seconds:.1f}s")
            except Exception as e:
                logger.warning(f"Failed to set Redis cooldown: {e}")

        # Always set memory fallback too
        with self._mem_lock:
            self._mem_cooldowns[key] = cooldown_until

    def _check_sliding_window(
        self,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> Tuple[bool, int, Optional[float]]:
        """
        Check rate limit using sliding window.
        Returns (allowed, current_count, retry_after_seconds).
        """
        redis_client = self._get_redis_client()
        if redis_client:
            return self._check_sliding_window_redis(redis_client, key, limit, window_seconds)
        return self._check_sliding_window_memory(key, limit, window_seconds)

    def _check_sliding_window_redis(
        self,
        redis_client,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> Tuple[bool, int, Optional[float]]:
        """Check rate limit using Redis sorted sets."""
        try:
            now = time.time()
            window_start = now - window_seconds

            pipe = redis_client.pipeline()
            pipe.zremrangebyscore(key, 0, window_start)
            pipe.zcard(key)
            results = pipe.execute()
            current_count = results[1]

            if current_count >= limit:
                # Get oldest entry to calculate retry_after
                oldest = redis_client.zrange(key, 0, 0, withscores=True)
                retry_after = None
                if oldest:
                    oldest_time = oldest[0][1]
                    retry_after = window_seconds - (now - oldest_time) + 0.5
                return (False, current_count, retry_after)

            # Add current request
            redis_client.zadd(key, {str(now): now})
            redis_client.expire(key, window_seconds * 2)

            return (True, current_count + 1, None)

        except Exception as e:
            logger.warning(f"Redis sliding window check failed: {e}")
            return self._check_sliding_window_memory(key, limit, window_seconds)

    def _check_sliding_window_memory(
        self,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> Tuple[bool, int, Optional[float]]:
        """Check rate limit using in-memory sliding window."""
        now = time.time()
        window_start = now - window_seconds

        with self._mem_lock:
            if key not in self._mem_windows:
                self._mem_windows[key] = []

            # Remove old entries
            self._mem_windows[key] = [
                ts for ts in self._mem_windows[key]
                if ts > window_start
            ]

            current_count = len(self._mem_windows[key])

            if current_count >= limit:
                retry_after = None
                if self._mem_windows[key]:
                    oldest_time = min(self._mem_windows[key])
                    retry_after = window_seconds - (now - oldest_time) + 0.5
                return (False, current_count, retry_after)

            # Add current request
            self._mem_windows[key].append(now)
            return (True, current_count + 1, None)

    def _get_concurrent_count(self, key: str) -> int:
        """Get concurrent request count."""
        redis_client = self._get_redis_client()
        if redis_client:
            try:
                count = redis_client.get(key)
                return int(count) if count else 0
            except Exception:
                pass
        return self._mem_concurrent.get(key, 0)

    def _increment_concurrent(self, key: str) -> int:
        """Increment concurrent count. Returns new count."""
        redis_client = self._get_redis_client()

        if redis_client:
            try:
                pipe = redis_client.pipeline()
                pipe.incr(key)
                pipe.expire(key, 300)  # 5 min TTL as safety
                result = pipe.execute()
                return result[0]
            except Exception as e:
                logger.warning(f"Redis concurrent increment failed: {e}")

        # Memory fallback
        with self._mem_lock:
            self._mem_concurrent[key] = self._mem_concurrent.get(key, 0) + 1
            return self._mem_concurrent[key]

    def _decrement_concurrent(self, key: str) -> int:
        """Decrement concurrent count. Returns new count."""
        redis_client = self._get_redis_client()

        if redis_client:
            try:
                script = """
                local current = redis.call('GET', KEYS[1])
                if current and tonumber(current) > 0 then
                    return redis.call('DECR', KEYS[1])
                else
                    redis.call('SET', KEYS[1], '0')
                    return 0
                end
                """
                result = redis_client.eval(script, 1, key)
                return int(result)
            except Exception as e:
                logger.warning(f"Redis concurrent decrement failed: {e}")

        # Memory fallback
        with self._mem_lock:
            current = self._mem_concurrent.get(key, 0)
            self._mem_concurrent[key] = max(0, current - 1)
            return self._mem_concurrent[key]

    def check_rate_limit(self, scope: ServiceRateLimitScope) -> ServiceRateLimitResult:
        """
        Check if a service call is allowed based on rate limits.

        Does NOT acquire a slot - use acquire_slot() for that.
        """
        config = self.get_config(scope)

        # Check cooldown first
        cooldown_remaining = self._check_cooldown(scope)
        if cooldown_remaining:
            return ServiceRateLimitResult(
                allowed=False,
                reason="Service in cooldown after error",
                retry_after_seconds=cooldown_remaining,
                limit=config.requests_per_minute,
                remaining=0,
                scope=scope,
            )

        # Check concurrent limit
        concurrent_key = self._cache_key(scope, "concurrent")
        concurrent = self._get_concurrent_count(concurrent_key)
        if concurrent >= config.max_concurrent:
            return ServiceRateLimitResult(
                allowed=False,
                reason=f"Max concurrent requests reached: {concurrent}/{config.max_concurrent}",
                concurrent_count=concurrent,
                max_concurrent=config.max_concurrent,
                retry_after_seconds=2.0,
                scope=scope,
            )

        # Check per-minute limit
        minute_key = self._cache_key(scope, "minute")
        minute_allowed, minute_count, minute_retry = self._check_sliding_window(
            minute_key, config.requests_per_minute, 60
        )
        if not minute_allowed:
            return ServiceRateLimitResult(
                allowed=False,
                reason=f"Per-minute limit exceeded: {minute_count}/{config.requests_per_minute}",
                current_count=minute_count,
                limit=config.requests_per_minute,
                remaining=0,
                retry_after_seconds=minute_retry,
                scope=scope,
            )

        # Check per-hour limit
        hour_key = self._cache_key(scope, "hour")
        hour_allowed, hour_count, hour_retry = self._check_sliding_window(
            hour_key, config.requests_per_hour, 3600
        )
        if not hour_allowed:
            return ServiceRateLimitResult(
                allowed=False,
                reason=f"Per-hour limit exceeded: {hour_count}/{config.requests_per_hour}",
                current_count=hour_count,
                limit=config.requests_per_hour,
                remaining=0,
                retry_after_seconds=hour_retry,
                scope=scope,
            )

        # Check per-day limit
        day_key = self._cache_key(scope, "day")
        day_allowed, day_count, day_retry = self._check_sliding_window(
            day_key, config.requests_per_day, 86400
        )
        if not day_allowed:
            return ServiceRateLimitResult(
                allowed=False,
                reason=f"Per-day limit exceeded: {day_count}/{config.requests_per_day}",
                current_count=day_count,
                limit=config.requests_per_day,
                remaining=0,
                retry_after_seconds=day_retry,
                scope=scope,
            )

        return ServiceRateLimitResult(
            allowed=True,
            current_count=minute_count,
            limit=config.requests_per_minute,
            remaining=config.requests_per_minute - minute_count,
            concurrent_count=concurrent,
            max_concurrent=config.max_concurrent,
            scope=scope,
        )

    def acquire_slot(self, scope: ServiceRateLimitScope) -> ServiceRateLimitResult:
        """
        Acquire a slot for a service call.

        This records the request in sliding windows AND increments
        the concurrent counter. Must be paired with release_slot().
        """
        result = self.check_rate_limit(scope)
        if not result.allowed:
            return result

        # Increment concurrent counter
        concurrent_key = self._cache_key(scope, "concurrent")
        new_concurrent = self._increment_concurrent(concurrent_key)
        result.concurrent_count = new_concurrent

        return result

    def release_slot(self, scope: ServiceRateLimitScope) -> None:
        """Release a slot after a service call completes."""
        concurrent_key = self._cache_key(scope, "concurrent")
        self._decrement_concurrent(concurrent_key)

    def record_error(
        self,
        scope: ServiceRateLimitScope,
        error_message: str,
        retry_after_hint: Optional[float] = None,
    ) -> None:
        """
        Record an error from a service (e.g., 429 rate limit).

        This will set a cooldown period based on the retry-after hint
        or the service's default cooldown.
        """
        config = self.get_config(scope)

        # Try to parse retry-after from error message
        cooldown_seconds = retry_after_hint
        if cooldown_seconds is None:
            cooldown_seconds = self._parse_retry_after(error_message)

        if cooldown_seconds is None:
            cooldown_seconds = config.cooldown_on_error

        # Add buffer
        cooldown_seconds = cooldown_seconds + 2.0

        logger.warning(
            f"Service error for {scope.cache_key()}. Setting cooldown for {cooldown_seconds:.1f}s. "
            f"Error: {error_message[:200]}"
        )

        self.set_cooldown(scope, cooldown_seconds)

    def _parse_retry_after(self, error_message: str) -> Optional[float]:
        """Parse retry-after seconds from error message."""
        msg = (error_message or "").strip()
        if not msg:
            return None

        # Pattern: "retry in Xs" or "retry after X seconds"
        patterns = [
            r"retry\s+(?:in|after)\s+(\d+(?:\.\d+)?)\s*s",
            r"(\d+(?:\.\d+)?)\s*seconds?",
            r'"retry[_-]?after"\s*:\s*["\']?(\d+)',
        ]
        for pattern in patterns:
            m = re.search(pattern, msg, re.IGNORECASE)
            if m:
                try:
                    return float(m.group(1))
                except Exception:
                    continue

        return None

    def reset_state(self, scope: Optional[ServiceRateLimitScope] = None) -> None:
        """
        Reset rate limiter state. Useful for testing.

        Args:
            scope: If specified, only reset state for this scope.
                   If None, reset all state.
        """
        with self._mem_lock:
            if scope:
                cache_prefix = scope.cache_key()
                keys_to_remove = [k for k in self._mem_windows if cache_prefix in k]
                for k in keys_to_remove:
                    del self._mem_windows[k]
                keys_to_remove = [k for k in self._mem_concurrent if cache_prefix in k]
                for k in keys_to_remove:
                    del self._mem_concurrent[k]
                keys_to_remove = [k for k in self._mem_cooldowns if cache_prefix in k]
                for k in keys_to_remove:
                    del self._mem_cooldowns[k]
            else:
                self._mem_windows.clear()
                self._mem_concurrent.clear()
                self._mem_cooldowns.clear()
                self._custom_configs.clear()
                self._tenant_configs.clear()

        # Also clear Redis if available
        redis_client = self._get_redis_client()
        if redis_client:
            try:
                if scope:
                    keys = redis_client.keys(f"svc:*{scope.cache_key()}*")
                else:
                    keys = redis_client.keys("svc:*")
                if keys:
                    redis_client.delete(*keys)
            except Exception:
                pass

    def get_usage_stats(self, scope: ServiceRateLimitScope) -> Dict[str, Any]:
        """Get current usage statistics for a scope."""
        config = self.get_config(scope)

        minute_key = self._cache_key(scope, "minute")
        hour_key = self._cache_key(scope, "hour")
        day_key = self._cache_key(scope, "day")
        concurrent_key = self._cache_key(scope, "concurrent")

        # Get current counts
        with self._mem_lock:
            now = time.time()
            minute_count = len([
                ts for ts in self._mem_windows.get(minute_key, [])
                if ts > now - 60
            ])
            hour_count = len([
                ts for ts in self._mem_windows.get(hour_key, [])
                if ts > now - 3600
            ])
            day_count = len([
                ts for ts in self._mem_windows.get(day_key, [])
                if ts > now - 86400
            ])

        concurrent = self._get_concurrent_count(concurrent_key)
        cooldown = self._check_cooldown(scope)

        return {
            "scope": scope.cache_key(),
            "per_minute": {
                "current": minute_count,
                "limit": config.requests_per_minute,
                "remaining": max(0, config.requests_per_minute - minute_count),
            },
            "per_hour": {
                "current": hour_count,
                "limit": config.requests_per_hour,
                "remaining": max(0, config.requests_per_hour - hour_count),
            },
            "per_day": {
                "current": day_count,
                "limit": config.requests_per_day,
                "remaining": max(0, config.requests_per_day - day_count),
            },
            "concurrent": {
                "current": concurrent,
                "limit": config.max_concurrent,
            },
            "cooldown_remaining_seconds": cooldown,
            "in_cooldown": cooldown is not None and cooldown > 0,
        }

    def get_status(self) -> Dict[str, Any]:
        """
        Get comprehensive rate limiter status for monitoring.

        Returns:
            Dict with overall status including active scopes and cooldowns.
        """
        # Collect info from memory caches
        active_scopes = set()
        scopes_in_cooldown = []

        with self._mem_lock:
            now = time.time()

            # Find active scopes from windows
            for key in self._mem_windows:
                # Extract scope from key like "svc:email:postmark:...:minute"
                parts = key.rsplit(":", 1)
                if len(parts) == 2:
                    scope_key = parts[0]
                    active_scopes.add(scope_key)

            # Find scopes in cooldown
            for key, cooldown_until in self._mem_cooldowns.items():
                if cooldown_until > now:
                    remaining = cooldown_until - now
                    scopes_in_cooldown.append({
                        "scope": key,
                        "remaining_seconds": round(remaining, 1),
                    })

        return {
            "active_scope_count": len(active_scopes),
            "scopes_in_cooldown": scopes_in_cooldown,
            "cooldown_count": len(scopes_in_cooldown),
            "redis_available": self._get_redis_client() is not None,
        }


# Global singleton
_service_rate_limiter: Optional[ExternalServiceRateLimiter] = None
_limiter_lock = threading.Lock()


def get_service_rate_limiter() -> ExternalServiceRateLimiter:
    """Get the global service rate limiter instance."""
    global _service_rate_limiter
    if _service_rate_limiter is None:
        with _limiter_lock:
            if _service_rate_limiter is None:
                _service_rate_limiter = ExternalServiceRateLimiter()
    return _service_rate_limiter


# Alias for consistency with llm_rate_limiter naming
get_external_rate_limiter = get_service_rate_limiter


def acquire_service_slot(scope: ServiceRateLimitScope) -> ServiceRateLimitResult:
    """Convenience function to acquire a slot for a service call."""
    return get_service_rate_limiter().acquire_slot(scope)


def release_service_slot(scope: ServiceRateLimitScope) -> None:
    """Convenience function to release a slot after a service call."""
    get_service_rate_limiter().release_slot(scope)


def check_service_rate_limit(scope: ServiceRateLimitScope) -> ServiceRateLimitResult:
    """Convenience function to check rate limit without acquiring."""
    return get_service_rate_limiter().check_rate_limit(scope)


def record_service_error(
    scope: ServiceRateLimitScope,
    error_message: str,
    retry_after_hint: Optional[float] = None,
) -> None:
    """Convenience function to record a service error."""
    get_service_rate_limiter().record_error(scope, error_message, retry_after_hint)


# Context manager for clean acquire/release pattern
class ServiceRateLimitContext:
    """
    Context manager for rate-limited service calls.

    Usage:
        scope = ServiceRateLimitScope("email", "postmark", ecosystem_id=1)
        with ServiceRateLimitContext(scope) as result:
            if result.allowed:
                # Make API call
                pass
    """

    def __init__(self, scope: ServiceRateLimitScope, raise_on_limit: bool = False):
        self.scope = scope
        self.raise_on_limit = raise_on_limit
        self.result: Optional[ServiceRateLimitResult] = None
        self._acquired = False

    def __enter__(self) -> ServiceRateLimitResult:
        self.result = acquire_service_slot(self.scope)
        self._acquired = self.result.allowed

        if self.raise_on_limit and not self.result.allowed:
            raise RuntimeError(
                f"Rate limit exceeded for {self.scope.cache_key()}: {self.result.reason}"
            )

        return self.result

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._acquired:
            release_service_slot(self.scope)

        # Record error if exception occurred
        if exc_val is not None and self._acquired:
            error_msg = str(exc_val)
            if "429" in error_msg or "rate" in error_msg.lower():
                record_service_error(self.scope, error_msg)

        return False  # Don't suppress exceptions
