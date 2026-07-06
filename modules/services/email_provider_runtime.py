"""
Email provider runtime helpers.

Builds provider instances from canonical EmailProvider records, including OAuth
token hydration for first-class OAuth-backed mail providers and ``secrets_ref``
resolution for non-OAuth providers seeded via ``config/agent_bindings.yaml``.

``secrets_ref`` convention
==========================

Non-OAuth providers (IMAP-bound Gmail, Outlook IMAP, Fastmail, etc.) carry
their credentials in the encrypted ``UnifiedCredentialService`` store, NOT
plaintext in ``provider_config`` / ``inbound_config`` JSONB columns. The
JSONB blob holds only:

  - Non-sensitive connection settings (``imap_host``, ``imap_port``,
    ``use_ssl``, ``polling_interval``, ``from_address``, etc.)
  - A pointer to where the credential lives: ``secrets_ref``

Example shape::

    inbound_config = {
        "method": "imap",
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "use_ssl": True,
        "polling_interval": 60,
        "secrets_ref": {
            "namespace": "agent_external",
            "identifier": "uncertain-eric",
        },
    }

At fetch time, ``hydrate_secrets_ref(db, ecosystem_id, config, prefix="imap")``
resolves the credential via ``UnifiedCredentialService.get_credential`` and
writes ``imap_username`` + ``imap_password`` (or ``smtp_username`` +
``smtp_password``) into a returned copy of the dict. The legacy provider
classes (``email_providers/smtp.py``) keep reading those fields and need no
change.

Backward compatibility: if ``secrets_ref`` is absent and the legacy
plaintext fields are present, ``hydrate_secrets_ref`` returns the config
unchanged. This lets pre-PR-#425 rows (and any rows configured directly
via the REST API) keep working until they're re-seeded.

Failure modes:

  - ``secrets_ref`` present but credential missing → raises
    ``MissingCredentialError``. The polling loop and REST endpoints
    catch this and surface a clear error to the operator instead of a
    cryptic ``KeyError`` deep in the IMAP login path.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.email_providers.factory import EmailProviderFactory
from modules.models import EmailProvider
from modules.services.credential_service import UnifiedCredentialService


logger = logging.getLogger(__name__)


OAUTH_EMAIL_PROVIDER_NAMES = {"google_mail", "microsoft_mail"}


class MissingCredentialError(ValueError):
    """Raised when a ``secrets_ref`` points at a credential that doesn't exist.

    Subclass of ``ValueError`` so existing call sites that broadly except
    ``ValueError`` catch this without needing to import the type. Callers
    that want a specific error message (the polling loop, the verify
    endpoint) can except this directly.
    """


def hydrate_secrets_ref(
    db: Session,
    ecosystem_id: int,
    config: Optional[Dict[str, Any]],
    *,
    field_prefix: str,
    credential_service: Optional[UnifiedCredentialService] = None,
) -> Dict[str, Any]:
    """Resolve a ``secrets_ref`` pointer into plaintext ``<prefix>_username``
    and ``<prefix>_password`` fields on a returned copy of the config dict.

    Args:
        db: SQLAlchemy session — needed to instantiate
            ``UnifiedCredentialService`` if one isn't injected.
        ecosystem_id: Ecosystem owning the credential.
        config: The ``provider_config`` or ``inbound_config`` JSONB blob.
            May be None / empty / missing the secrets_ref entirely — all
            of those return a sensible default.
        field_prefix: ``"imap"`` for inbound_config, ``"smtp"`` for
            provider_config. The hydrated fields are
            ``f"{prefix}_username"`` and ``f"{prefix}_password"``.
        credential_service: Optional pre-built service. Tests inject a
            fake; production callers pass None and the default kicks in.

    Returns:
        A shallow copy of ``config`` with the secrets_ref pointer removed
        and the prefix fields filled in. Returns the original dict
        (still a copy) unchanged if no secrets_ref was present.

    Raises:
        MissingCredentialError: if secrets_ref points at a credential
            that doesn't exist in the store. The pointer is preserved in
            the error message so the operator can diagnose.
    """
    if not config:
        return dict(config or {})

    out = dict(config)
    ref = out.get("secrets_ref")

    # Pass-through: nothing to hydrate.
    if not ref:
        return out

    # Validate the pointer shape early — better to error here than to
    # fail with a cryptic KeyError inside the credential service.
    if not isinstance(ref, dict):
        raise MissingCredentialError(
            f"secrets_ref must be a mapping; got {type(ref).__name__}"
        )
    namespace = (ref.get("namespace") or "").strip()
    identifier = (ref.get("identifier") or "").strip()
    if not namespace or not identifier:
        raise MissingCredentialError(
            f"secrets_ref requires both 'namespace' and 'identifier'; got {ref!r}"
        )

    svc = credential_service or UnifiedCredentialService(db, ecosystem_id=ecosystem_id)
    expected_shape = ref.get("shape") or None
    try:
        credential = svc.get_credential(
            namespace=namespace,
            identifier=identifier,
            expected_shape=expected_shape,
        )
    except Exception as e:
        raise MissingCredentialError(
            f"Failed to resolve secrets_ref namespace={namespace!r} "
            f"identifier={identifier!r}: {e}"
        ) from e

    if credential is None:
        raise MissingCredentialError(
            f"Credential not found for secrets_ref namespace={namespace!r} "
            f"identifier={identifier!r}. Re-run the agent_bindings seeder "
            f"or store the credential via UnifiedCredentialService."
        )

    # Map the credential's standard keys to the provider's prefix fields.
    # Only write a field if the credential carries it — don't clobber a
    # caller-provided username with None.
    username = credential.get("username")
    password = credential.get("password")
    if username is not None:
        out.setdefault(f"{field_prefix}_username", username)
    if password is not None:
        # Always overwrite the password field — the credential store is
        # the source of truth. Any plaintext leftover in JSONB is stale.
        out[f"{field_prefix}_password"] = password

    # Strip the pointer from the runtime view so it doesn't leak through
    # to logs or provider-internal serialization.
    out.pop("secrets_ref", None)

    return out


def build_email_provider_runtime_config(
    db: Session,
    ecosystem_id: int,
    provider_record: EmailProvider,
) -> Dict[str, Any]:
    """Return provider config enriched with runtime OAuth credentials when needed.

    For OAuth-backed providers (google_mail, microsoft_mail) this fetches the
    access_token from ``UnifiedCredentialService.get_oauth_tokens``.

    For non-OAuth providers carrying a ``secrets_ref`` pointer (the
    ``agent_bindings.yaml`` seeded path), this resolves the credential and
    hydrates ``smtp_username`` + ``smtp_password`` into the returned dict.
    Legacy rows with plaintext credentials in JSONB still work unchanged.
    """
    config = dict(provider_record.provider_config or {})
    config.setdefault("provider_id", provider_record.id)
    config.setdefault("ecosystem_id", ecosystem_id)

    # Dispatch on the provider instance's auth mode rather than hardcoding by
    # provider_name. resolve_auth_mode() infers the legacy behavior when no
    # explicit auth_mode is set, so pre-existing rows are unaffected.
    from modules.email_providers.auth_modes import (
        AUTH_MODE_IP_RELAY,
        AUTH_MODE_OAUTH_USER,
        AUTH_MODE_SECRETS_REF,
        AUTH_MODE_SERVICE_ACCOUNT,
        resolve_auth_mode,
    )

    mode = resolve_auth_mode(provider_record)

    if mode in (AUTH_MODE_SECRETS_REF, AUTH_MODE_IP_RELAY):
        # Non-token path: hydrate ``secrets_ref`` (outbound SMTP creds) if
        # present; ip_relay carries no credentials at all. Pass-through if not.
        return hydrate_secrets_ref(db, ecosystem_id, config, field_prefix="smtp")

    if mode == AUTH_MODE_SERVICE_ACCOUNT:
        return _build_service_account_runtime_config(db, ecosystem_id, provider_record, config)

    if mode == AUTH_MODE_OAUTH_USER:
        if provider_record.oauth_status != "authenticated":
            raise ValueError(
                f"Email provider {provider_record.id} ({provider_record.provider_name}) is not authenticated"
            )

        credential_service = UnifiedCredentialService(db, ecosystem_id)
        credential_key = f"{provider_record.provider_name}:provider_{provider_record.id}"
        tokens = credential_service.get_oauth_tokens(credential_key)
        if not tokens or not tokens.access_token:
            raise ValueError(
                f"OAuth tokens missing for email provider {provider_record.id} ({provider_record.provider_name})"
            )

        config["access_token"] = tokens.access_token
        config["refresh_token"] = tokens.refresh_token
        config["token_expiry"] = tokens.expires_at

        if provider_record.connected_account and provider_record.connected_account.account_email:
            config.setdefault("account_email", provider_record.connected_account.account_email)
            config.setdefault("from_address", provider_record.connected_account.account_email)

        return config

    raise ValueError(
        f"Unknown email auth_mode {mode!r} for provider {provider_record.id} "
        f"({provider_record.provider_name})"
    )


def _build_service_account_runtime_config(
    db: Session,
    ecosystem_id: int,
    provider_record: EmailProvider,
    config: Dict[str, Any],
) -> Dict[str, Any]:
    """Resolve a service-account-delegation provider into a runtime config.

    Mints a KEYLESS impersonated access token for the provider's target
    mailbox (``subject``): the ambient runtime identity signs a domain-wide-
    delegation assertion as ``delegated_service_account``, which is exchanged
    for an access token injected as ``access_token`` so the unchanged
    google_mail provider operates on that mailbox via ``/users/me/...``.

    No downloadable key / secrets_ref is involved — org policy disables SA key
    creation. The same delegated SA can back many mailboxes; one EmailProvider
    row represents one mailbox (its ``subject``).
    """
    from modules.email_providers.auth_modes import (
        DEFAULT_GMAIL_SA_SCOPES,
        mint_service_account_token,
    )

    subject = (
        config.get("subject")
        or config.get("from_address")
        or config.get("account_email")
    )
    if not subject and provider_record.connected_account and provider_record.connected_account.account_email:
        subject = provider_record.connected_account.account_email
    if not subject:
        raise ValueError(
            f"service_account email provider {provider_record.id} requires a "
            f"'subject' (the mailbox to impersonate) in provider_config — set "
            f"subject/from_address/account_email."
        )

    delegated = config.get("delegated_service_account") or config.get("delegated_sa_email")
    if not delegated:
        raise ValueError(
            f"service_account email provider {provider_record.id} requires "
            f"'delegated_service_account' (the SA email to impersonate via "
            f"domain-wide delegation) in provider_config."
        )

    scopes = config.get("scopes") or list(DEFAULT_GMAIL_SA_SCOPES)
    token = mint_service_account_token(
        provider_id=int(provider_record.id),
        provider_name=provider_record.provider_name,
        delegated_sa_email=delegated,
        subject=subject,
        scopes=scopes,
    )

    config["access_token"] = token.access_token
    config["token_expiry"] = token.expires_at.isoformat() if token.expires_at else None
    config.setdefault("account_email", subject)
    config.setdefault("from_address", subject)
    return config


def build_inbound_runtime_config(
    db: Session,
    ecosystem_id: int,
    provider_record: EmailProvider,
) -> Dict[str, Any]:
    """Return ``inbound_config`` enriched with the resolved IMAP credentials.

    The IMAP polling loop calls this before passing the config to
    ``provider.poll_inbound_emails``. It hydrates any ``secrets_ref`` pointer
    into ``imap_username`` + ``imap_password`` so the legacy IMAP polling
    code in ``email_providers/smtp.py`` keeps working unchanged.

    Returns an empty dict if the provider has no ``inbound_config``.
    """
    inbound = dict(provider_record.inbound_config or {})
    if not inbound:
        return inbound
    return hydrate_secrets_ref(
        db, ecosystem_id, inbound, field_prefix="imap"
    )


async def get_email_provider_instance_for_record(
    db: Session,
    ecosystem_id: int,
    provider_record: EmailProvider,
):
    """Instantiate and configure a provider from a canonical provider record."""
    runtime_config = build_email_provider_runtime_config(db, ecosystem_id, provider_record)
    provider = EmailProviderFactory.get_provider(provider_record.provider_name, runtime_config)
    await provider.ensure_configured()
    return provider
