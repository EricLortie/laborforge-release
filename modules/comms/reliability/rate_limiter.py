"""Per-provider token-bucket rate limiter.

Prevents the breaker from tripping on legitimate burst load (P1-2 in
the hardening backlog). The breaker catches *errors*; this catches
*excess* before the call reaches the upstream provider.

Without this, a workflow that fans out 200 messages in a tight loop
hits Twilio's 80/sec limit, gets 429s, and trips the breaker — making
the breaker an unwilling rate limiter and dropping legitimate traffic
during the cooldown. Token-bucket gating ahead of the call shapes the
burst into the provider's window directly.

Per-(ecosystem, channel, provider) bucket. Refill rate + burst come
from the provider's YAML manifest (``rate_limits.per_second``) with
sensible defaults when missing. Storage is Redis when reachable,
in-process otherwise — same fail-soft/fail-hard semantics as the
breaker via the shared ``_redis_required()`` helper.

When a send is blocked the limiter returns the ``wait_seconds`` until
a token would be available; the caller (``instrumented_send``) enqueues
to DLQ with ``next_retry_at = now + wait_seconds`` so the message lands
naturally inside the provider's quota window without inline blocking.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

logger = logging.getLogger(__name__)


# Library defaults — used when the provider YAML doesn't declare its
# own rate_limits. Generous-but-not-absurd; most provider APIs accept
# 10/sec. Real provider configs always override these.
DEFAULT_REFILL_PER_SECOND: float = 10.0
DEFAULT_BURST: float = 10.0


# In-process fallback storage. Each value is (tokens, last_refill_epoch).
_inmem_buckets: Dict[Tuple[int, str, str], Tuple[float, float]] = {}


@dataclass(frozen=True)
class AcquisitionResult:
    """Outcome of a single token-bucket acquire.

    When ``allowed`` is False, ``wait_seconds`` is the duration until
    a token would refill — caller should DLQ-defer with that as
    ``next_retry_at`` so the send slips naturally into the next window.
    """
    allowed: bool
    wait_seconds: float
    # Snapshot of the bucket post-acquire (for telemetry).
    tokens_remaining: float
    refill_per_second: float


def _bucket_key(ecosystem_id: int, channel: str, provider_name: str) -> Tuple[int, str, str]:
    return (int(ecosystem_id), str(channel), str(provider_name))


def _redis_key(ecosystem_id: int, channel: str, provider_name: str) -> str:
    return f"comms_bucket:{ecosystem_id}:{channel}:{provider_name}"


class ProviderRateLimiter:
    """Per-(ecosystem, channel, provider) token bucket.

    Construct one per process; share across calls. The bucket parameters
    (refill rate + burst) are passed per-acquire so the limiter doesn't
    need to know about provider YAML — the caller resolves config and
    threads it in. Keeps this primitive standalone.
    """

    def acquire(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        provider_name: str,
        refill_per_second: float = DEFAULT_REFILL_PER_SECOND,
        burst: float = DEFAULT_BURST,
    ) -> AcquisitionResult:
        """Acquire a token; return whether the send may proceed.

        Standard token-bucket semantics:
        - Bucket starts at ``burst`` tokens.
        - Refills at ``refill_per_second`` up to ``burst``.
        - One token consumed per acquire.
        - When empty, ``wait_seconds`` tells the caller when the next
          token will be available.

        Concurrency note: under contention (multiple workers acquiring
        for the same key simultaneously), there's a small window where
        both can see "1 token available" before the writeback. Worst
        case: one extra send slips through per contention event. For
        our scale (<100 sends/sec per provider) this is acceptable
        without a Lua script. Hot-path optimization is a future P2 if
        contention measurably matters.
        """
        if refill_per_second <= 0:
            # Degenerate config — treat as "send freely". Better to let
            # the breaker catch real upstream errors than refuse every
            # send because the YAML had a bad rate limit.
            logger.warning(
                "[COMMS_BUCKET] refill_per_second=%s for %s/%s/%s; "
                "skipping rate limit", refill_per_second,
                ecosystem_id, channel, provider_name,
            )
            return AcquisitionResult(
                allowed=True, wait_seconds=0.0,
                tokens_remaining=float(burst),
                refill_per_second=refill_per_second,
            )

        # Lazy-import to share Redis client + required-mode flag with
        # the breaker — operators see one consistent failure signal.
        try:
            from modules.comms.reliability.circuit_breaker import _get_redis
        except Exception:
            _get_redis = lambda: None  # noqa: E731 — defensive

        client = None
        try:
            client = _get_redis()
        except Exception:
            # Required-mode raise propagates up to the caller; the
            # wrapper catches and converts to a fail-permanent outcome.
            raise

        if client is not None:
            return self._acquire_redis(
                client, ecosystem_id, channel, provider_name,
                refill_per_second, burst,
            )
        return self._acquire_inmem(
            ecosystem_id, channel, provider_name, refill_per_second, burst,
        )

    # ----- backing stores --------------------------------------------------

    def _acquire_redis(
        self,
        client,
        ecosystem_id: int,
        channel: str,
        provider_name: str,
        refill_per_second: float,
        burst: float,
    ) -> AcquisitionResult:
        key = _redis_key(ecosystem_id, channel, provider_name)
        now = time.time()
        try:
            raw = client.hgetall(key) or {}
            current = float(raw.get("tokens", burst))
            last_refill = float(raw.get("last_refill", now))
        except Exception as e:
            logger.debug("[COMMS_BUCKET] redis read failed: %s", e)
            return self._acquire_inmem(
                ecosystem_id, channel, provider_name, refill_per_second, burst,
            )

        elapsed = max(0.0, now - last_refill)
        refilled = min(burst, current + elapsed * refill_per_second)

        if refilled >= 1.0:
            refilled -= 1.0
            try:
                client.hset(key, mapping={"tokens": refilled, "last_refill": now})
                client.expire(key, 3600)
            except Exception as e:
                logger.debug("[COMMS_BUCKET] redis writeback failed: %s", e)
            return AcquisitionResult(
                allowed=True, wait_seconds=0.0,
                tokens_remaining=refilled,
                refill_per_second=refill_per_second,
            )

        wait = (1.0 - refilled) / refill_per_second
        try:
            client.hset(key, mapping={"tokens": refilled, "last_refill": now})
            client.expire(key, 3600)
        except Exception as e:
            logger.debug("[COMMS_BUCKET] redis writeback failed: %s", e)
        return AcquisitionResult(
            allowed=False, wait_seconds=wait,
            tokens_remaining=refilled,
            refill_per_second=refill_per_second,
        )

    def _acquire_inmem(
        self,
        ecosystem_id: int,
        channel: str,
        provider_name: str,
        refill_per_second: float,
        burst: float,
    ) -> AcquisitionResult:
        key = _bucket_key(ecosystem_id, channel, provider_name)
        now = time.time()
        current, last_refill = _inmem_buckets.get(key, (burst, now))

        elapsed = max(0.0, now - last_refill)
        refilled = min(burst, current + elapsed * refill_per_second)

        if refilled >= 1.0:
            refilled -= 1.0
            _inmem_buckets[key] = (refilled, now)
            return AcquisitionResult(
                allowed=True, wait_seconds=0.0,
                tokens_remaining=refilled,
                refill_per_second=refill_per_second,
            )

        wait = (1.0 - refilled) / refill_per_second
        _inmem_buckets[key] = (refilled, now)
        return AcquisitionResult(
            allowed=False, wait_seconds=wait,
            tokens_remaining=refilled,
            refill_per_second=refill_per_second,
        )


# ----- config resolution helper -------------------------------------------


def resolve_rate_config(
    *,
    provider_rate_config: Optional[Dict[str, float]],
) -> Tuple[float, float]:
    """Pull (refill_per_second, burst) from a provider's rate_limits dict.

    Accepts the YAML shape::

        rate_limits:
          per_second: 80
          burst: 100   # optional; defaults to per_second

    Falls back to the library defaults when the dict is None / missing
    keys / contains bad values. Bad values log a warning so operators
    notice — better than silently using the default for a misconfigured
    provider.
    """
    if not provider_rate_config:
        return DEFAULT_REFILL_PER_SECOND, DEFAULT_BURST

    raw_rate = provider_rate_config.get("per_second")
    raw_burst = provider_rate_config.get("burst")

    try:
        refill = float(raw_rate) if raw_rate is not None else DEFAULT_REFILL_PER_SECOND
    except (TypeError, ValueError):
        logger.warning(
            "[COMMS_BUCKET] bad per_second value %r; using default %s",
            raw_rate, DEFAULT_REFILL_PER_SECOND,
        )
        refill = DEFAULT_REFILL_PER_SECOND

    if raw_burst is None:
        burst = refill
    else:
        try:
            burst = float(raw_burst)
        except (TypeError, ValueError):
            logger.warning(
                "[COMMS_BUCKET] bad burst value %r; defaulting to per_second %s",
                raw_burst, refill,
            )
            burst = refill

    return refill, burst


# ----- test seam -----------------------------------------------------------


def _reset_state_for_tests() -> None:  # pragma: no cover
    _inmem_buckets.clear()
