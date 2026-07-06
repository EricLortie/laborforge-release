"""
Unified Streaming State Management

Provides centralized state management for all streaming data while preserving
tool usage, ecosystem prompts, and LangChain community scalability.
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime
from dataclasses import dataclass, field
from enum import Enum

logger = logging.getLogger(__name__)

class ChunkType(Enum):
    """Types of streaming chunks."""
    CONTENT = "content"
    TOOL_USAGE = "tool_usage"
    TOOL_CALL = "tool_call"
    FUNCTION_CALL = "function_call"
    REASONING = "reasoning"
    METADATA = "metadata"
    ERROR = "error"
    END = "end"

@dataclass
class ToolUsage:
    """Tool usage information."""
    tool_name: str
    tool_input: str
    tool_output: str
    status: str  # "started", "completed", "error"
    meta: Dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.now)

@dataclass
class UnifiedStreamingState:
    """Unified state management for all streaming data."""
    
    # Core content
    content: str = ""
    reasoning: str = ""
    
    # Tool usage and calls
    tool_usage: List[ToolUsage] = field(default_factory=list)
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    function_calls: List[Dict[str, Any]] = field(default_factory=list)
    
    # Metadata and context
    raw_response: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    ecosystem_context: str = ""
    agent_instructions: str = ""
    tool_configs: List[Dict[str, Any]] = field(default_factory=list)
    
    # Streaming state
    is_streaming: bool = False
    provider: str = ""
    model: str = ""
    agent_id: Optional[int] = None
    ecosystem_id: Optional[int] = None
    
    # Database persistence tracking
    conversation_id: Optional[int] = None
    user_id: Optional[int] = None
    session_metadata: Dict[str, Any] = field(default_factory=dict)
    start_time: datetime = field(default_factory=datetime.now)
    
    # Agent-to-agent conversation support
    source_agent_id: Optional[int] = None
    target_agent_id: Optional[int] = None
    conversation_type: str = "user-agent"  # "user-agent" or "agent-agent"
    
    # LangChain integration
    langchain_session_id: Optional[str] = None
    intermediate_steps: List[Any] = field(default_factory=list)
    
    def update_from_chunk(self, chunk: Dict[str, Any]) -> None:
        """Update state from streaming chunk."""
        chunk_type = chunk.get('type', 'content')
        
        try:
            if chunk_type == ChunkType.CONTENT.value:
                self.content += chunk.get('content', '')
                logger.debug(f"Updated content: {len(self.content)} chars")
                
            elif chunk_type == ChunkType.REASONING.value:
                self.reasoning += chunk.get('reasoning', '')
                logger.debug(f"Updated reasoning: {len(self.reasoning)} chars")
                
            elif chunk_type == ChunkType.TOOL_USAGE.value:
                tool_usage = ToolUsage(
                    tool_name=chunk.get('tool', ''),
                    tool_input=chunk.get('tool_input', ''),
                    tool_output=chunk.get('result', ''),
                    status=chunk.get('status', 'completed'),
                    meta=chunk.get('meta', {}),
                    timestamp=datetime.now()
                )
                self.tool_usage.append(tool_usage)
                logger.info(f"Added tool usage: {tool_usage.tool_name}")
                
            elif chunk_type == ChunkType.TOOL_CALL.value:
                self.tool_calls.append(chunk)
                logger.debug(f"Added tool call: {chunk.get('tool_name', 'unknown')}")
                
            elif chunk_type == ChunkType.FUNCTION_CALL.value:
                self.function_calls.append(chunk)
                logger.debug(f"Added function call: {chunk.get('function_name', 'unknown')}")
                
            elif chunk_type == ChunkType.METADATA.value:
                self.metadata.update(chunk.get('metadata', {}))
                logger.debug(f"Updated metadata: {len(self.metadata)} keys")
                
            elif chunk_type == ChunkType.ERROR.value:
                logger.error(f"Streaming error: {chunk.get('error', 'Unknown error')}")
                
            elif chunk_type == ChunkType.END.value:
                self.is_streaming = False
                logger.info("Streaming ended")
                
        except Exception as e:
            logger.error(f"Error updating streaming state from chunk: {e}")
    
    def get_final_message(self) -> Dict[str, Any]:
        """Get final processed message with all metadata."""
        return {
            'content': self.content,
            'reasoning': self.reasoning,
            'tool_usage_details': [tool.__dict__ for tool in self.tool_usage],
            'tool_calls': self.tool_calls,
            'function_calls': self.function_calls,
            'has_tool_usage': len(self.tool_usage) > 0,
            'has_reasoning': len(self.reasoning) > 0,
            'raw_response': self.raw_response,
            'metadata': self.metadata,
            'ecosystem_context': self.ecosystem_context,
            'agent_instructions': self.agent_instructions,
            'tool_configs': self.tool_configs,
            'provider': self.provider,
            'model': self.model,
            'agent_id': self.agent_id,
            'ecosystem_id': self.ecosystem_id,
            'langchain_session_id': self.langchain_session_id,
            'intermediate_steps': self.intermediate_steps,
            'timestamp': datetime.now().isoformat()
        }
    
    def set_ecosystem_context(self, ecosystem_prompt: str, agent_instructions: str, tool_configs: List[Dict[str, Any]]) -> None:
        """Set ecosystem context for LangChain integration."""
        self.ecosystem_context = ecosystem_prompt
        self.agent_instructions = agent_instructions
        self.tool_configs = tool_configs
        logger.debug(f"Set ecosystem context: {len(ecosystem_prompt)} chars, {len(tool_configs)} tools")
    
    def set_langchain_session(self, session_id: str, intermediate_steps: List[Any]) -> None:
        """Set LangChain session information."""
        self.langchain_session_id = session_id
        self.intermediate_steps = intermediate_steps
        logger.debug(f"Set LangChain session: {session_id}, {len(intermediate_steps)} steps")
    
    def reset(self) -> None:
        """Reset state for new stream."""
        self.content = ""
        self.reasoning = ""
        self.tool_usage.clear()
        self.tool_calls.clear()
        self.function_calls.clear()
        self.raw_response = ""
        self.metadata.clear()
        self.is_streaming = False
        self.langchain_session_id = None
        self.intermediate_steps.clear()
        logger.debug("Streaming state reset")
    
    def get_streaming_summary(self) -> Dict[str, Any]:
        """Get current streaming summary for monitoring."""
        return {
            'content_length': len(self.content),
            'reasoning_length': len(self.reasoning),
            'tool_usage_count': len(self.tool_usage),
            'tool_calls_count': len(self.tool_calls),
            'function_calls_count': len(self.function_calls),
            'is_streaming': self.is_streaming,
            'provider': self.provider,
            'model': self.model,
            'has_ecosystem_context': bool(self.ecosystem_context),
            'has_agent_instructions': bool(self.agent_instructions),
            'tool_configs_count': len(self.tool_configs),
            'conversation_id': self.conversation_id,
            'conversation_type': self.conversation_type,
            'duration_ms': self.get_duration_ms()
        }
    
    def get_duration_ms(self) -> int:
        """Get streaming duration in milliseconds."""
        if not self.is_streaming:
            end_time = datetime.now()
        else:
            end_time = datetime.now()
        duration = (end_time - self.start_time).total_seconds() * 1000
        return int(duration)
    
    def estimate_tokens(self, model: str) -> int:
        """Estimate token count for the content using comprehensive counting.

        ``model`` is required — no hardcoded fallback. The streaming state
        already carries ``self.model`` from the call site that constructed it.
        """
        from modules.services.comprehensive_token_counter import comprehensive_token_counter
        
        # Use comprehensive token counter for accurate estimation
        try:
            # Count current content and reasoning
            content_tokens = comprehensive_token_counter.count_tokens(self.content, model)
            reasoning_tokens = comprehensive_token_counter.count_tokens(self.reasoning, model)
            
            # Add tool usage tokens if present
            tool_tokens = 0
            for tool in self.tool_usage:
                tool_text = f"{tool.tool_name}: {tool.tool_input} -> {tool.tool_output}"
                tool_tokens += comprehensive_token_counter.count_tokens(tool_text, model)
            
            total_tokens = content_tokens + reasoning_tokens + tool_tokens
            
            logger.debug(f"Token estimation for {model}: content={content_tokens}, reasoning={reasoning_tokens}, tools={tool_tokens}, total={total_tokens}")
            return total_tokens
            
        except Exception as e:
            logger.warning(f"Comprehensive token counting failed: {e}, falling back to simple estimation")
            # Fallback to simple estimation
            content_tokens = len(self.content) // 4
            reasoning_tokens = len(self.reasoning) // 4
            return content_tokens + reasoning_tokens
    
    def finalize_for_database(self) -> Dict[str, Any]:
        """Prepare final state for database persistence."""
        return {
            "content": self.content,
            "tool_usage_details": [tool.__dict__ for tool in self.tool_usage],
            "tool_calls": self.tool_calls,
            "function_calls": self.function_calls,
            "reasoning": self.reasoning,
            "raw_response": self.raw_response or self.content,
            "debug_context": {
                "provider": self.provider,
                "model": self.model,
                "ecosystem_context": self.ecosystem_context,
                "agent_instructions": self.agent_instructions,
                "tool_configs": self.tool_configs,
                "intermediate_steps": self.intermediate_steps,
                "session_metadata": self.session_metadata
            },
            "duration_ms": self.get_duration_ms(),
            "tokens_used": self.estimate_tokens(self.model),
            "has_tool_calls": len(self.tool_usage) > 0 or len(self.tool_calls) > 0,
            "has_reasoning": len(self.reasoning) > 0,
            "conversation_type": self.conversation_type,
            "source_agent_id": self.source_agent_id,
            "target_agent_id": self.target_agent_id,
            "timestamp": datetime.now().isoformat()
        }

# Global streaming state manager
class StreamingStateManager:
    """Global manager for streaming states."""
    
    def __init__(self):
        self.active_states: Dict[str, UnifiedStreamingState] = {}
    
    def create_state(self, session_id: str, provider: str, model: str, 
                    agent_id: Optional[int] = None, ecosystem_id: Optional[int] = None) -> UnifiedStreamingState:
        """Create new streaming state."""
        state = UnifiedStreamingState(
            provider=provider,
            model=model,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            is_streaming=True
        )
        self.active_states[session_id] = state
        logger.info(f"Created streaming state: {session_id} for {provider}:{model}")
        return state
    
    def get_state(self, session_id: str) -> Optional[UnifiedStreamingState]:
        """Get existing streaming state."""
        return self.active_states.get(session_id)
    
    def remove_state(self, session_id: str) -> None:
        """Remove streaming state."""
        if session_id in self.active_states:
            del self.active_states[session_id]
            logger.info(f"Removed streaming state: {session_id}")
    
    def get_active_sessions(self) -> List[str]:
        """Get list of active streaming sessions."""
        return list(self.active_states.keys())
    
    def get_global_summary(self) -> Dict[str, Any]:
        """Get global streaming summary."""
        return {
            'active_sessions': len(self.active_states),
            'session_ids': list(self.active_states.keys()),
            'session_summaries': {
                session_id: state.get_streaming_summary()
                for session_id, state in self.active_states.items()
            }
        }

# Global instance
streaming_state_manager = StreamingStateManager() 