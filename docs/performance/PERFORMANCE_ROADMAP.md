# LaborForge Performance Roadmap

Performance optimization initiatives for the LaborForge platform, covering database queries, caching, API endpoints, background tasks, and LLM/MCP efficiency.

**Last Updated:** 2026-03-07
**Overall Performance Score:** 7.0/10

## Executive Summary

This roadmap identifies performance bottlenecks and optimization opportunities across five critical areas:

| Area | Current Score | Priority Issues | Estimated Impact |
|------|--------------|-----------------|------------------|
| Database Queries | 6.5/10 | N+1 queries, unbounded results | 40% latency reduction |
| Caching | 7.5/10 | Missing cache layers, stampede risk | 25% DB load reduction |
| API Endpoints | 7.0/10 | Large result sets, sync in async | 30% response time improvement |
| Celery Tasks | 7.5/10 | Long timeouts, no deduplication | 50% worker efficiency |
| LLM/MCP | 7.0/10 | Sequential execution, short TTLs | 35% cost reduction |

---

## Quick Reference

### Critical Performance Issues (Fix Immediately)

| Issue | Location | Impact | Effort |
|-------|----------|--------|--------|
| N+1 queries in room listing | `conversations.py:117-160` | 4000+ queries for 50 items | 4h |
| 30-minute global task timeout | `celery_app.py:187-188` | Worker starvation | 2h |
| No Celery task deduplication | Multiple task files | Duplicate work, data corruption | 4h |
| 1-minute MCP tool cache TTL | `tool_cache.py:48` | Excessive rediscovery | 1h |
| Sequential tool execution | `graph_factory.py:245` | LLM latency bottleneck | 8h |

### High-Impact Quick Wins

| Optimization | Location | Benefit |
|--------------|----------|---------|
| Add `joinedload()` to room query | `conversations.py:117` | Eliminates 4000 queries |
| Increase tool cache TTL to 15min | `tool_cache.py:48` | Reduces MCP discovery load |
| Add Redis lock to agent list cache | `agents.py:410-426` | Prevents cache stampede |
| Reduce room fetch limit to 200 | `conversations.py:120` | 95% memory reduction |

---

## PERF-001: Database Query Optimization

**Status:** Not Started
**Priority:** Critical
**Estimated Effort:** 20 hours

### Problem Statement

Several API endpoints exhibit N+1 query patterns where individual database queries are executed inside loops, causing query counts to scale linearly with result set size.

### Critical Findings

#### N+1 Query in Social Room Listing
**File:** `modules/api/conversations.py:117-160`

```python
# CURRENT: Loads 4000 rooms, then N+1 queries for each
room_rows = db.query(SocialRoom)
    .join(Conversation)
    .limit(4000)
    .all()  # ← 4000 rows loaded

for sr in room_rows:
    ecosystem = db.query(Ecosystem)  # ← N+1 QUERY
        .filter(Ecosystem.id == conv.ecosystem_id)
        .first()
```

**Impact:** For 50-item page, executes 4000+ database queries.

#### N+1 Query in Message Enrichment
**File:** `modules/api/conversations.py:469-481`

```python
for msg in messages:
    agent = db.query(Agent).filter(Agent.id == msg.sender_id).first()  # N+1
    u = db.query(User).filter(User.id == msg.sender_id).first()  # N+1
```

### Remediation Plan

**Phase 1: Add Eager Loading (4h)**
```python
# FIX: Use joinedload for ecosystem
room_rows = db.query(SocialRoom)
    .join(Conversation)
    .join(Ecosystem, Ecosystem.id == Conversation.ecosystem_id)
    .options(contains_eager(Conversation.ecosystem))
    .limit(200)  # Reduced from 4000
    .all()
```

**Phase 2: Batch Sender Lookups (4h)**
- Pre-fetch all unique sender IDs
- Query agents and users in two batch queries
- Build lookup dictionaries for O(1) access

**Phase 3: Database-Level Filtering (8h)**
- Move Python-side filtering to SQL WHERE clauses
- Add pagination with cursor-based navigation
- Implement proper indexes for common filter patterns

### Index Recommendations

Current indexes are adequate, but add:
```sql
-- For room listing performance
CREATE INDEX idx_social_room_ecosystem_updated
ON social_room(ecosystem_id, updated_at DESC);

-- For message sender lookups
CREATE INDEX idx_message_sender_type
ON message(sender_type, sender_id);
```

### Success Metrics
- Room listing: < 10 queries per request
- Message enrichment: O(1) lookup per message
- P95 latency for `/conversations/rooms`: < 200ms

---

## PERF-002: Caching Infrastructure Enhancement

**Status:** Not Started
**Priority:** High
**Estimated Effort:** 24 hours

### Current State

LaborForge has comprehensive caching infrastructure:
- Redis for distributed cache
- In-memory LRU for single-container access
- Graph caching for LangGraph instances
- Prompt caching for compiled prompts
- Tool discovery caching

### Critical Issues

#### Cache Stampede Risk
**File:** `modules/api/agents.py:410-426`

No distributed lock for cache miss → simultaneous refills by multiple workers.

**Fix:**
```python
# Add Redis SETNX lock pattern
lock_key = f"lock:agent_list:{ecosystem_id}"
acquired = redis_client.set(lock_key, "1", nx=True, ex=30)
if not acquired:
    # Wait for other worker to populate cache
    await asyncio.sleep(0.1)
    return cache_manager.get_json(cache_key)
```

#### Missing Cache Layers

| Data | Current | Recommended TTL |
|------|---------|-----------------|
| Cascading config values | Not cached | 900s (15 min) |
| User membership checks | Not cached | 600s (10 min) |
| Ecosystem settings | Partial (preheat only) | 1800s (30 min) |

#### Short Tool Cache TTL
**File:** `modules/tools/tool_cache.py:48`

```python
AGENT_MCP_TOOLS_TTL = 60  # Too short - causes frequent rediscovery
```

**Recommendation:** Increase to 900 seconds (15 minutes).

### Remediation Plan

**Phase 1: Add Distributed Locks (4h)**
- Implement SETNX pattern for agent list cache
- Add lock to provider capability detection
- Use lock TTL = 90% of cache TTL

**Phase 2: Cache Missing Data (8h)**
- Add cache layer to `CascadingConfigManager.get_setting()`
- Cache `UserEcosystemMembership` queries
- Add on-demand caching to ontology lookups

**Phase 3: Fix Cache Invalidation (8h)**
- Delete legacy keys on write-through migration
- Wrap split invalidation in try-finally
- Add invalidation hooks to ontology updates

**Phase 4: Implement Cache Warming (4h)**
- Extend `cache_preheater.py` for agent lists
- Add capability index warming on startup
- Pre-cache common RAG query patterns

### Success Metrics
- Cache hit ratio: > 90% for high-frequency data
- No cache stampede events in logs
- 15% reduction in database connection usage

---

## PERF-003: API Endpoint Optimization

**Status:** Not Started
**Priority:** High
**Estimated Effort:** 16 hours

### Critical Issues

#### Unbounded Result Sets
**Files:** `conversations.py:120`, `public.py:4435`, `celery_monitoring.py:1155`

```python
.limit(4000).all()  # Loads 4000 rows into memory
# Then Python-side filtering reduces to 50 items
```

**Impact:**
- Memory: 4KB-80MB per request depending on data size
- Latency: O(n) iteration over large result sets
- DB load: Full scans for offset-based pagination

#### Sync Queries in Async Endpoints
**File:** `modules/api/conversations.py:4004-4016`

```python
@router.post(...)
async def add_message_stream(...):
    conversation = db.query(Conversation).filter(...).first()  # Blocking
```

### Remediation Plan

**Phase 1: Reduce Result Limits (4h)**
- Change 4000-row limits to maximum needed (50-200)
- Apply filters at database level, not Python
- Add proper pagination parameters

**Phase 2: Implement Cursor-Based Pagination (8h)**
- Replace offset-based with cursor-based for large datasets
- Use indexed columns (created_at, id) for cursors
- Maintain backward compatibility with limit/offset

**Phase 3: Optimize Middleware (4h)**
- Move ecosystem lookup out of per-request middleware path
- Use header-only ecosystem ID resolution where possible
- Add caching for ecosystem slug resolution

### Pagination Pattern
```python
# Cursor-based pagination
@router.get("/conversations")
async def list_conversations(
    cursor: Optional[str] = None,
    limit: int = Query(default=50, le=100)
):
    query = db.query(Conversation)
    if cursor:
        cursor_data = decode_cursor(cursor)
        query = query.filter(Conversation.created_at < cursor_data["created_at"])

    results = query.order_by(Conversation.created_at.desc()).limit(limit + 1).all()

    has_more = len(results) > limit
    next_cursor = encode_cursor(results[-1]) if has_more else None

    return {"items": results[:limit], "next_cursor": next_cursor}
```

### Success Metrics
- P95 response time for list endpoints: < 100ms
- Memory usage per request: < 10MB
- No unbounded queries in production logs

---

## PERF-004: Celery Task Performance

**Status:** Not Started
**Priority:** Critical
**Estimated Effort:** 32 hours

### Current Configuration

| Setting | Current Value | Issue |
|---------|---------------|-------|
| Soft timeout | 30 minutes | Too long, blocks workers |
| Hard timeout | 31 minutes | Should be soft + 10% |
| Prefetch multiplier | 4 | Good |
| Worker max memory | 2GB | Good |

### Critical Issues

#### No Task Deduplication
**Impact:** Concurrent executions of same task corrupt data.

Tasks requiring locks:
- Memory extraction (15-minute interval)
- Dashboard snapshots (30-minute interval)
- Federation peer checks

**Fix:** Add Redis-based distributed locking:
```python
@celery_app.task(bind=True)
def extract_memories(self):
    lock = redis_client.lock(f"task:memory_extraction", timeout=900)
    if not lock.acquire(blocking=False):
        logger.info("Task already running, skipping")
        return
    try:
        # Task logic
    finally:
        lock.release()
```

#### Long-Running Tasks Block Workers
**Files:** `rag_tasks.py`, `dashboard_tasks.py`, `backup_tasks.py`

| Task | Current Timeout | Recommendation |
|------|-----------------|----------------|
| RAG document processing | 30 min | 10 min + chunking |
| Dashboard snapshots | 9 min | 2 min per batch |
| Backups | 55 min | 10 min per ecosystem |

#### Missing Connection Pool Safeguards
Tasks hold DB connections for entire duration (up to 30 min).

**Fix:** Refresh connection every 5 minutes:
```python
class LongRunningTask(DatabaseTask):
    def refresh_connection_if_needed(self):
        if time.time() - self._connection_start > 300:  # 5 minutes
            self.db.close()
            self._db = None
            self._connection_start = time.time()
```

### Remediation Plan

**Phase 1: Add Task Deduplication (4h)**
- Implement Redis locks for periodic tasks
- Lock TTL = 90% of task interval
- Add logging for skip events

**Phase 2: Reduce Global Timeout (2h)**
- Change soft_limit: 1800s → 300s
- Change hard_limit: 1860s → 360s
- Override for specific long tasks only

**Phase 3: Chunk Long-Running Tasks (12h)**
- RAG: Process 10MB chunks, 5-min timeout per chunk
- Dashboard: Batch 10 ecosystems, 2-min per batch
- Backups: Per-ecosystem tasks, 10-min each

**Phase 4: Add Connection Safeguards (6h)**
- Refresh connections every 5 minutes
- Add connection timeout warnings
- Implement proper session cleanup

**Phase 5: Implement Dead Letter Queue (8h)**
- Route failed tasks to `failed_tasks` queue
- Add admin UI for inspection/retry
- Track failure patterns for monitoring

### Schedule Optimization

Current bottlenecks:
- Every hour (:00): 12 tasks collide
- Every 5 minutes: 9 tasks compete

**Recommendation:** Add 30-second jitter to spread load:
```python
schedule = crontab(minute='*/5', second=random.randint(0, 30))
```

### Success Metrics
- No task runs longer than configured timeout
- Zero duplicate task executions
- Worker utilization: 70-85% (not starved)
- DB connection pool: < 80% utilization

---

## PERF-005: LLM/MCP Call Efficiency

**Status:** Not Started
**Priority:** High
**Estimated Effort:** 24 hours

### Current Architecture

- **Prompt caching:** Implemented (in-memory LRU + optional Redis)
- **Response caching:** Not implemented
- **Tool caching:** 60-second TTL (too short)
- **Tool execution:** Sequential only

### Critical Issues

#### Sequential Tool Execution
**File:** `modules/conversations/graph_factory.py:245`

```python
result = tool_node.invoke(state)  # All tools run sequentially
```

**Impact:** 3 independent tools = 3x latency instead of 1x.

**Fix:** Wrap ToolNode with parallel execution:
```python
async def execute_tools_parallel(tools: List[ToolCall]) -> List[ToolResult]:
    # Group independent tools
    independent = classify_independent_tools(tools)
    results = await asyncio.gather(*[
        execute_tool(tool) for tool in independent
    ])
    return results
```

#### Short Tool Cache TTL
**File:** `modules/tools/tool_cache.py:48`

```python
AGENT_MCP_TOOLS_TTL = 60  # Causes rediscovery every minute
```

**Recommendation:** Increase to 900 seconds.

#### Tool Discovery Loops
**File:** `modules/conversations/graph_factory.py:225-243`

Agents get stuck calling `list_available_tools` 6+ times.

**Fix:** Add circuit breaker:
```python
if discovery_call_count >= 3:
    # Inject tool list directly, bypass discovery
    state["available_tools"] = get_cached_tools(agent_id)
    logger.warning("Circuit breaker: Injected cached tool list")
```

#### No Pre-Call Cost Estimation
Cost computed after LLM execution, not before.

**Fix:** Add budget check before LLM call:
```python
estimated_tokens = estimate_prompt_tokens(messages)
if not token_budget_service.can_spend(agent_id, estimated_tokens):
    raise TokenBudgetExceeded("Agent over token budget")
```

### Remediation Plan

**Phase 1: Extend Tool Cache TTL (1h)**
- Increase from 60s to 900s (15 min)
- Add explicit invalidation on tool changes
- Monitor cache hit ratio

**Phase 2: Implement Parallel Tool Execution (8h)**
- Create custom ToolNode wrapper
- Classify independent vs dependent tools
- Use asyncio.gather for parallel execution

**Phase 3: Add Discovery Circuit Breaker (4h)**
- Track discovery calls per conversation
- Inject cached tools after 3 calls
- Log circuit breaker activations

**Phase 4: Implement Pre-Call Cost Check (8h)**
- Estimate tokens before LLM call
- Check against token budget
- Reject if over budget with clear error

**Phase 5: Add Response Caching (3h)**
- Cache LLM responses by (ecosystem_id, agent_id, input_hash)
- TTL: 30 minutes for deterministic prompts
- Skip caching for conversational contexts

### Token Usage Optimization

Current token budget system (16 sections):

| Section | Budget | Protected |
|---------|--------|-----------|
| Modality/Alerts | 1500 | Yes |
| System/Ecosystem | ~4000 | Truncatable |
| Tools | 2000 | Truncatable |
| Instructions | ~3000 | Truncatable |
| History | ~2000 | Truncatable |

**Optimization opportunities:**
1. Implement semantic tool selection earlier (before prompt build)
2. Add conversation history summarization for long chats
3. Cache tool descriptions separately from schemas

### Success Metrics
- Tool cache hit ratio: > 95%
- Tool discovery calls per conversation: < 2
- Parallel tool execution: 40% latency reduction
- Pre-call budget rejections logged: < 1% of requests

---

## Implementation Priority Matrix

### Phase 1: Critical Fixes (Week 1-2)

| Item | Effort | Impact | Owner |
|------|--------|--------|-------|
| PERF-001: Fix N+1 in room listing | 4h | High | Backend |
| PERF-004: Add task deduplication | 4h | Critical | Backend |
| PERF-004: Reduce global task timeout | 2h | High | DevOps |
| PERF-005: Extend tool cache TTL | 1h | Medium | Backend |

### Phase 2: High-Impact Optimizations (Week 3-4)

| Item | Effort | Impact | Owner |
|------|--------|--------|-------|
| PERF-002: Add distributed cache locks | 4h | High | Backend |
| PERF-001: Batch sender lookups | 4h | Medium | Backend |
| PERF-003: Reduce result set limits | 4h | Medium | Backend |
| PERF-005: Add discovery circuit breaker | 4h | Medium | Backend |

### Phase 3: Architecture Improvements (Week 5-8)

| Item | Effort | Impact | Owner |
|------|--------|--------|-------|
| PERF-004: Chunk long-running tasks | 12h | High | Backend |
| PERF-005: Parallel tool execution | 8h | High | Backend |
| PERF-003: Cursor-based pagination | 8h | Medium | Backend |
| PERF-002: Cache missing data layers | 8h | Medium | Backend |

### Phase 4: Monitoring & Refinement (Ongoing)

| Item | Effort | Impact | Owner |
|------|--------|--------|-------|
| PERF-004: Dead letter queue | 8h | Medium | Backend |
| PERF-005: Pre-call cost check | 8h | Medium | Backend |
| Performance telemetry | 6h | Low | DevOps |
| Load testing suite | 8h | Medium | QA |

---

## Monitoring Setup

### Key Performance Indicators

```yaml
# Database Performance
db.query.duration_p95:
  target: < 50ms
  alert: > 200ms

db.connection_pool.utilization:
  target: < 70%
  alert: > 85%

# Cache Performance
cache.hit_ratio:
  target: > 90%
  alert: < 75%

cache.stampede_events:
  target: 0
  alert: > 0

# API Performance
api.response_time_p95:
  target: < 200ms
  alert: > 500ms

api.unbounded_query_count:
  target: 0
  alert: > 0

# Celery Performance
celery.task.duration_p95:
  target: < 60s
  alert: > 300s

celery.task.duplicate_executions:
  target: 0
  alert: > 0

celery.worker.pool_exhaustion:
  target: 0
  alert: > 0

# LLM/MCP Performance
llm.tool_cache.hit_ratio:
  target: > 95%
  alert: < 80%

llm.discovery_loops:
  target: 0
  alert: > 5/hour

llm.parallel_tool.latency_reduction:
  target: > 30%
  measure: baseline comparison
```

### Recommended Dashboards

1. **Database Performance Dashboard**
   - Query duration histogram
   - Connection pool status
   - Slow query log

2. **Cache Effectiveness Dashboard**
   - Hit/miss ratio by cache type
   - Stampede events timeline
   - Memory usage trends

3. **API Latency Dashboard**
   - Response time by endpoint
   - Error rate trends
   - Throughput over time

4. **Celery Task Dashboard**
   - Task duration distribution
   - Queue depth over time
   - Worker utilization

5. **LLM Cost Dashboard**
   - Token usage by agent/ecosystem
   - Cost per conversation
   - Discovery loop frequency

---

## Testing Strategy

### Load Test Scenarios

1. **Concurrent Room Listing**
   - 100 concurrent users requesting `/conversations/rooms`
   - Expected: < 200ms P95, no N+1 queries

2. **Cache Stampede Simulation**
   - Clear cache, then 50 concurrent cache misses
   - Expected: Single DB query, 49 cache hits

3. **Long-Running Task Competition**
   - 10 RAG tasks + 5 backup tasks simultaneously
   - Expected: No worker starvation, proper timeouts

4. **Tool Discovery Stress Test**
   - Agent with 100+ tools, rapid conversation
   - Expected: < 2 discovery calls, cache hits

### Integration Tests

```python
# Test N+1 query fix
def test_room_listing_query_count(db_session):
    with count_queries() as counter:
        response = client.get("/conversations/rooms?limit=50")
    assert counter.query_count < 10, f"Expected <10 queries, got {counter.query_count}"

# Test cache stampede prevention
def test_no_cache_stampede(redis_client):
    redis_client.delete("api:agents:v1:list:*")
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        futures = [executor.submit(get_agent_list) for _ in range(10)]
    # Check only 1 DB query occurred
    assert db_query_count() == 1

# Test task deduplication
def test_task_dedup():
    task1 = extract_memories.delay()
    task2 = extract_memories.delay()
    assert task1.status == "SUCCESS"
    assert task2.status == "SKIPPED"
```

---

## Related Documentation

- [Security Roadmap](../security/SECURITY_ROADMAP.md) - Security hardening initiatives
- [Capability-Based Tool Surfacing](../architecture/CAPABILITY_BASED_TOOL_SURFACING.md) - Tool discovery system
- [Job Assignment System](../architecture/JOB_ASSIGNMENT_SYSTEM.md) - Background task architecture

---

## Changelog

| Date | Version | Changes |
|------|---------|---------|
| 2026-03-07 | 1.0 | Initial performance audit and roadmap |
