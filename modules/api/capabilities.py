"""
Capabilities API

REST API endpoints for unified capability provider management.
Handles discovery and configuration of capability providers (video, audio, etc.)
across both MCP servers and traditional implementations.
"""

import logging
from typing import Dict, Any
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel

from modules.database import get_db
from modules.models import Ecosystem
from modules.capabilities.video_generation import get_video_capability_registry
from modules.api.dependencies import get_current_ecosystem_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/capabilities", tags=["capabilities"])


# Request/Response Models
class VideoProviderConfigRequest(BaseModel):
    """Request model for configuring video provider"""
    provider_id: str
    provider_type: str  # "mcp" or "traditional"
    mcp_server_instance_id: int = None
    module_path: str = None
    model: str = "default"
    config: Dict[str, Any] = {}
    api_key: str = None


@router.get("/video-generation/providers")
async def get_video_providers(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db)
):
    """
    Get ALL video generation providers (MCP + traditional).
    Returns unified list for Model Configuration UI.
    
    Returns:
        - capability: "video_generation"
        - providers: List of available providers (MCP + traditional)
        - selected: Currently selected provider ID (if any)
    """
    try:
        logger.info(f"Getting video providers for ecosystem {ecosystem_id}")
        
        # Get video capability registry
        registry = get_video_capability_registry(db)
        
        # Discover all providers
        providers = registry.get_available_providers(ecosystem_id)
        
        # Get currently selected provider
        selected_provider_config = registry.get_selected_provider(ecosystem_id)
        selected_provider = selected_provider_config.get("provider_id") if selected_provider_config else None
        
        return {
            "capability": "video_generation",
            "providers": providers,
            "selected": selected_provider
        }
        
    except Exception as e:
        logger.error(f"Error getting video providers: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Error retrieving video providers"
        )


@router.post("/video-generation/configure")
async def configure_video_provider(
    config: VideoProviderConfigRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db)
):
    """
    Configure video provider for ecosystem.
    Works for both MCP and traditional providers.
    
    Args:
        config: Provider configuration request
        ecosystem_id: Target ecosystem ID
        db: Database session
        
    Returns:
        Success status and configured provider ID
    """
    try:
        logger.info(
            f"Configuring video provider '{config.provider_id}' "
            f"(type: {config.provider_type}) for ecosystem {ecosystem_id}"
        )
        
        if config.provider_type == "mcp":
            # MCP provider - store reference to server instance
            return await _configure_mcp_video_provider(config, ecosystem_id, db)
        else:
            # Traditional provider - store in provider_configs
            return await _configure_traditional_video_provider(config, ecosystem_id, db)
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error configuring video provider: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Error configuring video provider"
        )


async def _configure_mcp_video_provider(
    config: VideoProviderConfigRequest,
    ecosystem_id: int,
    db: Session
) -> Dict[str, Any]:
    """Configure MCP video provider"""
    
    # Get ecosystem
    ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Validate MCP server instance ID provided
    if not config.mcp_server_instance_id:
        raise HTTPException(
            status_code=400,
            detail="mcp_server_instance_id required for MCP providers"
        )
    
    # Update ecosystem settings
    settings = ecosystem.settings or {}
    if "default_models" not in settings:
        settings["default_models"] = {}
    
    settings["default_models"]["video_generation"] = {
        "provider": config.provider_id,
        "provider_type": "mcp",
        "mcp_server_instance_id": config.mcp_server_instance_id,
        "model": config.model,
        "config": config.config
    }
    
    # Mark as modified to ensure SQLAlchemy tracks the change
    ecosystem.settings = settings
    db.commit()
    
    logger.info(
        f"Configured MCP video provider '{config.provider_id}' "
        f"(instance {config.mcp_server_instance_id}) for ecosystem {ecosystem_id}"
    )
    
    return {
        "success": True,
        "provider": config.provider_id,
        "provider_type": "mcp",
        "message": f"Successfully configured {config.provider_id}"
    }


async def _configure_traditional_video_provider(
    config: VideoProviderConfigRequest,
    ecosystem_id: int,
    db: Session
) -> Dict[str, Any]:
    """Configure traditional video provider"""
    
    # Get ecosystem
    ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Validate module path provided
    if not config.module_path:
        raise HTTPException(
            status_code=400,
            detail="module_path required for traditional providers"
        )
    
    # Update ecosystem settings
    settings = ecosystem.settings or {}
    if "default_models" not in settings:
        settings["default_models"] = {}
    
    settings["default_models"]["video_generation"] = {
        "provider": config.provider_id,
        "provider_type": "traditional",
        "module_path": config.module_path,
        "model": config.model,
        "config": config.config
    }
    
    # Store API key in provider_configs if provided
    if config.api_key:
        if "provider_configs" not in settings:
            settings["provider_configs"] = {}
        if config.provider_id not in settings["provider_configs"]:
            settings["provider_configs"][config.provider_id] = {}
        
        settings["provider_configs"][config.provider_id]["api_key"] = config.api_key
        settings["provider_configs"][config.provider_id]["enabled"] = True
    
    # Mark as modified to ensure SQLAlchemy tracks the change
    ecosystem.settings = settings
    db.commit()
    
    logger.info(
        f"Configured traditional video provider '{config.provider_id}' "
        f"for ecosystem {ecosystem_id}"
    )
    
    return {
        "success": True,
        "provider": config.provider_id,
        "provider_type": "traditional",
        "message": f"Successfully configured {config.provider_id}"
    }


@router.get("/{capability}/providers")
async def get_capability_providers(
    capability: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db)
):
    """
    Generic capability provider endpoint.
    Routes to specific capability registries.
    
    Supported capabilities:
    - video_generation
    - audio_synthesis (future)
    - image_generation (future)
    
    Args:
        capability: Capability type (e.g., "video_generation")
        ecosystem_id: Current ecosystem ID
        db: Database session
        
    Returns:
        Capability-specific provider list
    """
    logger.info(f"Getting providers for capability: {capability}")
    
    if capability == "video_generation":
        return await get_video_providers(ecosystem_id, db)
    else:
        # Future: audio_synthesis, image_generation, etc.
        logger.warning(f"Unsupported capability requested: {capability}")
        raise HTTPException(
            status_code=404,
            detail=f"Capability '{capability}' not supported. "
                   f"Supported capabilities: video_generation"
        )


