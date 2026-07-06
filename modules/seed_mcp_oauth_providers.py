"""
MCP OAuth Provider Seeder

Seeds MCP OAuth provider configurations from imports/system/mcp_oauth_providers.yaml.
These providers define external OAuth services that MCP servers can use for authentication.
"""

import logging
import os
import yaml
from pathlib import Path
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session

from modules.models import MCPOAuthProvider

logger = logging.getLogger(__name__)


def _resolve_env_variable(value: str) -> str:
    """
    Resolve environment variable placeholders in YAML values.

    Examples:
        "${GOOGLE_OAUTH_CLIENT_ID}" -> os.getenv("GOOGLE_OAUTH_CLIENT_ID", "")
        "static_value" -> "static_value"
    """
    if not isinstance(value, str):
        return value

    if value.startswith("${") and value.endswith("}"):
        env_var = value[2:-1]
        resolved = os.getenv(env_var, "")
        if not resolved:
            logger.debug(f"Environment variable {env_var} not set, using empty string")
        return resolved

    return value


def seed_mcp_oauth_providers(db: Session) -> Dict[str, Any]:
    """
    Seed MCP OAuth providers from YAML configuration.

    Reads from imports/system/mcp_oauth_providers.yaml and creates/updates
    MCPOAuthProvider records for each defined provider.

    Note: Client credentials (client_id, client_secret) are NOT stored here.
    They are stored separately in EcosystemSecret using the key names
    defined in client_id_secret_key and client_secret_secret_key fields.

    Args:
        db: Database session

    Returns:
        Dict with seeding results
    """
    logger.info("=== SEEDING MCP OAUTH PROVIDERS ===")

    results = {
        "providers_created": 0,
        "providers_updated": 0,
        "providers_skipped": 0,
        "errors": []
    }

    try:
        # Get path to mcp_oauth_providers.yaml (format-aware)
        from modules.import_path_resolver import get_system_file
        providers_path = get_system_file("mcp_oauth_providers.yaml")

        if not providers_path.exists():
            logger.warning(f"MCP OAuth providers config not found at {providers_path}")
            return results

        # Load provider configuration
        with open(providers_path, 'r') as f:
            config = yaml.safe_load(f)

        if "mcp_oauth_providers" not in config:
            logger.warning("No mcp_oauth_providers section found in mcp_oauth_providers.yaml")
            return results

        providers = config["mcp_oauth_providers"]
        if not providers:
            logger.info("No MCP OAuth providers defined in configuration")
            return results

        # Process each provider
        for provider_data in providers:
            try:
                provider_name = provider_data.get("name")
                if not provider_name:
                    logger.warning("Skipping provider with no name")
                    results["providers_skipped"] += 1
                    continue

                # Check if provider already exists
                existing = db.query(MCPOAuthProvider).filter(
                    MCPOAuthProvider.name == provider_name
                ).first()

                # Extract provider fields
                display_name = provider_data.get("display_name", provider_name.title())
                description = provider_data.get("description")
                icon_url = provider_data.get("icon_url")
                authorization_url = provider_data.get("authorization_url")
                token_url = provider_data.get("token_url")
                revoke_url = provider_data.get("revoke_url")
                userinfo_url = provider_data.get("userinfo_url")
                default_scopes = provider_data.get("default_scopes", [])
                extra_auth_params = provider_data.get("extra_auth_params", {})
                supports_pkce = provider_data.get("supports_pkce", True)
                refresh_token_supported = provider_data.get("supports_refresh", True)  # YAML uses supports_refresh
                client_id_secret_key = provider_data.get("client_id_secret_key")
                client_secret_secret_key = provider_data.get("client_secret_secret_key")
                is_active = provider_data.get("is_active", True)
                documentation_url = provider_data.get("documentation_url")

                # Validate required fields
                if not authorization_url or not token_url:
                    logger.warning(
                        f"Skipping provider {provider_name} - missing authorization_url or token_url"
                    )
                    results["providers_skipped"] += 1
                    continue

                if not client_id_secret_key or not client_secret_secret_key:
                    logger.warning(
                        f"Skipping provider {provider_name} - missing client credential key names"
                    )
                    results["providers_skipped"] += 1
                    continue

                if existing:
                    # Update existing provider
                    existing.display_name = display_name
                    existing.description = description
                    existing.icon_url = icon_url
                    existing.authorization_url = authorization_url
                    existing.token_url = token_url
                    existing.revoke_url = revoke_url
                    existing.userinfo_url = userinfo_url
                    existing.default_scopes = default_scopes
                    existing.extra_auth_params = extra_auth_params
                    existing.supports_pkce = supports_pkce
                    existing.refresh_token_supported = refresh_token_supported
                    existing.client_id_secret_key = client_id_secret_key
                    existing.client_secret_secret_key = client_secret_secret_key
                    existing.is_active = is_active

                    results["providers_updated"] += 1
                    logger.info(
                        f"  OK: Updated MCP OAuth provider: {provider_name} "
                        f"({'active' if is_active else 'inactive'})"
                    )
                else:
                    # Create new provider
                    provider = MCPOAuthProvider(
                        name=provider_name,
                        display_name=display_name,
                        description=description,
                        icon_url=icon_url,
                        authorization_url=authorization_url,
                        token_url=token_url,
                        revoke_url=revoke_url,
                        userinfo_url=userinfo_url,
                        default_scopes=default_scopes,
                        extra_auth_params=extra_auth_params,
                        supports_pkce=supports_pkce,
                        refresh_token_supported=refresh_token_supported,
                        client_id_secret_key=client_id_secret_key,
                        client_secret_secret_key=client_secret_secret_key,
                        is_active=is_active
                    )

                    db.add(provider)
                    results["providers_created"] += 1
                    logger.info(
                        f"  OK: Created MCP OAuth provider: {provider_name} "
                        f"({'active' if is_active else 'inactive'})"
                    )

            except Exception as provider_error:
                provider_name = provider_data.get("name", "unknown")
                logger.error(
                    f"Failed to seed MCP OAuth provider {provider_name}: {provider_error}",
                    exc_info=True
                )
                results["errors"].append(f"{provider_name}: {str(provider_error)}")
                continue

        db.commit()

        logger.info(
            f"SUCCESS: MCP OAuth provider seeding complete - "
            f"{results['providers_created']} created, "
            f"{results['providers_updated']} updated, "
            f"{results['providers_skipped']} skipped"
        )

        if results["errors"]:
            logger.warning(f"MCP OAuth provider seeding had {len(results['errors'])} errors")

        return results

    except Exception as e:
        logger.error(f"Error seeding MCP OAuth providers: {e}", exc_info=True)
        db.rollback()
        results["errors"].append(str(e))
        return results


def get_mcp_oauth_provider_by_name(db: Session, name: str) -> Optional[MCPOAuthProvider]:
    """
    Get an MCP OAuth provider by name.

    Args:
        db: Database session
        name: Provider name (e.g., 'github', 'google')

    Returns:
        MCPOAuthProvider or None if not found
    """
    return db.query(MCPOAuthProvider).filter(
        MCPOAuthProvider.name == name,
        MCPOAuthProvider.is_active == True
    ).first()


def list_active_mcp_oauth_providers(db: Session) -> List[MCPOAuthProvider]:
    """
    List all active MCP OAuth providers.

    Args:
        db: Database session

    Returns:
        List of active MCPOAuthProvider records
    """
    return db.query(MCPOAuthProvider).filter(
        MCPOAuthProvider.is_active == True
    ).order_by(MCPOAuthProvider.display_name).all()
