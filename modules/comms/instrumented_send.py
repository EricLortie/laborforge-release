"""Reliability wrapper around any outbound comms call.

Each channel already has its own provider-resolution path (EmailProvider,
PhoneProvider, CommunicationProvider DB tables). This module doesn't
replace that — it adds the cross-cutting Phase 0 reliability behavior
*around* the existing send call:

  - Pre-call: short-circuit if circuit breaker is open.
  - Pre-call: anomaly check; emit warning event if rate is elevated.
  - Post-call success: record breaker success, increment cost counter.
  - Post-call failure: record breaker failure, enqueue DLQ if retryable.

The shape lets each channel adopt it incrementally with a one-line wrap:

    result = await instrumented_send(
        ecosystem_id=eco_id,
        channel="email",
        provider_name=provider_cfg.provider_name,
        idempotency_key=f"email:{message.id}",
        payload=message.as_dict(),
        send_coro=lambda: provider.send_email(message),
    )

The wrapper does NOT change behavior of a successful send — `result` is
whatever `send_coro` returns. Callers that rely on the original return
type keep their downstream code unchanged.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

from sqlalchemy.orm import Session

from modules.comms.compliance import (
    OptOutService,
    channel_subject_to_tcpa,
    check_send_window,
    resolve_window_for_channel,
)
from modules.comms.send_result_protocol import (
    SendResultLike,
    SendResultWithErrorKind,
)
from modules.comms.reliability import (
    AnomalyAction,
    DeadLetterQueue,
    ProviderCircuitBreaker,
    ProviderRateLimiter,
    SendRateAnomalyDetector,
    resolve_rate_config,
)
from modules.monitoring.event_bus import (
    MonitoringEvent,
    MonitoringEventBus,
    MonitoringEventType,
)

logger = logging.getLogger(__name__)


# Module-level singletons so the in-memory breaker/anomaly/limiter state
# is shared across every call site in a single process. Per-tenant
# isolation is keyed inside the primitives, not via separate instances.
_breaker = ProviderCircuitBreaker()
_anomaly = SendRateAnomalyDetector()
_rate_limiter = ProviderRateLimiter()


def get_default_breaker() -> ProviderCircuitBreaker:
    """Hook for tests / callers that want to share the breaker."""
    return _breaker


def get_default_anomaly_detector() -> SendRateAnomalyDetector:
    return _anomaly


def get_default_rate_limiter() -> ProviderRateLimiter:
    return _rate_limiter


# ============================================================================
# Result wrapper
# ============================================================================


@dataclass
class InstrumentedSendOutcome:
    """What the wrapper saw and decided.

    ``result`` is whatever the underlying ``send_coro`` returned (or None
    if the call was short-circuited). ``status`` describes what the
    wrapper itself did so callers can branch on it without inspecting
    breaker state directly.
    """
    status: str  # 'sent' | 'breaker_open' | 'failed_retried' | 'failed_permanent'
    result: Any
    breaker_was_open: bool
    enqueued_to_dlq: bool
    last_error: Optional[str] = None


class CircuitBreakerOpen(RuntimeError):
    """Raised when the wrapper short-circuits because the breaker is open
    AND the caller asked for hard enforcement (raise_on_breaker_open=True)."""


def _load_tcpa_windows_from_cascade(
    db: Session, ecosystem_id: int,
) -> Optional[Dict[str, Any]]:
    """Resolve ``comms_preferences.tcpa_windows`` from the cascading config.

    Walks ecosystem.settings → admin (id=1).settings → None. Used by
    :func:`instrumented_send` when the caller hasn't passed an explicit
    override. Returning None lets the call site fall through to the
    library default in :func:`resolve_window_for_channel`.

    Best-effort: any DB exception (e.g. session torn down, container
    restart mid-call) returns None rather than raising. TCPA enforcement
    failing closed in degenerate cases is fine — the worst that happens
    is one window's worth of sends use the library defaults.
    """
    try:
        from modules.cascading_config import CascadingConfigManager
    except Exception:
        return None
    try:
        cfg = CascadingConfigManager(db).get_setting(
            ecosystem_id, "comms_preferences.tcpa_windows", default=None,
        )
    except Exception:
        logger.debug(
            "[COMMS] cascading_config lookup for tcpa_windows failed; "
            "falling back to library default",
            exc_info=True,
        )
        return None
    if cfg is None or isinstance(cfg, dict):
        return cfg
    # Defensive: cascade returned a non-dict (corrupt settings).
    logger.warning(
        "[COMMS] tcpa_windows in eco %s settings is not a mapping (got %s); "
        "ignoring", ecosystem_id, type(cfg).__name__,
    )
    return None


def _opt_out_blocked_outcome(reason: str) -> "InstrumentedSendOutcome":
    """Standard outcome for an opt-out short-circuit.

    Distinct from a breaker short-circuit — there's no DLQ entry (we
    never want to retry a send to an opted-out recipient) and the
    status is ``failed_permanent`` so the caller sees this as a
    deliberate refusal rather than an upstream failure.
    """
    return InstrumentedSendOutcome(
        status="failed_permanent",
        result=None,
        breaker_was_open=False,
        enqueued_to_dlq=False,
        last_error=reason,
    )


# ============================================================================
# Heuristics — should this exception/result be retried?
# ============================================================================


# Names of HTTP/network exceptions we treat as transient. Matched by
# class name to avoid hard deps on httpx/requests/aiohttp from this module.
_TRANSIENT_EXCEPTION_NAMES = {
    "ConnectionError", "ConnectionResetError", "ConnectionRefusedError",
    "TimeoutError", "ReadTimeout", "ConnectTimeout", "PoolTimeout",
    "RemoteProtocolError", "ProtocolError",
    "ServerDisconnectedError", "ClientConnectionError", "ClientOSError",
    "RequestException",
}


def _classify_exception(exc: BaseException) -> str:
    """Classify an exception as 'transient' | 'permanent' | 'rate_limit'.

    Rate-limit detection is name-based (provider SDKs vary). Anything we
    don't recognize as transient is treated as permanent — safer to log
    one bad message than to retry-storm a bug.
    """
    name = type(exc).__name__
    msg = str(exc).lower()
    if name in _TRANSIENT_EXCEPTION_NAMES:
        return "transient"
    if "rate limit" in msg or "too many requests" in msg or "429" in msg:
        return "rate_limit"
    if "timeout" in name.lower() or "timed out" in msg:
        return "transient"
    return "permanent"


def _classify_result_failure(result: Any) -> Tuple[str, str]:
    """Inspect a falsey/error result object for retry classification.

    Returns ``(error_kind, error_message)``. Prefers the
    :class:`SendResultLike` Protocol path — when the result satisfies
    the contract and carries an explicit ``error_kind`` set by the
    provider, we trust it (provider knows its own error semantics
    better than our text-classifier). Otherwise text-classify from the
    error message via the legacy duck-typed path so older result types
    keep working.
    """
    # Protocol path: trust the provider's classification if present.
    # Only the richer SendResultWithErrorKind shape exposes error_kind;
    # legacy result types fall through to text classification below.
    if isinstance(result, SendResultWithErrorKind):
        kind = result.error_kind
        msg = result.error_message or ""
        if kind in ("transient", "permanent", "rate_limit"):
            return kind, msg

    err = ""
    for attr in ("error_message", "error", "message"):
        v = getattr(result, attr, None)
        if v:
            err = str(v)
            break
    low = err.lower()
    if "rate limit" in low or "429" in low or "too many requests" in low:
        return "rate_limit", err
    if any(s in low for s in ("invalid", "not found", "forbidden", "unauthorized", "401", "403", "404")):
        return "permanent", err
    return "transient", err or "send returned success=False"


# ============================================================================
# Core wrapper
# ============================================================================


async def instrumented_send(
    *,
    db: Session,
    ecosystem_id: int,
    channel: str,
    provider_name: str,
    idempotency_key: str,
    payload: Dict[str, Any],
    send_coro: Callable[[], Awaitable[Any]],
    agent_id: Optional[int] = None,
    recipient: Optional[str] = None,
    tcpa_windows_config: Optional[Dict[str, Any]] = None,
    provider_rate_config: Optional[Dict[str, float]] = None,
    raise_on_breaker_open: bool = False,
    estimated_cost_usd: float = 0.0,
    max_retries: int = 5,
    treat_failure_result: bool = True,
) -> InstrumentedSendOutcome:
    """Run ``send_coro`` with circuit-breaker + DLQ + anomaly instrumentation.

    Args:
        db: SQLAlchemy session for DLQ writes. Caller owns the transaction.
        ecosystem_id: Tenant scope.
        channel: 'email' | 'sms' | 'whatsapp' | 'slack' | etc.
        provider_name: e.g. 'sendgrid', 'twilio'.
        idempotency_key: Stable string identifying this logical send. Used
            by the DLQ unique constraint to prevent duplicate retry rows.
        payload: Replay payload for the DLQ. Should contain enough info
            for a retry handler to reconstruct the send.
        send_coro: A zero-arg callable returning an awaitable. (Not the
            awaitable itself — we want to call it after the breaker check.)
        agent_id: Optional; enables the anomaly detector.
        recipient: When provided, the wrapper checks the comms_opt_outs
            registry before sending and refuses (with permanent failure)
            if this recipient has opted out of this (ecosystem, channel).
            Channels where opt-out doesn't apply (e.g. chat to a shared
            Slack channel) should leave this None.
        raise_on_breaker_open: If True, raise :class:`CircuitBreakerOpen`
            when the breaker is open. Default False (returns an outcome
            with status='breaker_open' so the caller can no-op).
        estimated_cost_usd: Used for the anomaly detector & cost tracking.
        max_retries: Passed to DLQ if the call fails.
        treat_failure_result: If True, also DLQ on a falsy/error result
            object even when no exception was raised. Set False if the
            caller wants to handle non-raising failures itself.
    """
    # ----- pre-check: opt-out registry (P0-1 first half) ----------------
    # Done first so a STOP'd recipient never even shows up in breaker /
    # anomaly counters — the send was never legitimate to begin with.
    if recipient:
        decision = OptOutService(db).check_send(
            ecosystem_id=ecosystem_id, channel=channel, recipient=recipient,
        )
        if not decision.allowed:
            logger.info(
                "[COMMS] opt-out short-circuit: %s/%s/%s — %s",
                ecosystem_id, channel, recipient, decision.reason,
            )
            _emit(
                MonitoringEventType.COMMS_SEND_FAILED,
                ecosystem_id, agent_id, channel, provider_name,
                data={"reason": "recipient_opted_out", "recipient": recipient},
            )
            return _opt_out_blocked_outcome(decision.reason or "recipient opted out")

    # ----- pre-check: TCPA time window (P0-1 second half) ---------------
    # Only applies to phone-shaped channels (SMS / voice / WhatsApp / etc.).
    # Email / chat / Telegram are exempt. Outside the window, we defer the
    # send to the next opening of the recipient's local window via DLQ
    # rather than refuse — preserves the agent's intent.
    if recipient and channel_subject_to_tcpa(channel):
        # Resolve the windows config from cascading config when the caller
        # didn't pass an explicit override. Cascade walks ecosystem →
        # admin (id=1) → None; on None we fall back to the library
        # default (8am-9pm) inside resolve_window_for_channel.
        effective_windows_config = (
            tcpa_windows_config
            if tcpa_windows_config is not None
            else _load_tcpa_windows_from_cascade(db, ecosystem_id)
        )
        window = resolve_window_for_channel(
            tcpa_windows_config=effective_windows_config, channel=channel,
        )
        tcpa = check_send_window(recipient_e164=recipient, window=window)
        if not tcpa.allowed:
            logger.info(
                "[COMMS] TCPA defer: %s/%s/%s — %s",
                ecosystem_id, channel, recipient, tcpa.reason,
            )
            _enqueue_dlq(
                db, ecosystem_id, channel, provider_name,
                idempotency_key, payload,
                f"TCPA window: {tcpa.reason}", "transient", max_retries,
                next_retry_at=tcpa.defer_until_utc,
            )
            _emit(
                MonitoringEventType.COMMS_SEND_DEFERRED_TO_DLQ,
                ecosystem_id, agent_id, channel, provider_name,
                data={
                    "reason": "tcpa_window",
                    "recipient_timezone": tcpa.recipient_timezone,
                    "defer_until_utc": (
                        tcpa.defer_until_utc.isoformat()
                        if tcpa.defer_until_utc else None
                    ),
                },
            )
            return InstrumentedSendOutcome(
                status="failed_retried",
                result=None,
                breaker_was_open=False,
                enqueued_to_dlq=True,
                last_error=tcpa.reason or "outside TCPA window",
            )

    # ----- pre-check: token-bucket rate limit (P1-2) -------------------
    # Shapes burst load into the provider's published quota window
    # *before* it hits the wire — without this the breaker becomes an
    # unwilling rate limiter, tripping on legitimate fan-outs.
    # Refill rate from the provider YAML manifest (caller threads in via
    # provider_rate_config); when missing, library default applies.
    refill, burst = resolve_rate_config(provider_rate_config=provider_rate_config)
    acquisition = _rate_limiter.acquire(
        ecosystem_id=ecosystem_id, channel=channel, provider_name=provider_name,
        refill_per_second=refill, burst=burst,
    )
    if not acquisition.allowed:
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz
        defer_until = _dt.now(_tz.utc) + _td(seconds=acquisition.wait_seconds)
        logger.info(
            "[COMMS] rate limit deferred: %s/%s/%s wait=%.2fs (refill=%s/s)",
            ecosystem_id, channel, provider_name,
            acquisition.wait_seconds, acquisition.refill_per_second,
        )
        _enqueue_dlq(
            db, ecosystem_id, channel, provider_name,
            idempotency_key, payload,
            f"rate limit: bucket empty, refill in {acquisition.wait_seconds:.2f}s",
            "rate_limit", max_retries,
            next_retry_at=defer_until,
        )
        _emit(
            MonitoringEventType.COMMS_SEND_DEFERRED_TO_DLQ,
            ecosystem_id, agent_id, channel, provider_name,
            data={
                "reason": "rate_limit",
                "wait_seconds": acquisition.wait_seconds,
                "refill_per_second": acquisition.refill_per_second,
            },
        )
        return InstrumentedSendOutcome(
            status="failed_retried",
            result=None,
            breaker_was_open=False,
            enqueued_to_dlq=True,
            last_error=f"rate limited; deferred {acquisition.wait_seconds:.2f}s",
        )

    breaker_open = _breaker.is_open(
        ecosystem_id=ecosystem_id, channel=channel, provider_name=provider_name,
    )
    if breaker_open:
        logger.warning(
            "[COMMS] short-circuit: %s breaker is open for %s/%s; skipping send",
            channel, ecosystem_id, provider_name,
        )
        _emit(
            MonitoringEventType.COMMS_PROVIDER_DEGRADED,
            ecosystem_id, agent_id, channel, provider_name,
            data={"action": "short_circuit_send"},
        )
        if raise_on_breaker_open:
            raise CircuitBreakerOpen(
                f"breaker open for {channel}/{provider_name} in ecosystem {ecosystem_id}"
            )
        return InstrumentedSendOutcome(
            status="breaker_open",
            result=None,
            breaker_was_open=True,
            enqueued_to_dlq=False,
            last_error="breaker_open",
        )

    # Anomaly check (warn-only by default; full block opt-in via tenant config).
    if agent_id is not None:
        verdict = _anomaly.check_send(
            ecosystem_id=ecosystem_id, channel=channel, agent_id=agent_id,
            action_mode="warn",
        )
        if verdict.is_anomalous:
            logger.warning(
                "[COMMS] rate anomaly for agent=%s channel=%s: %s",
                agent_id, channel, verdict.reason,
            )
            _emit(
                MonitoringEventType.COMMS_RATE_ANOMALY,
                ecosystem_id, agent_id, channel, provider_name,
                data={
                    "current_rate_per_hour": verdict.current_rate_per_hour,
                    "baseline_rate_per_hour": verdict.baseline_rate_per_hour,
                    "multiplier": verdict.multiplier,
                    "action": verdict.action.value,
                },
            )

    # ----- attempt -------------------------------------------------------
    try:
        coro = send_coro()
        if inspect.isawaitable(coro):
            result = await coro
        else:
            # Caller passed a sync callable — accept gracefully.
            result = coro
    except Exception as exc:
        kind = _classify_exception(exc)
        logger.exception(
            "[COMMS] send failed: channel=%s provider=%s error_kind=%s",
            channel, provider_name, kind,
        )
        tripped = _breaker.record_failure(
            ecosystem_id=ecosystem_id, channel=channel,
            provider_name=provider_name, error=str(exc),
        )
        if tripped:
            _emit(
                MonitoringEventType.COMMS_PROVIDER_DEGRADED,
                ecosystem_id, agent_id, channel, provider_name,
                data={"action": "breaker_tripped", "error": str(exc)},
            )
        enqueued = False
        if kind != "permanent":
            _enqueue_dlq(
                db, ecosystem_id, channel, provider_name,
                idempotency_key, payload, str(exc), kind, max_retries,
            )
            enqueued = True
            _emit(
                MonitoringEventType.COMMS_SEND_DEFERRED_TO_DLQ,
                ecosystem_id, agent_id, channel, provider_name,
                data={"error_kind": kind, "error": str(exc)[:500]},
            )
        else:
            _emit(
                MonitoringEventType.COMMS_SEND_FAILED,
                ecosystem_id, agent_id, channel, provider_name,
                data={"error_kind": kind, "error": str(exc)[:500]},
            )
        return InstrumentedSendOutcome(
            status="failed_retried" if enqueued else "failed_permanent",
            result=None,
            breaker_was_open=False,
            enqueued_to_dlq=enqueued,
            last_error=str(exc),
        )

    # ----- inspect result for non-raising failure ------------------------
    if treat_failure_result and not _looks_successful(result):
        kind, err_msg = _classify_result_failure(result)
        logger.warning(
            "[COMMS] send returned non-success: channel=%s provider=%s kind=%s error=%s",
            channel, provider_name, kind, err_msg[:200],
        )
        tripped = _breaker.record_failure(
            ecosystem_id=ecosystem_id, channel=channel,
            provider_name=provider_name, error=err_msg or "non-success result",
        )
        if tripped:
            _emit(
                MonitoringEventType.COMMS_PROVIDER_DEGRADED,
                ecosystem_id, agent_id, channel, provider_name,
                data={"action": "breaker_tripped", "error": err_msg},
            )
        enqueued = False
        if kind != "permanent":
            _enqueue_dlq(
                db, ecosystem_id, channel, provider_name,
                idempotency_key, payload, err_msg, kind, max_retries,
            )
            enqueued = True
            _emit(
                MonitoringEventType.COMMS_SEND_DEFERRED_TO_DLQ,
                ecosystem_id, agent_id, channel, provider_name,
                data={"error_kind": kind, "error": err_msg[:500]},
            )
        else:
            _emit(
                MonitoringEventType.COMMS_SEND_FAILED,
                ecosystem_id, agent_id, channel, provider_name,
                data={"error_kind": kind, "error": err_msg[:500]},
            )
        return InstrumentedSendOutcome(
            status="failed_retried" if enqueued else "failed_permanent",
            result=result,
            breaker_was_open=False,
            enqueued_to_dlq=enqueued,
            last_error=err_msg,
        )

    # ----- success -------------------------------------------------------
    closed = _breaker.record_success(
        ecosystem_id=ecosystem_id, channel=channel, provider_name=provider_name,
    )
    if closed:
        _emit(
            MonitoringEventType.COMMS_PROVIDER_RECOVERED,
            ecosystem_id, agent_id, channel, provider_name, data={},
        )
    if agent_id is not None:
        _anomaly.record_send(
            ecosystem_id=ecosystem_id, channel=channel, agent_id=agent_id,
        )
        # Cost tracking — uses the comms guardrails counter so cross-channel
        # totals stay accurate. Best-effort; never raises.
        try:
            from modules.providers.provider_call_guardrails import (
                record_provider_call_cost,
            )
            record_provider_call_cost(
                call_kind="messaging" if channel != "email" else "messaging",
                channel=channel,
                agent_id=agent_id,
                actual_cost_usd=estimated_cost_usd,
            )
        except Exception:
            pass
    _emit(
        MonitoringEventType.COMMS_SEND_SUCCEEDED,
        ecosystem_id, agent_id, channel, provider_name, data={},
    )
    return InstrumentedSendOutcome(
        status="sent",
        result=result,
        breaker_was_open=False,
        enqueued_to_dlq=False,
    )


# ============================================================================
# Sync variant — for channels whose providers haven't gone async yet
# (Slack provider, parts of phone_providers). Same instrumentation, no
# event loop required at the call site.
# ============================================================================


def instrumented_send_sync(
    *,
    db: Session,
    ecosystem_id: int,
    channel: str,
    provider_name: str,
    idempotency_key: str,
    payload: Dict[str, Any],
    send_callable: Callable[[], Any],
    agent_id: Optional[int] = None,
    recipient: Optional[str] = None,
    tcpa_windows_config: Optional[Dict[str, Any]] = None,
    provider_rate_config: Optional[Dict[str, float]] = None,
    raise_on_breaker_open: bool = False,
    estimated_cost_usd: float = 0.0,
    max_retries: int = 5,
    treat_failure_result: bool = True,
) -> InstrumentedSendOutcome:
    """Sync mirror of :func:`instrumented_send`.

    Call ``send_callable()`` synchronously instead of awaiting. Same
    breaker / DLQ / anomaly / opt-out / TCPA behavior. Used by the Slack
    and (partially) SMS paths, which still call provider methods sync.
    """
    if recipient:
        decision = OptOutService(db).check_send(
            ecosystem_id=ecosystem_id, channel=channel, recipient=recipient,
        )
        if not decision.allowed:
            logger.info(
                "[COMMS] opt-out short-circuit: %s/%s/%s — %s",
                ecosystem_id, channel, recipient, decision.reason,
            )
            _emit(
                MonitoringEventType.COMMS_SEND_FAILED,
                ecosystem_id, agent_id, channel, provider_name,
                data={"reason": "recipient_opted_out", "recipient": recipient},
            )
            return _opt_out_blocked_outcome(decision.reason or "recipient opted out")

    if recipient and channel_subject_to_tcpa(channel):
        effective_windows_config = (
            tcpa_windows_config
            if tcpa_windows_config is not None
            else _load_tcpa_windows_from_cascade(db, ecosystem_id)
        )
        window = resolve_window_for_channel(
            tcpa_windows_config=effective_windows_config, channel=channel,
        )
        tcpa = check_send_window(recipient_e164=recipient, window=window)
        if not tcpa.allowed:
            logger.info(
                "[COMMS] TCPA defer: %s/%s/%s — %s",
                ecosystem_id, channel, recipient, tcpa.reason,
            )
            _enqueue_dlq(
                db, ecosystem_id, channel, provider_name,
                idempotency_key, payload,
                f"TCPA window: {tcpa.reason}", "transient", max_retries,
                next_retry_at=tcpa.defer_until_utc,
            )
            _emit(
                MonitoringEventType.COMMS_SEND_DEFERRED_TO_DLQ,
                ecosystem_id, agent_id, channel, provider_name,
                data={
                    "reason": "tcpa_window",
                    "recipient_timezone": tcpa.recipient_timezone,
                    "defer_until_utc": (
                        tcpa.defer_until_utc.isoformat()
                        if tcpa.defer_until_utc else None
                    ),
                },
            )
            return InstrumentedSendOutcome(
                status="failed_retried",
                result=None,
                breaker_was_open=False,
                enqueued_to_dlq=True,
                last_error=tcpa.reason or "outside TCPA window",
            )

    # ----- pre-check: token-bucket rate limit (P1-2) -------------------
    refill, burst = resolve_rate_config(provider_rate_config=provider_rate_config)
    acquisition = _rate_limiter.acquire(
        ecosystem_id=ecosystem_id, channel=channel, provider_name=provider_name,
        refill_per_second=refill, burst=burst,
    )
    if not acquisition.allowed:
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz
        defer_until = _dt.now(_tz.utc) + _td(seconds=acquisition.wait_seconds)
        logger.info(
            "[COMMS] rate limit deferred (sync): %s/%s/%s wait=%.2fs",
            ecosystem_id, channel, provider_name, acquisition.wait_seconds,
        )
        _enqueue_dlq(
            db, ecosystem_id, channel, provider_name,
            idempotency_key, payload,
            f"rate limit: bucket empty, refill in {acquisition.wait_seconds:.2f}s",
            "rate_limit", max_retries,
            next_retry_at=defer_until,
        )
        _emit(
            MonitoringEventType.COMMS_SEND_DEFERRED_TO_DLQ,
            ecosystem_id, agent_id, channel, provider_name,
            data={
                "reason": "rate_limit",
                "wait_seconds": acquisition.wait_seconds,
                "refill_per_second": acquisition.refill_per_second,
            },
        )
        return InstrumentedSendOutcome(
            status="failed_retried", result=None, breaker_was_open=False,
            enqueued_to_dlq=True,
            last_error=f"rate limited; deferred {acquisition.wait_seconds:.2f}s",
        )

    breaker_open = _breaker.is_open(
        ecosystem_id=ecosystem_id, channel=channel, provider_name=provider_name,
    )
    if breaker_open:
        logger.warning(
            "[COMMS] short-circuit: %s breaker is open for %s/%s; skipping send",
            channel, ecosystem_id, provider_name,
        )
        _emit(
            MonitoringEventType.COMMS_PROVIDER_DEGRADED,
            ecosystem_id, agent_id, channel, provider_name,
            data={"action": "short_circuit_send"},
        )
        if raise_on_breaker_open:
            raise CircuitBreakerOpen(
                f"breaker open for {channel}/{provider_name} in ecosystem {ecosystem_id}"
            )
        return InstrumentedSendOutcome(
            status="breaker_open", result=None, breaker_was_open=True,
            enqueued_to_dlq=False, last_error="breaker_open",
        )

    if agent_id is not None:
        verdict = _anomaly.check_send(
            ecosystem_id=ecosystem_id, channel=channel, agent_id=agent_id,
            action_mode="warn",
        )
        if verdict.is_anomalous:
            logger.warning(
                "[COMMS] rate anomaly for agent=%s channel=%s: %s",
                agent_id, channel, verdict.reason,
            )
            _emit(
                MonitoringEventType.COMMS_RATE_ANOMALY,
                ecosystem_id, agent_id, channel, provider_name,
                data={
                    "current_rate_per_hour": verdict.current_rate_per_hour,
                    "baseline_rate_per_hour": verdict.baseline_rate_per_hour,
                    "multiplier": verdict.multiplier,
                    "action": verdict.action.value,
                },
            )

    try:
        result = send_callable()
    except Exception as exc:
        kind = _classify_exception(exc)
        logger.exception(
            "[COMMS] send failed: channel=%s provider=%s error_kind=%s",
            channel, provider_name, kind,
        )
        tripped = _breaker.record_failure(
            ecosystem_id=ecosystem_id, channel=channel,
            provider_name=provider_name, error=str(exc),
        )
        if tripped:
            _emit(
                MonitoringEventType.COMMS_PROVIDER_DEGRADED,
                ecosystem_id, agent_id, channel, provider_name,
                data={"action": "breaker_tripped", "error": str(exc)},
            )
        enqueued = False
        if kind != "permanent":
            _enqueue_dlq(
                db, ecosystem_id, channel, provider_name,
                idempotency_key, payload, str(exc), kind, max_retries,
            )
            enqueued = True
            _emit(
                MonitoringEventType.COMMS_SEND_DEFERRED_TO_DLQ,
                ecosystem_id, agent_id, channel, provider_name,
                data={"error_kind": kind, "error": str(exc)[:500]},
            )
        else:
            _emit(
                MonitoringEventType.COMMS_SEND_FAILED,
                ecosystem_id, agent_id, channel, provider_name,
                data={"error_kind": kind, "error": str(exc)[:500]},
            )
        return InstrumentedSendOutcome(
            status="failed_retried" if enqueued else "failed_permanent",
            result=None, breaker_was_open=False,
            enqueued_to_dlq=enqueued, last_error=str(exc),
        )

    if treat_failure_result and not _looks_successful(result):
        kind, err_msg = _classify_result_failure(result)
        logger.warning(
            "[COMMS] send returned non-success: channel=%s provider=%s kind=%s error=%s",
            channel, provider_name, kind, err_msg[:200],
        )
        tripped = _breaker.record_failure(
            ecosystem_id=ecosystem_id, channel=channel,
            provider_name=provider_name, error=err_msg or "non-success result",
        )
        if tripped:
            _emit(
                MonitoringEventType.COMMS_PROVIDER_DEGRADED,
                ecosystem_id, agent_id, channel, provider_name,
                data={"action": "breaker_tripped", "error": err_msg},
            )
        enqueued = False
        if kind != "permanent":
            _enqueue_dlq(
                db, ecosystem_id, channel, provider_name,
                idempotency_key, payload, err_msg, kind, max_retries,
            )
            enqueued = True
            _emit(
                MonitoringEventType.COMMS_SEND_DEFERRED_TO_DLQ,
                ecosystem_id, agent_id, channel, provider_name,
                data={"error_kind": kind, "error": err_msg[:500]},
            )
        else:
            _emit(
                MonitoringEventType.COMMS_SEND_FAILED,
                ecosystem_id, agent_id, channel, provider_name,
                data={"error_kind": kind, "error": err_msg[:500]},
            )
        return InstrumentedSendOutcome(
            status="failed_retried" if enqueued else "failed_permanent",
            result=result, breaker_was_open=False,
            enqueued_to_dlq=enqueued, last_error=err_msg,
        )

    closed = _breaker.record_success(
        ecosystem_id=ecosystem_id, channel=channel, provider_name=provider_name,
    )
    if closed:
        _emit(
            MonitoringEventType.COMMS_PROVIDER_RECOVERED,
            ecosystem_id, agent_id, channel, provider_name, data={},
        )
    if agent_id is not None:
        _anomaly.record_send(
            ecosystem_id=ecosystem_id, channel=channel, agent_id=agent_id,
        )
        try:
            from modules.providers.provider_call_guardrails import (
                record_provider_call_cost,
            )
            record_provider_call_cost(
                call_kind="messaging",
                channel=channel,
                agent_id=agent_id,
                actual_cost_usd=estimated_cost_usd,
            )
        except Exception:
            pass
    _emit(
        MonitoringEventType.COMMS_SEND_SUCCEEDED,
        ecosystem_id, agent_id, channel, provider_name, data={},
    )
    return InstrumentedSendOutcome(
        status="sent", result=result, breaker_was_open=False, enqueued_to_dlq=False,
    )


# ============================================================================
# Helpers
# ============================================================================


def _looks_successful(result: Any) -> bool:
    """Type-guarded success check across channel result types.

    Uses the :class:`SendResultLike` Protocol — a result that satisfies
    the structural contract (``success``, ``error_message``, ``error_kind``,
    ``provider_message_id``) is read via the typed attribute. Anything
    that doesn't satisfy the Protocol but has ``.success`` is still
    accepted (graceful fallback for older code paths).

    Plain truthy results (strings, dicts) are treated as success to
    support providers that return just an id — the wrapper was designed
    permissively before the Protocol existed and we shouldn't break that.
    """
    if result is None:
        return False
    # Protocol path — preferred. Catches future result types statically.
    if isinstance(result, SendResultLike):
        return bool(result.success)
    # Legacy fallback for transitional cases (mocks, ad-hoc callers).
    if hasattr(result, "success"):
        return bool(result.success)
    return bool(result)


def _enqueue_dlq(
    db: Session,
    ecosystem_id: int,
    channel: str,
    provider_name: str,
    idempotency_key: str,
    payload: Dict[str, Any],
    error: str,
    error_kind: str,
    max_retries: int,
    next_retry_at=None,
) -> None:
    """Enqueue with best-effort error handling — DLQ failure should never
    mask the original send failure to the caller. ``next_retry_at``
    overrides the default backoff schedule (used by the TCPA path)."""
    try:
        DeadLetterQueue(db).enqueue(
            ecosystem_id=ecosystem_id,
            channel=channel,
            provider_name=provider_name,
            idempotency_key=idempotency_key,
            payload=payload,
            error=error,
            error_kind=error_kind,  # type: ignore[arg-type]
            max_retries=max_retries,
            next_retry_at=next_retry_at,
        )
        db.commit()
    except Exception:
        logger.exception(
            "[COMMS] DLQ enqueue failed for %s/%s/%s — original error not lost, "
            "but no retry will happen", ecosystem_id, channel, provider_name,
        )
        try:
            db.rollback()
        except Exception:
            pass


# P0-2 fix: hold strong references to in-flight emit tasks so the GC
# can't collect them before the bus.publish coroutine runs. Without
# this, asyncio's "Task was destroyed but it is pending" warning fires
# under load and ops dashboards under-report comms events because the
# emits silently never landed.
#
# The set + discard-on-done-callback pattern is the standard idiom (see
# https://docs.python.org/3/library/asyncio-task.html#creating-tasks).
# Keys live only as long as the task itself; no leak.
_pending_emit_tasks: "set[asyncio.Task]" = set()


def _hold_emit_task(task: "asyncio.Task") -> None:
    _pending_emit_tasks.add(task)
    task.add_done_callback(_pending_emit_tasks.discard)


def _emit(
    event_type: MonitoringEventType,
    ecosystem_id: int,
    agent_id: Optional[int],
    channel: str,
    provider_name: str,
    data: Dict[str, Any],
) -> None:
    """Best-effort event emit — never raises.

    Async context: schedules the publish on the running loop and holds a
    strong reference to the resulting task in :data:`_pending_emit_tasks`
    until the task finishes. Without the strong ref, Python's GC could
    collect the pending task → silent observability loss (P0-2).

    Sync context: runs the publish to completion via ``asyncio.run``.
    Synchronous emit-from-sync is acceptable because the event payload
    is small and the bus's subscribers are fast — full async hand-off
    would need a queue + flusher, which is the OTel migration (P2-1).
    """
    try:
        evt = MonitoringEvent(
            event_type=event_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            data={"channel": channel, "provider_name": provider_name, **(data or {})},
        )
        bus = MonitoringEventBus()
        coro = bus.publish(evt)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # No running loop — we're in a sync context. Run it to
            # completion so the event isn't lost; cheap because publish
            # is fast and subscribers are local.
            try:
                asyncio.run(coro)
            except RuntimeError:
                # Another loop is being constructed elsewhere — drop
                # rather than block the send.
                logger.debug("[COMMS] event emit dropped: no usable loop")
            return
        # Async context — fire-and-forget but keep a strong reference.
        task = loop.create_task(coro)
        _hold_emit_task(task)
    except Exception:
        logger.debug("[COMMS] event emit failed", exc_info=True)
