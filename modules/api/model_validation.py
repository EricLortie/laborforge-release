"""
Model Selection Validation API

This module provides API endpoints for validating model selections
before they are saved, preventing invalid configurations.
"""

import logging
from typing import Dict, Any, Optional
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from modules.providers.model_discovery import get_discovery_service
from modules.providers.capability_system import Capability, get_capability_detector
from modules.providers.model_info import ModelFilter

logger = logging.getLogger(__name__)
router = APIRouter()

class ModelSelectionRequest(BaseModel):
    """Request model for validating model selections."""
    provider: str
    model_id: str
    capability: str
    region: Optional[str] = None
    ecosystem_id: int = 1

class ModelSelectionResponse(BaseModel):
    """Response model for model selection validation."""
    valid: bool
    error_message: Optional[str] = None
    model_info: Optional[Dict[str, Any]] = None
    suggestions: Optional[Dict[str, Any]] = None

class ModelDiscoveryRequest(BaseModel):
    """Request model for discovering models."""
    provider: str
    capability: Optional[str] = None
    region: Optional[str] = None
    ecosystem_id: int = 1

class ModelDiscoveryResponse(BaseModel):
    """Response model for model discovery."""
    models: list[Dict[str, Any]]
    total_count: int
    filtered_count: int
    cache_status: str

@router.post("/validate-selection", response_model=ModelSelectionResponse)
async def validate_model_selection(request: ModelSelectionRequest):
    """
    Validate a model selection before saving.
    
    This endpoint performs comprehensive validation to prevent
    "mystery 404" errors and capability mismatches.
    """
    try:
        # Normalize capability
        capability_detector = get_capability_detector()
        try:
            capability = Capability(request.capability)
        except ValueError:
            return ModelSelectionResponse(
                valid=False,
                error_message=f"Invalid capability: {request.capability}"
            )
        
        # Get discovery service
        discovery_service = get_discovery_service()
        
        # Validate the selection
        is_valid, error_message = await discovery_service.validate_model_selection(
            provider=request.provider,
            model_id=request.model_id,
            capability=capability,
            region=request.region
        )
        
        if not is_valid:
            return ModelSelectionResponse(
                valid=False,
                error_message=error_message
            )
        
        # Get model metadata for additional context
        model_info = await discovery_service.get_model_metadata(
            provider=request.provider,
            model_id=request.model_id,
            region=request.region
        )
        
        response = ModelSelectionResponse(
            valid=True,
            model_info=model_info.to_dict() if model_info else None
        )
        
        # Add suggestions if there are warnings
        if model_info and model_info.availability in ["beta", "preview"]:
            response.suggestions = {
                "warning": f"Model '{request.model_id}' is in {model_info.availability} status",
                "recommendation": "Consider using a stable model for production"
            }
        
        return response
        
    except Exception as e:
        logger.error("Failed to validate model selection: %s", e)
        raise HTTPException(status_code=500, detail="Validation failed")

@router.post("/discover-models", response_model=ModelDiscoveryResponse)
async def discover_models(request: ModelDiscoveryRequest):
    """
    Discover models for a provider with filtering.
    
    This endpoint provides model discovery with capability-based
    filtering and caching for performance.
    """
    try:
        # Get discovery service
        discovery_service = get_discovery_service()
        
        # Discover models
        models = await discovery_service.discover_models(
            provider=request.provider,
            region=request.region,
            force_refresh=False
        )
        
        total_count = len(models)
        
        # Apply capability filter if specified
        if request.capability:
            try:
                capability = Capability(request.capability)
                filter_criteria = ModelFilter(capabilities={capability})
                models = discovery_service.filter_models(models, filter_criteria)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid capability: {request.capability}")
        
        filtered_count = len(models)
        
        # Convert to dict format
        models_dict = [model.to_dict() for model in models]
        
        # Determine cache status
        cache_status = "fresh"  # This would be determined by the discovery service
        
        return ModelDiscoveryResponse(
            models=models_dict,
            total_count=total_count,
            filtered_count=filtered_count,
            cache_status=cache_status
        )
        
    except Exception as e:
        logger.error("Failed to discover models: %s", e)
        raise HTTPException(status_code=500, detail="Model discovery failed")

@router.get("/capabilities")
async def get_capabilities():
    """Get available capabilities with display names."""
    try:
        capability_detector = get_capability_detector()
        
        capabilities = []
        for capability in Capability:
            capabilities.append({
                "value": capability.value,
                "display_name": capability_detector.get_capability_display_name(capability)
            })
        
        return {"capabilities": capabilities}
        
    except Exception as e:
        logger.error("Failed to get capabilities: %s", e)
        raise HTTPException(status_code=500, detail="Failed to get capabilities")

@router.get("/transports")
async def get_transports():
    """Get available transports with display names."""
    try:
        capability_detector = get_capability_detector()
        
        transports = []
        for transport in Transport:
            transports.append({
                "value": transport.value,
                "display_name": capability_detector.get_transport_display_name(transport)
            })
        
        return {"transports": transports}
        
    except Exception as e:
        logger.error("Failed to get transports: %s", e)
        raise HTTPException(status_code=500, detail="Failed to get transports")

@router.get("/health/litellm-guard")
async def check_litellm_guard_health():
    """Check the health of the LiteLLM prefix guard."""
    try:
        from modules.providers.litellm_prefix_guard import get_guard_status
        
        status = get_guard_status()
        
        return {
            "healthy": status["installed"] and status["health_check_passed"],
            "installed": status["installed"],
            "wrapped_functions": status["wrapped_functions"],
            "health_check_passed": status["health_check_passed"]
        }
        
    except Exception as e:
        logger.error("Failed to check LiteLLM guard health: %s", e)
        return {
            "healthy": False,
            "error": str(e)
        }

@router.get("/health/model-discovery")
async def check_model_discovery_health():
    """Check the health of the model discovery service."""
    try:
        discovery_service = get_discovery_service()
        
        # Test discovery for a common provider
        test_provider = "openai"
        models = await discovery_service.discover_models(test_provider)
        
        return {
            "healthy": True,
            "test_provider": test_provider,
            "models_discovered": len(models),
            "cache_available": discovery_service.redis_client is not None
        }
        
    except Exception as e:
        logger.error("Failed to check model discovery health: %s", e)
        return {
            "healthy": False,
            "error": str(e)
        }

