"""
Model Name Parser Service

Centralized service for parsing and normalizing provider:model strings across
the LaborForge codebase. Handles multiple formats and edge cases consistently.

Formats Supported:
- Colon format: "provider:model" or "provider:model:tag" (e.g., "ollama:gemma3:latest")
- Slash format: "provider/model" (LiteLLM format, e.g., "openrouter/google/gemini-2.5")
- Nested models: "openrouter:google/gemini-2.5-flash-image" (colon + slash)
- Display format: "provider model-name" (space-separated, UI display only)
- Tags: Preserves tags like ":latest", ":free", etc.

This service ensures consistent parsing across:
- Frontend components (StaticModelSelector, CapabilityModelSelector, etc.)
- Backend save endpoints (settings API, agents API, etc.)
- Model resolvers (UnifiedModelResolver, etc.)
- Workflow nodes (ImageGenerationNode, etc.)
"""

import logging
from typing import Tuple, Optional, Dict, Any
import re

logger = logging.getLogger(__name__)


class ModelNameParser:
    """
    Centralized service for parsing and normalizing provider:model strings.
    
    This class provides a single source of truth for model name parsing,
    eliminating inconsistencies across the codebase.
    """
    
    # Known provider names for validation
    KNOWN_PROVIDERS = {
        'openai', 'anthropic', 'gemini', 'google', 'huggingface', 'openrouter',
        'ollama', 'mistral', 'azure', 'bedrock', 'elevenlabs', 'deepgram',
        'heygen', 'runway', 'tavily', 'sendgrid', 'mailgun', 'postmark'
    }
    
    @staticmethod
    def parse_provider_model(value: str) -> Tuple[str, str]:
        """
        Parse provider:model string, handling all formats.
        
        Handles:
        - Colon format: "provider:model" or "provider:model:tag"
        - Slash format: "provider/model" (LiteLLM format)
        - Nested models: "openrouter:google/gemini-2.5-flash-image"
        - Display format: "provider model-name" (space-separated)
        
        Args:
            value: Model string in any supported format
            
        Returns:
            Tuple of (provider, model) where:
            - provider: Provider name (e.g., "openrouter", "ollama")
            - model: Model name with tags preserved (e.g., "google/gemini-2.5-flash-image", "gemma3:latest")
            
        Examples:
            >>> ModelNameParser.parse_provider_model("openrouter:google/gemini-2.5-flash-image")
            ('openrouter', 'google/gemini-2.5-flash-image')
            
            >>> ModelNameParser.parse_provider_model("ollama:gemma3:12b-it-qat:latest")
            ('ollama', 'gemma3:12b-it-qat:latest')
            
            >>> ModelNameParser.parse_provider_model("openrouter/google/gemini-2.5")
            ('openrouter', 'google/gemini-2.5')
            
            >>> ModelNameParser.parse_provider_model("google gemini-2.5-flash-image")
            ('google', 'gemini-2.5-flash-image')
        """
        if not value or not isinstance(value, str):
            return ('', '')
        
        value = value.strip()
        if not value:
            return ('', '')
        
        # Handle display format: "provider model-name" (space-separated)
        # This is used in UI display but should be normalized to colon format
        if ' ' in value and ':' not in value and '/' not in value:
            parts = value.split(' ', 1)
            provider = parts[0].strip()
            model = parts[1].strip() if len(parts) > 1 else ''
            if provider and model:
                logger.debug(f"Parsed display format: '{value}' -> provider='{provider}', model='{model}'")
                return (provider, model)
        
        # Handle colon format: "provider:model" or "provider:model:tag"
        # CRITICAL: Use split(':', 1) to preserve tags like ":latest"
        if ':' in value:
            parts = value.split(':', 1)  # Split on FIRST colon only
            provider = parts[0].strip()
            model = parts[1].strip() if len(parts) > 1 else ''
            
            # Validate provider name (should not contain slashes or spaces)
            if provider and ('/' in provider or ' ' in provider):
                logger.warning(f"Invalid provider name '{provider}' in value '{value}', treating as model-only")
                return ('', value)
            
            if provider and model:
                logger.debug(f"Parsed colon format: '{value}' -> provider='{provider}', model='{model}'")
                return (provider, model)
        
        # Handle slash format: "provider/model" (LiteLLM format)
        # CRITICAL: Use split('/', 1) to preserve nested models like "google/gemini-2.5"
        if '/' in value:
            parts = value.split('/', 1)  # Split on FIRST slash only
            provider = parts[0].strip()
            model = parts[1].strip() if len(parts) > 1 else ''
            
            # Validate provider name
            if provider and (' ' in provider):
                logger.warning(f"Invalid provider name '{provider}' in value '{value}', treating as model-only")
                return ('', value)
            
            if provider and model:
                logger.debug(f"Parsed slash format: '{value}' -> provider='{provider}', model='{model}'")
                return (provider, model)
        
        # No separator found - assume it's just a model name
        logger.debug(f"No provider prefix found in '{value}', treating as model-only")
        return ('', value)
    
    @staticmethod
    def compose_provider_model(provider: str, model: str, format: str = 'colon') -> str:
        """
        Compose provider and model into a standardized string format.
        
        Args:
            provider: Provider name (e.g., "openrouter", "ollama")
            model: Model name (e.g., "google/gemini-2.5-flash-image", "gemma3:latest")
            format: Output format - 'colon' (default), 'slash' (LiteLLM), or 'display'
            
        Returns:
            Composed string in requested format
            
        Examples:
            >>> ModelNameParser.compose_provider_model("openrouter", "google/gemini-2.5-flash-image", "colon")
            'openrouter:google/gemini-2.5-flash-image'
            
            >>> ModelNameParser.compose_provider_model("openrouter", "google/gemini-2.5-flash-image", "slash")
            'openrouter/google/gemini-2.5-flash-image'
            
            >>> ModelNameParser.compose_provider_model("ollama", "gemma3:latest", "colon")
            'ollama:gemma3:latest'
        """
        if not provider:
            return model or ''
        if not model:
            return provider
        
        if format == 'slash':
            # LiteLLM format: "provider/model"
            return f"{provider}/{model}"
        elif format == 'display':
            # Display format: "provider model-name" (space-separated)
            return f"{provider} {model}"
        else:
            # Default: colon format: "provider:model"
            return f"{provider}:{model}"
    
    @staticmethod
    def normalize_for_litellm(provider: str, model: str) -> str:
        """
        Convert provider + model to LiteLLM format: "provider/model"
        
        This is the format expected by LiteLLM for API calls.
        
        Args:
            provider: Provider name
            model: Model name (may contain slashes for nested models)
            
        Returns:
            LiteLLM-compatible model string: "provider/model"
            
        Examples:
            >>> ModelNameParser.normalize_for_litellm("openrouter", "google/gemini-2.5-flash-image")
            'openrouter/google/gemini-2.5-flash-image'
            
            >>> ModelNameParser.normalize_for_litellm("ollama", "gemma3:latest")
            'ollama/gemma3:latest'
        """
        if not provider:
            return model or ''
        if not model:
            return provider
        
        # Remove any existing provider prefix from model if it matches
        if '/' in model:
            model_parts = model.split('/', 1)
            if model_parts[0] == provider:
                # Already has matching provider prefix, return as-is
                return f"{provider}/{model_parts[1]}"
            # Nested model (e.g., "google/gemini"), keep as-is
            return f"{provider}/{model}"
        
        # Simple model name, add provider prefix
        return f"{provider}/{model}"
    
    @staticmethod
    def normalize_for_storage(provider: str, model: str) -> str:
        """
        Convert provider + model to storage format: "provider:model"
        
        This is the format used in database storage (capability_models, etc.).
        
        Args:
            provider: Provider name
            model: Model name (may contain slashes or colons for tags)
            
        Returns:
            Storage-compatible string: "provider:model"
            
        Examples:
            >>> ModelNameParser.normalize_for_storage("openrouter", "google/gemini-2.5-flash-image")
            'openrouter:google/gemini-2.5-flash-image'
            
            >>> ModelNameParser.normalize_for_storage("ollama", "gemma3:latest")
            'ollama:gemma3:latest'
        """
        if not provider:
            return model or ''
        if not model:
            return provider
        
        return f"{provider}:{model}"
    
    @staticmethod
    def normalize_for_display(provider: str, model: str) -> str:
        """
        Convert provider + model to display format: "provider model-name"
        
        This is the format used in UI display (space-separated).
        
        Args:
            provider: Provider name
            model: Model name
            
        Returns:
            Display-compatible string: "provider model-name"
            
        Examples:
            >>> ModelNameParser.normalize_for_display("openrouter", "google/gemini-2.5-flash-image")
            'openrouter google/gemini-2.5-flash-image'
        """
        if not provider:
            return model or ''
        if not model:
            return provider
        
        return f"{provider} {model}"
    
    @staticmethod
    def extract_provider_from_capability_model(capability_model: str) -> Optional[str]:
        """
        Extract provider from a capability_models entry, handling both formats.
        
        This is used as a fallback when default_providers is missing.
        
        Args:
            capability_model: Model string from capability_models (may be "provider:model" or just "model")
            
        Returns:
            Provider name if found, None otherwise
            
        Examples:
            >>> ModelNameParser.extract_provider_from_capability_model("openrouter:google/gemini-2.5-flash-image")
            'openrouter'
            
            >>> ModelNameParser.extract_provider_from_capability_model("google/gemini-2.5-flash-image")
            None
        """
        if not capability_model or not isinstance(capability_model, str):
            return None
        
        provider, _ = ModelNameParser.parse_provider_model(capability_model)
        return provider if provider else None
    
    @staticmethod
    def validate_provider_name(provider: str) -> bool:
        """
        Validate that a provider name is valid.
        
        Args:
            provider: Provider name to validate
            
        Returns:
            True if valid, False otherwise
        """
        if not provider or not isinstance(provider, str):
            return False
        
        provider = provider.strip().lower()
        
        # Check against known providers (case-insensitive)
        if provider in ModelNameParser.KNOWN_PROVIDERS:
            return True
        
        # Allow custom providers (alphanumeric + underscore, no spaces or special chars)
        if re.match(r'^[a-z0-9_]+$', provider):
            return True
        
        return False
    
    @staticmethod
    def preserve_tags(model: str) -> str:
        """
        Ensure model tags (like :latest, :free) are preserved.
        
        This is a no-op since tags are preserved by using split(':', 1)
        in parse_provider_model, but provides explicit documentation.
        
        Args:
            model: Model name that may contain tags
            
        Returns:
            Model name with tags preserved
        """
        return model


# Convenience functions for backward compatibility
def parse_provider_model(value: str) -> Tuple[str, str]:
    """Convenience function for parsing provider:model strings."""
    return ModelNameParser.parse_provider_model(value)


def normalize_for_litellm(provider: str, model: str) -> str:
    """Convenience function for normalizing to LiteLLM format."""
    return ModelNameParser.normalize_for_litellm(provider, model)


def normalize_for_storage(provider: str, model: str) -> str:
    """Convenience function for normalizing to storage format."""
    return ModelNameParser.normalize_for_storage(provider, model)


