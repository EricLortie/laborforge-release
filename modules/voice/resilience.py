"""
Voice System Resilience Module.

Provides production-grade resilience patterns for voice services:
- Circuit breaker for provider failures
- Retry with exponential backoff
- Error classification and handling
- Metrics and structured logging

Usage:
    from modules.voice.resilience import (
        VoiceCircuitBreaker,
        with_retry,
        VoiceError,
        classify_voice_error,
    )
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from functools import wraps
from typing import Any, Callable, Dict, Optional, TypeVar, Union
import random

logger = logging.getLogger(__name__)


# =============================================================================
# Error Classification
# =============================================================================

class VoiceErrorType(Enum):
    """Classification of voice service errors."""
    TRANSIENT = "transient"           # Retry-able (network timeout, 5xx)
    CONFIGURATION = "configuration"    # Config issue (missing voice_id, invalid API key)
    RATE_LIMITED = "rate_limited"      # Provider rate limit (429)
    NOT_FOUND = "not_found"           # Resource not found (voice_id, model)
    AUTHENTICATION = "authentication"  # Auth failure (invalid API key)
    PROVIDER_DOWN = "provider_down"    # Provider unavailable
    UNKNOWN = "unknown"               # Unclassified error


@dataclass
class VoiceError(Exception):
    """Structured voice error with classification and context."""
    error_type: VoiceErrorType
    message: str
    provider: Optional[str] = None
    operation: Optional[str] = None
    retryable: bool = False
    original_error: Optional[Exception] = None
    context: Dict[str, Any] = field(default_factory=dict)

    def __str__(self):
        return f"[{self.error_type.value}] {self.message}"


def classify_voice_error(error: Exception, provider: str = "unknown") -> VoiceError:
    """
    Classify an exception into a structured VoiceError.

    Args:
        error: The original exception
        provider: The voice provider (elevenlabs, deepgram, openai)

    Returns:
        VoiceError with appropriate classification
    """
    error_str = str(error).lower()

    # Rate limiting
    if "429" in error_str or "rate limit" in error_str or "too many requests" in error_str:
        return VoiceError(
            error_type=VoiceErrorType.RATE_LIMITED,
            message=f"Provider rate limit exceeded: {provider}",
            provider=provider,
            retryable=True,
            original_error=error,
        )

    # Authentication
    if "401" in error_str or "403" in error_str or "unauthorized" in error_str or "invalid api key" in error_str:
        return VoiceError(
            error_type=VoiceErrorType.AUTHENTICATION,
            message=f"Authentication failed for {provider}. Check API key configuration.",
            provider=provider,
            retryable=False,
            original_error=error,
        )

    # Not found (voice, model, etc.)
    if "404" in error_str or "not found" in error_str or "voice_not_found" in error_str:
        return VoiceError(
            error_type=VoiceErrorType.NOT_FOUND,
            message=f"Resource not found on {provider}. Check voice_id or model configuration.",
            provider=provider,
            retryable=False,
            original_error=error,
        )

    # Transient network errors
    if any(x in error_str for x in [
        "timeout", "timed out", "connection reset", "connection refused",
        "incomplete chunked read", "peer closed", "503", "502", "504",
        "service unavailable", "bad gateway"
    ]):
        return VoiceError(
            error_type=VoiceErrorType.TRANSIENT,
            message=f"Transient error from {provider}: {str(error)[:100]}",
            provider=provider,
            retryable=True,
            original_error=error,
        )

    # Server errors (5xx)
    if "500" in error_str or "internal server error" in error_str:
        return VoiceError(
            error_type=VoiceErrorType.PROVIDER_DOWN,
            message=f"Provider error from {provider}",
            provider=provider,
            retryable=True,
            original_error=error,
        )

    # Configuration errors
    if any(x in error_str for x in [
        "not configured", "missing", "invalid", "required"
    ]):
        return VoiceError(
            error_type=VoiceErrorType.CONFIGURATION,
            message=f"Configuration error: {str(error)[:100]}",
            provider=provider,
            retryable=False,
            original_error=error,
        )

    # Unknown
    return VoiceError(
        error_type=VoiceErrorType.UNKNOWN,
        message=str(error)[:200],
        provider=provider,
        retryable=False,
        original_error=error,
    )


# =============================================================================
# Circuit Breaker
# =============================================================================

class CircuitState(Enum):
    """Circuit breaker states."""
    CLOSED = "closed"       # Normal operation
    OPEN = "open"           # Failing, reject requests
    HALF_OPEN = "half_open" # Testing recovery


@dataclass
class CircuitBreakerConfig:
    """Configuration for circuit breaker."""
    failure_threshold: int = 5        # Failures before opening
    success_threshold: int = 2        # Successes to close from half-open
    timeout_seconds: float = 30.0     # Time before half-open
    excluded_errors: tuple = ()       # Error types that don't trip the circuit


class VoiceCircuitBreaker:
    """
    Circuit breaker for voice provider calls.

    Prevents cascading failures by temporarily blocking calls to
    failing providers, allowing them time to recover.

    Usage:
        circuit = VoiceCircuitBreaker("elevenlabs")

        if circuit.can_execute():
            try:
                result = await provider.call()
                circuit.record_success()
            except Exception as e:
                circuit.record_failure(e)
                raise
        else:
            raise VoiceError(VoiceErrorType.PROVIDER_DOWN, "Circuit open")
    """

    # Class-level storage for circuit states (shared across instances)
    _circuits: Dict[str, "VoiceCircuitBreaker"] = {}

    def __init__(self, provider_name: str, config: Optional[CircuitBreakerConfig] = None):
        self.provider_name = provider_name
        self.config = config or CircuitBreakerConfig()
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.success_count = 0
        self.last_failure_time: Optional[float] = None
        self.last_error: Optional[Exception] = None
        self._lock = asyncio.Lock()

    @classmethod
    def get_or_create(cls, provider_name: str, config: Optional[CircuitBreakerConfig] = None) -> "VoiceCircuitBreaker":
        """Get or create a circuit breaker for a provider."""
        if provider_name not in cls._circuits:
            cls._circuits[provider_name] = cls(provider_name, config)
        return cls._circuits[provider_name]

    @classmethod
    def get_all_states(cls) -> Dict[str, Dict[str, Any]]:
        """Get status of all circuit breakers."""
        return {
            name: circuit.get_status()
            for name, circuit in cls._circuits.items()
        }

    @classmethod
    def reset_all(cls):
        """Reset all circuit breakers (for testing/recovery)."""
        for circuit in cls._circuits.values():
            circuit.reset()

    def get_status(self) -> Dict[str, Any]:
        """Get current circuit breaker status."""
        return {
            "provider": self.provider_name,
            "state": self.state.value,
            "failure_count": self.failure_count,
            "success_count": self.success_count,
            "last_failure_time": self.last_failure_time,
            "last_error": str(self.last_error) if self.last_error else None,
        }

    def can_execute(self) -> bool:
        """Check if the circuit allows execution."""
        if self.state == CircuitState.CLOSED:
            return True

        if self.state == CircuitState.OPEN:
            # Check if timeout has elapsed
            if self.last_failure_time:
                elapsed = time.time() - self.last_failure_time
                if elapsed >= self.config.timeout_seconds:
                    self.state = CircuitState.HALF_OPEN
                    self.success_count = 0
                    logger.info(
                        f"[CIRCUIT] {self.provider_name}: OPEN -> HALF_OPEN "
                        f"(timeout elapsed after {elapsed:.1f}s)"
                    )
                    return True
            return False

        # HALF_OPEN - allow limited requests
        return True

    async def record_success(self):
        """Record a successful call."""
        async with self._lock:
            if self.state == CircuitState.HALF_OPEN:
                self.success_count += 1
                if self.success_count >= self.config.success_threshold:
                    self.state = CircuitState.CLOSED
                    self.failure_count = 0
                    logger.info(
                        f"[CIRCUIT] {self.provider_name}: HALF_OPEN -> CLOSED "
                        f"(recovered after {self.success_count} successes)"
                    )
            elif self.state == CircuitState.CLOSED:
                # Reset failure count on success
                self.failure_count = max(0, self.failure_count - 1)

    async def record_failure(self, error: Exception):
        """Record a failed call."""
        async with self._lock:
            # Check if this error type should trip the circuit
            voice_error = classify_voice_error(error, self.provider_name)
            if voice_error.error_type in self.config.excluded_errors:
                logger.debug(
                    f"[CIRCUIT] {self.provider_name}: Excluded error type "
                    f"{voice_error.error_type.value}, not counting"
                )
                return

            self.failure_count += 1
            self.last_failure_time = time.time()
            self.last_error = error

            if self.state == CircuitState.HALF_OPEN:
                # Any failure in half-open immediately opens
                self.state = CircuitState.OPEN
                logger.warning(
                    f"[CIRCUIT] {self.provider_name}: HALF_OPEN -> OPEN "
                    f"(failure during recovery: {error})"
                )
            elif self.state == CircuitState.CLOSED:
                if self.failure_count >= self.config.failure_threshold:
                    self.state = CircuitState.OPEN
                    logger.warning(
                        f"[CIRCUIT] {self.provider_name}: CLOSED -> OPEN "
                        f"(threshold {self.config.failure_threshold} reached: {error})"
                    )

    def reset(self):
        """Manually reset the circuit breaker."""
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.success_count = 0
        self.last_failure_time = None
        self.last_error = None
        logger.info(f"[CIRCUIT] {self.provider_name}: Reset to CLOSED")


# =============================================================================
# Retry Decorator
# =============================================================================

T = TypeVar('T')


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""
    max_attempts: int = 3
    initial_delay: float = 0.5       # seconds
    max_delay: float = 10.0          # seconds
    exponential_base: float = 2.0
    jitter: bool = True              # Add randomness to prevent thundering herd
    retry_on: tuple = (VoiceErrorType.TRANSIENT, VoiceErrorType.RATE_LIMITED)


def with_retry(
    config: Optional[RetryConfig] = None,
    provider: str = "unknown",
    operation: str = "unknown",
):
    """
    Decorator for async functions to add retry with exponential backoff.

    Usage:
        @with_retry(provider="elevenlabs", operation="tts_stream")
        async def generate_tts(text: str) -> bytes:
            ...
    """
    if config is None:
        config = RetryConfig()

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def wrapper(*args, **kwargs) -> T:
            last_error: Optional[Exception] = None

            for attempt in range(config.max_attempts):
                try:
                    return await func(*args, **kwargs)
                except Exception as e:
                    voice_error = classify_voice_error(e, provider)
                    last_error = e

                    # Check if this error type is retryable
                    if voice_error.error_type not in config.retry_on:
                        logger.warning(
                            f"[RETRY] {provider}/{operation}: Non-retryable error "
                            f"({voice_error.error_type.value}): {e}"
                        )
                        raise voice_error from e

                    # Check if we have attempts left
                    if attempt + 1 >= config.max_attempts:
                        logger.error(
                            f"[RETRY] {provider}/{operation}: Max attempts "
                            f"({config.max_attempts}) exhausted: {e}"
                        )
                        raise voice_error from e

                    # Calculate delay with exponential backoff
                    delay = min(
                        config.initial_delay * (config.exponential_base ** attempt),
                        config.max_delay
                    )

                    # Add jitter
                    if config.jitter:
                        delay = delay * (0.5 + random.random())

                    logger.info(
                        f"[RETRY] {provider}/{operation}: Attempt {attempt + 1}/{config.max_attempts} "
                        f"failed ({voice_error.error_type.value}), retrying in {delay:.2f}s"
                    )

                    await asyncio.sleep(delay)

            # Should not reach here, but just in case
            raise last_error or RuntimeError("Retry failed without error")

        return wrapper
    return decorator


# =============================================================================
# Credential Validation
# =============================================================================

def validate_api_key(api_key: Optional[str], provider: str) -> bool:
    """
    Validate API key format for a provider.

    Returns True if key appears valid, False otherwise.
    Does NOT verify the key with the provider (use test_credentials for that).
    """
    if not api_key or not isinstance(api_key, str):
        return False

    api_key = api_key.strip()

    # Check for placeholder values
    placeholders = [
        "placeholder", "your-api-key", "your_api_key", "xxx", "test",
        "sk-test", "sk_test", "api-key", "api_key", "changeme", "secret",
        "example", "demo", "sample"
    ]
    if api_key.lower() in placeholders:
        return False

    # Provider-specific format validation
    if provider == "openai":
        # OpenAI keys start with sk-proj- or sk-
        if not (api_key.startswith("sk-proj-") or api_key.startswith("sk-")):
            return False
        if len(api_key) < 20:
            return False

    elif provider == "elevenlabs":
        # ElevenLabs keys are alphanumeric, typically 32+ chars
        if len(api_key) < 20:
            return False

    elif provider == "deepgram":
        # Deepgram keys are alphanumeric, typically 40 chars
        if len(api_key) < 20:
            return False

    elif provider == "anthropic":
        # Anthropic keys start with sk-ant-
        if not api_key.startswith("sk-ant-"):
            return False
        if len(api_key) < 20:
            return False

    return True


async def test_credentials(provider: str, api_key: str) -> Dict[str, Any]:
    """
    Test credentials by making a lightweight API call.

    Returns:
        {
            "valid": bool,
            "provider": str,
            "error": Optional[str],
            "latency_ms": float,
        }
    """
    import httpx

    start = time.time()
    result = {
        "valid": False,
        "provider": provider,
        "error": None,
        "latency_ms": 0,
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            if provider == "elevenlabs":
                # Get voices list (lightweight call)
                resp = await client.get(
                    "https://api.elevenlabs.io/v1/voices",
                    headers={"xi-api-key": api_key}
                )
                result["valid"] = resp.status_code == 200

            elif provider == "deepgram":
                # Get usage (lightweight call)
                resp = await client.get(
                    "https://api.deepgram.com/v1/projects",
                    headers={"Authorization": f"Token {api_key}"}
                )
                result["valid"] = resp.status_code == 200

            elif provider == "openai":
                # Get models list (lightweight call)
                resp = await client.get(
                    "https://api.openai.com/v1/models",
                    headers={"Authorization": f"Bearer {api_key}"}
                )
                result["valid"] = resp.status_code == 200

            else:
                result["error"] = f"Unknown provider: {provider}"

    except Exception as e:
        result["error"] = str(e)

    result["latency_ms"] = (time.time() - start) * 1000
    return result


# =============================================================================
# Structured Logging for Voice Sessions
# =============================================================================

class VoiceSessionLogger:
    """
    Structured logger for voice session events.

    Provides consistent logging format for voice session lifecycle,
    making it easier to track and debug voice issues.
    """

    def __init__(self, session_id: str, ecosystem_id: int, agent_id: int):
        self.session_id = session_id
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self._start_time = time.time()
        self._metrics: Dict[str, Any] = {
            "stt_calls": 0,
            "stt_latency_ms": [],
            "tts_calls": 0,
            "tts_latency_ms": [],
            "tts_chars": 0,
            "llm_calls": 0,
            "llm_latency_ms": [],
            "errors": 0,
            "retries": 0,
        }

    def _log(self, level: str, event: str, **kwargs):
        """Internal logging with standard context."""
        msg = {
            "event": event,
            "session_id": self.session_id,
            "ecosystem_id": self.ecosystem_id,
            "agent_id": self.agent_id,
            "elapsed_ms": int((time.time() - self._start_time) * 1000),
            **kwargs
        }
        getattr(logger, level)(f"[VOICE] {msg}")

    def session_started(self, provider_config: Dict[str, Any]):
        """Log session start."""
        self._log("info", "session_started", config=provider_config)

    def session_ended(self, reason: str = "normal"):
        """Log session end with metrics summary."""
        duration_s = time.time() - self._start_time
        metrics_summary = {
            "duration_seconds": round(duration_s, 2),
            "stt_calls": self._metrics["stt_calls"],
            "tts_calls": self._metrics["tts_calls"],
            "tts_chars": self._metrics["tts_chars"],
            "llm_calls": self._metrics["llm_calls"],
            "errors": self._metrics["errors"],
            "retries": self._metrics["retries"],
        }

        # Calculate averages
        if self._metrics["stt_latency_ms"]:
            metrics_summary["stt_avg_latency_ms"] = round(
                sum(self._metrics["stt_latency_ms"]) / len(self._metrics["stt_latency_ms"]), 2
            )
        if self._metrics["tts_latency_ms"]:
            metrics_summary["tts_avg_latency_ms"] = round(
                sum(self._metrics["tts_latency_ms"]) / len(self._metrics["tts_latency_ms"]), 2
            )
        if self._metrics["llm_latency_ms"]:
            metrics_summary["llm_avg_latency_ms"] = round(
                sum(self._metrics["llm_latency_ms"]) / len(self._metrics["llm_latency_ms"]), 2
            )

        self._log("info", "session_ended", reason=reason, metrics=metrics_summary)

    def stt_started(self, provider: str, audio_duration_ms: int):
        """Log STT operation start."""
        self._log("debug", "stt_started", provider=provider, audio_duration_ms=audio_duration_ms)

    def stt_completed(self, provider: str, latency_ms: float, transcript_length: int):
        """Log STT operation completion."""
        self._metrics["stt_calls"] += 1
        self._metrics["stt_latency_ms"].append(latency_ms)
        self._log(
            "info", "stt_completed",
            provider=provider, latency_ms=round(latency_ms, 2),
            transcript_length=transcript_length
        )

    def tts_started(self, provider: str, text_length: int):
        """Log TTS operation start."""
        self._log("debug", "tts_started", provider=provider, text_length=text_length)

    def tts_completed(self, provider: str, latency_ms: float, text_length: int, audio_bytes: int):
        """Log TTS operation completion."""
        self._metrics["tts_calls"] += 1
        self._metrics["tts_latency_ms"].append(latency_ms)
        self._metrics["tts_chars"] += text_length
        self._log(
            "info", "tts_completed",
            provider=provider, latency_ms=round(latency_ms, 2),
            text_length=text_length, audio_bytes=audio_bytes
        )

    def llm_started(self, provider: str, input_length: int):
        """Log LLM operation start."""
        self._log("debug", "llm_started", provider=provider, input_length=input_length)

    def llm_completed(self, provider: str, latency_ms: float, output_length: int, tool_calls: int = 0):
        """Log LLM operation completion."""
        self._metrics["llm_calls"] += 1
        self._metrics["llm_latency_ms"].append(latency_ms)
        self._log(
            "info", "llm_completed",
            provider=provider, latency_ms=round(latency_ms, 2),
            output_length=output_length, tool_calls=tool_calls
        )

    def error(self, operation: str, error: Union[Exception, VoiceError], retryable: bool = False):
        """Log an error."""
        self._metrics["errors"] += 1
        if retryable:
            self._metrics["retries"] += 1

        error_info = {
            "operation": operation,
            "error_type": error.error_type.value if isinstance(error, VoiceError) else "unknown",
            "message": str(error),
            "retryable": retryable,
        }
        self._log("error", "error", **error_info)

    def circuit_breaker_triggered(self, provider: str, state: str):
        """Log circuit breaker state change."""
        self._log("warning", "circuit_breaker", provider=provider, state=state)

    def get_metrics(self) -> Dict[str, Any]:
        """Get current session metrics."""
        return dict(self._metrics)
