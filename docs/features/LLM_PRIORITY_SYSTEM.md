# LLM Priority System

**Version**: 1.0.0  
**Date**: 2025-05-29  
**Status**: Production Ready

---

## Overview

The LLM Priority System ensures interactive user chat always gets resources first, even when background tasks (RAG vectorization, memory extraction, analytics) are running. This is critical for local Ollama deployments where concurrent LLM calls are limited.

### Problem It Solves

Without priority, all LLM calls share a single semaphore in FIFO order:

```
User Chat Request ──┐
                    ├──► Single Queue (FIFO) ──► Ollama
RAG Vectorization ──┤         limit: 1
Dashboard Task ─────┘

Result: User waits while background task runs
```

### Solution

The Priority System creates separate queues per priority level:

```
User Chat ────────► CRITICAL Queue ──┐
                                     │
Email Response ───► HIGH Queue ──────┼──► Priority Dispatcher ──► Ollama
                                     │
Scheduled Task ───► NORMAL Queue ────┤
                                     │
RAG Processing ───► LOW Queue ───────┘

Result: User chat always processes first
```

---

## Priority Levels

| Level | Name | Slot Allocation | Use Cases |
|-------|------|-----------------|-----------|
| 1 | `CRITICAL` | 60% | Interactive chat, voice conversations |
| 2 | `HIGH` | 20% | Email responses, urgent notifications |
| 3 | `NORMAL` | 15% | Scheduled tasks, agent check-ins |
| 4 | `LOW` | 5% | RAG vectorization, memory extraction |
| 5 | `DEFERRED` | 0% (opportunistic) | Analytics, dashboard snapshots |

**Key Behavior:**
- Higher priority always processes before lower priority
- CRITICAL bypasses rate limits (ensures responsive chat)
- DEFERRED only runs when no other work is pending
- Starvation prevention promotes long-waiting requests

---

## Configuration

### Environment Variables

```bash
# Concurrency profile (conservative/balanced/aggressive/cloud)
LOCAL_OLLAMA_MODE=true
LOCAL_CONCURRENCY_PROFILE=conservative

# Priority slot allocation (percentages)
LLM_PRIORITY_CRITICAL_PERCENT=60
LLM_PRIORITY_HIGH_PERCENT=20
LLM_PRIORITY_NORMAL_PERCENT=15
LLM_PRIORITY_LOW_PERCENT=5

# Advanced settings
LLM_PRIORITY_ALLOW_PREEMPTION=false
```

### ecosystem.yaml Configuration

```yaml
resource_management:
  llm_priority:
    enabled: true
    # Slot allocation by priority (percentages)
    critical_slots_percent: 60
    high_slots_percent: 20
    normal_slots_percent: 15
    low_slots_percent: 5
    # Starvation prevention
    max_wait_seconds:
      critical: 5
      high: 30
      normal: 120
      low: 600
      deferred: null  # Wait indefinitely
```

---

## Integration Points

### 1. Interactive Chat (CRITICAL Priority)

Interactive chat automatically uses CRITICAL priority via `graph_executor.py`:

```python
# In modules/conversations/graph_executor.py
async def execute_turn(
    self,
    conversation: Conversation,
    user_message: str,
    priority: LLMPriority = LLMPriority.CRITICAL,  # Default for chat
):
    async with priority_context(priority, source="execute_turn"):
        # All LLM calls in this context use CRITICAL priority
        ...
```

### 2. Background Tasks (LOW/NORMAL Priority)

Celery tasks set priority based on their queue:

```python
# In modules/tasks/memory_tasks.py
@celery_app.task(queue='low_priority')
def consolidate_memories(self):
    with celery_llm_priority_context('low_priority'):  # Sets LOW priority
        # All LLM calls here use LOW priority
        ...
```

### 3. LiteLLM Provider Integration

The `litellm_unified.py` provider automatically reads priority from context:

```python
# In modules/providers/litellm_unified.py
with get_llm_semaphore_sync(priority=get_current_priority()):
    response = completion(**litellm_params)
```

### 4. Quota Manager Integration

The action point system considers priority when checking quotas:

```python
# CRITICAL priority bypasses rate limits
if quota.rate_limit_enabled and effective_priority != LLMPriority.CRITICAL:
    rate_limit_check = self._check_rate_limits(quota)
```

---

## Celery Queue Mapping

| Celery Queue | LLM Priority | Task Examples |
|--------------|--------------|---------------|
| `high_priority` | HIGH | Email sending, document summarization |
| `default` | NORMAL | Memory extraction, email polling |
| `low_priority` | LOW | Memory consolidation, analytics |

---

## API Endpoints

### GET /api/metrics/llm-priority-stats

Returns real-time priority queue statistics:

```json
{
  "success": true,
  "data": {
    "queues": {
      "critical": {
        "queued": 0,
        "active": 1,
        "completed_1h": 45,
        "avg_wait_ms": 12.5,
        "max_wait_ms": 234.0,
        "timeouts": 0,
        "starvation_promotions": 0
      },
      "high": { ... },
      "normal": { ... },
      "low": { ... },
      "deferred": { ... }
    },
    "slots": {
      "total": 3,
      "active": 1,
      "available": 2,
      "reserved": {
        "critical": 2,
        "high": 1,
        "normal": 0,
        "low": 0,
        "deferred": 0
      }
    },
    "totals": {
      "queued": 2,
      "active": 1,
      "completed_1h": 150
    }
  }
}
```

### GET /api/metrics/concurrency-config

Returns current concurrency configuration:

```json
{
  "success": true,
  "data": {
    "profile_name": "conservative",
    "llm_semaphore_limit": 1,
    "langgraph_max_concurrency": 2,
    "conversation_max_concurrent": 2,
    "embedding_max_concurrent": 1,
    "scheduler_max_concurrent_jobs": 5
  }
}
```

---

## Troubleshooting

### "My chat responses are slow"

1. Check `/api/metrics/llm-priority-stats`
2. Look at `queues.critical.avg_wait_ms`
3. If high, check if background tasks are consuming slots:
   - `queues.low.active` should be 0 when chat is waiting
   - If not, check starvation prevention settings

### "Background tasks never run"

1. Check `slots.available` - should be > 0 sometimes
2. Check `queues.deferred.queued` - high number means tasks waiting
3. Increase `low_slots_percent` or total slots

### "Starvation warnings in logs"

Normal behavior. Low-priority tasks are promoted to CRITICAL after waiting too long (starvation prevention). Adjust `max_wait_seconds` if needed.

### View Real-Time Metrics

```bash
# Watch priority stats
curl http://localhost:8000/api/metrics/llm-priority-stats | jq .data.queues

# Check configuration
curl http://localhost:8000/api/metrics/concurrency-config | jq .data
```

---

## Performance Tuning

### For Local Ollama (Large Models: 30B+)

```bash
LOCAL_OLLAMA_MODE=true
LOCAL_CONCURRENCY_PROFILE=conservative

# Very limited concurrency (1 slot)
# CRITICAL gets 100% (1 slot)
# Background tasks wait
```

### For Local Ollama (Medium Models: 7B-14B)

```bash
LOCAL_OLLAMA_MODE=true
LOCAL_CONCURRENCY_PROFILE=balanced

# Moderate concurrency (2-3 slots)
# Some room for background tasks
```

### For Cloud Providers

```bash
LOCAL_OLLAMA_MODE=false
LOCAL_CONCURRENCY_PROFILE=cloud

# High concurrency
# Priority still helps during rate limits
```

---

## Architecture Details

### Key Components

| Component | Location | Purpose |
|-----------|----------|---------|
| `LLMPriority` enum | `modules/providers/llm_priority.py` | Priority level definitions |
| `PriorityLLMManager` | `modules/providers/priority_llm_manager.py` | Multi-queue dispatcher |
| `priority_context` | `modules/providers/llm_priority.py` | Context manager for setting priority |
| `celery_llm_priority_context` | `modules/celery_app.py` | Celery task priority wrapper |

### Request Flow

```
1. User sends chat message
   ↓
2. API endpoint receives request
   ↓
3. ConversationGraphExecutor.execute_turn() sets CRITICAL priority context
   ↓
4. LangGraph invokes LLM
   ↓
5. LiteLLM calls get_llm_semaphore_sync(priority=get_current_priority())
   ↓
6. PriorityLLMManager checks CRITICAL queue first
   ↓
7. Request processed immediately (if slot available) or queued
   ↓
8. Response returned to user
```

---

## Related Documentation

- [Concurrency Configuration](../configuration/LOCAL_OLLAMA_CONFIG.md)
- [Celery Task System](../architecture/celery/CELERY_MIGRATION_GUIDE.md)
- [Action Point System](./ACTION_POINT_SYSTEM_MAPPING.md)
- [Resource Management](./agent-resource-management/README.md)


