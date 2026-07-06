"""Tests for the agent ``email_inbox`` authoring-block normalizer.

Pure-function tests (no DB) for
``modules.agents.email_inbox_intent.normalize_email_inbox_intent`` — the
parser that turns author-facing shorthand in agent.yaml into the canonical
intent dict stored on ``agent.settings['email_inbox']`` and later actioned by
``reconcile_agent_inboxes``.
"""

from __future__ import annotations

import pytest

from modules.agents.email_inbox_intent import (
    EmailInboxIntentError,
    normalize_email_inbox_intent,
)


# ---------------------------------------------------------------------------
# Absent / off
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [None, False, "", "   "])
def test_absent_or_off_returns_none(raw):
    assert normalize_email_inbox_intent(raw) is None


# ---------------------------------------------------------------------------
# Shorthand forms
# ---------------------------------------------------------------------------

def test_true_is_compose_with_defaults():
    intent = normalize_email_inbox_intent(True)
    assert intent == {"mode": "compose", "primary": True}


def test_bare_string_with_at_is_external():
    intent = normalize_email_inbox_intent("Founder@Example.org")
    assert intent["mode"] == "external"
    # Address is preserved as-typed at this layer; downstream provisioning
    # lowercases it. The normalizer only strips surrounding whitespace.
    assert intent["address"] == "Founder@Example.org"
    assert intent["primary"] is True


def test_bare_string_without_at_is_compose_local_part():
    intent = normalize_email_inbox_intent("support")
    assert intent == {"mode": "compose", "local_part": "support", "primary": True}


def test_string_is_stripped():
    intent = normalize_email_inbox_intent("  support  ")
    assert intent["local_part"] == "support"


# ---------------------------------------------------------------------------
# Full dict form
# ---------------------------------------------------------------------------

def test_full_external_form():
    intent = normalize_email_inbox_intent(
        {
            "mode": "external",
            "address": "founder@example.org",
            "provider": "Gmail (DWD)",
            "mailbox_name": "Founder",
            "primary": False,
        }
    )
    assert intent == {
        "mode": "external",
        "address": "founder@example.org",
        "provider": "Gmail (DWD)",
        "mailbox_name": "Founder",
        "primary": False,
    }


def test_full_compose_form():
    intent = normalize_email_inbox_intent(
        {"mode": "compose", "local_part": "support", "provider": "sendgrid"}
    )
    assert intent == {
        "mode": "compose",
        "local_part": "support",
        "provider": "sendgrid",
        "primary": True,
    }


def test_mode_defaults_to_compose_when_omitted():
    intent = normalize_email_inbox_intent({"local_part": "ops"})
    assert intent["mode"] == "compose"
    assert intent["local_part"] == "ops"


def test_mode_is_case_insensitive():
    intent = normalize_email_inbox_intent({"mode": "EXTERNAL", "address": "a@b.co"})
    assert intent["mode"] == "external"


def test_optional_keys_omitted_when_absent():
    intent = normalize_email_inbox_intent({"mode": "compose"})
    assert "provider" not in intent
    assert "mailbox_name" not in intent
    assert "local_part" not in intent
    assert "address" not in intent
    assert "connection" not in intent


def test_external_with_connection_preset():
    """A `connection:` preset signals self-provision a dedicated per-agent
    provider for this external mailbox (the Gmail app-password path)."""
    intent = normalize_email_inbox_intent(
        {"mode": "external", "address": "agent@gmail.com", "connection": "gmail-imap"}
    )
    assert intent["mode"] == "external"
    assert intent["address"] == "agent@gmail.com"
    assert intent["connection"] == "gmail-imap"


# ---------------------------------------------------------------------------
# Validation errors
# ---------------------------------------------------------------------------

def test_external_without_address_raises():
    with pytest.raises(EmailInboxIntentError):
        normalize_email_inbox_intent({"mode": "external"})


def test_compose_with_address_raises():
    # An address only makes sense for external mode — flag the contradiction.
    with pytest.raises(EmailInboxIntentError):
        normalize_email_inbox_intent({"mode": "compose", "address": "a@b.co"})


def test_invalid_mode_raises():
    with pytest.raises(EmailInboxIntentError):
        normalize_email_inbox_intent({"mode": "carrier-pigeon"})


@pytest.mark.parametrize("raw", [123, 1.5, ["a", "b"]])
def test_wrong_type_raises(raw):
    with pytest.raises(EmailInboxIntentError):
        normalize_email_inbox_intent(raw)
