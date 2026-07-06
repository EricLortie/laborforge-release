"""Social-publishing provider factory.

Resolves a per-ecosystem / per-agent ``SocialPublishingAccount``, pulls its
credentials from the encrypted ``UnifiedCredentialService`` store, and returns a
configured ``SocialPublishingProvider``. A near-exact clone of
``modules/communication_providers/factory.py`` so the two subsystems stay
structurally identical.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.social_publishing.base import SocialPublishingProvider

logger = logging.getLogger(__name__)

_SOCIAL_PROVIDERS: Dict[str, type] = {}


def register_social_provider(name: str, provider_class: type) -> None:
    """Register a social-publishing provider implementation."""
    _SOCIAL_PROVIDERS[name] = provider_class


def _register_default_providers() -> None:
    try:
        from modules.social_publishing.mastodon import MastodonProvider

        register_social_provider("mastodon", MastodonProvider)
    except Exception as e:  # pragma: no cover - defensive
        logger.info("Mastodon publishing provider not available: %s", e)
    # twitter / linkedin / bluesky register here as they are implemented — each
    # is a single provider file + one line, gated on the operator's OAuth app.


def _resolve_account(
    provider_name: str,
    ecosystem_id: int,
    db: Session,
    agent_id: Optional[int] = None,
    account_id: Optional[int] = None,
):
    from modules.models import SocialPublishingAccount

    if account_id is not None:
        acct = (
            db.query(SocialPublishingAccount)
            .filter(
                SocialPublishingAccount.id == account_id,
                SocialPublishingAccount.ecosystem_id == ecosystem_id,
                SocialPublishingAccount.is_active == True,  # noqa: E712
            )
            .first()
        )
        if acct:
            return acct

    if agent_id:
        acct = (
            db.query(SocialPublishingAccount)
            .filter(
                SocialPublishingAccount.ecosystem_id == ecosystem_id,
                SocialPublishingAccount.provider_name == provider_name,
                SocialPublishingAccount.agent_id == agent_id,
                SocialPublishingAccount.is_active == True,  # noqa: E712
            )
            .first()
        )
        if acct:
            return acct

    return (
        db.query(SocialPublishingAccount)
        .filter(
            SocialPublishingAccount.ecosystem_id == ecosystem_id,
            SocialPublishingAccount.provider_name == provider_name,
            SocialPublishingAccount.agent_id == None,  # noqa: E711
            SocialPublishingAccount.is_active == True,  # noqa: E712
        )
        .order_by(
            SocialPublishingAccount.is_default.desc(),
            SocialPublishingAccount.created_at.desc(),
        )
        .first()
    )


def get_social_publishing_client(
    provider_name: str,
    ecosystem_id: int,
    db: Session,
    agent_id: Optional[int] = None,
    account_id: Optional[int] = None,
) -> SocialPublishingProvider:
    """Get a configured social-publishing provider client.

    Resolution order: explicit account_id -> agent-specific account ->
    ecosystem-level default account.
    """
    from modules.services.credential_service import UnifiedCredentialService

    account = _resolve_account(
        provider_name=provider_name,
        ecosystem_id=ecosystem_id,
        db=db,
        agent_id=agent_id,
        account_id=account_id,
    )
    if not account:
        raise ValueError(
            f"Social account '{provider_name}' not configured for ecosystem {ecosystem_id}"
        )

    # Accept OAuth-connected accounts (X/LinkedIn/Meta) OR token/app-password
    # accounts that have been verified (Mastodon/Bluesky).
    connected = account.oauth_status in ("connected", "authenticated", "not_required")
    verified = account.verification_status == "verified"
    if not (connected or verified):
        raise ValueError(
            f"Social account '{provider_name}' is not connected "
            f"(oauth_status={account.oauth_status}, verification_status={account.verification_status})"
        )

    if provider_name not in _SOCIAL_PROVIDERS:
        _register_default_providers()
    if provider_name not in _SOCIAL_PROVIDERS:
        raise ValueError(f"Unknown social provider: {provider_name}")

    provider_class = _SOCIAL_PROVIDERS[provider_name]

    access_token = None
    refresh_token = None
    if account.credential_key_prefix:
        try:
            cs = UnifiedCredentialService(db, ecosystem_id)
            credential_key = account.credential_key_prefix.replace("oauth:", "", 1)
            tokens = cs.get_oauth_tokens(credential_key)
            if tokens and tokens.access_token:
                access_token = tokens.access_token
                refresh_token = tokens.refresh_token
        except Exception as e:
            logger.warning("Failed to resolve social tokens for %s: %s", provider_name, e)

    kwargs: Dict[str, Any] = {}
    if access_token:
        kwargs["access_token"] = access_token
    if refresh_token:
        kwargs["refresh_token"] = refresh_token
    kwargs.update(account.provider_config or {})
    return provider_class(**kwargs)


def list_available_social_providers() -> Dict[str, Dict[str, Any]]:
    """List registered social-publishing providers with capability metadata."""
    _register_default_providers()
    out: Dict[str, Dict[str, Any]] = {}
    for name, cls in _SOCIAL_PROVIDERS.items():
        out[name] = {
            "name": name,
            "display_name": getattr(cls, "DISPLAY_NAME", name.title()),
            "description": getattr(cls, "DESCRIPTION", ""),
            "max_content_length": getattr(cls, "max_content_length", None),
            "supports_media": getattr(cls, "supports_media", False),
            "supports_delete": getattr(cls, "supports_delete", False),
            "supports_threads": getattr(cls, "supports_threads", False),
        }
    return out
