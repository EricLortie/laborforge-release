"""TCPA-style time-window enforcement for outbound SMS / voice.

US TCPA forbids commercial calls + texts to residential lines outside
the recipient's local 8am-9pm window. Other jurisdictions have similar
rules (Canada CRTC, UK CAP/PSA, EU per-country). The default window
shipped here is the strictest of the common regimes (8am-9pm); tenants
loosen or tighten via ``ecosystem.settings.comms_preferences.tcpa_windows``.

The check runs in ``instrumented_send`` for ``channel in {sms, voice,
voice_call_inbound, voice_call_outbound, whatsapp, rcs, imessage}`` —
any channel that delivers to a phone number gets the same enforcement.
Email / Telegram / chat channels are exempt (no TCPA exposure).

Outside the window, the wrapper enqueues the send to the DLQ with
``next_retry_at`` set to the *next opening* of the recipient's window —
so the agent's intent is preserved and the message lands at 8:01am
recipient-local instead of 3am. This is the difference from opt-out
(which refuses outright): TCPA is a deferred delivery, not a refusal.

Recipient timezone resolution uses the ``phonenumbers`` library against
the E.164 number. When a number resolves to multiple timezones (e.g. a
toll-free US number), we use the *strictest* — earliest opening, latest
closing — to err on the side of compliance.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from typing import Iterable, List, Mapping, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)


# Default TCPA-equivalent window. Most US jurisdictions use 8am-9pm
# recipient-local; some states (FL, MS, NV) use 9pm; CA uses 8pm. Going
# with 8am-9pm as the safe baseline.
DEFAULT_WINDOW_START_LOCAL: time = time(hour=8, minute=0)
DEFAULT_WINDOW_END_LOCAL: time = time(hour=21, minute=0)

# Channels subject to TCPA-style enforcement.
TCPA_CHANNELS: frozenset = frozenset({
    "sms", "voice", "voice_call", "voice_call_inbound", "voice_call_outbound",
    "whatsapp", "rcs", "imessage",
})


# ============================================================================
# Decision shape
# ============================================================================


@dataclass(frozen=True)
class TcpaDecision:
    """Result of the pre-send TCPA check.

    ``allowed`` True → send may proceed.
    ``allowed`` False → defer until ``defer_until_utc`` (the next time
    the recipient's local window opens). Caller should DLQ-enqueue with
    that ``next_retry_at`` so the message lands at the right moment.
    """
    allowed: bool
    reason: Optional[str] = None
    recipient_timezone: Optional[str] = None
    defer_until_utc: Optional[datetime] = None


@dataclass(frozen=True)
class TcpaWindow:
    """One named window. Used for the per-jurisdiction config schema."""
    start: time = DEFAULT_WINDOW_START_LOCAL
    end: time = DEFAULT_WINDOW_END_LOCAL

    @classmethod
    def from_config(cls, raw: Optional[Mapping]) -> "TcpaWindow":
        """Parse ``{"start": "08:00", "end": "21:00"}`` into typed times.

        Tolerates None / empty (returns default window). Bad strings
        raise ValueError so misconfiguration surfaces at parse time, not
        at first send.
        """
        if not raw:
            return cls()
        start_raw = raw.get("start", "08:00")
        end_raw = raw.get("end", "21:00")
        return cls(
            start=_parse_hhmm(start_raw),
            end=_parse_hhmm(end_raw),
        )


def _parse_hhmm(raw) -> time:
    if isinstance(raw, time):
        return raw
    s = str(raw).strip()
    parts = s.split(":")
    if len(parts) != 2:
        raise ValueError(f"TCPA window time must be 'HH:MM', got {raw!r}")
    try:
        h, m = int(parts[0]), int(parts[1])
    except ValueError as e:
        raise ValueError(f"TCPA window time must be 'HH:MM', got {raw!r}") from e
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"TCPA window time out of range: {raw!r}")
    return time(hour=h, minute=m)


# ============================================================================
# Recipient timezone resolution
# ============================================================================


def resolve_recipient_timezones(recipient_e164: str) -> List[str]:
    """Resolve a phone number to one or more IANA timezone IDs.

    Returns an empty list if:
    - The number isn't parseable
    - phonenumbers' DB has no timezone data for it (toll-free, mobile
      with no geocoded carrier)
    - The library's "Etc/Unknown" sentinel is the only result

    The caller treats an empty list as "can't enforce TCPA" — better to
    let the send through than to refuse legitimate traffic on a bad
    geo guess.
    """
    if not recipient_e164:
        return []
    try:
        import phonenumbers
        from phonenumbers import timezone as pn_tz
    except ImportError:
        logger.warning(
            "[TCPA] phonenumbers not installed; TCPA enforcement disabled. "
            "Add phonenumbers to pyproject.toml + rebuild."
        )
        return []

    try:
        parsed = phonenumbers.parse(recipient_e164, None)
    except phonenumbers.NumberParseException as exc:
        logger.debug("[TCPA] unparseable number %r: %s", recipient_e164, exc)
        return []

    raw_tzs = pn_tz.time_zones_for_number(parsed) or ()
    real_tzs = [tz for tz in raw_tzs if tz and tz != "Etc/Unknown"]
    return real_tzs


def _now_in_tz(tz_name: str, *, now_utc: Optional[datetime] = None) -> Optional[datetime]:
    """Return ``now_utc`` localized to ``tz_name``, or None if the tz
    isn't available in the host's tzdata."""
    try:
        zi = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        logger.warning("[TCPA] unknown timezone %r; tzdata missing?", tz_name)
        return None
    base = now_utc if now_utc is not None else datetime.now(timezone.utc)
    return base.astimezone(zi)


# ============================================================================
# Window check
# ============================================================================


def check_send_window(
    *,
    recipient_e164: str,
    window: TcpaWindow = TcpaWindow(),
    now_utc: Optional[datetime] = None,
) -> TcpaDecision:
    """Decide whether a send to ``recipient_e164`` is allowed right now.

    Returns:
        TcpaDecision with ``allowed=True`` if:
          - the recipient's timezone can't be resolved (we don't refuse
            legitimate traffic on a missing geo lookup), OR
          - the current local time is inside the window.

        TcpaDecision with ``allowed=False`` and ``defer_until_utc`` set
        if the current local time is outside the window in *any* of the
        recipient's possible timezones (we use the strictest combination).

    The "strictest combination across multiple timezones" handling is
    important for US toll-free numbers and cross-border numbers that
    resolve to several IANA zones — refusing if any one of them is
    outside the window keeps us on the right side of TCPA when we can't
    pin the recipient's actual location.
    """
    tzs = resolve_recipient_timezones(recipient_e164)
    if not tzs:
        return TcpaDecision(
            allowed=True,
            reason="recipient timezone unresolvable; check skipped",
        )

    base_utc = now_utc if now_utc is not None else datetime.now(timezone.utc)

    earliest_defer: Optional[datetime] = None
    blocking_tz: Optional[str] = None
    for tz_name in tzs:
        local_now = _now_in_tz(tz_name, now_utc=base_utc)
        if local_now is None:
            # tzdata missing for this name; skip this candidate.
            continue
        if _is_inside_window(local_now.time(), window):
            continue
        # Outside window in this tz — compute when the window next opens.
        defer = _next_window_open_utc(local_now, window)
        if earliest_defer is None or defer < earliest_defer:
            earliest_defer = defer
            blocking_tz = tz_name

    if earliest_defer is None:
        # All resolvable timezones are inside the window.
        return TcpaDecision(
            allowed=True,
            recipient_timezone=tzs[0],
        )

    return TcpaDecision(
        allowed=False,
        recipient_timezone=blocking_tz,
        defer_until_utc=earliest_defer,
        reason=(
            f"recipient local time outside TCPA window "
            f"{window.start.strftime('%H:%M')}–{window.end.strftime('%H:%M')} "
            f"in {blocking_tz}; deferring until {earliest_defer.isoformat()}"
        ),
    )


def _is_inside_window(local_time: time, window: TcpaWindow) -> bool:
    """True if ``local_time`` is within ``[start, end]``.

    Handles wrap-around windows (start > end) too — e.g. a hypothetical
    "8pm to 8am" overnight window — though that's unusual for TCPA.
    """
    if window.start <= window.end:
        return window.start <= local_time <= window.end
    # Wrap-around: window crosses midnight.
    return local_time >= window.start or local_time <= window.end


def _next_window_open_utc(local_now: datetime, window: TcpaWindow) -> datetime:
    """Compute the next datetime (in UTC) when ``window`` opens at the
    recipient's local timezone, given they're currently outside it.

    If the recipient is currently *before* today's window start
    (e.g. 6am with start=8am), the next opening is today.
    Otherwise the recipient is past today's window end, so next opening
    is tomorrow.
    """
    today_open_local = local_now.replace(
        hour=window.start.hour, minute=window.start.minute,
        second=0, microsecond=0,
    )
    if local_now.time() < window.start:
        next_open_local = today_open_local
    else:
        next_open_local = today_open_local + timedelta(days=1)
    return next_open_local.astimezone(timezone.utc)


# ============================================================================
# Per-tenant resolution (called from instrumented_send)
# ============================================================================


def resolve_window_for_channel(
    *,
    tcpa_windows_config: Optional[Mapping],
    channel: str,
) -> TcpaWindow:
    """Pick the TCPA window for this channel from tenant config.

    Config shape::

        ecosystem.settings.comms_preferences.tcpa_windows:
            default: { start: "08:00", end: "21:00" }
            sms:     { start: "08:00", end: "20:00" }
            voice:   { start: "09:00", end: "20:00" }

    Per-channel keys override ``default``; if neither is set, the
    library's :data:`DEFAULT_WINDOW_START_LOCAL` / END is used.
    """
    cfg = tcpa_windows_config or {}
    if channel in cfg:
        return TcpaWindow.from_config(cfg[channel])
    if "default" in cfg:
        return TcpaWindow.from_config(cfg["default"])
    return TcpaWindow()


def channel_subject_to_tcpa(channel: str) -> bool:
    """True if this channel needs the time-window check at all."""
    return channel in TCPA_CHANNELS
