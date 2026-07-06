"""
Enhanced Logging Utilities for LaborForge

This module provides comprehensive logging capabilities with:
- Structured logging with different levels
- Error categorization (500 vs 200 vs other status codes)
- Performance tracking
- Request/response logging
- Error context preservation
- Comprehensive context tracking
- Agent and conversation metadata
- Multi-tenant logging with ecosystem isolation

Architecture:
    All logs flow to PostgreSQL via the DatabaseHandler in
    `modules.log_handlers.database_handler`. File-based logging has been removed.

    For context management, use LoggingContext from database_handler::

        from modules.log_handlers.database_handler import LoggingContext

        with LoggingContext(ecosystem_id=1, user_id=123):
            logger.info("Message with context")

    The set_*_context() methods on MultiTenantLogger are deprecated.

Key Components:
    - MultiTenantLogger: Main logger class with structured output
    - ErrorCategory: Enum for classifying log entry errors
    - EventCategory: Enum for categorizing log events
    - PerformanceMetrics: Track operation performance
    - get_logger(): Factory function for creating loggers
"""

import logging
import json
import time
import traceback
import asyncio
from datetime import datetime
from typing import Dict, Any, Optional, List
from enum import Enum
from functools import wraps
import uuid
import os

# Configure logging levels
# TRACE level (5) is below DEBUG (10) for very verbose logging
TRACE_LEVEL = 5
logging.addLevelName(TRACE_LEVEL, "TRACE")


def trace(self, message, *args, **kwargs):
    """Log a message at TRACE level (below DEBUG)."""
    if self.isEnabledFor(TRACE_LEVEL):
        self._log(TRACE_LEVEL, message, args, **kwargs)


# Add trace method to Logger class
logging.Logger.trace = trace


class LogLevel(Enum):
    TRACE = TRACE_LEVEL
    DEBUG = logging.DEBUG
    INFO = logging.INFO
    WARNING = logging.WARNING
    ERROR = logging.ERROR
    CRITICAL = logging.CRITICAL

# Error categories for logging analysis
# This is the authoritative source for log entry error categorization.
# Other modules (error_handler.py, workflows/error_handler.py) have domain-specific
# error categories; this enum is specifically for the logging pipeline.
class ErrorCategory(Enum):
    CLIENT_ERROR = "client_error"      # 4xx errors
    SERVER_ERROR = "server_error"      # 5xx errors
    NETWORK_ERROR = "network_error"    # Connection issues
    TIMEOUT_ERROR = "timeout_error"    # Request timeouts
    VALIDATION_ERROR = "validation_error"  # Data validation issues
    AUTH_ERROR = "auth_error"          # Authentication issues
    PERMISSION_ERROR = "permission_error"  # Authorization issues
    RESOURCE_ERROR = "resource_error"  # Resource not found
    EXTERNAL_API_ERROR = "external_api_error"  # Third-party API issues
    DATABASE_ERROR = "database_error"  # Database issues
    AGENT_ERROR = "agent_error"        # Agent-related errors
    CONVERSATION_ERROR = "conversation_error"  # Conversation-related errors
    TOOL_ERROR = "tool_error"          # Tool-related errors
    LLM_ERROR = "llm_error"           # LLM-related errors
    PROVIDER_ERROR = "provider_error"  # Provider-specific errors
    RATE_LIMIT_ERROR = "rate_limit_error"  # Rate limiting issues
    QUOTA_ERROR = "quota_error"        # Quota exceeded
    CONFIGURATION_ERROR = "configuration_error"  # Configuration issues
    UNKNOWN_ERROR = "unknown_error"    # Uncategorized errors

# Event categories for better filtering
class EventCategory(Enum):
    AUTH = "auth"
    SECURITY = "security"  # Security-related events (password changes, access attempts, etc.)
    CONVERSATION = "conversation"
    AGENT = "agent"
    TOOL = "tool"
    LLM = "llm"
    DATABASE = "database"
    API = "api"
    PERFORMANCE = "performance"
    SYSTEM = "system"
    TENANT = "tenant"  # New: Tenant-specific events

# Error severity levels for better prioritization
class ErrorSeverity(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

class PerformanceMetrics:
    """Track performance metrics for operations"""
    
    def __init__(self):
        self.operation_name = ""
        self.start_time = None
        self.end_time = None
        self.duration_ms = 0
        self.success = True
        self.error_type = None
        self.context = {}
    
    def start(self, operation_name: str, context: Dict[str, Any] = None):
        self.operation_name = operation_name
        self.start_time = time.time()
        self.context = context or {}
        return self
    
    def end(self, success: bool = True, error_type: Optional[str] = None):
        self.end_time = time.time()
        self.duration_ms = (self.end_time - self.start_time) * 1000
        self.success = success
        self.error_type = error_type
        return self
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "operation_name": self.operation_name,
            "duration_ms": self.duration_ms,
            "success": self.success,
            "error_type": self.error_type,
            "context": self.context
        }

class MultiTenantLogger:
    """Enhanced logger with multi-tenant support and ecosystem isolation"""
    
    def __init__(self, name: str, level: LogLevel = LogLevel.INFO):
        self.logger = logging.getLogger(name)
        self.logger.setLevel(level.value)
        self.request_id = None
        self.user_id = None
        self.ecosystem_id = None
        self.agent_id = None
        self.conversation_id = None
        self.session_id = None
        self.provider = None
        self.model = None
        self.tenant_id = None  # New: Tenant identifier
        self.ecosystem_name = None  # New: Ecosystem name for better identification
        
        # Initialize tenant-specific log handlers
        self._setup_tenant_handlers()
    
    def _setup_tenant_handlers(self):
        """Setup tenant-specific log handlers (database-only, no file handlers)"""
        # Tenant handlers dict kept for API compatibility but no file handlers created
        self.tenant_handlers = {}
    
    def set_tenant_context(self, tenant_id: str = None, ecosystem_id: str = None, ecosystem_name: str = None):
        """Set tenant context for multi-tenant logging (database-backed)"""
        self.tenant_id = tenant_id
        self.ecosystem_id = ecosystem_id
        self.ecosystem_name = ecosystem_name
        # Note: Ecosystem logging is now database-only via DatabaseHandler
    
    def _get_opentelemetry_trace_context(self) -> Dict[str, Any]:
        """Get OpenTelemetry trace context for logging correlation"""
        try:
            from opentelemetry import trace
            current_span = trace.get_current_span()

            if current_span and current_span.is_recording():
                span_context = current_span.get_span_context()
                return {
                    "otel_trace_id": format(span_context.trace_id, '032x'),
                    "otel_span_id": format(span_context.span_id, '016x'),
                }
        except ImportError:
            # OpenTelemetry not available
            pass
        except Exception:
            # Any other error getting trace context
            pass

        return {}

    def set_request_id(self, request_id: str):
        """Set request ID for correlation across log entries.

        .. deprecated::
            Use LoggingContext from database_handler instead::

                from modules.log_handlers.database_handler import LoggingContext
                with LoggingContext(request_id=request_id):
                    logger.info("Message with context")
        """
        import warnings
        warnings.warn(
            "set_request_id() is deprecated. Use LoggingContext context manager instead.",
            DeprecationWarning,
            stacklevel=2
        )
        self.request_id = request_id

    def set_user_context(self, user_id: str = None, ecosystem_id: str = None):
        """Set user context for logging.

        .. deprecated::
            Use LoggingContext from database_handler instead::

                from modules.log_handlers.database_handler import LoggingContext
                with LoggingContext(user_id=user_id, ecosystem_id=ecosystem_id):
                    logger.info("Message with context")
        """
        import warnings
        warnings.warn(
            "set_user_context() is deprecated. Use LoggingContext context manager instead.",
            DeprecationWarning,
            stacklevel=2
        )
        self.user_id = user_id
        self.ecosystem_id = ecosystem_id

    def set_agent_context(self, agent_id: str = None, conversation_id: str = None, session_id: str = None):
        """Set agent context for logging.

        .. deprecated::
            Use LoggingContext from database_handler instead::

                from modules.log_handlers.database_handler import LoggingContext
                with LoggingContext(agent_id=agent_id, conversation_id=conversation_id):
                    logger.info("Message with context")
        """
        import warnings
        warnings.warn(
            "set_agent_context() is deprecated. Use LoggingContext context manager instead.",
            DeprecationWarning,
            stacklevel=2
        )
        self.agent_id = agent_id
        self.conversation_id = conversation_id
        self.session_id = session_id

    def set_llm_context(self, provider: str = None, model: str = None):
        """Set LLM context for logging.

        .. deprecated::
            Use LoggingContext from database_handler instead::

                from modules.log_handlers.database_handler import LoggingContext
                with LoggingContext(provider=provider, model=model):
                    logger.info("Message with context")
        """
        import warnings
        warnings.warn(
            "set_llm_context() is deprecated. Use LoggingContext context manager instead.",
            DeprecationWarning,
            stacklevel=2
        )
        self.provider = provider
        self.model = model
    
    def _format_message(self, message: str, extra: Optional[Dict[str, Any]] = None, 
                       category: EventCategory = None, status_code: int = None, severity: ErrorSeverity = None) -> Dict[str, Any]:
        """Format log message with comprehensive structured data and tenant context"""
        # Generate unique ID for this log entry
        log_id = str(uuid.uuid4())
        
        # Extract detailed context for modal popup
        detailed_context = {}
        if extra:
            # Separate concise info from detailed context
            concise_extra = {}
            detailed_context = {}
            
            for key, value in extra.items():
                if isinstance(value, (str, int, float, bool)) and len(str(value)) < 100:
                    concise_extra[key] = value
                else:
                    detailed_context[key] = value
            
            # Add concise extra to main log
            extra = concise_extra
        
        # Get OpenTelemetry trace context if available
        otel_trace_context = self._get_opentelemetry_trace_context()

        log_entry = {
            "timestamp": datetime.now().isoformat(),
            "level": 20,  # Default to INFO level
            "message": message,
            "logger": self.logger.name,
            "category": category.value if category else "system",
            "status_code": status_code,
            "severity": severity.value if severity else "medium",
            "request_id": self.request_id,
            "user_id": self.user_id,
            "ecosystem_id": self.ecosystem_id,
            "ecosystem_name": self.ecosystem_name,
            "tenant_id": self.tenant_id,
            "agent_id": self.agent_id,
            "conversation_id": self.conversation_id,
            "session_id": self.session_id,
            "provider": self.provider,
            "model": self.model,
            "log_id": log_id,
            "has_details": bool(detailed_context),
            "tenant_isolated": bool(self.ecosystem_id),  # Flag for tenant-specific logging
            **otel_trace_context  # Add OpenTelemetry trace context
        }
        
        # Remove None values for cleaner logs
        log_entry = {k: v for k, v in log_entry.items() if v is not None}
        
        if extra:
            log_entry.update(extra)

        # Detailed context is stored in database via DetailedLogContext table
        # (handled by DatabaseHandler.emit() when has_details=True)

        return log_entry

    def _log(self, level: LogLevel, message: str, extra: Optional[Dict[str, Any]] = None, 
             user_id: str = None, ecosystem_id: str = None, category: EventCategory = None,
             status_code: int = None, severity: ErrorSeverity = None):
        """Log message with tenant context"""
        # Use provided values or fall back to instance values
        if user_id is not None:
            self.user_id = user_id
        if ecosystem_id is not None:
            self.ecosystem_id = ecosystem_id
        
        log_entry = self._format_message(message, extra, category, status_code, severity)
        # Ensure all Enum values are JSON-serializable
        def _coerce(obj):
            if isinstance(obj, Enum):
                return obj.value
            if isinstance(obj, dict):
                return {k: _coerce(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [_coerce(v) for v in obj]
            return obj
        self.logger.log(level.value, json.dumps(_coerce(log_entry)))
    
    def debug(
        self,
        message: str,
        *args: Any,
        extra: Optional[Dict[str, Any]] = None,
        user_id: str = None,
        ecosystem_id: str = None,
        category: EventCategory = None,
        **kwargs,
    ):
        """
        Logging API compatibility:
        - Supports stdlib logging style: logger.debug("x=%s", x)
        - Preserves legacy usage: logger.debug("msg", {"k": "v"})
        """
        # Legacy: second positional arg is often `extra` dict
        if extra is None and len(args) == 1 and isinstance(args[0], dict):
            extra = args[0]
            args = ()

        if args:
            try:
                message = message % args
            except Exception:
                # Don't fail logging on formatting issues
                pass

        # **kwargs accepts standard logging params (exc_info, stack_info, etc.) for compatibility
        self._log(LogLevel.DEBUG, message, extra, user_id, ecosystem_id, category)
    
    def info(
        self,
        message: str,
        *args: Any,
        extra: Optional[Dict[str, Any]] = None,
        user_id: str = None,
        ecosystem_id: str = None,
        category: EventCategory = None,
        **kwargs,
    ):
        # Legacy: second positional arg is often `extra` dict
        if extra is None and len(args) == 1 and isinstance(args[0], dict):
            extra = args[0]
            args = ()

        if args:
            try:
                message = message % args
            except Exception:
                pass

        # **kwargs accepts standard logging params for compatibility
        self._log(LogLevel.INFO, message, extra, user_id, ecosystem_id, category)
    
    def warning(
        self,
        message: str,
        *args: Any,
        extra: Optional[Dict[str, Any]] = None,
        user_id: str = None,
        ecosystem_id: str = None,
        category: EventCategory = None,
        **kwargs,
    ):
        # Legacy: second positional arg is often `extra` dict
        if extra is None and len(args) == 1 and isinstance(args[0], dict):
            extra = args[0]
            args = ()

        if args:
            try:
                message = message % args
            except Exception:
                pass

        # **kwargs accepts standard logging params for compatibility
        self._log(LogLevel.WARNING, message, extra, user_id, ecosystem_id, category)
    
    def error(
        self,
        message: str,
        *args: Any,
        extra: Optional[Dict[str, Any]] = None,
        user_id: str = None,
        ecosystem_id: str = None,
        category: EventCategory = None,
        severity: ErrorSeverity = None,
        exc_info: bool = False,
        **kwargs,
    ):
        # Legacy: second positional arg is often `extra` dict
        if extra is None and len(args) == 1 and isinstance(args[0], dict):
            extra = args[0]
            args = ()

        if args:
            try:
                message = message % args
            except Exception:
                pass

        # exc_info and other standard logging params accepted for compatibility but not used
        # severity is ignored for base .error but accepted for compatibility
        self._log(LogLevel.ERROR, message, extra, user_id, ecosystem_id, category, severity)
    
    def critical(
        self,
        message: str,
        *args: Any,
        extra: Optional[Dict[str, Any]] = None,
        user_id: str = None,
        ecosystem_id: str = None,
        category: EventCategory = None,
        **kwargs,
    ):
        # Legacy: second positional arg is often `extra` dict
        if extra is None and len(args) == 1 and isinstance(args[0], dict):
            extra = args[0]
            args = ()

        if args:
            try:
                message = message % args
            except Exception:
                pass

        # **kwargs accepts standard logging params for compatibility
        self._log(LogLevel.CRITICAL, message, extra, user_id, ecosystem_id, category)
    
    def log_error(self, error: Exception, context: Optional[Dict[str, Any]] = None, 
                  user_id: str = None, ecosystem_id: str = None, category: EventCategory = None,
                  severity: ErrorSeverity = None):
        """Log error with enhanced categorization and tenant context"""
        error_info = self._categorize_error(error)
        severity = severity or self._determine_severity(error_info["category"])
        
        extra = {
            "error_type": error_info["category"].value,
            "error_message": str(error),
            "error_class": error.__class__.__name__,
            "traceback": traceback.format_exc(),
            "status_code": error_info.get("status_code"),
            "severity": severity.value,
            "is_client_error": error_info["category"] in [
                ErrorCategory.CLIENT_ERROR, 
                ErrorCategory.VALIDATION_ERROR,
                ErrorCategory.AUTH_ERROR,
                ErrorCategory.PERMISSION_ERROR,
                ErrorCategory.RESOURCE_ERROR
            ],
            "is_server_error": error_info["category"] in [
                ErrorCategory.SERVER_ERROR,
                ErrorCategory.DATABASE_ERROR,
                ErrorCategory.EXTERNAL_API_ERROR,
                ErrorCategory.AGENT_ERROR,
                ErrorCategory.CONVERSATION_ERROR,
                ErrorCategory.TOOL_ERROR,
                ErrorCategory.LLM_ERROR
            ],
            "is_retryable": self._is_retryable_error(error_info["category"]),
            "suggested_action": self._get_suggested_action(error_info["category"])
        }
        if context:
            extra["context"] = context
        
        # Include actual error message in log message for better visibility
        error_message = str(error) if error else "Unknown error"
        # Truncate very long error messages to avoid log bloat
        if len(error_message) > 500:
            error_message = error_message[:500] + "..."
        
        log_message = f"Error occurred: {error_info['category'].value} - {error_message}"
        self.error(log_message, extra, user_id, ecosystem_id, category, severity)
    
    def _categorize_error(self, error: Exception) -> Dict[str, Any]:
        """Enhanced error categorization with tenant context"""
        error_info = {"category": ErrorCategory.UNKNOWN_ERROR}
        
        # Check for HTTP status codes
        if hasattr(error, 'status_code'):
            status_code = error.status_code
            error_info["status_code"] = status_code
            
            if 400 <= status_code < 500:
                error_info["category"] = ErrorCategory.CLIENT_ERROR
                if status_code == 401:
                    error_info["category"] = ErrorCategory.AUTH_ERROR
                elif status_code == 403:
                    error_info["category"] = ErrorCategory.PERMISSION_ERROR
                elif status_code == 404:
                    error_info["category"] = ErrorCategory.RESOURCE_ERROR
                elif status_code == 422:
                    error_info["category"] = ErrorCategory.VALIDATION_ERROR
                elif status_code == 429:
                    error_info["category"] = ErrorCategory.RATE_LIMIT_ERROR
            elif 500 <= status_code < 600:
                error_info["category"] = ErrorCategory.SERVER_ERROR
        
        # Enhanced error type detection
        error_str = str(error).lower()
        if any(word in error_str for word in ["connection", "network", "timeout"]):
            error_info["category"] = ErrorCategory.NETWORK_ERROR
        elif any(word in error_str for word in ["database", "sql", "db"]):
            error_info["category"] = ErrorCategory.DATABASE_ERROR
        elif any(word in error_str for word in ["api", "external", "third-party"]):
            error_info["category"] = ErrorCategory.EXTERNAL_API_ERROR
        elif any(word in error_str for word in ["agent", "llm", "model"]):
            error_info["category"] = ErrorCategory.AGENT_ERROR
        elif any(word in error_str for word in ["conversation", "chat", "message"]):
            error_info["category"] = ErrorCategory.CONVERSATION_ERROR
        elif any(word in error_str for word in ["tool", "function"]):
            error_info["category"] = ErrorCategory.TOOL_ERROR
        elif any(word in error_str for word in ["provider", "openai", "gemini", "anthropic"]):
            error_info["category"] = ErrorCategory.PROVIDER_ERROR
        elif any(word in error_str for word in ["quota", "limit", "billing"]):
            error_info["category"] = ErrorCategory.QUOTA_ERROR
        elif any(word in error_str for word in ["config", "setting", "parameter"]):
            error_info["category"] = ErrorCategory.CONFIGURATION_ERROR
        
        return error_info
    
    def _determine_severity(self, error_category: ErrorCategory) -> ErrorSeverity:
        """Determine error severity based on category"""
        critical_errors = [
            ErrorCategory.DATABASE_ERROR,
            ErrorCategory.EXTERNAL_API_ERROR,
            ErrorCategory.CONFIGURATION_ERROR
        ]
        high_errors = [
            ErrorCategory.SERVER_ERROR,
            ErrorCategory.AUTH_ERROR,
            ErrorCategory.PERMISSION_ERROR
        ]
        medium_errors = [
            ErrorCategory.NETWORK_ERROR,
            ErrorCategory.TIMEOUT_ERROR,
            ErrorCategory.AGENT_ERROR,
            ErrorCategory.CONVERSATION_ERROR
        ]
        
        if error_category in critical_errors:
            return ErrorSeverity.CRITICAL
        elif error_category in high_errors:
            return ErrorSeverity.HIGH
        elif error_category in medium_errors:
            return ErrorSeverity.MEDIUM
        else:
            return ErrorSeverity.LOW
    
    def _is_retryable_error(self, error_category: ErrorCategory) -> bool:
        """Determine if error is retryable"""
        retryable_errors = [
            ErrorCategory.NETWORK_ERROR,
            ErrorCategory.TIMEOUT_ERROR,
            ErrorCategory.EXTERNAL_API_ERROR,
            ErrorCategory.RATE_LIMIT_ERROR,
            ErrorCategory.SERVER_ERROR
        ]
        return error_category in retryable_errors
    
    def _get_suggested_action(self, error_category: ErrorCategory) -> str:
        """Get suggested action for error resolution"""
        actions = {
            ErrorCategory.AUTH_ERROR: "Check authentication credentials",
            ErrorCategory.PERMISSION_ERROR: "Verify user permissions",
            ErrorCategory.VALIDATION_ERROR: "Review input data format",
            ErrorCategory.RESOURCE_ERROR: "Check if resource exists",
            ErrorCategory.RATE_LIMIT_ERROR: "Wait before retrying",
            ErrorCategory.QUOTA_ERROR: "Check usage limits",
            ErrorCategory.CONFIGURATION_ERROR: "Review system configuration",
            ErrorCategory.NETWORK_ERROR: "Check network connectivity",
            ErrorCategory.TIMEOUT_ERROR: "Try again with longer timeout",
            ErrorCategory.DATABASE_ERROR: "Check database connection",
            ErrorCategory.EXTERNAL_API_ERROR: "Verify external service status",
            ErrorCategory.AGENT_ERROR: "Review agent configuration",
            ErrorCategory.CONVERSATION_ERROR: "Check conversation context",
            ErrorCategory.TOOL_ERROR: "Verify tool configuration",
            ErrorCategory.PROVIDER_ERROR: "Check provider API status"
        }
        return actions.get(error_category, "Review error details and try again")
    
    def log_performance(self, metrics: PerformanceMetrics):
        """Log performance metrics with tenant context"""
        extra = metrics.to_dict()
        level = LogLevel.INFO if metrics.success else LogLevel.WARNING
        self._log(level, f"Performance: {metrics.operation_name}", extra, category=EventCategory.PERFORMANCE)
    
    def log_conversation_event(self, event_type: str, message: str, extra: Dict[str, Any] = None):
        """Log conversation-specific events with tenant context"""
        if extra is None:
            extra = {}
        
        # Add event type to extra
        extra["event_type"] = event_type
        
        # Create concise message with key metrics
        concise_message = message
        if "message_count" in extra:
            concise_message += f" ({extra['message_count']} messages)"
        if "duration_ms" in extra:
            concise_message += f" ({extra['duration_ms']:.2f}ms)"
        if "memory_message_count" in extra:
            concise_message += f" (memory: {extra['memory_message_count']} messages)"
        
        # Add detailed context for modal popup
        detailed_context = {
            "event_type": event_type,
            "original_message": message,
            "conversation_context": {
                "conversation_id": self.conversation_id,
                "session_id": self.session_id,
                "agent_id": self.agent_id,
                "user_id": self.user_id,
                "ecosystem_id": self.ecosystem_id,
                "ecosystem_name": self.ecosystem_name
            },
            "llm_context": {
                "provider": self.provider,
                "model": self.model
            },
            "request_context": {
                "request_id": self.request_id
            },
            "memory_context": {
                "memory_type": extra.get("memory_type", "ConversationBufferWindowMemory"),
                "memory_key": extra.get("memory_key", "chat_history"),
                "memory_window_size": extra.get("memory_window_size", 20),
                "loaded_message_count": extra.get("loaded_message_count", 0),
                "memory_message_count": extra.get("memory_message_count", 0),
                "memory_cleared": extra.get("memory_cleared", False)
            },
            "message_context": {
                "user_message": extra.get("user_message", ""),
                "agent_response": extra.get("agent_response", ""),
                "message_length": extra.get("message_length", 0),
                "response_length": extra.get("response_length", 0),
                "tokens_used": extra.get("tokens_used", 0),
                "confidence": extra.get("confidence", 0.0)
            },
            "performance_metrics": {
                "duration_ms": extra.get("duration_ms", 0),
                "llm_response_time": extra.get("llm_response_time", 0),
                "memory_load_time": extra.get("memory_load_time", 0),
                "total_tokens": extra.get("total_tokens", 0),
                "success": extra.get("success", True)
            },
            "agent_context": {
                "agent_name": extra.get("agent_name", ""),
                "agent_persona": extra.get("agent_persona", ""),
                "agent_capabilities": extra.get("agent_capabilities", []),
                "agent_tools": extra.get("agent_tools", []),
                "agent_confidence": extra.get("agent_confidence", 0.85)
            }
        }
        
        # Merge extra data into detailed context
        detailed_context.update(extra)
        
        self.info(concise_message, detailed_context, category=EventCategory.CONVERSATION)
    
    def log_agent_event(self, event_type: str, message: str, extra: Dict[str, Any] = None):
        """Log agent-specific events with tenant context"""
        if extra is None:
            extra = {}
        
        # Add event type to extra
        extra["event_type"] = event_type
        
        # Create concise message with key metrics
        concise_message = message
        if "agent_id" in extra:
            concise_message += f" (Agent {extra['agent_id']})"
        if "tools" in extra:
            tool_count = len(extra['tools']) if isinstance(extra['tools'], list) else 0
            concise_message += f" ({tool_count} tools)"
        if "temperature" in extra:
            concise_message += f" (temp: {extra['temperature']})"
        
        # Add detailed context for modal popup
        detailed_context = {
            "event_type": event_type,
            "original_message": message,
            "agent_context": {
                "agent_id": self.agent_id,
                "conversation_id": self.conversation_id,
                "session_id": self.session_id,
                "ecosystem_id": self.ecosystem_id,
                "ecosystem_name": self.ecosystem_name
            },
            "llm_context": {
                "provider": self.provider,
                "model": self.model
            },
            "user_context": {
                "user_id": self.user_id,
                "ecosystem_id": self.ecosystem_id
            }
        }
        
        # Merge extra data into detailed context
        detailed_context.update(extra)
        
        self.info(concise_message, detailed_context, category=EventCategory.AGENT)
    
    def log_tool_event(self, event_type: str, message: str, extra: Dict[str, Any] = None):
        """Log tool-specific events with tenant context"""
        if extra is None:
            extra = {}
        
        # Add event type to extra
        extra["event_type"] = event_type
        
        # Create concise message with key metrics
        concise_message = message
        if "tool_name" in extra:
            concise_message += f" ({extra['tool_name']})"
        if "duration_ms" in extra:
            concise_message += f" ({extra['duration_ms']:.2f}ms)"
        if "status" in extra:
            concise_message += f" ({extra['status']})"
        
        # Add detailed context for modal popup
        detailed_context = {
            "event_type": event_type,
            "original_message": message,
            "tool_context": {
                "tool_name": extra.get("tool_name"),
                "tool_input": extra.get("input"),
                "tool_output": extra.get("output"),
                "tool_status": extra.get("status")
            },
            "agent_context": {
                "agent_id": self.agent_id,
                "conversation_id": self.conversation_id,
                "session_id": self.session_id,
                "ecosystem_id": self.ecosystem_id
            },
            "llm_context": {
                "provider": self.provider,
                "model": self.model
            }
        }
        
        # Merge extra data into detailed context
        detailed_context.update(extra)
        
        self.info(concise_message, detailed_context, category=EventCategory.TOOL)
    
    def log_llm_event(self, event_type: str, message: str, extra: Dict[str, Any] = None):
        """Log LLM-specific events with tenant context"""
        if extra is None:
            extra = {}
        
        # Add event type to extra
        extra["event_type"] = event_type
        
        # Create concise message with key metrics
        concise_message = message
        if "provider" in extra:
            concise_message += f" ({extra['provider']})"
        if "model" in extra:
            concise_message += f" ({extra['model']})"
        if "tokens" in extra:
            concise_message += f" ({extra['tokens']} tokens)"
        if "duration_ms" in extra:
            concise_message += f" ({extra['duration_ms']:.2f}ms)"
        
        # Add detailed context for modal popup
        detailed_context = {
            "event_type": event_type,
            "original_message": message,
            "llm_context": {
                "provider": self.provider or extra.get("provider"),
                "model": self.model or extra.get("model"),
                "temperature": extra.get("temperature"),
                "max_tokens": extra.get("max_tokens"),
                "tokens_used": extra.get("tokens_used"),
                "response_time_ms": extra.get("response_time_ms")
            },
            "agent_context": {
                "agent_id": self.agent_id,
                "conversation_id": self.conversation_id,
                "session_id": self.session_id,
                "ecosystem_id": self.ecosystem_id
            },
            "user_context": {
                "user_id": self.user_id,
                "ecosystem_id": self.ecosystem_id
            }
        }
        
        # Merge extra data into detailed context
        detailed_context.update(extra)
        
        self.info(concise_message, detailed_context, category=EventCategory.LLM)

# Legacy StructuredLogger for backward compatibility
StructuredLogger = MultiTenantLogger

def performance_logger(operation_name: Optional[str] = None):
    """Decorator to log performance metrics for functions with tenant context"""
    def decorator(func):
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            op_name = operation_name or f"{func.__module__}.{func.__name__}"
            metrics = PerformanceMetrics().start(op_name)
            logger = MultiTenantLogger(func.__module__)
            
            # Extract context from kwargs
            user_id = kwargs.get("user_id") or getattr(kwargs.get("user", None), "id", None)
            ecosystem_id = kwargs.get("ecosystem_id")
            agent_id = kwargs.get("agent_id")
            conversation_id = kwargs.get("conversation_id")
            session_id = kwargs.get("session_id")
            provider = kwargs.get("provider")
            model = kwargs.get("model")
            tenant_id = kwargs.get("tenant_id")
            ecosystem_name = kwargs.get("ecosystem_name")
            
            logger.set_user_context(user_id, ecosystem_id)
            logger.set_agent_context(agent_id, conversation_id, session_id)
            logger.set_llm_context(provider, model)
            logger.set_tenant_context(tenant_id, ecosystem_id, ecosystem_name)
            
            try:
                result = await func(*args, **kwargs)
                metrics.end(success=True)
                logger.log_performance(metrics)
                return result
            except Exception as e:
                metrics.end(success=False, error_type=e.__class__.__name__)
                logger.log_performance(metrics)
                logger.log_error(e, {"function": op_name}, user_id, ecosystem_id)
                raise
        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            op_name = operation_name or f"{func.__module__}.{func.__name__}"
            metrics = PerformanceMetrics().start(op_name)
            logger = MultiTenantLogger(func.__module__)
            
            # Extract context from kwargs
            user_id = kwargs.get("user_id") or getattr(kwargs.get("user", None), "id", None)
            ecosystem_id = kwargs.get("ecosystem_id")
            agent_id = kwargs.get("agent_id")
            conversation_id = kwargs.get("conversation_id")
            session_id = kwargs.get("session_id")
            provider = kwargs.get("provider")
            model = kwargs.get("model")
            tenant_id = kwargs.get("tenant_id")
            ecosystem_name = kwargs.get("ecosystem_name")
            
            logger.set_user_context(user_id, ecosystem_id)
            logger.set_agent_context(agent_id, conversation_id, session_id)
            logger.set_llm_context(provider, model)
            logger.set_tenant_context(tenant_id, ecosystem_id, ecosystem_name)
            
            try:
                result = func(*args, **kwargs)
                metrics.end(success=True)
                logger.log_performance(metrics)
                return result
            except Exception as e:
                metrics.end(success=False, error_type=e.__class__.__name__)
                logger.log_performance(metrics)
                logger.log_error(e, {"function": op_name}, user_id, ecosystem_id)
                raise
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        else:
            return sync_wrapper
    return decorator

def request_logger(logger_name: str = "api"):
    """Decorator to log HTTP request/response details with tenant context"""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            logger = MultiTenantLogger(logger_name)
            request_id = str(uuid.uuid4())
            logger.set_request_id(request_id)
            
            # Extract context from kwargs
            user_id = kwargs.get("user_id") or getattr(kwargs.get("user", None), "id", None)
            ecosystem_id = kwargs.get("ecosystem_id")
            agent_id = kwargs.get("agent_id")
            conversation_id = kwargs.get("conversation_id")
            session_id = kwargs.get("session_id")
            provider = kwargs.get("provider")
            model = kwargs.get("model")
            tenant_id = kwargs.get("tenant_id")
            ecosystem_name = kwargs.get("ecosystem_name")
            
            logger.set_user_context(user_id, ecosystem_id)
            logger.set_agent_context(agent_id, conversation_id, session_id)
            logger.set_llm_context(provider, model)
            logger.set_tenant_context(tenant_id, ecosystem_id, ecosystem_name)
            
            request_info = {}
            if args and hasattr(args[0], 'method'):
                request_info = {
                    "method": args[0].method,
                    "url": str(args[0].url),
                    "path": str(args[0].url.path),
                    "query_params": dict(args[0].query_params),
                    "headers": dict(args[0].headers),
                    "client_ip": getattr(args[0], 'client', {}).get('host', 'unknown'),
                    "user_agent": args[0].headers.get('user-agent', 'unknown')
                }
            
            logger.info("Request started", {"request_info": request_info}, user_id, ecosystem_id, EventCategory.API)
            try:
                result = func(*args, **kwargs)
                logger.info("Request completed", {"status": "success"}, user_id, ecosystem_id, EventCategory.API)
                return result
            except Exception as e:
                logger.log_error(e, {"request_info": request_info}, user_id, ecosystem_id, EventCategory.API)
                raise
        return wrapper
    return decorator

# Global logger instances with tenant context support
api_logger = MultiTenantLogger("api")
db_logger = MultiTenantLogger("database")
provider_logger = MultiTenantLogger("providers")
chat_logger = MultiTenantLogger("chat")
agent_logger = MultiTenantLogger("agents")
tool_logger = MultiTenantLogger("tools")
llm_logger = MultiTenantLogger("llm")
tenant_logger = MultiTenantLogger("tenant")  # New: Tenant-specific logger

# Cache for logger instances to prevent duplicate handlers
_logger_cache: Dict[str, MultiTenantLogger] = {}

def get_logger(name: str) -> MultiTenantLogger:
    """
    Get a logger instance by name with tenant context support.
    
    Uses caching to prevent duplicate handler attachment when the same
    logger name is requested multiple times.
    """
    if name not in _logger_cache:
        _logger_cache[name] = MultiTenantLogger(name)
    return _logger_cache[name] 