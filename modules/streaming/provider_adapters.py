"""
Unified Provider Streaming Adapters

Provides standardized streaming adapters for all providers while preserving
tool usage, ecosystem prompts, and LangChain community scalability.
"""

import logging
import json
from typing import Dict, Any, Optional, List, Iterator
from abc import ABC, abstractmethod
from datetime import datetime

from modules.streaming.unified_state import ChunkType, UnifiedStreamingState

logger = logging.getLogger(__name__)

class BaseStreamingAdapter(ABC):
    """Base adapter for provider-specific streaming formats."""
    
    def __init__(self, provider: str):
        self.provider = provider
    
    @abstractmethod
    def standardize_chunk(self, raw_chunk: Any) -> Dict[str, Any]:
        """Convert provider-specific chunk to unified format."""
        pass
    
    @abstractmethod
    def extract_tool_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract tool calls from provider-specific chunks."""
        pass
    
    @abstractmethod
    def extract_function_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract function calls from provider-specific chunks."""
        pass
    
    def process_stream(self, raw_stream: Iterator[Any]) -> Iterator[Dict[str, Any]]:
        """Process raw stream and yield standardized chunks."""
        for raw_chunk in raw_stream:
            try:
                standardized_chunk = self.standardize_chunk(raw_chunk)
                if standardized_chunk:
                    yield standardized_chunk
            except Exception as e:
                logger.error(f"Error processing chunk from {self.provider}: {e}")
                yield {
                    'type': ChunkType.ERROR.value,
                    'error': str(e),
                    'provider': self.provider,
                    'timestamp': datetime.now().isoformat()
                }

class OpenAIStreamingAdapter(BaseStreamingAdapter):
    """Adapter for OpenAI streaming format."""
    
    def standardize_chunk(self, raw_chunk: Any) -> Dict[str, Any]:
        """Convert OpenAI delta format to unified format."""
        if isinstance(raw_chunk, dict):
            # Handle OpenAI delta format
            if 'choices' in raw_chunk and raw_chunk['choices']:
                choice = raw_chunk['choices'][0]
                
                # Handle content delta
                if 'delta' in choice and 'content' in choice['delta']:
                    content = choice['delta']['content']
                    if content:
                        return {
                            'type': ChunkType.CONTENT.value,
                            'content': content,
                            'provider': self.provider,
                            'timestamp': datetime.now().isoformat()
                        }
                
                # Handle tool calls
                if 'delta' in choice and 'tool_calls' in choice['delta']:
                    tool_calls = choice['delta']['tool_calls']
                    if tool_calls:
                        return {
                            'type': ChunkType.TOOL_CALL.value,
                            'tool_calls': tool_calls,
                            'provider': self.provider,
                            'timestamp': datetime.now().isoformat()
                        }
                
                # Handle function calls
                if 'delta' in choice and 'function_call' in choice['delta']:
                    function_call = choice['delta']['function_call']
                    if function_call:
                        return {
                            'type': ChunkType.FUNCTION_CALL.value,
                            'function_call': function_call,
                            'provider': self.provider,
                            'timestamp': datetime.now().isoformat()
                        }
        
        # Handle string chunks
        elif isinstance(raw_chunk, str):
            return {
                'type': ChunkType.CONTENT.value,
                'content': raw_chunk,
                'provider': self.provider,
                'timestamp': datetime.now().isoformat()
            }
        
        return None
    
    def extract_tool_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract tool calls from OpenAI chunks."""
        tool_calls = []
        for chunk in chunks:
            if isinstance(chunk, dict) and 'choices' in chunk:
                choice = chunk['choices'][0]
                if 'delta' in choice and 'tool_calls' in choice['delta']:
                    tool_calls.extend(choice['delta']['tool_calls'])
        return tool_calls
    
    def extract_function_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract function calls from OpenAI chunks."""
        function_calls = []
        for chunk in chunks:
            if isinstance(chunk, dict) and 'choices' in chunk:
                choice = chunk['choices'][0]
                if 'delta' in choice and 'function_call' in choice['delta']:
                    function_calls.append(choice['delta']['function_call'])
        return function_calls

class AnthropicStreamingAdapter(BaseStreamingAdapter):
    """Adapter for Anthropic streaming format."""
    
    def standardize_chunk(self, raw_chunk: Any) -> Dict[str, Any]:
        """Convert Anthropic content format to unified format."""
        if isinstance(raw_chunk, dict):
            # Handle Anthropic content format
            if 'type' in raw_chunk:
                chunk_type = raw_chunk['type']
                
                if chunk_type == 'content_block_delta':
                    delta = raw_chunk.get('delta', {})
                    if 'text' in delta:
                        return {
                            'type': ChunkType.CONTENT.value,
                            'content': delta['text'],
                            'provider': self.provider,
                            'timestamp': datetime.now().isoformat()
                        }
                
                elif chunk_type == 'tool_use':
                    tool_use = raw_chunk.get('tool_use', {})
                    return {
                        'type': ChunkType.TOOL_CALL.value,
                        'tool_call': tool_use,
                        'provider': self.provider,
                        'timestamp': datetime.now().isoformat()
                    }
        
        return None
    
    def extract_tool_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract tool calls from Anthropic chunks."""
        tool_calls = []
        for chunk in chunks:
            if isinstance(chunk, dict) and chunk.get('type') == 'tool_use':
                tool_calls.append(chunk.get('tool_use', {}))
        return tool_calls
    
    def extract_function_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract function calls from Anthropic chunks (same as tool calls)."""
        return self.extract_tool_calls(chunks)

class GeminiStreamingAdapter(BaseStreamingAdapter):
    """Adapter for Google Gemini streaming format."""
    
    def standardize_chunk(self, raw_chunk: Any) -> Dict[str, Any]:
        """Convert Gemini response format to unified format."""
        if isinstance(raw_chunk, dict):
            # Handle Gemini response format
            if 'candidates' in raw_chunk and raw_chunk['candidates']:
                candidate = raw_chunk['candidates'][0]
                
                if 'content' in candidate and candidate['content']:
                    parts = candidate['content'].get('parts', [])
                    for part in parts:
                        if 'text' in part:
                            return {
                                'type': ChunkType.CONTENT.value,
                                'content': part['text'],
                                'provider': self.provider,
                                'timestamp': datetime.now().isoformat()
                            }
                
                # Handle function calls
                if 'functionCall' in candidate:
                    return {
                        'type': ChunkType.FUNCTION_CALL.value,
                        'function_call': candidate['functionCall'],
                        'provider': self.provider,
                        'timestamp': datetime.now().isoformat()
                    }
        
        return None
    
    def extract_tool_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract tool calls from Gemini chunks."""
        tool_calls = []
        for chunk in chunks:
            if isinstance(chunk, dict) and 'candidates' in chunk:
                candidate = chunk['candidates'][0]
                if 'functionCall' in candidate:
                    tool_calls.append(candidate['functionCall'])
        return tool_calls
    
    def extract_function_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract function calls from Gemini chunks."""
        return self.extract_tool_calls(chunks)

class OllamaStreamingAdapter(BaseStreamingAdapter):
    """Adapter for Ollama streaming format."""
    
    def standardize_chunk(self, raw_chunk: Any) -> Dict[str, Any]:
        """Convert Ollama simple format to unified format."""
        if isinstance(raw_chunk, str):
            # Handle Ollama simple text format
            return {
                'type': ChunkType.CONTENT.value,
                'content': raw_chunk,
                'provider': self.provider,
                'timestamp': datetime.now().isoformat()
            }
        
        elif isinstance(raw_chunk, dict):
            # Handle Ollama JSON format
            if 'response' in raw_chunk:
                return {
                    'type': ChunkType.CONTENT.value,
                    'content': raw_chunk['response'],
                    'provider': self.provider,
                    'timestamp': datetime.now().isoformat()
                }
            
            # Handle tool calls
            if 'tool_calls' in raw_chunk:
                return {
                    'type': ChunkType.TOOL_CALL.value,
                    'tool_calls': raw_chunk['tool_calls'],
                    'provider': self.provider,
                    'timestamp': datetime.now().isoformat()
                }
        
        return None
    
    def extract_tool_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract tool calls from Ollama chunks."""
        tool_calls = []
        for chunk in chunks:
            if isinstance(chunk, dict) and 'tool_calls' in chunk:
                tool_calls.extend(chunk['tool_calls'])
        return tool_calls
    
    def extract_function_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract function calls from Ollama chunks."""
        return self.extract_tool_calls(chunks)

class LangChainStreamingAdapter(BaseStreamingAdapter):
    """Adapter for LangChain streaming format with tool integration."""
    
    def __init__(self, provider: str, tool_configs: List[Dict[str, Any]] = None):
        super().__init__(provider)
        self.tool_configs = tool_configs or []
        self.intermediate_steps = []
    
    def standardize_chunk(self, raw_chunk: Any) -> Dict[str, Any]:
        """Convert LangChain streaming format to unified format."""
        if isinstance(raw_chunk, dict):
            chunk_type = raw_chunk.get('type', 'content')
            
            if chunk_type == 'content':
                return {
                    'type': ChunkType.CONTENT.value,
                    'content': raw_chunk.get('content', ''),
                    'provider': self.provider,
                    'timestamp': datetime.now().isoformat()
                }
            
            elif chunk_type == 'tool_usage':
                return {
                    'type': ChunkType.TOOL_USAGE.value,
                    'tool': raw_chunk.get('tool', ''),
                    'tool_input': raw_chunk.get('tool_input', ''),
                    'result': raw_chunk.get('result', ''),
                    'status': raw_chunk.get('status', 'completed'),
                    'meta': raw_chunk.get('meta', {}),
                    'provider': self.provider,
                    'timestamp': datetime.now().isoformat()
                }
            
            elif chunk_type == 'reasoning':
                return {
                    'type': ChunkType.REASONING.value,
                    'reasoning': raw_chunk.get('reasoning', ''),
                    'provider': self.provider,
                    'timestamp': datetime.now().isoformat()
                }
            
            elif chunk_type == 'intermediate_steps':
                self.intermediate_steps = raw_chunk.get('intermediate_steps', [])
                return {
                    'type': ChunkType.METADATA.value,
                    'metadata': {
                        'intermediate_steps': self.intermediate_steps,
                        'tool_configs': self.tool_configs
                    },
                    'provider': self.provider,
                    'timestamp': datetime.now().isoformat()
                }
        
        # Handle string chunks
        elif isinstance(raw_chunk, str):
            return {
                'type': ChunkType.CONTENT.value,
                'content': raw_chunk,
                'provider': self.provider,
                'timestamp': datetime.now().isoformat()
            }
        
        return None
    
    def extract_tool_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract tool calls from LangChain chunks."""
        tool_calls = []
        for chunk in chunks:
            if isinstance(chunk, dict) and chunk.get('type') == 'tool_usage':
                tool_calls.append({
                    'tool_name': chunk.get('tool', ''),
                    'tool_input': chunk.get('tool_input', ''),
                    'tool_output': chunk.get('result', ''),
                    'status': chunk.get('status', 'completed')
                })
        return tool_calls
    
    def extract_function_calls(self, chunks: List[Any]) -> List[Dict[str, Any]]:
        """Extract function calls from LangChain chunks."""
        return self.extract_tool_calls(chunks)
    
    def get_intermediate_steps(self) -> List[Any]:
        """Get accumulated intermediate steps."""
        return self.intermediate_steps

class UnifiedStreamingAdapterFactory:
    """Factory for creating provider-specific streaming adapters."""
    
    _adapters = {
        'openai': OpenAIStreamingAdapter,
        'openrouter': OpenAIStreamingAdapter,
        'anthropic': AnthropicStreamingAdapter,
        'gemini': GeminiStreamingAdapter,
        'ollama': OllamaStreamingAdapter,
        'langchain': LangChainStreamingAdapter
    }
    
    @classmethod
    def create_adapter(cls, provider: str, tool_configs: List[Dict[str, Any]] = None) -> BaseStreamingAdapter:
        """Create adapter for specific provider."""
        adapter_class = cls._adapters.get(provider.lower())
        if not adapter_class:
            # Default to LangChain adapter for unknown providers
            logger.warning(f"Unknown provider {provider}, using LangChain adapter")
            adapter_class = LangChainStreamingAdapter
        
        if provider.lower() == 'langchain':
            return adapter_class(provider, tool_configs)
        else:
            return adapter_class(provider)
    
    @classmethod
    def register_adapter(cls, provider: str, adapter_class: type) -> None:
        """Register custom adapter for provider."""
        cls._adapters[provider.lower()] = adapter_class
        logger.info(f"Registered custom adapter for provider: {provider}")
    
    @classmethod
    def get_supported_providers(cls) -> List[str]:
        """Get list of supported providers."""
        return list(cls._adapters.keys())

# Global adapter factory
adapter_factory = UnifiedStreamingAdapterFactory() 