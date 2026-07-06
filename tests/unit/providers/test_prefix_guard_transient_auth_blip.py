"""Regression test: OpenRouter "No cookie auth credentials found" must be
classified as a TRANSIENT blip (retry + short cooldown), not a real auth
failure (60s provider disable).

litellm wraps this upstream/router hiccup as ``AuthenticationError``. The
prefix guard's ``_is_auth_error`` classified anything with that class name as
auth, so a single blip tripped the 60s auth cooldown and fail-fasted EVERY
embedding for that window. Observed live: exactly 91 memories stored without
embeddings on each prod_launch seed (2026-06). The key is valid (other calls
and the /key probe succeed) — a retry works — so the right classification is
transient.
"""

from __future__ import annotations

from modules.providers import litellm_prefix_guard as g


class AuthenticationError(Exception):
    """Stand-in for litellm.AuthenticationError — the classifiers key off the
    class name ("authenticationerror") and the message, not class identity."""


_BLIP = AuthenticationError(
    'litellm.AuthenticationError: OpenrouterException - '
    '{"error":{"message":"No cookie auth credentials found","code":401}}'
)


def test_no_cookie_auth_blip_is_not_classified_as_auth():
    # Was True on the buggy path -> tripped the 60s embeddings disable.
    assert g._is_auth_error(_BLIP) is False


def test_no_cookie_auth_blip_is_classified_as_transient():
    # -> short transient cooldown + retry instead of a hard disable.
    assert g._is_transient_upstream_error(_BLIP) is True


def test_genuine_invalid_key_still_classified_as_auth():
    # A real credential rejection must NOT be reclassified as transient.
    real = AuthenticationError("OpenrouterException - invalid api key")
    assert g._is_auth_error(real) is True
    assert g._is_transient_upstream_error(real) is False


def test_existing_5xx_transient_classification_unchanged():
    # Guard against regressing the pre-existing transient matchers.
    e = Exception("Internal Server Error 500 from upstream")
    assert g._is_transient_upstream_error(e) is True
    assert g._is_auth_error(e) is False
