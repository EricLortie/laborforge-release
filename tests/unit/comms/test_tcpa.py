"""Unit tests for TCPA time-window enforcement.

The phonenumbers library lookup is a real call (no network — the data
ships with the wheel). zoneinfo timezone math is real too. Tests pin
``now_utc`` so we don't depend on wall-clock time.
"""

from __future__ import annotations

from datetime import datetime, time, timezone

import pytest

from modules.comms.compliance import (
    TCPA_CHANNELS,
    TcpaWindow,
    channel_subject_to_tcpa,
    check_send_window,
    resolve_recipient_timezones,
    resolve_window_for_channel,
)
from modules.comms.compliance.tcpa import _is_inside_window, _parse_hhmm


# ----- channel-subject test -----------------------------------------------


@pytest.mark.parametrize("channel,expected", [
    ("sms", True),
    ("voice", True),
    ("voice_call_inbound", True),
    ("whatsapp", True),
    ("rcs", True),
    ("imessage", True),
    ("email", False),
    ("telegram", False),
    ("chat", False),
    ("slack", False),
])
def test_channel_subject_to_tcpa(channel, expected):
    assert channel_subject_to_tcpa(channel) is expected


# ----- window parsing -----------------------------------------------------


def test_parse_window_defaults():
    w = TcpaWindow.from_config(None)
    assert w.start == time(8, 0)
    assert w.end == time(21, 0)


def test_parse_window_explicit():
    w = TcpaWindow.from_config({"start": "09:30", "end": "20:15"})
    assert w.start == time(9, 30)
    assert w.end == time(20, 15)


@pytest.mark.parametrize("bad", ["", "9", "25:00", "08:99", "abc:def", "08-00"])
def test_parse_window_invalid_raises(bad):
    with pytest.raises(ValueError):
        _parse_hhmm(bad)


# ----- inside-window logic ------------------------------------------------


@pytest.mark.parametrize("now,expected", [
    (time(8, 0), True),
    (time(12, 0), True),
    (time(21, 0), True),
    (time(7, 59), False),
    (time(21, 1), False),
    (time(0, 0), False),
    (time(23, 59), False),
])
def test_is_inside_default_window(now, expected):
    assert _is_inside_window(now, TcpaWindow()) is expected


def test_wrap_around_window():
    """A window from 20:00 to 08:00 (overnight) should accept times
    >= 20:00 OR <= 08:00."""
    w = TcpaWindow(start=time(20, 0), end=time(8, 0))
    assert _is_inside_window(time(22, 0), w) is True
    assert _is_inside_window(time(3, 0), w) is True
    assert _is_inside_window(time(12, 0), w) is False


# ----- timezone resolution ------------------------------------------------


def test_resolve_us_number_returns_at_least_one_zone():
    # 212 is NYC; should resolve to America/New_York at minimum.
    tzs = resolve_recipient_timezones("+12125551234")
    assert any("America" in t for t in tzs)


def test_resolve_uk_number_returns_europe_london():
    tzs = resolve_recipient_timezones("+442071838750")
    assert "Europe/London" in tzs


def test_resolve_garbage_returns_empty():
    assert resolve_recipient_timezones("not a phone") == []
    assert resolve_recipient_timezones("") == []


def test_resolve_strips_etc_unknown():
    """Toll-free / unknown numbers can resolve to 'Etc/Unknown' which
    we treat as unresolvable."""
    # Any return value is acceptable here — just verify Etc/Unknown
    # never appears in the output for any input.
    for raw in ("+12125551234", "+18005551234", "+442071838750"):
        tzs = resolve_recipient_timezones(raw)
        assert "Etc/Unknown" not in tzs


# ----- check_send_window: end-to-end --------------------------------------


def _utc(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


def test_send_inside_us_window_allowed():
    # 3pm UTC on a Tuesday = 11am ET, well within 8-9pm window.
    now = _utc(2026, 4, 28, 15, 0)
    decision = check_send_window(
        recipient_e164="+12125551234",
        now_utc=now,
    )
    assert decision.allowed is True


def test_send_at_3am_eastern_deferred():
    # 7am UTC on a Tuesday = 3am ET — outside window.
    now = _utc(2026, 4, 28, 7, 0)
    decision = check_send_window(
        recipient_e164="+12125551234",
        now_utc=now,
    )
    assert decision.allowed is False
    assert decision.defer_until_utc is not None
    # 8am ET on the same day = 12:00 UTC.
    assert decision.defer_until_utc.hour == 12  # ET = UTC-4 in late April (EDT)


def test_send_at_10pm_eastern_deferred_to_next_morning():
    # 02:30 UTC Wed = 22:30 Tuesday ET — past 21:00 window close.
    now = _utc(2026, 4, 30, 2, 30)
    decision = check_send_window(
        recipient_e164="+12125551234",
        now_utc=now,
    )
    assert decision.allowed is False
    # Defer to 8am ET Wednesday = 12:00 UTC Wed.
    assert decision.defer_until_utc.day == 30
    assert decision.defer_until_utc.hour == 12


def test_unresolvable_number_allows_send():
    """A number with no resolvable timezone should not block the send —
    refusing legitimate traffic on a missing geo lookup is worse than
    skipping the check."""
    decision = check_send_window(recipient_e164="not-a-phone")
    assert decision.allowed is True
    assert "unresolvable" in (decision.reason or "")


def test_window_override_via_config():
    """A tighter tenant window should refuse sends that the default
    would allow."""
    # 2pm ET = 18:00 UTC in EDT.
    now = _utc(2026, 4, 28, 18, 0)
    # Tenant restricts to 9am-noon → 2pm is outside.
    tighter = TcpaWindow(start=time(9, 0), end=time(12, 0))
    decision = check_send_window(
        recipient_e164="+12125551234",
        window=tighter,
        now_utc=now,
    )
    assert decision.allowed is False


# ----- per-channel resolution ---------------------------------------------


def test_resolve_window_for_channel_uses_channel_specific():
    cfg = {
        "default": {"start": "08:00", "end": "21:00"},
        "voice": {"start": "09:00", "end": "20:00"},
    }
    sms = resolve_window_for_channel(tcpa_windows_config=cfg, channel="sms")
    voice = resolve_window_for_channel(tcpa_windows_config=cfg, channel="voice")
    assert sms.start == time(8, 0)   # default
    assert voice.start == time(9, 0)  # channel-specific


def test_resolve_window_falls_back_to_library_default():
    """Empty config returns library default (8-21)."""
    w = resolve_window_for_channel(tcpa_windows_config=None, channel="sms")
    assert w.start == time(8, 0)
    assert w.end == time(21, 0)


def test_tcpa_channels_set_includes_voice_variants():
    assert "voice_call" in TCPA_CHANNELS
    assert "voice_call_inbound" in TCPA_CHANNELS
    assert "voice_call_outbound" in TCPA_CHANNELS
    assert "email" not in TCPA_CHANNELS
