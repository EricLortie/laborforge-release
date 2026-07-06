"""
Project Provider Factory

Factory for instantiating project management provider clients with proper
credential resolution following the platform's multi-tenant patterns.

Supports both ecosystem-level and agent-specific OAuth connections.
"""

import logging
from typing import Optional, Dict, Any, List
from sqlalchemy.orm import Session

from modules.project_providers.base import BaseProjectProvider

logger = logging.getLogger(__name__)

# Provider registry - maps provider names to implementation classes
_PROJECT_PROVIDERS: Dict[str, type] = {}


def register_project_provider(name: str, provider_class: type):
    """Register a project provider implementation."""
    _PROJECT_PROVIDERS[name] = provider_class


def get_project_client(
    provider_name: str,
    ecosystem_id: int,
    db: Session,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
) -> BaseProjectProvider:
    """
    Get a project management client for the specified provider.

    Resolution order:
    1. If agent_id provided, look for agent-specific provider
    2. Fall back to ecosystem-level provider (agent_id=NULL)

    Uses UnifiedCredentialService for OAuth token resolution.

    Args:
        provider_name: Provider identifier (e.g., 'linear', 'jira')
        ecosystem_id: Ecosystem to get credentials for
        db: Database session
        agent_id: Optional agent ID for agent-specific credentials
        user_id: Optional user ID (deprecated, use agent_id)

    Returns:
        Configured project provider client

    Raises:
        ValueError: If provider not found or not configured
    """
    from modules.models import ProjectProvider as ProjectProviderModel
    from modules.services.credential_service import UnifiedCredentialService

    provider_config = None

    # Try agent-specific provider first
    if agent_id:
        provider_config = db.query(ProjectProviderModel).filter(
            ProjectProviderModel.ecosystem_id == ecosystem_id,
            ProjectProviderModel.provider_name == provider_name,
            ProjectProviderModel.agent_id == agent_id,
            ProjectProviderModel.is_active == True,
        ).first()

    # Fall back to ecosystem-level provider
    if not provider_config:
        provider_config = db.query(ProjectProviderModel).filter(
            ProjectProviderModel.ecosystem_id == ecosystem_id,
            ProjectProviderModel.provider_name == provider_name,
            ProjectProviderModel.agent_id == None,  # Ecosystem-level
            ProjectProviderModel.is_active == True,
        ).first()

    if not provider_config:
        raise ValueError(
            f"Project provider '{provider_name}' not configured for ecosystem {ecosystem_id}"
            + (f" or agent {agent_id}" if agent_id else "")
        )

    # Handle internal provider specially - no OAuth required
    if provider_name == "internal":
        return get_internal_project_client(
            ecosystem_id=ecosystem_id,
            db=db,
            user_id=user_id,
            agent_id=agent_id,
        )

    # For OAuth providers, verify authentication
    if provider_config.oauth_status != "authenticated":
        raise ValueError(
            f"Project provider '{provider_name}' requires OAuth authentication. "
            f"Current status: {provider_config.oauth_status}"
        )

    # Get OAuth tokens using the provider's credential key prefix
    credential_service = UnifiedCredentialService(db, ecosystem_id)
    credential_key = provider_config.credential_key_prefix.replace("oauth:", "", 1)
    oauth_tokens = credential_service.get_oauth_tokens(credential_key)

    if not oauth_tokens or not oauth_tokens.access_token:
        raise ValueError(
            f"No OAuth tokens found for project provider '{provider_name}'"
            + (f" (agent {agent_id})" if provider_config.agent_id else "")
        )

    # Get provider class
    if provider_name not in _PROJECT_PROVIDERS:
        _register_default_providers()

    if provider_name not in _PROJECT_PROVIDERS:
        raise ValueError(f"Unknown project provider: {provider_name}")

    provider_class = _PROJECT_PROVIDERS[provider_name]

    # Instantiate with tokens and config
    return provider_class(
        access_token=oauth_tokens.access_token,
        refresh_token=oauth_tokens.refresh_token,
        token_expiry=oauth_tokens.expires_at,
        **provider_config.provider_config,
    )


def get_project_client_for_agent(
    agent_id: int,
    ecosystem_id: int,
    db: Session,
    provider_name: Optional[str] = None,
    project_id: Optional[str] = None,
) -> Optional[BaseProjectProvider]:
    """
    Get a project client for an agent based on their bindings.

    Resolution:
    1. Find agent's project bindings
    2. Use provider_override_id if specified, otherwise project_provider_id
    3. Resolve credentials through the appropriate provider

    Args:
        agent_id: Agent ID
        ecosystem_id: Ecosystem ID
        db: Database session
        provider_name: Optional specific provider name
        project_id: Optional specific project ID

    Returns:
        Project client or None if no binding found
    """
    from modules.models import AgentProjectBinding, ProjectProvider as ProjectProviderModel

    # Build query for agent's bindings
    query = db.query(AgentProjectBinding).filter(
        AgentProjectBinding.agent_id == agent_id,
    )

    if project_id:
        query = query.filter(AgentProjectBinding.project_id == project_id)

    # Get binding (prefer primary)
    binding = query.order_by(AgentProjectBinding.is_primary.desc()).first()

    if not binding:
        # No binding - try ecosystem default
        return get_default_project_client(ecosystem_id, db, agent_id=agent_id)

    # Determine which provider to use
    provider_id = binding.provider_override_id or binding.project_provider_id
    provider = db.query(ProjectProviderModel).filter(
        ProjectProviderModel.id == provider_id,
        ProjectProviderModel.is_active == True,
    ).first()

    if not provider:
        logger.warning(f"Agent {agent_id} binding references invalid provider {provider_id}")
        return None

    if provider_name and provider.provider_name != provider_name:
        return None  # Provider name doesn't match

    return get_project_client(
        provider_name=provider.provider_name,
        ecosystem_id=ecosystem_id,
        db=db,
        agent_id=provider.agent_id,  # Use provider's agent_id if agent-specific
    )


def get_default_project_client(
    ecosystem_id: int,
    db: Session,
    agent_id: Optional[int] = None,
) -> Optional[BaseProjectProvider]:
    """
    Get the default project client for an ecosystem or agent.

    Args:
        ecosystem_id: Ecosystem ID
        db: Database session
        agent_id: Optional agent ID to check for agent-specific providers

    Returns:
        Default project provider or None if not configured
    """
    from modules.models import ProjectProvider as ProjectProviderModel
    from sqlalchemy import or_

    default_provider = None

    # Valid oauth statuses: authenticated (for OAuth) or not_required (for internal)
    valid_statuses = ["authenticated", "not_required"]

    # Try agent-specific default first
    if agent_id:
        default_provider = db.query(ProjectProviderModel).filter(
            ProjectProviderModel.ecosystem_id == ecosystem_id,
            ProjectProviderModel.agent_id == agent_id,
            ProjectProviderModel.is_default == True,
            ProjectProviderModel.is_active == True,
            ProjectProviderModel.oauth_status.in_(valid_statuses),
        ).first()

    # Fall back to ecosystem-level default
    if not default_provider:
        default_provider = db.query(ProjectProviderModel).filter(
            ProjectProviderModel.ecosystem_id == ecosystem_id,
            ProjectProviderModel.agent_id == None,
            ProjectProviderModel.is_default == True,
            ProjectProviderModel.is_active == True,
            ProjectProviderModel.oauth_status.in_(valid_statuses),
        ).first()

    if not default_provider:
        # Fall back to first active provider (prefer internal, then authenticated OAuth)
        if agent_id:
            default_provider = db.query(ProjectProviderModel).filter(
                ProjectProviderModel.ecosystem_id == ecosystem_id,
                ProjectProviderModel.agent_id == agent_id,
                ProjectProviderModel.is_active == True,
                ProjectProviderModel.oauth_status.in_(valid_statuses),
            ).order_by(
                # Prefer internal (not_required) over OAuth (authenticated)
                (ProjectProviderModel.oauth_status == "not_required").desc()
            ).first()

        if not default_provider:
            default_provider = db.query(ProjectProviderModel).filter(
                ProjectProviderModel.ecosystem_id == ecosystem_id,
                ProjectProviderModel.agent_id == None,
                ProjectProviderModel.is_active == True,
                ProjectProviderModel.oauth_status.in_(valid_statuses),
            ).order_by(
                # Prefer internal (not_required) over OAuth (authenticated)
                (ProjectProviderModel.oauth_status == "not_required").desc()
            ).first()

    if not default_provider:
        return None

    # For internal provider, use get_internal_project_client directly
    if default_provider.provider_name == "internal":
        return get_internal_project_client(
            ecosystem_id=ecosystem_id,
            db=db,
            agent_id=agent_id,
        )

    return get_project_client(
        provider_name=default_provider.provider_name,
        ecosystem_id=ecosystem_id,
        db=db,
        agent_id=default_provider.agent_id,
    )


def get_agent_project_bindings(
    agent_id: int,
    db: Session,
) -> List[Dict[str, Any]]:
    """
    Get all project bindings for an agent with resolved provider info.

    Args:
        agent_id: Agent ID
        db: Database session

    Returns:
        List of binding info dicts
    """
    from modules.models import AgentProjectBinding, ProjectProvider as ProjectProviderModel

    bindings = db.query(AgentProjectBinding).filter(
        AgentProjectBinding.agent_id == agent_id,
    ).all()

    result = []
    for binding in bindings:
        # Get the effective provider
        provider_id = binding.provider_override_id or binding.project_provider_id
        provider = db.query(ProjectProviderModel).filter(
            ProjectProviderModel.id == provider_id
        ).first()

        result.append({
            "id": binding.id,
            "project_id": binding.project_id,
            "project_name": binding.project_name,
            "project_key": binding.project_key,
            "provider_name": provider.provider_name if provider else None,
            "is_agent_specific": provider.is_agent_specific if provider else False,
            "is_primary": binding.is_primary,
            "permissions": {
                "can_read": binding.can_read,
                "can_create": binding.can_create,
                "can_update": binding.can_update,
                "can_delete": binding.can_delete,
                "can_assign": binding.can_assign,
                "can_transition": binding.can_transition,
                "can_comment": binding.can_comment,
            },
            "binding_config": binding.binding_config,
            "oauth_status": provider.oauth_status if provider else "unknown",
        })

    return result


def list_available_providers() -> Dict[str, Dict[str, Any]]:
    """
    List all registered project providers with their capabilities.

    Returns:
        Dict mapping provider name to provider info
    """
    _register_default_providers()

    result = {}
    for name, provider_class in _PROJECT_PROVIDERS.items():
        try:
            result[name] = {
                "name": name,
                "display_name": getattr(provider_class, "DISPLAY_NAME", name),
                "description": getattr(provider_class, "DESCRIPTION", ""),
                "oauth_required": name != "internal",
                "capabilities": getattr(provider_class, "CAPABILITIES", {}),
            }
        except Exception as e:
            logger.warning(f"Failed to get info for provider {name}: {e}")
            result[name] = {"name": name, "error": str(e)}

    return result


def _register_default_providers():
    """Register built-in project providers."""
    if _PROJECT_PROVIDERS:
        return  # Already registered

    try:
        from modules.project_providers.linear import LinearProvider
        register_project_provider("linear", LinearProvider)
    except ImportError as e:
        logger.debug(f"Linear provider not available: {e}")

    try:
        from modules.project_providers.jira import JiraProvider
        register_project_provider("jira", JiraProvider)
    except ImportError as e:
        logger.debug(f"Jira provider not available: {e}")

    try:
        from modules.project_providers.github import GitHubIssuesProvider
        register_project_provider("github_issues", GitHubIssuesProvider)
    except ImportError as e:
        logger.debug(f"GitHub Issues provider not available: {e}")

    try:
        from modules.project_providers.internal import InternalProjectProvider
        register_project_provider("internal", InternalProjectProvider)
    except ImportError as e:
        logger.debug(f"Internal project provider not available: {e}")


def get_internal_project_client(
    ecosystem_id: int,
    db: Session,
    user_id: Optional[int] = None,
    agent_id: Optional[int] = None,
) -> "InternalProjectProvider":
    """
    Get an internal project client for an ecosystem.

    Unlike OAuth-based providers, internal projects don't require
    credential resolution - they work directly with the database.

    Args:
        ecosystem_id: Ecosystem to scope projects to
        db: Database session
        user_id: Optional user ID for audit trail
        agent_id: Optional agent ID for audit trail

    Returns:
        InternalProjectProvider instance
    """
    from modules.project_providers.internal import InternalProjectProvider
    return InternalProjectProvider(
        db=db,
        ecosystem_id=ecosystem_id,
        user_id=user_id,
        agent_id=agent_id,
    )
