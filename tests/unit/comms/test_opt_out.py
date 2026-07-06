"""Unit tests for the opt-out keyword detector + recipient normalizer.

The opt-out service write paths (record_opt_out, record_opt_in,
process_inbound) are exercised in the integration suite where they hit
real Postgres; this file covers the pure-Python helpers.
"""

from __future__ import annotations

import pytest

from modules.comms.compliance import (
    OPT_IN_KEYWORDS,
    OPT_OUT_KEYWORDS,
    detect_opt_in_keyword,
    detect_opt_out_keyword,
    normalize_recipient,
)


# ----- keyword detection ---------------------------------------------------


@pytest.mark.parametrize("body,expected", [
    ("STOP", "STOP"),
    ("stop", "STOP"),
    ("Stop.", "STOP"),
    ("  STOP!  ", "STOP"),
    ("UNSUBSCRIBE", "UNSUBSCRIBE"),
    ("Cancel", "CANCEL"),
    ("Quit.", "QUIT"),
    ("END", "END"),
    ("STOPALL", "STOPALL"),
])
def test_detect_opt_out_matches_canonical_keywords(body, expected):
    assert detect_opt_out_keyword(body) == expected


@pytest.mark.parametrize("body", [
    "I would like to stop receiving messages",  # multi-word — must not match
    "stopwatch",                                  # not the exact keyword
    "yes please stop",                            # multi-word
    "STOP IT",                                    # multi-word
    "",                                           # empty
    None,                                         # None
])
def test_detect_opt_out_rejects_non_canonical(body):
    assert detect_opt_out_keyword(body) is None


@pytest.mark.parametrize("body,expected", [
    ("START", "START"),
    ("yes", "YES"),
    ("UNSTOP", "UNSTOP"),
    ("  Start.  ", "START"),
])
def test_detect_opt_in_matches(body, expected):
    assert detect_opt_in_keyword(body) == expected


def test_opt_out_and_opt_in_keyword_sets_are_disjoint():
    # Sanity: a keyword can't mean both opt-out AND opt-in.
    assert OPT_OUT_KEYWORDS & OPT_IN_KEYWORDS == set()


# ----- recipient normalizer ------------------------------------------------


@pytest.mark.parametrize("channel,raw,expected", [
    # Email: lowercase
    ("email", "Eric@Example.COM", "eric@example.com"),
    ("email", "  user@host  ", "user@host"),
    # Phone-shaped: strip prefix + non-digits, preserve leading +
    ("sms", "whatsapp:+15551234567", "+15551234567"),
    ("sms", "+1 (555) 123-4567", "+15551234567"),
    ("sms", "5551234567", "5551234567"),
    ("whatsapp", "tel:+15551234567", "+15551234567"),
    ("whatsapp", "whatsapp:+15551234567", "+15551234567"),
    ("rcs", "+15551234567", "+15551234567"),
    ("imessage", "+15551234567", "+15551234567"),
    # Telegram: pass through
    ("telegram", "12345678", "12345678"),
    # Unknown channel: pass through stripped
    ("custom_channel", " abc-123 ", "abc-123"),
])
def test_normalize_recipient(channel, raw, expected):
    assert normalize_recipient(channel, raw) == expected


def test_normalize_recipient_handles_empty():
    assert normalize_recipient("sms", "") == ""
    assert normalize_recipient("email", None) is None
