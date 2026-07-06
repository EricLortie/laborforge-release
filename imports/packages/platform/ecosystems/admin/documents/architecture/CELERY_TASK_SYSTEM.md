# Celery Task System

## Distributed Background Task Processing

**Version**: 1.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

All background processing uses Celery with Redis as the message broker. This replaces in-process scheduling with a distributed queue that supports horizontal scaling, reliable delivery, and priority-based routing.

**Key Principle**: Celery Beat is the only scheduler. Database-stored tasks are polled by `check_and_execute_due_tasks` every 5 minutes.

---

## Architecture

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│   API Server    │────▶│     Redis       │◀────│  Celery Beat    │
│  (task.delay()) │     │   (broker)      │     │  (scheduler)    │
└─────────────────┘     └─────────────────┘     └─────────────────┘
                               │
           ┌───────────────────┼───────────────────┐
           ▼                   ▼                   ▼
    ┌─────────────┐     ┌─────────────┐     ┌─────────────┐
    │   Worker    │     │   Worker    │     │ Worker-Low  │
    │ (default +  │     │ (default +  │     │ (low_priority│
    │  high)      │     │  high)      │     │  only)      │
    └─────────────┘     └─────────────┘     └─────────────┘
```

### Containers

| Container | Queues | Purpose |
|-----------|--------|---------|
| `worker` | default, high_priority | Interactive tasks, memory extraction |
| `worker-low` | low_priority | Heavy processing (RAG, analytics) |
| `celery-beat` | N/A | Schedules periodic tasks |

---

## Priority Queues

Three queues with different priorities:

| Queue | Priority | Use Cases |
|-------|----------|-----------|
| `high_priority` | 10 | Memory extraction, emails, summaries |
| `default` | 5 | DB-scheduled tasks, email polling |
| `low_priority` | 1 | RAG vectorization, analytics, maintenance |

### Task Routing

```python
task_routes = {
    # High Priority
    'modules.tasks.memory_tasks.extract_memories': {'queue': 'high_priority'},
    'modules.tasks.email_tasks.send_email': {'queue': 'high_priority'},
    'modules.tasks.summary_tasks.summarize_document': {'queue': 'high_priority'},

    # Low Priority
    'modules.tasks.rag_tasks.process_document_for_rag': {'queue': 'low_priority'},
    'modules.tasks.memory_tasks.consolidate_memories': {'queue': 'low_priority'},
    'modules.tasks.dashboard_tasks.generate_dashboard_snapshot': {'queue': 'low_priority'},
}
```

### LLM Priority Integration

Background tasks use lower LLM priority than interactive chat:

```python
@celery_app.task(queue='low_priority')
def process_document(doc_id):
    with celery_llm_priority_context('low_priority'):
        # LLM calls here use LOW priority
        # Interactive chat won't be blocked
        response = llm.invoke(messages)
```

---

## Beat Schedule (Periodic Tasks)

### High-Frequency Tasks

| Task | Schedule | Queue | Purpose |
|------|----------|-------|---------|
| `extract_memories` | */15 min | high | Extract insights from conversations |
| `check_and_execute_due_tasks` | */5 min | default | Poll DB for scheduled tasks |
| `email-polling` | */5 min | default | IMAP email polling fallback |

### Dashboard & Analytics

| Task | Schedule | Queue | Purpose |
|------|----------|-------|---------|
| `generate_dashboard_snapshot` | */30 min | low | Compute KPI metrics |
| `reconcile_llm_costs` | */30 min | low | Reconcile token usage costs |
| `aggregate_workflow_metrics` | hourly at :05 | low | Workflow execution metrics |

### Maintenance Tasks

| Task | Schedule | Queue | Purpose |
|------|----------|-------|---------|
| `consolidate_memories` | daily 2am | low | Merge redundant memories |
| `decay_agent_memories` | weekly Sun 3am | low | Apply time-based decay |
| `prune_decayed_memories` | monthly 1st 4am | low | Delete low-importance memories |

### Agent Operations

| Task | Schedule | Queue | Purpose |
|------|----------|-------|---------|
| `maintain_agent_presence` | */15 min | low | Update agent online status |
| `regenerate_agent_quotas` | hourly at :00 | low | Restore action points |
| `execute_multi_agent_conversations` | */10 min | low | Advance group chats |
| `sync_agent_checkin_tasks` | hourly at :00 | low | Sync check-in schedules |

### Discovery & Sync

| Task | Schedule | Queue | Purpose |
|------|----------|-------|---------|
| `discover_tools_periodically` | */15 min | low | Discover MCP tools |
| `discover_mcp_servers` | weekly Sun 4:30am | low | Find new MCP servers |
| `bootstrap_pending_rag` | */5 min | low | Queue unprocessed documents |

---

## Configuration

### Worker Settings

```python
celery_app.conf.update(
    worker_prefetch_multiplier=4,       # Prefetch 4 tasks
    task_acks_late=True,                # Ack after completion
    task_reject_on_worker_lost=True,    # Re-queue on worker death
    worker_max_tasks_per_child=1000,    # Restart after 1000 tasks
    worker_max_memory_per_child=2_000_000,  # 2GB max per worker
)
```

### Timeouts

| Setting | Value | Purpose |
|---------|-------|---------|
| `task_soft_time_limit` | 30 min | Raises SoftTimeLimitExceeded |
| `task_time_limit` | 31 min | Kills worker process |
| `task_default_retry_delay` | 60 sec | Time between retries |
| `task_max_retries` | 3 | Maximum retry attempts |

### Rate Limiting

Global rate limit: 100 tasks/minute per worker.

Override per-task:
```python
@celery_app.task(rate_limit='10/m')
def expensive_task():
    pass
```

---

## Database-Scheduled Tasks

Dynamic tasks stored in database are executed via `check_and_execute_due_tasks`:

### Task Polling

Every 5 minutes:
1. Query `scheduled_tasks` table for tasks where `next_run <= now()`
2. For each due task, call appropriate executor
3. Update `last_run` and calculate `next_run`

### Task Types

| Type | Executor | Examples |
|------|----------|----------|
| `agent_checkin` | Social post generation | Agents posting to rooms |
| `workflow` | Workflow execution | Scheduled workflows |
| `job` | Job execution | Recurring jobs |

### Dedupe Window

Tasks have a `dedupe_window` (default 120 min) to prevent duplicate executions. A task won't execute again if `last_run + dedupe_window > now()`.

---

## Writing Tasks

### Basic Task

```python
from modules.celery_app import celery_app

@celery_app.task(bind=True, max_retries=3)
def my_task(self, arg1, arg2):
    try:
        # Task logic
        return result
    except Exception as e:
        # Retry with exponential backoff
        raise self.retry(exc=e, countdown=60 * (2 ** self.request.retries))
```

### Task with LLM Calls

```python
from modules.celery_app import celery_app, celery_llm_priority_context

@celery_app.task(queue='low_priority')
def analyze_document(doc_id):
    with celery_llm_priority_context('low_priority'):
        # All LLM calls use LOW priority
        summary = llm.invoke(...)
    return summary
```

### Registering Tasks

Add to `include` list in `celery_app.py`:

```python
celery_app = Celery(
    'laborforge',
    include=[
        'modules.tasks.my_new_tasks',  # Add here
        ...
    ]
)
```

---

## Monitoring

### Flower UI

```bash
# Start Flower monitoring
docker exec -it laborforge-dev-worker-1 celery -A modules.celery_app flower --port=5555
```

### Worker Status

```bash
# List active workers
docker exec laborforge-dev-api-1 celery -A modules.celery_app status

# Inspect active tasks
docker exec laborforge-dev-api-1 celery -A modules.celery_app inspect active
```

### Task Counts

```bash
# Queue lengths
docker exec laborforge-dev-api-1 celery -A modules.celery_app inspect reserved
```

---

## Troubleshooting

### Task Stuck in Queue

```bash
# Check if workers are consuming
docker logs laborforge-dev-worker-1 --tail 100

# Check Redis queue length
docker exec laborforge-dev-redis-1 redis-cli LLEN celery
```

### Worker Not Processing

1. Check worker is running: `docker ps | grep worker`
2. Check Redis connectivity: `docker exec laborforge-dev-worker-1 celery -A modules.celery_app inspect ping`
3. Check for import errors: `docker logs laborforge-dev-worker-1 2>&1 | grep -i error`

### Memory Extraction Not Running

Memory extraction must not be starved by low-priority tasks:
1. Verify it's in `high_priority` queue: Check `task_routes`
2. Verify `worker` container serves `high_priority`: Check docker-compose
3. Check if blocked by long-running task: `celery -A modules.celery_app inspect active`

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/celery_app.py` | App config, beat schedule, routing |
| `modules/tasks/scheduled_tasks.py` | DB task polling, agent check-ins |
| `modules/tasks/memory_tasks.py` | Memory extraction and consolidation |
| `modules/tasks/rag_tasks.py` | Document vectorization |
| `modules/tasks/dashboard_tasks.py` | Analytics and cost reconciliation |

---

## Docker Compose Workers

```yaml
worker:
  command: celery -A modules.celery_app worker -l INFO -Q default,high_priority

worker-low:
  command: celery -A modules.celery_app worker -l INFO -Q low_priority

celery-beat:
  command: celery -A modules.celery_app beat -l INFO
```

---

## Best Practices

1. **Don't block high-priority queue** - Heavy tasks go to `low_priority`
2. **Use LLM priority context** - Prevent background work from blocking chat
3. **Set appropriate timeouts** - 30min soft limit catches runaway tasks
4. **Retry with backoff** - Use exponential backoff for transient failures
5. **Log structured data** - Include `task_id`, `ecosystem_id` in logs
