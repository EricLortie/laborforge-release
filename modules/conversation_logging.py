"""
Enhanced Conversation Logging System
Tracks detailed conversation sessions with tools, tokens, and performance metrics.
"""

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
from enum import Enum
import logging

from modules.log_handlers_utils import get_logger, EventCategory

# Use structured logger for dashboard visibility
logger = get_logger("conversation_logging")

class ConversationEventType(Enum):
    """Types of conversation events that can be logged."""
    REQUEST_STARTED = "request_started"
    MESSAGE_ADDED = "message_added"
    TOOL_CALLED = "tool_called"
    TOKEN_USAGE = "token_usage"
    MODEL_RESPONSE = "model_response"
    ERROR_OCCURRED = "error_occurred"
    SESSION_ENDED = "session_ended"
    AGENT_CREATED = "agent_created"
    MEMORY_LOADED = "memory_loaded"
    PROMPT_ASSEMBLED = "prompt_assembled"
    STREAMING_STARTED = "streaming_started"
    STREAMING_COMPLETED = "streaming_completed"

class ToolStatus(Enum):
    """Status of a tool call."""
    SUCCESS = "success"
    FAILED = "failed"
    TIMEOUT = "timeout"

@dataclass
class TokenUsage:
    """Token usage information."""
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    model: str = ""
    provider: str = ""

@dataclass
class ToolCall:
    """Information about a tool call."""
    tool_name: str
    tool_id: str
    arguments: Dict[str, Any]
    status: ToolStatus
    result: Optional[str] = None
    error_message: Optional[str] = None
    execution_time_ms: float = 0.0
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

@dataclass
class ConversationMessage:
    """A message in the conversation."""
    role: str
    content: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    message_id: str = field(default_factory=lambda: str(uuid.uuid4()))

@dataclass
class ConversationSession:
    """Complete conversation session data."""
    session_id: str
    conversation_id: int
    agent_id: int
    user_id: int
    ecosystem_id: int
    provider: str
    model: str
    start_time: datetime
    end_time: Optional[datetime] = None
    messages: List[ConversationMessage] = field(default_factory=list)
    tool_calls: List[ToolCall] = field(default_factory=list)
    token_usage: Optional[TokenUsage] = None
    success: bool = True
    error_message: Optional[str] = None
    total_duration_ms: Optional[float] = None

class ConversationLogger:
    """Manages conversation session logging with detailed tracking."""
    
    def __init__(self):
        self.active_sessions: Dict[str, ConversationSession] = {}
    
    def start_session(
        self,
        conversation_id: int,
        agent_id: int,
        user_id: int,
        ecosystem_id: int,
        provider: str,
        model: str
    ) -> str:
        """Start a new conversation session."""
        session_id = str(uuid.uuid4())
        
        session = ConversationSession(
            session_id=session_id,
            conversation_id=conversation_id,
            agent_id=agent_id,
            user_id=user_id,
            ecosystem_id=ecosystem_id,
            provider=provider,
            model=model,
            start_time=datetime.now(timezone.utc)
        )
        
        self.active_sessions[session_id] = session
        
        # Log session start with comprehensive context
        logger.log_conversation_event(
            ConversationEventType.REQUEST_STARTED.value,
            "Conversation session started",
            {
                "session_id": session_id,
                "conversation_id": conversation_id,
                "agent_id": agent_id,
                "user_id": user_id,
                "ecosystem_id": ecosystem_id,
                "provider": provider,
                "model": model
            }
        )
        
        return session_id
    
    def add_message(self, session_id: str, role: str, content: str) -> None:
        """Add a message to the session."""
        if session_id not in self.active_sessions:
            logger.warning(f"Session {session_id} not found for message")
            return
        
        session = self.active_sessions[session_id]
        message = ConversationMessage(role=role, content=content)
        session.messages.append(message)
        
        # Log message addition with comprehensive context
        logger.log_conversation_event(
            ConversationEventType.MESSAGE_ADDED.value,
            "Message added to conversation",
            {
                "session_id": session_id,
                "conversation_id": session.conversation_id,
                "role": role,
                "content_length": len(content),
                "content_preview": content[:100] + "..." if len(content) > 100 else content
            }
        )
    
    def log_tool_call(
        self,
        session_id: str,
        tool_name: str,
        tool_id: str,
        arguments: Dict[str, Any],
        status: ToolStatus,
        result: Optional[str] = None,
        error_message: Optional[str] = None,
        execution_time_ms: float = 0.0
    ) -> None:
        """Log a tool call."""
        if session_id not in self.active_sessions:
            logger.warning(f"Session {session_id} not found for tool call")
            return
        
        session = self.active_sessions[session_id]
        tool_call = ToolCall(
            tool_name=tool_name,
            tool_id=tool_id,
            arguments=arguments,
            status=status,
            result=result,
            error_message=error_message,
            execution_time_ms=execution_time_ms
        )
        session.tool_calls.append(tool_call)
        
        # Log tool call with comprehensive context
        logger.log_tool_event(
            ConversationEventType.TOOL_CALLED.value,
            f"Tool call executed: {tool_name}",
            {
                "session_id": session_id,
                "conversation_id": session.conversation_id,
                "tool_name": tool_name,
                "tool_id": tool_id,
                "status": status.value,
                "execution_time_ms": execution_time_ms,
                "arguments": arguments,
                "result_preview": result[:200] + "..." if result and len(result) > 200 else result,
                "error_message": error_message
            }
        )
    
    def log_token_usage(
        self,
        session_id: str,
        input_tokens: int,
        output_tokens: int,
        total_tokens: int,
        model: str,
        provider: str
    ) -> None:
        """Log token usage for the session."""
        if session_id not in self.active_sessions:
            logger.warning(f"Session {session_id} not found for token usage")
            return
        
        session = self.active_sessions[session_id]
        session.token_usage = TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            model=model,
            provider=provider
        )
        
        # Log token usage with comprehensive context
        logger.log_llm_event(
            ConversationEventType.TOKEN_USAGE.value,
            "Token usage recorded",
            {
                "session_id": session_id,
                "conversation_id": session.conversation_id,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total_tokens,
                "model": model,
                "provider": provider
            }
        )
    
    def log_model_response(
        self,
        session_id: str,
        response: str,
        is_streaming: bool = False,
        chunk_index: Optional[int] = None
    ) -> None:
        """Log a model response."""
        if session_id not in self.active_sessions:
            logger.warning(f"Session {session_id} not found for model response")
            return
        
        session = self.active_sessions[session_id]
        
        # Log model response (only for complete responses or every 10th chunk)
        if not is_streaming or (chunk_index and chunk_index % 10 == 0):
            logger.log_llm_event(
                ConversationEventType.MODEL_RESPONSE.value,
                "Model response received",
                {
                    "session_id": session_id,
                    "conversation_id": session.conversation_id,
                    "response_length": len(response),
                    "is_streaming": is_streaming,
                    "chunk_index": chunk_index,
                    "response_preview": response[:200] + "..." if len(response) > 200 else response
                }
            )
    
    def log_error(self, session_id: str, error: Exception, context: Dict[str, Any] = None) -> None:
        """Log an error in the session."""
        if session_id not in self.active_sessions:
            logger.warning(f"Session {session_id} not found for error logging")
            return
        
        session = self.active_sessions[session_id]
        session.success = False
        session.error_message = str(error)
        
        # Log error with comprehensive context
        logger.log_error(
            error,
            {
                "session_id": session_id,
                "conversation_id": session.conversation_id,
                "context": context or {}
            },
            category=EventCategory.CONVERSATION
        )
    
    def end_session(self, session_id: str, success: bool = True) -> None:
        """End a conversation session."""
        if session_id not in self.active_sessions:
            logger.warning(f"Session {session_id} not found for ending")
            return
        
        session = self.active_sessions[session_id]
        session.end_time = datetime.now(timezone.utc)
        session.success = success
        
        if session.start_time and session.end_time:
            session.total_duration_ms = (session.end_time - session.start_time).total_seconds() * 1000
        
        # Log session end with comprehensive context
        logger.log_conversation_event(
            ConversationEventType.SESSION_ENDED.value,
            "Conversation session ended",
            {
                "session_id": session_id,
                "conversation_id": session.conversation_id,
                "success": success,
                "total_duration_ms": session.total_duration_ms,
                "message_count": len(session.messages),
                "tool_call_count": len(session.tool_calls),
                "total_tokens": session.token_usage.total_tokens if session.token_usage else 0
            }
        )
        
        # Remove from active sessions
        del self.active_sessions[session_id]
    
    def get_session_summary(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Get a summary of a session."""
        if session_id not in self.active_sessions:
            return None
        
        session = self.active_sessions[session_id]
        
        return {
            "session_id": session.session_id,
            "conversation_id": session.conversation_id,
            "agent_id": session.agent_id,
            "user_id": session.user_id,
            "ecosystem_id": session.ecosystem_id,
            "provider": session.provider,
            "model": session.model,
            "start_time": session.start_time.isoformat(),
            "end_time": session.end_time.isoformat() if session.end_time else None,
            "messages": [
                {
                    "role": msg.role,
                    "content": msg.content,
                    "timestamp": msg.timestamp.isoformat(),
                    "message_id": msg.message_id
                }
                for msg in session.messages
            ],
            "tool_calls": [
                {
                    "tool_name": call.tool_name,
                    "tool_id": call.tool_id,
                    "arguments": call.arguments,
                    "status": call.status.value,
                    "result": call.result,
                    "error_message": call.error_message,
                    "execution_time_ms": call.execution_time_ms,
                    "timestamp": call.timestamp.isoformat()
                }
                for call in session.tool_calls
            ],
            "token_usage": {
                "input_tokens": session.token_usage.input_tokens if session.token_usage else 0,
                "output_tokens": session.token_usage.output_tokens if session.token_usage else 0,
                "total_tokens": session.token_usage.total_tokens if session.token_usage else 0,
                "model": session.token_usage.model if session.token_usage else "",
                "provider": session.token_usage.provider if session.token_usage else ""
            } if session.token_usage else None,
            "success": session.success,
            "error_message": session.error_message,
            "total_duration_ms": session.total_duration_ms
        }

# Global instance
conversation_logger_instance = ConversationLogger()

def get_conversation_logger() -> ConversationLogger:
    """Get the global conversation logger instance."""
    return conversation_logger_instance 