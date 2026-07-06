"""Send-rate anomaly detector — catches retry-storms and runaway agents.

Mirror of :func:`modules.providers.llm_guardrails._get_agent_recent_cost` but
keyed by ``(ecosystem_id, channel, agent_id)`` and counting *send events*
rather than dollars.

Action ladder (configurable per tenant):

    allow  — current rate <= baseline × multiplier
    warn   — current rate >  baseline × multiplier
    block  — current rate >  baseline × multiplier × 2  (raises)

Default mode is ``warn``; ``block`` is opt-in per tenant via
``ecosystem.settings.comms_preferences.anomaly_action_mode``.
"""

from __future__ import annotations

import logging
import os
from modules.redis_url import resolve_redis_url
import time
from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Literal, Optional, Tuple

logger = logging.getLogger(__name__)


_redis_client = None
_redis_attempted = False


def _get_redis():
    """Lazy Redis client with the same fail-soft/fail-hard semantics as
    the breaker — see :mod:`modules.comms.reliability.circuit_breaker`.
    Honors ``COMMS_REDIS_REQUIRED=1`` to refuse silent degradation in
    production. P0-3 in the hardening backlog."""
    global _redis_client, _redis_attempted
    if _redis_client is not None:
        return _redis_client
    if _redis_attempted:
        return None
    _redis_attempted = True
    try:
        import redis  # type: ignore[import-not-found]
        url = resolve_redis_url()
        client = redis.from_url(url, decode_responses=True, socket_timeout=2.0)
        client.ping()
        _redis_client = client
        return _redis_client
    except Exception as e:
        # Reuse the breaker's required-mode helper + exception type so
        # operators see one consistent failure signal across primitives.
        from modules.comms.reliability.circuit_breaker import (
            CommsRedisRequired,
            _redis_required,
        )
        if _redis_required():
            logger.error(
                "[COMMS_ANOMALY] LABORFORGE_ENV=prod but Redis is "
                "unreachable at %s: %s — failing closed",
                resolve_redis_url(), e,
            )
            raise CommsRedisRequired(
                f"comms anomaly detector requires Redis in prod "
                f"(LABORFORGE_ENV=prod) but it's unreachable: {e}"
            ) from e
        logger.warning(
            "[COMMS_ANOMALY] Redis unavailable; anomaly detector degraded "
            "to in-memory per-process fallback: %s",
            e,
        )
        return None


class AnomalyAction(str, Enum):
    ALLOW = "allow"
    WARN = "warn"
    BLOCK = "block"


@dataclass(frozen=True)
class AnomalyVerdict:
    is_anomalous: bool
    current_rate_per_hour: float
    baseline_rate_per_hour: float
    multiplier: float  # current / baseline (or float('inf') if baseline 0)
    action: AnomalyAction
    reason: str


class SendRateAnomalyExceeded(Exception):
    """Raised when the anomaly detector returns BLOCK and the caller asked
    for hard enforcement."""


# In-process fallback storage. Keyed by (ecosystem_id, channel, agent_id).
# Values are lists of unix-second timestamps, one per send.
_inmem_sends: Dict[Tuple[int, str, int], List[float]] = {}


def _key(ecosystem_id: int, channel: str, agent_id: int) -> Tuple[int, str, int]:
    return (int(ecosystem_id), str(channel), int(agent_id))


def _redis_key(ecosystem_id: int, channel: str, agent_id: int) -> str:
    return f"comms_anomaly:{ecosystem_id}:{channel}:{agent_id}"


class SendRateAnomalyDetector:
    """Per (ecosystem, channel, agent) rolling-rate guard.

    Stateless wrt construction; can be shared across requests. Each
    ``check_send`` reads the current 1-hour count and compares to the
    24-hour baseline rate; ``record_send`` increments both windows.

    A separate Redis key per (ecosystem, channel, agent) keeps the data
    naturally tenant-isolated — no cross-tenant query path exists.
    """

    def __init__(
        self,
        *,
        anomaly_multiplier: float = 5.0,
        block_multiplier: float = 10.0,
        recent_window_s: int = 3600,
        baseline_window_s: int = 24 * 3600,
        min_baseline_sends: int = 3,
    ) -> None:
        self.anomaly_multiplier = float(anomaly_multiplier)
        self.block_multiplier = float(block_multiplier)
        self.recent_window_s = int(recent_window_s)
        self.baseline_window_s = int(baseline_window_s)
        self.min_baseline_sends = int(min_baseline_sends)

    # ----- public API ------------------------------------------------------

    def check_send(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        agent_id: int,
        action_mode: Literal["warn", "block"] = "warn",
    ) -> AnomalyVerdict:
        """Decide whether the *next* send should be allowed.

        Does NOT record the send — call :meth:`record_send` after a
        successful send. Read+record split lets callers gate before the
        provider call without inflating the counter for blocked attempts.
        """
        recent_count = self._count(
            ecosystem_id, channel, agent_id, self.recent_window_s
        )
        baseline_count = self._count(
            ecosystem_id, channel, agent_id, self.baseline_window_s
        )

        # Convert to per-hour rates.
        recent_rate = float(recent_count)  # already a 1-hour count
        baseline_rate = (
            float(baseline_count) * (3600.0 / self.baseline_window_s)
        )

        # Need a meaningful baseline before we'll call anything anomalous.
        # New agents in their first day are noisy by nature.
        if baseline_count < self.min_baseline_sends:
            return AnomalyVerdict(
                is_anomalous=False,
                current_rate_per_hour=recent_rate,
                baseline_rate_per_hour=baseline_rate,
                multiplier=0.0,
                action=AnomalyAction.ALLOW,
                reason=(
                    f"insufficient baseline ({baseline_count} sends in last "
                    f"{self.baseline_window_s // 3600}h, need ≥{self.min_baseline_sends})"
                ),
            )

        ratio = recent_rate / baseline_rate if baseline_rate > 0 else float("inf")

        if ratio >= self.block_multiplier and action_mode == "block":
            return AnomalyVerdict(
                is_anomalous=True,
                current_rate_per_hour=recent_rate,
                baseline_rate_per_hour=baseline_rate,
                multiplier=ratio,
                action=AnomalyAction.BLOCK,
                reason=(
                    f"rate {recent_rate:.1f}/h is {ratio:.1f}× baseline "
                    f"{baseline_rate:.1f}/h (block mode)"
                ),
            )
        if ratio >= self.anomaly_multiplier:
            return AnomalyVerdict(
                is_anomalous=True,
                current_rate_per_hour=recent_rate,
                baseline_rate_per_hour=baseline_rate,
                multiplier=ratio,
                action=AnomalyAction.WARN,
                reason=(
                    f"rate {recent_rate:.1f}/h is {ratio:.1f}× baseline "
                    f"{baseline_rate:.1f}/h"
                ),
            )
        return AnomalyVerdict(
            is_anomalous=False,
            current_rate_per_hour=recent_rate,
            baseline_rate_per_hour=baseline_rate,
            multiplier=ratio,
            action=AnomalyAction.ALLOW,
            reason="within bounds",
        )

    def record_send(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        agent_id: int,
        timestamp: Optional[float] = None,
    ) -> None:
        """Append a send event to both windows."""
        ts = timestamp if timestamp is not None else time.time()
        client = _get_redis()
        if client is not None:
            try:
                key = _redis_key(ecosystem_id, channel, agent_id)
                # Use timestamp as both score and unique-ish member.
                client.zadd(key, {f"{ts}:{int(ts * 1_000_000) % 1_000_000}": ts})
                client.zremrangebyscore(key, 0, ts - self.baseline_window_s)
                client.expire(key, self.baseline_window_s * 2)
                return
            except Exception as e:
                logger.debug("[COMMS_ANOMALY] record_send failed: %s", e)
        # In-mem fallback.
        k = _key(ecosystem_id, channel, agent_id)
        bucket = [t for t in _inmem_sends.get(k, []) if t >= ts - self.baseline_window_s]
        bucket.append(ts)
        _inmem_sends[k] = bucket

    # ----- internals -------------------------------------------------------

    def _count(
        self,
        ecosystem_id: int,
        channel: str,
        agent_id: int,
        window_s: int,
    ) -> int:
        now = time.time()
        cutoff = now - window_s
        client = _get_redis()
        if client is not None:
            try:
                key = _redis_key(ecosystem_id, channel, agent_id)
                client.zremrangebyscore(key, 0, cutoff)
                return int(client.zcount(key, cutoff, "+inf") or 0)
            except Exception as e:
                logger.debug("[COMMS_ANOMALY] count failed: %s", e)
        # In-mem fallback.
        bucket = _inmem_sends.get(_key(ecosystem_id, channel, agent_id), [])
        return sum(1 for t in bucket if t >= cutoff)


# ----- test seam -----------------------------------------------------------

def _reset_state_for_tests() -> None:  # pragma: no cover
    global _redis_client, _redis_attempted
    _redis_client = None
    _redis_attempted = False
    _inmem_sends.clear()
