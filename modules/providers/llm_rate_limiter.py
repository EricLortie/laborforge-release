"""
LLM Provider Rate Limiter

Provider-agnostic rate limiting for LLM API calls using sliding window algorithm.
Supports any LLM provider (OpenRouter, OpenAI, Anthropic, Google, etc.) with configurable limits.

Features:
- Provider-agnostic: Works with any provider, not locked to a single one
- Sliding window algorithm for smooth rate limiting
- Redis-backed for multi-process/container deployments
- In-memory fallback for single-process deployments
- Configurable per-provider rate limits
- Respects retry-after hints from provider errors
- Token bucket for concurrent request limiting
- Health-aware adaptive limits: Reduces limits when provider circuit breaker is open/degraded
- Per-ecosystem fair queuing: Prevents larger ecosystems from starving smaller ones

Health-Aware Rate Limiting (Week 2 Improvement 2.1):
- Integrates with ProviderCircuitBreaker to detect provider health
- When provider is "unhealthy" (circuit open): Blocks all requests
- When provider is "degraded" (circuit half_open): Reduces limits to 50%
- When provider is "healthy" (circuit closed): Full limits apply
- Health status is cached for 5 seconds to avoid excessive DB queries
- RateLimitResult includes provider_health and effective_limit_multiplier fields

Per-Ecosystem Fair Queuing (Week 2 Improvement 2.2):
- Tracks concurrent usage per ecosystem when global limit is under pressure
- When global concurrent usage exceeds 50%, fair queuing kicks in
- Each ecosystem gets a fair share: min(base_share, MAX_SHARE * global_limit)
- Prevents any single ecosystem from consuming > 50% of global slots
- Minimum 1 slot guaranteed per ecosystem even under pressure
- Configurable via env vars: LLM_FAIR_QUEUE_ENABLED, LLM_FAIR_QUEUE_MAX_SHARE

Usage:
    from modules.providers.llm_rate_limiter import (
        get_llm_rate_limiter,
        acquire_llm_slot,
        release_llm_slot,
        wait_for_llm_slot,
    )

    # Check before making a call (includes health check)
    result = get_llm_rate_limiter().check_rate_limit("openrouter")
    if not result.allowed:
        if result.provider_health == "unhealthy":
            # Provider circuit is open, wait longer
            time.sleep(30)
        else:
            time.sleep(result.retry_after_seconds or 5)

    # Or use the convenience function with automatic waiting
    wait_for_llm_slot("openrouter", timeout=60)
    try:
        # Make LLM call
        pass
    finally:
        release_llm_slot("openrouter")
"""

from __future__ import annotations

import logging
import os
from modules.redis_url import resolve_redis_url
import time
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Dict, Optional, Any

logger = logging.getLogger(__name__)


@dataclass
class ProviderRateLimitConfig:
    """Configuration for a provider's rate limits."""
    requests_per_minute: int = 60
    requests_per_hour: int = 1000
    max_concurrent: int = 10
    cooldown_on_429: float = 60.0  # Default cooldown when rate limited


# Global concurrent limit across ALL providers (prevents cost overruns)
# This is a hard cap regardless of individual provider limits
# Set via LLM_GLOBAL_MAX_CONCURRENT env var
GLOBAL_MAX_CONCURRENT = int(os.getenv("LLM_GLOBAL_MAX_CONCURRENT", "8"))

_PHASE_INDEX = {"seed": 0, "vectorize": 1, "onboard": 2, "summarize": 3, "active": 4}


def _profile_clamped_global_cap() -> int:
    """Clamp the cross-provider concurrent cap to the active concurrency profile.

    ``GLOBAL_MAX_CONCURRENT`` (default 8) is a cost-overrun guard sized for cloud fan-out. On a slow
    local stack the concurrency profile is the authoritative capacity signal: ``conservative`` means
    a single serial GPU (``llm_semaphore_limit=1``), so admitting 8 calls just builds a deep backend
    queue that the door-wait can't outlast. Clamp to the profile's limit so local admits to its real
    capacity while cloud/production (limit >= 8) keep the generous cap unchanged. Floor of 1.
    """
    cap = GLOBAL_MAX_CONCURRENT
    try:
        from modules.concurrency_config import get_concurrency_config

        limit = get_concurrency_config().llm_semaphore_limit
        if limit and int(limit) > 0:
            cap = min(cap, max(1, int(limit)))
    except Exception:
        pass
    return cap


def _global_concurrent_cap(provider_key: str, ecosystem_id: Optional[int] = None) -> int:
    """Global concurrent cap for a provider — profile-clamped, with launch-vectorize reservation.

    Embeddings keep the full pool (they're fast and burst during vectorize). Chat/completion is
    clamped to the active concurrency profile (see ``_profile_clamped_global_cap``) so a serial
    local backend isn't over-admitted.
    """
    if str(provider_key).endswith(":embeddings"):
        return GLOBAL_MAX_CONCURRENT
    base_cap = _profile_clamped_global_cap()
    try:
        from modules.database import SessionLocal
        from modules.launch.convergence_policy import (
            get_convergence_config,
            get_ecosystem_convergence_phase,
            get_platform_convergence_phase,
        )

        db = SessionLocal()
        try:
            phase = get_platform_convergence_phase(db)
            if ecosystem_id is not None:
                eco_phase = get_ecosystem_convergence_phase(db, ecosystem_id)
                if eco_phase and _PHASE_INDEX.get(eco_phase, 4) < _PHASE_INDEX.get(phase, 4):
                    phase = eco_phase
            if phase == "vectorize":
                reserved = int(
                    get_convergence_config(db, ecosystem_id).get("reserved_embedding_slots") or 0
                )
                if reserved > 0:
                    return max(1, base_cap - reserved)
        finally:
            db.close()
    except Exception:
        pass
    return base_cap

# Fair queuing configuration (Week 2 - Per-Ecosystem Fair Queuing)
# When global limit is under pressure, distribute slots fairly across ecosystems
FAIR_QUEUE_ENABLED = os.getenv("LLM_FAIR_QUEUE_ENABLED", "true").lower() == "true"
# Minimum guaranteed slots per ecosystem (even under pressure)
FAIR_QUEUE_MIN_SLOTS_PER_ECOSYSTEM = int(os.getenv("LLM_FAIR_QUEUE_MIN_SLOTS", "1"))
# Maximum share any single ecosystem can take (e.g., 0.5 = 50% of global limit)
FAIR_QUEUE_MAX_ECOSYSTEM_SHARE = float(os.getenv("LLM_FAIR_QUEUE_MAX_SHARE", "0.5"))
# TTL for ecosystem activity tracking (seconds)
FAIR_QUEUE_ACTIVITY_TTL = int(os.getenv("LLM_FAIR_QUEUE_ACTIVITY_TTL", "300"))  # 5 minutes


# Default rate limit configurations for known providers
# These are conservative defaults - actual limits may be higher
# Override via environment variables: LLM_RATE_LIMIT_{PROVIDER}_RPM (e.g., LLM_RATE_LIMIT_OPENROUTER_RPM=500)
DEFAULT_PROVIDER_LIMITS: Dict[str, ProviderRateLimitConfig] = {
    # OpenRouter - paid accounts get 200-500+ req/min, free tier is 20.
    # Note: get_provider_config strips ":" before lookup, so this bucket
    # is shared by `openrouter`, `openrouter:embeddings`, and any other
    # `openrouter:*` modality key. Post-reset RAG indexing + Mem audit +
    # normal chat all compete here — the previous 60/8 defaults made our
    # own limiter the dominant source of "rate limit" errors (47/79 in
    # one sample window) before openrouter ever pushed back. These
    # defaults assume a paid key; override per env if running on free
    # tier with `LLM_RATE_LIMIT_OPENROUTER_RPM=20`.
    "openrouter": ProviderRateLimitConfig(
        requests_per_minute=300,
        requests_per_hour=10000,
        max_concurrent=20,
        cooldown_on_429=30.0,
    ),
    # Paid API providers - more generous defaults
    "openai": ProviderRateLimitConfig(
        requests_per_minute=60,
        requests_per_hour=3000,
        max_concurrent=10,
        cooldown_on_429=30.0,
    ),
    "anthropic": ProviderRateLimitConfig(
        requests_per_minute=60,
        requests_per_hour=3000,
        max_concurrent=10,
        cooldown_on_429=30.0,
    ),
    "google": ProviderRateLimitConfig(
        requests_per_minute=30,
        requests_per_hour=1500,
        max_concurrent=5,
        cooldown_on_429=60.0,
    ),
    "gemini": ProviderRateLimitConfig(
        requests_per_minute=30,
        requests_per_hour=1500,
        max_concurrent=5,
        cooldown_on_429=60.0,
    ),
    "mistral": ProviderRateLimitConfig(
        requests_per_minute=30,
        requests_per_hour=1000,
        max_concurrent=5,
        cooldown_on_429=30.0,
    ),
    "cohere": ProviderRateLimitConfig(
        requests_per_minute=40,
        requests_per_hour=2000,
        max_concurrent=5,
        cooldown_on_429=30.0,
    ),
    "groq": ProviderRateLimitConfig(
        requests_per_minute=30,
        requests_per_hour=500,
        max_concurrent=5,
        cooldown_on_429=60.0,
    ),
    "together": ProviderRateLimitConfig(
        requests_per_minute=40,
        requests_per_hour=2000,
        max_concurrent=8,
        cooldown_on_429=30.0,
    ),
    "perplexity": ProviderRateLimitConfig(
        requests_per_minute=20,
        requests_per_hour=500,
        max_concurrent=3,
        cooldown_on_429=60.0,
    ),
    "deepseek": ProviderRateLimitConfig(
        requests_per_minute=30,
        requests_per_hour=1000,
        max_concurrent=5,
        cooldown_on_429=30.0,
    ),
    "huggingface": ProviderRateLimitConfig(
        requests_per_minute=10,
        requests_per_hour=100,
        max_concurrent=2,
        cooldown_on_429=120.0,
    ),
    "ollama": ProviderRateLimitConfig(
        # Local server: ollama itself queues requests serially per-model on the
        # GPU, so this cap is really a *gate* in front of ollama's own queue.
        # When it was set to 2, concurrent turns timed out at our gate before
        # ollama ever served them — operators saw "empty response" mid-stream
        # instead of "slow response". 10 lets ollama do the serialization
        # while we stop dropping turns at the door.
        requests_per_minute=1000,
        requests_per_hour=10000,
        max_concurrent=10,
        cooldown_on_429=5.0,
    ),
}


# LiteLLM-style provider suffixes that should map back to a single underlying
# provider bucket. Without this, `ollama_chat` (LiteLLM's tool-aware ollama
# transport) falls through to the generic 5-concurrent fallback instead of
# inheriting the `ollama` config — and any per-provider overrides set via
# LLM_RATE_LIMIT_OLLAMA_* env vars miss it entirely.
_LITELLM_PROVIDER_SUFFIXES = (
    "_chat",
    "_chat_completion",
    "_completion",
    "_embedding",
    "_embeddings",
    "_text",
    "_responses",
)


def _strip_litellm_suffix(provider: str) -> str:
    """Strip LiteLLM transport suffixes so `<base>_chat` rate-limits as `<base>`."""
    for suffix in _LITELLM_PROVIDER_SUFFIXES:
        if provider.endswith(suffix) and len(provider) > len(suffix):
            return provider[: -len(suffix)]
    return provider


@dataclass
class RateLimitResult:
    """Result of a rate limit check."""
    allowed: bool
    reason: Optional[str] = None
    current_count: int = 0
    limit: int = 0
    remaining: int = 0
    retry_after_seconds: Optional[float] = None
    concurrent_count: int = 0
    max_concurrent: int = 0
    provider_health: str = "healthy"  # healthy, degraded, unhealthy
    effective_limit_multiplier: float = 1.0  # Applied multiplier based on health


# Health-based rate limit multipliers
# When provider circuit is open/half_open, reduce limits to prevent cascading failures
HEALTH_RATE_MULTIPLIERS = {
    "healthy": 1.0,      # Full limits (circuit closed)
    "degraded": 0.5,     # Half limits (circuit half_open, testing recovery)
    "unhealthy": 0.0,    # Block all requests (circuit open)
}


class LLMRateLimiter:
    """
    Provider-agnostic rate limiter for LLM API calls.

    Uses sliding window for requests-per-minute/hour limits and
    a semaphore-like counter for concurrent request limits.
    """

    # In-memory storage (process-local)
    _mem_windows: Dict[str, list] = {}
    _mem_concurrent: Dict[str, int] = {}
    _mem_cooldowns: Dict[str, float] = {}  # provider -> cooldown_until_timestamp
    _mem_lock = threading.Lock()

    # Custom provider configs (can be updated at runtime)
    _custom_configs: Dict[str, ProviderRateLimitConfig] = {}

    def __init__(self):
        self._redis_client = None
        self._health_cache: Dict[str, tuple] = {}  # provider -> (health_status, cache_time)
        self._health_cache_ttl = 5.0  # Cache health status for 5 seconds

    def _get_provider_health(self, provider: str) -> str:
        """
        Get provider health status based on circuit breaker state.

        Returns:
            "healthy" - Circuit closed, provider operating normally
            "degraded" - Circuit half_open, testing recovery
            "unhealthy" - Circuit open, provider is down
        """
        # ProviderCircuitBreaker rows are keyed by BASE provider
        # ("openrouter"), but callers pass modality buckets
        # ("openrouter:embeddings") and LiteLLM transport variants
        # ("openrouter_chat"). Resolve to the canonical bucket first or an
        # open circuit is invisible to every suffixed caller — during the
        # June 2026 zero-credit launch this miss made embedding calls
        # re-pay a doomed provider round-trip on every single call instead
        # of fail-fasting in wait_for_llm_slot.
        provider = self._bucket(provider)

        # Check cache first to avoid DB queries on every rate limit check
        now = time.time()
        if provider in self._health_cache:
            cached_health, cache_time = self._health_cache[provider]
            if now - cache_time < self._health_cache_ttl:
                return cached_health

        health_status = "healthy"
        try:
            from modules.database import SessionLocal
            from modules.models import ProviderCircuitBreaker

            db = SessionLocal()
            try:
                # Check for provider-level circuit breaker (model=None)
                circuit = db.query(ProviderCircuitBreaker).filter(
                    ProviderCircuitBreaker.provider == provider,
                    ProviderCircuitBreaker.model.is_(None),
                    ProviderCircuitBreaker.ecosystem_id.is_(None),
                ).first()

                if circuit:
                    if circuit.state == "open":
                        health_status = "unhealthy"
                    elif circuit.state == "half_open":
                        health_status = "degraded"
                    # closed = healthy (default)

                # If no provider-level circuit, check if majority of model circuits are open
                if health_status == "healthy":
                    model_circuits = db.query(ProviderCircuitBreaker).filter(
                        ProviderCircuitBreaker.provider == provider,
                        ProviderCircuitBreaker.model.isnot(None),
                        ProviderCircuitBreaker.state.in_(["open", "half_open"]),
                    ).count()

                    if model_circuits >= 3:  # Multiple models having issues
                        health_status = "degraded"
            finally:
                db.close()
        except Exception as e:
            logger.debug(f"Failed to check provider health for {provider}: {e}")
            # Default to healthy on error to avoid blocking all requests

        # Cache the result
        self._health_cache[provider] = (health_status, now)
        return health_status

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
            logger.debug(f"Redis not available for LLM rate limiting: {e}")
            return None

    def get_provider_config(self, provider: str) -> ProviderRateLimitConfig:
        """Get rate limit config for a provider.

        Priority:
        1. Environment variables (LLM_RATE_LIMIT_{PROVIDER}_RPM, _RPH, _CONCURRENT)
        2. Custom configs set via set_provider_config()
        3. Default configs in DEFAULT_PROVIDER_LIMITS
        4. Generic fallback
        """
        raw = str(provider or "")
        # `<base>:<modality>` (existing convention) and `<base>_chat` (LiteLLM)
        # both have to resolve back to the same `<base>` config bucket.
        colon_base = raw.split(":", 1)[0]
        base_provider = _strip_litellm_suffix(colon_base)

        # Check custom configs first
        if provider in self._custom_configs:
            base_config = self._custom_configs[provider]
        elif base_provider in self._custom_configs:
            base_config = self._custom_configs[base_provider]
        elif provider in DEFAULT_PROVIDER_LIMITS:
            base_config = DEFAULT_PROVIDER_LIMITS[provider]
        elif base_provider in DEFAULT_PROVIDER_LIMITS:
            base_config = DEFAULT_PROVIDER_LIMITS[base_provider]
        else:
            # Generic config for unknown providers
            base_config = ProviderRateLimitConfig(
                requests_per_minute=30,
                requests_per_hour=500,
                max_concurrent=5,
                cooldown_on_429=60.0,
            )

        # Apply environment variable overrides
        # Example: LLM_RATE_LIMIT_OPENROUTER_RPM=500
        env_provider = provider.upper().replace(":", "_")
        env_base_provider = base_provider.upper().replace(":", "_")
        env_prefix = f"LLM_RATE_LIMIT_{env_provider}"
        base_env_prefix = f"LLM_RATE_LIMIT_{env_base_provider}"
        rpm_override = os.getenv(f"{env_prefix}_RPM")
        rph_override = os.getenv(f"{env_prefix}_RPH")
        concurrent_override = os.getenv(f"{env_prefix}_CONCURRENT")
        if not (rpm_override or rph_override or concurrent_override):
            rpm_override = os.getenv(f"{base_env_prefix}_RPM")
            rph_override = os.getenv(f"{base_env_prefix}_RPH")
            concurrent_override = os.getenv(f"{base_env_prefix}_CONCURRENT")

        if rpm_override or rph_override or concurrent_override:
            return ProviderRateLimitConfig(
                requests_per_minute=int(rpm_override) if rpm_override else base_config.requests_per_minute,
                requests_per_hour=int(rph_override) if rph_override else base_config.requests_per_hour,
                max_concurrent=int(concurrent_override) if concurrent_override else base_config.max_concurrent,
                cooldown_on_429=base_config.cooldown_on_429,
            )

        return base_config

    def set_provider_config(self, provider: str, config: ProviderRateLimitConfig) -> None:
        """Set custom rate limit config for a provider."""
        self._custom_configs[provider] = config

    def reset_state(self, provider: Optional[str] = None) -> None:
        """
        Reset rate limiter state. Useful for testing.

        Args:
            provider: If specified, only reset state for this provider.
                     If None, reset all state.
        """
        bucket = self._bucket(provider) if provider else None
        with self._mem_lock:
            if provider:
                # Reset specific provider (match both raw name and canonical bucket)
                needles = {provider, bucket}
                keys_to_remove = [
                    k for k in self._mem_windows
                    if any(n and n in k for n in needles)
                ]
                for k in keys_to_remove:
                    del self._mem_windows[k]
                for n in needles:
                    if n:
                        self._mem_concurrent.pop(n, None)
                        self._mem_cooldowns.pop(n, None)
                        self._custom_configs.pop(n, None)
            else:
                # Reset all
                self._mem_windows.clear()
                self._mem_concurrent.clear()
                self._mem_cooldowns.clear()
                self._custom_configs.clear()

        # Also clear Redis if available
        redis_client = self._get_redis_client()
        if redis_client:
            try:
                if provider:
                    keys: list = []
                    for needle in {provider, bucket}:
                        if not needle:
                            continue
                        keys.extend(redis_client.keys(f"llm:*:{needle}*"))
                else:
                    keys = redis_client.keys("llm:*")
                if keys:
                    redis_client.delete(*keys)
            except Exception:
                pass

    def _bucket(self, provider: str) -> str:
        """Canonical bucket name shared by all LiteLLM/colon variants of a provider."""
        return _strip_litellm_suffix(str(provider or "").split(":", 1)[0]) or str(provider or "")

    def _window_key(self, provider: str, window_type: str) -> str:
        """Generate a unique key for the sliding window."""
        return f"llm:rate:{self._bucket(provider)}:{window_type}"

    def _concurrent_key(self, provider: str) -> str:
        """Generate key for concurrent request counter."""
        return f"llm:concurrent:{self._bucket(provider)}"

    def _cooldown_key(self, provider: str) -> str:
        """Generate key for cooldown timestamp."""
        return f"llm:cooldown:{self._bucket(provider)}"

    def _check_cooldown(self, provider: str) -> Optional[float]:
        """Check if provider is in cooldown. Returns seconds remaining or None."""
        redis_client = self._get_redis_client()
        now = time.time()

        if redis_client:
            try:
                cooldown_until = redis_client.get(self._cooldown_key(provider))
                if cooldown_until:
                    remaining = float(cooldown_until) - now
                    if remaining > 0:
                        return remaining
            except Exception:
                pass

        # Check memory fallback
        with self._mem_lock:
            cooldown_until = self._mem_cooldowns.get(self._bucket(provider), 0)
            remaining = cooldown_until - now
            if remaining > 0:
                return remaining

        return None

    def set_cooldown(self, provider: str, seconds: float) -> None:
        """Set a cooldown period for a provider (e.g., after receiving 429)."""
        redis_client = self._get_redis_client()
        cooldown_until = time.time() + seconds

        if redis_client:
            try:
                redis_client.setex(
                    self._cooldown_key(provider),
                    int(seconds) + 1,
                    str(cooldown_until)
                )
                logger.info(f"Set Redis cooldown for {provider}: {seconds:.1f}s")
            except Exception as e:
                logger.warning(f"Failed to set Redis cooldown: {e}")

        # Always set memory fallback too
        with self._mem_lock:
            self._mem_cooldowns[self._bucket(provider)] = cooldown_until
            logger.info(f"Set memory cooldown for {provider}: {seconds:.1f}s")

    def _check_sliding_window_redis(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        record: bool = True,
    ) -> tuple[bool, int, Optional[float]]:
        """
        Check rate limit using Redis sorted sets.
        Returns (allowed, current_count, retry_after_seconds).

        Args:
            key: Redis key for the sliding window
            limit: Maximum requests allowed in window
            window_seconds: Window size in seconds
            record: If True, add a new entry when allowed. If False, just check (read-only).
        """
        redis_client = self._get_redis_client()
        if not redis_client:
            return self._check_sliding_window_memory(key, limit, window_seconds, record=record)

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

            # Add current request only if recording
            if record:
                redis_client.zadd(key, {str(now): now})
                redis_client.expire(key, window_seconds * 2)
                return (True, current_count + 1, None)
            else:
                return (True, current_count, None)

        except Exception as e:
            logger.warning(f"Redis sliding window check failed: {e}")
            return self._check_sliding_window_memory(key, limit, window_seconds, record=record)

    def _check_sliding_window_memory(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        record: bool = True,
    ) -> tuple[bool, int, Optional[float]]:
        """
        Check rate limit using in-memory sliding window.
        Returns (allowed, current_count, retry_after_seconds).

        Args:
            record: If True, add a new entry when allowed. If False, just check (read-only).
        """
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
                # Calculate retry_after from oldest entry
                retry_after = None
                if self._mem_windows[key]:
                    oldest_time = min(self._mem_windows[key])
                    retry_after = window_seconds - (now - oldest_time) + 0.5
                return (False, current_count, retry_after)

            # Add current request only if recording
            if record:
                self._mem_windows[key].append(now)
                return (True, current_count + 1, None)
            else:
                return (True, current_count, None)

    def _get_concurrent_count_redis(self, provider: str) -> int:
        """Get concurrent request count from Redis."""
        redis_client = self._get_redis_client()

        # Handle special __global__ key
        if provider == "__global__":
            key = "llm:concurrent:__global__"
        else:
            key = self._concurrent_key(provider)

        if redis_client:
            try:
                count = redis_client.get(key)
                return int(count) if count else 0
            except Exception:
                pass

        return self._mem_concurrent.get(self._bucket(provider) if provider != "__global__" else "__global__", 0)

    def _get_ecosystem_concurrent_count(self, ecosystem_id: int) -> int:
        """Get concurrent request count for a specific ecosystem."""
        redis_client = self._get_redis_client()
        key = f"llm:concurrent:ecosystem:{ecosystem_id}"

        if redis_client:
            try:
                count = redis_client.get(key)
                return int(count) if count else 0
            except Exception:
                pass

        return self._mem_concurrent.get(f"ecosystem:{ecosystem_id}", 0)

    def _get_active_ecosystems(self) -> list[int]:
        """Get list of ecosystems with recent activity (within TTL)."""
        redis_client = self._get_redis_client()

        if redis_client:
            try:
                # Scan for ecosystem concurrent keys
                keys = redis_client.keys("llm:concurrent:ecosystem:*")
                ecosystems = []
                for key in keys:
                    key_str = key.decode() if isinstance(key, bytes) else key
                    eco_id = int(key_str.split(":")[-1])
                    ecosystems.append(eco_id)
                return ecosystems
            except Exception:
                pass

        # Memory fallback
        return [
            int(k.split(":")[-1])
            for k in self._mem_concurrent.keys()
            if isinstance(k, str) and k.startswith("ecosystem:")
        ]

    def _calculate_ecosystem_fair_share(self, ecosystem_id: int) -> int:
        """
        Calculate fair share of global limit for an ecosystem.

        Uses weighted fair queuing:
        - Each active ecosystem gets at least MIN_SLOTS
        - No ecosystem can exceed MAX_SHARE of global limit
        - Remaining slots distributed equally among active ecosystems
        """
        if not FAIR_QUEUE_ENABLED:
            return GLOBAL_MAX_CONCURRENT  # No fairness limit

        active_ecosystems = self._get_active_ecosystems()
        num_active = max(1, len(active_ecosystems))

        # Calculate base fair share
        base_share = GLOBAL_MAX_CONCURRENT // num_active

        # Apply minimum and maximum constraints
        min_slots = FAIR_QUEUE_MIN_SLOTS_PER_ECOSYSTEM
        max_slots = int(GLOBAL_MAX_CONCURRENT * FAIR_QUEUE_MAX_ECOSYSTEM_SHARE)

        fair_share = max(min_slots, min(base_share, max_slots))

        return fair_share

    def _check_ecosystem_fair_share(
        self,
        ecosystem_id: int,
        global_concurrent: int,
    ) -> tuple[bool, str | None]:
        """
        Check if ecosystem is within its fair share of global limit.

        Returns:
            (allowed, reason) - allowed=True if ecosystem can proceed
        """
        if not FAIR_QUEUE_ENABLED:
            return (True, None)

        # Only enforce fairness when global is under pressure (>50% utilized)
        pressure_threshold = GLOBAL_MAX_CONCURRENT * 0.5
        if global_concurrent < pressure_threshold:
            return (True, None)  # Plenty of capacity, no fairness needed

        ecosystem_concurrent = self._get_ecosystem_concurrent_count(ecosystem_id)
        fair_share = self._calculate_ecosystem_fair_share(ecosystem_id)

        if ecosystem_concurrent >= fair_share:
            return (
                False,
                f"Ecosystem {ecosystem_id} at fair share limit: {ecosystem_concurrent}/{fair_share} "
                f"(global: {global_concurrent}/{GLOBAL_MAX_CONCURRENT})"
            )

        return (True, None)

    def _atomic_acquire_concurrent_slot(self, provider: str, max_concurrent: int, ecosystem_id: int | None = None) -> tuple[bool, int, str]:
        """
        Atomically check and acquire a concurrent slot using Redis Lua script.

        Args:
            provider: Provider name
            max_concurrent: Max concurrent for this provider
            ecosystem_id: Optional ecosystem ID for fair queuing

        Returns:
            tuple: (acquired: bool, current_count: int, status: str)
        """
        redis_client = self._get_redis_client()
        provider_key = self._concurrent_key(provider)
        global_key = "llm:concurrent:__global__"
        ecosystem_key = f"llm:concurrent:ecosystem:{ecosystem_id}" if ecosystem_id else None

        # Calculate ecosystem fair share (if applicable)
        ecosystem_fair_share = 0
        if ecosystem_id and FAIR_QUEUE_ENABLED:
            ecosystem_fair_share = self._calculate_ecosystem_fair_share(ecosystem_id)

        if redis_client:
            try:
                # Lua script for atomic check-and-increment with provider, global, and ecosystem limits
                script = """
                local provider_key = KEYS[1]
                local global_key = KEYS[2]
                local ecosystem_key = KEYS[3]
                local provider_limit = tonumber(ARGV[1])
                local global_limit = tonumber(ARGV[2])
                local ecosystem_fair_share = tonumber(ARGV[3])
                local fair_queue_enabled = tonumber(ARGV[4])
                local ecosystem_ttl = tonumber(ARGV[5])

                -- Check provider limit
                local provider_count = tonumber(redis.call('GET', provider_key) or '0')
                if provider_count >= provider_limit then
                    return {0, provider_count, 'provider_limit', 0}
                end

                -- Check global limit
                local global_count = tonumber(redis.call('GET', global_key) or '0')
                if global_count >= global_limit then
                    return {0, global_count, 'global_limit', 0}
                end

                -- Check ecosystem fair share (only when global is under pressure >50%)
                local ecosystem_count = 0
                if ecosystem_key ~= '' and fair_queue_enabled == 1 then
                    ecosystem_count = tonumber(redis.call('GET', ecosystem_key) or '0')
                    local pressure_threshold = global_limit * 0.5
                    if global_count >= pressure_threshold then
                        if ecosystem_count >= ecosystem_fair_share then
                            return {0, ecosystem_count, 'ecosystem_fair_share', global_count}
                        end
                    end
                end

                -- Acquire slots (provider, global, and ecosystem)
                local new_provider = redis.call('INCR', provider_key)
                redis.call('EXPIRE', provider_key, 300)
                local new_global = redis.call('INCR', global_key)
                redis.call('EXPIRE', global_key, 300)

                -- Track ecosystem usage
                if ecosystem_key ~= '' then
                    local new_ecosystem = redis.call('INCR', ecosystem_key)
                    redis.call('EXPIRE', ecosystem_key, ecosystem_ttl)
                end

                return {1, new_provider, 'acquired', new_global}
                """
                result = redis_client.eval(
                    script,
                    3,
                    provider_key,
                    global_key,
                    ecosystem_key or "",
                    max_concurrent,
                    GLOBAL_MAX_CONCURRENT,
                    ecosystem_fair_share,
                    1 if FAIR_QUEUE_ENABLED else 0,
                    FAIR_QUEUE_ACTIVITY_TTL,
                )
                acquired = bool(result[0])
                count = int(result[1])
                status = result[2].decode() if isinstance(result[2], bytes) else result[2]

                if not acquired:
                    if status == "ecosystem_fair_share":
                        logger.info(
                            f"LLM slot not acquired for {provider}: ecosystem {ecosystem_id} "
                            f"at fair share limit ({count}/{ecosystem_fair_share})"
                        )
                    else:
                        logger.debug(f"LLM slot not acquired for {provider}: {status} (count={count})")

                return (acquired, count, status)

            except Exception as e:
                logger.warning(f"Redis atomic acquire failed: {e}")

        # Memory fallback (less safe but better than nothing)
        bucket = self._bucket(provider)
        with self._mem_lock:
            current = self._mem_concurrent.get(bucket, 0)
            global_current = self._mem_concurrent.get("__global__", 0)

            if current >= max_concurrent:
                return (False, current, "provider_limit")
            if global_current >= _global_concurrent_cap(provider, ecosystem_id):
                return (False, global_current, "global_limit")

            # Check ecosystem fair share in memory fallback
            if ecosystem_id and FAIR_QUEUE_ENABLED:
                eco_key = f"ecosystem:{ecosystem_id}"
                eco_current = self._mem_concurrent.get(eco_key, 0)
                pressure_threshold = GLOBAL_MAX_CONCURRENT * 0.5
                if global_current >= pressure_threshold and eco_current >= ecosystem_fair_share:
                    return (False, eco_current, "ecosystem_fair_share")
                self._mem_concurrent[eco_key] = eco_current + 1

            self._mem_concurrent[bucket] = current + 1
            self._mem_concurrent["__global__"] = global_current + 1
            return (True, current + 1, "acquired")

    def _increment_concurrent_redis(self, provider: str) -> int:
        """Increment concurrent count in Redis. Returns new count."""
        redis_client = self._get_redis_client()
        key = self._concurrent_key(provider)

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
        bucket = self._bucket(provider)
        with self._mem_lock:
            self._mem_concurrent[bucket] = self._mem_concurrent.get(bucket, 0) + 1
            return self._mem_concurrent[bucket]

    def _decrement_concurrent_redis(self, provider: str, ecosystem_id: int | None = None) -> int:
        """
        Decrement concurrent count in Redis (provider, global, and optionally ecosystem).

        Args:
            provider: Provider name
            ecosystem_id: Optional ecosystem ID for fair queuing tracking

        Returns:
            New provider concurrent count
        """
        redis_client = self._get_redis_client()
        provider_key = self._concurrent_key(provider)
        global_key = "llm:concurrent:__global__"
        ecosystem_key = f"llm:concurrent:ecosystem:{ecosystem_id}" if ecosystem_id else ""

        if redis_client:
            try:
                # Use Lua script to ensure we don't go below 0 for all counters
                script = """
                local provider_key = KEYS[1]
                local global_key = KEYS[2]
                local ecosystem_key = KEYS[3]

                local provider_current = redis.call('GET', provider_key)
                if provider_current and tonumber(provider_current) > 0 then
                    redis.call('DECR', provider_key)
                else
                    redis.call('SET', provider_key, '0')
                end

                local global_current = redis.call('GET', global_key)
                if global_current and tonumber(global_current) > 0 then
                    redis.call('DECR', global_key)
                else
                    redis.call('SET', global_key, '0')
                end

                -- Decrement ecosystem counter if provided
                if ecosystem_key ~= '' then
                    local eco_current = redis.call('GET', ecosystem_key)
                    if eco_current and tonumber(eco_current) > 0 then
                        redis.call('DECR', ecosystem_key)
                    end
                end

                return tonumber(redis.call('GET', provider_key) or '0')
                """
                result = redis_client.eval(script, 3, provider_key, global_key, ecosystem_key)
                return int(result)
            except Exception as e:
                logger.warning(f"Redis concurrent decrement failed: {e}")

        # Memory fallback
        bucket = self._bucket(provider)
        with self._mem_lock:
            current = self._mem_concurrent.get(bucket, 0)
            self._mem_concurrent[bucket] = max(0, current - 1)
            global_current = self._mem_concurrent.get("__global__", 0)
            self._mem_concurrent["__global__"] = max(0, global_current - 1)
            if ecosystem_id:
                eco_key = f"ecosystem:{ecosystem_id}"
                eco_current = self._mem_concurrent.get(eco_key, 0)
                self._mem_concurrent[eco_key] = max(0, eco_current - 1)
            return self._mem_concurrent[bucket]

    def check_rate_limit(self, provider: str, check_health: bool = True) -> RateLimitResult:
        """
        Check if an LLM call is allowed based on rate limits.

        Does NOT acquire a slot - use acquire_slot() for that.

        Args:
            provider: Provider name
            check_health: If True, check circuit breaker state and apply adaptive limits
        """
        config = self.get_provider_config(provider)

        # Check provider health and apply adaptive rate limiting
        health_status = "healthy"
        health_multiplier = 1.0
        if check_health:
            health_status = self._get_provider_health(provider)
            health_multiplier = HEALTH_RATE_MULTIPLIERS.get(health_status, 1.0)

            # If provider is unhealthy (circuit open), block immediately
            if health_status == "unhealthy":
                return RateLimitResult(
                    allowed=False,
                    reason=f"Provider {provider} circuit breaker is OPEN - requests blocked until recovery",
                    retry_after_seconds=30.0,  # Wait before retry
                    provider_health=health_status,
                    effective_limit_multiplier=health_multiplier,
                )

        # Check cooldown first
        cooldown_remaining = self._check_cooldown(provider)
        if cooldown_remaining:
            return RateLimitResult(
                allowed=False,
                reason=f"Provider in cooldown after rate limit",
                retry_after_seconds=cooldown_remaining,
                limit=config.requests_per_minute,
                remaining=0,
                provider_health=health_status,
                effective_limit_multiplier=health_multiplier,
            )

        # Apply health multiplier to limits
        effective_rpm = int(config.requests_per_minute * health_multiplier)
        effective_rph = int(config.requests_per_hour * health_multiplier)
        effective_concurrent = max(1, int(config.max_concurrent * health_multiplier))

        # Check global concurrent limit first (platform-wide protection)
        global_concurrent = self._get_concurrent_count_redis("__global__")
        global_cap = _global_concurrent_cap(provider, ecosystem_id)
        if global_concurrent >= global_cap:
            return RateLimitResult(
                allowed=False,
                reason=f"Global concurrent limit reached: {global_concurrent}/{global_cap}",
                concurrent_count=global_concurrent,
                max_concurrent=global_cap,
                retry_after_seconds=2.0,
                provider_health=health_status,
                effective_limit_multiplier=health_multiplier,
            )

        # Check provider-specific concurrent limit (with health adjustment)
        concurrent = self._get_concurrent_count_redis(provider)
        if concurrent >= effective_concurrent:
            return RateLimitResult(
                allowed=False,
                reason=f"Max concurrent requests reached: {concurrent}/{effective_concurrent}" +
                       (f" (reduced from {config.max_concurrent} due to {health_status} provider)" if health_multiplier < 1.0 else ""),
                concurrent_count=concurrent,
                max_concurrent=effective_concurrent,
                retry_after_seconds=2.0,  # Short wait for concurrent
                provider_health=health_status,
                effective_limit_multiplier=health_multiplier,
            )

        # Check per-minute limit (read-only, don't record) with health-adjusted limit
        minute_key = self._window_key(provider, "minute")
        minute_allowed, minute_count, minute_retry = self._check_sliding_window_redis(
            minute_key, effective_rpm, 60, record=False
        )

        if not minute_allowed:
            return RateLimitResult(
                allowed=False,
                reason=f"Per-minute limit exceeded: {minute_count}/{effective_rpm}" +
                       (f" (reduced from {config.requests_per_minute} due to {health_status} provider)" if health_multiplier < 1.0 else ""),
                current_count=minute_count,
                provider_health=health_status,
                effective_limit_multiplier=health_multiplier,
                limit=config.requests_per_minute,
                remaining=0,
                retry_after_seconds=minute_retry,
            )

        # Check per-hour limit (read-only, don't record) with health-adjusted limit
        hour_key = self._window_key(provider, "hour")
        hour_allowed, hour_count, hour_retry = self._check_sliding_window_redis(
            hour_key, effective_rph, 3600, record=False
        )

        if not hour_allowed:
            return RateLimitResult(
                allowed=False,
                reason=f"Per-hour limit exceeded: {hour_count}/{effective_rph}" +
                       (f" (reduced from {config.requests_per_hour} due to {health_status} provider)" if health_multiplier < 1.0 else ""),
                current_count=hour_count,
                limit=config.requests_per_hour,
                remaining=0,
                retry_after_seconds=hour_retry,
                provider_health=health_status,
                effective_limit_multiplier=health_multiplier,
            )

        return RateLimitResult(
            allowed=True,
            current_count=minute_count,
            limit=config.requests_per_minute,
            remaining=max(0, effective_rpm - minute_count),
            concurrent_count=concurrent,
            max_concurrent=effective_concurrent,
            provider_health=health_status,
            effective_limit_multiplier=health_multiplier,
        )

    def acquire_slot(
        self,
        provider: str,
        check_health: bool = True,
        ecosystem_id: int | None = None,
    ) -> RateLimitResult:
        """
        Acquire a slot for an LLM call.

        This atomically checks and increments the concurrent counter,
        then records the request in the sliding windows.
        Must be paired with release_slot().

        Uses Redis Lua script for atomic check-and-increment to prevent
        race conditions across multiple Celery workers.

        Args:
            provider: Provider name
            check_health: If True, check circuit breaker state and apply adaptive limits
            ecosystem_id: Optional ecosystem ID for fair queuing when global limit is under pressure
        """
        config = self.get_provider_config(provider)

        # Check if ecosystem is disabled (quota recovery - reject requests from disabled ecosystems)
        if ecosystem_id and self.is_ecosystem_disabled(ecosystem_id):
            return RateLimitResult(
                allowed=False,
                reason=f"Ecosystem {ecosystem_id} is disabled - requests blocked",
                retry_after_seconds=60.0,  # Suggest retry after longer period
            )

        # Check provider health and apply adaptive rate limiting
        health_status = "healthy"
        health_multiplier = 1.0
        if check_health:
            health_status = self._get_provider_health(provider)
            health_multiplier = HEALTH_RATE_MULTIPLIERS.get(health_status, 1.0)

            # A donated-key-pool failover key for this ecosystem means the open
            # circuit is about the PRIMARY key — the call fails over to the pool
            # key, so don't block it; treat it as degraded (throttled but
            # serviceable). Mirrors the prefix guard's auth/budget bypass.
            if health_status == "unhealthy" and _pool_failover_available(provider, ecosystem_id):
                health_status = "degraded"
                health_multiplier = HEALTH_RATE_MULTIPLIERS.get(health_status, 1.0)
            # Still unhealthy (no pool fallback) -> block immediately.
            if health_status == "unhealthy":
                return RateLimitResult(
                    allowed=False,
                    reason=f"Provider {provider} circuit breaker is OPEN - requests blocked until recovery",
                    retry_after_seconds=30.0,
                    provider_health=health_status,
                    effective_limit_multiplier=health_multiplier,
                )

        # Check cooldown first (not affected by race conditions)
        cooldown_remaining = self._check_cooldown(provider)
        if cooldown_remaining:
            return RateLimitResult(
                allowed=False,
                reason=f"Provider in cooldown after rate limit",
                retry_after_seconds=cooldown_remaining,
                limit=config.requests_per_minute,
                remaining=0,
                provider_health=health_status,
                effective_limit_multiplier=health_multiplier,
            )

        # Apply health multiplier to limits
        effective_rpm = int(config.requests_per_minute * health_multiplier)
        effective_rph = int(config.requests_per_hour * health_multiplier)
        effective_concurrent = max(1, int(config.max_concurrent * health_multiplier))

        # Atomically check and acquire concurrent slot (prevents race conditions)
        # Use effective_concurrent for health-aware limit
        # Pass ecosystem_id for fair queuing
        acquired, concurrent, acquire_status = self._atomic_acquire_concurrent_slot(
            provider, effective_concurrent, ecosystem_id
        )
        if not acquired:
            # Build reason based on acquire status
            global_count = self._get_concurrent_count_redis("__global__")

            if acquire_status == "ecosystem_fair_share":
                # Fair queuing limit hit
                fair_share = self._calculate_ecosystem_fair_share(ecosystem_id) if ecosystem_id else GLOBAL_MAX_CONCURRENT
                reason = (
                    f"Ecosystem {ecosystem_id} fair share limit reached: {concurrent}/{fair_share} "
                    f"(global at {global_count}/{GLOBAL_MAX_CONCURRENT})"
                )
                retry_seconds = 3.0  # Slightly longer retry for fair queuing
            elif acquire_status == "global_limit":
                reason = f"Global concurrent limit reached: {concurrent}/{GLOBAL_MAX_CONCURRENT}"
                retry_seconds = 2.0
            else:  # provider_limit
                reason = f"Provider concurrent limit reached: {concurrent}/{effective_concurrent}" + \
                         (f" (reduced from {config.max_concurrent} due to {health_status} provider)" if health_multiplier < 1.0 else "")
                retry_seconds = 2.0

            # Log when requests are blocked - important for debugging cost issues
            log_msg = (
                f"LLM_RATE_LIMIT: Slot denied for {provider}: {acquire_status} "
                f"(global={global_count}/{GLOBAL_MAX_CONCURRENT}, provider={concurrent}/{effective_concurrent}, health={health_status})"
            )
            if ecosystem_id:
                log_msg += f", ecosystem={ecosystem_id}"
            logger.warning(log_msg)

            return RateLimitResult(
                allowed=False,
                reason=reason,
                concurrent_count=concurrent,
                max_concurrent=min(effective_concurrent, GLOBAL_MAX_CONCURRENT),
                retry_after_seconds=retry_seconds,
                provider_health=health_status,
                effective_limit_multiplier=health_multiplier,
            )

        # Now check rate limits (sliding windows) - these are less critical for race conditions
        # since they track past requests, not current concurrency
        minute_key = self._window_key(provider, "minute")
        minute_allowed, minute_count, minute_retry = self._check_sliding_window_redis(
            minute_key, effective_rpm, 60
        )

        if not minute_allowed:
            # Release the slot we just acquired
            self._decrement_concurrent_redis(provider)
            return RateLimitResult(
                allowed=False,
                reason=f"Per-minute limit exceeded: {minute_count}/{effective_rpm}" +
                       (f" (reduced from {config.requests_per_minute} due to {health_status} provider)" if health_multiplier < 1.0 else ""),
                current_count=minute_count,
                limit=config.requests_per_minute,
                remaining=0,
                retry_after_seconds=minute_retry,
                provider_health=health_status,
                effective_limit_multiplier=health_multiplier,
            )

        hour_key = self._window_key(provider, "hour")
        hour_allowed, hour_count, hour_retry = self._check_sliding_window_redis(
            hour_key, effective_rph, 3600
        )

        if not hour_allowed:
            # Release the slot we just acquired
            self._decrement_concurrent_redis(provider)
            return RateLimitResult(
                allowed=False,
                reason=f"Per-hour limit exceeded: {hour_count}/{effective_rph}" +
                       (f" (reduced from {config.requests_per_hour} due to {health_status} provider)" if health_multiplier < 1.0 else ""),
                current_count=hour_count,
                limit=config.requests_per_hour,
                remaining=0,
                retry_after_seconds=hour_retry,
                provider_health=health_status,
                effective_limit_multiplier=health_multiplier,
            )

        return RateLimitResult(
            allowed=True,
            current_count=minute_count,
            limit=config.requests_per_minute,
            remaining=max(0, effective_rpm - minute_count),
            concurrent_count=concurrent,
            max_concurrent=effective_concurrent,
            provider_health=health_status,
            effective_limit_multiplier=health_multiplier,
        )

    def release_slot(self, provider: str, ecosystem_id: int | None = None) -> None:
        """
        Release a slot after an LLM call completes.

        Args:
            provider: Provider name
            ecosystem_id: Optional ecosystem ID for fair queuing tracking
        """
        self._decrement_concurrent_redis(provider, ecosystem_id)

    def release_ecosystem_slots(self, ecosystem_id: int) -> int:
        """
        Release all rate limit slots held by an ecosystem.

        Called when an ecosystem is disabled/degraded to free up resources
        for other ecosystems. This prevents disabled ecosystems from
        "holding onto" slots in the fair queuing system.

        Args:
            ecosystem_id: Ecosystem ID to release slots for

        Returns:
            Number of slots released (0 if none held or error)
        """
        redis_client = self._get_redis_client()
        ecosystem_key = f"llm:concurrent:ecosystem:{ecosystem_id}"
        global_key = "llm:concurrent:__global__"

        if redis_client:
            try:
                # Get current ecosystem count before releasing
                current = redis_client.get(ecosystem_key)
                slot_count = int(current) if current else 0

                if slot_count > 0:
                    # Lua script to atomically release ecosystem slots and decrement global
                    script = """
                    local ecosystem_key = KEYS[1]
                    local global_key = KEYS[2]

                    local eco_count = tonumber(redis.call('GET', ecosystem_key) or '0')
                    if eco_count > 0 then
                        -- Decrement global by ecosystem count
                        local global_count = tonumber(redis.call('GET', global_key) or '0')
                        local new_global = math.max(0, global_count - eco_count)
                        redis.call('SET', global_key, tostring(new_global))

                        -- Delete ecosystem key entirely
                        redis.call('DEL', ecosystem_key)
                    end

                    return eco_count
                    """
                    released = redis_client.eval(script, 2, ecosystem_key, global_key)
                    released_count = int(released)

                    if released_count > 0:
                        logger.info(
                            f"Released {released_count} rate limit slots for ecosystem {ecosystem_id} "
                            f"(quota recovery for degraded/disabled ecosystem)"
                        )

                    return released_count

                return 0

            except Exception as e:
                logger.warning(f"Failed to release ecosystem slots: {e}")
                return 0

        # Memory fallback
        with self._mem_lock:
            eco_key = f"ecosystem:{ecosystem_id}"
            slot_count = self._mem_concurrent.get(eco_key, 0)

            if slot_count > 0:
                # Decrement global by ecosystem count
                global_current = self._mem_concurrent.get("__global__", 0)
                self._mem_concurrent["__global__"] = max(0, global_current - slot_count)

                # Remove ecosystem entry
                self._mem_concurrent.pop(eco_key, None)

                logger.info(f"Released {slot_count} rate limit slots for ecosystem {ecosystem_id}")

            return slot_count

    def is_ecosystem_disabled(self, ecosystem_id: int) -> bool:
        """
        Check if an ecosystem is disabled/degraded.

        Used to reject requests from disabled ecosystems.
        Caches result for 30 seconds to avoid excessive DB queries.
        """
        import time as time_module

        cache_key = f"ecosystem_disabled:{ecosystem_id}"

        # Check cache
        if hasattr(self, "_ecosystem_status_cache"):
            cached = self._ecosystem_status_cache.get(cache_key)
            if cached and time_module.time() - cached["timestamp"] < 30:
                return cached["disabled"]
        else:
            self._ecosystem_status_cache = {}

        # Query database
        try:
            from modules.database import SessionLocal
            from modules.models import Ecosystem

            db = SessionLocal()
            try:
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                is_disabled = ecosystem is None or not ecosystem.is_active

                # Cache result
                self._ecosystem_status_cache[cache_key] = {
                    "disabled": is_disabled,
                    "timestamp": time_module.time(),
                }

                return is_disabled
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"Failed to check ecosystem status: {e}")
            return False  # Fail open

    def record_rate_limit_error(
        self,
        provider: str,
        error_message: str,
        retry_after_hint: Optional[float] = None,
    ) -> None:
        """
        Record a rate limit error (429) from a provider.

        This will set a cooldown period based on the retry-after hint
        or the provider's default cooldown.
        """
        config = self.get_provider_config(provider)

        # Try to parse retry-after from error message if not provided
        cooldown_seconds = retry_after_hint
        if cooldown_seconds is None:
            from modules.providers.llm_rate_limit_utils import parse_retry_after_seconds
            cooldown_seconds = parse_retry_after_seconds(error_message)

        if cooldown_seconds is None:
            cooldown_seconds = config.cooldown_on_429

        # Add some buffer
        cooldown_seconds = cooldown_seconds + 2.0

        logger.warning(
            f"Rate limit hit for {provider}. Setting cooldown for {cooldown_seconds:.1f}s. "
            f"Error: {error_message[:200]}"
        )

        self.set_cooldown(provider, cooldown_seconds)

    def get_status(self) -> Dict[str, Any]:
        """
        Get comprehensive rate limiter status for monitoring.

        Returns:
            Dict with global and per-provider status including health info.
        """
        global_concurrent = self._get_concurrent_count_redis("__global__")

        providers_status = {}
        for provider in list(DEFAULT_PROVIDER_LIMITS.keys()) + list(self._custom_configs.keys()):
            config = self.get_provider_config(provider)
            concurrent = self._get_concurrent_count_redis(provider)
            cooldown = self._check_cooldown(provider)

            # Get health status for this provider
            health_status = self._get_provider_health(provider)
            health_multiplier = HEALTH_RATE_MULTIPLIERS.get(health_status, 1.0)

            # Calculate effective limits
            effective_rpm = int(config.requests_per_minute * health_multiplier)
            effective_rph = int(config.requests_per_hour * health_multiplier)
            effective_concurrent = max(1, int(config.max_concurrent * health_multiplier))

            providers_status[provider] = {
                "concurrent": concurrent,
                "max_concurrent": config.max_concurrent,
                "effective_max_concurrent": effective_concurrent,
                "in_cooldown": cooldown is not None,
                "cooldown_remaining_s": cooldown,
                "requests_per_minute": config.requests_per_minute,
                "effective_rpm": effective_rpm,
                "requests_per_hour": config.requests_per_hour,
                "effective_rph": effective_rph,
                "health_status": health_status,
                "health_multiplier": health_multiplier,
            }

        return {
            "global_concurrent": global_concurrent,
            "global_max_concurrent": GLOBAL_MAX_CONCURRENT,
            "global_utilization_pct": round((global_concurrent / GLOBAL_MAX_CONCURRENT) * 100, 1) if GLOBAL_MAX_CONCURRENT > 0 else 0,
            "providers": providers_status,
            "redis_available": self._get_redis_client() is not None,
        }


# Global singleton
_llm_rate_limiter: Optional[LLMRateLimiter] = None
_limiter_lock = threading.Lock()


def get_llm_rate_limiter() -> LLMRateLimiter:
    """Get the global LLM rate limiter instance."""
    global _llm_rate_limiter
    if _llm_rate_limiter is None:
        with _limiter_lock:
            if _llm_rate_limiter is None:
                _llm_rate_limiter = LLMRateLimiter()
    return _llm_rate_limiter


def acquire_llm_slot(provider: str, ecosystem_id: Optional[int] = None) -> RateLimitResult:
    """Convenience function to acquire a slot for an LLM call."""
    return get_llm_rate_limiter().acquire_slot(provider, ecosystem_id=ecosystem_id)


def release_llm_slot(provider: str, ecosystem_id: Optional[int] = None) -> None:
    """Convenience function to release a slot after an LLM call."""
    get_llm_rate_limiter().release_slot(provider, ecosystem_id=ecosystem_id)


def _pool_failover_available(provider: str, ecosystem_id: Optional[int]) -> bool:
    """True when a healthy donated-key-pool failover key exists for this
    provider+ecosystem. When True, an OPEN provider circuit is treated as
    'degraded' (throttled but serviceable) rather than blocked — the call fails
    over to the pool key, so blocking it would defeat the recovery (mirrors the
    prefix guard's auth/budget bypass). Lazy + fail-closed: any error returns
    False, so the circuit protection still applies when the pool subsystem is
    unavailable. See docs/architecture/DONATED_KEY_POOL.md.
    """
    if not ecosystem_id:
        return False
    try:
        from modules.services.provider_key_pool_service import has_pool_failover

        return has_pool_failover(provider, int(ecosystem_id))
    except Exception:
        return False


def wait_for_llm_slot(
    provider: str,
    timeout: float = 300.0,
    poll_interval: float = 1.0,
    ecosystem_id: Optional[int] = None,
) -> RateLimitResult:
    """
    Wait until a slot is available, then acquire it.

    Args:
        provider: The LLM provider name
        timeout: Maximum seconds to wait
        poll_interval: Seconds between checks
        ecosystem_id: Optional ecosystem ID for fair share queuing

    Returns:
        RateLimitResult with allowed=True if slot acquired

    Raises:
        TimeoutError: If timeout exceeded waiting for slot
    """
    limiter = get_llm_rate_limiter()
    start_time = time.time()

    while True:
        result = limiter.acquire_slot(provider, ecosystem_id=ecosystem_id)
        if result.allowed:
            return result

        # A3: fail fast when the provider circuit is OPEN. Polling for the full
        # timeout only yields a guaranteed failure N seconds later while holding
        # a worker — and an open circuit cannot close mid-wait (recovery is
        # driven out-of-band by provider_health_probe after at least
        # recovery_timeout_seconds, which is >= 300s, far longer than this wait).
        if getattr(result, "provider_health", None) == "unhealthy":
            raise TimeoutError(
                f"Provider {provider} circuit breaker is OPEN — failing fast "
                f"without waiting for a slot. Reason: {result.reason}"
            )

        elapsed = time.time() - start_time
        if elapsed >= timeout:
            raise TimeoutError(
                f"Timeout waiting for LLM slot for {provider} after {elapsed:.1f}s. "
                f"Last reason: {result.reason}"
            )

        # Wait before retrying
        wait_time = result.retry_after_seconds or poll_interval
        wait_time = min(wait_time, timeout - elapsed, 30.0)  # Cap at 30s max wait

        if wait_time > 0:
            logger.debug(
                f"Waiting {wait_time:.1f}s for LLM slot ({provider}): {result.reason}"
            )
            time.sleep(wait_time)


def record_llm_rate_limit_error(
    provider: str,
    error_message: str,
    retry_after_hint: Optional[float] = None,
) -> None:
    """Convenience function to record a rate limit error."""
    get_llm_rate_limiter().record_rate_limit_error(
        provider, error_message, retry_after_hint
    )


def get_llm_rate_limiter_status() -> Dict[str, Any]:
    """Get comprehensive rate limiter status for monitoring."""
    return get_llm_rate_limiter().get_status()


def get_global_llm_concurrent_limit() -> int:
    """Get the global concurrent LLM call limit."""
    return GLOBAL_MAX_CONCURRENT
