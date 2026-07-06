"""
Model Discovery Service with Caching and Validation

This module provides a robust model discovery service that caches
provider model catalogs and provides validation for model selections.
"""

import logging
import json
import time
from typing import Dict, List, Optional, Set, Tuple
from dataclasses import asdict
from datetime import datetime, timedelta

try:
    import redis
    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False
    redis = None

from .model_info import ModelInfo, ModelFilter, ModelInfoBuilder
from .capability_system import Capability, Transport, get_capability_detector
from .factory import get_llm_client
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

class ModelDiscoveryService:
    """Service for discovering and caching model information."""
    
    def __init__(self, redis_client: Optional[Any] = None):
        self.redis_client = redis_client if REDIS_AVAILABLE else None
        self.capability_detector = get_capability_detector()
        self.cache_ttl = 300  # 5 minutes
        self.stale_ttl = 600  # 10 minutes (stale-while-revalidate)
        
    def _get_cache_key(self, provider: str, region: Optional[str] = None) -> str:
        """Generate cache key for provider model catalog."""
        key = f"model_catalog:{provider}"
        if region:
            key += f":{region}"
        return key
    
    def _get_health_key(self, provider: str) -> str:
        """Generate cache key for provider health status."""
        return f"provider_health:{provider}"
    
    def _is_cache_stale(self, cache_data: Dict) -> bool:
        """Check if cached data is stale but still usable."""
        if not cache_data:
            return True
        
        cached_at = cache_data.get("cached_at", 0)
        return time.time() - cached_at > self.cache_ttl
    
    def _is_cache_expired(self, cache_data: Dict) -> bool:
        """Check if cached data is completely expired."""
        if not cache_data:
            return True
        
        cached_at = cache_data.get("cached_at", 0)
        return time.time() - cached_at > self.stale_ttl
    
    async def discover_models(self, 
                            provider: str, 
                            region: Optional[str] = None,
                            force_refresh: bool = False) -> List[ModelInfo]:
        """
        Discover models for a provider with caching.
        
        Args:
            provider: Provider name (e.g., "vertex_ai", "huggingface")
            region: Optional region for region-specific providers
            force_refresh: Force refresh even if cache is valid
            
        Returns:
            List of ModelInfo objects
        """
        cache_key = self._get_cache_key(provider, region)
        
        # Try to get from cache first
        if not force_refresh and self.redis_client:
            try:
                cached_data = self.redis_client.get(cache_key)
                if cached_data:
                    cache_data = json.loads(cached_data)
                    
                    if not self._is_cache_expired(cache_data):
                        # Cache is valid, return it
                        models = [ModelInfo.from_dict(model_data) for model_data in cache_data.get("models", [])]
                        logger.info("Retrieved %d models from cache for provider %s", len(models), provider)
                        return models
                    elif not self._is_cache_stale(cache_data):
                        # Cache is stale but usable, return it and trigger background refresh
                        models = [ModelInfo.from_dict(model_data) for model_data in cache_data.get("models", [])]
                        logger.info("Retrieved %d models from stale cache for provider %s (triggering refresh)", len(models), provider)
                        # Trigger background refresh
                        self._background_refresh(provider, region)
                        return models
            except Exception as e:
                logger.warning("Failed to retrieve from cache: %s", e)
        
        # Cache miss or expired, fetch fresh data
        try:
            models = await self._fetch_models_from_provider(provider, region)
            self._cache_models(provider, region, models)
            logger.info("Fetched and cached %d models for provider %s", len(models), provider)
            return models
        except Exception as e:
            logger.error("Failed to fetch models from provider %s: %s", provider, e)
            
            # Try to serve stale cache as fallback
            if self.redis_client:
                try:
                    cached_data = self.redis_client.get(cache_key)
                    if cached_data:
                        cache_data = json.loads(cached_data)
                        models = [ModelInfo.from_dict(model_data) for model_data in cache_data.get("models", [])]
                        logger.warning("Serving stale cache for provider %s due to fetch failure", provider)
                        return models
                except Exception as cache_e:
                    logger.error("Failed to serve stale cache: %s", cache_e)
            
            # Return empty list if all else fails
            return []
    
    async def _fetch_models_from_provider(self, provider: str, region: Optional[str] = None) -> List[ModelInfo]:
        """Fetch models directly from provider."""
        try:
            # Get provider client
            client = get_llm_client(provider, ecosystem_id=ADMIN_ECOSYSTEM_ID)  # Use admin ecosystem for discovery
            
            # Call provider's list_models method
            raw_models = await client.list_models()
            
            # Convert to ModelInfo objects
            models = []
            for raw_model in raw_models:
                try:
                    model_info = self._convert_to_model_info(provider, raw_model, region)
                    if model_info:
                        models.append(model_info)
                except Exception as e:
                    logger.warning("Failed to convert model %s: %s", raw_model.get("id", "unknown"), e)
                    continue
            
            return models
            
        except Exception as e:
            logger.error("Failed to fetch models from provider %s: %s", provider, e)
            raise
    
    def _convert_to_model_info(self, provider: str, raw_model: Dict, region: Optional[str] = None) -> Optional[ModelInfo]:
        """Convert raw provider model data to ModelInfo."""
        try:
            # Extract basic info
            model_id = raw_model.get("id", "")
            display_name = raw_model.get("display_name") or raw_model.get("name", "")
            
            # Determine model family and version
            family, version = self._extract_family_version(model_id, display_name)
            
            # Get capabilities from provider methods
            methods = raw_model.get("supported_generation_methods", [])
            if not methods:
                methods = raw_model.get("methods", [])
            
            capabilities = self.capability_detector.map_provider_methods_to_capabilities(provider, methods)
            transports = self.capability_detector.get_supported_transports(provider, methods)
            
            # Build ModelInfo
            builder = ModelInfoBuilder(provider, model_id)
            builder.with_display_name(display_name)
            builder.with_family(family)
            builder.with_version(version)
            builder.with_capabilities(capabilities)
            builder.with_transports(transports)
            builder.with_methods(set(methods))
            
            # Add performance characteristics if available
            if "context_window" in raw_model:
                builder.with_context_window(raw_model["context_window"])
            if "max_output_tokens" in raw_model:
                builder.with_max_output_tokens(raw_model["max_output_tokens"])
            
            # Add regional information
            if region:
                builder.with_regions({region})
            
            # Add availability status
            availability = raw_model.get("availability", "available")
            builder.with_availability(availability)
            
            # Add metadata
            for key, value in raw_model.items():
                if key not in ["id", "display_name", "name", "supported_generation_methods", "methods"]:
                    builder.with_metadata(key, value)
            
            return builder.build()
            
        except Exception as e:
            logger.error("Failed to convert model %s: %s", raw_model.get("id", "unknown"), e)
            return None
    
    def _extract_family_version(self, model_id: str, display_name: str) -> Tuple[Optional[str], Optional[str]]:
        """Extract model family and version from ID or display name."""
        # Common patterns for model families
        if "gemini" in model_id.lower():
            # Extract version from gemini models
            if "2.5" in model_id:
                return "gemini-2.5", "2.5"
            elif "2.0" in model_id:
                return "gemini-2.0", "2.0"
            elif "1.5" in model_id:
                return "gemini-1.5", "1.5"
            else:
                return "gemini", None
        
        elif "llama" in model_id.lower():
            # Extract version from llama models
            if "3.1" in model_id:
                return "llama-3.1", "3.1"
            elif "3.0" in model_id:
                return "llama-3.0", "3.0"
            elif "2" in model_id:
                return "llama-2", "2"
            else:
                return "llama", None
        
        elif "gpt" in model_id.lower():
            # Extract version from GPT models
            if "4o" in model_id:
                return "gpt-4o", "4o"
            elif "4" in model_id:
                return "gpt-4", "4"
            elif "3.5" in model_id:
                return "gpt-3.5", "3.5"
            else:
                return "gpt", None
        
        # Fallback to display name or model ID
        return display_name or model_id, None
    
    def _cache_models(self, provider: str, region: Optional[str], models: List[ModelInfo]):
        """Cache models in Redis."""
        if not self.redis_client:
            return
        
        try:
            cache_key = self._get_cache_key(provider, region)
            cache_data = {
                "models": [model.to_dict() for model in models],
                "cached_at": time.time(),
                "provider": provider,
                "region": region,
            }
            
            self.redis_client.setex(
                cache_key,
                self.stale_ttl,
                json.dumps(cache_data, default=str)
            )
            
            logger.debug("Cached %d models for provider %s", len(models), provider)
            
        except Exception as e:
            logger.error("Failed to cache models for provider %s: %s", provider, e)
    
    def _background_refresh(self, provider: str, region: Optional[str]):
        """Trigger background refresh of model catalog."""
        # This would typically be implemented with a background task queue
        # For now, we'll just log that a refresh should happen
        logger.info("Background refresh triggered for provider %s", provider)
    
    def filter_models(self, models: List[ModelInfo], filter_criteria: ModelFilter) -> List[ModelInfo]:
        """Filter models based on criteria."""
        filtered_models = []
        
        for model in models:
            if filter_criteria.matches(model):
                filtered_models.append(model)
            else:
                # Mark as excluded with reason
                model.excluded = True
                model.exclusion_reason = self._get_exclusion_reason(model, filter_criteria)
                filtered_models.append(model)
        
        return filtered_models
    
    def _get_exclusion_reason(self, model: ModelInfo, filter_criteria: ModelFilter) -> str:
        """Get reason why a model was excluded."""
        if filter_criteria.capabilities and not model.capabilities.intersection(filter_criteria.capabilities):
            return "missing_capability"
        if filter_criteria.transports and not model.transports.intersection(filter_criteria.transports):
            return "transport_mismatch"
        if filter_criteria.providers and model.provider not in filter_criteria.providers:
            return "provider_mismatch"
        if filter_criteria.regions and not model.is_available_in_region(next(iter(filter_criteria.regions))):
            return "region_unavailable"
        if filter_criteria.families and model.family and model.family not in filter_criteria.families:
            return "family_mismatch"
        return "unknown"
    
    async def validate_model_selection(self, 
                               provider: str, 
                               model_id: str, 
                               capability: Capability,
                               region: Optional[str] = None) -> Tuple[bool, Optional[str]]:
        """
        Validate a model selection before saving.
        
        Returns:
            Tuple of (is_valid, error_message)
        """
        try:
            # Get model catalog
            models = await self.discover_models(provider, region)
            
            # Find the specific model
            model = next((m for m in models if m.id == model_id), None)
            if not model:
                return False, f"Model '{model_id}' not found in provider '{provider}'"
            
            # Check capability support
            if not model.supports_capability(capability):
                return False, f"Model '{model_id}' does not support {capability.value}"
            
            # Check regional availability
            if region and not model.is_available_in_region(region):
                available_regions = list(model.regions) if model.regions else ["default"]
                return False, f"Model '{model_id}' not available in region '{region}'. Available: {', '.join(available_regions)}"
            
            # Check transport compatibility
            if capability == Capability.REALTIME and Transport.WEBRTC not in model.transports:
                return False, f"Model '{model_id}' does not support realtime transport"
            
            return True, None
            
        except Exception as e:
            logger.error("Failed to validate model selection: %s", e)
            return False, f"Validation failed: {str(e)}"
    
    async def get_model_metadata(self, provider: str, model_id: str, region: Optional[str] = None) -> Optional[ModelInfo]:
        """Get metadata for a specific model."""
        try:
            models = await self.discover_models(provider, region)
            return next((m for m in models if m.id == model_id), None)
        except Exception as e:
            logger.error("Failed to get model metadata: %s", e)
            return None

# Global discovery service instance
_discovery_service = None

def get_discovery_service(redis_client: Optional[Any] = None) -> ModelDiscoveryService:
    """Get the global model discovery service instance."""
    global _discovery_service
    if _discovery_service is None:
        _discovery_service = ModelDiscoveryService(redis_client)
    return _discovery_service
