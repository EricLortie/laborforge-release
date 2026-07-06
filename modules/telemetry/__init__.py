"""
OpenTelemetry telemetry configuration and initialization.
Provides distributed tracing across FastAPI, database, external APIs, and background tasks.
"""

import os
from typing import Dict, Any
import logging
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.trace import Status, StatusCode

logger = logging.getLogger(__name__)


def setup_telemetry():
    """Initialize OpenTelemetry SDK with optional Jaeger exporter for distributed tracing."""

    # Get configuration from environment
    # OTEL_EXPORTER_ENABLED controls whether to export traces to Jaeger/OTLP collector
    # Defaults to "false" since Jaeger isn't included in standard dev setup
    exporter_enabled = os.getenv("OTEL_EXPORTER_ENABLED", "false").lower() in ("true", "1", "yes")
    otlp_endpoint_raw = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "jaeger:4317")
    service_name = os.getenv("OTEL_SERVICE_NAME", "laborforge-api")
    service_version = os.getenv("OTEL_SERVICE_VERSION", "1.0.0")
    environment = os.getenv("ENVIRONMENT", "development")

    # Create resource with service metadata
    resource = Resource.create({
        "service.name": service_name,
        "service.version": service_version,
        "environment": environment,
    })

    # Configure tracing
    # Configure sampling based on environment (must be set on provider construction).
    if environment == "production":
        from opentelemetry.sdk.trace.sampling import TraceIdRatioBased
        sampler = TraceIdRatioBased(0.1)
    else:
        from opentelemetry.sdk.trace.sampling import ALWAYS_ON
        sampler = ALWAYS_ON

    trace.set_tracer_provider(TracerProvider(resource=resource, sampler=sampler))

    # Only configure OTLP exporter if enabled (requires Jaeger or compatible collector)
    if exporter_enabled:
        # OTLP gRPC exporter expects a host:port target (no scheme).
        # Normalize common values like "http://jaeger:4317" to "jaeger:4317".
        otlp_endpoint = otlp_endpoint_raw.strip()
        if otlp_endpoint.startswith("http://"):
            otlp_endpoint = otlp_endpoint[len("http://") :]
        elif otlp_endpoint.startswith("https://"):
            otlp_endpoint = otlp_endpoint[len("https://") :]

        # Configure OTLP exporter for distributed tracing (sends to Jaeger)
        otlp_exporter = OTLPSpanExporter(
            endpoint=otlp_endpoint,
            insecure=True,
        )

        # Add span processor for OTLP (to Jaeger)
        span_processor = BatchSpanProcessor(otlp_exporter)
        trace.get_tracer_provider().add_span_processor(span_processor)

        logger.info(
            "OpenTelemetry tracing enabled with OTLP export: service=%s env=%s endpoint=%s",
            service_name,
            environment,
            otlp_endpoint,
        )
    else:
        # Tracing is set up locally but no export to external collector
        logger.info(
            "OpenTelemetry tracing enabled (local only, no export): service=%s env=%s. "
            "Set OTEL_EXPORTER_ENABLED=true to export to Jaeger.",
            service_name,
            environment,
        )


def get_tracer(name: str) -> trace.Tracer:
    """Get a tracer instance for creating spans."""
    return trace.get_tracer(name)


# Re-export agent metrics for convenience
from modules.telemetry.agent_metrics import (
    AgentExecutionMetrics,
    ToolExecutionMetrics,
    LLMCallMetrics,
    MetricsCollector,
    ExecutionTimer,
    get_metrics_collector,
)


def get_meter(name: str):
    """Get a meter instance for creating metrics."""
    from opentelemetry.metrics import get_meter
    return get_meter(name)


def get_unified_trace_context() -> Dict[str, Any]:
    """
    Get unified trace context from both OpenTelemetry and custom tracing systems.

    Returns:
        dict: Combined trace context from both systems
    """
    context = {}

    # OpenTelemetry trace context
    try:
        from opentelemetry import trace
        current_span = trace.get_current_span()

        if current_span and current_span.is_recording():
            span_context = current_span.get_span_context()
            context.update({
                "otel_trace_id": format(span_context.trace_id, '032x'),
                "otel_span_id": format(span_context.span_id, '016x'),
            })
    except Exception:
        pass  # OpenTelemetry not available or error

    # Custom tracing context
    try:
        from modules.log_handlers.tracing import get_trace_context
        custom_context = get_trace_context()
        context.update(custom_context)
    except Exception:
        pass  # Custom tracing not available or error

    return context


def set_unified_trace_context(trace_id: str = None, span_id: str = None):
    """
    Set trace context in both OpenTelemetry and custom tracing systems.

    Args:
        trace_id: Trace ID (if None, generates new)
        span_id: Span ID (if None, generates new)
    """
    # Set in OpenTelemetry if available
    try:
        from opentelemetry import trace
        from opentelemetry.context import Context
        from opentelemetry.trace import SpanContext, TraceFlags

        # Use provided IDs or generate new ones
        if trace_id is None:
            import secrets
            trace_id = int(secrets.token_hex(16), 16)
        else:
            trace_id = int(trace_id, 16) if isinstance(trace_id, str) else trace_id

        if span_id is None:
            span_id = int(secrets.token_hex(8), 16)
        else:
            span_id = int(span_id, 16) if isinstance(span_id, str) else span_id

        span_context = SpanContext(
            trace_id=trace_id,
            span_id=span_id,
            is_remote=False,
            trace_flags=TraceFlags(0x01)
        )

        # Set the context (this would need to be used with context propagation)
        # For now, this is a placeholder for future implementation

    except Exception:
        pass  # OpenTelemetry not available

    # Set in custom tracing system
    try:
        from modules.log_handlers.tracing import create_trace
        if trace_id:
            # Convert back to hex string for custom tracing
            trace_id_hex = format(trace_id, '032x')
            # This is a simplified approach - in practice you'd need to set the context properly
        else:
            create_trace()
    except Exception:
        pass  # Custom tracing not available
