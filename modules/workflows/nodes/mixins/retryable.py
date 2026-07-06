"""
Retryable Mixin for Workflow Nodes

Provides retry capabilities with configurable backoff strategies.
"""

import asyncio
import logging
import random
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine, List, Optional, Type, TypeVar, Union

from .base import NodeMixin

logger = logging.getLogger(__name__)

T = TypeVar('T')


class RetryableError(Exception):
    """Exception wrapper indicating an error is retryable."""

    def __init__(self, message: str, original_error: Optional[Exception] = None, retryable: bool = True):
        super().__init__(message)
        self.original_error = original_error
        self.retryable = retryable


class RetryExhaustedError(Exception):
    """Raised when all retry attempts have been exhausted."""

    def __init__(self, message: str, attempts: int, last_error: Optional[Exception] = None):
        super().__init__(message)
        self.attempts = attempts
        self.last_error = last_error


class RetryableMixin(NodeMixin):
    """
    Mixin that provides retry capabilities for workflow nodes.

    Wraps async operations with configurable retry logic including
    multiple backoff strategies and error filtering.

    Configuration (under 'retry' namespace):
        max_attempts: int = 3
            Maximum number of attempts (including initial attempt)

        backoff: str = "exponential"
            Backoff strategy: "linear", "exponential", "fixed", "jittered"

        initial_delay: float = 1.0
            Initial delay between retries in seconds

        max_delay: float = 60.0
            Maximum delay between retries in seconds

        multiplier: float = 2.0
            Multiplier for exponential/linear backoff

        jitter: float = 0.1
            Random jitter factor (0.0 to 1.0) for jittered backoff

        retryable_errors: List[str] = ["TimeoutError", "ConnectionError", "HTTPError"]
            List of exception class names that should trigger retry.
            Use "*" to retry all errors.

        non_retryable_errors: List[str] = []
            List of exception class names that should NOT trigger retry,
            even if they match retryable_errors.

    Usage:
        class MyNode(WorkflowNode, RetryableMixin):
            async def execute(self, state):
                result = await self._with_retry(
                    self._call_external_api(state)
                )
                return {"state": {"result": result}}

            async def _call_external_api(self, state):
                # This will be retried on failure
                response = await httpx.get("https://api.example.com/data")
                response.raise_for_status()
                return response.json()
    """

    CONFIG_NAMESPACE = "retry"

    # Default retryable error types
    DEFAULT_RETRYABLE_ERRORS = [
        "TimeoutError",
        "ConnectionError",
        "HTTPError",
        "NetworkError",
        "TemporaryError",
        "RateLimitError",
        "ServiceUnavailableError",
    ]

    async def _with_retry(
        self,
        coro: Union[Coroutine[Any, Any, T], Callable[[], Coroutine[Any, Any, T]]],
        max_attempts: Optional[int] = None,
        retryable_errors: Optional[List[str]] = None,
    ) -> T:
        """
        Execute an async operation with retry logic.

        Args:
            coro: Coroutine to execute, or callable that returns a coroutine
            max_attempts: Override max attempts from config
            retryable_errors: Override retryable error types from config

        Returns:
            Result of the coroutine

        Raises:
            RetryExhaustedError: When all retry attempts are exhausted
        """
        attempts = max_attempts or self._get_mixin_config_int("max_attempts", 3)
        errors_list = retryable_errors or self._get_mixin_config_list(
            "retryable_errors",
            self.DEFAULT_RETRYABLE_ERRORS
        )

        last_error: Optional[Exception] = None

        for attempt in range(1, attempts + 1):
            try:
                # Handle both coroutine and callable
                if callable(coro) and not asyncio.iscoroutine(coro):
                    result = await coro()
                else:
                    result = await coro
                return result

            except Exception as e:
                last_error = e

                # Check if this error should be retried
                if not self._is_retryable(e, errors_list):
                    self._log_mixin(
                        "warning",
                        f"Non-retryable error on attempt {attempt}: {type(e).__name__}: {e}"
                    )
                    raise

                # Check if we have more attempts
                if attempt >= attempts:
                    self._log_mixin(
                        "error",
                        f"All {attempts} attempts exhausted. Last error: {type(e).__name__}: {e}"
                    )
                    raise RetryExhaustedError(
                        f"Failed after {attempts} attempts",
                        attempts=attempts,
                        last_error=e
                    )

                # Calculate delay and wait
                delay = self._calculate_delay(attempt)
                self._log_mixin(
                    "warning",
                    f"Attempt {attempt}/{attempts} failed: {type(e).__name__}: {e}. "
                    f"Retrying in {delay:.2f}s..."
                )
                await asyncio.sleep(delay)

                # For callable coroutines, we can retry by calling again
                # For direct coroutines, we need to regenerate them
                if not callable(coro) or asyncio.iscoroutine(coro):
                    raise RetryExhaustedError(
                        f"Cannot retry: coroutine was already awaited. "
                        f"Pass a callable that returns a coroutine instead.",
                        attempts=attempt,
                        last_error=e
                    )

        # Should not reach here, but just in case
        raise RetryExhaustedError(
            f"Failed after {attempts} attempts",
            attempts=attempts,
            last_error=last_error
        )

    def _calculate_delay(self, attempt: int) -> float:
        """
        Calculate delay before next retry based on backoff strategy.

        Args:
            attempt: Current attempt number (1-indexed)

        Returns:
            Delay in seconds
        """
        backoff = self._get_mixin_config("backoff", "exponential")
        initial_delay = self._get_mixin_config_float("initial_delay", 1.0)
        max_delay = self._get_mixin_config_float("max_delay", 60.0)
        multiplier = self._get_mixin_config_float("multiplier", 2.0)
        jitter = self._get_mixin_config_float("jitter", 0.1)

        if backoff == "fixed":
            delay = initial_delay

        elif backoff == "linear":
            delay = initial_delay * attempt * multiplier

        elif backoff == "exponential":
            delay = initial_delay * (multiplier ** (attempt - 1))

        elif backoff == "jittered":
            # Exponential with random jitter
            base_delay = initial_delay * (multiplier ** (attempt - 1))
            jitter_range = base_delay * jitter
            delay = base_delay + random.uniform(-jitter_range, jitter_range)

        else:
            # Default to exponential
            delay = initial_delay * (multiplier ** (attempt - 1))

        # Apply jitter to non-jittered strategies if configured
        if backoff != "jittered" and jitter > 0:
            jitter_range = delay * jitter
            delay += random.uniform(-jitter_range, jitter_range)

        return min(delay, max_delay)

    def _is_retryable(self, error: Exception, retryable_errors: List[str]) -> bool:
        """
        Determine if an error should trigger a retry.

        Args:
            error: The exception that occurred
            retryable_errors: List of retryable error type names

        Returns:
            True if error should be retried
        """
        # Check non-retryable list first
        non_retryable = self._get_mixin_config_list("non_retryable_errors", [])
        error_name = type(error).__name__

        if error_name in non_retryable:
            return False

        # Check if error is explicitly wrapped as non-retryable
        if isinstance(error, RetryableError) and not error.retryable:
            return False

        # Wildcard: retry all errors
        if "*" in retryable_errors:
            return True

        # Check error type name against retryable list
        if error_name in retryable_errors:
            return True

        # Check parent classes
        for parent in type(error).__mro__:
            if parent.__name__ in retryable_errors:
                return True

        return False

    def _get_retry_context(self) -> dict:
        """
        Get current retry configuration as a dictionary.

        Returns:
            Dict with retry configuration
        """
        return {
            "max_attempts": self._get_mixin_config_int("max_attempts", 3),
            "backoff": self._get_mixin_config("backoff", "exponential"),
            "initial_delay": self._get_mixin_config_float("initial_delay", 1.0),
            "max_delay": self._get_mixin_config_float("max_delay", 60.0),
            "multiplier": self._get_mixin_config_float("multiplier", 2.0),
            "retryable_errors": self._get_mixin_config_list(
                "retryable_errors",
                self.DEFAULT_RETRYABLE_ERRORS
            ),
        }
