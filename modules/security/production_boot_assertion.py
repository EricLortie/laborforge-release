"""Fail-closed production boot assertion.

Called at process startup by the API (``runtime/api.py``) and Celery
workers/beat (``modules/celery_app.py``). Converts the platform's security
posture from "secure iff ENVIRONMENT is spelled correctly" into "won't boot
unless provably safe":

1. **Fingerprint cross-check (runs in every environment):** if the deployment
   *claims* to be development but carries production-only configuration
   (GCP secrets provider, GCS storage default, the ops-runner shared secret),
   refuse to boot — that combination means dev fallback secrets would be live
   in a production-shaped deployment.
2. **Production checks (fail-closed — unset ENVIRONMENT counts as production):**
   the local-auth bypass must be fully absent, no critical secret may hold a
   known dev-default value, component-required secrets must be present and
   long enough, and a configured GCP Secret Manager provider must actually be
   importable (today a missing client library silently falls back).

All problems are collected and reported together so an operator fixes the
deployment in one pass instead of peeling failures one boot at a time.
"""

from __future__ import annotations

import importlib.util
import logging
import os
from pathlib import Path
from typing import List, Tuple

from modules.security.environment import get_effective_environment, is_production

logger = logging.getLogger(__name__)

# Every dev-fallback / compose-default secret value that exists anywhere in the
# codebase or compose files. If one of these shows up in a production process,
# the deployment is running on publicly-known constants.
KNOWN_DEV_DEFAULT_SECRETS = frozenset(
    {
        "dev-auth-secret-change-in-production",
        "dev-refresh-secret-change-in-production",
        "dev-secret-change-in-production",
        "dev-only-insecure-key-do-not-use-in-production",
        "laborforge-dev-app-secret-not-for-production-123456",
        "laborforge-dev-auth-secret-not-for-production-123456",
        "laborforge-dev-refresh-secret-not-for-production-123456",
        "laborforge-dev-oauth2-secret-not-for-production-123456",
        "laborforge-dev-guest-session-secret-not-for-production-123456",
        "default-secret-key-change-in-production",
        "your-secret-key-change-in-production",
        "your-secret-key",
        "change-me",
        "change_me",
        "changeme",
        "secret",
        "password",
    }
)

# Secret env vars whose VALUE is checked against the dev-default set whenever
# they are present (regardless of component).
_VALUE_CHECKED_SECRETS = (
    "APP_SECRET",
    "AUTH_SECRET",
    "REFRESH_SECRET",
    "INTERNAL_SERVICE_JWT_SECRET",
    "GUEST_SESSION_SECRET_KEY",
    "VOICE_SIDECAR_JWT_SECRET",
    "OAUTH2_CLIENT_SECRET",
)

# Secrets each component must have PRESENT (and minimum length) in production.
_REQUIRED_SECRETS = {
    "api": (("APP_SECRET", 32), ("AUTH_SECRET", 16), ("INTERNAL_SERVICE_JWT_SECRET", 32)),
    "worker": (("APP_SECRET", 32), ("INTERNAL_SERVICE_JWT_SECRET", 32)),
    "beat": (("APP_SECRET", 32), ("INTERNAL_SERVICE_JWT_SECRET", 32)),
}


def _production_fingerprints() -> List[str]:
    """Names of production-only configuration present in this process env."""
    hits: List[str] = []
    if (os.getenv("SECRETS_PROVIDER") or "").strip().lower() == "gcp":
        hits.append("SECRETS_PROVIDER=gcp")
    if (os.getenv("DEFAULT_STORAGE_PROVIDER") or "").strip().lower() == "google_cloud":
        hits.append("DEFAULT_STORAGE_PROVIDER=google_cloud")
    if (os.getenv("CLOUD_OPS_RUNNER_SHARED_SECRET") or "").strip():
        hits.append("CLOUD_OPS_RUNNER_SHARED_SECRET is set")
    return hits


def _dev_module_present() -> bool:
    """Is the dev-only local-auth bypass module importable in this runtime?"""
    try:
        return importlib.util.find_spec("modules.dev.local_auth") is not None
    except ModuleNotFoundError:
        # Parent package (modules.dev) absent — expected in production images.
        return False


def _gcp_secret_manager_importable() -> bool:
    try:
        return importlib.util.find_spec("google.cloud.secretmanager") is not None
    except ModuleNotFoundError:
        return False


def _bypass_marker_path() -> Path:
    return Path(
        os.getenv("LABORFORGE_LOCAL_AUTH_BYPASS_MARKER") or "config/local_auth_bypass.flag"
    )


def assert_production_safety(component: str = "api") -> None:
    """Hard-fail the process when production security invariants are not met.

    Raises:
        RuntimeError: listing every violated invariant. Callers should NOT
        catch this — a process that fails the assertion must not serve.
    """
    environment = get_effective_environment()
    fingerprints = _production_fingerprints()

    if not is_production(environment):
        if fingerprints:
            raise RuntimeError(
                "SECURITY: ENVIRONMENT="
                f"{environment!r} claims non-production, but production-only "
                f"configuration is present: {', '.join(fingerprints)}. "
                "This combination would run publicly-known dev fallback secrets "
                "inside a production-shaped deployment. Set ENVIRONMENT=production "
                "(or remove the production configuration) and reboot."
            )
        logger.debug(
            "Production boot assertion skipped (environment=%s, component=%s)",
            environment,
            component,
        )
        return

    problems: List[str] = []

    # 1. The local-auth bypass must be fully absent.
    if (os.getenv("LABORFORGE_LOCAL_AUTH_BYPASS") or "").strip():
        problems.append("LABORFORGE_LOCAL_AUTH_BYPASS must not be set in production.")
    if _dev_module_present():
        problems.append(
            "modules.dev.local_auth is present in the production runtime. "
            "Build production images with docker/Dockerfile.prod."
        )
    marker = _bypass_marker_path()
    if marker.exists():
        problems.append(
            f"Local auth bypass marker file exists at '{marker}'. Remove it before deploying."
        )

    # 2. No critical secret may hold a known dev-default value.
    for name in _VALUE_CHECKED_SECRETS:
        value = (os.getenv(name) or "").strip()
        if value and value.lower() in KNOWN_DEV_DEFAULT_SECRETS:
            problems.append(
                f"{name} is set to a known dev-default value. Generate a real secret: "
                "python -c \"import secrets; print(secrets.token_urlsafe(32))\""
            )

    # 3. Component-required secrets must be present and long enough.
    required: Tuple[Tuple[str, int], ...] = _REQUIRED_SECRETS.get(
        component, _REQUIRED_SECRETS["worker"]
    )
    for name, min_length in required:
        value = (os.getenv(name) or "").strip()
        if not value:
            problems.append(f"{name} is required in production (component={component}).")
        elif len(value) < min_length:
            problems.append(
                f"{name} must be at least {min_length} characters in production "
                f"(current length: {len(value)})."
            )

    # 4. A configured GCP Secret Manager provider must actually be importable —
    #    today the factory silently falls back to the database provider when the
    #    client library is missing, so the operator believes secrets are in GCP
    #    when they are not.
    if (os.getenv("SECRETS_PROVIDER") or "").strip().lower() == "gcp":
        if not _gcp_secret_manager_importable():
            problems.append(
                "SECRETS_PROVIDER=gcp is configured but google-cloud-secret-manager "
                "is not installed; the secrets factory would silently fall back to "
                "the database provider. Install the dependency or change the provider."
            )

    if problems:
        raise RuntimeError(
            "SECURITY: production boot assertion failed "
            f"(component={component}):\n- " + "\n- ".join(problems)
        )

    logger.info("[OK] Production posture verified (component=%s)", component)
