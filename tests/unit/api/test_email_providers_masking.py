"""Test that sensitive credential fields are masked in API responses.

Regression test for the IMAP-password leak: the original
``_mask_sensitive_config`` in ``modules/api/email_providers.py`` masked
``smtp_password`` but not ``imap_password``, which meant the
``GET /api/email-providers`` endpoint returned IMAP app-passwords in
plaintext to any ecosystem admin. This file proves the mask now covers
every sensitive field shape.

The masking helper is the single chokepoint between the DB and the API
response surface for ``provider_config`` and ``inbound_config``. If a
new sensitive field shows up in a future provider integration (e.g.
``oauth_client_secret``, ``device_code``, ``app_password``), it needs
either an entry in ``_SENSITIVE_PROVIDER_CONFIG_FIELDS`` or a name that
matches the ``_password`` / ``_secret`` / ``_token`` / ``_api_key``
suffix rule.
"""

from __future__ import annotations

import pytest

from modules.api._provider_kinds.policy_helpers import mask_sensitive_config as _shared_mask
from modules.api.email_extras import _EMAIL_SENSITIVE_FIELDS, _INBOUND_SENSITIVE_POLICY

# The masking helper + sensitive-field list moved out of email_providers.py into
# the shared provider-kind policy layer (the T1.2 unification). Re-bind the names
# this regression suite uses to the new canonical API so it keeps proving the
# exact same behaviour (the masking rule is byte-identical: first4...last4).
_SENSITIVE_PROVIDER_CONFIG_FIELDS = _EMAIL_SENSITIVE_FIELDS


def _mask_sensitive_config(config):
    return _shared_mask(config, _INBOUND_SENSITIVE_POLICY)


# ---------------------------------------------------------------------------
# Fields the original implementation masked correctly
# ---------------------------------------------------------------------------

def test_smtp_password_is_masked():
    """The original SMTP path was already covered; this proves it didn't regress."""
    masked = _mask_sensitive_config({"smtp_password": "jknqenknnljvqacw"})
    assert masked["smtp_password"] == "jknq...qacw"


def test_api_key_is_masked():
    masked = _mask_sensitive_config({"api_key": "sk-proj-AAAABBBBCCCC"})
    assert masked["api_key"] == "sk-p...CCCC"


# ---------------------------------------------------------------------------
# Regression: fields the original mask missed
# ---------------------------------------------------------------------------

def test_imap_password_is_masked():
    """The leak this PR fixes — IMAP app-passwords were returned plaintext."""
    masked = _mask_sensitive_config({"imap_password": "jknqenknnljvqacw"})
    assert masked["imap_password"] != "jknqenknnljvqacw"
    assert masked["imap_password"] == "jknq...qacw"


def test_bare_password_field_is_masked():
    """Some legacy provider configs use the bare key ``password``."""
    masked = _mask_sensitive_config({"password": "supersecret123"})
    assert masked["password"] == "supe...t123"


def test_app_password_is_masked():
    """Anthropic/Google/Atlassian-style app passwords."""
    masked = _mask_sensitive_config({"app_password": "abcd1234efgh5678"})
    assert masked["app_password"] == "abcd...5678"


def test_oauth_refresh_token_is_masked():
    masked = _mask_sensitive_config({"refresh_token": "1//0gAAAAAAAAA"})
    assert masked["refresh_token"] == "1//0...AAAA"


def test_oauth_access_token_is_masked():
    masked = _mask_sensitive_config({"access_token": "ya29.aAAAAAAA"})
    assert masked["access_token"] == "ya29...AAAA"


# ---------------------------------------------------------------------------
# Suffix-rule: any new field ending in _password / _secret / _token / _api_key
# is masked automatically without needing an allowlist entry.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("field_name", [
    "mailgun_api_key",       # known suffix
    "future_provider_api_key",  # hypothetical future suffix match
    "device_code_secret",    # _secret suffix
    "session_token",         # _token suffix
    "imap_user_password",    # _password suffix
])
def test_suffix_rule_catches_new_sensitive_fields(field_name):
    masked = _mask_sensitive_config({field_name: "REALLYSECRETVALUE12345"})
    assert masked[field_name] == "REAL...2345"


# ---------------------------------------------------------------------------
# Non-sensitive fields stay un-masked
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("field_name", [
    "smtp_host", "smtp_port", "imap_host", "imap_port",
    "smtp_username", "imap_username", "from_address",
    "use_ssl", "use_tls", "polling_interval", "method",
])
def test_non_sensitive_fields_unchanged(field_name):
    masked = _mask_sensitive_config({field_name: "imap.gmail.com"})
    assert masked[field_name] == "imap.gmail.com"


def test_short_secret_is_collapsed_to_stars():
    """Values <= 8 chars don't get a prefix/suffix preview — would leak too much."""
    masked = _mask_sensitive_config({"api_key": "ab"})
    assert masked["api_key"] == "****"


def test_empty_string_is_left_alone():
    """Empty / falsy values aren't masked (nothing to mask)."""
    masked = _mask_sensitive_config({"api_key": ""})
    assert masked["api_key"] == ""


def test_none_value_is_left_alone():
    masked = _mask_sensitive_config({"api_key": None})
    assert masked["api_key"] is None


def test_empty_config_dict_returns_empty():
    assert _mask_sensitive_config({}) == {}


def test_none_config_returns_empty_dict():
    assert _mask_sensitive_config(None) == {}


def test_original_dict_is_not_mutated():
    original = {"imap_password": "secret123"}
    _mask_sensitive_config(original)
    assert original == {"imap_password": "secret123"}


# ---------------------------------------------------------------------------
# Full provider config / inbound config shapes (the real call-sites)
# ---------------------------------------------------------------------------

def test_mask_full_smtp_provider_config():
    cfg = {
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "smtp_username": "user@gmail.com",
        "smtp_password": "appsecret16chars",
        "use_tls": True,
        "from_address": "user@gmail.com",
    }
    masked = _mask_sensitive_config(cfg)
    # Sensitive masked
    assert masked["smtp_password"] == "apps...hars"
    # Non-sensitive preserved
    assert masked["smtp_host"] == "smtp.gmail.com"
    assert masked["smtp_port"] == 587
    assert masked["smtp_username"] == "user@gmail.com"
    assert masked["use_tls"] is True


def test_mask_full_imap_inbound_config():
    cfg = {
        "method": "imap",
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "imap_username": "user@gmail.com",
        "imap_password": "appsecret16chars",
        "use_ssl": True,
        "polling_interval": 60,
    }
    masked = _mask_sensitive_config(cfg)
    # The fix: imap_password is now redacted
    assert masked["imap_password"] == "apps...hars"
    # Non-sensitive preserved
    assert masked["imap_host"] == "imap.gmail.com"
    assert masked["imap_username"] == "user@gmail.com"


def test_sensitive_allowlist_contains_expected_fields():
    """A direct check that the allowlist hasn't drifted away from the fields
    we expect to be covered. Tests above prove the masking works; this
    proves the allowlist documents the intent."""
    must_be_present = {
        "smtp_password",
        "imap_password",
        "app_password",
        "password",
        "api_key",
        "refresh_token",
        "access_token",
        "client_secret",
        "secret",
    }
    missing = must_be_present - _SENSITIVE_PROVIDER_CONFIG_FIELDS
    assert not missing, f"Sensitive allowlist missing fields: {sorted(missing)}"
