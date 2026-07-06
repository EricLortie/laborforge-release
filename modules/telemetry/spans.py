"""
Custom span context managers for key application operations.
Provides detailed tracing for agent execution, RAG processing, MCP tools, and workflows.
"""

from contextlib import asynccontextmanager, contextmanager
from typing import Optional, Dict, Any
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from . import get_tracer

tracer = get_tracer(__name__)


@asynccontextmanager
async def agent_execution_span(
    conversation_id: int,
    ecosystem_id: int,
    user_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    user_message: Optional[str] = None,
    priority: Optional[str] = None,
    **kwargs
):
    """
    Async context manager for agent execution spans.

    Args:
        conversation_id: Conversation ID
        ecosystem_id: Ecosystem ID
        user_id: User ID (optional)
        agent_id: Agent ID (optional)
        user_message: User message (optional)
        priority: LLM priority (optional)
        **kwargs: Additional attributes
    """
    with tracer.start_as_current_span(
        "agent.execution",
        kind=trace.SpanKind.INTERNAL
    ) as span:
        span.set_attribute("app.conversation_id", conversation_id)
        span.set_attribute("app.ecosystem_id", ecosystem_id)
        if user_id:
            span.set_attribute("app.user_id", user_id)
        if agent_id:
            span.set_attribute("app.agent_id", agent_id)
        if user_message:
            span.set_attribute("app.user_message_length", len(user_message))
        if priority:
            span.set_attribute("app.llm_priority", priority)
        for k, v in kwargs.items():
            span.set_attribute(f"app.agent_execution.{k}", v)

        try:
            yield span
            span.set_status(Status(StatusCode.OK))
        except Exception as e:
            span.set_status(Status(StatusCode.ERROR, str(e)))
            span.record_exception(e)
            raise


@asynccontextmanager
async def rag_processing_span(
    operation_type: str,
    provider: str,
    ecosystem_id: int,
    file_size: Optional[int] = None,
    metadata: Optional[Dict[str, Any]] = None,
    **kwargs
):
    """
    Async context manager for RAG (Retrieval Augmented Generation) processing steps.

    Args:
        operation_type: Type of RAG operation (chunk_embedding_generation, etc.)
        provider: Provider name
        ecosystem_id: Ecosystem ID
        file_size: File size (optional)
        metadata: Additional metadata (optional)
        **kwargs: Additional attributes
    """
    with tracer.start_as_current_span(
        f"rag.{operation_type}",
        kind=trace.SpanKind.INTERNAL
    ) as span:
        span.set_attribute("app.rag.operation_type", operation_type)
        span.set_attribute("app.rag.provider", provider)
        span.set_attribute("app.ecosystem_id", ecosystem_id)
        if file_size:
            span.set_attribute("app.rag.file_size", file_size)
        if metadata:
            for k, v in metadata.items():
                span.set_attribute(f"app.rag.metadata.{k}", v)
        for k, v in kwargs.items():
            span.set_attribute(f"app.rag.{k}", v)

        try:
            yield span
            span.set_status(Status(StatusCode.OK))
        except Exception as e:
            span.set_status(Status(StatusCode.ERROR, str(e)))
            span.record_exception(e)
            raise


@asynccontextmanager
async def mcp_tool_call_span(
    tool_name: str,
    server_id: int,
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    arguments: Optional[Dict[str, Any]] = None,
    **kwargs
):
    """
    Async context manager for MCP tool calls.

    Args:
        tool_name: Tool name
        server_id: MCP server ID
        ecosystem_id: Ecosystem ID (optional)
        agent_id: Agent ID (optional)
        user_id: User ID (optional)
        conversation_id: Conversation ID (optional)
        arguments: Tool arguments (optional)
        **kwargs: Additional attributes
    """
    with tracer.start_as_current_span(
        f"mcp.tool_call.{tool_name}",
        kind=trace.SpanKind.CLIENT
    ) as span:
        span.set_attribute("app.mcp.tool_name", tool_name)
        span.set_attribute("app.mcp.server_id", server_id)
        if ecosystem_id:
            span.set_attribute("app.ecosystem_id", ecosystem_id)
        if agent_id:
            span.set_attribute("app.agent_id", agent_id)
        if user_id:
            span.set_attribute("app.user_id", user_id)
        if conversation_id:
            span.set_attribute("app.conversation_id", conversation_id)
        if arguments:
            span.set_attribute("app.mcp.tool_arguments_keys", list(arguments.keys()))
        for k, v in kwargs.items():
            span.set_attribute(f"app.mcp.{k}", v)

        try:
            yield span
            span.set_status(Status(StatusCode.OK))
        except Exception as e:
            span.set_status(Status(StatusCode.ERROR, str(e)))
            span.record_exception(e)
            raise


@asynccontextmanager
async def workflow_execution_span(
    workflow_id: int,
    workflow_name: str,
    ecosystem_id: int,
    trigger_type: str,
    triggered_by_user_id: Optional[int] = None,
    input_state: Optional[Dict[str, Any]] = None,
    **kwargs
):
    """
    Async context manager for workflow execution spans.

    Args:
        workflow_id: Workflow ID
        workflow_name: Workflow name
        ecosystem_id: Ecosystem ID
        trigger_type: Trigger type
        triggered_by_user_id: User ID who triggered (optional)
        input_state: Input state (optional)
        **kwargs: Additional attributes
    """
    with tracer.start_as_current_span(
        f"workflow.execution.{workflow_name}",
        kind=trace.SpanKind.INTERNAL
    ) as span:
        span.set_attribute("app.workflow_id", workflow_id)
        span.set_attribute("app.workflow_name", workflow_name)
        span.set_attribute("app.ecosystem_id", ecosystem_id)
        span.set_attribute("app.workflow_trigger_type", trigger_type)
        if triggered_by_user_id:
            span.set_attribute("app.user_id", triggered_by_user_id)
        if input_state:
            span.set_attribute("app.workflow_input_state_keys", list(input_state.keys()))
        for k, v in kwargs.items():
            span.set_attribute(f"app.workflow.{k}", v)

        try:
            yield span
            span.set_status(Status(StatusCode.OK))
        except Exception as e:
            span.set_status(Status(StatusCode.ERROR, str(e)))
            span.record_exception(e)
            raise


# Note: database_operation_span was removed as SQLAlchemy auto-instrumentation
# (setup_all_instrumentation in modules/telemetry/instrumentation.py) now handles
# database operation tracing automatically with full SQL query visibility.


@contextmanager
def external_api_call_span(service: str, endpoint: str, method: str = "GET"):
    """
    Context manager for external API calls.

    Args:
        service: Name of the external service (openai, anthropic, etc.)
        endpoint: API endpoint being called
        method: HTTP method
    """
    with tracer.start_as_span(
        f"api.{service}.{method}",
        kind=trace.SpanKind.CLIENT
    ) as span:
        span.set_attribute("api.service", service)
        span.set_attribute("api.endpoint", endpoint)
        span.set_attribute("api.method", method)

        try:
            yield span
            span.set_status(Status(StatusCode.OK))
        except Exception as e:
            span.set_status(Status(StatusCode.ERROR, str(e)))
            span.record_exception(e)
            raise


def _sanitize_tool_parameters(parameters: Dict[str, Any]) -> Dict[str, Any]:
    """
    Sanitize tool parameters for tracing (remove sensitive data).

    Args:
        parameters: Raw tool parameters

    Returns:
        Sanitized parameters safe for tracing
    """
    sanitized = {}

    # Define sensitive parameter names that should be excluded
    sensitive_keys = {
        'api_key', 'password', 'token', 'secret', 'key',
        'authorization', 'auth', 'credentials'
    }

    for key, value in parameters.items():
        # Skip sensitive parameters
        if any(sensitive in key.lower() for sensitive in sensitive_keys):
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, (str, int, float, bool)):
            # Include primitive values (truncate long strings)
            if isinstance(value, str) and len(value) > 100:
                sanitized[key] = value[:100] + "..."
            else:
                sanitized[key] = value
        elif isinstance(value, (list, dict)):
            # Include structure info but not contents
            sanitized[key] = f"{type(value).__name__}[{len(value)}]"
        else:
            # For other types, just include type info
            sanitized[key] = type(value).__name__

    return sanitized


# =============================================================================
# OpenTelemetry GenAI Semantic Conventions
# =============================================================================
# Based on: https://opentelemetry.io/blog/2025/ai-agent-observability/
# These attributes follow the standard GenAI semantic conventions for
# observability of LLM calls, enabling interoperability with OTEL tooling.
# =============================================================================

@contextmanager
def llm_call_span(
    provider: str,
    model: str,
    operation: str = "chat",
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    request_id: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    **kwargs
):
    """
    Context manager for LLM API calls with OpenTelemetry GenAI semantic conventions.

    This follows the OpenTelemetry GenAI semantic conventions for LLM observability:
    https://opentelemetry.io/docs/specs/semconv/gen-ai/

    Args:
        provider: LLM provider name (openai, anthropic, google, etc.)
        model: Model identifier (gpt-4, claude-3-opus, etc.)
        operation: Type of operation (chat, completion, embedding)
        ecosystem_id: LaborForge ecosystem ID
        agent_id: LaborForge agent ID
        conversation_id: Conversation ID
        request_id: Unique request identifier
        temperature: Temperature parameter
        max_tokens: Max tokens parameter
        **kwargs: Additional attributes

    Usage:
        with llm_call_span(
            provider="anthropic",
            model="claude-3-opus",
            ecosystem_id=1,
            agent_id=42
        ) as span:
            response = litellm.completion(...)
            span.record_usage(
                input_tokens=response.usage.prompt_tokens,
                output_tokens=response.usage.completion_tokens
            )
    """
    span_name = f"gen_ai.{operation}"

    with tracer.start_as_current_span(
        span_name,
        kind=trace.SpanKind.CLIENT  # LLM calls are outbound client calls
    ) as span:
        # =================================================================
        # OpenTelemetry GenAI Semantic Conventions (standard attributes)
        # =================================================================
        span.set_attribute("gen_ai.system", provider)
        span.set_attribute("gen_ai.request.model", model)
        span.set_attribute("gen_ai.operation.name", operation)

        if temperature is not None:
            span.set_attribute("gen_ai.request.temperature", temperature)
        if max_tokens is not None:
            span.set_attribute("gen_ai.request.max_tokens", max_tokens)

        # =================================================================
        # LaborForge Platform Attributes (custom namespace)
        # =================================================================
        if ecosystem_id is not None:
            span.set_attribute("laborforge.ecosystem_id", ecosystem_id)
        if agent_id is not None:
            span.set_attribute("laborforge.agent_id", agent_id)
        if conversation_id is not None:
            span.set_attribute("laborforge.conversation_id", conversation_id)
        if request_id:
            span.set_attribute("laborforge.request_id", request_id)

        # Additional kwargs as laborforge attributes
        for k, v in kwargs.items():
            if v is not None:
                span.set_attribute(f"laborforge.{k}", v)

        # Create a helper object for recording usage after the call
        class SpanRecorder:
            def __init__(self, otel_span):
                self._span = otel_span
                self.input_tokens = 0
                self.output_tokens = 0
                self.reasoning_tokens = 0
                self.cached_tokens = 0

            def record_usage(
                self,
                input_tokens: int = 0,
                output_tokens: int = 0,
                reasoning_tokens: int = 0,
                cached_tokens: int = 0,
                cost_usd: Optional[float] = None,
                latency_ms: Optional[float] = None,
            ):
                """Record token usage and cost after LLM call completes."""
                self.input_tokens = input_tokens
                self.output_tokens = output_tokens
                self.reasoning_tokens = reasoning_tokens
                self.cached_tokens = cached_tokens

                # GenAI semantic convention attributes for usage
                self._span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
                self._span.set_attribute("gen_ai.usage.output_tokens", output_tokens)

                total_tokens = input_tokens + output_tokens
                self._span.set_attribute("gen_ai.usage.total_tokens", total_tokens)

                # Extended attributes (LaborForge-specific but useful)
                if reasoning_tokens > 0:
                    self._span.set_attribute("laborforge.reasoning_tokens", reasoning_tokens)
                if cached_tokens > 0:
                    self._span.set_attribute("laborforge.cached_tokens", cached_tokens)
                    # Cache hit rate is useful for optimization
                    if input_tokens > 0:
                        cache_hit_rate = (cached_tokens / input_tokens) * 100
                        self._span.set_attribute("laborforge.cache_hit_rate", cache_hit_rate)

                if cost_usd is not None:
                    self._span.set_attribute("laborforge.cost_usd", cost_usd)

                if latency_ms is not None:
                    self._span.set_attribute("laborforge.latency_ms", latency_ms)

            def record_error(self, error_type: str, error_message: str):
                """Record an error that occurred during the LLM call."""
                self._span.set_attribute("gen_ai.response.error_type", error_type)
                self._span.set_attribute("gen_ai.response.error_message", error_message[:500])
                self._span.set_status(Status(StatusCode.ERROR, error_message[:100]))

            def record_response_model(self, response_model: str):
                """Record the actual model used in the response (may differ from request)."""
                self._span.set_attribute("gen_ai.response.model", response_model)

        recorder = SpanRecorder(span)

        try:
            yield recorder
            span.set_status(Status(StatusCode.OK))
        except Exception as e:
            recorder.record_error(type(e).__name__, str(e))
            span.record_exception(e)
            raise


@asynccontextmanager
async def llm_call_span_async(
    provider: str,
    model: str,
    operation: str = "chat",
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    request_id: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    **kwargs
):
    """
    Async context manager for LLM API calls with OpenTelemetry GenAI semantic conventions.

    Same as llm_call_span but for async contexts.
    """
    # Reuse the sync implementation via contextlib
    with llm_call_span(
        provider=provider,
        model=model,
        operation=operation,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        conversation_id=conversation_id,
        request_id=request_id,
        temperature=temperature,
        max_tokens=max_tokens,
        **kwargs
    ) as recorder:
        yield recorder


@contextmanager
def embedding_call_span(
    provider: str,
    model: str,
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    input_count: int = 1,
    **kwargs
):
    """
    Context manager for embedding API calls with GenAI semantic conventions.

    Args:
        provider: Embedding provider name
        model: Embedding model identifier
        ecosystem_id: LaborForge ecosystem ID
        agent_id: LaborForge agent ID
        conversation_id: Conversation ID
        input_count: Number of inputs being embedded
        **kwargs: Additional attributes
    """
    with tracer.start_as_current_span(
        "gen_ai.embeddings",
        kind=trace.SpanKind.CLIENT
    ) as span:
        span.set_attribute("gen_ai.system", provider)
        span.set_attribute("gen_ai.request.model", model)
        span.set_attribute("gen_ai.operation.name", "embeddings")
        span.set_attribute("gen_ai.request.embedding_inputs", input_count)

        # LaborForge attributes
        if ecosystem_id is not None:
            span.set_attribute("laborforge.ecosystem_id", ecosystem_id)
        if agent_id is not None:
            span.set_attribute("laborforge.agent_id", agent_id)
        if conversation_id is not None:
            span.set_attribute("laborforge.conversation_id", conversation_id)

        for k, v in kwargs.items():
            if v is not None:
                span.set_attribute(f"laborforge.{k}", v)

        class EmbeddingRecorder:
            def __init__(self, otel_span):
                self._span = otel_span

            def record_usage(
                self,
                tokens: int = 0,
                dimensions: Optional[int] = None,
                latency_ms: Optional[float] = None,
                cost_usd: Optional[float] = None,
            ):
                """Record embedding usage after call completes."""
                self._span.set_attribute("gen_ai.usage.input_tokens", tokens)

                if dimensions is not None:
                    self._span.set_attribute("laborforge.embedding_dimensions", dimensions)
                if latency_ms is not None:
                    self._span.set_attribute("laborforge.latency_ms", latency_ms)
                if cost_usd is not None:
                    self._span.set_attribute("laborforge.cost_usd", cost_usd)

            def record_error(self, error_type: str, error_message: str):
                """Record an error that occurred during the embedding call."""
                self._span.set_attribute("gen_ai.response.error_type", error_type)
                self._span.set_attribute("gen_ai.response.error_message", error_message[:500])
                self._span.set_status(Status(StatusCode.ERROR, error_message[:100]))

        recorder = EmbeddingRecorder(span)

        try:
            yield recorder
            span.set_status(Status(StatusCode.OK))
        except Exception as e:
            recorder.record_error(type(e).__name__, str(e))
            span.record_exception(e)
            raise


# =============================================================================
# Convenience functions for getting current span context
# =============================================================================

def get_current_llm_context() -> Dict[str, Any]:
    """
    Get the current LLM call context from the active span.

    Returns dict with ecosystem_id, agent_id, conversation_id if available.
    Useful for propagating context to downstream services.
    """
    context = {}
    current_span = trace.get_current_span()

    if current_span and current_span.is_recording():
        # Try to get LaborForge context from span attributes
        # Note: span.attributes may not be directly accessible in all implementations
        try:
            span_context = current_span.get_span_context()
            context["trace_id"] = format(span_context.trace_id, '032x')
            context["span_id"] = format(span_context.span_id, '016x')
        except Exception:
            pass

    return context

