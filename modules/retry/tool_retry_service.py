"""
Tool Call Retry Service

This module provides intelligent retry mechanisms for failed tool calls,
including pattern-based retry strategies, exponential backoff, and circuit breaker patterns.
"""

from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass
from enum import Enum
from datetime import datetime, timedelta, timezone
import time
import random
import asyncio
from modules.log_handlers_utils import get_logger

logger = get_logger("tool_retry")

class RetryStrategy(Enum):
    """Retry strategy types."""
    IMMEDIATE = "immediate"
    EXPONENTIAL_BACKOFF = "exponential_backoff"
    LINEAR_BACKOFF = "linear_backoff"
    RANDOM_BACKOFF = "random_backoff"
    CIRCUIT_BREAKER = "circuit_breaker"

class ErrorType(Enum):
    """Error type classifications."""
    NETWORK_ERROR = "network_error"
    TIMEOUT_ERROR = "timeout_error"
    RATE_LIMIT_ERROR = "rate_limit_error"
    AUTHENTICATION_ERROR = "authentication_error"
    VALIDATION_ERROR = "validation_error"
    UNKNOWN_ERROR = "unknown_error"

@dataclass
class RetryConfig:
    """Configuration for retry behavior."""
    max_retries: int = 3
    base_delay_ms: int = 1000
    max_delay_ms: int = 30000
    backoff_multiplier: float = 2.0
    jitter: bool = True
    strategy: RetryStrategy = RetryStrategy.EXPONENTIAL_BACKOFF
    circuit_breaker_threshold: int = 5
    circuit_breaker_timeout_ms: int = 60000

@dataclass
class RetryAttempt:
    """Represents a single retry attempt."""
    attempt_number: int
    timestamp: datetime
    delay_ms: int
    success: bool
    error_message: Optional[str] = None
    error_type: Optional[ErrorType] = None

@dataclass
class RetryResult:
    """Result of a retry operation."""
    success: bool
    total_attempts: int
    attempts: List[RetryAttempt]
    final_error: Optional[str] = None
    total_duration_ms: int = 0

class ToolRetryService:
    """Service for managing tool call retries."""
    
    def __init__(self):
        self.retry_configs: Dict[str, RetryConfig] = {}
        self.circuit_breakers: Dict[str, Dict[str, Any]] = {}
        self.error_patterns: Dict[str, List[ErrorType]] = {}
        self._default_config = RetryConfig()
    
    def get_retry_config(self, tool_id: str) -> RetryConfig:
        """Get retry configuration for a tool."""
        return self.retry_configs.get(tool_id, self._default_config)
    
    def set_retry_config(self, tool_id: str, config: RetryConfig) -> None:
        """Set retry configuration for a tool."""
        self.retry_configs[tool_id] = config
        logger.info(f"Set retry config for {tool_id}: {config}")
    
    def classify_error(self, error: Exception) -> ErrorType:
        """Classify an error type for retry strategy selection."""
        error_str = str(error).lower()
        
        if any(keyword in error_str for keyword in ['network', 'connection', 'unreachable', 'timeout']):
            return ErrorType.NETWORK_ERROR
        elif any(keyword in error_str for keyword in ['timeout', 'timed out']):
            return ErrorType.TIMEOUT_ERROR
        elif any(keyword in error_str for keyword in ['rate limit', 'too many requests', '429']):
            return ErrorType.RATE_LIMIT_ERROR
        elif any(keyword in error_str for keyword in ['auth', 'unauthorized', '401', '403']):
            return ErrorType.AUTHENTICATION_ERROR
        elif any(keyword in error_str for keyword in ['validation', 'invalid', 'bad request', '400']):
            return ErrorType.VALIDATION_ERROR
        else:
            return ErrorType.UNKNOWN_ERROR
    
    def should_retry(self, error: Exception, tool_id: str, attempt_count: int) -> bool:
        """Determine if a tool call should be retried."""
        config = self.get_retry_config(tool_id)
        error_type = self.classify_error(error)
        
        # Don't retry if we've exceeded max retries
        if attempt_count >= config.max_retries:
            return False
        
        # Don't retry certain error types
        if error_type in [ErrorType.AUTHENTICATION_ERROR, ErrorType.VALIDATION_ERROR]:
            return False
        
        # Check circuit breaker
        if self._is_circuit_open(tool_id):
            return False
        
        return True
    
    def calculate_delay(self, tool_id: str, attempt_count: int, error_type: ErrorType) -> int:
        """Calculate delay for next retry attempt."""
        config = self.get_retry_config(tool_id)
        
        if config.strategy == RetryStrategy.IMMEDIATE:
            return 0
        elif config.strategy == RetryStrategy.EXPONENTIAL_BACKOFF:
            delay = min(
                config.base_delay_ms * (config.backoff_multiplier ** attempt_count),
                config.max_delay_ms
            )
        elif config.strategy == RetryStrategy.LINEAR_BACKOFF:
            delay = min(
                config.base_delay_ms * (attempt_count + 1),
                config.max_delay_ms
            )
        elif config.strategy == RetryStrategy.RANDOM_BACKOFF:
            delay = random.randint(
                config.base_delay_ms,
                min(config.base_delay_ms * (attempt_count + 1), config.max_delay_ms)
            )
        else:
            delay = config.base_delay_ms
        
        # Add jitter to prevent thundering herd
        if config.jitter:
            jitter = random.uniform(0.1, 0.3) * delay
            delay = int(delay + jitter)
        
        # Special handling for rate limit errors
        if error_type == ErrorType.RATE_LIMIT_ERROR:
            delay = max(delay, 5000)  # Minimum 5 seconds for rate limits
        
        return delay
    
    async def retry_tool_call(self, tool_call_func, tool_id: str, *args, **kwargs) -> RetryResult:
        """Execute a tool call with retry logic."""
        start_time = time.time()
        attempts = []
        last_error = None
        
        for attempt_num in range(self.get_retry_config(tool_id).max_retries + 1):
            try:
                # Execute the tool call
                result = await tool_call_func(*args, **kwargs)
                
                # Success - record attempt and return
                attempt = RetryAttempt(
                    attempt_number=attempt_num,
                    timestamp=datetime.now(timezone.utc),
                    delay_ms=0,
                    success=True
                )
                attempts.append(attempt)
                
                # Update circuit breaker on success
                self._record_success(tool_id)
                
                total_duration = int((time.time() - start_time) * 1000)
                return RetryResult(
                    success=True,
                    total_attempts=attempt_num + 1,
                    attempts=attempts,
                    total_duration_ms=total_duration
                )
                
            except Exception as e:
                last_error = e
                error_type = self.classify_error(e)
                
                # Record the failed attempt
                attempt = RetryAttempt(
                    attempt_number=attempt_num,
                    timestamp=datetime.now(timezone.utc),
                    delay_ms=0,
                    success=False,
                    error_message=str(e),
                    error_type=error_type
                )
                attempts.append(attempt)
                
                # Update circuit breaker on failure
                self._record_failure(tool_id)
                
                # Check if we should retry
                if not self.should_retry(e, tool_id, attempt_num):
                    break
                
                # Calculate delay for next attempt
                delay_ms = self.calculate_delay(tool_id, attempt_num, error_type)
                
                if delay_ms > 0:
                    logger.info(f"Retrying {tool_id} in {delay_ms}ms (attempt {attempt_num + 1})")
                    await asyncio.sleep(delay_ms / 1000.0)
        
        # All retries failed
        total_duration = int((time.time() - start_time) * 1000)
        return RetryResult(
            success=False,
            total_attempts=len(attempts),
            attempts=attempts,
            final_error=str(last_error) if last_error else "Unknown error",
            total_duration_ms=total_duration
        )
    
    def _is_circuit_open(self, tool_id: str) -> bool:
        """Check if circuit breaker is open for a tool."""
        if tool_id not in self.circuit_breakers:
            return False
        
        circuit = self.circuit_breakers[tool_id]
        if circuit['state'] == 'open':
            # Check if timeout has passed
            if time.time() - circuit['last_failure_time'] > circuit['timeout_ms'] / 1000.0:
                circuit['state'] = 'half_open'
                return False
            return True
        
        return False
    
    def _record_success(self, tool_id: str) -> None:
        """Record a successful tool call for circuit breaker."""
        if tool_id not in self.circuit_breakers:
            self.circuit_breakers[tool_id] = {
                'state': 'closed',
                'failure_count': 0,
                'last_failure_time': 0,
                'timeout_ms': 60000
            }
        
        circuit = self.circuit_breakers[tool_id]
        if circuit['state'] == 'half_open':
            circuit['state'] = 'closed'
            circuit['failure_count'] = 0
    
    def _record_failure(self, tool_id: str) -> None:
        """Record a failed tool call for circuit breaker."""
        if tool_id not in self.circuit_breakers:
            self.circuit_breakers[tool_id] = {
                'state': 'closed',
                'failure_count': 0,
                'last_failure_time': 0,
                'timeout_ms': 60000
            }
        
        circuit = self.circuit_breakers[tool_id]
        circuit['failure_count'] += 1
        circuit['last_failure_time'] = time.time()
        
        # Open circuit if threshold exceeded
        config = self.get_retry_config(tool_id)
        if circuit['failure_count'] >= config.circuit_breaker_threshold:
            circuit['state'] = 'open'
            circuit['timeout_ms'] = config.circuit_breaker_timeout_ms
            logger.warning(f"Circuit breaker opened for {tool_id} after {circuit['failure_count']} failures")
    
    def get_retry_stats(self, tool_id: str) -> Dict[str, Any]:
        """Get retry statistics for a tool."""
        if tool_id not in self.circuit_breakers:
            return {
                "circuit_state": "closed",
                "failure_count": 0,
                "last_failure_time": None
            }
        
        circuit = self.circuit_breakers[tool_id]
        return {
            "circuit_state": circuit['state'],
            "failure_count": circuit['failure_count'],
            "last_failure_time": circuit['last_failure_time'],
            "timeout_ms": circuit['timeout_ms']
        }

# Global instance
_tool_retry_service = None

def get_tool_retry_service() -> ToolRetryService:
    """Get the global tool retry service instance."""
    global _tool_retry_service
    if _tool_retry_service is None:
        _tool_retry_service = ToolRetryService()
    return _tool_retry_service
