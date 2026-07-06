"""
Calendar Provider Factory

Factory for instantiating calendar provider clients with proper
credential resolution following the platform's multi-tenant patterns.

Supports both ecosystem-level and agent-specific OAuth connections.
"""

import logging
from typing import Optional, Dict, Any, List
from sqlalchemy.orm import Session

from modules.calendar_providers.base import BaseCalendarProvider

logger = logging.getLogger(__name__)

# Provider registry - maps provider names to implementation classes
_CALENDAR_PROVIDERS: Dict[str, type] = {}


def register_calendar_provider(name: str, provider_class: type):
    """Register a calendar provider implementation."""
    _CALENDAR_PROVIDERS[name] = provider_class


def get_calendar_client(
    provider_name: str,
    ecosystem_id: int,
    db: Session,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
) -> BaseCalendarProvider:
    """
    Get a calendar client for the specified provider.

    Resolution order:
    1. If agent_id provided, look for agent-specific provider
    2. Fall back to ecosystem-level provider (agent_id=NULL)

    Uses UnifiedCredentialService for OAuth token resolution.

    Args:
        provider_name: Provider identifier (e.g., 'google_calendar')
        ecosystem_id: Ecosystem to get credentials for
        db: Database session
        agent_id: Optional agent ID for agent-specific credentials
        user_id: Optional user ID (deprecated, use agent_id)

    Returns:
        Configured calendar provider client

    Raises:
        ValueError: If provider not found or not configured
    """
    from modules.models import CalendarProvider as CalendarProviderModel
    from modules.services.credential_service import UnifiedCredentialService

    provider_config = None

    # Try agent-specific provider first
    if agent_id:
        provider_config = db.query(CalendarProviderModel).filter(
            CalendarProviderModel.ecosystem_id == ecosystem_id,
            CalendarProviderModel.provider_name == provider_name,
            CalendarProviderModel.agent_id == agent_id,
            CalendarProviderModel.is_active == True,
        ).first()

    # Fall back to ecosystem-level provider
    if not provider_config:
        provider_config = db.query(CalendarProviderModel).filter(
            CalendarProviderModel.ecosystem_id == ecosystem_id,
            CalendarProviderModel.provider_name == provider_name,
            CalendarProviderModel.agent_id == None,  # Ecosystem-level
            CalendarProviderModel.is_active == True,
        ).first()

    if not provider_config:
        raise ValueError(
            f"Calendar provider '{provider_name}' not configured for ecosystem {ecosystem_id}"
            + (f" or agent {agent_id}" if agent_id else "")
        )

    if provider_config.oauth_status != "authenticated":
        raise ValueError(
            f"Calendar provider '{provider_name}' requires OAuth authentication. "
            f"Current status: {provider_config.oauth_status}"
        )

    # Get OAuth tokens using the provider's credential key prefix
    credential_service = UnifiedCredentialService(db, ecosystem_id)
    credential_key = provider_config.credential_key_prefix.replace("oauth:", "", 1)
    oauth_tokens = credential_service.get_oauth_tokens(credential_key)

    if not oauth_tokens or not oauth_tokens.access_token:
        raise ValueError(
            f"No OAuth tokens found for calendar provider '{provider_name}'"
            + (f" (agent {agent_id})" if provider_config.agent_id else "")
        )

    # Get provider class
    if provider_name not in _CALENDAR_PROVIDERS:
        _register_default_providers()

    if provider_name not in _CALENDAR_PROVIDERS:
        raise ValueError(f"Unknown calendar provider: {provider_name}")

    provider_class = _CALENDAR_PROVIDERS[provider_name]

    # Instantiate with tokens and config
    return provider_class(
        access_token=oauth_tokens.access_token,
        refresh_token=oauth_tokens.refresh_token,
        token_expiry=oauth_tokens.expires_at,
        **provider_config.provider_config,
    )


def get_calendar_client_for_agent(
    agent_id: int,
    ecosystem_id: int,
    db: Session,
    provider_name: Optional[str] = None,
    calendar_id: Optional[str] = None,
) -> Optional[BaseCalendarProvider]:
    """
    Get a calendar client for an agent based on their bindings.

    Resolution:
    1. Find agent's calendar bindings
    2. Use provider_override_id if specified, otherwise calendar_provider_id
    3. Resolve credentials through the appropriate provider

    Args:
        agent_id: Agent ID
        ecosystem_id: Ecosystem ID
        db: Database session
        provider_name: Optional specific provider name
        calendar_id: Optional specific calendar ID

    Returns:
        Calendar client or None if no binding found
    """
    from modules.models import AgentCalendarBinding, CalendarProvider as CalendarProviderModel

    # Build query for agent's bindings
    query = db.query(AgentCalendarBinding).filter(
        AgentCalendarBinding.agent_id == agent_id,
    )

    if calendar_id:
        query = query.filter(AgentCalendarBinding.calendar_id == calendar_id)

    # Get binding (prefer primary)
    binding = query.order_by(AgentCalendarBinding.is_primary.desc()).first()

    if not binding:
        # No binding - try ecosystem default
        return get_default_calendar_client(ecosystem_id, db, agent_id=agent_id)

    # Determine which provider to use
    provider_id = binding.provider_override_id or binding.calendar_provider_id
    provider = db.query(CalendarProviderModel).filter(
        CalendarProviderModel.id == provider_id,
        CalendarProviderModel.is_active == True,
    ).first()

    if not provider:
        logger.warning(f"Agent {agent_id} binding references invalid provider {provider_id}")
        return None

    if provider_name and provider.provider_name != provider_name:
        return None  # Provider name doesn't match

    return get_calendar_client(
        provider_name=provider.provider_name,
        ecosystem_id=ecosystem_id,
        db=db,
        agent_id=provider.agent_id,  # Use provider's agent_id if agent-specific
    )


def get_default_calendar_client(
    ecosystem_id: int,
    db: Session,
    agent_id: Optional[int] = None,
) -> Optional[BaseCalendarProvider]:
    """
    Get the default calendar client for an ecosystem or agent.

    Args:
        ecosystem_id: Ecosystem ID
        db: Database session
        agent_id: Optional agent ID to check for agent-specific providers

    Returns:
        Default calendar provider or None if not configured
    """
    from modules.models import CalendarProvider as CalendarProviderModel

    default_provider = None

    # Try agent-specific default first
    if agent_id:
        default_provider = db.query(CalendarProviderModel).filter(
            CalendarProviderModel.ecosystem_id == ecosystem_id,
            CalendarProviderModel.agent_id == agent_id,
            CalendarProviderModel.is_default == True,
            CalendarProviderModel.is_active == True,
            CalendarProviderModel.oauth_status == "authenticated",
        ).first()

    # Fall back to ecosystem-level default
    if not default_provider:
        default_provider = db.query(CalendarProviderModel).filter(
            CalendarProviderModel.ecosystem_id == ecosystem_id,
            CalendarProviderModel.agent_id == None,
            CalendarProviderModel.is_default == True,
            CalendarProviderModel.is_active == True,
            CalendarProviderModel.oauth_status == "authenticated",
        ).first()

    if not default_provider:
        # Fall back to first authenticated provider
        if agent_id:
            default_provider = db.query(CalendarProviderModel).filter(
                CalendarProviderModel.ecosystem_id == ecosystem_id,
                CalendarProviderModel.agent_id == agent_id,
                CalendarProviderModel.is_active == True,
                CalendarProviderModel.oauth_status == "authenticated",
            ).first()

        if not default_provider:
            default_provider = db.query(CalendarProviderModel).filter(
                CalendarProviderModel.ecosystem_id == ecosystem_id,
                CalendarProviderModel.agent_id == None,
                CalendarProviderModel.is_active == True,
                CalendarProviderModel.oauth_status == "authenticated",
            ).first()

    if not default_provider:
        return None

    return get_calendar_client(
        provider_name=default_provider.provider_name,
        ecosystem_id=ecosystem_id,
        db=db,
        agent_id=default_provider.agent_id,
    )


def get_agent_calendar_bindings(
    agent_id: int,
    db: Session,
) -> List[Dict[str, Any]]:
    """
    Get all calendar bindings for an agent with resolved provider info.

    Args:
        agent_id: Agent ID
        db: Database session

    Returns:
        List of binding info dicts
    """
    from modules.models import AgentCalendarBinding, CalendarProvider as CalendarProviderModel

    bindings = db.query(AgentCalendarBinding).filter(
        AgentCalendarBinding.agent_id == agent_id,
    ).all()

    result = []
    for binding in bindings:
        # Get the effective provider
        provider_id = binding.provider_override_id or binding.calendar_provider_id
        provider = db.query(CalendarProviderModel).filter(
            CalendarProviderModel.id == provider_id
        ).first()

        result.append({
            "id": binding.id,
            "calendar_id": binding.calendar_id,
            "calendar_name": binding.calendar_name,
            "provider_name": provider.provider_name if provider else None,
            "is_agent_specific": provider.is_agent_specific if provider else False,
            "is_primary": binding.is_primary,
            "permissions": {
                "can_read": binding.can_read,
                "can_write": binding.can_write,
                "can_delete": binding.can_delete,
                "can_manage_attendees": binding.can_manage_attendees,
            },
            "binding_config": binding.binding_config,
            "oauth_status": provider.oauth_status if provider else "unknown",
        })

    return result


def list_available_providers() -> Dict[str, Dict[str, Any]]:
    """
    List all registered calendar providers with their capabilities.

    Returns:
        Dict mapping provider name to provider info
    """
    _register_default_providers()

    result = {}
    for name, provider_class in _CALENDAR_PROVIDERS.items():
        try:
            result[name] = {
                "name": name,
                "display_name": getattr(provider_class, "DISPLAY_NAME", name),
                "description": getattr(provider_class, "DESCRIPTION", ""),
                "oauth_required": True,
                "capabilities": getattr(provider_class, "CAPABILITIES", {}),
            }
        except Exception as e:
            logger.warning(f"Failed to get info for provider {name}: {e}")
            result[name] = {"name": name, "error": str(e)}

    return result


def _register_default_providers():
    """Register built-in calendar providers."""
    if _CALENDAR_PROVIDERS:
        return  # Already registered

    try:
        from modules.calendar_providers.google import GoogleCalendarProvider
        register_calendar_provider("google_calendar", GoogleCalendarProvider)
    except ImportError as e:
        logger.debug(f"Google Calendar provider not available: {e}")

    try:
        from modules.calendar_providers.outlook import OutlookCalendarProvider
        register_calendar_provider("microsoft_outlook", OutlookCalendarProvider)
    except ImportError as e:
        logger.debug(f"Outlook Calendar provider not available: {e}")

    try:
        from modules.calendar_providers.caldav import CalDAVCalendarProvider
        register_calendar_provider("caldav", CalDAVCalendarProvider)
    except ImportError as e:
        logger.debug(f"CalDAV provider not available: {e}")
