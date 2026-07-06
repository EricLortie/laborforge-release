"""Per-(tenant, channel, provider) circuit breaker for outbound comms.

State machine:

    closed       — calls flow normally; failures increment a rolling counter.
    open         — calls are short-circuited until the cooldown elapses.
    half_open    — one probe is allowed; success closes, failure re-opens.

State + counters live in Redis when reachable, in-process otherwise.
The shape mirrors :mod:`modules.providers.llm_guardrails` so operators see
one mental model across LLM and comms guards.

Why not the ``degradation_states`` table: that table is keyed by
``(scope, entity_id)`` where scope is one of agent/ecosystem/platform — it
can't represent per-provider state. Per-provider degradation is transient
and high-frequency, so Redis is the right backing store; long-lived
degradation surfaces through ``CommsProviderInstance.state`` instead.
"""

from __future__ import annotations

import logging
import os
from modules.redis_url import resolve_redis_url
import time
from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class BreakerState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


# Defaults — overridable per provider via YAML at construction time.
DEFAULT_FAILURE_THRESHOLD: int = int(os.getenv("COMMS_BREAKER_FAILURES", "10"))
DEFAULT_FAILURE_WINDOW_S: int = int(os.getenv("COMMS_BREAKER_WINDOW_S", "300"))
DEFAULT_COOLDOWN_S: int = int(os.getenv("COMMS_BREAKER_COOLDOWN_S", "300"))


# In-process fallback storage. Keyed by (ecosystem_id, channel, provider_name).
_inmem_failures: Dict[Tuple[int, str, str], List[float]] = {}
_inmem_state: Dict[Tuple[int, str, str], Tuple[BreakerState, float]] = {}
# state value: (BreakerState, opened_at_epoch)


_redis_client = None
_redis_attempted = False


class CommsRedisRequired(RuntimeError):
    """Raised when Redis is unreachable in a profile that requires it.

    Production (``LABORFORGE_ENV=prod``) treats Redis as a platform
    invariant: a Redis outage surfaces as a hard failure (worker dies
    → orchestrator restarts → retries) instead of silently degrading
    per-provider breaker state to an in-process fallback that would
    drift across workers.

    Dev / local profiles fail soft — in-mem fallback with a warning.

    There is no operator-facing env knob: the platform knows what
    profile it's in via ``modules.mcp_environment_profiles
    .get_current_environment``, and it picks the right behavior
    automatically. "Agents-as-code" platforms shouldn't require
    operators to remember to flip a safety switch at deploy time.

    See docs/architecture/EXTERNAL_COMMS_PRODUCTION_HARDENING.md item P0-3.
    """


def _redis_required() -> bool:
    """True when the current environment profile demands Redis.

    Resolves the platform's canonical environment via
    ``modules.mcp_environment_profiles.get_current_environment`` (which
    reads ``LABORFORGE_ENV`` with the standard 'local'/'dev'/'prod'
    normalization). Only ``prod`` requires Redis — everything else
    permits the in-mem fallback for dev convenience.

    The env-detection helper lookup is wrapped because it imports
    transitively from a few sibling modules; if the import fails for
    any reason (test stubs, partial environments), we conservatively
    return False (fail-soft) rather than turn every dev send into a
    hard error.
    """
    try:
        from modules.mcp_environment_profiles import get_current_environment
    except Exception:
        return False
    try:
        return get_current_environment() == "prod"
    except Exception:
        return False


def _get_redis():
    """Lazy Redis client.

    In ``COMMS_REDIS_REQUIRED=1`` mode (production): raises
    :class:`CommsRedisRequired` if Redis is unreachable. The caller
    propagates this up so the request fails fast — better to refuse
    than to enter the multi-worker drift state where Workers A and B
    each track different breaker history (and therefore make different
    short-circuit decisions for the same provider).

    Default mode (dev): returns ``None`` on failure with a warning,
    callers fall back to in-process state. Caches the failure so we
    don't probe on every breaker check; ``_reset_state_for_tests``
    clears the cache.
    """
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
        if _redis_required():
            logger.error(
                "[COMMS_BREAKER] LABORFORGE_ENV=prod but Redis is "
                "unreachable at %s: %s — failing closed (per-worker drift "
                "is unsafe in prod)",
                resolve_redis_url(), e,
            )
            raise CommsRedisRequired(
                f"comms breaker requires Redis in prod (LABORFORGE_ENV=prod) "
                f"but it's unreachable: {e}"
            ) from e
        logger.warning(
            "[COMMS_BREAKER] Redis unavailable; per-provider breaker state "
            "degraded to in-memory per-process fallback: %s",
            e,
        )
        return None


def _key(ecosystem_id: int, channel: str, provider_name: str) -> Tuple[int, str, str]:
    return (int(ecosystem_id), str(channel), str(provider_name))


def _redis_keys(ecosystem_id: int, channel: str, provider_name: str) -> Tuple[str, str]:
    """(failures_zset_key, state_hash_key)."""
    base = f"comms_breaker:{ecosystem_id}:{channel}:{provider_name}"
    return f"{base}:failures", f"{base}:state"


@dataclass
class BreakerConfig:
    failure_threshold: int = DEFAULT_FAILURE_THRESHOLD
    failure_window_s: int = DEFAULT_FAILURE_WINDOW_S
    cooldown_s: int = DEFAULT_COOLDOWN_S


class ProviderCircuitBreaker:
    """Per-(ecosystem, channel, provider) circuit breaker.

    Construct one per process; share across calls. Per-provider configuration
    lives in the ``BreakerConfig`` dict passed in (keyed by provider name) so
    a provider with a tighter SLA can have a smaller threshold without
    affecting others.
    """

    def __init__(
        self,
        *,
        per_provider_config: Optional[Dict[str, BreakerConfig]] = None,
        default_config: Optional[BreakerConfig] = None,
    ) -> None:
        self._configs: Dict[str, BreakerConfig] = per_provider_config or {}
        self._default = default_config or BreakerConfig()

    def _config_for(self, provider_name: str) -> BreakerConfig:
        return self._configs.get(provider_name, self._default)

    # ----- read ------------------------------------------------------------

    def is_open(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        provider_name: str,
    ) -> bool:
        """True if the breaker should short-circuit this call.

        Implicitly transitions ``open`` → ``half_open`` once the cooldown
        elapses, so the next call gets a probe.
        """
        state, opened_at = self._read_state(ecosystem_id, channel, provider_name)
        if state == BreakerState.CLOSED:
            return False
        cooldown = self._config_for(provider_name).cooldown_s
        if state == BreakerState.OPEN and (time.time() - opened_at) >= cooldown:
            self._write_state(
                ecosystem_id, channel, provider_name, BreakerState.HALF_OPEN, time.time()
            )
            return False  # let the probe through
        if state == BreakerState.HALF_OPEN:
            return False  # probe in flight; don't double-block
        return True

    def state_of(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        provider_name: str,
    ) -> BreakerState:
        return self._read_state(ecosystem_id, channel, provider_name)[0]

    # ----- write -----------------------------------------------------------

    def record_failure(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        provider_name: str,
        error: str,
    ) -> bool:
        """Record a failure; returns True if this call tripped the breaker.

        Caller is responsible for emitting ``COMMS_PROVIDER_DEGRADED`` if
        True — kept out of this module so we don't take a hard dep on the
        event-bus singleton from a guard primitive.
        """
        cfg = self._config_for(provider_name)
        now = time.time()
        cutoff = now - cfg.failure_window_s
        recent = self._record_and_count(
            ecosystem_id, channel, provider_name, now, cutoff
        )
        state, _ = self._read_state(ecosystem_id, channel, provider_name)
        if state == BreakerState.HALF_OPEN:
            # Probe failed; re-open with a fresh cooldown.
            self._write_state(
                ecosystem_id, channel, provider_name, BreakerState.OPEN, now
            )
            logger.warning(
                "[COMMS_BREAKER] %s/%s/%s probe failed (%s); reopening cooldown=%ss",
                ecosystem_id, channel, provider_name, error, cfg.cooldown_s,
            )
            return True
        if state == BreakerState.CLOSED and recent >= cfg.failure_threshold:
            self._write_state(
                ecosystem_id, channel, provider_name, BreakerState.OPEN, now
            )
            logger.warning(
                "[COMMS_BREAKER] %s/%s/%s tripped: %d failures in %ds; cooldown=%ss",
                ecosystem_id, channel, provider_name,
                recent, cfg.failure_window_s, cfg.cooldown_s,
            )
            return True
        return False

    def record_success(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        provider_name: str,
    ) -> bool:
        """Record a success; returns True if this success closed an
        open/half-open breaker."""
        state, _ = self._read_state(ecosystem_id, channel, provider_name)
        if state == BreakerState.CLOSED:
            return False
        # half_open → closed (probe succeeded). open → closed (rare; e.g.
        # an external call that bypassed is_open).
        self._write_state(
            ecosystem_id, channel, provider_name, BreakerState.CLOSED, 0.0
        )
        self._reset_failures(ecosystem_id, channel, provider_name)
        logger.info(
            "[COMMS_BREAKER] %s/%s/%s recovered (was %s)",
            ecosystem_id, channel, provider_name, state.value,
        )
        return True

    # ----- backing store ---------------------------------------------------

    def _read_state(
        self, ecosystem_id: int, channel: str, provider_name: str
    ) -> Tuple[BreakerState, float]:
        client = _get_redis()
        if client is not None:
            try:
                _, state_key = _redis_keys(ecosystem_id, channel, provider_name)
                raw = client.hgetall(state_key) or {}
                if raw:
                    return (
                        BreakerState(raw.get("state", BreakerState.CLOSED.value)),
                        float(raw.get("opened_at", 0.0) or 0.0),
                    )
                return (BreakerState.CLOSED, 0.0)
            except Exception as e:
                logger.debug("[COMMS_BREAKER] state read failed: %s", e)
        k = _key(ecosystem_id, channel, provider_name)
        return _inmem_state.get(k, (BreakerState.CLOSED, 0.0))

    def _write_state(
        self,
        ecosystem_id: int,
        channel: str,
        provider_name: str,
        state: BreakerState,
        opened_at: float,
    ) -> None:
        client = _get_redis()
        if client is not None:
            try:
                _, state_key = _redis_keys(ecosystem_id, channel, provider_name)
                client.hset(state_key, mapping={"state": state.value, "opened_at": opened_at})
                client.expire(state_key, max(60, self._default.cooldown_s * 4))
                _inmem_state[_key(ecosystem_id, channel, provider_name)] = (state, opened_at)
                return
            except Exception as e:
                logger.debug("[COMMS_BREAKER] state write failed: %s", e)
        _inmem_state[_key(ecosystem_id, channel, provider_name)] = (state, opened_at)

    def _record_and_count(
        self,
        ecosystem_id: int,
        channel: str,
        provider_name: str,
        now: float,
        cutoff: float,
    ) -> int:
        client = _get_redis()
        if client is not None:
            try:
                fail_key, _ = _redis_keys(ecosystem_id, channel, provider_name)
                pipe = client.pipeline()
                pipe.zadd(fail_key, {f"{now}:{int(now*1000) % 1_000_000}": now})
                pipe.zremrangebyscore(fail_key, 0, cutoff)
                pipe.zcard(fail_key)
                pipe.expire(fail_key, max(60, self._default.failure_window_s * 2))
                _, _, count, _ = pipe.execute()
                return int(count or 0)
            except Exception as e:
                logger.debug("[COMMS_BREAKER] failure record failed: %s", e)
        # In-mem fallback.
        k = _key(ecosystem_id, channel, provider_name)
        bucket = [t for t in _inmem_failures.get(k, []) if t >= cutoff]
        bucket.append(now)
        _inmem_failures[k] = bucket
        return len(bucket)

    def _reset_failures(
        self, ecosystem_id: int, channel: str, provider_name: str
    ) -> None:
        client = _get_redis()
        if client is not None:
            try:
                fail_key, _ = _redis_keys(ecosystem_id, channel, provider_name)
                client.delete(fail_key)
            except Exception as e:
                logger.debug("[COMMS_BREAKER] failure reset failed: %s", e)
        _inmem_failures.pop(_key(ecosystem_id, channel, provider_name), None)


# ----- test seam -----------------------------------------------------------

def _reset_state_for_tests() -> None:  # pragma: no cover
    """Wipe in-memory state. Tests only — does not touch Redis."""
    global _redis_client, _redis_attempted
    _redis_client = None
    _redis_attempted = False
    _inmem_failures.clear()
    _inmem_state.clear()
