"""
Google Gemini Provider - Direct API Integration
Handles integration with Google's Gemini models using the new google-genai SDK.
Bypasses LangChain wrapper to avoid finish_reason compatibility issues.
"""

import os
import logging
import json
from typing import List, Dict, Any, Optional, Iterator, Union
# Make LangChain import conditional to avoid import errors when the package isn't available
try:
    from langchain_google_genai import ChatGoogleGenerativeAI
    LANGCHAIN_AVAILABLE = True
except ImportError:
    LANGCHAIN_AVAILABLE = False
    ChatGoogleGenerativeAI = None

from langchain_core.language_models import BaseLanguageModel
from modules.providers.base import BaseLLMClient

logger = logging.getLogger(__name__)

class Client(BaseLLMClient):
    """Google Gemini LLM client using direct API integration."""
    
    def __init__(self, api_key: str = None, timeout: float = 300.0):
        """Initialize Gemini client."""
        self.api_key = api_key or os.getenv("GOOGLE_API_KEY")
        if not self.api_key:
            raise ValueError("Google API key is required. Set GOOGLE_API_KEY environment variable.")
        
        # Initialize the new Google GenAI client
        try:
            from google import genai
            # Create client instance (this is the correct pattern)
            self._client = genai.Client(api_key=self.api_key)
            logger.info("[OK] Initialized Google Gemini client (New GenAI SDK)")
        except ImportError as e:
            logger.error("[ERROR] google.genai package not available: %s", e)
            raise ImportError("google.genai package not available. Install with: pip install google-genai")
        
        self.timeout = timeout
    
    def list_models(self) -> List[Dict[str, Any]]:
        """List available Gemini models using the new GenAI SDK."""
        try:
            # Use the client instance we created in __init__
            if not hasattr(self, '_client'):
                logger.error("Google GenAI client not initialized")
                return []
            
            # List models using the correct SDK pattern
            logger.info("Using client.models.list() to discover models")
            models_response = list(self._client.models.list())
            
            if not models_response:
                logger.warning("No models returned from Google GenAI API")
                return []
            
            # Convert to expected format
            models = []
            for model in models_response:
                try:
                    # Extract model information
                    # Strip 'models/' prefix from model name for LiteLLM compatibility
                    model_name = model.name
                    if model_name.startswith("models/"):
                        model_name = model_name[7:]  # Remove "models/" prefix
                    
                    model_info = {
                        "name": model_name,
                        "display_name": getattr(model, 'display_name', model_name),
                        "description": getattr(model, 'description', ''),
                        "capabilities": self._extract_capabilities(model),
                        "input_types": self._extract_input_types(model),
                        "output_types": self._extract_output_types(model),
                        "metadata": {
                            "description": getattr(model, 'description', ''),
                            "supported_actions": getattr(model, 'supported_actions', []),
                            "input_token_limit": getattr(model, 'input_token_limit', None),
                            "output_token_limit": getattr(model, 'output_token_limit', None)
                        }
                    }
                    
                    # Use base class standardization for consistent format
                    models.append(self._standardize_model_info(model_info))
                    
                except Exception as e:
                    logger.warning(f"Failed to process model {getattr(model, 'name', 'unknown')}: {e}")
                    continue
            
            logger.info(f"Successfully listed {len(models)} Gemini models using new GenAI SDK")
            return models
            
        except Exception as e:
            logger.error(f"❌ Failed to fetch Gemini models from API: {e}")
            return []
    
    def _extract_capabilities(self, model) -> List[str]:
        """
        Extract capabilities from model object.
        
        Uses hybrid approach:
        1. Curated capability data (most reliable)
        2. Provider API metadata (if available)
        3. Heuristic inference (fallback)
        """
        capabilities = []
        try:
            model_name = getattr(model, 'name', '')
            
            # Strip 'models/' prefix for capability lookup
            clean_model_name = model_name
            if clean_model_name.startswith("models/"):
                clean_model_name = clean_model_name[7:]
            
            # Use CapabilityDataManager for reliable detection
            try:
                from modules.providers.capability_data import get_capability_manager
                
                cap_manager = get_capability_manager()
                capability_info = cap_manager.get_model_capabilities(
                    provider="gemini",
                    model_name=clean_model_name,
                    provider_api_data=None  # Will use curated + pattern matching
                )
                
                # Convert capability info to list format
                capabilities.append("text_generation")  # All models do text generation
                
                if capability_info.supports_function_calling:
                    capabilities.append("function_calling")
                    capabilities.append("tool_calling")
                
                if capability_info.supports_streaming:
                    capabilities.append("streaming")
                
                if capability_info.supports_vision:
                    capabilities.append("vision")
                
                if capability_info.supports_audio:
                    capabilities.append("audio")
                
                logger.info(
                    f"Using {capability_info.source} capabilities for {clean_model_name}: {capabilities}"
                )
                
            except Exception as cap_error:
                logger.warning(f"Capability manager failed for {model_name}, falling back to heuristics: {cap_error}")
                
                # Infer from model name FIRST (to detect embedding models early)
                model_name_lower = model_name.lower()
                is_embedding_model = 'embedding' in model_name_lower or 'embed' in model_name_lower
                
                # Embedding models should NOT have text_generation capability
                if is_embedding_model:
                    capabilities.append("embeddings")
                    capabilities.append("embedding")  # Add both variants
                else:
                    # Non-embedding models get text_generation
                    capabilities.append("text_generation")
                
                # Check for specific capabilities based on supported_actions
                if hasattr(model, 'supported_actions'):
                    actions = model.supported_actions
                    if hasattr(actions, '__iter__'):
                        if "generateContent" in actions:
                            if not is_embedding_model:
                                capabilities.append("content_generation")
                        if "embedContent" in actions:
                            capabilities.append("embeddings")
                            capabilities.append("embedding")
                
                # Additional capabilities for non-embedding models
                if not is_embedding_model and 'gemini' in model_name_lower:
                    if 'pro' in model_name_lower or 'ultra' in model_name_lower:
                        capabilities.append("vision")
                    if 'flash' in model_name_lower:
                        capabilities.append("fast_generation")
                    
                    # Pattern matching: gemini-* supports function calling, gemma-* does not
                    if 'gemini-' in model_name_lower:
                        capabilities.append("function_calling")
                        capabilities.append("tool_calling")
                
                # Image generation models (Imagen)
                if 'imagen' in model_name_lower or 'image-generation' in model_name_lower:
                    capabilities.append("image_generation")
                    capabilities.append("text-to-image")
                    if "text_generation" in capabilities:
                        capabilities.remove("text_generation")  # Imagen doesn't do text generation
                
                # Streaming
                if 'gemini' in model_name_lower and 'embedding' not in model_name_lower and 'imagen' not in model_name_lower:
                    capabilities.append("streaming")
            
        except Exception as e:
            logger.warning(f"Could not extract capabilities from model {getattr(model, 'name', 'unknown')}: {e}")
        
        return capabilities
    
    def _extract_input_types(self, model) -> List[str]:
        """Extract input types from model object."""
        try:
            if hasattr(model, 'input_content_types'):
                types = model.input_content_types
                if hasattr(types, '__iter__'):
                    return list(types)
            # Default to text input if we can't determine
            return ["text"]
        except Exception:
            return ["text"]
    
    def _extract_output_types(self, model) -> List[str]:
        """Extract output types from model object."""
        try:
            if hasattr(model, 'output_content_types'):
                types = model.output_content_types
                if hasattr(types, '__iter__'):
                    return list(types)
            
            # Check model name for image generation
            model_name = getattr(model, 'name', '').lower()
            if 'imagen' in model_name or 'image-generation' in model_name:
                return ["image"]
            
            # Default to text output if we can't determine
            return ["text"]
        except Exception:
            return ["text"]
    
    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Get detailed metadata for a specific Gemini model using the new GenAI SDK."""
        try:
            # Use the client instance we created in __init__
            if not hasattr(self, '_client'):
                logger.error("Google GenAI client not initialized")
                return {}
            
            # Get model using the correct SDK pattern
            logger.info(f"Using client.models.get() for model: {model_name}")
            model = self._client.models.get(model=model_name)
            
            # Extract metadata in the same format as other providers
            metadata = {
                "name": model.name,
                "display_name": getattr(model, 'display_name', model.name),
                "description": getattr(model, 'description', ''),
                "capabilities": self._extract_capabilities(model),
                "input_types": self._extract_input_types(model),
                "output_types": self._extract_output_types(model),
                "metadata": {
                    "description": getattr(model, 'description', ''),
                    "supported_actions": getattr(model, 'supported_actions', []),
                    "input_token_limit": getattr(model, 'input_token_limit', None),
                    "output_token_limit": getattr(model, 'output_token_limit', None)
                }
            }
            
            # Use base class standardization for consistent format
            return self._standardize_model_info(metadata)
            
        except Exception as e:
            logger.error(f"❌ Failed to get model metadata for {model_name}: {e}")
            return {}
    
    def chat(self, messages: List[Dict[str, str]], model: Optional[str] = None, temperature: float = 1.0, max_tokens: Optional[int] = None, stream: bool = False) -> Union[str, Iterator[str]]:
        """
        Send a chat completion request to Gemini using direct API.
        """
        if not model:
            raise ValueError("Model name is required for Gemini API calls")
        
        # Convert messages to Gemini format
        gemini_messages = self._convert_messages_to_gemini_format(messages)
        
        logger.info(f"Gemini chat request to model {model} with {len(messages)} messages (timeout: {self.timeout}s)")
        
        try:
            if stream:
                return self._chat_stream(gemini_messages, model, temperature, max_tokens, self.timeout)
            else:
                return self._chat_sync(gemini_messages, model, temperature, max_tokens, self.timeout)
        except Exception as e:
            logger.error(f"Gemini chat request failed: {e}")
            raise RuntimeError(f"Gemini request failed: {str(e)}")
    
    def _convert_messages_to_gemini_format(self, messages: List[Dict[str, str]]) -> List[Dict[str, Any]]:
        """Convert standard message format to Gemini format."""
        gemini_messages = []
        
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            
            # Convert role names to Gemini format
            if role == "user":
                gemini_role = "user"
            elif role == "assistant":
                gemini_role = "model"
            elif role == "system":
                # Gemini doesn't have system messages, prepend to first user message
                if gemini_messages and gemini_messages[0]["role"] == "user":
                    gemini_messages[0]["parts"][0]["text"] = f"System: {content}\n\n{gemini_messages[0]['parts'][0]['text']}"
                else:
                    # If no user message yet, create one with system content
                    gemini_messages.append({
                        "role": "user",
                        "parts": [{"text": f"System: {content}"}]
                    })
                continue
            else:
                gemini_role = "user"  # Default to user
            
            gemini_messages.append({
                "role": gemini_role,
                "parts": [{"text": content}]
            })
        
        return gemini_messages
    
    def _chat_sync(self, messages: List[Dict[str, Any]], model: str, temperature: float, max_tokens: Optional[int], timeout: float) -> str:
        """Synchronous chat request using the new GenAI SDK."""
        try:
            # Use the client instance we created in __init__
            if not hasattr(self, '_client'):
                raise RuntimeError("Google GenAI client not initialized")
            
            # Convert messages to the format expected by Google GenAI
            formatted_messages = []
            for msg in messages:
                if msg.get("role") == "user":
                    formatted_messages.append({"role": "user", "parts": [{"text": msg.get("content", "")}]})
                elif msg.get("role") == "assistant":
                    formatted_messages.append({"role": "model", "parts": [{"text": msg.get("content", "")}]})
                elif msg.get("role") == "system":
                    # System messages are typically prepended to first user message
                    continue
            
            # Generate response using the correct SDK pattern
            from google.genai import types
            response = self._client.models.generate_content(
                model=model,
                contents=formatted_messages,
                config=types.GenerateContentConfig(
                    temperature=temperature,
                    max_output_tokens=max_tokens
                )
            )
            
            return response.text
            
        except Exception as e:
            logger.error(f"❌ Chat request failed: {e}")
            raise
    
    def _chat_stream(self, messages: List[Dict[str, Any]], model: str, temperature: float, max_tokens: Optional[int], timeout: float) -> Iterator[str]:
        """Streaming chat request using the new GenAI SDK."""
        try:
            # Use the client instance we created in __init__
            if not hasattr(self, '_client'):
                raise RuntimeError("Google GenAI client not initialized")
            
            # For streaming, use the chat session pattern
            chat = self._client.chats.create(model=model)
            
            # Convert messages to the format expected by Google GenAI
            formatted_messages = []
            for msg in messages:
                if msg.get("role") == "user":
                    formatted_messages.append({"role": "user", "parts": [{"text": msg.get("content", "")}]})
                elif msg.get("role") == "assistant":
                    formatted_messages.append({"role": "model", "parts": [{"text": msg.get("content", "")}]})
                elif msg.get("role") == "system":
                    # System messages are typically prepended to first user message
                    continue
            
            # Send messages and get streaming response
            # Note: The new SDK may handle streaming differently
            # For now, we'll use the non-streaming approach and yield character by character
            response = chat.send_message(formatted_messages[-1]["parts"][0]["text"])
            text = response.text
            
            # Simulate streaming by yielding character by character
            for char in text:
                yield char
                    
        except Exception as e:
            logger.error(f"❌ Streaming chat request failed: {e}")
            raise
    
    def embeddings(self, text: str, model: Optional[str] = None) -> List[float]:
        """Generate embeddings using the new GenAI SDK."""
        if not model:
            raise ValueError("Model name is required for Gemini embeddings")
        
        try:
            # Use the client instance we created in __init__
            if not hasattr(self, '_client'):
                raise RuntimeError("Google GenAI client not initialized")
            
            # Generate embedding using the correct SDK pattern
            response = self._client.models.embed_content(
                model=model,
                contents=text
            )
            
            # Extract embedding values from response
            if hasattr(response, 'embeddings') and response.embeddings:
                return response.embeddings[0].values
            else:
                raise RuntimeError("No embedding returned from Google GenAI API")
            
        except Exception as e:
            logger.error(f"❌ Embedding generation failed: {e}")
            raise
    
    def test_connection(self) -> Dict[str, Any]:
        """Test the connection to Gemini API."""
        try:
            # Try to list models as a connection test
            models = self.list_models()
            
            return {
                "success": True,
                "message": f"Successfully connected to Gemini API. Found {len(models)} models.",
                "models_count": len(models),
                "available_models": [model["name"] for model in models[:5]]  # First 5 models
            }
            
        except Exception as e:
            logger.error(f"Gemini connection test failed: {e}")
            return {
                "success": False,
                "message": f"Failed to connect to Gemini API: {str(e)}",
                "error": str(e)
            } 

    def to_langchain_model(self, **kwargs) -> BaseLanguageModel:
        """Return a LangChain chat model — delegated through LiteLLM.

        Returning a raw `ChatGoogleGenerativeAI` here would bypass
        `litellm.completion` and the unified cost callback. Delegation
        ensures every Gemini chat invocation produces a
        `UnifiedCostRecord` with the right ecosystem attribution.
        """
        if "model" not in kwargs:
            raise ValueError("Model name is required for LangChain model conversion")
        from modules.providers.litellm_cost_callback import langchain_chat_via_litellm
        return langchain_chat_via_litellm("gemini", **kwargs)