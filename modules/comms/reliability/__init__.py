"""Reliability primitives shared across every comms channel.

The three components keep separate concerns:

    DeadLetterQueue          — durable per-tenant retry queue, drains via Celery beat.
    ProviderCircuitBreaker   — per (ecosystem, channel, provider) failure window.
    SendRateAnomalyDetector  — per (ecosystem, channel, agent) rolling-rate guard.

All three speak the same telemetry surface: emit through
``modules.monitoring.event_bus.MonitoringEventBus`` so existing observability
keeps working unchanged.
"""

from modules.comms.reliability.dead_letter import (
    DeadLetterQueue,
    DLQEntry,
    DLQErrorKind,
)
from modules.comms.reliability.circuit_breaker import (
    BreakerState,
    ProviderCircuitBreaker,
)
from modules.comms.reliability.anomaly_detector import (
    AnomalyAction,
    AnomalyVerdict,
    SendRateAnomalyDetector,
    SendRateAnomalyExceeded,
)
from modules.comms.reliability.rate_limiter import (
    AcquisitionResult,
    ProviderRateLimiter,
    resolve_rate_config,
)

__all__ = [
    "DeadLetterQueue",
    "DLQEntry",
    "DLQErrorKind",
    "BreakerState",
    "ProviderCircuitBreaker",
    "AnomalyAction",
    "AnomalyVerdict",
    "SendRateAnomalyDetector",
    "SendRateAnomalyExceeded",
    "AcquisitionResult",
    "ProviderRateLimiter",
    "resolve_rate_config",
]
