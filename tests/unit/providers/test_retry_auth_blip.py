"""Transient auth-shaped blips must retry, not hard-fail.

Some upstream providers return an auth-shaped error that is NOT a credential
rejection — the API key is valid and a retry succeeds:

- OpenRouter: "No cookie auth credentials found" (handled since #967)
- Deepseek (reached via OpenRouter routing): "Authentication Fails (governor)"
  — its governance gate momentarily rejecting under load.

litellm wraps both as ``AuthenticationError``. The retry classifier used to
match the class name and classify them as hard ``auth`` (not retryable), so a
single transient blip killed the whole turn (observed live on prod 2026-06-16:
the first public chat turn after a reseed died on the governor blip). These
must classify as ``transient`` so the turn retries.
"""

from modules.providers.retry import ProviderRetryPolicy
from modules.providers.litellm_prefix_guard import _is_transient_auth_blip


class _AuthError(Exception):
    """Stand-in for litellm.AuthenticationError (classified by message)."""


def _classify(message):
    return ProviderRetryPolicy()._classify_error(_AuthError(message))


def test_deepseek_governor_blip_is_transient():
    etype, _retry_after, should_retry = _classify(
        "litellm.AuthenticationError: DeepseekException - Authentication Fails (governor)"
    )
    assert etype == "transient"
    assert should_retry is True


def test_openrouter_no_cookie_blip_is_transient():
    etype, _retry_after, should_retry = _classify(
        "litellm.AuthenticationError: No cookie auth credentials found"
    )
    assert etype == "transient"
    assert should_retry is True


def test_real_invalid_key_remains_hard_auth():
    etype, _retry_after, should_retry = _classify(
        "AuthenticationError: invalid api key provided"
    )
    assert etype == "auth"
    assert should_retry is False


def test_blip_markers_match_real_error_strings():
    assert _is_transient_auth_blip("DeepseekException - Authentication Fails (governor)")
    assert _is_transient_auth_blip("No cookie auth credentials found")
    assert not _is_transient_auth_blip("invalid api key")
