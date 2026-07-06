import os
from typing import List, Dict, Any
from openai import OpenAI as _OpenAI
from langchain_openai import ChatOpenAI
from langchain_core.language_models import BaseLanguageModel
from modules.providers.base import BaseLLMClient
import logging

logger = logging.getLogger(__name__)

class Client(BaseLLMClient):
    def __init__(
        self,
        api_key: str,
        endpoint: str = "https://api.openai.com/v1",
        chat_model: str = None,
        embedding_model: str | None = None,
        **kwargs: Any
    ):
        if not api_key:
            raise RuntimeError(f"OpenAI API key not set")
        self._client = _OpenAI(api_key=api_key, base_url=endpoint)
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self.custom_config = kwargs

    def list_models(self) -> List[Dict[str, Any]]:
        """List available OpenAI models with dynamic capability detection."""
        try:
            models = []
            response = self._client.models.list()
            
            for model in response.data:
                try:
                    # Use the data already available in the model object
                    # No need for individual API calls - this is much faster
                    
                    # Extract capabilities from model metadata if available
                    capabilities = []
                    if hasattr(model, 'capabilities') and model.capabilities:
                        if getattr(model.capabilities, 'vision', False):
                            capabilities.append('vision')
                        if getattr(model.capabilities, 'function_calling', False):
                            capabilities.append('function_calling')
                        if getattr(model.capabilities, 'streaming', False):
                            capabilities.append('streaming')
                    
                    # Infer capabilities from model type and name
                    if 'gpt' in model.id.lower():
                        capabilities.append('text_generation')
                        if '4' in model.id.lower():
                            capabilities.append('vision')  # GPT-4 models support vision
                        if 'o' in model.id.lower():
                            capabilities.append('vision')  # GPT-4o models support vision
                    if 'text-embedding' in model.id.lower():
                        capabilities.append('embeddings')
                    if 'dall-e' in model.id.lower():
                        capabilities.append('image_generation')
                    if 'whisper' in model.id.lower():
                        capabilities.append('audio_transcription')
                    if 'tts' in model.id.lower():
                        capabilities.append('text_to_speech')
                    
                    # Add streaming capability for chat models
                    if 'gpt' in model.id.lower() and 'embedding' not in model.id.lower():
                        capabilities.append('streaming')
                    
                    model_info = {
                        "name": model.id,
                        "display_name": model.id.replace("gpt-", "GPT-").replace("text-embedding-", "Embedding-"),
                        "capabilities": capabilities,
                        "metadata": {
                            "created": getattr(model, 'created', None),
                            "owned_by": getattr(model, 'owned_by', None),
                            "permission": getattr(model, 'permission', None),
                            "root": getattr(model, 'root', None),
                            "parent": getattr(model, 'parent', None)
                        }
                    }
                    
                    # Use base class standardization
                    models.append(self._standardize_model_info(model_info))
                    
                except Exception as e:
                    logger.warning(f"Failed to process model {model.id}: {e}")
                    continue
            
            logger.info(f"Successfully listed {len(models)} OpenAI models using bulk data")
            return models
            
        except Exception as e:
            logger.error(f"Failed to list OpenAI models: {e}")
            # Return empty list instead of hardcoded fallbacks
            return []

    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Get detailed metadata for a specific OpenAI model."""
        try:
            model_details = self._client.models.retrieve(model_name)
            return {
                "name": model_details.id,
                "created": getattr(model_details, 'created', None),
                "owned_by": getattr(model_details, 'owned_by', None),
                "permission": getattr(model_details, 'permission', None),
                "root": getattr(model_details, 'root', None),
                "parent": getattr(model_details, 'parent', None),
                "capabilities": getattr(model_details, 'capabilities', {})
            }
        except Exception as e:
            logger.error(f"Failed to get metadata for model {model_name}: {e}")
            return {}

    def chat(self, messages: List[Dict[str, str]]) -> str:
        # messages = [{"role":"system","content":...}, ...]
        resp = self._client.chat.completions.create(
            model=self.chat_model,
            messages=messages
        )
        return resp.choices[0].message.content

    def embeddings(self, text: str) -> List[float]:
        if not self.embedding_model:
            raise RuntimeError("No embedding_model configured for OpenAI")
        resp = self._client.embeddings.create(
            input=[text],
            model=self.embedding_model
        )
        return resp.data[0].embedding
    
    def to_langchain_model(self, **kwargs) -> BaseLanguageModel:
        """Return a LangChain chat model — delegated through LiteLLM.

        Returning a raw `ChatOpenAI` here would bypass `litellm.completion`
        and therefore the unified cost callback, silently losing per-call
        cost rows for any caller that holds an `OpenAIClient` directly
        (rather than going through `LiteLLMUnifiedProvider` via the
        factory). Delegation guarantees the cost callback fires regardless
        of how the client was instantiated, with the right ecosystem
        attribution drawn from the active `call_context`.
        """
        from modules.providers.litellm_cost_callback import langchain_chat_via_litellm
        kwargs.setdefault("model", self.chat_model)
        return langchain_chat_via_litellm("openai", **kwargs)

    def get_voices(self) -> List[Dict[str, Any]]:
        """
        Get available TTS voices from OpenAI.
        
        OpenAI provides a fixed set of 6 voices with no API to list them dynamically.
        This returns the static list of available voices for UI selection.
        
        Returns:
            List of voice information dictionaries with voice_id, name, description, and category.
        """
        return [
            {
                "voice_id": "alloy",
                "name": "Alloy",
                "description": "Neutral and balanced voice suitable for most applications",
                "category": "standard",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "echo",
                "name": "Echo",
                "description": "Male, confident voice with a clear tone",
                "category": "standard",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "fable",
                "name": "Fable",
                "description": "British accent, expressive and storytelling",
                "category": "standard",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "onyx",
                "name": "Onyx",
                "description": "Deep, authoritative voice with gravitas",
                "category": "standard",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "nova",
                "name": "Nova",
                "description": "Energetic, youthful voice with enthusiasm",
                "category": "standard",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "shimmer",
                "name": "Shimmer",
                "description": "Soft, friendly voice with warmth",
                "category": "standard",
                "preview_url": None,
                "free_users_allowed": False,
            },
        ]
