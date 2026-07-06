"""Pluggable email-provider auth modes.

An ``EmailProvider`` instance authenticates via an *auth mode* — a property of
the instance, **not** a hardcoded per-provider branch. The send/receive
capability is identical across modes; only how the instance proves who it is
differs:

  - ``secrets_ref``      : username + password from the encrypted credential
                           store (IMAP/SMTP). Hydrated by
                           ``email_provider_runtime.hydrate_secrets_ref``.
  - ``oauth_user``       : a stored per-user OAuth access token — the
                           "connect your Gmail/Outlook account" flow.
  - ``service_account``  : an access token **minted** by impersonating a
                           mailbox through a service account. For Google this
                           is domain-wide delegation (no per-agent consent);
                           Microsoft app-only is the equivalent and can
                           register here later without touching the dispatch.
  - ``ip_relay``         : no credentials (IP-allowlisted relay, e.g. the
                           Google Workspace SMTP relay used for outbound).

The point: ``oauth_user`` and ``service_account`` are two *instances* of the
same Gmail send/receive capability, selected by config — not two hardcoded
providers. Provider-*family* specifics (Google's token endpoint, scopes) live
inside a mode's resolver, keyed by family, so the abstraction stays generic.

This module is deliberately free of DB/ORM imports so it can be unit-tested in
isolation; the DB-aware wiring lives in ``email_provider_runtime``.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# Canonical mode names.
AUTH_MODE_SECRETS_REF = "secrets_ref"
AUTH_MODE_OAUTH_USER = "oauth_user"
AUTH_MODE_SERVICE_ACCOUNT = "service_account"
AUTH_MODE_IP_RELAY = "ip_relay"

VALID_AUTH_MODES = frozenset(
    {AUTH_MODE_SECRETS_REF, AUTH_MODE_OAUTH_USER, AUTH_MODE_SERVICE_ACCOUNT, AUTH_MODE_IP_RELAY}
)

# Provider families that historically used per-user OAuth. Used ONLY to infer
# the mode for rows seeded before ``auth_mode`` existed; new rows set it
# explicitly. Kept local (not imported from the runtime/watch modules) so this
# stays import-light.
_OAUTH_PROVIDER_NAMES = frozenset({"google_mail", "microsoft_mail"})

# Default Gmail scopes for delegated send + receive. ``gmail.modify`` covers
# reading messages and removing the UNREAD label (what the poll loop does).
DEFAULT_GMAIL_SA_SCOPES: Tuple[str, ...] = (
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
)

# Provider-name → family, for routing family-specific token minting.
_PROVIDER_FAMILY = {
    "google_mail": "google",
    "gmail": "google",
    "microsoft_mail": "microsoft",
}


def provider_family(provider_name: Optional[str]) -> str:
    """Map a provider_name to its auth family (e.g. google_mail -> google)."""
    return _PROVIDER_FAMILY.get((provider_name or "").strip().lower(), (provider_name or "").strip().lower())


def resolve_auth_mode(provider_record: Any) -> str:
    """Return the auth mode for a provider instance.

    Explicit ``provider_config['auth_mode']`` wins. Otherwise infer for
    backward compatibility with rows seeded before the field existed: OAuth
    provider families default to ``oauth_user``; everything else (SMTP/IMAP)
    to ``secrets_ref``.
    """
    config = getattr(provider_record, "provider_config", None) or {}
    explicit = str(config.get("auth_mode") or "").strip()
    if explicit:
        return explicit
    if getattr(provider_record, "provider_name", None) in _OAUTH_PROVIDER_NAMES:
        return AUTH_MODE_OAUTH_USER
    return AUTH_MODE_SECRETS_REF


@dataclass
class MintedToken:
    """A short-lived access token minted for a delegated mailbox."""
    access_token: str
    expires_at: Optional[datetime]


# ---------------------------------------------------------------------------
# Service-account (domain-wide delegation) token minting
# ---------------------------------------------------------------------------

# Process-local cache so we don't hit the token endpoint on every 60s poll.
# Keyed by (provider_id, subject). Google SA tokens last ~1h; we refresh a few
# minutes early. Best-effort only — correctness never depends on the cache.
_TOKEN_CACHE: Dict[Tuple[int, str], MintedToken] = {}
_TOKEN_CACHE_LOCK = threading.Lock()
_TOKEN_REFRESH_SKEW = timedelta(minutes=5)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def mint_service_account_token(
    *,
    provider_id: int,
    provider_name: str,
    delegated_sa_email: str,
    subject: str,
    scopes: List[str],
    use_cache: bool = True,
) -> MintedToken:
    """Mint an impersonated access token via KEYLESS domain-wide delegation.

    No downloadable service-account key is used — the platform's org disables
    key creation (``iam.disableServiceAccountKeyCreation``), and keyless is
    Google's recommended pattern. Instead the ambient runtime identity
    (``google.auth.default()`` — on GCE the VM's service account) calls
    ``iamcredentials.signJwt`` on ``delegated_sa_email`` to produce a
    domain-wide-delegation assertion (iss=SA, sub=mailbox), then exchanges it
    at Google's token endpoint for an access token that acts AS ``subject``
    (the mailbox).

    Requirements:
      - the ambient identity holds ``roles/iam.serviceAccountTokenCreator`` on
        ``delegated_sa_email``;
      - ``delegated_sa_email``'s client ID is authorized for ``scopes`` in the
        Workspace admin console (domain-wide delegation).

    Args:
        provider_id: EmailProvider id (cache key + diagnostics).
        provider_name: e.g. ``"google_mail"``; routed to a family.
        delegated_sa_email: the service account to impersonate (whose client
            ID is granted domain-wide delegation in Workspace admin).
        subject: the mailbox to impersonate (e.g. admin@laborforge.io).
        scopes: OAuth scopes the delegation is authorized for.
        use_cache: reuse a still-valid token for (provider_id, subject).

    Raises:
        ValueError: unsupported family, or missing subject / delegated SA.
    """
    family = provider_family(provider_name)
    if family != "google":
        raise ValueError(
            f"service_account auth mode is implemented for the Google family only; "
            f"got provider_name={provider_name!r} (family={family!r}). "
            f"Microsoft app-only delegation can be added here later."
        )
    subject = (subject or "").strip()
    if not subject:
        raise ValueError("service_account token mint requires a non-empty subject (mailbox)")
    delegated_sa_email = (delegated_sa_email or "").strip()
    if not delegated_sa_email:
        raise ValueError(
            "service_account token mint requires delegated_service_account "
            "(the SA email to impersonate via domain-wide delegation)"
        )

    key = (int(provider_id), subject.lower())
    if use_cache:
        with _TOKEN_CACHE_LOCK:
            cached = _TOKEN_CACHE.get(key)
            if cached and cached.expires_at and cached.expires_at - _TOKEN_REFRESH_SKEW > _utcnow():
                return cached

    # Imported lazily so the module imports without google-auth present
    # (e.g. in environments that never use this mode).
    import google.auth
    import requests
    from google.auth.transport.requests import AuthorizedSession

    # Ambient runtime identity (the GCE VM service account in prod, via the
    # metadata server). The cloud-platform scope covers iamcredentials.signJwt.
    source_creds, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )

    now = int(time.time())
    claims = {
        "iss": delegated_sa_email,
        "sub": subject,
        "scope": " ".join(scopes),
        "aud": "https://oauth2.googleapis.com/token",
        "iat": now,
        "exp": now + 3600,
    }

    # 1) Have the ambient identity sign the DWD assertion AS the delegated SA.
    sign_url = (
        "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/"
        f"{delegated_sa_email}:signJwt"
    )
    session = AuthorizedSession(source_creds)
    sign_resp = session.post(sign_url, json={"payload": json.dumps(claims)}, timeout=30)
    sign_resp.raise_for_status()
    signed_jwt = sign_resp.json()["signedJwt"]

    # 2) Exchange the signed assertion for an impersonated access token. This
    # exchange is authenticated BY the assertion itself — no auth header.
    token_resp = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": signed_jwt,
        },
        timeout=30,
    )
    token_resp.raise_for_status()
    payload = token_resp.json()
    access_token = payload.get("access_token")
    if not access_token:
        raise ValueError(f"jwt-bearer exchange returned no access_token: {payload!r}")
    expires_in = int(payload.get("expires_in", 3600))
    expiry = _utcnow() + timedelta(seconds=expires_in)

    token = MintedToken(access_token=access_token, expires_at=expiry)
    if use_cache and access_token:
        with _TOKEN_CACHE_LOCK:
            _TOKEN_CACHE[key] = token
    logger.info(
        "Minted keyless DWD token for provider %s impersonating %s via %s (expires %s)",
        provider_id, subject, delegated_sa_email, expiry.isoformat(),
    )
    return token


def clear_token_cache() -> None:
    """Drop all cached minted tokens (test hook / forced refresh)."""
    with _TOKEN_CACHE_LOCK:
        _TOKEN_CACHE.clear()
