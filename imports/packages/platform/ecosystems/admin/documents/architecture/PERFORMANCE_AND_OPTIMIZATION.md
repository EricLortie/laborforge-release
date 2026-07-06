# Performance and Optimization Guide

## System Performance and Tuning

**Version**: 2.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

Performance characteristics, bottlenecks, and optimization strategies for diagnosing issues and tuning system behavior.

---

## Token Management

### Budget Allocation (8k context)

| Component | Tokens |
|-----------|--------|
| System prompt | 800 |
| Ecosystem prompt | 600 |
| Agent instructions | 3,000 |
| Memory context | 500 |
| Tool descriptions | 2,000 |
| Structured output | 400 |
| Buffer | 200 |
| **Response** | 500 |

Budget scales proportionally with context window size.

### Token Counting

| Method | Speed | Use Case |
|--------|-------|----------|
| tiktoken | ~1ms/1000 tokens | OpenAI/OpenRouter (accurate) |
| Char approx | ~0.1ms/1000 tokens | Other providers |

### Truncation Order

1. Oldest memories
2. Tool descriptions (summarized)
3. Agent instructions
4. System/ecosystem prompts (rarely)

---

## Database Performance

### Key Indexes

- `ecosystems.slug`, `agents.slug` (unique)
- `agents.ecosystem_id`, `conversations.agent_id`
- `conversations.thread_id`, `messages.conversation_id`
- `user_ecosystem_memberships(user_id, ecosystem_id)` (composite)

### Connection Pool

| Setting | Default |
|---------|---------|
| Pool size | 5 |
| Max overflow | 10 |
| Timeout | 30s |

**Tune based on concurrency**. Monitor pool usage under load.

### Query Patterns

- Use eager loading for relationships
- Avoid N+1 queries
- Paginate large result sets
- Cache frequently accessed data

---

## Caching

### Redis Cache

| Data | TTL |
|------|-----|
| Provider model lists | 30 min |
| Provider configs | 15 min |
| Capability data | 1 hour |
| Tool definitions | 1 hour |

**Performance**:
- Cache hit: ~1-5ms
- Cache miss: ~50-200ms

### In-Memory Fallback

Faster (~0.1ms) but not shared across containers. Use for small, frequently accessed data.

---

## Provider Latency

### LLM Providers

| Provider | Typical Latency |
|----------|-----------------|
| OpenAI | 500-2000ms |
| Anthropic | 800-3000ms |
| Google | 600-2500ms |
| OpenRouter | 500-2000ms |

**Optimization**: Streaming, provider caching, faster models for simple tasks.

### Vector Database

| Provider | Latency |
|----------|---------|
| ChromaDB (local) | 10-50ms |
| Qdrant (local) | 20-100ms |
| Pinecone (cloud) | 50-200ms |

**Optimization**: Local DB for low latency, batch embeddings, cache frequent queries.

### Storage

| Provider | Latency |
|----------|---------|
| Local | 1-10ms |
| S3/Azure Blob | 50-200ms |
| MinIO | 10-50ms |

---

## Streaming

### SSE (Server-Sent Events)

| Metric | Value |
|--------|-------|
| Initial connection | 50-100ms |
| First token | 200-500ms |
| Per-token | 10-50ms |

### WebSocket (Voice Mode)

| Metric | Value |
|--------|-------|
| Connection | 100-200ms |
| Audio chunk | 20-50ms |

---

## Task Scheduling

### Celery Beat

| Metric | Value |
|--------|-------|
| Task scheduling | 1-5ms |
| Cron parsing | 0.1-1ms |
| Redis broker | 5-20ms |

### Task Execution

| Type | Duration |
|------|----------|
| System tasks (RAG, memory) | 100ms-5s |
| Agent tasks | 500ms-30s |
| Ecosystem tasks | 100ms-10s |

---

## Memory Operations

| Operation | Latency |
|-----------|---------|
| Extraction | 200-1000ms/conversation |
| Consolidation | 500-2000ms/batch |
| Storage | 10-50ms/memory |
| Vector search | 35-170ms |

---

## Frontend

### React Query

| Setting | Value |
|---------|-------|
| Stale time | 5 min |
| Cache time | 30 min |
| Refetch on focus | Disabled |

### Optimization

- Batch API calls
- Pagination
- Debouncing
- Lazy loading

---

## Typical Response Times

### API Endpoints

| Endpoint | Latency |
|----------|---------|
| Agent list | 50-200ms |
| Conversation create | 100-300ms |
| Message stream (first token) | 200-500ms |
| Content upload | 100-500ms |
| Vector search | 50-200ms |

### Page Loads

| Page | Latency |
|------|---------|
| Dashboard | 500-1500ms |
| Chat | 300-1000ms |
| Agents | 400-1200ms |

---

## Scalability Limits (Estimated)

| Metric | Limit |
|--------|-------|
| Concurrent users | 100-500 |
| Conversations/sec | 10-50 |
| Tasks/sec | 20-100 |
| Vector searches/sec | 50-200 |

**Bottlenecks**: Database connections, provider rate limits, token counting, vector search.

---

## Optimization Strategies

### High-Level

1. **Cache** frequently accessed data
2. **Async** for I/O-bound operations
3. **Pool** database connections
4. **Batch** similar operations
5. **Lazy load** on demand
6. **Paginate** large results
7. **Compress** large payloads
8. **CDN** for static assets

### Provider-Specific

**LLM**: Streaming, instance caching, faster models, request queuing.

**Vector DB**: Local DB, batch embeddings, index optimization.

**Storage**: Local for dev, CDN for public, compression.

### Database

- Add indexes for frequent queries
- Eager loading for relationships
- Tune connection pool
- Monitor query plans

---

## Monitoring

### Key Metrics

- API response time (p50, p95, p99)
- Database query time
- Provider latency
- Cache hit rate
- Task execution time
- Memory/CPU usage

### Profiling

**Backend**: `cProfile`, PostgreSQL `EXPLAIN ANALYZE`

**Frontend**: React DevTools, Chrome Performance

---

## Debugging Checklist

1. Profile slow operations
2. Check database query plans (`EXPLAIN ANALYZE`)
3. Monitor cache hit rates
4. Review provider API latencies
5. Check container resources
