import os
from typing import List, Dict, Any
from anthropic import Anthropic as _Anthropic

class Client:
    def __init__(
        self,
        api_key: str,
        endpoint: str = "https://api.anthropic.com/v1",
        chat_model: str = None,
        **kwargs: Any
    ):
        if not api_key:
            raise RuntimeError(f"Anthropic API key not set")
        self._client = _Anthropic(api_key=api_key, base_url=endpoint)
        self.chat_model = chat_model

    def chat(self, messages: List[Dict[str, str]]) -> str:
        # flatten messages into a prompt
        prompt = "\n\n".join(f"{m['role']}: {m['content']}" for m in messages)
        resp = self._client.completions.create(
            model=self.chat_model,
            prompt=prompt
        )
        return resp.completion

    def embeddings(self, text: str) -> List[float]:
        # Anthropics has no public embeddings endpoint yet
        return [0.0] * 1536

    def list_models(self) -> List[Dict[str, Any]]:
        """List available Anthropic models using the official SDK."""
        try:
            # Use the official Anthropic SDK to get live model list
            models_response = self._client.models.list()
            
            models = []
            for model in models_response.data:
                try:
                    # Extract model information from SDK response
                    model_info = {
                        "name": model.id,
                        "display_name": getattr(model, 'display_name', model.id),
                        "description": getattr(model, 'description', ''),
                        "capabilities": self._extract_capabilities(model),
                        "input_types": self._extract_input_types(model),
                        "output_types": ["text"],
                        "metadata": {
                            "context_length": getattr(model, 'context_length', None),
                            "max_tokens": getattr(model, 'max_tokens', None),
                            "created": getattr(model, 'created', None),
                            "owned_by": getattr(model, 'owned_by', 'anthropic')
                        }
                    }
                    
                    models.append(model_info)
                    
                except Exception as e:
                    logger.warning(f"Failed to process Anthropic model {getattr(model, 'id', 'unknown')}: {e}")
                    continue
            
            logger.info(f"Successfully listed {len(models)} Anthropic models using official SDK")
            return models
            
        except Exception as e:
            logger.error(f"Failed to list Anthropic models using SDK: {e}")
            # Fallback to static list if SDK fails
            return self._get_fallback_models()
    
    def _extract_capabilities(self, model) -> List[str]:
        """Extract capabilities from Anthropic model object."""
        capabilities = ["text_generation", "streaming"]
        
        # All Claude models support function calling and vision
        capabilities.extend(["function_calling", "vision"])
        
        # Add specific capabilities based on model name
        model_name = getattr(model, 'id', '').lower()
        if 'sonnet' in model_name:
            capabilities.append("reasoning")
        if 'opus' in model_name:
            capabilities.append("advanced_reasoning")
        if 'haiku' in model_name:
            capabilities.append("fast_generation")
        
        return capabilities
    
    def _extract_input_types(self, model) -> List[str]:
        """Extract input types from Anthropic model object."""
        # All Claude models support text and image input
        return ["text", "image"]
    
    def _get_fallback_models(self) -> List[Dict[str, Any]]:
        """Fallback static list if SDK fails."""
        return [
            {
                "name": "claude-3-5-sonnet-20241022",
                "display_name": "Claude 3.5 Sonnet",
                "description": "Anthropic's most capable model for complex tasks",
                "capabilities": ["text_generation", "function_calling", "vision", "streaming", "reasoning"],
                "input_types": ["text", "image"],
                "output_types": ["text"],
                "metadata": {
                    "context_length": 200000,
                    "max_tokens": 8192
                }
            },
            {
                "name": "claude-3-5-haiku-20241022",
                "display_name": "Claude 3.5 Haiku",
                "description": "Fast and efficient model for simple tasks",
                "capabilities": ["text_generation", "function_calling", "vision", "streaming", "fast_generation"],
                "input_types": ["text", "image"],
                "output_types": ["text"],
                "metadata": {
                    "context_length": 200000,
                    "max_tokens": 8192
                }
            },
            {
                "name": "claude-3-opus-20240229",
                "display_name": "Claude 3 Opus",
                "description": "Most powerful Claude 3 model for complex reasoning",
                "capabilities": ["text_generation", "function_calling", "vision", "streaming", "advanced_reasoning"],
                "input_types": ["text", "image"],
                "output_types": ["text"],
                "metadata": {
                    "context_length": 200000,
                    "max_tokens": 4096
                }
            },
            {
                "name": "claude-3-sonnet-20240229",
                "display_name": "Claude 3 Sonnet",
                "description": "Balanced performance and speed",
                "capabilities": ["text_generation", "function_calling", "vision", "streaming", "reasoning"],
                "input_types": ["text", "image"],
                "output_types": ["text"],
                "metadata": {
                    "context_length": 200000,
                    "max_tokens": 4096
                }
            },
            {
                "name": "claude-3-haiku-20240307",
                "display_name": "Claude 3 Haiku",
                "description": "Fastest Claude 3 model",
                "capabilities": ["text_generation", "function_calling", "vision", "streaming", "fast_generation"],
                "input_types": ["text", "image"],
                "output_types": ["text"],
                "metadata": {
                    "context_length": 200000,
                    "max_tokens": 4096
                }
            }
        ]

    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Get detailed metadata for a specific Anthropic model."""
        try:
            # Get from list_models for consistency
            models = self.list_models()
            for model in models:
                if model["name"] == model_name:
                    return model
            
            # Fallback for unknown models
            return {
                "name": model_name,
                "capabilities": ["text_generation", "function_calling", "vision"],
                "input_types": ["text", "image"],
                "output_types": ["text"]
            }
        except Exception as e:
            logger.error(f"Failed to get metadata for Anthropic model {model_name}: {e}")
            return {}
