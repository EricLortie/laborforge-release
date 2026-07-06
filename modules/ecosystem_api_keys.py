"""
Ecosystem API Key Management
Handles storing and retrieving API keys per ecosystem with provider-specific configurations.
"""

import logging
from typing import Optional, Dict, Any, List
from sqlalchemy.orm import Session
from modules.models import EcosystemAPIKey, Ecosystem
from modules.encryption import encrypt_api_key, decrypt_api_key
from modules.providers.registry import provider_registry
from modules.services.credential_service import UnifiedCredentialService

logger = logging.getLogger(__name__)

class EcosystemAPIKeyManager:
    """Manages API keys stored per ecosystem with provider-specific configurations."""

    @staticmethod
    def _get_active_records(db: Session, ecosystem_id: int, provider: str) -> List[EcosystemAPIKey]:
        """Return active records newest-first so duplicate rows resolve deterministically."""
        return (
            db.query(EcosystemAPIKey)
            .filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id,
                EcosystemAPIKey.provider == provider,
                EcosystemAPIKey.is_active == True,  # noqa: E712
            )
            .order_by(EcosystemAPIKey.updated_at.desc(), EcosystemAPIKey.id.desc())
            .all()
        )

    @staticmethod
    def _deactivate_duplicate_records(
        db: Session,
        records: List[EcosystemAPIKey],
        provider: str,
        ecosystem_id: int,
    ) -> None:
        """Keep the newest active record and deactivate older duplicates."""
        if len(records) <= 1:
            return

        for duplicate in records[1:]:
            duplicate.is_active = False

        logger.warning(
            "Deactivated %d duplicate active API key record(s) for ecosystem %s provider %s",
            len(records) - 1,
            ecosystem_id,
            provider,
        )
    
    @staticmethod
    def get_api_key(db: Session, ecosystem_id: int, provider: str) -> Optional[str]:
        """Get decrypted API key for a specific ecosystem and provider."""
        try:
            creds = UnifiedCredentialService(db, ecosystem_id).get_provider_credentials(provider)
            return creds.api_key
        except Exception as e:
            logger.error(f"Error retrieving API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
            return None

    @staticmethod
    def get_api_key_record(db: Session, ecosystem_id: int, provider: str) -> Optional[EcosystemAPIKey]:
        """Get the full API key record for a specific ecosystem and provider."""
        try:
            # Validate provider availability from registry, but do not block record retrieval
            if not provider_registry.is_provider_available(provider):
                logger.warning(f"Provider {provider} is not registered in config; attempting to fetch record anyway")
            
            # Get the API key record from the database
            records = EcosystemAPIKeyManager._get_active_records(db, ecosystem_id, provider)
            if len(records) > 1:
                EcosystemAPIKeyManager._deactivate_duplicate_records(db, records, provider, ecosystem_id)
                db.commit()
            api_key_record = records[0] if records else None
            
            if not api_key_record:
                logger.warning(f"No API key record found for ecosystem {ecosystem_id} and provider {provider}")
                return None
            
            logger.info(f"Successfully retrieved API key record for ecosystem {ecosystem_id} and provider {provider}")
            return api_key_record
                
        except Exception as e:
            logger.error(f"Error retrieving API key record for ecosystem {ecosystem_id} and provider {provider}: {e}")
            return None
    
    @staticmethod
    def set_api_key(db: Session, ecosystem_id: int, provider: str, api_key: str, 
                   custom_endpoint: Optional[str] = None, custom_config: Optional[Dict[str, Any]] = None) -> bool:
        """Set credentials for a specific ecosystem/provider via the unified secret store."""
        try:
            # Validate provider is supported
            if not provider_registry.is_provider_available(provider):
                logger.error(f"Provider {provider} is not supported")
                return False
            
            # Validate API key format if provider requires it
            provider_config = provider_registry.get_provider_config(provider, ecosystem_id)
            if provider_config and provider_config.get("api_key_required", True) and not api_key:
                logger.error(f"API key is required for provider {provider}")
                return False
            
            service = UnifiedCredentialService(db, ecosystem_id)
            success = service.set_provider_api_key(
                provider,
                api_key,
                custom_endpoint=custom_endpoint,
                custom_config=custom_config,
            )
            if success:
                db.query(EcosystemAPIKey).filter(
                    EcosystemAPIKey.ecosystem_id == ecosystem_id,
                    EcosystemAPIKey.provider == provider,
                ).delete(synchronize_session=False)
                db.commit()
            return success
            
        except Exception as e:
            logger.error(f"Error setting API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
            db.rollback()
            return False
    
    @staticmethod
    def delete_api_key(db: Session, ecosystem_id: int, provider: str) -> bool:
        """Delete API key for a specific ecosystem and provider."""
        try:
            service = UnifiedCredentialService(db, ecosystem_id)
            success = service.delete_provider_credentials(provider)
            db.query(EcosystemAPIKey).filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id,
                EcosystemAPIKey.provider == provider,
            ).delete(synchronize_session=False)
            db.commit()
            return success
        except Exception as e:
            logger.error(f"Error deleting API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
            db.rollback()
            return False
    
    @staticmethod
    def get_ecosystem_api_keys(db: Session, ecosystem_id: int) -> Dict[str, Dict[str, Any]]:
        """Get all provider credential states for an ecosystem."""
        try:
            from modules.models import MCPDiscoveredTool, MCPServerDefinition, MCPServerInstance
            try:
                from modules.mcp.instance_manager import MCP_PROVIDER_MAPPING, get_mcp_instance_for_ecosystem
            except ImportError:
                MCP_PROVIDER_MAPPING = {}
                get_mcp_instance_for_ecosystem = None

            credential_service = UnifiedCredentialService(db, ecosystem_id)
            configured = {
                item["provider"] for item in credential_service.list_configured_providers(include_cascaded=True)
            }
            provider_names = set(provider_registry.get_registered_providers()) | configured | set(MCP_PROVIDER_MAPPING.keys())
            result: Dict[str, Dict[str, Any]] = {}

            for provider_name in sorted(provider_names):
                provider_config = provider_registry.get_provider_config(provider_name, ecosystem_id)
                mcp_metadata = None
                is_mcp = False

                if not provider_config:
                    definition_name = MCP_PROVIDER_MAPPING.get(provider_name.lower())
                    if definition_name:
                        definition = db.query(MCPServerDefinition).filter(
                            MCPServerDefinition.name == definition_name
                        ).first()
                        if definition:
                            capability_metadata = definition.capability_metadata or {}
                            provider_config = {
                                "display_name": definition.display_name,
                                "provider_type": capability_metadata.get("type", "mcp"),
                                "capabilities": capability_metadata.get("capabilities", {}),
                            }
                            is_mcp = True

                            instance = (
                                get_mcp_instance_for_ecosystem(db, ecosystem_id, provider_name)
                                if get_mcp_instance_for_ecosystem
                                else db.query(MCPServerInstance).filter(
                                    MCPServerInstance.definition_id == definition.id,
                                    MCPServerInstance.ecosystem_id == ecosystem_id,
                                ).first()
                            )
                            if instance:
                                tool_count = db.query(MCPDiscoveredTool).filter(
                                    MCPDiscoveredTool.server_instance_id == instance.id
                                ).count()
                                mcp_metadata = {
                                    "definition_id": definition.id,
                                    "definition_name": definition.name,
                                    "instance_id": instance.id,
                                    "instance_status": instance.status,
                                    "tool_count": tool_count,
                                }

                creds = credential_service.get_provider_credentials(provider_name)
                capabilities = (
                    provider_config.get("capabilities", {})
                    if provider_config and provider_config.get("capabilities")
                    else provider_registry.get_provider_capabilities(ecosystem_id, provider_name)
                )

                result[provider_name] = {
                    "has_api_key": creds.is_configured,
                    "is_active": creds.is_configured,
                    "custom_endpoint": creds.custom_endpoint,
                    "custom_config": creds.custom_config or {},
                    "is_mcp_backed": is_mcp,
                    "provider_info": {
                        "display_name": provider_config.get("display_name", provider_name.title()) if provider_config else provider_name.title(),
                        "provider_type": provider_config.get("provider_type", "unknown") if provider_config else "unknown",
                        "capabilities": capabilities or {},
                    },
                    "model_count": 0,
                }

                if mcp_metadata:
                    result[provider_name]["mcp_metadata"] = mcp_metadata

            return result
        except Exception as e:
            logger.error(f"Error getting ecosystem API keys for ecosystem {ecosystem_id}: {e}")
            return {}
    
    @staticmethod
    def has_api_key(db: Session, ecosystem_id: int, provider: str) -> bool:
        """Check if ecosystem has an API key for a specific provider."""
        try:
            creds = UnifiedCredentialService(db, ecosystem_id).get_provider_credentials(provider)
            return creds.is_configured
        except Exception as e:
            logger.error(f"Error checking API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
            return False
    
    @staticmethod
    def validate_api_key(provider: str, api_key: str) -> Dict[str, Any]:
        """Validate an API key for a specific provider."""
        try:
            # Basic validation
            if not api_key or not api_key.strip():
                return {"valid": False, "error": "API key is empty"}
            
            # Provider-specific validation - use ecosystem 1 as default
            provider_config = provider_registry.get_provider_config(provider, 1)
            if not provider_config:
                return {"valid": False, "error": f"Provider {provider} is not supported"}
            
            # Add provider-specific validation logic here
            # For now, just check if it's not empty
            return {"valid": True, "provider": provider, "capabilities": provider_registry.get_provider_capabilities(1, provider)}
            
        except Exception as e:
            logger.error(f"Error validating API key for provider {provider}: {e}")
            return {"valid": False, "error": str(e)}
    
    @staticmethod
    def get_provider_configuration(provider: str) -> Dict[str, Any]:
        """Get provider configuration and requirements."""
        # Use ecosystem 1 as default for provider configuration
        provider_config = provider_registry.get_provider_config(provider, 1)
        if not provider_config:
            return {}
        
        return {
            "name": provider_config.get("name", provider),
            "display_name": provider_config.get("display_name", provider),
            "provider_type": provider_config.get("provider_type", "unknown"),
            "base_url": provider_config.get("config_data", {}).get("base_url", ""),
            "api_key_required": provider_config.get("api_key_required", True),
            "capabilities": provider_registry.get_provider_capabilities(1, provider),
            "pricing": provider_config.get("pricing", {}),
            "rate_limits": provider_config.get("rate_limits", {})
        }

    @staticmethod
    def get_provider_full_configuration(db: Session, ecosystem_id: int, provider: str) -> Dict[str, Any]:
        """Get full provider configuration including API key (masked) and custom settings."""
        try:
            provider_config = provider_registry.get_provider_config(provider, ecosystem_id)
            if not provider_config:
                from modules.models import MCPServerDefinition, MCPServerInstance
                from modules.mcp.instance_manager import MCP_PROVIDER_MAPPING
                mcp_definition_name = MCP_PROVIDER_MAPPING.get(provider)
                if mcp_definition_name:
                    mcp_definition = db.query(MCPServerDefinition).filter(
                        MCPServerDefinition.name == mcp_definition_name
                    ).first()
                    if mcp_definition:
                        capability_metadata = mcp_definition.capability_metadata or {}
                        provider_config = {
                            "display_name": mcp_definition.display_name,
                            "provider_type": capability_metadata.get("type", "mcp"),
                            "config_data": {},
                            "api_key_required": True,
                            "capabilities": capability_metadata.get("capabilities", {}),
                            "pricing": {},
                            "rate_limits": {},
                        }
                if not provider_config:
                    return {}

            creds = UnifiedCredentialService(db, ecosystem_id).get_provider_credentials(provider)
            capabilities = provider_config.get("capabilities", {})
            if not capabilities:
                try:
                    capabilities = provider_registry.get_provider_capabilities(ecosystem_id, provider) or {}
                except Exception as e:
                    logger.warning("Failed to get capabilities for %s: %s", provider, e)
                    capabilities = {}

            result = {
                "name": provider,
                "display_name": provider_config.get("display_name", provider.title()),
                "provider_type": provider_config.get("provider_type", "unknown"),
                "base_url": provider_config.get("config_data", {}).get("base_url", ""),
                "api_key_required": provider_config.get("api_key_required", True),
                "capabilities": capabilities,
                "pricing": provider_config.get("pricing", {}),
                "rate_limits": provider_config.get("rate_limits", {}),
                "has_api_key": creds.is_configured,
                "api_key_masked": creds.to_dict().get("api_key_masked"),
                "custom_endpoint": creds.custom_endpoint,
                "custom_config": creds.custom_config or {},
            }
            return result
        except Exception as e:
            logger.error("Error getting full provider configuration for %s: %s", provider, e)
            return {}

# Global instance
ecosystem_api_key_manager = EcosystemAPIKeyManager() 