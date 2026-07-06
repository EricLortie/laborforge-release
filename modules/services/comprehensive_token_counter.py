"""
Comprehensive Token Counter for Full LLM Context Window

This module provides accurate token counting for the complete LLM context including:
- System prompts (agent instructions, ecosystem prompts, tool instructions)
- Conversation history (all previous messages)
- Current messages (user input + agent response)
- Tool definitions (when tools are used)
- Memory context (vector search results)
- Provider-specific formatting overhead

This ensures the token count reflects the actual context window usage.
"""

import logging
import tiktoken
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger(__name__)

@dataclass
class TokenCountBreakdown:
    """Detailed breakdown of token usage across different context components."""
    system_prompts: int = 0
    agent_instructions: int = 0
    ecosystem_prompt: int = 0
    tool_instructions: int = 0
    tool_schemas: int = 0
    conversation_history: int = 0
    current_user_message: int = 0
    current_agent_response: int = 0
    memory_context: int = 0
    provider_overhead: int = 0
    total_tokens: int = 0
    
    def calculate_total(self) -> int:
        """Calculate total tokens from all components."""
        self.total_tokens = (
            self.system_prompts +
            self.agent_instructions +
            self.ecosystem_prompt +
            self.tool_instructions +
            self.tool_schemas +
            self.conversation_history +
            self.current_user_message +
            self.current_agent_response +
            self.memory_context +
            self.provider_overhead
        )
        return self.total_tokens

class ComprehensiveTokenCounter:
    """Comprehensive token counter for full LLM context window."""
    
    def __init__(self):
        self.tokenizers = {}
        self._initialize_tokenizers()
    
    def _initialize_tokenizers(self):
        """Initialize tokenizers for different model families."""
        try:
            # GPT models
            self.tokenizers['gpt-4'] = tiktoken.encoding_for_model('gpt-4')
            self.tokenizers['gpt-3.5-turbo'] = tiktoken.encoding_for_model('gpt-3.5-turbo')
            
            # Claude models (use cl100k_base)
            self.tokenizers['claude-3'] = tiktoken.get_encoding('cl100k_base')
            self.tokenizers['claude-2'] = tiktoken.get_encoding('cl100k_base')
            
            # Default fallback
            self.tokenizers['default'] = tiktoken.get_encoding('cl100k_base')
            
        except Exception as e:
            logger.warning(f"Failed to initialize tokenizers: {e}")
            # Fallback to default
            self.tokenizers['default'] = tiktoken.get_encoding('cl100k_base')
    
    def _get_tokenizer(self, model: str) -> tiktoken.Encoding:
        """Get appropriate tokenizer for model."""
        model_lower = model.lower()
        
        # GPT models
        if 'gpt-4' in model_lower:
            return self.tokenizers.get('gpt-4', self.tokenizers['default'])
        elif 'gpt-3.5' in model_lower or 'gpt-35' in model_lower:
            return self.tokenizers.get('gpt-3.5-turbo', self.tokenizers['default'])
        
        # Claude models
        elif 'claude-3' in model_lower or 'claude-2' in model_lower:
            return self.tokenizers.get('claude-3', self.tokenizers['default'])
        
        # Gemini models (approximate)
        elif 'gemini' in model_lower:
            return self.tokenizers['default']  # Use cl100k_base as approximation
        
        # Default fallback
        else:
            return self.tokenizers['default']
    
    def count_tokens(self, text: str, model: str) -> int:
        """Count tokens in text using appropriate tokenizer."""
        if not text:
            return 0
            
        try:
            tokenizer = self._get_tokenizer(model)
            return len(tokenizer.encode(text))
        except Exception as e:
            logger.warning(f"Token counting failed for {model}: {e}, using fallback")
            # Fallback: rough estimate
            return len(text.split()) * 1.3
    
    def count_message_tokens(self, message: Dict[str, str], model: str) -> int:
        """Count tokens for a single message with role and content."""
        role = message.get('role', '')
        content = message.get('content', '')
        
        # Count role tokens (e.g., "assistant:", "user:")
        role_tokens = self.count_tokens(f"{role}:", model)
        content_tokens = self.count_tokens(content, model)
        
        return role_tokens + content_tokens
    
    def count_conversation_history_tokens(self, messages: List[Dict[str, str]], model: str) -> int:
        """Count tokens for conversation history."""
        total_tokens = 0
        
        for message in messages:
            total_tokens += self.count_message_tokens(message, model)
            
            # Add message separator tokens (rough estimate)
            total_tokens += 2  # Newline and formatting overhead
        
        return total_tokens
    
    def count_tool_schema_tokens(self, tool_schemas: List[Dict[str, Any]], model: str) -> int:
        """Count tokens for tool schema definitions."""
        total_tokens = 0
        
        for schema in tool_schemas:
            # Count tool name and description
            name = schema.get('name', '')
            description = schema.get('description', '')
            total_tokens += self.count_tokens(f"{name}: {description}", model)
            
            # Count parameters
            parameters = schema.get('parameters', {})
            if parameters:
                params_text = str(parameters)
                total_tokens += self.count_tokens(params_text, model)
            
            # Add schema formatting overhead
            total_tokens += 5  # JSON formatting and separators
        
        return total_tokens
    
    def count_system_prompt_tokens(self, system_prompt: str, model: str) -> int:
        """Count tokens for system prompt."""
        if not system_prompt:
            return 0
        
        # Add system prompt formatting overhead
        formatted_prompt = f"System: {system_prompt}"
        return self.count_tokens(formatted_prompt, model)
    
    def count_provider_overhead_tokens(self, provider: str, model: str, has_tools: bool = False) -> int:
        """Count provider-specific formatting overhead."""
        base_overhead = 10  # Basic message formatting
        
        if has_tools:
            base_overhead += 20  # Tool calling overhead
        
        # Provider-specific adjustments
        if 'gemini' in model.lower():
            base_overhead += 5  # Gemini-specific formatting
        elif 'claude' in model.lower():
            base_overhead += 8  # Claude-specific formatting
        
        return base_overhead
    
    def calculate_full_context_tokens(self, 
                                    model: str,
                                    provider: str,
                                    agent_instructions: str = "",
                                    ecosystem_prompt: str = "",
                                    conversation_history: List[Dict[str, str]] = None,
                                    current_user_message: str = "",
                                    current_agent_response: str = "",
                                    tool_schemas: List[Dict[str, Any]] = None,
                                    memory_context: str = "",
                                    **kwargs) -> TokenCountBreakdown:
        """Calculate comprehensive token count for full LLM context window."""
        
        breakdown = TokenCountBreakdown()
        
        # Count system prompts
        if agent_instructions:
            breakdown.agent_instructions = self.count_system_prompt_tokens(agent_instructions, model)
        
        if ecosystem_prompt:
            breakdown.ecosystem_prompt = self.count_system_prompt_tokens(ecosystem_prompt, model)
        
        # Count tool-related tokens
        if tool_schemas:
            breakdown.tool_schemas = self.count_tool_schema_tokens(tool_schemas, model)
            # Add tool instruction overhead
            breakdown.tool_instructions = self.count_tokens(
                "You have access to the following tools. Use them when appropriate.", model
            )
        
        # Count conversation history
        if conversation_history:
            breakdown.conversation_history = self.count_conversation_history_tokens(conversation_history, model)
        
        # Count current messages
        if current_user_message:
            user_message = {"role": "user", "content": current_user_message}
            breakdown.current_user_message = self.count_message_tokens(user_message, model)
        
        if current_agent_response:
            agent_message = {"role": "assistant", "content": current_agent_response}
            breakdown.current_agent_response = self.count_message_tokens(agent_message, model)
        
        # Count memory context
        if memory_context:
            breakdown.memory_context = self.count_tokens(memory_context, model)
        
        # Count provider overhead
        breakdown.provider_overhead = self.count_provider_overhead_tokens(
            provider, model, has_tools=bool(tool_schemas)
        )
        
        # Calculate system prompts total
        breakdown.system_prompts = (
            breakdown.agent_instructions +
            breakdown.ecosystem_prompt +
            breakdown.tool_instructions
        )
        
        # Calculate total
        breakdown.calculate_total()
        
        logger.info(f"Token breakdown for {model}: {breakdown.total_tokens} total tokens")
        logger.debug(f"Token breakdown details: {breakdown}")
        
        return breakdown
    
    def estimate_context_window_usage(self, 
                                    total_tokens: int, 
                                    model: str,
                                    provider: str = None) -> Tuple[int, float]:
        """Estimate context window usage percentage using CapabilityDetector."""
        
        context_limit = None
        
        # Try to use CapabilityDetector for accurate context window detection
        try:
            from modules.providers.capability_detector import CapabilityDetector
            
            # Detect provider from model name if not provided
            if not provider:
                model_lower = model.lower()
                if 'gpt' in model_lower or 'openai' in model_lower:
                    provider = 'openai'
                elif 'claude' in model_lower:
                    provider = 'anthropic'
                elif 'gemini' in model_lower:
                    provider = 'gemini'
                else:
                    provider = 'ollama'  # Default for unknown
            
            context_caps = CapabilityDetector.detect_context_caps(provider, model, {})
            if context_caps:
                context_limit = context_caps.max_context
                logger.debug(f"Got context limit from CapabilityDetector: {context_limit} for {provider}/{model}")
        except Exception as e:
            logger.warning(f"CapabilityDetector failed for {model}: {e}")
        
        # Fallback to hardcoded dictionary if CapabilityDetector fails
        if context_limit is None:
            context_limits = {
                'gpt-4': 128000,
                'gpt-4-turbo': 128000,
                'gpt-3.5-turbo': 16385,
                'gpt-35-turbo': 16385,
                'claude-3-opus': 200000,
                'claude-3-sonnet': 200000,
                'claude-3-haiku': 200000,
                'claude-2': 100000,
                'gemini-pro': 32768,
                'gemini-1.5-pro': 2000000,
                'gemini-1.5-flash': 1000000,
                # Ollama models (common ones)
                'qwen': 32768,
                'llama': 8192,
                'mistral': 32768,
                'deepseek': 65536,
            }
            
            model_lower = model.lower()
            for model_key, limit in context_limits.items():
                if model_key in model_lower:
                    context_limit = limit
                    break
            
            # Default fallback
            if context_limit is None:
                context_limit = 128000  # Conservative default
                logger.warning(f"Unknown model {model}, using default context limit {context_limit}")
        
        usage_percentage = (total_tokens / context_limit) * 100 if context_limit > 0 else 0.0
        
        return context_limit, usage_percentage

# Global instance
comprehensive_token_counter = ComprehensiveTokenCounter()





