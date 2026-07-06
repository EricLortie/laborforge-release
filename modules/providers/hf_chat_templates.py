"""
HuggingFace Chat Template Utilities

This module provides utilities for working with HF chat templates,
including template detection, application, and fallback handling.
"""

import logging
import json
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass

try:
    from transformers import AutoTokenizer
    TRANSFORMERS_AVAILABLE = True
except ImportError:
    TRANSFORMERS_AVAILABLE = False

from langchain_core.messages import BaseMessage, SystemMessage, HumanMessage, AIMessage, ToolMessage

logger = logging.getLogger(__name__)

@dataclass
class ChatTemplateInfo:
    """Information about a chat template."""
    template: str
    model_id: str
    tokenizer_config: Dict[str, Any]
    supports_tools: bool = False
    max_length: Optional[int] = None
    bos_token: Optional[str] = None
    eos_token: Optional[str] = None
    pad_token: Optional[str] = None

class HFChatTemplateManager:
    """Manager for HF chat templates."""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self._template_cache: Dict[str, ChatTemplateInfo] = {}
        self._tokenizer_cache: Dict[str, Any] = {}
    
    def get_chat_template(self, model_id: str) -> Optional[ChatTemplateInfo]:
        """Get chat template info for a model."""
        if model_id in self._template_cache:
            return self._template_cache[model_id]
        
        if not TRANSFORMERS_AVAILABLE:
            self.logger.warning("Transformers not available, cannot load chat template")
            return None
        
        try:
            # Load tokenizer
            tokenizer = self._load_tokenizer(model_id)
            if not tokenizer:
                return None
            
            # Get chat template
            chat_template = tokenizer.chat_template
            if not chat_template:
                self.logger.warning(f"No chat template found for {model_id}")
                return None
            
            # Get tokenizer config
            config = tokenizer.init_kwargs.get("tokenizer_config", {})
            
            # Determine if template supports tools
            supports_tools = self._check_tool_support(chat_template, config)
            
            # Get token info
            bos_token = tokenizer.bos_token
            eos_token = tokenizer.eos_token
            pad_token = tokenizer.pad_token
            max_length = getattr(tokenizer, 'model_max_length', None)
            
            template_info = ChatTemplateInfo(
                template=chat_template,
                model_id=model_id,
                tokenizer_config=config,
                supports_tools=supports_tools,
                max_length=max_length,
                bos_token=bos_token,
                eos_token=eos_token,
                pad_token=pad_token
            )
            
            # Cache the template info
            self._template_cache[model_id] = template_info
            return template_info
            
        except Exception as e:
            self.logger.error(f"Error loading chat template for {model_id}: {e}")
            return None
    
    def _load_tokenizer(self, model_id: str):
        """Load tokenizer for a model."""
        if model_id in self._tokenizer_cache:
            return self._tokenizer_cache[model_id]
        
        try:
            tokenizer = AutoTokenizer.from_pretrained(
                model_id,
                trust_remote_code=False,  # Safety first
                use_fast=True
            )
            self._tokenizer_cache[model_id] = tokenizer
            return tokenizer
        except Exception as e:
            self.logger.error(f"Error loading tokenizer for {model_id}: {e}")
            return None
    
    def _check_tool_support(self, chat_template: str, config: Dict[str, Any]) -> bool:
        """Check if chat template supports tool calling."""
        # Look for tool-related patterns in the template
        tool_patterns = [
            "tool_call", "function_call", "tool_calls", "function_calls",
            "tool_message", "function_message", "tool_result", "function_result"
        ]
        
        template_lower = chat_template.lower()
        return any(pattern in template_lower for pattern in tool_patterns)
    
    def apply_chat_template(
        self, 
        messages: List[BaseMessage], 
        model_id: str,
        add_generation_prompt: bool = True,
        tokenize: bool = False
    ) -> Optional[str]:
        """Apply chat template to messages."""
        template_info = self.get_chat_template(model_id)
        if not template_info:
            return None
        
        try:
            # Convert LangChain messages to HF format
            hf_messages = self._convert_to_hf_format(messages)
            
            # Apply template
            if tokenize:
                tokenizer = self._load_tokenizer(model_id)
                if tokenizer:
                    return tokenizer.apply_chat_template(
                        hf_messages,
                        add_generation_prompt=add_generation_prompt,
                        tokenize=True,
                        return_tensors="pt"
                    )
            else:
                tokenizer = self._load_tokenizer(model_id)
                if tokenizer:
                    return tokenizer.apply_chat_template(
                        hf_messages,
                        add_generation_prompt=add_generation_prompt,
                        tokenize=False
                    )
            
            return None
            
        except Exception as e:
            self.logger.error(f"Error applying chat template for {model_id}: {e}")
            return None
    
    def _convert_to_hf_format(self, messages: List[BaseMessage]) -> List[Dict[str, str]]:
        """Convert LangChain messages to HF format."""
        hf_messages = []
        
        for message in messages:
            if isinstance(message, SystemMessage):
                hf_messages.append({
                    "role": "system",
                    "content": message.content
                })
            elif isinstance(message, HumanMessage):
                hf_messages.append({
                    "role": "user",
                    "content": message.content
                })
            elif isinstance(message, AIMessage):
                hf_messages.append({
                    "role": "assistant",
                    "content": message.content
                })
            elif isinstance(message, ToolMessage):
                # Tool messages are typically not included in chat templates
                # but we can add them as system messages if needed
                hf_messages.append({
                    "role": "system",
                    "content": f"Tool result: {message.content}"
                })
        
        return hf_messages
    
    def get_model_max_length(self, model_id: str) -> Optional[int]:
        """Get model max length."""
        template_info = self.get_chat_template(model_id)
        return template_info.max_length if template_info else None
    
    def should_trim_messages(self, messages: List[BaseMessage], model_id: str) -> bool:
        """Check if messages should be trimmed due to length."""
        max_length = self.get_model_max_length(model_id)
        if not max_length:
            return False
        
        # Rough estimation of token count (4 chars per token)
        total_chars = sum(len(msg.content) for msg in messages if hasattr(msg, 'content'))
        estimated_tokens = total_chars // 4
        
        return estimated_tokens > max_length * 0.8  # Trim at 80% of max length
    
    def trim_messages(
        self, 
        messages: List[BaseMessage], 
        model_id: str,
        keep_system: bool = True,
        keep_recent: int = 10
    ) -> List[BaseMessage]:
        """Trim messages to fit within model context."""
        if not self.should_trim_messages(messages, model_id):
            return messages
        
        # Separate system messages from conversation
        system_messages = []
        conversation_messages = []
        
        for msg in messages:
            if isinstance(msg, SystemMessage) and keep_system:
                system_messages.append(msg)
            else:
                conversation_messages.append(msg)
        
        # Keep only recent conversation messages
        if len(conversation_messages) > keep_recent:
            conversation_messages = conversation_messages[-keep_recent:]
        
        # Reconstruct with system messages first
        return system_messages + conversation_messages

# Global chat template manager
hf_chat_template_manager = HFChatTemplateManager()

def get_hf_chat_template_manager() -> HFChatTemplateManager:
    """Get the global HF chat template manager."""
    return hf_chat_template_manager

def apply_hf_chat_template(
    messages: List[BaseMessage], 
    model_id: str,
    add_generation_prompt: bool = True
) -> Optional[str]:
    """Convenience function to apply HF chat template."""
    return hf_chat_template_manager.apply_chat_template(
        messages, model_id, add_generation_prompt
    )
