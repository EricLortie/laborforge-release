"""
Distributed Tracing for LaborForge

Implements OpenTelemetry-compatible distributed tracing for request flow tracking.
Generates trace IDs and span IDs to track operations across the system.

This module provides a unified interface that:
- Uses OpenTelemetry when available for distributed tracing to Jaeger
- Falls back to custom context-based tracing when OTEL isn't initialized
- Maintains both systems in sync for maximum observability

Usage:
    from modules.log_handlers.tracing import create_trace, create_span, get_current_trace

    # Start a new trace
    trace_id = create_trace()

    # Create a span for an operation
    with create_span("agent_chat", trace_id=trace_id) as span:
        # Do work
        span.set_attribute("agent_id", agent.id)
        span.set_attribute("model", "gpt-4")

    # Get current trace context
    trace_context = get_current_trace()
"""

import uuid
import re
import time
import secrets
from typing import Optional, Dict, Any, List
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

# OpenTelemetry integration - lazy import to avoid circular dependencies
_otel_tracer = None
_otel_initialized = False


def _get_otel_tracer():
    """Get OpenTelemetry tracer if available."""
    global _otel_tracer, _otel_initialized

    if _otel_initialized:
        return _otel_tracer

    try:
        from opentelemetry import trace
        provider = trace.get_tracer_provider()
        # Check if a real tracer provider is set (not the default NoOp)
        if provider and not isinstance(provider, trace.NoOpTracerProvider):
            _otel_tracer = trace.get_tracer("laborforge.custom_tracing")
            _otel_initialized = True
            logger.debug("OpenTelemetry tracer available for custom tracing")
        else:
            _otel_tracer = None
            _otel_initialized = True
    except Exception as e:
        logger.debug(f"OpenTelemetry not available: {e}")
        _otel_tracer = None
        _otel_initialized = True

    return _otel_tracer

# Context variables for trace propagation
_current_trace_id: ContextVar[Optional[str]] = ContextVar('trace_id', default=None)
_current_span_id: ContextVar[Optional[str]] = ContextVar('span_id', default=None)
_span_stack: ContextVar[List[str]] = ContextVar('span_stack', default=[])


@dataclass
class Span:
    """
    Represents a single operation span in a distributed trace.

    This span automatically integrates with OpenTelemetry when available,
    creating both a custom span (for local logging) and an OTEL span
    (for distributed tracing to Jaeger).

    Attributes:
        span_id: Unique 64-bit span identifier (16 hex chars)
        trace_id: Trace this span belongs to (32 hex chars)
        parent_span_id: Parent span ID for nested operations
        operation_name: Name of the operation (e.g., "agent_chat", "llm_call")
        start_time: When the span started
        end_time: When the span ended
        duration_ms: Duration in milliseconds
        attributes: Key-value pairs for additional context
        success: Whether the operation succeeded
    """
    span_id: str
    trace_id: str
    parent_span_id: Optional[str]
    operation_name: str
    start_time: float
    end_time: Optional[float] = None
    duration_ms: Optional[float] = None
    attributes: Dict[str, Any] = field(default_factory=dict)
    success: bool = True
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    _otel_span: Any = field(default=None, repr=False)
    _otel_token: Any = field(default=None, repr=False)

    def __enter__(self):
        """Context manager entry: set this span as current."""
        self._token_trace = _current_trace_id.set(self.trace_id)
        self._token_span = _current_span_id.set(self.span_id)

        # Push to span stack
        stack = _span_stack.get()
        stack.append(self.span_id)
        self._token_stack = _span_stack.set(stack)

        # Also create an OpenTelemetry span if available
        tracer = _get_otel_tracer()
        if tracer:
            try:
                from opentelemetry import context as otel_context
                self._otel_span = tracer.start_span(self.operation_name)
                # Set initial attributes
                for key, value in self.attributes.items():
                    self._set_otel_attribute(key, value)
                # Attach to context
                self._otel_token = otel_context.attach(
                    otel_context.set_value("current_span", self._otel_span)
                )
            except Exception as e:
                logger.debug(f"Failed to create OTEL span: {e}")
                self._otel_span = None

        logger.debug(f"Started span {self.span_id} ({self.operation_name}) in trace {self.trace_id}")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit: end the span and restore parent context."""
        self.end()

        # Pop from span stack
        stack = _span_stack.get()
        if stack and stack[-1] == self.span_id:
            stack.pop()

        # Restore parent span context
        parent_span_id = stack[-1] if stack else None
        _current_span_id.set(parent_span_id)

        # Reset context tokens
        _current_trace_id.reset(self._token_trace)
        _current_span_id.reset(self._token_span)
        _span_stack.reset(self._token_stack)

        # Mark as failed if exception occurred
        if exc_type is not None:
            self.success = False
            self.error_type = exc_type.__name__
            self.error_message = str(exc_val)
            logger.debug(f"Span {self.span_id} failed: {self.error_type}: {self.error_message}")

        # End the OpenTelemetry span
        if self._otel_span:
            try:
                from opentelemetry import context as otel_context
                from opentelemetry.trace import Status, StatusCode

                if exc_type is not None:
                    self._otel_span.set_status(Status(StatusCode.ERROR, str(exc_val)))
                    self._otel_span.record_exception(exc_val)
                else:
                    self._otel_span.set_status(Status(StatusCode.OK))

                self._otel_span.end()
                if self._otel_token:
                    otel_context.detach(self._otel_token)
            except Exception as e:
                logger.debug(f"Failed to end OTEL span: {e}")

        logger.debug(f"Ended span {self.span_id} ({self.operation_name}): {self.duration_ms:.2f}ms")
        return False  # Don't suppress exceptions

    def end(self):
        """End the span and calculate duration."""
        if self.end_time is None:
            self.end_time = time.time()
            self.duration_ms = (self.end_time - self.start_time) * 1000

    def _set_otel_attribute(self, key: str, value: Any):
        """Set an attribute on the OTEL span if available."""
        if self._otel_span:
            try:
                # OTEL only accepts certain types
                if isinstance(value, (str, int, float, bool)):
                    self._otel_span.set_attribute(key, value)
                elif isinstance(value, (list, tuple)):
                    # Convert list items to strings if not primitive
                    self._otel_span.set_attribute(key, [str(v) if not isinstance(v, (str, int, float, bool)) else v for v in value])
                else:
                    self._otel_span.set_attribute(key, str(value))
            except Exception:
                pass  # Ignore OTEL attribute errors

    def set_attribute(self, key: str, value: Any):
        """Set an attribute on the span (both custom and OTEL)."""
        self.attributes[key] = value
        self._set_otel_attribute(key, value)

    def set_attributes(self, attributes: Dict[str, Any]):
        """Set multiple attributes on the span."""
        self.attributes.update(attributes)
        for key, value in attributes.items():
            self._set_otel_attribute(key, value)

    def mark_error(self, error_type: str, error_message: str):
        """Mark the span as failed with error details."""
        self.success = False
        self.error_type = error_type
        self.error_message = error_message

        # Also mark OTEL span as error
        if self._otel_span:
            try:
                from opentelemetry.trace import Status, StatusCode
                self._otel_span.set_status(Status(StatusCode.ERROR, error_message))
                self._otel_span.set_attribute("error.type", error_type)
                self._otel_span.set_attribute("error.message", error_message)
            except Exception:
                pass

    def to_log_context(self) -> Dict[str, Any]:
        """Convert span to log context dictionary."""
        context = {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "operation_name": self.operation_name,
            "duration_ms": self.duration_ms,
            "success": self.success,
        }

        if self.error_type:
            context["error_type"] = self.error_type
        if self.error_message:
            context["error_message"] = self.error_message

        # Merge span attributes
        context.update(self.attributes)

        return context


def generate_trace_id() -> str:
    """
    Generate a 128-bit trace ID (32 hex characters).
    Compatible with OpenTelemetry format.
    """
    return secrets.token_hex(16)


def generate_span_id() -> str:
    """
    Generate a 64-bit span ID (16 hex characters).
    Compatible with OpenTelemetry format.
    """
    return secrets.token_hex(8)


_TRACE_ID_RE = re.compile(r"^[0-9a-f]{16,64}$")


def _is_valid_trace_id(value: Optional[str]) -> bool:
    """True if ``value`` is a hex trace id we can safely adopt (OTEL/W3C style)."""
    return bool(value) and bool(_TRACE_ID_RE.match(value))


def create_trace(trace_id: Optional[str] = None) -> str:
    """
    Create (or adopt) a distributed trace and set it as the current trace.

    Args:
        trace_id: Adopt this id instead of generating a new one — used to
            establish a single canonical trace id once per request and share it
            across middlewares so audit rows and request-log rows correlate.
            A falsy or malformed value is ignored and a fresh id is generated.

    Returns:
        str: The active trace ID.
    """
    if not _is_valid_trace_id(trace_id):
        trace_id = generate_trace_id()
    _current_trace_id.set(trace_id)
    _span_stack.set([])
    logger.debug(f"Created new trace: {trace_id}")
    return trace_id


def get_current_trace_id() -> Optional[str]:
    """Get the current trace ID from context."""
    return _current_trace_id.get()


def get_current_span_id() -> Optional[str]:
    """Get the current span ID from context."""
    return _current_span_id.get()


def get_parent_span_id() -> Optional[str]:
    """Get the parent span ID (second-to-last in stack)."""
    stack = _span_stack.get()
    return stack[-2] if len(stack) >= 2 else None


def create_span(
    operation_name: str,
    trace_id: Optional[str] = None,
    parent_span_id: Optional[str] = None,
    attributes: Optional[Dict[str, Any]] = None
) -> Span:
    """
    Create a new span for an operation.
    
    Args:
        operation_name: Name of the operation (e.g., "agent_chat", "llm_call", "tool_execution")
        trace_id: Trace ID to use (defaults to current trace, creates new if none)
        parent_span_id: Parent span ID (defaults to current span)
        attributes: Initial attributes for the span
    
    Returns:
        Span: The created span (use as context manager)
    
    Example:
        with create_span("llm_call", attributes={"model": "gpt-4"}) as span:
            response = await llm.generate(...)
            span.set_attribute("tokens", response.tokens)
    """
    # Use provided trace_id or get current, or create new
    if trace_id is None:
        trace_id = get_current_trace_id()
        if trace_id is None:
            trace_id = create_trace()
    
    # Use provided parent_span_id or get current
    if parent_span_id is None:
        parent_span_id = get_current_span_id()
    
    span_id = generate_span_id()
    
    span = Span(
        span_id=span_id,
        trace_id=trace_id,
        parent_span_id=parent_span_id,
        operation_name=operation_name,
        start_time=time.time(),
        attributes=attributes or {}
    )
    
    return span


def get_trace_context() -> Dict[str, Any]:
    """
    Get the current trace context for logging.
    
    Returns:
        dict: Trace context with trace_id, span_id, parent_span_id
    """
    return {
        "trace_id": get_current_trace_id(),
        "span_id": get_current_span_id(),
        "parent_span_id": get_parent_span_id(),
    }


def inject_trace_context(context: Dict[str, Any]) -> Dict[str, Any]:
    """
    Inject current trace context into a dictionary.
    Useful for passing trace context to external services.
    
    Args:
        context: Dictionary to inject trace context into
    
    Returns:
        dict: Updated context with trace fields
    """
    trace_context = get_trace_context()
    context.update(trace_context)
    return context


def extract_trace_context(context: Dict[str, Any]) -> None:
    """
    Extract trace context from a dictionary and set as current.
    Useful for receiving trace context from external services.
    
    Args:
        context: Dictionary containing trace_id, span_id, etc.
    """
    if "trace_id" in context:
        _current_trace_id.set(context["trace_id"])
    if "span_id" in context:
        # Set as parent for next span
        stack = _span_stack.get()
        if context["span_id"] not in stack:
            stack.append(context["span_id"])
            _span_stack.set(stack)


# Convenience decorators for common operations
def trace_operation(operation_name: str):
    """
    Decorator to automatically trace a function.
    
    Usage:
        @trace_operation("process_document")
        async def process_document(doc_id: int):
            # Function is automatically wrapped in a span
            pass
    """
    def decorator(func):
        async def async_wrapper(*args, **kwargs):
            with create_span(operation_name) as span:
                try:
                    result = await func(*args, **kwargs)
                    return result
                except Exception as e:
                    span.mark_error(type(e).__name__, str(e))
                    raise
        
        def sync_wrapper(*args, **kwargs):
            with create_span(operation_name) as span:
                try:
                    result = func(*args, **kwargs)
                    return result
                except Exception as e:
                    span.mark_error(type(e).__name__, str(e))
                    raise
        
        # Return appropriate wrapper based on function type
        import inspect
        if inspect.iscoroutinefunction(func):
            return async_wrapper
        else:
            return sync_wrapper
    
    return decorator

