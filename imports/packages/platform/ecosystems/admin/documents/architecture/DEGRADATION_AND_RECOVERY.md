# Degradation and Recovery System

## Automatic Failure Detection and Self-Healing

**Version**: 1.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

The platform automatically monitors agent, ecosystem, and platform health. When thresholds are crossed, entities transition through degradation states with automatic or assisted recovery. This prevents cascading failures and surfaces issues before they impact users.

**Key Principle**: When `agent.enabled=False` or `ecosystem.is_active=False`, it usually means the system detected a failure and disabled the entity. Investigate before re-enabling.

---

## Degradation States

| State | Meaning | Entity Behavior |
|-------|---------|-----------------|
| `healthy` | All metrics within bounds | Normal operation |
| `degraded` | Warning threshold crossed | Still functional, monitoring active |
| `disabled` | Critical threshold crossed | Entity disabled, no operations |
| `maintenance` | Manual maintenance mode | Platform-wide pause |

**State Transitions**:

```
healthy → degraded → disabled
    ↑         ↓          ↓
    └─────────┴──────────┘
           (recovery)
```

---

## Database Tables

### DegradationState

Tracks current state for each entity:

| Column | Purpose |
|--------|---------|
| `scope` | `agent`, `ecosystem`, or `platform` |
| `entity_id` | ID of affected agent/ecosystem |
| `status` | Current state |
| `reason` | Human-readable explanation |
| `threshold_key` | Which threshold was crossed |
| `threshold_value` | The threshold value |
| `actual_value` | The observed value |
| `triggered_by` | `threshold_monitor`, `manual`, etc. |
| `recovery_mode` | `manual`, `auto`, `agent` |
| `degraded_at` | When warning state started |
| `disabled_at` | When disabled state started |
| `recovered_at` | When entity recovered |
| `recovered_by` | Who/what initiated recovery |

### DegradationEvent

Audit log of all state transitions:

| Column | Purpose |
|--------|---------|
| `scope`, `entity_id` | What changed |
| `previous_status` | State before |
| `new_status` | State after |
| `event_type` | `degradation`, `escalation`, `recovery` |
| `reason` | Why it happened |
| `threshold_key`, `actual_value` | Metrics context |
| `actor_type`, `actor_id` | Who triggered (system, user, agent) |

---

## Thresholds

### Agent Thresholds

| Key | Warning | Critical | Recovery | Description |
|-----|---------|----------|----------|-------------|
| `error_rate` | 10% | 25% | 5% | Response errors in rolling window |
| `tool_failure_rate` | 20% | 50% | 10% | Tool call failures |
| `llm_failure_rate` | 15% | 40% | 5% | LLM API failures after retries |
| `consecutive_failures` | 3 | 5 | 0 | Back-to-back failures |
| `response_timeout_rate` | 10% | 30% | 5% | Responses that timeout |

**Rolling Window**: 60 minutes (30 min for consecutive failures)
**Minimum Sample Size**: 5-10 events

### Ecosystem Thresholds

| Key | Warning | Critical | Recovery | Description |
|-----|---------|----------|----------|-------------|
| `agent_degradation_rate` | 25% | 50% | 10% | % of agents degraded/disabled |
| `overall_error_rate` | 15% | 30% | 5% | Aggregate error rate |
| `workflow_failure_rate` | 20% | 40% | 10% | Workflow execution failures |
| `llm_provider_health` | <0.7 | <0.5 | >0.85 | Provider health score (inverted) |
| `task_failure_rate` | 15% | 35% | 5% | Scheduled task failures |

### Platform Thresholds

| Key | Warning | Critical | Recovery | Description |
|-----|---------|----------|----------|-------------|
| `db_health` | 1 fail | 3 fails | 0 | Database connectivity |
| `redis_health` | 1 fail | 3 fails | 0 | Redis connectivity |
| `celery_health` | 1 fail | 3 fails | 0 | Celery worker availability |
| `ecosystem_degradation_rate` | 25% | 50% | 10% | % of ecosystems degraded |
| `integrity_check_failures` | 1 | 3 | 0 | Critical integrity failures |
| `api_error_rate` | 5% | 15% | 2% | Platform-wide API errors |

---

## Recovery Modes

| Mode | Behavior |
|------|----------|
| `manual` | Requires human intervention via UI or API |
| `auto` | Automatic when metrics drop below recovery threshold |
| `agent` | Admin Agent attempts recovery actions |

**Recovery Eligibility**: Entity must have metrics below the `recovery_threshold` to be eligible. For example, if `error_rate` critical is 25% and recovery is 5%, the error rate must drop to 5% before auto-recovery triggers.

---

## Admin Ecosystem Protection

The admin ecosystem (ID 1) **cannot be fully disabled**. When admin ecosystem triggers disable:

1. State is set to `degraded` instead of `disabled`
2. Recovery mode forced to `auto`
3. Critical notification sent
4. Admin agents remain active for self-healing

This ensures the platform can always recover itself.

---

## Investigating Disabled Entities

### Step 1: Check Degradation State

```sql
-- Find all degraded/disabled entities
SELECT scope, entity_id, status, reason, threshold_key,
       actual_value, threshold_value, disabled_at
FROM degradation_states
WHERE status IN ('degraded', 'disabled')
ORDER BY disabled_at DESC;
```

### Step 2: Check Recent Events

```sql
-- See what happened
SELECT scope, entity_id, previous_status, new_status,
       event_type, reason, created_at
FROM degradation_events
WHERE entity_id = [YOUR_ENTITY_ID]
ORDER BY created_at DESC
LIMIT 20;
```

### Step 3: Check LogEntry for Details

```sql
-- Find degradation log entries
SELECT message, metadata, created_at
FROM log_entries
WHERE category = 'degradation'
  AND ecosystem_id = [YOUR_ECOSYSTEM_ID]
ORDER BY created_at DESC
LIMIT 10;
```

### Step 4: Understand the Root Cause

| Threshold Key | Common Causes |
|---------------|---------------|
| `error_rate` | Invalid model ID, provider auth failure, malformed prompts |
| `llm_failure_rate` | Provider outage, quota exceeded, rate limits |
| `tool_failure_rate` | MCP server down, tool misconfiguration |
| `consecutive_failures` | Persistent issue like bad API key |
| `llm_provider_health` | Provider circuit breaker tripped |

---

## Recovery Procedures

### Manual Recovery (via Database)

```python
# In Python shell or via API
from modules.services.degradation_action_service import DegradationActionService
from modules.services.degradation_thresholds import DegradationScope
from modules.database import SessionLocal

db = SessionLocal()
service = DegradationActionService(db)

# Recover an agent
result = await service.manual_recover(
    scope=DegradationScope.AGENT,
    entity_id=42,
    actor_id=1  # User ID
)

db.close()
```

### Re-enabling Without Investigation (Not Recommended)

```sql
-- Direct re-enable (use sparingly, may just fail again)
UPDATE agents SET enabled = true WHERE id = 42;

-- Also clear the degradation state
DELETE FROM degradation_states
WHERE scope = 'agent' AND entity_id = 42;
```

### Fixing Common Issues Before Recovery

**Invalid Model ID**:
```sql
-- Check agent's model config
SELECT slug, provider, model FROM agents WHERE id = 42;

-- Update to valid model
UPDATE agents SET model = 'gpt-4o' WHERE id = 42;
```

**Provider Auth Failure**:
```bash
# Check API keys
docker exec laborforge-dev-api-1 python -c "
from modules.cascading_config import CascadingConfigManager
from modules.database import SessionLocal
db = SessionLocal()
ccm = CascadingConfigManager(db, ecosystem_id=1)
print(ccm.get_provider_api_key('openai'))
db.close()
"
```

**MCP Server Down**:
```bash
# Check MCP containers
docker ps --filter "name=mcp-"

# Restart specific MCP server
docker restart laborforge-dev-mcp-content-1
```

---

## disabled_by Tracking

When an agent is disabled by degradation:

```json
{
  "disabled_by": "degradation",
  "disabled_reason": "Error rate 28% exceeded critical threshold 25%",
  "disabled_at": "2026-02-20T10:30:00Z"
}
```

When an agent is intentionally disabled via YAML/seed:

```json
{
  "disabled_by": "seed"
}
```

**Recovery respects this**: Agents with `disabled_by: "seed"` are NOT auto-recovered. They were intentionally disabled in configuration.

---

## Circuit Breaker (Provider Level)

LLM providers have their own circuit breaker:

| State | Behavior |
|-------|----------|
| `closed` | Normal operation |
| `open` | All requests fail immediately (no API calls) |
| `half_open` | Test requests allowed to check recovery |

**Triggering Open State**:
- Auth failures (401/403)
- Rate limiting (429)
- Consecutive server errors (500+)

**Recovery**: Circuit automatically transitions to `half_open` after timeout, then to `closed` if test succeeds.

**Sitewide Notices**: When a provider circuit trips, a `SitewideNotice` is created to inform users.

---

## Monitoring Commands

### Quick Status Check

```bash
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import DegradationState, Ecosystem, Agent
db = SessionLocal()

print('=== DEGRADATION STATES ===')
for ds in db.query(DegradationState).filter(
    DegradationState.status.in_(['degraded', 'disabled'])
).all():
    print(f'{ds.scope} {ds.entity_id}: {ds.status} - {ds.reason[:50]}')

print()
print('=== INACTIVE ECOSYSTEMS ===')
for e in db.query(Ecosystem).filter(Ecosystem.is_active == False).all():
    print(f'{e.slug} (ID: {e.id})')

print()
print('=== DISABLED AGENTS ===')
for a in db.query(Agent).filter(Agent.enabled == False).all():
    settings = a.settings or {}
    reason = settings.get('disabled_by', 'unknown')
    print(f'{a.slug} (ID: {a.id}) - disabled_by: {reason}')

db.close()
"
```

### View Recent Degradation Events

```bash
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import DegradationEvent
db = SessionLocal()

for e in db.query(DegradationEvent).order_by(
    DegradationEvent.created_at.desc()
).limit(10).all():
    print(f'{e.created_at}: {e.scope} {e.entity_id} {e.previous_status}->{e.new_status}')
    print(f'  Reason: {e.reason[:60]}')

db.close()
"
```

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/services/degradation_thresholds.py` | Threshold definitions |
| `modules/services/degradation_action_service.py` | Execute degradation/recovery |
| `modules/services/threshold_monitor_service.py` | Monitor and trigger actions |
| `modules/services/provider_health_service.py` | Provider circuit breakers |
| `modules/models.py` | DegradationState, DegradationEvent models |

---

## Best Practices

1. **Always investigate before recovery** - Re-enabling without fixing the root cause wastes tokens and creates more failures
2. **Check disabled_by** - Agents with `disabled_by: seed` are intentionally disabled
3. **Monitor provider health** - Provider issues cascade to all agents using that provider
4. **Use auto recovery** - Let the system recover when metrics improve naturally
5. **Keep admin ecosystem healthy** - It's protected but still needs monitoring
