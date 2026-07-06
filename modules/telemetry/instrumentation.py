"""
OpenTelemetry auto-instrumentation for FastAPI, database, HTTP clients, and background tasks.
Automatically adds tracing spans to common operations without code changes.
"""

from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from typing import Optional
import logging

logger = logging.getLogger(__name__)


def instrument_fastapi_app(app, excluded_urls: Optional[str] = None):
    """
    Auto-instrument FastAPI application.

    Args:
        app: FastAPI application instance
        excluded_urls: Comma-separated list of URL patterns to exclude from tracing
    """
    try:
        FastAPIInstrumentor.instrument_app(
            app,
            excluded_urls=excluded_urls or "/health,/metrics,/favicon.ico",
            server_request_hook=_fastapi_request_hook,
            client_request_hook=_fastapi_client_hook,
        )
        logger.info("FastAPI auto-instrumentation enabled")
    except Exception as e:
        logger.warning(f"Failed to instrument FastAPI: {e}")


def instrument_sqlalchemy(engine=None):
    """
    Auto-instrument SQLAlchemy database operations.

    Args:
        engine: SQLAlchemy engine instance (optional)
    """
    try:
        SQLAlchemyInstrumentor().instrument(
            engine=engine,
            enable_commenter=True,  # Add SQL comments with span info
        )
        logger.info("SQLAlchemy auto-instrumentation enabled")
    except Exception as e:
        logger.warning(f"Failed to instrument SQLAlchemy: {e}")


def instrument_httpx():
    """Auto-instrument HTTPX client requests."""
    try:
        HTTPXClientInstrumentor().instrument()
        logger.info("HTTPX auto-instrumentation enabled")
    except Exception as e:
        logger.warning(f"Failed to instrument HTTPX: {e}")


def instrument_redis():
    """Auto-instrument Redis operations."""
    try:
        RedisInstrumentor().instrument()
        logger.info("Redis auto-instrumentation enabled")
    except Exception as e:
        logger.warning(f"Failed to instrument Redis: {e}")


def _fastapi_request_hook(span, scope, receive):
    """Hook to add custom attributes to FastAPI request spans."""
    if span and span.is_recording():
        # Add ecosystem ID to spans if present in headers
        headers = dict(scope.get("headers", []))
        ecosystem_id = headers.get(b"x-ecosystem-id", b"").decode("utf-8", errors="ignore")
        if ecosystem_id:
            span.set_attribute("ecosystem.id", ecosystem_id)

        # Add user ID if available in request state
        # This would be set by authentication middleware
        user_id = getattr(receive, "user_id", None)
        if user_id:
            span.set_attribute("user.id", str(user_id))


def _fastapi_client_hook(span, method: str, url):
    """Hook to add custom attributes to FastAPI client spans."""
    if span and span.is_recording():
        # Add service name for external API calls
        if "api.openai.com" in str(url):
            span.set_attribute("service.name", "openai")
        elif "api.anthropic.com" in str(url):
            span.set_attribute("service.name", "anthropic")
        elif "localhost:11434" in str(url):  # Ollama
            span.set_attribute("service.name", "ollama")


def setup_all_instrumentation(app):
    """
    Set up all auto-instrumentation for the API process.

    Used from `runtime/api.py` on FastAPI startup. Mirror for Celery
    workers is `setup_worker_instrumentation` below.

    Args:
        app: FastAPI application instance
    """
    # Instrument FastAPI (must be done after app creation)
    instrument_fastapi_app(app)

    # Instrument database operations
    instrument_sqlalchemy()

    # Instrument external HTTP calls
    instrument_httpx()

    # Instrument Redis operations
    instrument_redis()

    # Note: Celery instrumentation not available in current OpenTelemetry version
    # instrument_celery()  # TODO: Add when available

    logger.info("All OpenTelemetry auto-instrumentation configured")


def setup_worker_instrumentation():
    """
    Set up auto-instrumentation for a Celery worker process.

    Called from `modules/celery_app.py` via the `worker_process_init`
    signal, once per prefork child. Mirrors `setup_all_instrumentation`
    minus the two pieces that don't apply in a worker context:

    - **FastAPI**: workers don't run an HTTP server.
    - **Redis**: Celery uses Redis for the broker/result backend, so
      instrumenting it would produce one Redis span per Celery
      heartbeat / task pickup — pure noise that drowns the LLM and
      MCP spans we actually care about. SQLAlchemy and HTTPX are kept
      because LLM/provider calls and DB writes are the high-value
      surfaces in worker traces.

    Manual spans declared at the call sites in
    `modules/telemetry/spans.py` (`llm_call_span`, `mcp_tool_call_span`,
    `embedding_call_span`, `workflow_execution_span`, `rag_processing_span`)
    flow through unchanged.
    """
    instrument_sqlalchemy()
    instrument_httpx()
    logger.info("Celery worker OpenTelemetry auto-instrumentation configured")

