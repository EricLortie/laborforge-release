"""
Resilient client for the Voice Sidecar (TTS/STT service).

Features:
- Retry with exponential backoff for transient failures
- Circuit breaker for provider outages
- Structured error classification
- Connection pooling for efficiency
- Configurable timeouts
- Latency metrics collection
"""
import asyncio
import json
import logging
import time
import random
from dataclasses import dataclass, field
from typing import AsyncIterator, Dict, List, Optional, Any

import httpx

from modules.voice.resilience import (
    VoiceCircuitBreaker,
    VoiceError,
    VoiceErrorType,
    classify_voice_error,
    CircuitBreakerConfig,
)

logger = logging.getLogger(__name__)


# =============================================================================
# Metrics Collection
# =============================================================================

@dataclass
class OperationMetrics:
    """Metrics for a single operation type (tts, stt)."""
    total_calls: int = 0
    successful_calls: int = 0
    failed_calls: int = 0
    total_retries: int = 0
    latencies_ms: List[float] = field(default_factory=list)
    errors_by_type: Dict[str, int] = field(default_factory=dict)

    def record_success(self, latency_ms: float):
        """Record a successful operation."""
        self.total_calls += 1
        self.successful_calls += 1
        self.latencies_ms.append(latency_ms)
        # Keep only last 1000 latencies to bound memory
        if len(self.latencies_ms) > 1000:
            self.latencies_ms = self.latencies_ms[-1000:]

    def record_failure(self, error_type: str, had_retries: int = 0):
        """Record a failed operation."""
        self.total_calls += 1
        self.failed_calls += 1
        self.total_retries += had_retries
        self.errors_by_type[error_type] = self.errors_by_type.get(error_type, 0) + 1

    def get_summary(self) -> Dict[str, Any]:
        """Get metrics summary."""
        summary = {
            "total_calls": self.total_calls,
            "successful_calls": self.successful_calls,
            "failed_calls": self.failed_calls,
            "success_rate": (self.successful_calls / self.total_calls * 100) if self.total_calls > 0 else 0,
            "total_retries": self.total_retries,
            "errors_by_type": dict(self.errors_by_type),
        }
        if self.latencies_ms:
            sorted_latencies = sorted(self.latencies_ms)
            summary["latency"] = {
                "avg_ms": round(sum(self.latencies_ms) / len(self.latencies_ms), 2),
                "p50_ms": round(sorted_latencies[len(sorted_latencies) // 2], 2),
                "p95_ms": round(sorted_latencies[int(len(sorted_latencies) * 0.95)], 2),
                "p99_ms": round(sorted_latencies[int(len(sorted_latencies) * 0.99)], 2),
                "min_ms": round(min(self.latencies_ms), 2),
                "max_ms": round(max(self.latencies_ms), 2),
            }
        return summary


class SidecarMetrics:
    """Metrics collector for voice sidecar operations."""

    # Class-level singleton
    _instance: Optional["SidecarMetrics"] = None

    def __init__(self):
        self._metrics: Dict[str, OperationMetrics] = {}
        self._start_time = time.time()

    @classmethod
    def get_instance(cls) -> "SidecarMetrics":
        """Get or create the metrics singleton."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def get_operation_metrics(self, operation: str) -> OperationMetrics:
        """Get or create metrics for an operation."""
        if operation not in self._metrics:
            self._metrics[operation] = OperationMetrics()
        return self._metrics[operation]

    def record_success(self, operation: str, latency_ms: float, context: Optional[Dict] = None):
        """Record a successful operation with structured logging."""
        metrics = self.get_operation_metrics(operation)
        metrics.record_success(latency_ms)

        # Structured log for metrics collection/aggregation
        log_data = {
            "event": "sidecar_operation_success",
            "operation": operation,
            "latency_ms": round(latency_ms, 2),
            **(context or {}),
        }
        logger.info(f"[SIDECAR_METRICS] {json.dumps(log_data)}")

    def record_failure(self, operation: str, error_type: str, retries: int = 0, context: Optional[Dict] = None):
        """Record a failed operation with structured logging."""
        metrics = self.get_operation_metrics(operation)
        metrics.record_failure(error_type, retries)

        # Structured log for metrics collection/aggregation
        log_data = {
            "event": "sidecar_operation_failure",
            "operation": operation,
            "error_type": error_type,
            "retries": retries,
            **(context or {}),
        }
        logger.warning(f"[SIDECAR_METRICS] {json.dumps(log_data)}")

    def get_all_metrics(self) -> Dict[str, Any]:
        """Get all metrics as a summary dict."""
        return {
            "uptime_seconds": round(time.time() - self._start_time, 2),
            "operations": {
                op: metrics.get_summary()
                for op, metrics in self._metrics.items()
            }
        }


@dataclass
class SidecarClientConfig:
    """Configuration for voice sidecar client."""
    base_url: str
    timeout_ms: int = 15000
    tts_timeout_ms: int = 60000
    max_retries: int = 3
    initial_retry_delay: float = 0.5
    max_retry_delay: float = 10.0
    circuit_breaker_enabled: bool = True
    circuit_failure_threshold: int = 5
    circuit_timeout_seconds: float = 30.0


def _extract_error_detail(raw: bytes) -> str:
    """
    Best-effort extraction of a useful error message from a sidecar response body.
    """
    try:
        data = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
        if isinstance(data, dict):
            detail = data.get("detail") or data.get("error") or data.get("message")
            if isinstance(detail, (str, int, float)):
                return str(detail)
            return json.dumps(data)
        return json.dumps(data)
    except Exception:
        # Non-JSON, return decoded text
        return raw.decode("utf-8", errors="ignore")


def _tts_payload(
    text: str,
    voice_id: Optional[str],
    language: Optional[str],
    ecosystem_id: int,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    voice: Optional[str] = None,
) -> Dict[str, Any]:
    """Build the sidecar TTS payload.

    ``provider``/``model`` are only included when set: an older sidecar
    ignores unknown keys, and omitting ``provider`` keeps the sidecar's
    ElevenLabs default (back-compat). ``base_url``/``voice`` carry the local
    OpenAI-compatible engine (LocalAI) endpoint + named voice for the
    openai_compatible provider.
    """
    payload: Dict[str, Any] = {
        "text": text,
        "voice_id": voice_id,
        "language": language,
        "ecosystem_id": ecosystem_id,
    }
    if provider:
        payload["provider"] = provider
    if model:
        payload["model"] = model
    if base_url:
        payload["base_url"] = base_url
    if voice:
        payload["voice"] = voice
    return payload


def _classify_http_error(status_code: int, detail: str, operation: str) -> VoiceError:
    """Classify HTTP error into VoiceError."""
    detail_lower = detail.lower()

    if status_code == 429:
        return VoiceError(
            error_type=VoiceErrorType.RATE_LIMITED,
            message=f"Rate limited by voice sidecar: {detail}",
            provider="sidecar",
            operation=operation,
            retryable=True,
        )

    if status_code in (401, 403):
        return VoiceError(
            error_type=VoiceErrorType.AUTHENTICATION,
            message=f"Authentication failed: {detail}",
            provider="sidecar",
            operation=operation,
            retryable=False,
        )

    if status_code == 404:
        if "voice" in detail_lower:
            return VoiceError(
                error_type=VoiceErrorType.NOT_FOUND,
                message=f"Voice not found: {detail}",
                provider="sidecar",
                operation=operation,
                retryable=False,
            )
        return VoiceError(
            error_type=VoiceErrorType.NOT_FOUND,
            message=f"Resource not found: {detail}",
            provider="sidecar",
            operation=operation,
            retryable=False,
        )

    if status_code >= 500:
        return VoiceError(
            error_type=VoiceErrorType.PROVIDER_DOWN,
            message=f"Sidecar error ({status_code}): {detail}",
            provider="sidecar",
            operation=operation,
            retryable=True,
        )

    if status_code >= 400:
        return VoiceError(
            error_type=VoiceErrorType.CONFIGURATION,
            message=f"Bad request ({status_code}): {detail}",
            provider="sidecar",
            operation=operation,
            retryable=False,
        )

    return VoiceError(
        error_type=VoiceErrorType.UNKNOWN,
        message=f"Unexpected status ({status_code}): {detail}",
        provider="sidecar",
        operation=operation,
        retryable=False,
    )


class VoiceSidecarClient:
    """
    Resilient HTTP client for the voice sidecar.

    Features:
    - Automatic retry with exponential backoff for transient failures
    - Circuit breaker to prevent cascading failures
    - Structured error classification
    - Connection pooling
    - Latency metrics collection
    """

    def __init__(
        self,
        base_url: str,
        timeout_ms: int = 15000,
        config: Optional[SidecarClientConfig] = None,
    ):
        if config:
            self.config = config
        else:
            self.config = SidecarClientConfig(
                base_url=base_url,
                timeout_ms=timeout_ms,
            )

        self.base_url = self.config.base_url.rstrip("/")
        self.timeout = httpx.Timeout(self.config.timeout_ms / 1000.0)
        self.tts_timeout = httpx.Timeout(self.config.tts_timeout_ms / 1000.0)

        # Connection-pooled client for efficiency
        self._client = httpx.AsyncClient(
            timeout=self.timeout,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )

        # Circuit breaker (shared across instances via class-level storage)
        if self.config.circuit_breaker_enabled:
            self._circuit = VoiceCircuitBreaker.get_or_create(
                "voice_sidecar",
                CircuitBreakerConfig(
                    failure_threshold=self.config.circuit_failure_threshold,
                    timeout_seconds=self.config.circuit_timeout_seconds,
                )
            )
        else:
            self._circuit = None

        # Metrics collector (shared singleton)
        self._metrics = SidecarMetrics.get_instance()

    async def _execute_with_retry(
        self,
        operation: str,
        request_fn,
        max_retries: Optional[int] = None,
    ):
        """
        Execute a request with retry logic and circuit breaker.

        Args:
            operation: Name of the operation (for logging)
            request_fn: Async function that performs the actual request
            max_retries: Override max retries (default from config)

        Returns:
            Result of request_fn

        Raises:
            VoiceError: On failure after retries exhausted
        """
        retries = max_retries if max_retries is not None else self.config.max_retries
        last_error: Optional[Exception] = None

        # Check circuit breaker
        if self._circuit and not self._circuit.can_execute():
            status = self._circuit.get_status()
            raise VoiceError(
                error_type=VoiceErrorType.PROVIDER_DOWN,
                message=f"Voice sidecar circuit breaker is OPEN. Last error: {status.get('last_error', 'unknown')}",
                provider="sidecar",
                operation=operation,
                retryable=False,
            )

        total_retries = 0
        for attempt in range(retries):
            try:
                start_time = time.time()
                result = await request_fn()
                latency_ms = (time.time() - start_time) * 1000

                # Record success with circuit breaker
                if self._circuit:
                    await self._circuit.record_success()

                # Record success metrics
                self._metrics.record_success(
                    operation=operation,
                    latency_ms=latency_ms,
                    context={"attempt": attempt + 1, "had_retries": total_retries}
                )

                logger.debug(
                    f"[SIDECAR] {operation} succeeded in {latency_ms:.0f}ms "
                    f"(attempt {attempt + 1}/{retries})"
                )
                return result

            except VoiceError as e:
                last_error = e
                total_retries = attempt
                if not e.retryable or attempt + 1 >= retries:
                    if self._circuit:
                        await self._circuit.record_failure(e)
                    # Record failure metrics
                    self._metrics.record_failure(
                        operation=operation,
                        error_type=e.error_type.value,
                        retries=total_retries,
                        context={"message": e.message[:100]}
                    )
                    raise

                # Calculate backoff delay
                delay = self._calculate_delay(attempt)
                logger.warning(
                    f"[SIDECAR] {operation} failed ({e.error_type.value}), "
                    f"retrying in {delay:.2f}s (attempt {attempt + 1}/{retries}): {e.message}"
                )
                await asyncio.sleep(delay)

            except httpx.TimeoutException as e:
                last_error = VoiceError(
                    error_type=VoiceErrorType.TRANSIENT,
                    message=f"Request timed out: {e}",
                    provider="sidecar",
                    operation=operation,
                    retryable=True,
                    original_error=e,
                )
                total_retries = attempt
                if attempt + 1 >= retries:
                    if self._circuit:
                        await self._circuit.record_failure(last_error)
                    self._metrics.record_failure(
                        operation=operation,
                        error_type="transient",
                        retries=total_retries,
                        context={"reason": "timeout"}
                    )
                    raise last_error

                delay = self._calculate_delay(attempt)
                logger.warning(
                    f"[SIDECAR] {operation} timed out, "
                    f"retrying in {delay:.2f}s (attempt {attempt + 1}/{retries})"
                )
                await asyncio.sleep(delay)

            except httpx.ConnectError as e:
                last_error = VoiceError(
                    error_type=VoiceErrorType.PROVIDER_DOWN,
                    message=f"Connection failed: {e}",
                    provider="sidecar",
                    operation=operation,
                    retryable=True,
                    original_error=e,
                )
                total_retries = attempt
                if attempt + 1 >= retries:
                    if self._circuit:
                        await self._circuit.record_failure(last_error)
                    self._metrics.record_failure(
                        operation=operation,
                        error_type="provider_down",
                        retries=total_retries,
                        context={"reason": "connection_failed"}
                    )
                    raise last_error

                delay = self._calculate_delay(attempt)
                logger.warning(
                    f"[SIDECAR] {operation} connection failed, "
                    f"retrying in {delay:.2f}s (attempt {attempt + 1}/{retries})"
                )
                await asyncio.sleep(delay)

            except Exception as e:
                last_error = classify_voice_error(e, "sidecar")
                last_error.operation = operation
                total_retries = attempt

                if not last_error.retryable or attempt + 1 >= retries:
                    if self._circuit:
                        await self._circuit.record_failure(last_error)
                    self._metrics.record_failure(
                        operation=operation,
                        error_type=last_error.error_type.value,
                        retries=total_retries,
                        context={"message": str(e)[:100]}
                    )
                    raise last_error

                delay = self._calculate_delay(attempt)
                logger.warning(
                    f"[SIDECAR] {operation} failed ({last_error.error_type.value}), "
                    f"retrying in {delay:.2f}s (attempt {attempt + 1}/{retries}): {e}"
                )
                await asyncio.sleep(delay)

        # Should not reach here
        raise last_error or RuntimeError(f"{operation} failed without error")

    def _calculate_delay(self, attempt: int) -> float:
        """Calculate retry delay with exponential backoff and jitter."""
        delay = min(
            self.config.initial_retry_delay * (2 ** attempt),
            self.config.max_retry_delay
        )
        # Add jitter (0.5 to 1.5 multiplier)
        jitter = 0.5 + random.random()
        return delay * jitter

    async def tts(
        self,
        text: str,
        voice_id: Optional[str],
        language: Optional[str],
        ecosystem_id: int,
        auth_token: Optional[str] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        voice: Optional[str] = None,
    ) -> bytes:
        """
        Convert text to speech (non-streaming).

        Args:
            text: Text to convert
            voice_id: Provider voice ID (required for ElevenLabs; Aura encodes
                the voice in the model id)
            language: Language code (e.g., "en")
            ecosystem_id: Ecosystem ID for routing
            auth_token: JWT for authentication
            provider: TTS provider (from voice_mode.traditional.tts_provider;
                sidecar defaults to ElevenLabs when omitted)
            model: TTS model id (from voice_mode.traditional.tts_model)

        Returns:
            Audio bytes

        Raises:
            VoiceError: On failure
        """
        async def _request():
            payload = _tts_payload(text, voice_id, language, ecosystem_id, provider, model, base_url, voice)
            url = f"{self.base_url}/tts"
            headers = {}
            if auth_token:
                headers["Authorization"] = f"Bearer {auth_token}"

            resp = await self._client.post(url, json=payload, headers=headers)

            if resp.status_code >= 400:
                detail = _extract_error_detail(resp.content or b"")
                logger.error(f"[SIDECAR] TTS error {resp.status_code}: {detail}")
                raise _classify_http_error(resp.status_code, detail, "tts")

            return resp.content

        return await self._execute_with_retry("tts", _request)

    async def stt(
        self,
        pcm: bytes,
        sample_rate: int,
        language: Optional[str],
        ecosystem_id: int,
        auth_token: Optional[str] = None,
        provider: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Dict:
        """
        Convert speech to text.

        Args:
            pcm: PCM audio data (s16le format)
            sample_rate: Audio sample rate
            language: Language code (e.g., "en")
            ecosystem_id: Ecosystem ID for routing
            auth_token: JWT for authentication

        Returns:
            Dict with transcript and metadata

        Raises:
            VoiceError: On failure
        """
        async def _request():
            headers = {
                "Content-Type": f"audio/pcm; rate={sample_rate}; format=s16le"
            }
            params = {
                "sample_rate": str(sample_rate),
                "ecosystem_id": str(ecosystem_id)
            }
            if language:
                params["language"] = language
            # Local OpenAI-compatible STT (LocalAI Whisper) routing.
            if provider:
                params["provider"] = provider
            if base_url:
                params["base_url"] = base_url
            if model:
                params["model"] = model
            url = f"{self.base_url}/stt"
            if auth_token:
                headers["Authorization"] = f"Bearer {auth_token}"

            resp = await self._client.post(url, params=params, content=pcm, headers=headers)

            if resp.status_code >= 400:
                detail = _extract_error_detail(resp.content or b"")
                logger.error(f"[SIDECAR] STT error {resp.status_code}: {detail}")
                raise _classify_http_error(resp.status_code, detail, "stt")

            return resp.json()

        return await self._execute_with_retry("stt", _request)

    async def tts_stream(
        self,
        text: str,
        voice_id: Optional[str],
        language: Optional[str],
        ecosystem_id: int,
        auth_token: Optional[str] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
    ) -> AsyncIterator[bytes]:
        """
        Convert text to speech with streaming output.

        Note: Streaming does not support retry mid-stream. The initial
        connection is retried, but if the stream fails mid-way, an
        error is raised.

        Args:
            text: Text to convert
            voice_id: ElevenLabs voice ID
            language: Language code (e.g., "en")
            ecosystem_id: Ecosystem ID for routing
            auth_token: JWT for authentication

        Yields:
            Audio chunks

        Raises:
            VoiceError: On failure
        """
        # Check circuit breaker before starting stream
        if self._circuit and not self._circuit.can_execute():
            status = self._circuit.get_status()
            raise VoiceError(
                error_type=VoiceErrorType.PROVIDER_DOWN,
                message=f"Voice sidecar circuit breaker is OPEN. Last error: {status.get('last_error', 'unknown')}",
                provider="sidecar",
                operation="tts_stream",
                retryable=False,
            )

        payload = _tts_payload(text, voice_id, language, ecosystem_id, provider, model)
        url = f"{self.base_url}/tts/stream"
        headers = {}
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"

        # Streaming uses a fresh client with longer timeout
        try:
            async with httpx.AsyncClient(timeout=self.tts_timeout) as tts_client:
                async with tts_client.stream("POST", url, json=payload, headers=headers) as resp:
                    if resp.status_code >= 400:
                        try:
                            raw = await resp.aread()
                            detail = _extract_error_detail(raw)
                            logger.error(
                                f"[SIDECAR] TTS stream error {resp.status_code}: {detail}"
                            )
                            error = _classify_http_error(resp.status_code, detail, "tts_stream")
                        except Exception:
                            error = VoiceError(
                                error_type=VoiceErrorType.PROVIDER_DOWN,
                                message=f"TTS stream error {resp.status_code}",
                                provider="sidecar",
                                operation="tts_stream",
                                retryable=True,
                            )

                        if self._circuit:
                            await self._circuit.record_failure(error)
                        raise error

                    # Stream successful - record success
                    if self._circuit:
                        await self._circuit.record_success()

                    async for chunk in resp.aiter_bytes():
                        if chunk:
                            yield chunk

        except VoiceError:
            raise
        except httpx.TimeoutException as e:
            error = VoiceError(
                error_type=VoiceErrorType.TRANSIENT,
                message=f"TTS stream timed out: {e}",
                provider="sidecar",
                operation="tts_stream",
                retryable=True,
                original_error=e,
            )
            if self._circuit:
                await self._circuit.record_failure(error)
            raise error
        except Exception as e:
            error = classify_voice_error(e, "sidecar")
            error.operation = "tts_stream"
            if self._circuit:
                await self._circuit.record_failure(error)
            raise error

    async def health_check(self) -> Dict:
        """
        Check sidecar health.

        Returns:
            Health status dict

        Raises:
            VoiceError: If sidecar is unavailable
        """
        try:
            resp = await self._client.get(f"{self.base_url}/health")
            if resp.status_code == 200:
                return resp.json()
            return {"status": "unhealthy", "status_code": resp.status_code}
        except Exception as e:
            raise VoiceError(
                error_type=VoiceErrorType.PROVIDER_DOWN,
                message=f"Sidecar health check failed: {e}",
                provider="sidecar",
                operation="health_check",
                retryable=True,
                original_error=e,
            )

    def get_circuit_status(self) -> Optional[Dict]:
        """Get circuit breaker status."""
        if self._circuit:
            return self._circuit.get_status()
        return None

    def get_metrics(self) -> Dict[str, Any]:
        """
        Get sidecar client metrics.

        Returns:
            Dict with operation metrics including:
            - success/failure counts
            - latency percentiles (p50, p95, p99)
            - error breakdown by type
        """
        return self._metrics.get_all_metrics()

    async def close(self) -> None:
        """Close the client and release resources."""
        try:
            await self._client.aclose()
        except Exception:
            pass
