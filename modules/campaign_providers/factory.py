"""
Campaign Provider Factory

Factory functions for creating campaign provider instances with proper
credential resolution and registration.
"""

import logging
from typing import Dict, Type, Optional, Any, List

from sqlalchemy.orm import Session

from modules.campaign_providers.base import BaseCampaignProvider

logger = logging.getLogger(__name__)

# Global registry of campaign providers
_CAMPAIGN_PROVIDERS: Dict[str, Type[BaseCampaignProvider]] = {}


def register_campaign_provider(
    name: str, provider_class: Type[BaseCampaignProvider]
) -> None:
    """
    Register a campaign provider class.

    Args:
        name: Provider identifier (e.g., 'internal', 'linear', 'jira')
        provider_class: Provider class that extends BaseCampaignProvider
    """
    _CAMPAIGN_PROVIDERS[name] = provider_class
    logger.debug(f"Registered campaign provider: {name}")


def get_registered_providers() -> Dict[str, Type[BaseCampaignProvider]]:
    """Get all registered campaign providers."""
    return _CAMPAIGN_PROVIDERS.copy()


def get_available_campaign_providers() -> List[Dict[str, Any]]:
    """
    Get metadata about all available campaign providers.

    Returns:
        List of provider info dicts with name, display_name, description, capabilities
    """
    _ensure_providers_registered()

    providers = []
    for name, provider_class in _CAMPAIGN_PROVIDERS.items():
        providers.append({
            "name": name,
            "display_name": provider_class.DISPLAY_NAME,
            "description": provider_class.DESCRIPTION,
            "capabilities": provider_class.CAPABILITIES,
        })

    return providers


def get_campaign_client(
    provider_name: str,
    ecosystem_id: int,
    db: Session,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
) -> BaseCampaignProvider:
    """
    Factory function to get a campaign provider instance.

    Handles credential resolution via UnifiedCredentialService for external
    providers. For internal provider, directly instantiates with DB session.

    Args:
        provider_name: Provider identifier ('internal', 'linear', 'jira', etc.)
        ecosystem_id: Ecosystem ID for multi-tenant isolation
        db: Database session
        agent_id: Optional agent ID for credential scoping
        user_id: Optional user ID for credential scoping

    Returns:
        Configured provider instance

    Raises:
        ValueError: If provider is not registered or credentials not found
    """
    _ensure_providers_registered()

    if provider_name not in _CAMPAIGN_PROVIDERS:
        raise ValueError(
            f"Unknown campaign provider: {provider_name}. "
            f"Available: {list(_CAMPAIGN_PROVIDERS.keys())}"
        )

    provider_class = _CAMPAIGN_PROVIDERS[provider_name]

    # Internal provider doesn't need OAuth credentials
    if provider_name == "internal":
        return provider_class(
            db=db,
            ecosystem_id=ecosystem_id,
            user_id=user_id,
            agent_id=agent_id,
        )

    # External providers need OAuth credentials
    # Use UnifiedCredentialService for credential resolution
    try:
        from modules.services.unified_credential_service import UnifiedCredentialService

        credential_service = UnifiedCredentialService(db, ecosystem_id)
        credentials = credential_service.get_provider_credentials(
            provider_name,
            agent_id=agent_id,
            user_id=user_id,
        )

        if not credentials:
            raise ValueError(
                f"No credentials found for campaign provider '{provider_name}' "
                f"in ecosystem {ecosystem_id}"
            )

        return provider_class(
            access_token=credentials.get("access_token", ""),
            refresh_token=credentials.get("refresh_token", ""),
            db=db,
            ecosystem_id=ecosystem_id,
            user_id=user_id,
            agent_id=agent_id,
            **credentials.get("config", {}),
        )

    except ImportError:
        logger.warning(
            "UnifiedCredentialService not available, falling back to direct instantiation"
        )
        return provider_class(
            db=db,
            ecosystem_id=ecosystem_id,
            user_id=user_id,
            agent_id=agent_id,
        )


def get_internal_campaign_client(
    ecosystem_id: int,
    db: Session,
    user_id: Optional[int] = None,
    agent_id: Optional[int] = None,
) -> "InternalCampaignProvider":
    """
    Convenience function to get the internal PostgreSQL-backed campaign provider.

    This is the most common use case and doesn't require credential resolution.

    Args:
        ecosystem_id: Ecosystem ID for multi-tenant isolation
        db: Database session
        user_id: Optional user ID for audit trails
        agent_id: Optional agent ID for audit trails

    Returns:
        InternalCampaignProvider instance
    """
    _ensure_providers_registered()

    from modules.campaign_providers.internal import InternalCampaignProvider

    return InternalCampaignProvider(
        db=db,
        ecosystem_id=ecosystem_id,
        user_id=user_id,
        agent_id=agent_id,
    )


def _ensure_providers_registered() -> None:
    """Ensure default providers are registered."""
    if "internal" not in _CAMPAIGN_PROVIDERS:
        _register_default_providers()


def _register_default_providers() -> None:
    """Register the default campaign providers."""
    # Internal PostgreSQL-backed provider (always available)
    try:
        from modules.campaign_providers.internal import InternalCampaignProvider
        register_campaign_provider("internal", InternalCampaignProvider)
    except ImportError as e:
        logger.warning(f"Failed to register internal campaign provider: {e}")

    # External providers
    _register_external_providers()


def _register_external_providers() -> None:
    """Register external campaign providers."""
    # Linear
    try:
        from modules.campaign_providers.linear import LinearCampaignProvider
        register_campaign_provider("linear", LinearCampaignProvider)
    except ImportError as e:
        logger.debug(f"Linear campaign provider not available: {e}")

    # Jira
    try:
        from modules.campaign_providers.jira import JiraCampaignProvider
        register_campaign_provider("jira", JiraCampaignProvider)
    except ImportError as e:
        logger.debug(f"Jira campaign provider not available: {e}")

    # GitHub
    try:
        from modules.campaign_providers.github import GitHubCampaignProvider
        register_campaign_provider("github", GitHubCampaignProvider)
    except ImportError as e:
        logger.debug(f"GitHub campaign provider not available: {e}")

    # Asana
    try:
        from modules.campaign_providers.asana import AsanaCampaignProvider
        register_campaign_provider("asana", AsanaCampaignProvider)
    except ImportError as e:
        logger.debug(f"Asana campaign provider not available: {e}")
