"""
Enhanced Error Handling System

This module provides standardized error handling with categorization and retry strategies
for all providers and models in the LaborForge system. Integrates with existing logging
infrastructure and distinguishes between system errors (deterministic code issues) and
agent errors (non-deterministic prompt/model issues).
"""

import logging
import time
import traceback
from enum import Enum
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from datetime import datetime, timedelta

# Import existing logging infrastructure
from modules.log_handlers_utils import StructuredLogger, ErrorCategory as LoggingErrorCategory, EventCategory

logger = logging.getLogger(__name__)

class ErrorCategory(Enum):
    """Standard error categories across all providers."""
    NETWORK = "network"
    PARSING = "parsing"
    PROVIDER = "provider"
    VALIDATION = "validation"
    AUTHENTICATION = "authentication"
    RATE_LIMIT = "rate_limit"
    QUOTA_EXCEEDED = "quota_exceeded"
    MODEL_NOT_FOUND = "model_not_found"
    INVALID_REQUEST = "invalid_request"
    TIMEOUT = "timeout"
    UNKNOWN = "unknown"

class ErrorType(Enum):
    """Distinguish between system errors (deterministic code issues) and agent errors (non-deterministic prompt/model issues)."""
    SYSTEM = "system"      # Deterministic code issues (bugs, DB errors, validation failures)
    AGENT = "agent"        # Non-deterministic issues (prompt problems, model responses, LLM errors)

class ErrorSeverity(Enum):
    """Error severity levels."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

@dataclass
class ErrorResponse:
    """Standardized error response with system vs agent distinction."""
    category: ErrorCategory
    severity: ErrorSeverity
    message: str
    code: str
    error_type: ErrorType = ErrorType.SYSTEM  # Default to system error
    details: Optional[Dict[str, Any]] = None
    retry_after: Optional[int] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    timestamp: datetime = None
    status_code: int = 500  # Default HTTP status code
    
    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now()
        
        # Set appropriate status code based on category
        if self.category == ErrorCategory.AUTHENTICATION:
            self.status_code = 401
        elif self.category == ErrorCategory.VALIDATION:
            self.status_code = 400
        elif self.category == ErrorCategory.MODEL_NOT_FOUND:
            self.status_code = 404
        elif self.category == ErrorCategory.RATE_LIMIT:
            self.status_code = 429
        elif self.category == ErrorCategory.QUOTA_EXCEEDED:
            self.status_code = 402
        elif self.category == ErrorCategory.NETWORK:
            self.status_code = 503
        elif self.category == ErrorCategory.TIMEOUT:
            self.status_code = 408
        else:
            self.status_code = 500

class RetryStrategy:
    """Retry strategy for different error types."""
    
    def __init__(self):
        self.strategies = {
            ErrorCategory.NETWORK: {
                "max_retries": 3,
                "base_delay": 1,
                "max_delay": 30,
                "backoff_multiplier": 2,
                "retryable": True
            },
            ErrorCategory.RATE_LIMIT: {
                "max_retries": 5,
                "base_delay": 5,
                "max_delay": 300,
                "backoff_multiplier": 2,
                "retryable": True
            },
            ErrorCategory.QUOTA_EXCEEDED: {
                "max_retries": 0,
                "base_delay": 0,
                "max_delay": 0,
                "backoff_multiplier": 0,
                "retryable": False
            },
            ErrorCategory.AUTHENTICATION: {
                "max_retries": 0,
                "base_delay": 0,
                "max_delay": 0,
                "backoff_multiplier": 0,
                "retryable": False
            },
            ErrorCategory.VALIDATION: {
                "max_retries": 0,
                "base_delay": 0,
                "max_delay": 0,
                "backoff_multiplier": 0,
                "retryable": False
            },
            ErrorCategory.PARSING: {
                "max_retries": 1,
                "base_delay": 1,
                "max_delay": 5,
                "backoff_multiplier": 1,
                "retryable": True
            },
            ErrorCategory.TIMEOUT: {
                "max_retries": 2,
                "base_delay": 2,
                "max_delay": 10,
                "backoff_multiplier": 1.5,
                "retryable": True
            },
            ErrorCategory.PROVIDER: {
                "max_retries": 2,
                "base_delay": 3,
                "max_delay": 15,
                "backoff_multiplier": 1.5,
                "retryable": True
            },
            ErrorCategory.UNKNOWN: {
                "max_retries": 1,
                "base_delay": 1,
                "max_delay": 5,
                "backoff_multiplier": 1,
                "retryable": True
            }
        }
    
    def get_retry_delay(self, error_category: ErrorCategory, attempt: int = 1) -> Optional[int]:
        """Get retry delay for error category and attempt number."""
        strategy = self.strategies.get(error_category, self.strategies[ErrorCategory.UNKNOWN])
        
        if not strategy["retryable"] or attempt > strategy["max_retries"]:
            return None
        
        delay = strategy["base_delay"] * (strategy["backoff_multiplier"] ** (attempt - 1))
        return min(delay, strategy["max_delay"])
    
    def should_retry(self, error_category: ErrorCategory, attempt: int = 1) -> bool:
        """Determine if error should be retried."""
        strategy = self.strategies.get(error_category, self.strategies[ErrorCategory.UNKNOWN])
        return strategy["retryable"] and attempt <= strategy["max_retries"]

class ErrorHandler:
    """Enhanced error handler with system vs agent distinction and logging integration."""
    
    def __init__(self):
        self.error_patterns = self._initialize_error_patterns()
        self.retry_strategy = RetryStrategy()
        self.provider_error_handlers = self._initialize_provider_handlers()
        # Use existing structured logger
        self.logger = StructuredLogger("error_handler")
        # Initialize system vs agent error patterns
        self.system_error_patterns = self._initialize_system_error_patterns()
        self.agent_error_patterns = self._initialize_agent_error_patterns()
    
    def handle_error(self, error: Exception, provider: str = None, model: str = None) -> ErrorResponse:
        """Categorize and handle errors with appropriate strategies."""
        error_info = self._categorize_error(error)
        
        # Determine if this is a system or agent error
        error_info.error_type = self._determine_error_type(error, provider, model)
        
        # Apply provider-specific error handling
        if provider:
            error_info = self._apply_provider_specific_handling(error_info, provider, model)
        
        # Determine retry strategy
        retry_delay = self.retry_strategy.get_retry_delay(error_info.category)
        if retry_delay:
            error_info.retry_after = retry_delay
        
        # Add provider and model info
        error_info.provider = provider
        error_info.model = model
        
        # Log with enhanced context using existing structured logger
        self._log_error_with_context(error_info, error)
        
        return error_info
    
    def handle_system_error(self, error: Exception) -> ErrorResponse:
        """Handle deterministic system errors (code bugs, DB issues, validation failures, etc.)."""
        error_info = self._categorize_error(error)
        error_info.error_type = ErrorType.SYSTEM
        
        # Log system error with appropriate context
        self._log_error_with_context(error_info, error, EventCategory.SYSTEM)
        
        return error_info
    
    def handle_agent_error(self, error: Exception, provider: str = None, model: str = None) -> ErrorResponse:
        """Handle non-deterministic agent errors (prompt issues, model responses, LLM errors)."""
        error_info = self._categorize_error(error)
        error_info.error_type = ErrorType.AGENT
        error_info.provider = provider
        error_info.model = model
        
        # Apply provider-specific handling for agent errors
        if provider:
            error_info = self._apply_provider_specific_handling(error_info, provider, model)
        
        # Log agent error with appropriate context
        self._log_error_with_context(error_info, error, EventCategory.LLM, provider, model)
        
        return error_info
    
    def _determine_error_type(self, error: Exception, provider: str = None, model: str = None) -> ErrorType:
        """Determine if error is system (deterministic) or agent (non-deterministic)."""
        error_message = str(error).lower()
        error_type = type(error).__name__.lower()
        
        # System errors (deterministic code issues)
        system_patterns = [
            'database', 'sql', 'connection', 'validation', 'invalid', 'not found',
            'permission', 'unauthorized', 'forbidden', 'timeout', 'network',
            'syntax', 'type', 'attribute', 'index', 'key', 'constraint'
        ]
        
        # Agent errors (non-deterministic LLM/prompt issues)
        agent_patterns = [
            'model', 'llm', 'prompt', 'response', 'parsing', 'format',
            'context', 'token', 'quota', 'rate limit', 'safety', 'filter',
            'content policy', 'inappropriate', 'blocked'
        ]
        
        # Check for system error patterns
        if any(pattern in error_message for pattern in system_patterns):
            return ErrorType.SYSTEM
        
        # Check for agent error patterns
        if any(pattern in error_message for pattern in agent_patterns):
            return ErrorType.AGENT
        
        # Provider-specific determination
        if provider and model:
            # LLM-related errors are typically agent errors
            if provider in ['openai', 'anthropic', 'gemini', 'ollama', 'huggingface']:
                return ErrorType.AGENT
        
        # Default to system error for unknown cases
        return ErrorType.SYSTEM
    
    def _log_error_with_context(self, error_info: ErrorResponse, original_error: Exception, 
                               category: EventCategory = None, provider: str = None, model: str = None):
        """Log error with enhanced context using existing structured logger."""
        context = {
            "error_category": error_info.category.value,
            "error_type": error_info.error_type.value,
            "error_code": error_info.code,
            "severity": error_info.severity.value,
            "retry_after": error_info.retry_after,
            "provider": provider or error_info.provider,
            "model": model or error_info.model,
            "original_error_type": type(original_error).__name__,
            "traceback": traceback.format_exc()
        }
        
        # Use existing structured logger with appropriate category
        if category is None:
            category = EventCategory.SYSTEM if error_info.error_type == ErrorType.SYSTEM else EventCategory.LLM
        
        self.logger.log_error(original_error, context, category=category)
    
    def _categorize_error(self, error: Exception) -> ErrorResponse:
        """Categorize error based on type and message."""
        error_message = str(error).lower()
        error_type = type(error).__name__.lower()

        # Check timeout FIRST (before network) since timeout is more specific
        # and 'timeout' would otherwise match the network patterns
        if any(pattern in error_message for pattern in ['timeout', 'timed out', 'deadline']):
            return ErrorResponse(
                category=ErrorCategory.TIMEOUT,
                severity=ErrorSeverity.MEDIUM,
                message=str(error),
                code="TIMEOUT_ERROR"
            )

        # Network errors (check after timeout to avoid false matches)
        if any(pattern in error_message for pattern in ['connection', 'network', 'dns', 'socket']):
            return ErrorResponse(
                category=ErrorCategory.NETWORK,
                severity=ErrorSeverity.MEDIUM,
                message=str(error),
                code="NETWORK_ERROR"
            )

        # Rate limit errors
        if any(pattern in error_message for pattern in ['rate limit', 'too many requests', '429']):
            return ErrorResponse(
                category=ErrorCategory.RATE_LIMIT,
                severity=ErrorSeverity.MEDIUM,
                message=str(error),
                code="RATE_LIMIT_ERROR"
            )
        
        # Quota exceeded errors
        if any(pattern in error_message for pattern in ['quota', 'quota exceeded', 'billing', 'payment']):
            return ErrorResponse(
                category=ErrorCategory.QUOTA_EXCEEDED,
                severity=ErrorSeverity.HIGH,
                message=str(error),
                code="QUOTA_EXCEEDED_ERROR"
            )
        
        # Authentication errors
        if any(pattern in error_message for pattern in ['unauthorized', 'invalid api key', '401', '403', 'authentication']):
            return ErrorResponse(
                category=ErrorCategory.AUTHENTICATION,
                severity=ErrorSeverity.HIGH,
                message=str(error),
                code="AUTH_ERROR"
            )
        
        # Validation errors
        if any(pattern in error_message for pattern in ['validation', 'invalid', 'bad request', '400']):
            return ErrorResponse(
                category=ErrorCategory.VALIDATION,
                severity=ErrorSeverity.MEDIUM,
                message=str(error),
                code="VALIDATION_ERROR"
            )
        
        # Model not found errors
        if any(pattern in error_message for pattern in ['model not found', 'model does not exist', '404']):
            return ErrorResponse(
                category=ErrorCategory.MODEL_NOT_FOUND,
                severity=ErrorSeverity.HIGH,
                message=str(error),
                code="MODEL_NOT_FOUND_ERROR"
            )
        
        # Parsing errors
        if any(pattern in error_message for pattern in ['parsing', 'parse', 'json', 'format']):
            return ErrorResponse(
                category=ErrorCategory.PARSING,
                severity=ErrorSeverity.MEDIUM,
                message=str(error),
                code="PARSING_ERROR"
            )
        
        # Provider-specific errors
        if any(pattern in error_message for pattern in ['provider', 'service', 'api']):
            return ErrorResponse(
                category=ErrorCategory.PROVIDER,
                severity=ErrorSeverity.MEDIUM,
                message=str(error),
                code="PROVIDER_ERROR"
            )
        
        # Default to unknown
        return ErrorResponse(
            category=ErrorCategory.UNKNOWN,
            severity=ErrorSeverity.MEDIUM,
            message=str(error),
            code="UNKNOWN_ERROR"
        )
    
    def _apply_provider_specific_handling(self, error_info: ErrorResponse, provider: str, model: str) -> ErrorResponse:
        """Apply provider-specific error handling."""
        handler = self.provider_error_handlers.get(provider)
        if handler:
            return handler(error_info, model)
        return error_info
    
    def _initialize_error_patterns(self) -> Dict[str, List[str]]:
        """Initialize error patterns for different categories."""
        return {
            "network": [
                "connection", "timeout", "network", "dns", "socket", "connection refused",
                "connection reset", "network unreachable", "host unreachable"
            ],
            "rate_limit": [
                "rate limit", "too many requests", "429", "rate exceeded", "throttling"
            ],
            "quota": [
                "quota", "quota exceeded", "billing", "payment", "credit", "usage limit"
            ],
            "auth": [
                "unauthorized", "invalid api key", "401", "403", "authentication", "forbidden"
            ],
            "validation": [
                "validation", "invalid", "bad request", "400", "malformed", "invalid format"
            ],
            "model": [
                "model not found", "model does not exist", "404", "model unavailable"
            ],
            "timeout": [
                "timeout", "timed out", "deadline", "request timeout"
            ],
            "parsing": [
                "parsing", "parse", "json", "format", "syntax", "malformed response"
            ]
        }
    
    def _initialize_system_error_patterns(self) -> List[str]:
        """Initialize patterns for system errors (deterministic code issues)."""
        return [
            'database', 'sql', 'connection', 'validation', 'invalid', 'not found',
            'permission', 'unauthorized', 'forbidden', 'timeout', 'network',
            'syntax', 'type', 'attribute', 'index', 'key', 'constraint',
            'import', 'module', 'class', 'function', 'method', 'argument',
            'file', 'directory', 'path', 'io', 'memory', 'resource'
        ]
    
    def _initialize_agent_error_patterns(self) -> List[str]:
        """Initialize patterns for agent errors (non-deterministic LLM/prompt issues)."""
        return [
            'model', 'llm', 'prompt', 'response', 'parsing', 'format',
            'context', 'token', 'quota', 'rate limit', 'safety', 'filter',
            'content policy', 'inappropriate', 'blocked', 'generation',
            'completion', 'streaming', 'chunk', 'message', 'conversation'
        ]
    
    def _initialize_provider_handlers(self) -> Dict[str, callable]:
        """Initialize provider-specific error handlers."""
        return {
            "openai": self._handle_openai_error,
            "anthropic": self._handle_anthropic_error,
            "gemini": self._handle_gemini_error,
            "ollama": self._handle_ollama_error,
            "huggingface": self._handle_huggingface_error,
            "deepseek": self._handle_deepseek_error,
            "mistral": self._handle_mistral_error,
            "groq": self._handle_groq_error,
            "openrouter": self._handle_openrouter_error,
        }
    
    def _handle_openai_error(self, error_info: ErrorResponse, model: str) -> ErrorResponse:
        """Handle OpenAI-specific errors."""
        error_message = error_info.message.lower()
        
        # OpenAI-specific error patterns
        if "context_length_exceeded" in error_message:
            error_info.category = ErrorCategory.VALIDATION
            error_info.message = "Request exceeds model's context length limit"
            error_info.code = "CONTEXT_LENGTH_EXCEEDED"
        
        elif "insufficient_quota" in error_message:
            error_info.category = ErrorCategory.QUOTA_EXCEEDED
            error_info.message = "OpenAI API quota exceeded"
            error_info.code = "INSUFFICIENT_QUOTA"
        
        elif "model_not_found" in error_message:
            error_info.category = ErrorCategory.MODEL_NOT_FOUND
            error_info.message = f"Model {model} not found in OpenAI"
            error_info.code = "MODEL_NOT_FOUND"
        
        return error_info
    
    def _handle_anthropic_error(self, error_info: ErrorResponse, model: str) -> ErrorResponse:
        """Handle Anthropic-specific errors."""
        error_message = error_info.message.lower()
        
        # Anthropic-specific error patterns
        if "input_too_long" in error_message:
            error_info.category = ErrorCategory.VALIDATION
            error_info.message = "Request exceeds Claude's input length limit"
            error_info.code = "INPUT_TOO_LONG"
        
        elif "rate_limit" in error_message:
            error_info.category = ErrorCategory.RATE_LIMIT
            error_info.message = "Anthropic API rate limit exceeded"
            error_info.code = "RATE_LIMIT"
        
        return error_info
    
    def _handle_gemini_error(self, error_info: ErrorResponse, model: str) -> ErrorResponse:
        """Handle Gemini-specific errors."""
        error_message = error_info.message.lower()
        
        # Gemini-specific error patterns
        if "quota_exceeded" in error_message:
            error_info.category = ErrorCategory.QUOTA_EXCEEDED
            error_info.message = "Gemini API quota exceeded"
            error_info.code = "QUOTA_EXCEEDED"
        
        elif "safety_filter" in error_message:
            error_info.category = ErrorCategory.VALIDATION
            error_info.message = "Request blocked by Gemini safety filter"
            error_info.code = "SAFETY_FILTER"
        
        return error_info
    
    def _handle_ollama_error(self, error_info: ErrorResponse, model: str) -> ErrorResponse:
        """Handle Ollama-specific errors."""
        error_message = error_info.message.lower()
        
        # Ollama-specific error patterns
        if "model not found" in error_message:
            error_info.category = ErrorCategory.MODEL_NOT_FOUND
            error_info.message = f"Model {model} not found in Ollama"
            error_info.code = "MODEL_NOT_FOUND"
        
        elif "connection refused" in error_message:
            error_info.category = ErrorCategory.NETWORK
            error_info.message = "Ollama service not running or not accessible"
            error_info.code = "OLLAMA_NOT_RUNNING"
        
        return error_info
    
    def _handle_huggingface_error(self, error_info: ErrorResponse, model: str) -> ErrorResponse:
        """Handle HuggingFace-specific errors."""
        error_message = error_info.message.lower()
        
        # HuggingFace-specific error patterns
        if "model is currently loading" in error_message:
            error_info.category = ErrorCategory.PROVIDER
            error_info.message = "HuggingFace model is still loading"
            error_info.code = "MODEL_LOADING"
            error_info.retry_after = 30  # Retry after 30 seconds
        
        elif "quota exceeded" in error_message:
            error_info.category = ErrorCategory.QUOTA_EXCEEDED
            error_info.message = "HuggingFace API quota exceeded"
            error_info.code = "QUOTA_EXCEEDED"
        
        return error_info
    
    def _handle_deepseek_error(self, error_info: ErrorResponse, model: str) -> ErrorResponse:
        """Handle DeepSeek-specific errors."""
        error_message = error_info.message.lower()
        
        # DeepSeek-specific error patterns
        if "rate limit" in error_message:
            error_info.category = ErrorCategory.RATE_LIMIT
            error_info.message = "DeepSeek API rate limit exceeded"
            error_info.code = "RATE_LIMIT"
        
        return error_info
    
    def _handle_mistral_error(self, error_info: ErrorResponse, model: str) -> ErrorResponse:
        """Handle Mistral-specific errors."""
        error_message = error_info.message.lower()
        
        # Mistral-specific error patterns
        if "rate limit" in error_message:
            error_info.category = ErrorCategory.RATE_LIMIT
            error_info.message = "Mistral API rate limit exceeded"
            error_info.code = "RATE_LIMIT"
        
        return error_info
    
    def _handle_groq_error(self, error_info: ErrorResponse, model: str) -> ErrorResponse:
        """Handle Groq-specific errors."""
        error_message = error_info.message.lower()
        
        # Groq-specific error patterns
        if "rate limit" in error_message:
            error_info.category = ErrorCategory.RATE_LIMIT
            error_info.message = "Groq API rate limit exceeded"
            error_info.code = "RATE_LIMIT"
        
        return error_info
    
    def _handle_openrouter_error(self, error_info: ErrorResponse, model: str) -> ErrorResponse:
        """Handle OpenRouter-specific errors."""
        error_message = error_info.message.lower()
        
        # OpenRouter-specific error patterns
        if "rate limit" in error_message:
            error_info.category = ErrorCategory.RATE_LIMIT
            error_info.message = "OpenRouter API rate limit exceeded"
            error_info.code = "RATE_LIMIT"
        
        elif "quota exceeded" in error_message:
            error_info.category = ErrorCategory.QUOTA_EXCEEDED
            error_info.message = "OpenRouter API quota exceeded"
            error_info.code = "QUOTA_EXCEEDED"
        
        return error_info
    
    def should_retry(self, error_response: ErrorResponse, attempt: int = 1) -> bool:
        """Determine if error should be retried."""
        return self.retry_strategy.should_retry(error_response.category, attempt)
    
    def get_retry_delay(self, error_response: ErrorResponse, attempt: int = 1) -> Optional[int]:
        """Get retry delay for error response and attempt number."""
        return self.retry_strategy.get_retry_delay(error_response.category, attempt)
    
    def format_error_for_api(self, error_response: ErrorResponse) -> Dict[str, Any]:
        """Format error response for API response."""
        return {
            "error": error_response.message,
            "category": error_response.category.value,
            "error_type": error_response.error_type.value,  # system or agent
            "severity": error_response.severity.value,
            "code": error_response.code,
            "status_code": error_response.status_code,
            "retry_after": error_response.retry_after,
            "provider": error_response.provider,
            "model": error_response.model,
            "timestamp": error_response.timestamp.isoformat(),
            "details": error_response.details
        }

# Global error handler instance
error_handler = ErrorHandler()


# --- Secure API Error Helpers ---

import uuid
from fastapi import HTTPException


def create_safe_500_error(
    error: Exception,
    context: str = "operation",
    logger_instance: logging.Logger = None
) -> HTTPException:
    """
    Create a safe 500 error that logs the real error but returns a generic message.

    This prevents internal error details (paths, SQL, stack traces) from being
    exposed to API clients while still logging the full error for debugging.

    Args:
        error: The actual exception that occurred
        context: Brief description of what operation failed (e.g., "credential update")
        logger_instance: Optional logger to use (defaults to module logger)

    Returns:
        HTTPException with generic message and error reference ID
    """
    error_id = str(uuid.uuid4())[:8]  # Short ID for easier reference
    log = logger_instance or logger

    log.error(
        f"API Error [{error_id}] during {context}: {type(error).__name__}: {error}",
        exc_info=True,
        extra={"error_id": error_id, "context": context}
    )

    return HTTPException(
        status_code=500,
        detail=f"An internal error occurred. Reference: {error_id}"
    )


def create_safe_error(
    error: Exception,
    status_code: int = 500,
    context: str = "operation",
    logger_instance: logging.Logger = None
) -> HTTPException:
    """
    Create a safe error for any status code.

    For 400-level errors, considers if the error message is safe to expose.
    For 500-level errors, always uses generic message.
    """
    error_id = str(uuid.uuid4())[:8]
    log = logger_instance or logger

    log.error(
        f"API Error [{error_id}] ({status_code}) during {context}: {type(error).__name__}: {error}",
        exc_info=True,
        extra={"error_id": error_id, "context": context, "status_code": status_code}
    )

    if status_code >= 500:
        detail = f"An internal error occurred. Reference: {error_id}"
    else:
        # For 400-level, use generic message unless it's a validation error type
        # that's safe to expose (e.g., ValueError with no internal info)
        error_msg = str(error)
        # Check if error message contains potentially sensitive patterns
        sensitive_patterns = [
            'sql', 'query', 'database', 'connection', 'path', 'file',
            'traceback', 'module', 'class', '/home/', '/var/', 'c:\\',
            'api_key', 'secret', 'password', 'token', 'credential'
        ]
        is_sensitive = any(p in error_msg.lower() for p in sensitive_patterns)

        if is_sensitive:
            detail = f"Request failed. Reference: {error_id}"
        else:
            detail = error_msg

    return HTTPException(status_code=status_code, detail=detail) 