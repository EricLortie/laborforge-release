"""
Voice Resilience Module Tests

Tests for circuit breaker, retry logic, error classification, and credential validation.
"""

import pytest
import asyncio
from unittest.mock import Mock, patch, AsyncMock
from datetime import datetime, timezone

from modules.voice.resilience import (
    VoiceError,
    VoiceErrorType,
    VoiceCircuitBreaker,
    CircuitState,
    CircuitBreakerConfig,
    RetryConfig,
    VoiceSessionLogger,
    classify_voice_error,
    validate_api_key,
    with_retry,
)


@pytest.mark.unit
class TestVoiceErrorType:
    """Test VoiceErrorType enum values."""

    def test_all_error_types_defined(self):
        """All expected error types exist."""
        assert VoiceErrorType.TRANSIENT.value == "transient"
        assert VoiceErrorType.CONFIGURATION.value == "configuration"
        assert VoiceErrorType.RATE_LIMITED.value == "rate_limited"
        assert VoiceErrorType.NOT_FOUND.value == "not_found"
        assert VoiceErrorType.AUTHENTICATION.value == "authentication"
        assert VoiceErrorType.PROVIDER_DOWN.value == "provider_down"
        assert VoiceErrorType.UNKNOWN.value == "unknown"


@pytest.mark.unit
class TestVoiceError:
    """Test VoiceError dataclass."""

    def test_basic_error(self):
        """VoiceError can be created with minimal args."""
        error = VoiceError(
            error_type=VoiceErrorType.TRANSIENT,
            message="Test error"
        )
        assert error.error_type == VoiceErrorType.TRANSIENT
        assert error.message == "Test error"
        assert error.retryable is False
        assert error.provider is None

    def test_retryable_error(self):
        """VoiceError correctly marks retryable errors."""
        error = VoiceError(
            error_type=VoiceErrorType.RATE_LIMITED,
            message="Rate limit exceeded",
            retryable=True,
            provider="elevenlabs"
        )
        assert error.retryable is True
        assert error.provider == "elevenlabs"

    def test_error_str_format(self):
        """VoiceError __str__ returns formatted message."""
        error = VoiceError(
            error_type=VoiceErrorType.AUTHENTICATION,
            message="Invalid API key"
        )
        assert "[authentication]" in str(error).lower()
        assert "Invalid API key" in str(error)


@pytest.mark.unit
class TestClassifyVoiceError:
    """Test error classification logic."""

    def test_classify_rate_limit_429(self):
        """429 errors are classified as rate limited."""
        error = classify_voice_error(Exception("HTTP 429: Too many requests"), "elevenlabs")
        assert error.error_type == VoiceErrorType.RATE_LIMITED
        assert error.retryable is True

    def test_classify_rate_limit_text(self):
        """Rate limit text is classified correctly."""
        error = classify_voice_error(Exception("rate limit exceeded"), "deepgram")
        assert error.error_type == VoiceErrorType.RATE_LIMITED
        assert error.retryable is True

    def test_classify_auth_401(self):
        """401 errors are classified as authentication."""
        error = classify_voice_error(Exception("HTTP 401 Unauthorized"), "openai")
        assert error.error_type == VoiceErrorType.AUTHENTICATION
        assert error.retryable is False

    def test_classify_auth_403(self):
        """403 errors are classified as authentication."""
        error = classify_voice_error(Exception("403 Forbidden"), "elevenlabs")
        assert error.error_type == VoiceErrorType.AUTHENTICATION
        assert error.retryable is False

    def test_classify_not_found_404(self):
        """404 errors are classified as not found."""
        error = classify_voice_error(Exception("404 Not Found"), "elevenlabs")
        assert error.error_type == VoiceErrorType.NOT_FOUND
        assert error.retryable is False

    def test_classify_timeout(self):
        """Timeout errors are classified as transient."""
        error = classify_voice_error(Exception("Request timed out"), "deepgram")
        assert error.error_type == VoiceErrorType.TRANSIENT
        assert error.retryable is True

    def test_classify_connection_reset(self):
        """Connection reset errors are classified as transient."""
        error = classify_voice_error(Exception("Connection reset by peer"), "openai")
        assert error.error_type == VoiceErrorType.TRANSIENT
        assert error.retryable is True

    def test_classify_server_error_500(self):
        """500 errors are classified as provider down."""
        error = classify_voice_error(Exception("500 Internal Server Error"), "elevenlabs")
        assert error.error_type == VoiceErrorType.PROVIDER_DOWN
        assert error.retryable is True

    def test_classify_unknown(self):
        """Unknown errors are classified as unknown."""
        error = classify_voice_error(Exception("Something weird happened"), "test")
        assert error.error_type == VoiceErrorType.UNKNOWN
        assert error.retryable is False


@pytest.mark.unit
class TestValidateApiKey:
    """Test API key validation."""

    def test_empty_key_invalid(self):
        """Empty API keys are invalid."""
        assert validate_api_key("", "openai") is False
        assert validate_api_key(None, "openai") is False

    def test_placeholder_keys_invalid(self):
        """Placeholder API keys are invalid."""
        assert validate_api_key("placeholder", "openai") is False
        assert validate_api_key("your-api-key", "elevenlabs") is False
        assert validate_api_key("changeme", "deepgram") is False
        assert validate_api_key("xxx", "openai") is False

    def test_openai_key_format(self):
        """OpenAI keys must start with sk-."""
        assert validate_api_key("sk-proj-abc123def456ghi789jkl012", "openai") is True
        assert validate_api_key("sk-abc123def456ghi789jkl012", "openai") is True
        assert validate_api_key("not-an-openai-key", "openai") is False
        assert validate_api_key("sk-short", "openai") is False

    def test_anthropic_key_format(self):
        """Anthropic keys must start with sk-ant-."""
        assert validate_api_key("sk-ant-api03-abc123def456ghi789jkl012mno345pqr678stu901vwx234", "anthropic") is True
        assert validate_api_key("sk-ant-short", "anthropic") is False
        assert validate_api_key("not-anthropic", "anthropic") is False

    def test_elevenlabs_key_length(self):
        """ElevenLabs keys must be at least 20 chars."""
        assert validate_api_key("a" * 32, "elevenlabs") is True
        assert validate_api_key("short", "elevenlabs") is False

    def test_deepgram_key_length(self):
        """Deepgram keys must be at least 20 chars."""
        assert validate_api_key("a" * 40, "deepgram") is True
        assert validate_api_key("short", "deepgram") is False


@pytest.mark.unit
class TestCircuitBreakerConfig:
    """Test CircuitBreakerConfig dataclass."""

    def test_default_config(self):
        """Default config has expected values."""
        config = CircuitBreakerConfig()
        assert config.failure_threshold == 5
        assert config.success_threshold == 2
        assert config.timeout_seconds == 30.0

    def test_custom_config(self):
        """Custom config values are respected."""
        config = CircuitBreakerConfig(
            failure_threshold=3,
            success_threshold=1,
            timeout_seconds=60.0
        )
        assert config.failure_threshold == 3
        assert config.success_threshold == 1
        assert config.timeout_seconds == 60.0


@pytest.mark.unit
class TestVoiceCircuitBreaker:
    """Test circuit breaker state machine."""

    def setup_method(self):
        """Reset circuit breakers before each test."""
        VoiceCircuitBreaker._circuits.clear()

    def test_initial_state_closed(self):
        """New circuit breaker starts in CLOSED state."""
        circuit = VoiceCircuitBreaker("test_provider")
        assert circuit.state == CircuitState.CLOSED
        assert circuit.can_execute() is True

    def test_get_or_create_returns_same_instance(self):
        """get_or_create returns same instance for same provider."""
        circuit1 = VoiceCircuitBreaker.get_or_create("shared_provider")
        circuit2 = VoiceCircuitBreaker.get_or_create("shared_provider")
        assert circuit1 is circuit2

    def test_get_or_create_different_providers(self):
        """get_or_create returns different instances for different providers."""
        circuit1 = VoiceCircuitBreaker.get_or_create("provider_a")
        circuit2 = VoiceCircuitBreaker.get_or_create("provider_b")
        assert circuit1 is not circuit2

    @pytest.mark.asyncio
    async def test_record_success_in_closed_state(self):
        """Success in CLOSED state decrements failure count."""
        circuit = VoiceCircuitBreaker("test")
        circuit.failure_count = 3
        await circuit.record_success()
        assert circuit.failure_count == 2
        assert circuit.state == CircuitState.CLOSED

    @pytest.mark.asyncio
    async def test_circuit_opens_after_threshold(self):
        """Circuit opens after failure threshold is reached."""
        config = CircuitBreakerConfig(failure_threshold=3)
        circuit = VoiceCircuitBreaker("test", config)

        # Record failures up to threshold
        for i in range(3):
            await circuit.record_failure(Exception(f"Failure {i}"))

        assert circuit.state == CircuitState.OPEN
        assert circuit.can_execute() is False

    @pytest.mark.asyncio
    async def test_circuit_transitions_to_half_open(self):
        """Circuit transitions to HALF_OPEN after timeout."""
        config = CircuitBreakerConfig(failure_threshold=2, timeout_seconds=0.01)
        circuit = VoiceCircuitBreaker("test", config)

        # Open the circuit
        await circuit.record_failure(Exception("Failure 1"))
        await circuit.record_failure(Exception("Failure 2"))
        assert circuit.state == CircuitState.OPEN

        # Wait for timeout
        await asyncio.sleep(0.02)

        # Should transition to HALF_OPEN on can_execute check
        assert circuit.can_execute() is True
        assert circuit.state == CircuitState.HALF_OPEN

    @pytest.mark.asyncio
    async def test_half_open_closes_on_success(self):
        """Circuit closes after successes in HALF_OPEN state."""
        config = CircuitBreakerConfig(
            failure_threshold=2,
            success_threshold=2,
            timeout_seconds=0.01
        )
        circuit = VoiceCircuitBreaker("test", config)

        # Open the circuit
        await circuit.record_failure(Exception("Failure 1"))
        await circuit.record_failure(Exception("Failure 2"))

        # Wait for half-open
        await asyncio.sleep(0.02)
        circuit.can_execute()

        # Record successes
        await circuit.record_success()
        assert circuit.state == CircuitState.HALF_OPEN
        await circuit.record_success()
        assert circuit.state == CircuitState.CLOSED

    @pytest.mark.asyncio
    async def test_half_open_reopens_on_failure(self):
        """Circuit reopens on failure in HALF_OPEN state."""
        config = CircuitBreakerConfig(failure_threshold=2, timeout_seconds=0.01)
        circuit = VoiceCircuitBreaker("test", config)

        # Open the circuit
        await circuit.record_failure(Exception("Failure 1"))
        await circuit.record_failure(Exception("Failure 2"))

        # Wait for half-open
        await asyncio.sleep(0.02)
        circuit.can_execute()
        assert circuit.state == CircuitState.HALF_OPEN

        # Failure in half-open immediately reopens
        await circuit.record_failure(Exception("Failure in half-open"))
        assert circuit.state == CircuitState.OPEN

    def test_reset_clears_state(self):
        """reset() clears all circuit state."""
        circuit = VoiceCircuitBreaker("test")
        circuit.state = CircuitState.OPEN
        circuit.failure_count = 10
        circuit.success_count = 5

        circuit.reset()

        assert circuit.state == CircuitState.CLOSED
        assert circuit.failure_count == 0
        assert circuit.success_count == 0

    def test_get_status_returns_dict(self):
        """get_status returns a status dictionary."""
        circuit = VoiceCircuitBreaker("test_provider")
        status = circuit.get_status()

        assert status["provider"] == "test_provider"
        assert status["state"] == "closed"
        assert "failure_count" in status
        assert "success_count" in status

    def test_get_all_states(self):
        """get_all_states returns all circuit states."""
        VoiceCircuitBreaker.get_or_create("provider_1")
        VoiceCircuitBreaker.get_or_create("provider_2")

        states = VoiceCircuitBreaker.get_all_states()

        assert "provider_1" in states
        assert "provider_2" in states


@pytest.mark.unit
class TestRetryConfig:
    """Test RetryConfig dataclass."""

    def test_default_config(self):
        """Default config has expected values."""
        config = RetryConfig()
        assert config.max_attempts == 3
        assert config.initial_delay == 0.5
        assert config.max_delay == 10.0
        assert config.exponential_base == 2.0
        assert config.jitter is True

    def test_retry_on_default_types(self):
        """Default retry_on includes transient and rate limited."""
        config = RetryConfig()
        assert VoiceErrorType.TRANSIENT in config.retry_on
        assert VoiceErrorType.RATE_LIMITED in config.retry_on


@pytest.mark.unit
class TestWithRetryDecorator:
    """Test the with_retry decorator."""

    @pytest.mark.asyncio
    async def test_retry_succeeds_on_first_try(self):
        """Function succeeds without retry."""
        call_count = 0

        @with_retry(provider="test", operation="test_op")
        async def success_func():
            nonlocal call_count
            call_count += 1
            return "success"

        result = await success_func()
        assert result == "success"
        assert call_count == 1

    @pytest.mark.asyncio
    async def test_retry_on_transient_error(self):
        """Function retries on transient errors."""
        call_count = 0

        @with_retry(
            config=RetryConfig(max_attempts=3, initial_delay=0.01),
            provider="test",
            operation="test_op"
        )
        async def fail_then_succeed():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise Exception("Connection timed out")  # Transient
            return "success"

        result = await fail_then_succeed()
        assert result == "success"
        assert call_count == 3

    @pytest.mark.asyncio
    async def test_no_retry_on_auth_error(self):
        """Function does not retry on authentication errors."""
        call_count = 0

        @with_retry(
            config=RetryConfig(max_attempts=3),
            provider="test",
            operation="test_op"
        )
        async def auth_failure():
            nonlocal call_count
            call_count += 1
            raise Exception("401 Unauthorized")

        with pytest.raises(VoiceError) as exc_info:
            await auth_failure()

        assert exc_info.value.error_type == VoiceErrorType.AUTHENTICATION
        assert call_count == 1  # No retries

    @pytest.mark.asyncio
    async def test_exhausted_retries_raises(self):
        """Function raises after exhausting retries."""
        call_count = 0

        @with_retry(
            config=RetryConfig(max_attempts=2, initial_delay=0.01),
            provider="test",
            operation="test_op"
        )
        async def always_fail():
            nonlocal call_count
            call_count += 1
            raise Exception("Request timed out")

        with pytest.raises(VoiceError) as exc_info:
            await always_fail()

        assert exc_info.value.error_type == VoiceErrorType.TRANSIENT
        assert call_count == 2


@pytest.mark.unit
class TestVoiceSessionLogger:
    """Test VoiceSessionLogger structured logging."""

    def test_logger_initialization(self):
        """Logger initializes with session context."""
        logger = VoiceSessionLogger(
            session_id="sess_123",
            ecosystem_id=1,
            agent_id=2
        )
        assert logger.session_id == "sess_123"
        assert logger.ecosystem_id == 1
        assert logger.agent_id == 2

    def test_metrics_tracking(self):
        """Logger tracks metrics correctly."""
        logger = VoiceSessionLogger(
            session_id="sess_123",
            ecosystem_id=1,
            agent_id=2
        )

        # Record some operations
        logger.stt_completed("deepgram", 150.0, 25)
        logger.stt_completed("deepgram", 200.0, 30)
        logger.tts_completed("elevenlabs", 100.0, 50, 5000)
        logger.llm_completed("openai", 500.0, 100, tool_calls=2)

        metrics = logger.get_metrics()

        assert metrics["stt_calls"] == 2
        assert metrics["tts_calls"] == 1
        assert metrics["llm_calls"] == 1
        assert metrics["tts_chars"] == 50
        assert len(metrics["stt_latency_ms"]) == 2
        assert len(metrics["tts_latency_ms"]) == 1

    def test_error_tracking(self):
        """Logger tracks errors correctly."""
        logger = VoiceSessionLogger(
            session_id="sess_123",
            ecosystem_id=1,
            agent_id=2
        )

        error = VoiceError(
            error_type=VoiceErrorType.RATE_LIMITED,
            message="Rate limit exceeded"
        )
        logger.error("tts", error, retryable=True)
        logger.error("stt", Exception("Connection failed"), retryable=False)

        metrics = logger.get_metrics()
        assert metrics["errors"] == 2
        assert metrics["retries"] == 1
