"""
Provider-Specific Tool Adapters
Handles tool schema cleaning and validation for different providers.
"""

import json
import logging
from typing import Dict, Any, List
from langchain_core.messages import BaseMessage

logger = logging.getLogger(__name__)

class ProviderToolAdapter:
    """Base tool adapter for provider-agnostic tool handling."""
    
    name = "base"
    
    def clean_tool_schema(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        """Clean tool schema for this provider. Default: pass-through."""
        return schema
    
    def validate_tool_args(self, name: str, args: Dict[str, Any], schema: Dict[str, Any]) -> None:
        """Validate tool arguments for this provider. Default: no validation."""
        pass
    
    def prepare_messages(self, messages: List[BaseMessage]) -> List[BaseMessage]:
        """Prepare messages for this provider. Default: pass-through."""
        return messages

class GeminiAdapter(ProviderToolAdapter):
    """Gemini-specific tool adapter."""
    
    name = "gemini"
    REMOVED_KEYS = {"definitions", "$defs", "additionalProperties"}
    
    def clean_tool_schema(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        """Clean tool schema for Gemini compatibility."""
        # Deep copy to avoid mutating original
        s = json.loads(json.dumps(schema))
        
        def prune(obj):
            if isinstance(obj, dict):
                for key in list(obj.keys()):
                    if key in self.REMOVED_KEYS:
                        obj.pop(key, None)
                    else:
                        prune(obj[key])
            elif isinstance(obj, list):
                for item in obj:
                    prune(item)
        
        prune(s)
        
        # Gemini prefers additionalProperties: false for strict schemas
        if "parameters" in s and isinstance(s["parameters"], dict):
            if "additionalProperties" not in s["parameters"]:
                s["parameters"]["additionalProperties"] = False
        
        return s
    
    def validate_tool_args(self, name: str, args: Dict[str, Any], schema: Dict[str, Any]) -> None:
        """Validate tool arguments for Gemini."""
        if not args.get("query", "").strip():
            raise ValueError(f"Tool '{name}' requires a non-empty 'query' field")

class OpenAIAdapter(ProviderToolAdapter):
    """OpenAI-specific tool adapter."""
    
    name = "openai"
    
    def clean_tool_schema(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        """OpenAI usually handles standard JSON Schema well."""
        return schema
    
    def validate_tool_args(self, name: str, args: Dict[str, Any], schema: Dict[str, Any]) -> None:
        """Validate tool arguments for OpenAI."""
        # OpenAI is generally lenient, but we can add basic validation
        if "query" in args and not args["query"].strip():
            raise ValueError(f"Tool '{name}' requires a non-empty 'query' field")

class AnthropicAdapter(ProviderToolAdapter):
    """Anthropic-specific tool adapter."""
    
    name = "anthropic"
    
    def clean_tool_schema(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        """Clean tool schema for Anthropic compatibility."""
        # Anthropic uses function calling format
        if "type" in schema and schema["type"] == "function":
            return schema
        
        # Convert to Anthropic format if needed
        return {
            "type": "function",
            "name": schema.get("name", "unknown"),
            "description": schema.get("description", ""),
            "parameters": schema.get("parameters", {})
        }
    
    def validate_tool_args(self, name: str, args: Dict[str, Any], schema: Dict[str, Any]) -> None:
        """Validate tool arguments for Anthropic."""
        if "query" in args and not args["query"].strip():
            raise ValueError(f"Tool '{name}' requires a non-empty 'query' field")

class OllamaAdapter(ProviderToolAdapter):
    """Ollama-specific tool adapter with strict tool handling."""
    
    name = "ollama"
    
    def clean_tool_schema(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        """Clean tool schema for Ollama compatibility."""
        # Ollama supports tool calling but is model-dependent
        # Return the schema as-is but ensure it's properly formatted
        return schema
    
    def validate_tool_args(self, name: str, args: Dict[str, Any], schema: Dict[str, Any]) -> None:
        """Validate tool arguments for Ollama."""
        if "query" in args and not args["query"].strip():
            raise ValueError(f"Tool '{name}' requires a non-empty 'query' field")
    
    def prepare_messages(self, messages: List[BaseMessage]) -> List[BaseMessage]:
        """Prepare messages for Ollama with tool guidance."""
        from langchain_core.messages import SystemMessage
        
        # Add system guidance for tool use
        if messages and not isinstance(messages[0], SystemMessage):
            system_msg = SystemMessage(
                content="Only use tools that are explicitly listed. If no tools are listed, respond in natural language without calling any tools."
            )
            return [system_msg] + messages
        
        return messages
    
    def should_use_tools(self, tool_schemas: List[Dict[str, Any]]) -> bool:
        """Determine if tools should be used for this Ollama call."""
        # Only use tools if we have valid schemas
        return len(tool_schemas) > 0

class OpenRouterAdapter(ProviderToolAdapter):
    """
    OpenRouter-specific tool adapter with OpenAI function format.
    
    OpenRouter routes to multiple providers (Cerebras, DeepSeek, etc.) that require
    strict OpenAI tool format with explicit function wrapper.
    """
    
    name = "openrouter"
    
    def clean_tool_schema(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        """
        Wrap tool schema in OpenRouter/OpenAI format.
        
        OpenRouter expects:
        {
            "type": "function",
            "function": {
                "name": "...",
                "description": "...",
                "parameters": {...}
            }
        }
        
        LangChain's schemas are just the inner "function" object, so we wrap them.
        """
        return {
            "type": "function",
            "function": schema
        }

class HuggingFaceAdapter(ProviderToolAdapter):
    """HuggingFace-specific tool adapter (no native tool calling)."""
    
    name = "huggingface"
    
    def clean_tool_schema(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        """HuggingFace doesn't support native tool calling, return empty schema."""
        return {}
    
    def validate_tool_args(self, name: str, args: Dict[str, Any], schema: Dict[str, Any]) -> None:
        """HuggingFace tools are handled by the agent, not the model."""
        pass

# Provider adapter registry
ADAPTERS = {
    "gemini": GeminiAdapter(),
    "openai": OpenAIAdapter(),
    "azure": OpenAIAdapter(),  # Azure OpenAI uses same schema as OpenAI
    "anthropic": AnthropicAdapter(),
    "ollama": OllamaAdapter(),
    "openrouter": OpenRouterAdapter(),  # OpenRouter requires OpenAI function format
    "huggingface": HuggingFaceAdapter(),
    "vertex_ai": GeminiAdapter(),  # Vertex AI uses Gemini format
}

def get_provider_adapter(provider_key: str) -> ProviderToolAdapter:
    """Get the appropriate adapter for a provider."""
    return ADAPTERS.get(provider_key.lower(), ProviderToolAdapter())

def clean_tool_schema_for_provider(schema: Dict[str, Any], provider_key: str) -> Dict[str, Any]:
    """Clean a tool schema for a specific provider."""
    adapter = get_provider_adapter(provider_key)
    return adapter.clean_tool_schema(schema)

def validate_tool_args_for_provider(name: str, args: Dict[str, Any], schema: Dict[str, Any], provider_key: str) -> None:
    """Validate tool arguments for a specific provider."""
    adapter = get_provider_adapter(provider_key)
    adapter.validate_tool_args(name, args, schema)
