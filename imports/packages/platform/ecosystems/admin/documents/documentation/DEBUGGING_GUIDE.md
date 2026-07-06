# Debugging Guide

## Systematic Approach to Platform Debugging

**Version**: 1.0.0
**Last Updated**: March 2026

---

## Overview

This guide provides a systematic methodology for debugging issues in the LaborForge platform. It covers the diagnostic process, common failure patterns, and tools for investigation.

**Key Principle**: Start broad (health checks), narrow down (logs, traces), then investigate deep (database, code paths).

---

## The Debugging Workflow

```
1. OBSERVE → What's the symptom?
2. ISOLATE → Which component is affected?
3. INVESTIGATE → What do logs/traces show?
4. HYPOTHESIZE → What could cause this?
5. TEST → Verify hypothesis with targeted queries
6. FIX → Apply correction
7. VERIFY → Confirm resolution
```

---

## Phase 1: Initial Assessment

### Quick Health Check

```bash
# Platform health endpoint
curl http://localhost:8000/health | jq .

# All container status
docker ps --filter "name=laborforge" --format "table {{.Names}}\t{{.Status}}"

# Check for containers in restart loop
docker ps -a --filter "name=laborforge" | grep -E "Restarting|Exited"
```

### Identify the Layer

| Symptom | Likely Layer |
|---------|--------------|
| Can't reach UI | Frontend, nginx, network |
| API returns 500 | Backend, database |
| Agent doesn't respond | LLM provider, MCP, graph executor |
| Tools not working | MCP server, permissions |
| Slow responses | Provider latency, database, queue |
| Missing data | Database, seeding, migration |

---

## Phase 2: Log Investigation

### API Logs (Most Common)

```bash
# Recent errors
docker logs laborforge-dev-api-1 --since 10m 2>&1 | grep -iE "error|exception|traceback"

# Structured search
docker logs laborforge-dev-api-1 --since 10m 2>&1 | grep -E '"level":"error"'

# Full context around an error
docker logs laborforge-dev-api-1 --since 30m 2>&1 | grep -A5 -B5 "specific_error_message"
```

### Worker Logs

```bash
# Celery worker (high/default priority)
docker logs laborforge-dev-worker-1 --since 10m 2>&1 | grep -iE "error|failed"

# Low priority worker (RAG, analytics)
docker logs laborforge-dev-worker-low-1 --since 10m 2>&1 | grep -iE "error|failed"

# Celery beat (scheduler)
docker logs laborforge-dev-celery-beat-1 --since 1h 2>&1 | grep -iE "error|scheduled"
```

### MCP Server Logs

```bash
# List MCP containers
docker ps --filter "name=mcp-" --format "{{.Names}}"

# Check specific MCP server
docker logs laborforge-dev-mcp-content-1 --since 10m

# All MCP errors
for c in $(docker ps --filter "name=mcp-" -q); do
  echo "=== $(docker inspect --format '{{.Name}}' $c) ==="
  docker logs $c --since 10m 2>&1 | grep -iE "error|exception" | head -5
done
```

---

## Phase 3: Database Queries

### Check Degradation States

```sql
-- Entities currently degraded or disabled
SELECT scope, entity_id, status, reason, updated_at
FROM degradation_states
WHERE status != 'healthy'
ORDER BY updated_at DESC;

-- Recent degradation events
SELECT event_type, scope, entity_id, reason, created_at
FROM degradation_events
WHERE created_at > NOW() - INTERVAL '1 hour'
ORDER BY created_at DESC;
```

### Check Recent Errors

```sql
-- Error log entries
SELECT category, message, metadata, created_at
FROM log_entries
WHERE level = 'error'
  AND created_at > NOW() - INTERVAL '1 hour'
ORDER BY created_at DESC
LIMIT 20;

-- Error patterns
SELECT category, COUNT(*) as count
FROM log_entries
WHERE level = 'error'
  AND created_at > NOW() - INTERVAL '1 hour'
GROUP BY category
ORDER BY count DESC;
```

### Check Agent State

```sql
-- Agent status
SELECT id, slug, name, enabled, provider, model,
       settings->'disabled_by' as disabled_by
FROM agents
WHERE ecosystem_id = [ECOSYSTEM_ID];

-- Agent with degradation
SELECT a.slug, a.enabled, ds.status, ds.reason
FROM agents a
LEFT JOIN degradation_states ds ON ds.entity_id = a.id AND ds.scope = 'agent'
WHERE a.ecosystem_id = [ECOSYSTEM_ID];
```

### Check Conversation State

```sql
-- Recent conversation errors
SELECT c.id, c.status, c.error_message, c.updated_at,
       a.slug as agent_slug
FROM conversations c
JOIN agents a ON c.agent_id = a.id
WHERE c.status = 'error'
  AND c.updated_at > NOW() - INTERVAL '1 hour'
ORDER BY c.updated_at DESC;
```

---

## Phase 4: Component-Specific Debugging

### LLM/Provider Issues

**Symptoms**: Agent doesn't respond, returns errors, or gives incomplete answers

```bash
# Check provider health in Python
docker exec laborforge-dev-api-1 python -c "
from modules.services.provider_health_service import ProviderHealthService
service = ProviderHealthService()
for p in ['openai', 'anthropic', 'openrouter']:
    state = service.get_circuit_state(p)
    print(f'{p}: {state}')
"
```

```sql
-- Recent provider calls
SELECT provider, model, success, latency_ms, error_message, created_at
FROM provider_call_logs
WHERE created_at > NOW() - INTERVAL '30 minutes'
ORDER BY created_at DESC
LIMIT 20;

-- Provider error rate
SELECT provider,
       COUNT(*) FILTER (WHERE success) as success_count,
       COUNT(*) FILTER (WHERE NOT success) as error_count,
       ROUND(100.0 * COUNT(*) FILTER (WHERE success) / COUNT(*), 1) as success_rate
FROM provider_call_logs
WHERE created_at > NOW() - INTERVAL '1 hour'
GROUP BY provider;
```

### MCP/Tool Issues

**Symptoms**: Tools not found, tool calls fail, "connection refused"

```bash
# Test MCP server health
curl http://localhost:8081/health  # admin MCP
curl http://localhost:8082/health  # content MCP
# ... check ports in docker-compose

# Check tool registry
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import MCPServerInstance
db = SessionLocal()
for s in db.query(MCPServerInstance).filter(MCPServerInstance.enabled == True).all():
    print(f'{s.server_name}: {s.registry_id}')
db.close()
"
```

```sql
-- MCP server states
SELECT server_name, registry_id, enabled, last_health_check, health_status
FROM mcp_server_instances
ORDER BY server_name;

-- Recent tool call errors
SELECT tool_name, error_message, created_at
FROM tool_call_logs
WHERE success = false
  AND created_at > NOW() - INTERVAL '1 hour'
ORDER BY created_at DESC
LIMIT 20;
```

#### External Agent Tool Readiness Checks

When validating launch readiness for active agents, run these checks in order:

1. **Availability determinism**
   - Query `/api/external/tools/available` multiple times with the same token.
   - Verify stable tool names and no unexpected duplicate-name drift between calls.

2. **Permission correctness**
   - Execute one explicitly allowed tool and one denied tool.
   - Allowed should succeed; denied should fail for authorization reasons (not internal errors).

3. **Execution path health**
   - Execute at least one low-risk diagnostic tool from each critical server class (for example admin/workflow/memory).
   - Verify successful response shape and bounded latency.

4. **Staleness recovery behavior**
   - If a known tool returns "not found," run MCP sync/discovery and retry once.
   - Persistent failures indicate deeper registry/cache drift and should be escalated with logs and timestamps.

5. **Scheduler and heartbeat linkage**
   - Confirm Celery Beat and workers are healthy while running tool tests.
   - If tool calls pass but autonomous behavior fails, inspect check-in/autonomy task sync and due-task dispatch.

For architecture and causality model, see `AGENT_HEARTBEAT_AND_ACTION_AWARENESS.md`.

### Database/Connection Issues

**Symptoms**: Timeouts, "too many connections", "relation does not exist"

```bash
# Check PostgreSQL connections
docker exec laborforge-dev-postgres-1 psql -U postgres -d laborforge -c "
SELECT state, count(*)
FROM pg_stat_activity
WHERE datname = 'laborforge'
GROUP BY state;"

# Check for locks
docker exec laborforge-dev-postgres-1 psql -U postgres -d laborforge -c "
SELECT pid, query, state, wait_event_type, wait_event
FROM pg_stat_activity
WHERE datname = 'laborforge'
  AND state != 'idle'
  AND query NOT LIKE '%pg_stat_activity%';"

# Check migration status
docker exec laborforge-dev-api-1 alembic current
docker exec laborforge-dev-api-1 alembic heads
```

### Celery/Task Issues

**Symptoms**: Tasks stuck, not executing, memory issues

```bash
# Worker status
docker exec laborforge-dev-api-1 celery -A modules.celery_app status

# Inspect active tasks
docker exec laborforge-dev-api-1 celery -A modules.celery_app inspect active

# Queue lengths
docker exec laborforge-dev-redis-1 redis-cli LLEN celery
docker exec laborforge-dev-redis-1 redis-cli LLEN high_priority
docker exec laborforge-dev-redis-1 redis-cli LLEN low_priority
```

```sql
-- Scheduled tasks not running
SELECT id, task_type, next_run, last_run, enabled
FROM scheduled_tasks
WHERE enabled = true
  AND next_run < NOW() - INTERVAL '10 minutes'
ORDER BY next_run;
```

### Redis Issues

**Symptoms**: Caching not working, sessions lost, rate limiting broken

```bash
# Redis connectivity
docker exec laborforge-dev-redis-1 redis-cli ping

# Memory usage
docker exec laborforge-dev-redis-1 redis-cli info memory | grep used_memory_human

# Keys by prefix (careful in production)
docker exec laborforge-dev-redis-1 redis-cli --scan --pattern "rate_limit:*" | head -20
```

### ChromaDB/Vector Issues

**Symptoms**: RAG search returns nothing, embedding failures

```bash
# ChromaDB health
curl http://localhost:8001/api/v2/heartbeat

# Collection count
curl http://localhost:8001/api/v2/collections | jq '. | length'
```

```sql
-- Documents not vectorized
SELECT id, filename, rag_status, created_at
FROM content_files
WHERE rag_status != 'completed'
  AND created_at > NOW() - INTERVAL '1 day'
ORDER BY created_at DESC;
```

---

## Phase 5: Execution Tracing

### Trace a Conversation

```sql
-- Get conversation details
SELECT c.id, c.status, c.error_message, a.slug, c.created_at
FROM conversations c
JOIN agents a ON c.agent_id = a.id
WHERE c.id = [CONVERSATION_ID];

-- Get messages in conversation
SELECT id, role, content, tool_calls, provider_used, model_used, tokens_used, created_at
FROM messages
WHERE conversation_id = [CONVERSATION_ID]
ORDER BY created_at;

-- Get tool calls for conversation
SELECT tool_name, arguments, result, success, latency_ms, created_at
FROM tool_call_logs
WHERE conversation_id = [CONVERSATION_ID]
ORDER BY created_at;
```

### Trace a Workflow Execution

```sql
-- Get workflow execution
SELECT id, workflow_id, status, started_at, completed_at, error_message
FROM workflow_executions
WHERE id = [EXECUTION_ID];

-- Get node executions
SELECT node_id, node_type, status, started_at, completed_at, output_state, error
FROM workflow_node_executions
WHERE execution_id = [EXECUTION_ID]
ORDER BY started_at;
```

---

## Common Failure Patterns

### Pattern: Agent Disabled After Provider Error

**Symptom**: Agent returns 403, `enabled=false`

**Investigation**:
```sql
SELECT a.slug, ds.status, ds.reason, de.event_type, de.created_at
FROM agents a
JOIN degradation_states ds ON ds.entity_id = a.id AND ds.scope = 'agent'
LEFT JOIN degradation_events de ON de.entity_id = a.id AND de.scope = 'agent'
WHERE a.id = [AGENT_ID]
ORDER BY de.created_at DESC
LIMIT 5;
```

**Fix**:
1. Resolve root cause (fix API key, correct model name)
2. Clear degradation: `DELETE FROM degradation_states WHERE entity_id = [AGENT_ID] AND scope = 'agent';`
3. Re-enable: `UPDATE agents SET enabled = true WHERE id = [AGENT_ID];`

---

### Pattern: MCP Server Unreachable

**Symptom**: Tool calls fail with connection errors

**Investigation**:
```bash
# Check container running
docker ps --filter "name=mcp-content"

# Check logs
docker logs laborforge-dev-mcp-content-1 --tail 50

# Test connectivity from API
docker exec laborforge-dev-api-1 curl http://mcp-content:8080/health
```

**Fix**:
```bash
# Restart container
docker restart laborforge-dev-mcp-content-1

# Or rebuild if code changed
docker compose -f docker/docker-compose.dev.yml build mcp-content
docker compose -f docker/docker-compose.dev.yml up -d mcp-content
```

---

### Pattern: Task Queue Backup

**Symptom**: Tasks pending indefinitely, slow processing

**Investigation**:
```bash
# Queue lengths
docker exec laborforge-dev-redis-1 redis-cli LLEN celery
docker exec laborforge-dev-redis-1 redis-cli LLEN low_priority

# Worker status
docker exec laborforge-dev-api-1 celery -A modules.celery_app inspect active
```

**Fix**:
```bash
# Scale workers temporarily
docker compose -f docker/docker-compose.dev.yml up -d --scale worker=3

# Or purge stuck tasks (careful!)
docker exec laborforge-dev-api-1 celery -A modules.celery_app purge
```

---

### Pattern: Database Connection Exhaustion

**Symptom**: Timeouts, "too many connections"

**Investigation**:
```bash
docker exec laborforge-dev-postgres-1 psql -U postgres -d laborforge -c "
SELECT count(*) FROM pg_stat_activity WHERE datname = 'laborforge';"
```

**Fix**:
1. Restart API (releases connections): `docker restart laborforge-dev-api-1`
2. Increase pool size in config
3. Check for connection leaks in recent code changes

---

### Pattern: Model Not Found

**Symptom**: "Model 'X' not found for provider 'Y'"

**Investigation**:
```sql
SELECT provider, model_name, is_available
FROM provider_models
WHERE provider = 'openrouter'
  AND model_name LIKE '%your-model%';
```

**Fix**:
1. Sync models: Use `sync_models_from_provider` MCP tool
2. Check correct format (e.g., `google/gemini-2.5-flash-lite` for OpenRouter)
3. Update agent: `UPDATE agents SET model = 'correct/model-name' WHERE id = [ID];`

---

## Diagnostic Commands Reference

### Container Management

```bash
# All container logs, last hour
docker logs laborforge-dev-api-1 --since 1h

# Follow logs in real-time
docker logs -f laborforge-dev-api-1

# Container resource usage
docker stats --filter "name=laborforge" --no-stream

# Restart all services
docker compose -f docker/docker-compose.dev.yml restart
```

### Database Quick Queries

```bash
# Run SQL directly
docker exec laborforge-dev-postgres-1 psql -U postgres -d laborforge -c "YOUR SQL HERE"

# Interactive psql
docker exec -it laborforge-dev-postgres-1 psql -U postgres -d laborforge
```

### Python REPL Access

```bash
# Interactive Python with database access
docker exec -it laborforge-dev-api-1 python
>>> from modules.database import SessionLocal
>>> from modules.models import *
>>> db = SessionLocal()
>>> # Query...
>>> db.close()
```

---

## Recovery Procedures

### Full Platform Recovery

```bash
# 1. Stop all
docker compose -f docker/docker-compose.dev.yml down

# 2. Clean volumes (optional, loses data)
docker compose -f docker/docker-compose.dev.yml down -v

# 3. Start fresh
docker compose -f docker/docker-compose.dev.yml up -d

# 4. Wait for healthy
./cli/laborforge health --wait

# 5. Reseed if needed
docker exec laborforge-dev-api-1 python -m modules.seed_complete_database
```

### Partial Recovery

```bash
# Just restart failing service
docker restart laborforge-dev-api-1

# Rebuild and restart
docker compose -f docker/docker-compose.dev.yml build api
docker compose -f docker/docker-compose.dev.yml up -d api

# Force recreate (new container)
docker compose -f docker/docker-compose.dev.yml up -d --force-recreate api
```

---

## See Also

- `TROUBLESHOOTING_GUIDE.md` - Common error messages and solutions
- `ERROR_PATTERNS.md` - Error classification and handling
- `DEGRADATION_AND_RECOVERY.md` - Automatic failure detection
- `CELERY_TASK_SYSTEM.md` - Background task system
- `MCP_SERVER_INTEGRATION.md` - MCP architecture
