# modules/providers/base.py

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
import logging

# We need these for LangGraph compatibility
try:
    from langchain_core.language_models import BaseLanguageModel
    from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage
except ImportError as e:
    # This is a critical dependency - we can't function without it
    raise ImportError(
        f"langchain_core is required for LangGraph integration: {e}\n"
        "Please install: pip install langchain-core langchain-openai langchain-google-genai langgraph"
    ) from e

logger = logging.getLogger(__name__)

class BaseLLMClient(ABC):
    """
    Abstract base for all LLM clients with LangGraph compatibility.
    """

    @abstractmethod
    def list_models(self) -> List[Dict[str, Any]]:
        """Discover locally‐installed or remote models."""
        ...

    @abstractmethod
    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Get detailed metadata for a specific model."""
        ...
    
    def get_model_context_window(self, model_name: str) -> Optional[int]:
        """
        Get the context window size for a specific model.
        
        This method should be overridden by providers that can fetch accurate
        context window information from their APIs (Ollama, OpenAI, etc.).
        
        Args:
            model_name: Model name to query
            
        Returns:
            Context window size in tokens, or None if unavailable
        """
        try:
            metadata = self.get_model_metadata(model_name)
            
            # Try common metadata keys
            if "context_window" in metadata:
                return metadata["context_window"]
            if "context_length" in metadata:
                return metadata["context_length"]
            if "max_context_length" in metadata:
                return metadata["max_context_length"]
            
            # Check nested model_info
            model_info = metadata.get("model_info", {})
            if "llama.context_length" in model_info:
                return model_info["llama.context_length"]
            
            # Check details section
            details = metadata.get("details", {})
            if "context_length" in details:
                return details["context_length"]
            
            return None
        except Exception as e:
            logger.warning(f"Failed to get context window for {model_name}: {e}")
            return None

    def _standardize_model_info(self, model_data: Dict[str, Any]) -> Dict[str, Any]:
        """Standardize model information across all providers."""
        from .capability_detector import CapabilityDetector
        
        # Extract base info
        model_info = {
            "name": model_data.get("name", ""),
            "display_name": model_data.get("display_name", model_data.get("name", "")),
            "provider": self.__class__.__name__.replace("Client", "").lower(),
            "capabilities": [],
            "input_types": [],
            "output_types": [],
            "metadata": {}
        }
        
        # Get capabilities from model data or detect dynamically
        if "capabilities" in model_data:
            capabilities = model_data["capabilities"]
        else:
            # Use capability detector to dynamically determine capabilities
            capabilities = CapabilityDetector.detect_capabilities(
                self.__class__.__name__.replace("Client", "").lower(),
                model_data.get("name", ""),
                model_data
            )
        
        # Standardize capability names
        standardized_capabilities = [
            CapabilityDetector.standardize_capability_name(cap) 
            for cap in capabilities
        ]
        model_info["capabilities"] = standardized_capabilities
        
        # Set input/output types based on capabilities
        input_types, output_types = CapabilityDetector.get_input_output_types(standardized_capabilities)
        model_info["input_types"] = input_types
        model_info["output_types"] = output_types
        
        # Add context capabilities using existing capability detection patterns
        context_caps = CapabilityDetector.detect_context_caps(
            self.__class__.__name__.replace("Client", "").lower(),
            model_data.get("name", ""),
            model_data
        )
        
        # Add context info to existing metadata
        model_info["context_caps"] = {
            "max_context": context_caps.max_context,
            "max_output": context_caps.max_output,
            "source": context_caps.source.value,
            "confidence": context_caps.confidence,
            "is_high_context": context_caps.is_high_context,
            "is_medium_context": context_caps.is_medium_context,
            "is_low_context": context_caps.is_low_context,
        }
        
        # Add feature restrictions to existing capabilities
        feature_restrictions = CapabilityDetector.get_feature_restrictions(context_caps)
        model_info["feature_restrictions"] = feature_restrictions
        
        # Add restriction warnings for UI display
        restriction_warnings = CapabilityDetector.get_restriction_warnings(context_caps)
        model_info["restriction_warnings"] = restriction_warnings
        
        # Preserve original metadata
        if "metadata" in model_data:
            model_info["metadata"] = model_data["metadata"]
        elif "description" in model_data:
            model_info["metadata"]["description"] = model_data["description"]
        
        # Preserve pricing data if available (from provider APIs like OpenRouter)
        if "pricing" in model_data:
            model_info["pricing"] = model_data["pricing"]
        
        # Preserve context/technical specifications
        if "context_length" in model_data:
            model_info["context_length"] = model_data["context_length"]
        
        # Preserve capability flags
        if "supports_function_calling" in model_data:
            model_info["supports_function_calling"] = model_data["supports_function_calling"]
        if "supports_streaming" in model_data:
            model_info["supports_streaming"] = model_data["supports_streaming"]
        
        # Preserve model classification info
        if "model_size" in model_data:
            model_info["model_size"] = model_data["model_size"]
        if "quantization" in model_data:
            model_info["quantization"] = model_data["quantization"]
        if "underlying_vendor" in model_data:
            model_info["underlying_vendor"] = model_data["underlying_vendor"]
        
        return model_info

    @abstractmethod
    def chat(self, messages: List[Dict[str, str]]) -> str:
        """Chat completion with a list of {role, content} messages."""
        ...

    @abstractmethod
    def embeddings(self, text: str) -> List[float]:
        """Return embedding vector for `text`."""
        ...
    
    def get_embedding_dimension(self, model_name: str) -> int:
        """Get the embedding dimension for a specific model by testing it."""
        # Test with a simple sentence to get actual embedding.
        # Do not swallow provider errors here; callers need the real root cause
        # (for example insufficient credits) rather than a synthetic "dimension unknown".
        test_text = "Test sentence for dimension detection."
        test_embedding = self.embeddings(test_text)

        if test_embedding and len(test_embedding) > 0:
            dimension = len(test_embedding)
            return dimension
        return None
    
    # NEW: LangGraph compatibility methods
    @abstractmethod
    def to_langchain_model(self, **kwargs) -> BaseLanguageModel:
        """Convert this client to a LangChain-compatible model."""
        ...
    
    def invoke_langchain(self, messages: List[BaseMessage], **kwargs) -> AIMessage:
        """Invoke the model with LangChain message format."""
        # Convert LangChain messages to provider format
        provider_messages = self._convert_langchain_messages(messages)
        
        # Use existing chat method
        response = self.chat(provider_messages)
        
        # Convert back to LangChain format
        return AIMessage(content=response)
    
    def _convert_langchain_messages(self, messages: List[BaseMessage]) -> List[Dict[str, str]]:
        """Convert LangChain messages to provider format."""
        converted = []
        for msg in messages:
            if isinstance(msg, HumanMessage):
                converted.append({"role": "user", "content": msg.content})
            elif isinstance(msg, AIMessage):
                converted.append({"role": "assistant", "content": msg.content})
            elif isinstance(msg, SystemMessage):
                converted.append({"role": "system", "content": msg.content})
        return converted
