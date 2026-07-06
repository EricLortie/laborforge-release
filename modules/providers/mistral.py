"""
Mistral AI Provider Implementation
Supports Mistral AI API for chat completion and embeddings.
"""

import logging
import requests
import json
from typing import Dict, Any, List, Optional
from modules.providers.base import BaseLLMClient

logger = logging.getLogger(__name__)

class Client(BaseLLMClient):
    """Mistral AI client for chat completion and embeddings."""
    
    def __init__(self, api_key: str, endpoint: str = "https://api.mistral.ai/v1", 
                 chat_model: Optional[str] = None, embedding_model: Optional[str] = None,
                 custom_config: Optional[Dict[str, Any]] = None):
        """Initialize Mistral AI client."""
        self.api_key = api_key
        self.endpoint = endpoint.rstrip('/')
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self.custom_config = custom_config or {}
        
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        
        logger.info(f"Initialized Mistral AI client with endpoint: {endpoint}")
    
    def list_models(self) -> List[Dict[str, Any]]:
        """List available models from Mistral AI."""
        try:
            response = requests.get(
                f"{self.endpoint}/models",
                headers=self.headers,
                timeout=30
            )
            
            if response.status_code == 200:
                data = response.json()
                models = []
                for model in data.get("data", []):
                    models.append({
                        "id": model.get("id"),
                        "name": model.get("name"),
                        "object": model.get("object"),
                        "created": model.get("created"),
                        "owned_by": model.get("owned_by")
                    })
                return models
            else:
                logger.error(f"Mistral AI models error: {response.status_code} - {response.text}")
                return []
                
        except Exception as e:
            logger.error(f"Failed to list Mistral models: {e}")
            return []

    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Get detailed metadata for a specific Mistral model."""
        try:
            # Mistral API doesn't provide detailed model metadata
            # Return basic info based on model name
            return {
                "name": model_name,
                "capabilities": ["text_generation", "function_calling"],
                "input_types": ["text"],
                "output_types": ["text"]
            }
        except Exception as e:
            logger.error(f"Failed to get metadata for Mistral model {model_name}: {e}")
            return {}
    
    def chat(self, messages: List[Dict[str, str]]) -> str:
        """Chat completion using Mistral AI API."""
        try:
            payload = {
                "model": self.chat_model,
                "messages": messages,
                "max_tokens": self.custom_config.get("max_tokens", 1000),
                "temperature": self.custom_config.get("temperature", 0.7),
                "top_p": self.custom_config.get("top_p", 1.0),
                "stream": False
            }
            
            response = requests.post(
                f"{self.endpoint}/chat/completions",
                headers=self.headers,
                json=payload,
                timeout=30
            )
            
            if response.status_code == 200:
                result = response.json()
                return result.get("choices", [{}])[0].get("message", {}).get("content", "")
            else:
                logger.error(f"Mistral AI API error: {response.status_code} - {response.text}")
                return f"Error: {response.status_code} - {response.text}"
                
        except Exception as e:
            logger.error(f"Error in Mistral AI chat completion: {e}")
            return f"Error: {str(e)}"
    
    def embeddings(self, text: str) -> List[float]:
        """Get embeddings using Mistral AI."""
        try:
            payload = {
                "model": self.embedding_model,
                "input": text
            }
            
            response = requests.post(
                f"{self.endpoint}/embeddings",
                headers=self.headers,
                json=payload,
                timeout=30
            )
            
            if response.status_code == 200:
                result = response.json()
                embeddings = result.get("data", [])
                if embeddings:
                    return embeddings[0].get("embedding", [])
                return []
            else:
                logger.error(f"Mistral AI embeddings error: {response.status_code} - {response.text}")
                return []
                
        except Exception as e:
            logger.error(f"Error in Mistral AI embeddings: {e}")
            return [] 