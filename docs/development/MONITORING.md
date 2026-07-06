# Monitoring Guide

This document covers the monitoring and observability tools used in the LaborForge platform.

## Overview

LaborForge uses a comprehensive monitoring stack:

- **Application Metrics**: Prometheus for system and business metrics
- **Distributed Tracing**: OpenTelemetry (exports to a collector only when `OTEL_EXPORTER_ENABLED=true`)
- **Error Tracking**: Built-in DB-backed funnel (`log_entries` + `/monitoring`); Sentry is an *optional*, DSN-gated add-on
- **Log Aggregation**: Structured logging with context
- **Health Checks**: Automated service health monitoring

## OpenTelemetry Distributed Tracing

OpenTelemetry provides end-to-end visibility into requests across all services.

### Architecture

```
FastAPI App → OpenTelemetry SDK → Jaeger Collector → Jaeger UI
                                      ↓
                                 In-Memory Storage (Dev)
```

### Setup

1. **Dependencies**: Installed via `docker/requirements.txt`:
   - `opentelemetry-distro>=0.45b0`
   - `opentelemetry-instrumentation-fastapi>=0.45b0`
   - `opentelemetry-exporter-jaeger>=1.21.0`
   - `opentelemetry-sdk>=1.21.0`

2. **Configuration**: `modules/telemetry/__init__.py`:
   - SDK initialization
   - Jaeger exporter configuration
   - Sampling configuration

3. **Instrumentation**: `modules/telemetry/instrumentation.py`:
   - Auto-instrumentation for FastAPI, SQLAlchemy, HTTPX, Redis, Celery
   - Custom hooks for request/response metadata

### Custom Spans

Key operations are manually instrumented with spans:

#### Agent Execution

```python
from modules.telemetry.spans import agent_execution_span

async with agent_execution_span(
    agent_id=str(agent.id),
    ecosystem_id=str(ecosystem_id),
    conversation_id=str(conversation_id),
    operation="execute_turn"
):
    # Agent execution logic
    pass
```

#### RAG Processing

```python
from modules.telemetry.spans import rag_processing_span

async with rag_processing_span(
    operation="chunk_embedding_generation",
    document_count=len(chunks)
):
    # RAG processing logic
    pass
```

#### MCP Tool Calls

```python
from modules.telemetry.spans import mcp_tool_call_span

async with mcp_tool_call_span(
    tool_name=tool_name,
    server_name=server_name,
    ecosystem_id=str(ecosystem_id),
    parameters=sanitized_params
):
    # MCP tool execution
    pass
```

#### Workflow Execution

```python
from modules.telemetry.spans import workflow_execution_span

async with workflow_execution_span(
    workflow_id=str(workflow.id),
    workflow_type=workflow_type,
    ecosystem_id=str(ecosystem_id),
    initiator_agent_id=agent_id
):
    # Workflow execution logic
    pass
```

### Jaeger UI

Access the Jaeger tracing UI at `http://localhost:16686`

#### Key Features

- **Service Dependencies**: Visual map of service interactions
- **Trace Timeline**: Chronological view of span execution
- **Span Details**: Attributes, logs, and timing information
- **Search & Filter**: Find traces by service, operation, tags

#### Common Queries

```sql
-- Find slow agent executions
service = "laborforge-api" AND operation = "agent.execute_turn" AND duration > 5000ms

-- Find failed MCP tool calls
service = "laborforge-api" AND operation = "mcp.tool.*" AND error = true

-- Find workflow executions by type
service = "laborforge-api" AND operation = "workflow.conversation-analysis"
```

### Tracing Best Practices

1. **Semantic Naming**: Use descriptive operation names
2. **Rich Attributes**: Include relevant business context
3. **Error Recording**: Always record exceptions in spans
4. **Sampling Strategy**: Use appropriate sampling for production
5. **Performance Impact**: Minimize span overhead

### Docker Integration

Jaeger runs as a service in `docker/docker-compose.dev.yml`:

```yaml
jaeger:
  image: jaegertracing/all-in-one:1.52
  ports:
    - "127.0.0.1:16686:16686"  # UI
    - "127.0.0.1:4317:4317"    # OTLP gRPC
  environment:
    - COLLECTOR_OTLP_ENABLED=true
```

### Span Attributes

Common attributes attached to spans:

| Attribute | Description | Example |
|-----------|-------------|---------|
| `service.name` | Service identifier | `laborforge-api` |
| `ecosystem.id` | Ecosystem context | `123e4567` |
| `agent.id` | Agent identifier | `agent-456` |
| `conversation.id` | Conversation context | `conv-789` |
| `user.id` | User identifier | `user-123` |
| `operation.type` | Operation category | `execute_turn` |
| `http.method` | HTTP method | `POST` |
| `http.status_code` | Response status | `200` |

## Prometheus Metrics

Application metrics are exposed via the `/metrics` endpoint.

### Key Metrics

#### HTTP Metrics
```
http_requests_total{method="POST", endpoint="/api/chat", status="200"} 1250
http_request_duration_seconds{method="POST", endpoint="/api/chat", quantile="0.95"} 2.5
```

#### Database Metrics
```
db_connections_active{db="app_db"} 8
db_query_duration_seconds{operation="select", table="conversations"} 0.023
```

#### Agent Metrics
```
agent_executions_total{agent_id="123", ecosystem_id="456"} 89
agent_execution_duration_seconds{agent_id="123", quantile="0.95"} 3.2
```

#### MCP Metrics
```
mcp_tool_calls_total{tool_name="web_search", server="search-server"} 156
mcp_tool_call_duration_seconds{tool_name="web_search", quantile="0.95"} 1.8
```

### Custom Metrics

Create custom metrics using OpenTelemetry:

```python
from modules.telemetry import get_meter

meter = get_meter(__name__)
request_counter = meter.create_counter(
    "http_requests_total",
    description="Total HTTP requests",
    unit="1"
)

# Record metric
request_counter.add(1, {
    "method": "POST",
    "endpoint": "/api/chat",
    "status": "200"
})
```

## Error Monitoring

### Built-in error funnel (always on, no external service)

Error capture is wired at process startup and requires **no** external account:

- Every `WARNING`/`ERROR`+ log record is written to the Postgres **`log_entries`**
  table by a `DatabaseHandler` attached to the root logger
  (`runtime/api.py` startup → `modules/log_handlers/`), with the full traceback
  stored in `DetailedLogContext`. Query it via **`GET /api/logging`**.
- `ERROR`/`CRITICAL` records are mirrored in real time to the **`/monitoring`**
  page by `EventBusErrorHandler`.
- **Unhandled 500s** are caught by a catch-all `@app.exception_handler(Exception)`
  in `runtime/api.py` that logs method/path + best-effort user/ecosystem, so
  every crash lands in the funnel above with request context.
- **Celery task failures** are captured via the `task_failure` signal
  (`modules/celery_app.py`) into the same funnel.
- The **`DegradationState`/`DegradationEvent`** tables track higher-level health
  state (healthy → degraded → disabled) that the Guard agent reads on demand —
  this is a *health state machine*, not a raw exception sink.

### Optional: Sentry / GlitchTip (DSN-gated)

`sentry-sdk` ships with the image but stays **completely inert** until
`SENTRY_DSN` is set. When configured (see `docker/env.template`), both the API
and Celery workers report unhandled exceptions to your aggregator via
`modules/observability/sentry_init.py`:

```bash
# Enable by pointing at self-hosted Sentry/GlitchTip or Sentry SaaS:
SENTRY_DSN=https://<key>@<host>/<project>
# Optional: SENTRY_TRACES_SAMPLE_RATE, SENTRY_PROFILES_SAMPLE_RATE, SENTRY_LOG_EVENT_LEVEL
```

With no DSN, nothing is sent off-box — the built-in funnel above is the complete
answer for a local / self-hosted deployment.

### Error Context

Captured errors include rich context:

- **User Information**: User ID, ecosystem (best-effort from request state)
- **Request Details**: HTTP method and path
- **Stack Traces**: Full Python traceback (in `log_entries` / Sentry)
- **Custom Tags**: process `component` tag (`api` / `celery`) on Sentry events

## Health Checks

Automated health monitoring for all services.

### Endpoints

- **API Health**: `GET /health` - Basic service availability
- **Detailed Health**: `GET /api/health/detailed` - Comprehensive checks
- **Dependencies**: Database, Redis, MCP servers, external APIs

### Docker Health Checks

```yaml
healthcheck:
  test: ["CMD", "python", "-c", "import httpx; httpx.get('http://localhost:8000/health')"]
  interval: 30s
  timeout: 10s
  retries: 3
```

## Log Aggregation

### Structured Logging

All logs follow a structured format:

```json
{
  "timestamp": "2024-01-01T10:00:00Z",
  "level": "INFO",
  "logger": "api",
  "message": "Agent execution completed",
  "agent_id": "123",
  "conversation_id": "456",
  "duration_ms": 1250,
  "tokens_used": 150
}
```

### Log Levels

- **DEBUG**: Detailed debugging information
- **INFO**: General operational messages
- **WARNING**: Warning conditions
- **ERROR**: Error conditions
- **CRITICAL**: Critical system failures

### Context Propagation

Logs include distributed tracing context:

```python
import logging
import structlog

logger = structlog.get_logger("api")

# Automatically includes trace_id and span_id
logger.info("Agent execution started", agent_id=agent_id)
```

## Alerting

### Prometheus Alerts

Common alerting rules:

```yaml
# High error rate
ALERT HighErrorRate
  IF rate(http_requests_total{status=~"5.."}[5m]) / rate(http_requests_total[5m]) > 0.05
  FOR 5m
  LABELS { severity = "critical" }

# Slow responses
ALERT SlowResponses
  IF histogram_quantile(0.95, rate(http_request_duration_seconds_bucket[5m])) > 5
  FOR 5m
  LABELS { severity = "warning" }
```

### Jaeger Alerts

Monitor for tracing issues:

- Missing traces for critical operations
- High span error rates
- Unusual latency patterns

## Performance Monitoring

### Key Performance Indicators

1. **Response Time**: P95 response time < 2 seconds
2. **Error Rate**: < 1% error rate
3. **Throughput**: Handle expected load
4. **Resource Usage**: CPU < 80%, Memory < 85%

### Profiling

Use Jaeger traces for performance analysis:

1. Identify slow operations
2. Find bottlenecks in call chains
3. Optimize critical paths
4. Monitor performance regressions

## Debugging with Traces

### Trace Analysis Workflow

1. **Identify Issue**: Find relevant traces by tags/filters
2. **Follow Call Chain**: Understand service interactions
3. **Check Span Details**: Review attributes and logs
4. **Find Root Cause**: Locate error source or bottleneck
5. **Verify Fix**: Confirm improvement in traces

### Common Debug Scenarios

#### Slow Agent Response
1. Check agent execution span duration
2. Review MCP tool call spans
3. Examine database query spans
4. Identify bottleneck operation

#### Failed Tool Call
1. Find MCP tool span with error
2. Check error details and logs
3. Review tool parameters
4. Verify MCP server health

#### Database Issues
1. Check database span durations
2. Review SQL query attributes
3. Identify slow queries
4. Verify connection pool usage

## Production Considerations

### Sampling Strategy

```python
# Production: 10% sampling
from opentelemetry.sdk.trace.sampling import TraceIdRatioBasedSampler
sampler = TraceIdRatioBasedSampler(0.1)

# Development: 100% sampling
from opentelemetry.sdk.trace.sampling import AlwaysOnSampler
sampler = AlwaysOnSampler()
```

### Resource Limits

- **Memory**: Monitor OpenTelemetry memory usage
- **Network**: Account for trace export overhead
- **Storage**: Configure Jaeger storage limits

### Security

- **Sensitive Data**: Sanitize span attributes
- **Access Control**: Restrict Jaeger UI access
- **Data Retention**: Configure appropriate retention policies

## Integration with Existing Tools

### Relationship to Prometheus

- **Complementary**: Traces show request flow, metrics show aggregates
- **Correlation**: Use trace IDs to link metrics and traces
- **Unified View**: Grafana can combine both data sources

### Relationship to Sentry

- **Error Context**: Traces provide context for Sentry errors
- **Root Cause**: Use traces to understand error conditions
- **Performance**: Correlate errors with performance data

### Relationship to Logging

- **Structured Context**: Logs include trace context
- **Search Integration**: Correlate logs with traces
- **Debugging**: Use trace IDs to find related logs

