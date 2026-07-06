# Observability

How LaborForge instruments, traces, and monitors the platform. This document
covers the five telemetry streams, how to query them, and how to add new
instrumentation without creating duplicate data flows.

## Telemetry streams (do not duplicate)

| Stream | What it tracks | Storage | Query path |
|--------|---------------|---------|------------|
| **OTel spans** | Agent turns, LLM calls, MCP tool calls, RAG, workflows, HTTP/DB/Redis | Phoenix (OTLP gRPC) | Phoenix UI http://localhost:17006 |
| **Prometheus** | LLM request counts/latency/tokens, tool calls, circuit breakers, rate limits | In-memory registry | `/metrics/summary`, `/metrics/raw` |
| **LogEntry** | Every log line with trace_id, tokens, cost, tool details, duration | `log_entries` table | `get_log_analysis`, `get_recent_logs` MCP tools |
| **RetrievalMetric** | Per-retrieval: query tokens, candidates, hit/miss, embedding/rerank ms, otel_trace_id | `retrieval_metrics` table | DB queries, Phoenix correlation |
| **ProviderTelemetry** | Provider webhooks: tokens, cost_usd, generation_id, trace_id | `provider_telemetry` table | Cost dashboards, reconciliation |

Before adding new instrumentation, check whether the data already exists in
one of these streams. Adding a sixth stream for the same data creates
confusion and maintenance burden.

## OTel configuration

**Environment variables** (set in `docker-compose.dev.yml` for the API):

| Var | Default | Purpose |
|-----|---------|---------|
| `OTEL_EXPORTER_ENABLED` | `true` (dev) | Enable OTLP export to Phoenix. Set `false` in your local `.env` to keep spans in-process only. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `phoenix:4317` | OTLP gRPC target (on `laborforge_network`) |
| `OTEL_SERVICE_NAME` | `laborforge-api` | Service name in traces |
| `OTEL_SERVICE_VERSION` | `dev` | Service version label in resource attributes |
| `ENVIRONMENT` | `development` | `development` = 100% sampling, `production` = 10% |

**Phoenix UI**: http://localhost:17006 in dev. Persistence lives in the
`phoenix_data` named volume (SQLite under `/tmp/phoenix` inside the container);
wipe with `docker volume rm laborforge-dev_phoenix_data` if it gets noisy.

The exporter is non-blocking — `BatchSpanProcessor` drops spans on backpressure
and a missing Phoenix container does not stall the API.

**Workers and Celery beat** call `setup_telemetry()` via a `worker_process_init`
signal handler in `modules/celery_app.py`, with auto-instrumentation scoped to
SQLAlchemy + HTTPX (no Redis — Celery uses Redis as the broker and instrumenting
it produces pure noise). Their spans land in Phoenix under
`service.name = laborforge-worker` / `laborforge-worker-low` / `laborforge-celery-beat`
so background-work traces can be filtered independently of API traces.

**In-app tracing tab** (`/monitoring?tab=tracing`) points at the Phoenix UI
rather than re-rendering the timeline view. The legacy `/api/tracing/jaeger/*`
proxy that fronted Jaeger has been removed.

## Span types

| Span name | Location | GenAI semconv | Attributes |
|-----------|----------|---------------|------------|
| `agent.execution` | `graph_executor.py` | `app.conversation_id`, `app.ecosystem_id`, `app.agent_id` | Root span per agent turn |
| `gen_ai.chat` | `litellm_unified.py` | `gen_ai.system`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `laborforge.cost_usd`, `laborforge.cache_hit_rate` | Per-LLM call with full token/cost tracking |
| `gen_ai.embeddings` | `spans.py` | `gen_ai.system`, `gen_ai.request.model`, `gen_ai.request.embedding_inputs` | Per-embedding call |
| `mcp.tool_call.*` | `mcp/tool_execution.py` | `app.mcp.tool_name`, `app.mcp.server_id`, `app.ecosystem_id` | Per-MCP tool invocation |
| `rag.*` | `spans.py` | `app.rag.operation_type`, `app.rag.provider` | RAG processing steps |
| `workflow.execution.*` | `spans.py` | `app.workflow_id`, `app.workflow_name` | Workflow execution |
| Auto: HTTP | FastAPI instrumentation | Standard HTTP semconv | All API requests |
| Auto: SQL | SQLAlchemy instrumentation | Standard DB semconv | All database queries |
| Auto: Redis | Redis instrumentation | Standard Redis semconv | All Redis operations |

### Prompt assembly attributes

The `agent.execution` span includes per-section token counts from the
prompt builder as span attributes:

- `laborforge.prompt.{section}_tokens` — tokens per assembly section
- `laborforge.prompt.total_tokens` — total prompt tokens
- `laborforge.prompt.budget_used_pct` — % of token budget consumed
- `laborforge.prompt.truncated_sections` — sections that were truncated
- `laborforge.prompt.failed_sections` — sections that failed to load

## Querying observability data

### Via MCP tools (agents can self-observe)

- `get_genai_metrics(time_range="7d")` — GenAI observability following
  OTel semantic conventions. Returns by_model, by_agent usage with
  `gen_ai.*` attribute names. Available on the diagnostics MCP server.
- `cost_status(time_range="24h")` — cost breakdown, anomaly detection
- `health_comprehensive` — full platform health check
- `get_platform_stats` — platform-wide analytics
- `collect_platform_analytics` — aggregated analytics

### Via HTTP endpoints

- `GET /metrics/summary` — Prometheus metrics (auth required)
- `GET /metrics/genai-observability?time_range=7d` — GenAI semconv metrics
- `GET /metrics/llm-priority-stats` — LLM queue depths and priority stats

### Via Phoenix

- Phoenix UI: http://localhost:17006
- Filter by `service.name` (`laborforge-api`) and `laborforge.ecosystem_id`
  to scope to a tenant; sort by `gen_ai.usage.total_tokens` or
  `laborforge.cost_usd` for cost-attribution drilldowns.
- `agent.execution` spans are the natural top-level grouping per agent turn;
  expand to see `gen_ai.chat`, `mcp.tool_call.*`, `rag.*`, etc.

## Adding new instrumentation

1. **Check first**: does the data already exist in one of the 5 streams?
2. **Use existing span helpers** from `modules/telemetry/spans.py`:
   - `agent_execution_span` for agent turns
   - `llm_call_span` / `llm_call_span_async` for LLM calls
   - `mcp_tool_call_span` for tool calls
   - `embedding_call_span` for embeddings
3. **Add attributes to existing spans** rather than creating new ones:
   ```python
   from opentelemetry import trace
   span = trace.get_current_span()
   if span and span.is_recording():
       span.set_attribute("laborforge.my_metric", value)
   ```
4. **For Prometheus counters**, use `modules/observability/metrics.py`.
5. **For DB persistence**, use `LogEntry` (via the structured logger) or
   an existing metrics table. Do not create new telemetry tables.

---

# Traceability & honesty (June 2026 hardening)

The telemetry streams above are the foundation. This section is the operator
runbook added in the June 2026 hardening sweep: tie a turn together **by id**,
trust the health signals, tell an outage apart from an empty result, and audit
sensitive actions. (Motivation: the streams were strong but **disconnected at
the seams** and **dishonest at the operator surfaces** — false-green health.)

## Correlation spine — one trace_id across durable rows

Middleware (`modules/middleware.py`) mints a `trace_id` per request (contextvar
`modules/log_handlers/tracing.py::get_current_trace_id`, also returned as
`X-Trace-ID`). The sweep stamps it on the **durable rows** a turn produces, so a
turn is reconstructable by id, not by `(conversation_id, timestamp)`:

| Table | Source |
|---|---|
| `messages.trace_id` | `before_insert` listener `_stamp_trace_id_before_insert` (`modules/_models_core.py`) — covers ALL message paths |
| `mcp_tool_call_logs.trace_id` | `_log_tool_call` (internal) + the external gateway (`modules/providers/external_agents/tool_gateway.py`) |
| `unified_cost_records.request_metadata.trace_id` + `.is_autonomous` | cost `call_context` in `graph_executor.py` |
| `log_entries.trace_id` | `DatabaseHandler` from the contextvar |

**Runbook — reconstruct a turn from a `trace_id`:**
```sql
SELECT id, role, model_used, response_time_ms, error_type FROM messages WHERE trace_id = :tid;
SELECT tool_name, success, duration_ms, error_message FROM mcp_tool_call_logs WHERE trace_id = :tid;
SELECT provider, model_name, total_tokens, cost_usd FROM unified_cost_records
  WHERE message_id IN (SELECT id FROM messages WHERE trace_id = :tid)
     OR request_metadata->>'trace_id' = :tid;
SELECT level, logger, message FROM log_entries WHERE trace_id = :tid ORDER BY timestamp;
```
**Caveat:** autonomous (Celery) turns have no HTTP request, so their rows get
`trace_id = NULL` until cross-service propagation lands (see Roadmap).

## Honest health — never fake green
- **`GET /api/health/deep`** (`modules/api/health_deep.py`) — active, fail-closed:
  exercises postgres + redis (critical) + chromadb (best-effort), AND-rollup,
  **HTTP 503** when a critical dep is down. Use it for uptime checks.
- `calculate_system_health_status` / `/api/admin/platform-health` return
  `status:'unknown'` with null metrics when they have no real signal (they no
  longer fabricate an uptime % from activity volume).
- `/api/llm-health` returns `unknown` (not `healthy`) when its tables are absent.
- Rule: a crashed probe or missing data source is `unknown`, never `healthy`.

## Degraded signals — outage ≠ "no results"
`degraded` / `degradation_reason` (pattern from `RetrievalResult.degraded`)
distinguishes a dependency outage from a genuine no-match: surfaced by
`rag_search_content` (via `VectorSearchService.SearchResponse.degraded`) and by
`rag_search_tiered`/`rag_search_private` (via `AggregatedSearchResults.degraded`);
`bm25_search_service` records `_last_search_error`. Intentionally-unconfigured
embeddings are NOT flagged (no crying wolf).

## Audit trail — append-only
`SecurityAudit` (`modules/security/audit_service.py`) → `log_entries`
(`logger='security_audit'`). Wired into **credential reads**
(`DATA_CREDENTIAL_ACCESS` on `/api/internal/credentials/secret`, with the calling
service in `sub`; never the value) and **autonomy pause/resume**
(`CONFIG_SYSTEM/ECOSYSTEM_CHANGE`). `log_entries` is append-only against
`laborforge_app` — no UPDATE (`aud1tappnd`), no DELETE (`aud1tdelete1`); pruning
runs as `laborforge_admin`.

## Retention
- **DB**: `prune_log_entries` (`modules/tasks/log_retention_tasks.py`) — daily,
  90-day window, admin role.
- **Prod container logs**: the prod compose `json-file` driver has no rotation.
  Fix prod-wide via the Docker daemon (gated ops step), not 60 compose edits:
  ```json
  // /etc/docker/daemon.json  ->  systemctl restart docker
  { "log-driver": "json-file", "log-opts": { "max-size": "20m", "max-file": "5" } }
  ```

## Deploy invariant
**Merging a migration ≠ applying it.** A restart that skips `alembic upgrade head`
leaves models declaring columns the DB lacks (breaks inserts). Every env must run
`alembic upgrade head` after pulling. (Prod's deploy does; a dev restart didn't.)

## Roadmap (remaining)
| Item | How |
|---|---|
| Cross-service trace propagation | forward `X-Trace-ID` into MCP + Celery; mint a trace at autonomous-turn entry |
| Prod trace backend | add a `phoenix` service to `docker/docker-compose.yml` + `OTEL_EXPORTER_ENABLED=true` / `OTEL_EXPORTER_OTLP_ENDPOINT=phoenix:4317` on api/workers (dev already does this; prod currently drops spans) |
| Happy-path turn-summary row | persist turn-end status/duration/tokens/cost (partly covered by `agent_events`) |
| SSE abandonment capture | terminal status on client disconnect in `modules/api/chat.py` |
| Voice TTS/STT cost | `record_usage(MODALITY_TTS/STT, …)` at `modules/voice/*` call sites |
| UI surfacing | per-agent activity tab + unified "last hour, did it work" feed + memory classifier/backfill |
| `lf trace <id>` | CLI that runs the §runbook join |
| Prod container log rotation | `daemon.json` above |
