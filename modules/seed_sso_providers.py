"""
SSO Provider Seeder

Seeds OAuth provider configurations from imports/system/sso_providers.yaml.
Encrypts client secrets using the credential service pattern.
"""

import logging
import os
import yaml
from pathlib import Path
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

from modules.models import OAuthProviderConfig
from modules.services.credential_service import UnifiedCredentialService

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
            logger.info("Environment variable %s not set, leaving SSO provider unconfigured", env_var)
        return resolved
    
    return value


def seed_sso_providers(db: Session) -> Dict[str, Any]:
    """
    Seed SSO OAuth providers from YAML configuration.
    
    Reads from imports/system/sso_providers.yaml, resolves environment variables,
    encrypts client secrets via credential service, and creates OAuthProviderConfig records.
    
    Args:
        db: Database session
        
    Returns:
        Dict with seeding results
    """
    logger.info("=== SEEDING SSO PROVIDERS ===")
    
    results = {
        "providers_created": 0,
        "providers_updated": 0,
        "providers_skipped": 0,
        "errors": []
    }
    
    try:
        # Get path to sso_providers.yaml (format-aware)
        from modules.import_path_resolver import get_system_file
        sso_providers_path = get_system_file("sso_providers.yaml")
        
        if not sso_providers_path.exists():
            logger.warning(f"SSO providers config not found at {sso_providers_path}")
            return results
        
        # Load SSO provider configuration
        with open(sso_providers_path, 'r') as f:
            sso_config = yaml.safe_load(f)
        
        if "providers" not in sso_config:
            logger.warning("No providers section found in sso_providers.yaml")
            return results
        
        # Process each provider
        for provider_key, provider_data in sso_config["providers"].items():
            try:
                provider_name = provider_data.get("provider_name", provider_key)
                ecosystem_id = provider_data.get("ecosystem_id")  # None = system-wide
                
                # Check if provider already exists
                existing = db.query(OAuthProviderConfig).filter(
                    OAuthProviderConfig.provider_name == provider_name,
                    OAuthProviderConfig.ecosystem_id == ecosystem_id
                ).first()
                
                # Resolve environment variables
                client_id = _resolve_env_variable(provider_data.get("client_id", ""))
                client_secret = _resolve_env_variable(provider_data.get("client_secret", ""))
                
                # Skip if credentials not configured (still in placeholder state)
                if not client_id or client_id == "placeholder" or not client_secret or client_secret == "placeholder":
                    logger.info(f"  SKIP: {provider_name} credentials not configured (using placeholders)")
                    results["providers_skipped"] += 1
                    continue
                
                # Get credential service for encryption
                # Use admin ecosystem (ID 1) for system-wide configs, or specified ecosystem
                cred_ecosystem_id = ecosystem_id or 1
                cred_service = UnifiedCredentialService(db, cred_ecosystem_id)
                
                # Encrypt and store client secret in credential service
                secret_key = f"sso:{provider_name}:client_secret"
                if not cred_service.provider.store_secret(
                    key=secret_key,
                    value=client_secret,
                    metadata={
                        "provider": provider_name,
                        "credential_type": "oauth_client_secret",
                        "ecosystem_id": ecosystem_id
                    }
                ):
                    logger.error(f"Failed to encrypt and store client secret for {provider_name}")
                    results["errors"].append(f"{provider_name}: Failed to encrypt client secret")
                    continue
                
                # Prepare provider config data
                provider_config_data = provider_data.get("provider_config", {})
                
                # For Apple, handle JWT-based client secret (team_id, key_id, private_key)
                if provider_name == "apple":
                    apple_team_id = _resolve_env_variable(provider_data.get("provider_config", {}).get("team_id", ""))
                    apple_key_id = _resolve_env_variable(provider_data.get("provider_config", {}).get("key_id", ""))
                    apple_private_key = _resolve_env_variable(provider_data.get("provider_config", {}).get("private_key", ""))
                    
                    if apple_team_id and apple_key_id and apple_private_key:
                        provider_config_data.update({
                            "team_id": apple_team_id,
                            "key_id": apple_key_id,
                            "private_key": apple_private_key
                        })
                        
                        # Also encrypt private key separately
                        private_key_key = f"sso:{provider_name}:private_key"
                        if not cred_service.provider.store_secret(
                            key=private_key_key,
                            value=apple_private_key,
                            metadata={
                                "provider": provider_name,
                                "credential_type": "oauth_private_key",
                                "ecosystem_id": ecosystem_id
                            }
                        ):
                            logger.warning(f"Failed to encrypt private key for {provider_name}, continuing anyway")
                
                # Resolve redirect URI template
                redirect_uri_template = provider_data.get("redirect_uri_template", "")
                if redirect_uri_template:
                    base_url = (os.getenv("BASE_URL") or "").strip()
                    if not base_url:
                        # Keep this generic; production should explicitly set BASE_URL.
                        # OAuth redirect URIs must match exactly, so this cannot be fully "dynamic".
                        base_url = "http://localhost:8081"
                    redirect_uri_template = redirect_uri_template.replace("{base_url}", base_url)
                
                if existing:
                    # Update existing provider
                    existing.client_id = client_id
                    existing.client_secret = client_secret  # Store encrypted reference (actual secret in credential service)
                    existing.is_active = provider_data.get("is_active", False)
                    existing.scopes = provider_data.get("scopes", [])
                    existing.redirect_uri_template = redirect_uri_template
                    existing.provider_config = provider_config_data
                    
                    results["providers_updated"] += 1
                    logger.info(
                        f"  OK: Updated {provider_name} "
                        f"({'active' if existing.is_active else 'inactive'}, "
                        f"ecosystem_id={ecosystem_id or 'system-wide'})"
                    )
                else:
                    # Create new provider
                    sso_provider = OAuthProviderConfig(
                        ecosystem_id=ecosystem_id,
                        provider_name=provider_name,
                        client_id=client_id,
                        client_secret=client_secret,  # Store reference (actual secret encrypted in credential service)
                        is_active=provider_data.get("is_active", False),
                        scopes=provider_data.get("scopes", []),
                        redirect_uri_template=redirect_uri_template,
                        provider_config=provider_config_data
                    )
                    
                    db.add(sso_provider)
                    results["providers_created"] += 1
                    logger.info(
                        f"  OK: Created {provider_name} "
                        f"({'active' if sso_provider.is_active else 'inactive'}, "
                        f"ecosystem_id={ecosystem_id or 'system-wide'})"
                    )
                
            except Exception as provider_error:
                logger.error(f"Failed to seed SSO provider {provider_key}: {provider_error}", exc_info=True)
                results["errors"].append(f"{provider_key}: {str(provider_error)}")
                continue
        
        db.commit()
        
        logger.info(
            f"SUCCESS: SSO provider seeding complete - "
            f"{results['providers_created']} created, "
            f"{results['providers_updated']} updated, "
            f"{results['providers_skipped']} skipped"
        )
        
        if results["errors"]:
            logger.warning(f"SSO provider seeding had {len(results['errors'])} errors")
        
        return results
        
    except Exception as e:
        logger.error(f"Error seeding SSO providers: {e}", exc_info=True)
        db.rollback()
        results["errors"].append(str(e))
        return results

