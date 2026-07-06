"""Redaction helpers for provider debug logging.

Provider call dicts — ``litellm_params`` (``RuntimeCallSpec.to_litellm_kwargs``),
``langchain_params`` (``ChatLiteLLM`` constructor kwargs), and
``RuntimeCallSpec.overrides`` — carry **live** credentials:

- a top-level ``api_key`` (the resolved provider key, e.g. an OpenRouter
  ``sk-or-v1-...`` token),
- named LangChain variants such as ``openai_api_key`` / ``anthropic_api_key``
  / ``openrouter_api_key`` (see
  ``LiteLLMUnifiedProvider._merge_call_spec_overrides_into_langchain_params``),
- and bearer / api-key HTTP headers nested inside ``extra_headers``.

These dicts were being logged verbatim at INFO ("LITELLM CALL DEBUG",
"LANGCHAIN WRAPPER DEBUG"), which printed the raw provider key into container
logs — readable by anyone with ``docker logs`` / log-aggregation access.

``redact_sensitive_params`` returns a redacted **copy** safe to log: secret
values are masked to a non-secret prefix + length, while everything useful for
debugging (``model``, ``messages``, ``api_base``, ``temperature``,
``max_tokens``, ``HTTP-Referer``, ...) passes through unchanged.

This consolidates the previously-duplicated, ``api_key``-only inline maskers in
``runtime_call_spec.py`` and ``unified_model_resolver.py`` into one place that
also covers the named variants and nested auth headers.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

# Sentinel for secrets we can't safely show even a prefix of (too short, or a
# non-string value that landed under a secret-named key).
_REDACTED = "***REDACTED***"

# Characters of the secret to keep as a (non-secret) prefix. Eight matches the
# existing provider-layer convention (``RuntimeCallSpec.__repr__`` used
# ``f"{v[:8]}..."``) and only ever exposes the well-known provider prefix
# (``sk-or-v1``, ``sk-ant-a``, ``AIzaSyB`` ...), never the secret body.
_PREFIX_CHARS = 8

# HTTP header names (compared case-insensitively) whose VALUE is a credential.
_SECRET_HEADER_NAMES = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "x-goog-api-key",
        "openai-api-key",
        "anthropic-api-key",
        "x-auth-token",
        "cookie",
        "set-cookie",
    }
)

# Param keys (compared case-insensitively) whose VALUE is a credential, matched
# exactly. ``token`` is exact-only so it never catches ``max_tokens``.
_SECRET_KEY_NAMES = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "password",
        "passwd",
        "secret",
        "token",
        "bearer",
        "cookie",
        "credential",
        "credentials",
    }
)

# Substrings that mark a key as secret-bearing regardless of its prefix — this
# is what catches the named LangChain variants (``openrouter_api_key`` etc.) and
# composite names (``client_secret``, ``aws_secret_access_key``). Each entry is
# deliberately specific enough NOT to match benign params like ``max_tokens``,
# ``api_base``, or ``base_url``.
_SECRET_KEY_SUBSTRINGS = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "access_token",
    "refresh_token",
    "auth_token",
    "session_token",
    "bearer_token",
    "private_key",
)

# Nested mapping keys whose contents are HTTP headers needing header-level
# redaction rather than whole-value masking.
_HEADER_CONTAINER_KEYS = frozenset({"extra_headers", "headers", "default_headers"})


def _is_secret_key(name: str) -> bool:
    """True if a param key's value should be treated as a credential."""
    low = name.lower()
    if low in _SECRET_KEY_NAMES:
        return True
    return any(token in low for token in _SECRET_KEY_SUBSTRINGS)


def mask_secret_value(value: Any) -> str:
    """Mask a secret to ``<prefix>...(len=N)``; ``***REDACTED***`` if too short.

    ``sk-or-v1-abc...xyz`` (51 chars) -> ``sk-or-v1...(len=51)``. The prefix is
    the non-secret provider tag; the length is kept as a debugging signal
    (e.g. "the key looks truncated"). Non-string or <= prefix-length values
    reveal nothing useful, so they collapse to the sentinel.
    """
    if not isinstance(value, str) or len(value) <= _PREFIX_CHARS:
        return _REDACTED
    return f"{value[:_PREFIX_CHARS]}...(len={len(value)})"


def _redact_headers(headers: Mapping[str, Any]) -> Dict[str, Any]:
    """Mask credential-bearing header values; pass the rest through."""
    redacted: Dict[str, Any] = {}
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() in _SECRET_HEADER_NAMES:
            redacted[key] = mask_secret_value(value)
        else:
            redacted[key] = value
    return redacted


def redact_sensitive_params(params: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a log-safe copy of provider call params with credentials masked.

    Masks top-level secret keys (``api_key`` and its named variants,
    ``*_secret``, ``*_token``, ``authorization``, ...) and credential headers
    nested in ``extra_headers`` / ``headers``. Everything else — ``model``,
    ``messages``, ``api_base``, ``temperature``, ``max_tokens``,
    ``HTTP-Referer``, ``X-Title`` — is preserved for debugging.

    Never raises: this runs on a logging path, so a non-mapping input is
    returned unchanged rather than blowing up the caller.
    """
    if not isinstance(params, Mapping):
        return params  # type: ignore[return-value]

    redacted: Dict[str, Any] = {}
    for key, value in params.items():
        if (
            isinstance(key, str)
            and key.lower() in _HEADER_CONTAINER_KEYS
            and isinstance(value, Mapping)
        ):
            redacted[key] = _redact_headers(value)
        elif isinstance(key, str) and _is_secret_key(key):
            redacted[key] = mask_secret_value(value)
        else:
            redacted[key] = value
    return redacted
