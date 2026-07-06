"""
Video Generation Capability Registry

Unified registry for discovering and managing video generation providers
across both MCP servers and traditional provider implementations.
"""

import logging
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import or_

from modules.models import MCPServerDefinition, MCPServerInstance
from modules.cascading_config import CascadingConfigManager

logger = logging.getLogger(__name__)


class VideoCapabilityRegistry:
    """Unified registry for all video generation providers"""
    
    def __init__(self, db: Session):
        self.db = db
        self.config_manager = CascadingConfigManager()
    
    def get_available_providers(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """
        Get ALL video providers (MCP + traditional).
        Returns unified list for Model Configuration UI.
        
        Args:
            ecosystem_id: The ecosystem to get providers for
            
        Returns:
            List of provider dictionaries with unified structure
        """
        providers = []
        
        # 1. Find MCP servers with video capability
        logger.info(f"Discovering MCP video providers for ecosystem {ecosystem_id}")
        mcp_providers = self._discover_mcp_video_providers(ecosystem_id)
        providers.extend(mcp_providers)
        logger.info(f"Found {len(mcp_providers)} MCP video providers")
        
        # 2. Find traditional providers with video capability
        logger.info("Discovering traditional video providers")
        traditional_providers = self._discover_traditional_video_providers(ecosystem_id)
        providers.extend(traditional_providers)
        logger.info(f"Found {len(traditional_providers)} traditional video providers")
        
        logger.info(f"Total video providers available: {len(providers)}")
        return providers
    
    def _discover_mcp_video_providers(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Find MCP servers marked as video providers"""
        try:
            # Query for MCP server instances with video capability
            instances = self.db.query(MCPServerInstance).join(
                MCPServerDefinition
            ).filter(
                or_(
                    MCPServerInstance.ecosystem_id == ecosystem_id,
                    MCPServerInstance.ecosystem_id == None  # Platform-wide
                ),
                MCPServerInstance.enabled == True,
                # Check if capability_metadata exists and has video type
                MCPServerDefinition.capability_metadata.isnot(None)
            ).all()
            
            providers = []
            for instance in instances:
                # Check if this is a video capability provider
                metadata = instance.definition.capability_metadata or {}
                cap_type = metadata.get('type', '')
                
                if cap_type in ['video_generation', 'avatar_generation']:
                    if self._is_configured(instance, ecosystem_id):
                        providers.append({
                            "provider_id": f"mcp_{instance.id}",
                            "provider_name": instance.definition.display_name,
                            "provider_type": "mcp",
                            "implementation_type": "mcp_server",
                            "capability": "video_generation",
                            "mcp_server_instance_id": instance.id,
                            "mcp_server_definition_id": instance.definition.id,
                            "capabilities": metadata.get("capabilities", {}),
                            "configured": True,
                            "display_name": instance.definition.display_name,
                            "description": instance.definition.description or "",
                            "ui_integration": metadata.get("ui_integration", {}),
                            "cost_tracking": metadata.get("cost_tracking", {})
                        })
            
            return providers
            
        except Exception as e:
            logger.error(f"Error discovering MCP video providers: {e}", exc_info=True)
            return []
    
    def _discover_traditional_video_providers(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Find traditional providers with video capabilities"""
        try:
            # Load from provider_configs.yaml via cascading config
            settings = self.config_manager.get_all_settings_for_ecosystem(ecosystem_id)
            providers_data = settings.get("provider_configs", {})
            
            video_providers = []
            for provider_name, config in providers_data.items():
                capabilities = config.get("capabilities", {})
                
                # Check if this provider supports video generation
                if capabilities.get("video_generation"):
                    is_configured = self._is_traditional_configured(
                        provider_name, 
                        ecosystem_id,
                        config
                    )
                    
                    video_providers.append({
                        "provider_id": provider_name,
                        "provider_name": config.get("display_name", provider_name),
                        "provider_type": "traditional",
                        "implementation_type": "python_module",
                        "capability": "video_generation",
                        "module_path": config.get("client_class"),
                        "capabilities": capabilities,
                        "configured": is_configured,
                        "display_name": config.get("display_name", provider_name),
                        "description": config.get("description", ""),
                        "requires_api_key": config.get("api_key_env") is not None
                    })
            
            return video_providers
            
        except Exception as e:
            logger.error(f"Error discovering traditional video providers: {e}", exc_info=True)
            return []
    
    def _is_configured(self, mcp_instance: MCPServerInstance, ecosystem_id: int) -> bool:
        """Check if MCP server is configured with required secrets"""
        required_secrets = mcp_instance.definition.required_secrets or []
        if not required_secrets:
            return True  # No secrets required, consider it configured
        
        # Check if secrets are present in instance
        instance_secrets = mcp_instance.secrets or {}
        
        # All required secrets must be present and non-empty
        for secret_key in required_secrets:
            if not instance_secrets.get(secret_key):
                logger.debug(
                    f"MCP instance {mcp_instance.id} missing required secret: {secret_key}"
                )
                return False
        
        return True
    
    def _is_traditional_configured(
        self, 
        provider_name: str, 
        ecosystem_id: int,
        config: Dict[str, Any]
    ) -> bool:
        """Check if traditional provider has API key configured"""
        try:
            # Check if API key is required
            api_key_env = config.get("api_key_env")
            if not api_key_env:
                # No API key required, consider it configured
                return True
            
            # Check ecosystem settings for API key
            settings = self.config_manager.get_all_settings_for_ecosystem(ecosystem_id)
            provider_configs = settings.get("provider_configs", {})
            provider_config = provider_configs.get(provider_name, {})
            
            # Check if API key is present and non-empty
            has_api_key = bool(provider_config.get("api_key"))
            
            if not has_api_key:
                logger.debug(
                    f"Traditional provider {provider_name} not configured (missing API key)"
                )
            
            return has_api_key
            
        except Exception as e:
            logger.error(
                f"Error checking configuration for provider {provider_name}: {e}",
                exc_info=True
            )
            return False
    
    def get_selected_provider(self, ecosystem_id: int) -> Optional[Dict[str, Any]]:
        """Get the currently selected video provider for an ecosystem"""
        try:
            settings = self.config_manager.get_all_settings_for_ecosystem(ecosystem_id)
            video_config = settings.get("default_models", {}).get("video_generation")
            
            if not video_config:
                return None
            
            return {
                "provider_id": video_config.get("provider"),
                "provider_type": video_config.get("provider_type"),
                "model": video_config.get("model"),
                "config": video_config.get("config", {})
            }
            
        except Exception as e:
            logger.error(
                f"Error getting selected video provider for ecosystem {ecosystem_id}: {e}",
                exc_info=True
            )
            return None


def get_video_capability_registry(db: Session) -> VideoCapabilityRegistry:
    """Get video capability registry instance"""
    return VideoCapabilityRegistry(db)


