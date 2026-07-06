from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Dict, Tuple

from fastapi import HTTPException, status

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RateLimit:
    limit: int
    window_seconds: int


# In-memory fallback counters.  Per-process only — NOT a replacement for
# Redis in multi-worker deployments.  We keep this dict solely as a last
# resort for single-process local-dev; in production the Redis-unavailable
# path logs and rejects (503) instead.
_mem_counters: Dict[Tuple[str, int], int] = {}
_last_prune_bucket: int = 0


def _now_bucket(window_seconds: int) -> int:
    return int(time.time()) // int(window_seconds)


def _prune_stale_buckets(current_bucket: int) -> None:
    """Remove in-memory counter entries that are >=2 buckets old."""
    global _last_prune_bucket
    if current_bucket <= _last_prune_bucket:
        return
    _last_prune_bucket = current_bucket
    stale = [k for k in _mem_counters if k[1] < current_bucket - 1]
    for k in stale:
        del _mem_counters[k]


def _try_redis_incr(key: str, ttl_seconds: int) -> int | None:
    """
    Best-effort Redis increment using the centralized rate limit interface.
    Returns the new count, or None if Redis is unavailable.
    """
    try:
        from modules.cache_manager import rate_limit_incr
        return rate_limit_incr(key, ttl_seconds)
    except Exception:
        return None


def _is_production() -> bool:
    """Check if we're running in a multi-worker production environment."""
    import os
    return os.getenv("LABORFORGE_ENV", "local") in ("prod", "dev")


def enforce_rate_limit(key: str, rl: RateLimit) -> None:
    """
    Enforce a rate limit for an action.

    Uses Redis when available.  When Redis is unavailable:
    - In production (multi-worker): rejects with 503 since per-process
      counters don't provide real enforcement.
    - In local dev (single-process): falls back to in-memory counters.
    """
    bucket = _now_bucket(rl.window_seconds)
    redis_key = f"ratelimit:{key}:{bucket}"

    # Try Redis first
    count = _try_redis_incr(redis_key, ttl_seconds=rl.window_seconds + 5)

    if count is None:
        # Redis unavailable
        if _is_production():
            # In production, rate limiting is a security control.
            # Degraded enforcement is worse than honest failure.
            logger.error(
                "Rate limiter: Redis unavailable in production — "
                "rejecting request for key=%s as a safety measure",
                key,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Service temporarily unavailable, please retry shortly.",
            )

        # Local dev: fall back to in-memory (single worker, good enough)
        _prune_stale_buckets(bucket)
        mem_key = (key, bucket)
        _mem_counters[mem_key] = _mem_counters.get(mem_key, 0) + 1
        count = _mem_counters[mem_key]

    if count > rl.limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests, please try again later.",
        )


