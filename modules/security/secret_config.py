"""
Security helpers for environment-backed secrets.

These helpers enforce fail-fast behavior in production while keeping
developer-friendly defaults for local development/test environments.
"""

from __future__ import annotations

import logging
from typing import Iterable

logger = logging.getLogger(__name__)

# Single source of truth for the non-production set lives in
# modules/security/environment.py; re-exported here for back-compat.
from modules.security.environment import NON_PRODUCTION_ENVS as _NON_PROD_ENVS
from modules.security.environment import is_production as _shared_is_production


def _is_production(environment: str | None) -> bool:
    # Classify the ARGUMENT fail-closed (None/empty -> production); never read
    # the process env here — callers resolve the environment themselves.
    return _shared_is_production(environment or "")


def get_required_secret(
    *,
    env_name: str,
    environment: str | None,
    disallowed_values: Iterable[str] | None = None,
    dev_fallback: str | None = None,
    min_length: int = 1,
) -> str:
    """
    Resolve a secret from environment variables with production safety checks.

    In production:
    - env var must exist
    - env var must not be in disallowed_values
    - env var length must satisfy min_length

    In non-production:
    - uses env var when valid
    - otherwise falls back to dev_fallback (if provided) and logs a warning
    """
    import os

    value = os.getenv(env_name)
    value = value.strip() if value else ""
    blocked = {v.strip() for v in (disallowed_values or []) if v is not None}
    in_production = _is_production(environment)

    def _is_valid(candidate: str) -> bool:
        return bool(candidate) and candidate not in blocked and len(candidate) >= min_length

    if _is_valid(value):
        return value

    if in_production:
        blocked_msg = ", ".join(sorted(blocked)) if blocked else "<none>"
        raise RuntimeError(
            f"SECURITY: {env_name} must be set to a strong non-placeholder value in production. "
            f"Rejected values: {blocked_msg}. Minimum length: {min_length}."
        )

    if dev_fallback is None:
        raise RuntimeError(
            f"{env_name} is required but missing/invalid for environment={environment!r}"
        )

    logger.warning(
        "%s is missing/invalid in %s. Using development fallback.",
        env_name,
        environment or "unknown",
    )
    return dev_fallback


# ---------------------------------------------------------------------------
# Internal service-to-service JWT secret (INTERNAL_SERVICE_JWT_SECRET)
# ---------------------------------------------------------------------------

INTERNAL_SERVICE_JWT_SECRET_ENV = "INTERNAL_SERVICE_JWT_SECRET"
INTERNAL_SERVICE_JWT_SECRET_LEGACY_ENV = "VOICE_SIDECAR_JWT_SECRET"

# Known-bad defaults that must never be used in production.
INTERNAL_JWT_DISALLOWED_SECRETS = frozenset({
    "change-me",
    "dev-secret-change-in-production",
    "change_me",
    "changeme",
    "secret",
    "your-secret-here",
    "",
})
INTERNAL_JWT_MIN_SECRET_LENGTH = 32  # 256 bits minimum for HS256

# Emit the legacy-alias deprecation warning once per process, not on
# every token mint/verify.
_legacy_alias_warning_emitted = False


def resolve_internal_service_secrets(
    *,
    dev_fallback: str | None = None,
    canonical_env: str = INTERNAL_SERVICE_JWT_SECRET_ENV,
) -> list[str]:
    """Resolve the internal service-to-service JWT secret(s).

    Single source of truth for the ``INTERNAL_SERVICE_JWT_SECRET`` /
    ``VOICE_SIDECAR_JWT_SECRET`` (legacy alias) pair. Both names refer to
    the same trust domain — see
    docs/architecture/CREDENTIAL_ARCHITECTURE.md (trust-domain table) and
    the drift-bug history in PRs #296 / #299.

    Returns an ordered, non-empty list, **canonical name first**:

    - **Signers** must use element ``[0]`` so new tokens are always
      signed with the canonical secret when it is set.
    - **Verifiers** should try each element in order so tokens signed
      with either name keep verifying during the deprecation window.

    Production (classified fail-closed via
    ``modules.security.environment.is_production``):

    - raises ``RuntimeError`` when neither env var is set;
    - raises ``RuntimeError`` when any configured value is a known-bad
      placeholder or shorter than ``INTERNAL_JWT_MIN_SECRET_LENGTH``
      (a weak value in the accept-list would weaken every verifier).

    Non-production: returns the configured value(s); when nothing is
    configured returns ``[dev_fallback]``, or raises ``RuntimeError`` if
    ``dev_fallback`` is ``None`` (callers that must not silently mint
    with a guessable secret, e.g. HTTPSecretsProvider).

    A deprecation warning is logged once per process when only the
    legacy alias is set.

    Args:
        dev_fallback: Development-only fallback secret. Callers keep
            their historical per-site fallback values so existing
            signer/verifier pairs stay in agreement.
        canonical_env: Override for the canonical env var name
            (HTTPSecretsProvider exposes this as ``jwt_secret_env`` in
            its provider config).
    """
    import os

    global _legacy_alias_warning_emitted

    canonical = os.environ.get(canonical_env)
    legacy = os.environ.get(INTERNAL_SERVICE_JWT_SECRET_LEGACY_ENV)

    secrets_to_try: list[str] = []
    if canonical:
        secrets_to_try.append(canonical)
    if legacy and legacy != canonical:
        secrets_to_try.append(legacy)

    if legacy and not canonical and not _legacy_alias_warning_emitted:
        logger.warning(
            "%s is set but %s is not. %s is a deprecated alias and will be "
            "removed in a future release. Set %s to the same value and "
            "remove %s when ready.",
            INTERNAL_SERVICE_JWT_SECRET_LEGACY_ENV,
            canonical_env,
            INTERNAL_SERVICE_JWT_SECRET_LEGACY_ENV,
            canonical_env,
            INTERNAL_SERVICE_JWT_SECRET_LEGACY_ENV,
        )
        _legacy_alias_warning_emitted = True

    if _shared_is_production(None):
        if not secrets_to_try:
            raise RuntimeError(
                f"SECURITY: {canonical_env} must be set in production "
                f"({INTERNAL_SERVICE_JWT_SECRET_LEGACY_ENV} is accepted as a "
                "legacy alias). Generate a secure secret with: "
                "python -c \"import secrets; print(secrets.token_urlsafe(32))\""
            )
        for value in secrets_to_try:
            if value.lower() in INTERNAL_JWT_DISALLOWED_SECRETS:
                raise RuntimeError(
                    f"SECURITY: {canonical_env} (or its legacy alias) is set "
                    f"to a known-bad default ('{value}'). Generate a secure "
                    "secret with: python -c \"import secrets; "
                    "print(secrets.token_urlsafe(32))\""
                )
            if len(value) < INTERNAL_JWT_MIN_SECRET_LENGTH:
                raise RuntimeError(
                    f"SECURITY: {canonical_env} (or its legacy alias) must be "
                    f"at least {INTERNAL_JWT_MIN_SECRET_LENGTH} characters. "
                    f"Current length: {len(value)}. Generate a secure secret "
                    "with: python -c \"import secrets; "
                    "print(secrets.token_urlsafe(32))\""
                )
        return secrets_to_try

    if not secrets_to_try:
        if dev_fallback is None:
            raise RuntimeError(
                f"{canonical_env} (or legacy alias "
                f"{INTERNAL_SERVICE_JWT_SECRET_LEGACY_ENV}) is required but "
                "not set"
            )
        logger.warning(
            "Using default internal-service JWT secret - DO NOT USE IN PRODUCTION"
        )
        secrets_to_try.append(dev_fallback)
    return secrets_to_try
