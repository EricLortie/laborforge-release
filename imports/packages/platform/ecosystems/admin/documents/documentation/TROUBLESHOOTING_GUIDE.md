# Troubleshooting Guide

## Error Messages, Diagnosis, and Solutions

**Version**: 2.0.0
**Audience:** Admin Agent + operators  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Quick Reference: Common Errors

| Error | Likely Cause | Quick Fix |
|-------|--------------|-----------|
| `Ecosystem context required` | Missing X-Ecosystem-ID header | Add header to request |
| `Not a member of this ecosystem` | User lacks membership | Create membership or use superuser |
| `Provider X is not supported` | Provider not registered | Check provider_configs |
| `Credentials for provider expired` | API key needs rotation | Update in admin UI |
| `Account locked` | Too many failed logins | Wait or admin unlock |
| `Circuit breaker open` | Provider repeatedly failing | Wait for recovery or manual reset |

---

## Agent Errors

### "Agent is disabled"

**Error**: Agent returns 403 or empty responses

**Cause**: Agent was disabled by degradation monitoring due to high error rate

**Diagnosis**:
```sql
SELECT a.slug, a.enabled, a.settings->'disabled_by' as disabled_by,
       ds.status, ds.reason
FROM agents a
LEFT JOIN degradation_states ds ON ds.entity_id = a.id AND ds.scope = 'agent'
WHERE a.id = [AGENT_ID];
```

**Solution**:
1. Check degradation reason (usually provider auth or model error)
2. Fix root cause (update API key, fix model ID)
3. Clear degradation state: `DELETE FROM degradation_states WHERE entity_id = [AGENT_ID] AND scope = 'agent';`
4. Re-enable agent: `UPDATE agents SET enabled = true WHERE id = [AGENT_ID];`

---

### "Model not found"

**Error**: `Model 'X' not found for provider 'Y'`

**Cause**: Model ID doesn't exist or is formatted incorrectly

**Diagnosis**:
```sql
SELECT provider, model_name, is_available
FROM provider_models
WHERE provider = 'openrouter'
  AND model_name LIKE '%gemini%';
```

**Solution**:
1. Check correct model format (e.g., `google/gemini-2.5-flash-lite` for OpenRouter)
2. Sync models from provider: Use `sync_models_from_provider` MCP tool
3. Update agent model: `PUT /api/agents/{id}` with correct model

---

### "Token limit exceeded"

**Error**: Response truncated or context window error

**Cause**: Conversation + system prompt exceeds model's context window

**Diagnosis**:
```sql
SELECT SUM(tokens_used) as total_tokens
FROM messages
WHERE conversation_id = [CONVERSATION_ID];
```

**Solution**:
1. Check model's context window in `provider_models`
2. Switch to larger context model
3. Reduce system prompt length
4. Clear older messages from conversation

---

## Provider Errors

### "Authentication failed (401/403)"

**Error**: Provider returns 401 or 403

**Cause**: API key invalid, expired, or lacks permissions

**Diagnosis**:
```bash
# Check if API key is set
docker exec laborforge-dev-api-1 python -c "
from modules.services.credential_service import UnifiedCredentialService
from modules.database import SessionLocal
db = SessionLocal()
creds = UnifiedCredentialService(db, ecosystem_id=1).get_provider_credentials('openai')
print('Configured:', creds.is_configured)
print('Expired:', creds.is_expired)
db.close()
"
```

**Solution**:
1. Verify API key is valid with provider
2. Update key in admin UI or via API
3. Check provider account has quota remaining

---

### "Rate limit exceeded (429)"

**Error**: Provider returns 429 Too Many Requests

**Cause**: Too many requests in short period

**Diagnosis**:
```python
from modules.services.provider_health_service import ProviderHealthService
service = ProviderHealthService()
print(service.get_circuit_state("openai"))
```

**Solution**:
1. Wait for retry-after period
2. Circuit breaker will auto-recover
3. Consider switching to different provider/model

---

### "Circuit breaker open"

**Error**: `LLMTransientError: Provider openai circuit is open`

**Cause**: Provider had repeated failures, circuit opened

**Diagnosis**:
```sql
SELECT * FROM sitewide_notices
WHERE metadata->>'provider' = 'openai'
ORDER BY created_at DESC LIMIT 5;
```

**Solution**:
1. Wait for automatic recovery (circuit moves to half-open)
2. Fix underlying issue (auth, rate limit)
3. Manual reset if needed: `service.reset_circuit("openai")`

---

## MCP Errors

### "Connection refused"

**Error**: Tool calls fail with connection errors

**Cause**: MCP container not running or network issue

**Diagnosis**:
```bash
# Check MCP containers
docker ps --filter "name=mcp-"

# Check specific server logs
docker logs laborforge-dev-mcp-content-1 --tail 50
```

**Solution**:
1. Restart MCP container: `docker restart laborforge-dev-mcp-content-1`
2. Check API container is healthy (MCP depends on it)
3. Verify Docker network: `docker network inspect laborforge-network`

---

### "Tool not found"

**Error**: Agent can't find expected tool

**Cause**: Tool not in agent's accessible tools or MCP server not configured

**Diagnosis**:
```bash
# Check tool registry
curl -H "X-Ecosystem-ID: 1" http://localhost:8000/api/mcp/tools | jq '.[] | select(.name=="rag_search_content")'
```

**Solution**:
1. Check agent capabilities include tool category
2. Verify MCP server is running
3. Run tool discovery: `modules.tasks.mcp_discovery_tasks.discover_tools_periodically`

---

### "Permission denied on tool call"

**Error**: `PermissionCheckError`

**Cause**: Agent lacks capability for this tool

**Diagnosis**:
```sql
SELECT capabilities FROM agents WHERE id = [AGENT_ID];
```

**Solution**:
1. Add required capability to agent (e.g., `content.search`)
2. Or add tool to agent's explicit tools list

---

## Database Errors

### "Multiple heads" (Alembic)

**Error**: `alembic.util.exc.CommandError: Multiple heads`

**Cause**: Multiple migration branches exist

**Diagnosis**:
```bash
docker exec laborforge-dev-api-1 alembic heads
```

**Solution**:
```bash
# Merge heads
docker exec laborforge-dev-api-1 alembic merge heads -m "merge heads"
docker exec laborforge-dev-api-1 alembic upgrade head
```

---

### "Relation does not exist"

**Error**: `UndefinedTable: relation "X" does not exist`

**Cause**: Migration not applied or table dropped

**Diagnosis**:
```bash
docker exec laborforge-dev-api-1 alembic current
```

**Solution**:
```bash
docker exec laborforge-dev-api-1 alembic upgrade head
```

---

## Authentication Errors

### "Account locked"

**Error**: `HTTP 423: Account locked`

**Cause**: Too many failed login attempts

**Diagnosis**:
```sql
SELECT email, failed_login_attempts, locked_until
FROM users WHERE email = 'user@example.com';
```

**Solution**:
1. Wait for lockout period (default 15 min, doubles progressively)
2. Admin unlock: `UPDATE users SET locked_until = NULL, failed_login_attempts = 0 WHERE email = 'user@example.com';`

---

### "Invalid token"

**Error**: `HTTP 401: Invalid or expired token`

**Cause**: JWT expired or malformed

**Solution**:
1. Re-authenticate via `/api/auth/login`
2. Use refresh token if available
3. Check `AUTH_SECRET` matches between API instances

---

## Celery/Task Errors

### "Task stuck in pending"

**Error**: Scheduled task never executes

**Cause**: Celery worker not running or task not registered

**Diagnosis**:
```bash
# Check workers
docker exec laborforge-dev-api-1 celery -A modules.celery_app status

# Check beat is running
docker logs laborforge-dev-celery-beat-1 --tail 50
```

**Solution**:
1. Restart worker: `docker restart laborforge-dev-worker-1`
2. Restart beat: `docker restart laborforge-dev-celery-beat-1`
3. Check task is in `include` list in `celery_app.py`

---

### "Worker out of memory"

**Error**: Worker process killed, tasks requeued

**Cause**: Task consuming too much memory

**Diagnosis**:
```bash
docker stats laborforge-dev-worker-1
```

**Solution**:
1. Workers auto-restart after 2GB (configured)
2. Reduce batch sizes in heavy tasks
3. Increase container memory limits

---

## Quick Diagnostic Commands

```bash
# System health
curl http://localhost:8000/health | jq .

# Check all containers
docker ps --filter "name=laborforge"

# API errors (last 30 min)
docker logs laborforge-dev-api-1 --since 30m 2>&1 | grep -iE "error|exception"

# Database connectivity
docker exec laborforge-dev-api-1 python -c "from modules.database import SessionLocal; db=SessionLocal(); print('OK'); db.close()"

# Redis connectivity
docker exec laborforge-dev-redis-1 redis-cli ping

# Check degraded entities
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import DegradationState
db = SessionLocal()
for ds in db.query(DegradationState).filter(DegradationState.status != 'healthy').all():
    print(f'{ds.scope} {ds.entity_id}: {ds.status} - {ds.reason[:50]}')
db.close()
"
```

---

## When to Escalate

1. **Repeated circuit breaker trips** - Provider issue, not platform
2. **Data corruption** - Contact database admin
3. **Security incidents** - Notify security team immediately
4. **Unexplained data loss** - Restore from backup before investigation

---

## Related Documents

- `DEGRADATION_AND_RECOVERY.md` - Automatic failure detection
- `PROVIDER_SYSTEM.md` - Provider architecture
- `ERROR_PATTERNS.md` - Error classification
- `CELERY_TASK_SYSTEM.md` - Background task system
