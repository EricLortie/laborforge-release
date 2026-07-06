"""
Provider Retry Policy for LaborForge

Implements retry with exponential backoff and fallback chain traversal
for resilient LLM provider execution.

Usage:
    from modules.providers.retry import ProviderRetryPolicy
    from modules.providers.unified_model_resolver import ModelCandidate

    policy = ProviderRetryPolicy(max_retries=3)

    async def call_llm(provider: str, model: str) -> str:
        # Your LLM call logic
        ...

    result, used_candidate = await policy.execute_with_fallback(
        func=call_llm,
        candidates=candidates,
        ecosystem_id=1,
    )
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar, Union

logger = logging.getLogger(__name__)

T = TypeVar("T")


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""
    max_retries: int = 3
    base_delay_s: float = 1.0
    max_delay_s: float = 60.0
    exponential_base: float = 2.0
    jitter_factor: float = 0.1
    # Per-error-type retry limits (None = use max_retries)
    rate_limit_retries: Optional[int] = None
    transient_retries: Optional[int] = None
    # Whether to respect retry_after_s from provider
    respect_retry_after: bool = True
    # Maximum retry_after_s to wait (skip to next candidate if exceeded)
    max_retry_after_s: float = 30.0


@dataclass
class RetryAttempt:
    """Record of a single retry attempt."""
    candidate_index: int
    provider: str
    model: str
    attempt: int
    success: bool
    latency_ms: float
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    retry_after_s: Optional[float] = None


@dataclass
class ExecutionResult:
    """Result of executing with retry/fallback."""
    success: bool
    result: Any = None
    candidate_index: int = 0
    provider: str = ""
    model: str = ""
    attempts: List[RetryAttempt] = field(default_factory=list)
    total_latency_ms: float = 0.0
    error: Optional[Exception] = None


class AllProvidersFailedError(Exception):
    """Raised when all providers in the fallback chain have failed."""

    def __init__(
        self,
        message: str = "All providers failed",
        attempts: List[RetryAttempt] = None,
        last_error: Optional[Exception] = None,
    ):
        super().__init__(message)
        self.attempts = attempts or []
        self.last_error = last_error

    def __str__(self):
        providers = set(a.provider for a in self.attempts)
        models = set(a.model for a in self.attempts)

        # Build summary with actual error details
        parts = [
            f"AllProvidersFailedError: {len(self.attempts)} attempts across {len(providers)} provider(s)"
        ]

        # Include the models attempted
        if models:
            parts.append(f"Models tried: {', '.join(sorted(models))}")

        # Include the last error message (most relevant)
        if self.last_error:
            last_error_str = str(self.last_error)
            # Truncate if too long but keep enough to be useful
            if len(last_error_str) > 500:
                last_error_str = last_error_str[:500] + "..."
            parts.append(f"Last error: {type(self.last_error).__name__}: {last_error_str}")

        # Include error types from attempts
        error_types = set(a.error_type for a in self.attempts if a.error_type)
        if error_types:
            parts.append(f"Error types: {', '.join(sorted(error_types))}")

        # Include first meaningful error message if different from last_error
        for attempt in self.attempts:
            if attempt.error_message and attempt.error_message != str(self.last_error):
                msg = attempt.error_message[:300] + "..." if len(attempt.error_message) > 300 else attempt.error_message
                parts.append(f"First error ({attempt.provider}/{attempt.model}): {msg}")
                break

        return " | ".join(parts)

    def get_detailed_summary(self) -> str:
        """Get a detailed multi-line summary of all attempts for logging."""
        lines = [
            f"AllProvidersFailedError: {len(self.attempts)} total attempts",
            f"Last error: {type(self.last_error).__name__}: {self.last_error}" if self.last_error else "No last error captured",
            "Attempt details:"
        ]

        for i, attempt in enumerate(self.attempts):
            lines.append(
                f"  [{i+1}] {attempt.provider}/{attempt.model} "
                f"(attempt {attempt.attempt}, {attempt.latency_ms:.0f}ms): "
                f"{attempt.error_type or 'unknown'} - {attempt.error_message or 'no message'}"
            )

        return "\n".join(lines)


class ProviderRetryPolicy:
    """
    Implements retry with exponential backoff and fallback chain traversal.

    Behavior per error type:
    - LLMRateLimitedError: Retry with delay (respects retry_after_s if available)
    - LLMTransientError: Retry with exponential backoff
    - LLMAuthenticationError: Skip to next candidate (no retry)
    - LLMBudgetError: Skip to next candidate (no retry — provider-side credit
      exhaustion cannot succeed on retry; a different provider might)
    - Other exceptions: Skip to next candidate

    Usage:
        policy = ProviderRetryPolicy(max_retries=3)

        # Synchronous
        result = policy.execute_with_fallback_sync(
            func=my_llm_call,
            candidates=candidates,
        )

        # Asynchronous
        result = await policy.execute_with_fallback(
            func=my_async_llm_call,
            candidates=candidates,
        )
    """

    def __init__(
        self,
        max_retries: int = 3,
        base_delay_s: float = 1.0,
        max_delay_s: float = 60.0,
        exponential_base: float = 2.0,
        jitter_factor: float = 0.1,
        config: Optional[RetryConfig] = None,
    ):
        """
        Initialize the retry policy.

        Args:
            max_retries: Maximum retries per candidate
            base_delay_s: Base delay for exponential backoff
            max_delay_s: Maximum delay between retries
            exponential_base: Base for exponential backoff calculation
            jitter_factor: Random jitter factor (0.0 to 1.0)
            config: Optional RetryConfig for full customization
        """
        if config:
            self.config = config
        else:
            self.config = RetryConfig(
                max_retries=max_retries,
                base_delay_s=base_delay_s,
                max_delay_s=max_delay_s,
                exponential_base=exponential_base,
                jitter_factor=jitter_factor,
            )

    def _calculate_delay(self, attempt: int, retry_after_s: Optional[float] = None) -> float:
        """
        Calculate delay before next retry using exponential backoff with jitter.

        Args:
            attempt: Current attempt number (0-indexed)
            retry_after_s: Optional server-specified retry delay

        Returns:
            Delay in seconds
        """
        # If server specified retry_after, use it (with limits)
        if retry_after_s is not None and self.config.respect_retry_after:
            if retry_after_s <= self.config.max_retry_after_s:
                # Add small jitter to avoid thundering herd
                jitter = random.uniform(0, retry_after_s * 0.1)
                return retry_after_s + jitter

        # Exponential backoff: base * (exponential_base ^ attempt)
        delay = self.config.base_delay_s * (self.config.exponential_base ** attempt)

        # Apply jitter
        jitter = random.uniform(
            -self.config.jitter_factor * delay,
            self.config.jitter_factor * delay
        )
        delay += jitter

        # Clamp to max
        return min(delay, self.config.max_delay_s)

    def _get_max_retries_for_error(self, error_type: str) -> int:
        """Get maximum retries for a specific error type."""
        if error_type == "rate_limited" and self.config.rate_limit_retries is not None:
            return self.config.rate_limit_retries
        if error_type == "transient" and self.config.transient_retries is not None:
            return self.config.transient_retries
        return self.config.max_retries

    def _classify_error(self, error: Exception) -> Tuple[str, Optional[float], bool]:
        """
        Classify an exception into error type and determine retry behavior.

        Returns:
            (error_type, retry_after_s, should_retry)
        """
        from modules.providers.llm_errors import (
            LLMBudgetError,
            LLMRateLimitedError,
            LLMAuthenticationError,
            LLMTransientError,
        )

        if isinstance(error, LLMBudgetError):
            # Never retry budget errors: a 402 / "insufficient credits" is an
            # account-level state, not a per-request blip — every retry is a
            # guaranteed failure that only adds backoff latency in front of
            # the caller's degraded path. Returning False here moves straight
            # to the next candidate (a different provider may have credits).
            return ("budget", getattr(error, "retry_after_s", None), False)

        if isinstance(error, LLMRateLimitedError):
            retry_after = getattr(error, "retry_after_s", None)
            # Don't retry if retry_after is too long
            if retry_after and retry_after > self.config.max_retry_after_s:
                return ("rate_limited", retry_after, False)
            return ("rate_limited", retry_after, True)

        if isinstance(error, LLMAuthenticationError):
            # Never retry auth errors - skip to next candidate
            return ("auth", None, False)

        if isinstance(error, LLMTransientError):
            retry_after = getattr(error, "retry_after_s", None)
            return ("transient", retry_after, True)

        # Check error string for common retryable patterns
        # This catches errors from litellm and other providers that aren't wrapped
        error_str = str(error).lower()
        error_type_name = type(error).__name__.lower()
        error_class_module = getattr(type(error), "__module__", "") or ""

        # -----------------------------------------------------------------
        # Database / internal errors are NOT provider errors.
        #
        # When a psycopg2 or SQLAlchemy exception bubbles up through an
        # LLM call path (typically because usage/cost recording or an
        # MCP-tool side effect left the session in aborted state), the
        # classifier was matching "auth" as a substring of the error
        # message — for example, parameter values containing words like
        # "authorization" or column names the ORM was logging — and
        # classifying the failure as a provider auth error. That tripped
        # the OpenRouter circuit breaker on 2026-04-17 and stayed tripped,
        # cascading into 5 degraded agents + 3 degraded ecosystems + 2
        # disabled ecosystems + platform-wide capability blocking.
        #
        # Fail-closed for internal errors: return "internal", do not
        # retry, do NOT feed this into provider circuit escalation.
        # Callers should treat this as "the runtime had a bug, fix
        # the runtime, don't blame the provider."
        _INTERNAL_ERROR_TYPE_NAMES = frozenset({
            "infailedsqltransaction",
            "pendingrollbackerror",
            "integrityerror",
            "operationalerror",
            "dataerror",
            "databaseerror",
            "interfaceerror",
            "internalerror",
            "programmingerror",
            "statementerror",
        })
        if error_type_name in _INTERNAL_ERROR_TYPE_NAMES:
            logger.warning(
                "[RETRY] DB/internal error surfaced in LLM call path "
                "(class=%s, module=%s). Classified as 'internal', not a "
                "provider error. Message: %s",
                type(error).__name__, error_class_module, str(error)[:200],
            )
            return ("internal", None, False)
        if "psycopg2" in error_class_module or "sqlalchemy" in error_class_module:
            logger.warning(
                "[RETRY] psycopg2/sqlalchemy error in LLM call path "
                "(class=%s). Classified as 'internal', not a provider error.",
                type(error).__name__,
            )
            return ("internal", None, False)

        # Connection/network errors - definitely retryable
        connection_patterns = [
            "connection", "timeout", "timed out", "network",
            "temporary", "unavailable", "503", "502", "504",
            "overloaded", "capacity", "try again", "retry",
            "econnreset", "econnrefused", "etimedout",
        ]
        if any(pattern in error_str or pattern in error_type_name for pattern in connection_patterns):
            logger.info(f"[RETRY] Classifying as transient (pattern match): {type(error).__name__}: {str(error)[:200]}")
            return ("transient", None, True)

        # Provider credit/budget errors - NOT retryable (needs human intervention)
        from modules.providers.credit_exhaustion_signals import (
            error_message_indicates_provider_credit_exhaustion,
        )

        if error_message_indicates_provider_credit_exhaustion(error_str):
            logger.warning(
                f"[RETRY] Classifying as budget (NOT retrying, IS provider error): "
                f"{type(error).__name__}: {str(error)[:200]}"
            )
            return ("budget", None, False)
        if any(x in error_str for x in ("budget exceeded", "spend limit")):
            logger.warning(
                f"[RETRY] Classifying as budget (NOT retrying, IS provider error): "
                f"{type(error).__name__}: {str(error)[:200]}"
            )
            return ("budget", None, False)

        # Rate limit patterns not caught by LLMRateLimitedError
        rate_limit_patterns = ["rate limit", "ratelimit", "429", "too many requests"]
        if any(pattern in error_str for pattern in rate_limit_patterns):
            logger.info(f"[RETRY] Classifying as rate_limited (pattern match): {type(error).__name__}: {str(error)[:200]}")
            return ("rate_limited", None, True)

        # Known transient upstream auth-shaped blips that surface as
        # AuthenticationError but are NOT a credential rejection (the key is
        # valid and a retry succeeds): OpenRouter "No cookie auth credentials
        # found", Deepseek "Authentication Fails (governor)". Classify these as
        # transient so the turn retries instead of dying. Reuses the prefix
        # guard's carve-out so the retry path and the auth-cooldown path agree
        # on the same set of blips. Lazy import avoids a module import cycle.
        try:
            from modules.providers.litellm_prefix_guard import _is_transient_auth_blip
            if _is_transient_auth_blip(error_str):
                logger.info(
                    f"[RETRY] Classifying as transient (auth-blip carve-out): "
                    f"{type(error).__name__}: {str(error)[:200]}"
                )
                return ("transient", None, True)
        except Exception:
            pass

        # Auth patterns - not retryable.
        #
        # Word-boundary regexes only — prior implementation matched
        # "auth" as a bare substring, which fired on words like
        # "authorization", "authority", "authentic" (legitimate), but
        # also on random substrings inside error-message SQL parameters
        # or column names, causing DB-error cascades to be misclassified
        # as provider auth failures.
        #
        # Matching 401/403 naked is also dangerous — those digit sequences
        # appear in random contexts (token counts, durations, ids). Use
        # HTTP-status-like contexts: "401 Unauthorized", "HTTP 403",
        # "status: 401", etc.
        import re
        auth_patterns = [
            # Match both "authentication error" (spaced) and
            # "AuthenticationError" (camel-cased class name after
            # lowercasing it becomes "authenticationerror").
            r"\bauthentication[\s_]*(?:error|failed|failure|denied|required)",
            r"\bunauthorized\b",
            r"\bforbidden\b",
            r"\binvalid\s+api[\s_-]*key\b",
            r"\bapi[\s_-]*key\s+(?:not\s+valid|invalid|missing|expired|required|unauthorized)\b",
            r"\bapi_key_invalid\b",
            # Status codes 401/403 require context — a bare "401" or "403"
            # in an arbitrary error message is not enough (it matches
            # token counts, conversation ids, timeouts). Require it
            # appear adjacent to HTTP/status/response vocabulary OR
            # immediately before unauthorized/forbidden/authentication.
            r"(?:http\s+|status[\s:=]+|response(?:[\s.]+code)?[\s:=]+)40[13]\b",
            r"\b40[13]\s+(?:unauthorized|forbidden|authentication)",
        ]
        if any(re.search(pattern, error_str) for pattern in auth_patterns):
            logger.info(f"[RETRY] Classifying as auth (pattern match): {type(error).__name__}: {str(error)[:200]}")
            return ("auth", None, False)

        # Unknown error - log for diagnostics but don't retry
        logger.warning(
            f"[RETRY] Unknown error type, not retrying: {type(error).__name__}: {str(error)[:300]}. "
            f"Consider wrapping this in LLMTransientError if it should be retryable."
        )
        return ("unknown", None, False)

    def _record_health_metric(
        self,
        provider: str,
        model: str,
        ecosystem_id: Optional[int],
        success: bool,
        latency_ms: float,
        error_type: Optional[str] = None,
        error_message: Optional[str] = None,
        retry_after_s: Optional[float] = None,
        was_retry: bool = False,
        auto_retry_succeeded: bool = False,
    ) -> None:
        """Record health metric (best-effort, never fails)."""
        try:
            from modules.services.provider_health_service import record_provider_call

            record_provider_call(
                provider=provider,
                model=model,
                ecosystem_id=ecosystem_id,
                success=success,
                latency_ms=latency_ms,
                error_type=error_type,
                error_message=error_message,
                retry_after_s=retry_after_s,
                was_retry=was_retry,
                auto_retry_succeeded=auto_retry_succeeded,
            )
        except Exception:
            logger.debug("Failed to record health metric (best-effort)", exc_info=True)

    async def execute_with_fallback(
        self,
        func: Callable[[str, str], Any],
        candidates: List[Any],  # List[ModelCandidate]
        ecosystem_id: Optional[int] = None,
    ) -> ExecutionResult:
        """
        Execute function with retry and fallback chain (async version).

        Args:
            func: Async callable that takes (provider, model) and returns result
            candidates: List of ModelCandidate objects in priority order
            ecosystem_id: Optional ecosystem ID for health metrics

        Returns:
            ExecutionResult with result and attempt history

        Raises:
            AllProvidersFailedError: If all candidates fail
        """
        if not candidates:
            raise ValueError("No candidates provided for fallback execution")

        attempts: List[RetryAttempt] = []
        total_start = time.time()
        last_error: Optional[Exception] = None

        for candidate_idx, candidate in enumerate(candidates):
            provider = candidate.provider
            model = candidate.model
            max_retries = self.config.max_retries
            retry_count = 0

            while retry_count < max_retries:
                attempt_start = time.time()

                try:
                    # Call the function
                    if asyncio.iscoroutinefunction(func):
                        result = await func(provider, model)
                    else:
                        result = func(provider, model)

                    latency_ms = (time.time() - attempt_start) * 1000

                    # Record success
                    attempt = RetryAttempt(
                        candidate_index=candidate_idx,
                        provider=provider,
                        model=model,
                        attempt=retry_count,
                        success=True,
                        latency_ms=latency_ms,
                    )
                    attempts.append(attempt)

                    # Record health metric
                    self._record_health_metric(
                        provider=provider,
                        model=model,
                        ecosystem_id=ecosystem_id,
                        success=True,
                        latency_ms=latency_ms,
                        was_retry=retry_count > 0,
                        auto_retry_succeeded=retry_count > 0,
                    )

                    logger.info(
                        f"Provider {provider}/{model} succeeded "
                        f"(candidate {candidate_idx}, attempt {retry_count})"
                    )

                    return ExecutionResult(
                        success=True,
                        result=result,
                        candidate_index=candidate_idx,
                        provider=provider,
                        model=model,
                        attempts=attempts,
                        total_latency_ms=(time.time() - total_start) * 1000,
                    )

                except Exception as e:
                    latency_ms = (time.time() - attempt_start) * 1000
                    last_error = e

                    # Classify error
                    error_type, retry_after_s, should_retry = self._classify_error(e)

                    # Record attempt
                    attempt = RetryAttempt(
                        candidate_index=candidate_idx,
                        provider=provider,
                        model=model,
                        attempt=retry_count,
                        success=False,
                        latency_ms=latency_ms,
                        error_type=error_type,
                        error_message=str(e)[:500],
                        retry_after_s=retry_after_s,
                    )
                    attempts.append(attempt)

                    # Record health metric
                    self._record_health_metric(
                        provider=provider,
                        model=model,
                        ecosystem_id=ecosystem_id,
                        success=False,
                        latency_ms=latency_ms,
                        error_type=error_type,
                        error_message=str(e)[:500],
                        retry_after_s=retry_after_s,
                        was_retry=retry_count > 0,
                    )

                    # Check if we should retry this candidate
                    if should_retry:
                        retry_count += 1
                        max_for_error = self._get_max_retries_for_error(error_type)

                        if retry_count < max_for_error:
                            delay = self._calculate_delay(retry_count, retry_after_s)
                            logger.warning(
                                f"Provider {provider}/{model} failed ({error_type}), "
                                f"retrying in {delay:.1f}s (attempt {retry_count}/{max_for_error})"
                            )
                            await asyncio.sleep(delay)
                            continue

                    # Move to next candidate
                    logger.warning(
                        f"Provider {provider}/{model} failed ({error_type}), "
                        f"moving to next candidate"
                    )
                    break

        # All candidates exhausted
        raise AllProvidersFailedError(
            message=f"All {len(candidates)} provider(s) failed after {len(attempts)} attempt(s)",
            attempts=attempts,
            last_error=last_error,
        )

    async def execute_async(
        self,
        func: Callable[[], Any],
        provider: str,
        model: str,
        ecosystem_id: Optional[int] = None,
    ) -> ExecutionResult:
        """
        Execute an async function with retry (single provider, no fallback chain).

        This is a simpler version of execute_with_fallback for cases where you just
        need retry with backoff on a single provider/model without fallback candidates.

        Args:
            func: Async callable that returns result (no parameters)
            provider: Provider name for health metrics
            model: Model name for health metrics
            ecosystem_id: Optional ecosystem ID for health metrics

        Returns:
            ExecutionResult with result and attempt history

        Raises:
            AllProvidersFailedError: If all retries fail
        """
        attempts: List[RetryAttempt] = []
        total_start = time.time()
        last_error: Optional[Exception] = None
        retry_count = 0

        while retry_count < self.config.max_retries:
            attempt_start = time.time()

            try:
                # Call the function
                if asyncio.iscoroutinefunction(func):
                    result = await func()
                else:
                    result = func()

                latency_ms = (time.time() - attempt_start) * 1000

                # Record success
                attempt = RetryAttempt(
                    candidate_index=0,
                    provider=provider,
                    model=model,
                    attempt=retry_count,
                    success=True,
                    latency_ms=latency_ms,
                )
                attempts.append(attempt)

                # Record health metric
                self._record_health_metric(
                    provider=provider,
                    model=model,
                    ecosystem_id=ecosystem_id,
                    success=True,
                    latency_ms=latency_ms,
                    was_retry=retry_count > 0,
                    auto_retry_succeeded=retry_count > 0,
                )

                if retry_count > 0:
                    logger.info(
                        f"Provider {provider}/{model} succeeded after {retry_count} retries"
                    )

                return ExecutionResult(
                    success=True,
                    result=result,
                    candidate_index=0,
                    provider=provider,
                    model=model,
                    attempts=attempts,
                    total_latency_ms=(time.time() - total_start) * 1000,
                )

            except Exception as e:
                latency_ms = (time.time() - attempt_start) * 1000
                last_error = e

                # Classify error
                error_type, retry_after_s, should_retry = self._classify_error(e)

                # Record attempt
                attempt = RetryAttempt(
                    candidate_index=0,
                    provider=provider,
                    model=model,
                    attempt=retry_count,
                    success=False,
                    latency_ms=latency_ms,
                    error_type=error_type,
                    error_message=str(e)[:500],
                    retry_after_s=retry_after_s,
                )
                attempts.append(attempt)

                # Record health metric
                self._record_health_metric(
                    provider=provider,
                    model=model,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    latency_ms=latency_ms,
                    error_type=error_type,
                    error_message=str(e)[:500],
                    retry_after_s=retry_after_s,
                    was_retry=retry_count > 0,
                )

                # Check if we should retry
                if should_retry:
                    retry_count += 1
                    max_for_error = self._get_max_retries_for_error(error_type)

                    if retry_count < max_for_error:
                        delay = self._calculate_delay(retry_count, retry_after_s)
                        logger.warning(
                            f"Provider {provider}/{model} failed ({error_type}), "
                            f"retrying in {delay:.1f}s (attempt {retry_count}/{max_for_error})"
                        )
                        await asyncio.sleep(delay)
                        continue

                # Don't retry - break out
                break

        # All retries exhausted
        raise AllProvidersFailedError(
            message=f"Provider {provider}/{model} failed after {len(attempts)} attempt(s)",
            attempts=attempts,
            last_error=last_error,
        )

    def execute_with_fallback_sync(
        self,
        func: Callable[[str, str], Any],
        candidates: List[Any],  # List[ModelCandidate]
        ecosystem_id: Optional[int] = None,
    ) -> ExecutionResult:
        """
        Execute function with retry and fallback chain (sync version).

        Same behavior as execute_with_fallback but for synchronous code.
        """
        if not candidates:
            raise ValueError("No candidates provided for fallback execution")

        attempts: List[RetryAttempt] = []
        total_start = time.time()
        last_error: Optional[Exception] = None

        for candidate_idx, candidate in enumerate(candidates):
            provider = candidate.provider
            model = candidate.model
            max_retries = self.config.max_retries
            retry_count = 0

            while retry_count < max_retries:
                attempt_start = time.time()

                try:
                    result = func(provider, model)
                    latency_ms = (time.time() - attempt_start) * 1000

                    # Record success
                    attempt = RetryAttempt(
                        candidate_index=candidate_idx,
                        provider=provider,
                        model=model,
                        attempt=retry_count,
                        success=True,
                        latency_ms=latency_ms,
                    )
                    attempts.append(attempt)

                    # Record health metric
                    self._record_health_metric(
                        provider=provider,
                        model=model,
                        ecosystem_id=ecosystem_id,
                        success=True,
                        latency_ms=latency_ms,
                        was_retry=retry_count > 0,
                        auto_retry_succeeded=retry_count > 0,
                    )

                    logger.info(
                        f"Provider {provider}/{model} succeeded "
                        f"(candidate {candidate_idx}, attempt {retry_count})"
                    )

                    return ExecutionResult(
                        success=True,
                        result=result,
                        candidate_index=candidate_idx,
                        provider=provider,
                        model=model,
                        attempts=attempts,
                        total_latency_ms=(time.time() - total_start) * 1000,
                    )

                except Exception as e:
                    latency_ms = (time.time() - attempt_start) * 1000
                    last_error = e

                    # Classify error
                    error_type, retry_after_s, should_retry = self._classify_error(e)

                    # Record attempt
                    attempt = RetryAttempt(
                        candidate_index=candidate_idx,
                        provider=provider,
                        model=model,
                        attempt=retry_count,
                        success=False,
                        latency_ms=latency_ms,
                        error_type=error_type,
                        error_message=str(e)[:500],
                        retry_after_s=retry_after_s,
                    )
                    attempts.append(attempt)

                    # Record health metric
                    self._record_health_metric(
                        provider=provider,
                        model=model,
                        ecosystem_id=ecosystem_id,
                        success=False,
                        latency_ms=latency_ms,
                        error_type=error_type,
                        error_message=str(e)[:500],
                        retry_after_s=retry_after_s,
                        was_retry=retry_count > 0,
                    )

                    # Check if we should retry this candidate
                    if should_retry:
                        retry_count += 1
                        max_for_error = self._get_max_retries_for_error(error_type)

                        if retry_count < max_for_error:
                            delay = self._calculate_delay(retry_count, retry_after_s)
                            logger.warning(
                                f"Provider {provider}/{model} failed ({error_type}), "
                                f"retrying in {delay:.1f}s (attempt {retry_count}/{max_for_error})"
                            )
                            time.sleep(delay)
                            continue

                    # Move to next candidate
                    logger.warning(
                        f"Provider {provider}/{model} failed ({error_type}), "
                        f"moving to next candidate"
                    )
                    break

        # All candidates exhausted
        raise AllProvidersFailedError(
            message=f"All {len(candidates)} provider(s) failed after {len(attempts)} attempt(s)",
            attempts=attempts,
            last_error=last_error,
        )
