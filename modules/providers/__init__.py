# modules/providers/__init__.py

# Import key provider modules
try:
    from .factory import get_llm_client
    from .base import BaseLLMClient
    from .registry import ProviderRegistry
    from .capabilities import CapabilityCatalog
except ImportError as e:
    # Graceful fallback if dependencies aren't available
    pass
