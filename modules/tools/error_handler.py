"""
Tool Error Handler

Provides retry logic, error classification, and fallback tool resolution
for tool execution failures.
"""

import logging
import time
from typing import Dict, Any, Optional, Callable, List
from enum import Enum

logger = logging.getLogger(__name__)


class ErrorType(Enum):
    """Classification of tool execution errors."""
    TRANSIENT = "transient"  # Temporary failure, network, rate limit, timeout)
    PERMANENT = "permanent"  # Permanent failure (invalid input, auth error, not found)
    UNKNOWN = "unknown"  # Unknown error type


class ToolErrorHandler:
    """Handles tool execution errors with retry logic and fallback resolution."""
    
    # Retry configuration
    MAX_RETRIES = 3
    INITIAL_RETRY_DELAY = 1.0  # seconds
    MAX_RETRY_DELAY = 60.0  # seconds
    BACKOFF_MULTIPLIER = 2.0
    
    @staticmethod
    def classify_error(error: Exception) -> ErrorType:
        """
        Classify an error as transient or permanent.
        
        Args:
            error: Exception that occurred
            
        Returns:
            ErrorType classification
        """
        error_str = str(error).lower()
        error_type = type(error).__name__
        
        # Transient errors (should retry)
        transient_indicators = [
            "timeout",
            "connection",
            "network",
            "rate limit",
            "too many requests",
            "service unavailable",
            "temporary",
            "retry",
            "503",
            "502",
            "504",
            "429"
        ]
        
        # Permanent errors (should not retry)
        permanent_indicators = [
            "not found",
            "404",
            "unauthorized",
            "403",
            "forbidden",
            "invalid",
            "bad request",
            "400",
            "authentication",
            "authorization",
            "permission denied"
        ]
        
        # Check error message
        for indicator in transient_indicators:
            if indicator in error_str:
                return ErrorType.TRANSIENT
        
        for indicator in permanent_indicators:
            if indicator in error_str:
                return ErrorType.PERMANENT
        
        # Check error type
        transient_types = [
            "TimeoutError",
            "ConnectionError",
            "NetworkError",
            "RateLimitError"
        ]
        
        permanent_types = [
            "NotFoundError",
            "AuthenticationError",
            "AuthorizationError",
            "ValidationError"
        ]
        
        if error_type in transient_types:
            return ErrorType.TRANSIENT
        
        if error_type in permanent_types:
            return ErrorType.PERMANENT
        
        return ErrorType.UNKNOWN
    
    @staticmethod
    def calculate_retry_delay(attempt: int) -> float:
        """
        Calculate exponential backoff delay for retry attempt.
        
        Args:
            attempt: Retry attempt number (0-indexed)
            
        Returns:
            Delay in seconds
        """
        delay = ToolErrorHandler.INITIAL_RETRY_DELAY * (
            ToolErrorHandler.BACKOFF_MULTIPLIER ** attempt
        )
        return min(delay, ToolErrorHandler.MAX_RETRY_DELAY)
    
    @staticmethod
    def execute_with_retry(
        tool_func: Callable,
        tool_id: str,
        *args,
        max_retries: int = None,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Execute a tool function with automatic retry logic.
        
        Args:
            tool_func: Tool function to execute
            tool_id: Tool ID for logging
            *args: Positional arguments for tool function
            max_retries: Maximum retry attempts (default: MAX_RETRIES)
            **kwargs: Keyword arguments for tool function
            
        Returns:
            Dict with execution results:
                {
                    "success": bool,
                    "result": Any,
                    "error": str,
                    "attempts": int,
                    "error_type": ErrorType
                }
        """
        if max_retries is None:
            max_retries = ToolErrorHandler.MAX_RETRIES
        
        last_error = None
        error_type = ErrorType.UNKNOWN
        
        for attempt in range(max_retries + 1):
            try:
                result = tool_func(*args, **kwargs)
                return {
                    "success": True,
                    "result": result,
                    "error": None,
                    "attempts": attempt + 1,
                    "error_type": None
                }
            except Exception as e:
                last_error = e
                error_type = ToolErrorHandler.classify_error(e)
                
                # Don't retry permanent errors
                if error_type == ErrorType.PERMANENT:
                    logger.warning(
                        f"Tool {tool_id} failed with permanent error (attempt {attempt + 1}): {e}"
                    )
                    break
                
                # Don't retry on last attempt
                if attempt < max_retries:
                    delay = ToolErrorHandler.calculate_retry_delay(attempt)
                    logger.info(
                        f"Tool {tool_id} failed with transient error (attempt {attempt + 1}/{max_retries + 1}): {e}. "
                        f"Retrying in {delay:.1f}s..."
                    )
                    time.sleep(delay)
                else:
                    logger.error(
                        f"Tool {tool_id} failed after {max_retries + 1} attempts: {e}"
                    )
        
        return {
            "success": False,
            "result": None,
            "error": str(last_error),
            "attempts": max_retries + 1,
            "error_type": error_type.value
        }
    
    @staticmethod
    def resolve_fallback_tool(
        tool_id: str,
        error: Exception,
        fallback_map: Optional[Dict[str, List[str]]] = None
    ) -> Optional[str]:
        """
        Resolve a fallback tool for a failed tool.
        
        Args:
            tool_id: Failed tool ID
            error: Error that occurred
            fallback_map: Optional mapping of tool_id -> list of fallback tool IDs
            
        Returns:
            Fallback tool ID or None if no fallback available
        """
        if fallback_map and tool_id in fallback_map:
            fallbacks = fallback_map[tool_id]
            logger.info(
                f"Tool {tool_id} failed, trying fallback tools: {fallbacks}"
            )
            return fallbacks[0] if fallbacks else None
        
        # Default fallback mappings
        default_fallbacks = {
            "tavily_search_tool": ["web_search_tool", "browser_tool"],
            "web_search_tool": ["tavily_search_tool", "browser_tool"],
            "browser_tool": ["tavily_search_tool", "web_search_tool"],
        }
        
        if tool_id in default_fallbacks:
            fallbacks = default_fallbacks[tool_id]
            logger.info(
                f"Tool {tool_id} failed, trying default fallback: {fallbacks[0]}"
            )
            return fallbacks[0]
        
        return None


# Singleton instance
_error_handler_instance: Optional[ToolErrorHandler] = None


def get_error_handler() -> ToolErrorHandler:
    """Get the singleton error handler instance."""
    global _error_handler_instance
    if _error_handler_instance is None:
        _error_handler_instance = ToolErrorHandler()
    return _error_handler_instance







































