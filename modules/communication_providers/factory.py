"""
Communication Provider Factory

Creates configured communication provider instances with proper
credential resolution (ecosystem-level or agent-specific).
"""

from __future__ import annotations

import logging
from typing import Optional, Dict, Any
from sqlalchemy.orm import Session

from modules.communication_providers.base import BaseCommunicationProvider

logger = logging.getLogger(__name__)

_COMMUNICATION_PROVIDERS: Dict[str, type] = {}


def register_communication_provider(name: str, provider_class: type) -> None:
    """Register a communication provider implementation."""
    _COMMUNICATION_PROVIDERS[name] = provider_class


def _register_default_providers() -> None:
    try:
        from modules.communication_providers.slack import SlackCommunicationProvider
        register_communication_provider("slack", SlackCommunicationProvider)
    except Exception as e:
        logger.info("Slack communication provider not available: %s", e)

    try:
        from modules.communication_providers.node import NodeCommunicationProvider
        register_communication_provider("node", NodeCommunicationProvider)
    except Exception as e:
        logger.info("Node communication provider not available: %s", e)

    try:
        from modules.communication_providers.discord import DiscordCommunicationProvider
        register_communication_provider("discord", DiscordCommunicationProvider)
    except Exception as e:
        logger.info("Discord communication provider not available: %s", e)


def _resolve_provider_config(
    provider_name: str,
    ecosystem_id: int,
    db: Session,
    agent_id: Optional[int] = None,
    provider_id: Optional[int] = None,
):
    from modules.models import CommunicationProvider as CommunicationProviderModel

    if provider_id is not None:
        provider_config = db.query(CommunicationProviderModel).filter(
            CommunicationProviderModel.id == provider_id,
            CommunicationProviderModel.ecosystem_id == ecosystem_id,
            CommunicationProviderModel.is_active == True,
        ).first()
        if provider_config:
            return provider_config

    if agent_id:
        provider_config = db.query(CommunicationProviderModel).filter(
            CommunicationProviderModel.ecosystem_id == ecosystem_id,
            CommunicationProviderModel.provider_name == provider_name,
            CommunicationProviderModel.agent_id == agent_id,
            CommunicationProviderModel.is_active == True,
        ).first()
        if provider_config:
            return provider_config

    provider_config = db.query(CommunicationProviderModel).filter(
        CommunicationProviderModel.ecosystem_id == ecosystem_id,
        CommunicationProviderModel.provider_name == provider_name,
        CommunicationProviderModel.agent_id == None,  # noqa: E711
        CommunicationProviderModel.is_active == True,
    ).order_by(CommunicationProviderModel.is_default.desc(), CommunicationProviderModel.created_at.desc()).first()
    return provider_config


def get_communication_client(
    provider_name: str,
    ecosystem_id: int,
    db: Session,
    agent_id: Optional[int] = None,
    provider_id: Optional[int] = None,
) -> BaseCommunicationProvider:
    """
    Get a configured communication provider client.

    Resolution order:
    1. provider_id (if provided)
    2. agent-specific provider (agent_id)
    3. ecosystem-level default provider
    """
    from modules.services.credential_service import UnifiedCredentialService

    provider_config = _resolve_provider_config(
        provider_name=provider_name,
        ecosystem_id=ecosystem_id,
        db=db,
        agent_id=agent_id,
        provider_id=provider_id,
    )
    if not provider_config:
        raise ValueError(
            f"Communication provider '{provider_name}' not configured for ecosystem {ecosystem_id}"
        )

    if provider_config.oauth_status not in ("connected", "authenticated", "not_required"):
        raise ValueError(
            f"Communication provider '{provider_name}' requires OAuth authentication. "
            f"Current status: {provider_config.oauth_status}"
        )

    if provider_name not in _COMMUNICATION_PROVIDERS:
        _register_default_providers()

    if provider_name not in _COMMUNICATION_PROVIDERS:
        raise ValueError(f"Unknown communication provider: {provider_name}")

    provider_class = _COMMUNICATION_PROVIDERS[provider_name]

    # Resolve OAuth tokens using provider credential key prefix (if set)
    access_token = None
    refresh_token = None
    token_expiry = None
    if provider_config.credential_key_prefix:
        try:
            credential_service = UnifiedCredentialService(db, ecosystem_id)
            credential_key = provider_config.credential_key_prefix.replace("oauth:", "", 1)
            oauth_tokens = credential_service.get_oauth_tokens(credential_key)
            if oauth_tokens and oauth_tokens.access_token:
                access_token = oauth_tokens.access_token
                refresh_token = oauth_tokens.refresh_token
                token_expiry = oauth_tokens.expires_at
        except Exception as e:
            logger.warning("Failed to resolve OAuth tokens for %s: %s", provider_name, e)

    provider_kwargs: Dict[str, Any] = {}
    if access_token:
        provider_kwargs["access_token"] = access_token
    if refresh_token:
        provider_kwargs["refresh_token"] = refresh_token
    if token_expiry:
        provider_kwargs["token_expiry"] = token_expiry

    provider_kwargs.update(provider_config.provider_config or {})
    return provider_class(**provider_kwargs)


def list_available_providers() -> Dict[str, Dict[str, Any]]:
    """List registered communication providers with readiness metadata."""
    _register_default_providers()

    result: Dict[str, Dict[str, Any]] = {}
    for name, provider_class in _COMMUNICATION_PROVIDERS.items():
        result[name] = {
            "name": name,
            "display_name": getattr(provider_class, "DISPLAY_NAME", name.replace("_", " ").title()),
            "description": getattr(provider_class, "DESCRIPTION", ""),
            "oauth_required": name == "slack",
            "capabilities": {
                "supports_threads": getattr(provider_class, "supports_threads", False),
                "supports_reactions": getattr(provider_class, "supports_reactions", False),
                "supports_files": getattr(provider_class, "supports_files", False),
                "supports_mentions": getattr(provider_class, "supports_mentions", False),
                "supports_dms": getattr(provider_class, "supports_dms", False),
                "supports_typing_indicators": getattr(provider_class, "supports_typing_indicators", False),
                "max_message_length": getattr(provider_class, "max_message_length", None),
            },
        }

    return result

