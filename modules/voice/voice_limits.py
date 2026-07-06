"""
Voice session limits — admission control and in-session metering for the
browser voice pipeline (and any other transport that brokers paid STT/TTS).

Configuration lives under ``voice_config.limits`` and resolves through the
cascading config (ecosystem -> admin ecosystem -> voice defaults, which carry
no ``limits`` block — so presence of the block is always an operator choice)::

    voice_config:
      limits:
        session_max_seconds: ...        # hard close per session
        per_ip_concurrent: ...          # concurrent sessions per client IP
        ecosystem_daily_minutes: ...    # wall-clock voice minutes per UTC day
        platform_daily_minutes: ...     # read from the ADMIN ecosystem only
        anonymous:
          enabled: true                 # the public-voice switch
          session_max_seconds: ...      # tier overrides of the knobs above
          per_ip_concurrent: ...
          sessions_per_hour_per_ip: ...
        authenticated:
          session_max_seconds: ...
          sessions_per_hour: ...

There are deliberately NO numeric defaults in this module. A cap that exists
is operator configuration; a cap that is absent means:

- **anonymous** sessions are refused (fail-closed — an unlimited paid public
  surface is a misconfiguration, not a default), and
- **authenticated** sessions keep the legacy behavior (per-agent
  ``chat_rate_limits`` hourly window enforced by the endpoint), with the new
  caps inactive until configured.

Counters are Redis-backed (shared across api workers). When Redis is
unavailable the guard follows the same posture as ``modules.auth.rate_limiter``:
refuse in production (an unenforceable limit on a paid surface is worse than
honest refusal), fall back to in-process counters in local single-worker dev.

Full schema + operator guidance: docs/architecture/VOICE_RATE_LIMITS.md
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Awaitable, Callable, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

REDIS_PREFIX = "voice:limits"

# Cadence of the in-session metering loop. An implementation detail, not an
# operator knob: a runaway session can overshoot a budget by at most one tick.
METERING_TICK_SECONDS = 15

# Orphan protection for the per-IP concurrency counter: if a process dies
# without decrementing, the key self-heals this long after the session's own
# duration cap would have closed it.
CONCURRENCY_TTL_SLACK_SECONDS = 300

# Daily minute counters carry yesterday+today; expire safely past rollover.
DAILY_KEY_TTL_SECONDS = 50 * 3600

# WebSocket close codes (application 4xxx range, matching the voice endpoints'
# existing 4400/4401/4403 usage).
CLOSE_POLICY = 4403        # surface not enabled / fail-closed refusal
CLOSE_LIMIT = 4429         # a cap or budget was reached
CLOSE_UNAVAILABLE = 4503   # limiter backend unavailable (production)


class VoiceLimitDenied(Exception):
    """Admission refused. ``code`` is a WS close code, ``reason`` user-facing."""

    def __init__(self, code: int, reason: str):
        self.code = code
        self.reason = reason
        super().__init__(reason)


@dataclass
class ResolvedVoiceLimits:
    """Effective limits for one prospective session (tier already applied)."""

    anonymous: bool
    configured: bool = False               # voice_config.limits block present
    anonymous_enabled: Optional[bool] = None
    session_max_seconds: Optional[int] = None
    per_ip_concurrent: Optional[int] = None
    sessions_per_hour: Optional[int] = None
    ecosystem_daily_minutes: Optional[int] = None
    platform_daily_minutes: Optional[int] = None

    def missing_anonymous_caps(self) -> list:
        """Knobs the fail-closed anonymous contract requires but are absent."""
        required = {
            "anonymous.enabled": self.anonymous_enabled is True,
            "session_max_seconds": self.session_max_seconds is not None,
            "per_ip_concurrent": self.per_ip_concurrent is not None,
            "anonymous.sessions_per_hour_per_ip": self.sessions_per_hour is not None,
            "ecosystem_daily_minutes": self.ecosystem_daily_minutes is not None,
            "platform_daily_minutes (admin ecosystem)": self.platform_daily_minutes is not None,
        }
        return [name for name, present in required.items() if not present]


def _as_positive_int(value) -> Optional[int]:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def resolve_voice_limits(
    db,
    ecosystem_id: int,
    *,
    anonymous: bool,
    config_manager=None,
) -> ResolvedVoiceLimits:
    """Resolve the effective limits for a prospective session.

    ``config_manager`` is injectable for tests; defaults to
    ``CascadingConfigManager(db)``.
    """
    from modules.constants import ADMIN_ECOSYSTEM_ID

    if config_manager is None:
        from modules.cascading_config import CascadingConfigManager

        config_manager = CascadingConfigManager(db)

    voice_config, _source, _inherited = config_manager.get_voice_config(ecosystem_id)
    limits = voice_config.get("limits") if isinstance(voice_config, dict) else None
    if not isinstance(limits, dict):
        limits = None

    # The platform-wide cap is a platform knob: always read from the admin
    # ecosystem's voice_config, never from the tenant's.
    if ecosystem_id == ADMIN_ECOSYSTEM_ID:
        platform_limits = limits
    else:
        admin_voice, _s, _i = config_manager.get_voice_config(ADMIN_ECOSYSTEM_ID)
        platform_limits = admin_voice.get("limits") if isinstance(admin_voice, dict) else None
        if not isinstance(platform_limits, dict):
            platform_limits = None
    platform_daily = _as_positive_int((platform_limits or {}).get("platform_daily_minutes"))

    if limits is None:
        return ResolvedVoiceLimits(
            anonymous=anonymous,
            configured=False,
            platform_daily_minutes=platform_daily,
        )

    tier_raw = limits.get("anonymous" if anonymous else "authenticated")
    tier = tier_raw if isinstance(tier_raw, dict) else {}

    def pick(name: str) -> Optional[int]:
        return _as_positive_int(tier.get(name, limits.get(name)))

    return ResolvedVoiceLimits(
        anonymous=anonymous,
        configured=True,
        anonymous_enabled=(tier.get("enabled") is True) if anonymous else None,
        session_max_seconds=pick("session_max_seconds"),
        per_ip_concurrent=pick("per_ip_concurrent"),
        sessions_per_hour=_as_positive_int(
            tier.get("sessions_per_hour_per_ip" if anonymous else "sessions_per_hour")
        ),
        ecosystem_daily_minutes=_as_positive_int(limits.get("ecosystem_daily_minutes")),
        platform_daily_minutes=platform_daily,
    )


def ws_client_ip(websocket) -> str:
    """Client IP for a WebSocket handshake, preferring the proxy-set header.

    Mirrors ``modules.api.public.utils.get_client_ip``: first X-Forwarded-For
    hop, falling back to the socket peer. Behind the web nginx the peer
    address is always the proxy, so the header is the only per-client signal.
    """
    try:
        forwarded = websocket.headers.get("x-forwarded-for")
    except Exception:
        forwarded = None
    if forwarded:
        return forwarded.split(",")[0].strip()
    client = getattr(websocket, "client", None)
    return client.host if client else "unknown"


def _utc_day() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


class _MemoryCounters:
    """Single-process fallback used only outside production (dev parity with
    modules.auth.rate_limiter). Not multi-worker safe by design."""

    def __init__(self):
        self.values: Dict[str, float] = {}

    def incr(self, key: str) -> int:
        self.values[key] = self.values.get(key, 0) + 1
        return int(self.values[key])

    def decr(self, key: str) -> int:
        self.values[key] = max(0, self.values.get(key, 0) - 1)
        return int(self.values[key])

    def expire(self, key: str, ttl: int) -> None:  # pragma: no cover - no-op
        return None

    def get(self, key: str):
        return self.values.get(key)

    def incrbyfloat(self, key: str, amount: float) -> float:
        self.values[key] = self.values.get(key, 0.0) + amount
        return self.values[key]


_memory_counters = _MemoryCounters()


def _is_production() -> bool:
    try:
        from modules.mcp_environment_profiles import get_current_environment

        return get_current_environment() == "prod"
    except Exception:  # pragma: no cover - defensive
        return False


def _default_counters():
    """Redis when available; in-process counters only outside production."""
    try:
        from modules.cache_manager import get_redis_client

        client = get_redis_client()
    except Exception:
        client = None
    if client is not None:
        return client, "redis"
    if _is_production():
        return None, "unavailable"
    logger.warning(
        "[VOICE_LIMITS] Redis unavailable — using in-process counters "
        "(single-worker dev fallback; NOT valid in production)"
    )
    return _memory_counters, "memory"


class VoiceSessionGuard:
    """Admission + lifetime enforcement for one voice session.

    Lifecycle::

        limits = resolve_voice_limits(db, eco_id, anonymous=anon)
        guard = VoiceSessionGuard.admit(db, limits=limits, ...)  # may raise
        task = asyncio.create_task(guard.metering_loop(on_limit))
        ...session runs...
        task.cancel(); guard.release()

    ``release()`` is idempotent and safe to call from a ``finally`` block.
    """

    def __init__(
        self,
        *,
        ecosystem_id: int,
        agent_id: Optional[int],
        conversation_id: Optional[int],
        user_id: Optional[int],
        client_ip: str,
        limits: ResolvedVoiceLimits,
        session_key: str,
        transport: str = "websocket",
        counters=None,
    ):
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self.conversation_id = conversation_id
        self.user_id = user_id
        self.client_ip = client_ip
        self.limits = limits
        self.session_key = session_key
        self.transport = transport
        self._counters = counters
        self._conc_key = f"{REDIS_PREFIX}:conc:{ecosystem_id}:{client_ip}"
        self._holds_concurrency_slot = False
        self._released = False
        self._started_monotonic: Optional[float] = None
        self._last_tick_monotonic: Optional[float] = None
        self._voice_session_row_id: Optional[int] = None

    # ------------------------------------------------------------------
    # Admission
    # ------------------------------------------------------------------
    @classmethod
    def admit(
        cls,
        db,
        *,
        ecosystem_id: int,
        agent_id: Optional[int],
        conversation_id: Optional[int],
        user_id: Optional[int],
        client_ip: str,
        limits: ResolvedVoiceLimits,
        session_key: str,
        transport: str = "websocket",
        counters=None,
    ) -> "VoiceSessionGuard":
        """Check every configured cap and reserve the session's slot.

        Raises VoiceLimitDenied on refusal. On success the returned guard
        holds a concurrency slot (when configured) and an active VoiceSession
        row, and MUST be released via ``release()``.
        """
        if limits.anonymous:
            if not limits.configured:
                raise VoiceLimitDenied(
                    CLOSE_POLICY,
                    "Public voice chat is not enabled for this ecosystem.",
                )
            missing = limits.missing_anonymous_caps()
            if missing:
                # Operator-actionable: anonymous voice stays closed until every
                # cost cap is explicitly configured.
                logger.warning(
                    "[VOICE_LIMITS] Refusing anonymous voice for ecosystem %s — "
                    "voice_config.limits is missing: %s",
                    ecosystem_id,
                    ", ".join(missing),
                )
                raise VoiceLimitDenied(
                    CLOSE_POLICY,
                    "Public voice chat is not enabled for this ecosystem.",
                )

        guard = cls(
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            user_id=user_id,
            client_ip=client_ip,
            limits=limits,
            session_key=session_key,
            transport=transport,
            counters=counters,
        )

        needs_counters = limits.configured and any(
            value is not None
            for value in (
                limits.per_ip_concurrent,
                limits.ecosystem_daily_minutes,
                limits.platform_daily_minutes,
            )
        )
        if needs_counters and guard._counters is None:
            guard._counters, backend = _default_counters()
            if guard._counters is None:
                # Production with Redis down: refuse rather than run uncounted.
                logger.error(
                    "[VOICE_LIMITS] Redis unavailable in production — refusing "
                    "voice session for ecosystem %s (fail-closed)",
                    ecosystem_id,
                )
                raise VoiceLimitDenied(
                    CLOSE_UNAVAILABLE,
                    "Voice chat is temporarily unavailable. Please try again shortly.",
                )

        if limits.configured:
            guard._check_hourly_window(db)
            guard._acquire_concurrency_slot()
            try:
                guard._check_daily_budgets_for_admission()
            except VoiceLimitDenied:
                guard._release_concurrency_slot()
                raise

        guard._started_monotonic = time.monotonic()
        guard._last_tick_monotonic = guard._started_monotonic
        guard._create_session_row(db)
        return guard

    def _check_hourly_window(self, db) -> None:
        if self.limits.sessions_per_hour is None:
            return
        from modules.middleware import check_rate_limit, increment_rate_limit

        if self.user_id:
            identifier, identifier_type = f"user_{self.user_id}", "user"
        else:
            identifier, identifier_type = f"ip_{self.client_ip}", "ip"
        resource_id = self.agent_id or 0
        allowed, _retry_after = check_rate_limit(
            db,
            identifier,
            identifier_type,
            "voice_session",
            resource_id,
            {"per_hour": self.limits.sessions_per_hour},
            "hour",
        )
        if not allowed:
            raise VoiceLimitDenied(
                CLOSE_LIMIT,
                "You've reached the voice chat limit. Please try again in about an hour.",
            )
        increment_rate_limit(db, identifier, identifier_type, "voice_session", resource_id)

    def _acquire_concurrency_slot(self) -> None:
        cap = self.limits.per_ip_concurrent
        if cap is None or self._counters is None:
            return
        try:
            count = int(self._counters.incr(self._conc_key))
            ttl = (self.limits.session_max_seconds or 0) + CONCURRENCY_TTL_SLACK_SECONDS
            self._counters.expire(self._conc_key, ttl)
        except VoiceLimitDenied:
            raise
        except Exception as exc:
            raise VoiceLimitDenied(
                CLOSE_UNAVAILABLE,
                "Voice chat is temporarily unavailable. Please try again shortly.",
            ) from exc
        if count > cap:
            try:
                self._counters.decr(self._conc_key)
            except Exception:  # pragma: no cover - best effort
                pass
            raise VoiceLimitDenied(
                CLOSE_LIMIT,
                "Too many simultaneous voice sessions from your connection. "
                "Close one and try again.",
            )
        self._holds_concurrency_slot = True

    def _release_concurrency_slot(self) -> None:
        if not self._holds_concurrency_slot or self._counters is None:
            return
        self._holds_concurrency_slot = False
        try:
            self._counters.decr(self._conc_key)
        except Exception:  # pragma: no cover - TTL self-heals
            logger.debug("[VOICE_LIMITS] concurrency decrement failed", exc_info=True)

    # ------------------------------------------------------------------
    # Daily minute budgets
    # ------------------------------------------------------------------
    def _eco_minutes_key(self) -> str:
        return f"{REDIS_PREFIX}:min:eco:{self.ecosystem_id}:{_utc_day()}"

    def _platform_minutes_key(self) -> str:
        return f"{REDIS_PREFIX}:min:platform:{_utc_day()}"

    @staticmethod
    def _read_float(counters, key: str) -> float:
        try:
            raw = counters.get(key)
        except Exception:
            return 0.0
        try:
            return float(raw) if raw is not None else 0.0
        except (TypeError, ValueError):
            return 0.0

    def _check_daily_budgets_for_admission(self) -> None:
        """Refuse new sessions once a daily budget is already exhausted."""
        if self._counters is None:
            return
        eco_budget = self.limits.ecosystem_daily_minutes
        if eco_budget is not None:
            if self._read_float(self._counters, self._eco_minutes_key()) >= eco_budget:
                raise VoiceLimitDenied(
                    CLOSE_LIMIT,
                    "This ecosystem's daily voice budget has been used up. "
                    "Please try again tomorrow.",
                )
        platform_budget = self.limits.platform_daily_minutes
        if platform_budget is not None:
            if self._read_float(self._counters, self._platform_minutes_key()) >= platform_budget:
                raise VoiceLimitDenied(
                    CLOSE_LIMIT,
                    "Voice chat is temporarily unavailable (daily capacity reached). "
                    "Please try again tomorrow.",
                )

    def _record_elapsed_minutes(self) -> Tuple[float, float]:
        """Add wall-clock since the last tick to the day counters.

        Returns (ecosystem_total, platform_total) minutes after the update.
        """
        now = time.monotonic()
        last = self._last_tick_monotonic or now
        self._last_tick_monotonic = now
        elapsed_minutes = max(0.0, (now - last) / 60.0)
        if self._counters is None:
            return 0.0, 0.0
        eco_total = platform_total = 0.0
        try:
            if elapsed_minutes > 0:
                eco_total = float(
                    self._counters.incrbyfloat(self._eco_minutes_key(), elapsed_minutes)
                )
                platform_total = float(
                    self._counters.incrbyfloat(self._platform_minutes_key(), elapsed_minutes)
                )
                self._counters.expire(self._eco_minutes_key(), DAILY_KEY_TTL_SECONDS)
                self._counters.expire(self._platform_minutes_key(), DAILY_KEY_TTL_SECONDS)
            else:
                eco_total = self._read_float(self._counters, self._eco_minutes_key())
                platform_total = self._read_float(self._counters, self._platform_minutes_key())
        except Exception:
            logger.warning("[VOICE_LIMITS] minute metering write failed", exc_info=True)
        return eco_total, platform_total

    def _limit_breach(self, eco_total: float, platform_total: float) -> Optional[Tuple[int, str]]:
        """Pure cap evaluation — separated from the loop for testability."""
        if self.limits.session_max_seconds is not None and self._started_monotonic is not None:
            if time.monotonic() - self._started_monotonic >= self.limits.session_max_seconds:
                return (
                    CLOSE_LIMIT,
                    "This voice session reached its maximum length and was closed.",
                )
        eco_budget = self.limits.ecosystem_daily_minutes
        if eco_budget is not None and eco_total >= eco_budget:
            return (
                CLOSE_LIMIT,
                "This ecosystem's daily voice budget has been used up.",
            )
        platform_budget = self.limits.platform_daily_minutes
        if platform_budget is not None and platform_total >= platform_budget:
            return (
                CLOSE_LIMIT,
                "Voice chat daily capacity has been reached.",
            )
        return None

    # ------------------------------------------------------------------
    # In-session enforcement
    # ------------------------------------------------------------------
    async def metering_loop(
        self,
        on_limit: Callable[[int, str], Awaitable[None]],
    ) -> None:
        """Meter minutes and enforce duration/budget caps until released.

        ``on_limit(code, reason)`` is awaited exactly once when a cap trips;
        the caller is responsible for closing the transport (which unwinds
        the endpoint's ``finally`` and releases the guard).
        """
        if not self.limits.configured:
            return
        while not self._released:
            try:
                await asyncio.sleep(METERING_TICK_SECONDS)
            except asyncio.CancelledError:
                return
            if self._released:
                return
            eco_total, platform_total = self._record_elapsed_minutes()
            breach = self._limit_breach(eco_total, platform_total)
            if breach is not None:
                code, reason = breach
                logger.info(
                    "[VOICE_LIMITS] closing session %s (ecosystem=%s): %s",
                    self.session_key,
                    self.ecosystem_id,
                    reason,
                )
                try:
                    await on_limit(code, reason)
                except Exception:  # pragma: no cover - caller's close failed
                    logger.warning("[VOICE_LIMITS] on_limit callback failed", exc_info=True)
                return

    # ------------------------------------------------------------------
    # Session row (observability — enforcement never depends on it)
    # ------------------------------------------------------------------
    def _create_session_row(self, db) -> None:
        try:
            from modules.models import VoiceSession

            row = VoiceSession(
                session_id=self.session_key,
                room_name=f"{self.transport}:{self.ecosystem_id}:{self.agent_id or 0}",
                ecosystem_id=self.ecosystem_id,
                agent_id=self.agent_id,
                user_id=self.user_id,
                conversation_id=self.conversation_id,
                status="active",
                started_at=datetime.now(timezone.utc),
                session_metadata={
                    "transport": self.transport,
                    "anonymous": self.user_id is None,
                    "client_ip": self.client_ip,
                    "limits_configured": self.limits.configured,
                },
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            self._voice_session_row_id = row.id
        except Exception:
            logger.warning("[VOICE_LIMITS] could not persist VoiceSession row", exc_info=True)
            try:
                db.rollback()
            except Exception:  # pragma: no cover
                pass

    def _finalize_session_row(self, status: str) -> None:
        if self._voice_session_row_id is None:
            return
        try:
            from modules.database import SessionLocal
            from modules.models import VoiceSession

            db = SessionLocal()
            try:
                row = (
                    db.query(VoiceSession)
                    .filter(VoiceSession.id == self._voice_session_row_id)
                    .first()
                )
                if row is not None:
                    ended = datetime.now(timezone.utc)
                    row.status = status
                    row.ended_at = ended
                    if self._started_monotonic is not None:
                        row.duration_seconds = int(
                            time.monotonic() - self._started_monotonic
                        )
                    db.commit()
            finally:
                db.close()
        except Exception:
            logger.warning("[VOICE_LIMITS] could not finalize VoiceSession row", exc_info=True)

    # ------------------------------------------------------------------
    # Release
    # ------------------------------------------------------------------
    def release(self, *, status: str = "ended") -> None:
        """Idempotent teardown: final minute increment, slot release, row close."""
        if self._released:
            return
        self._released = True
        try:
            self._record_elapsed_minutes()
        except Exception:  # pragma: no cover - best effort
            pass
        self._release_concurrency_slot()
        self._finalize_session_row(status)


def voice_usage_snapshot(db, ecosystem_id: int) -> Dict[str, object]:
    """Operator-facing usage/limits snapshot (admin voice-protection endpoint)."""
    limits_anon = resolve_voice_limits(db, ecosystem_id, anonymous=True)
    limits_auth = resolve_voice_limits(db, ecosystem_id, anonymous=False)
    counters, backend = _default_counters()

    eco_key = f"{REDIS_PREFIX}:min:eco:{ecosystem_id}:{_utc_day()}"
    platform_key = f"{REDIS_PREFIX}:min:platform:{_utc_day()}"
    eco_used = VoiceSessionGuard._read_float(counters, eco_key) if counters else None
    platform_used = (
        VoiceSessionGuard._read_float(counters, platform_key) if counters else None
    )

    active_sessions = None
    try:
        from modules.models import VoiceSession

        active_sessions = (
            db.query(VoiceSession)
            .filter(
                VoiceSession.ecosystem_id == ecosystem_id,
                VoiceSession.status == "active",
            )
            .count()
        )
    except Exception:
        logger.debug("[VOICE_LIMITS] active session count failed", exc_info=True)

    return {
        "ecosystem_id": ecosystem_id,
        "limits_configured": limits_auth.configured,
        "anonymous_voice_enabled": (
            limits_anon.configured and not limits_anon.missing_anonymous_caps()
        ),
        "anonymous_missing_caps": limits_anon.missing_anonymous_caps()
        if limits_anon.configured
        else None,
        "counter_backend": backend,
        "today": {
            "ecosystem_minutes_used": round(eco_used, 2) if eco_used is not None else None,
            "ecosystem_daily_minutes": limits_auth.ecosystem_daily_minutes,
            "platform_minutes_used": round(platform_used, 2)
            if platform_used is not None
            else None,
            "platform_daily_minutes": limits_auth.platform_daily_minutes,
        },
        "active_sessions": active_sessions,
        "tiers": {
            "anonymous": {
                "enabled": limits_anon.anonymous_enabled,
                "session_max_seconds": limits_anon.session_max_seconds,
                "per_ip_concurrent": limits_anon.per_ip_concurrent,
                "sessions_per_hour_per_ip": limits_anon.sessions_per_hour,
            },
            "authenticated": {
                "session_max_seconds": limits_auth.session_max_seconds,
                "per_ip_concurrent": limits_auth.per_ip_concurrent,
                "sessions_per_hour": limits_auth.sessions_per_hour,
            },
        },
    }
