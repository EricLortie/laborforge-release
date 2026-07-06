# Dashboard & Analytics Enhancement Plan

**Status**: 📋 Planning Phase  
**Created**: 2025-11-08  
**Related**: `DASHBOARD_ANALYTICS_REDESIGN.md` (v0.32.0)

---

## Overview

The v0.32.0 dashboard redesign established a solid foundation with modular architecture and scope-aware data fetching. However, **significant operational data** is being tracked but not surfaced in the UI. This document outlines the **missing data sources** and implementation plan to create a truly comprehensive command center.

---

## Current Gaps

### 1. LangGraph Workflow Execution Data ❌

**Data Source**: `langgraph_workflows`, `workflow_executions`, `workflow_node_executions` tables

**What's Tracked**:
- Workflow executions (status, trigger_type, duration_ms, nodes_executed)
- Individual node executions (node_type, status, duration_ms, execution_order)
- Error tracking (error_message, error_node, retry_count)
- Performance metrics (started_at, completed_at, execution_trace)

**API Endpoints Available**:
- `GET /api/workflows/{workflow_id}/executions` - List executions
- `GET /api/workflows/{workflow_id}/executions/{execution_id}` - Execution details
- `GET /api/workflows/{workflow_id}/executions/{execution_id}/nodes` - Node executions

**Missing**:
- ❌ Workflow execution metrics in dashboard
- ❌ Node-level performance analytics
- ❌ Workflow success/failure rates
- ❌ Trigger type breakdown (manual, scheduled, webhook, event)
- ❌ Slowest node identification
- ❌ Execution timeline visualizations

---

### 2. Tool Usage Analytics (Partially Integrated) ⚠️

**Data Source**: `tool_usage_analytics`, `tool_executions` tables

**What's Tracked**:
- Usage count, success count, error count
- Average response time (ms)
- Last used timestamp
- Voice-specific metrics (voice_type, audio_duration_ms, audio_size_bytes)

**API Endpoints Available**:
- `GET /api/analytics/tools/summary` - Performance summary
- `GET /api/analytics/tools/usage` - Detailed usage analytics
- `GET /api/analytics/agents/{agent_id}/tools` - Agent-specific tool usage
- `POST /api/analytics/tools/track` - Track tool calls

**Currently Shown**:
- ✅ Basic tool analytics in expanded view
- ✅ Voice analytics (partial)

**Missing**:
- ❌ Tool usage heatmap (by time, ecosystem, agent)
- ❌ Tool success rate trends
- ❌ Tool performance comparison across agents
- ❌ Tool error pattern analysis
- ❌ Tool latency percentiles (p50, p95, p99)
- ❌ Tool cost attribution

---

### 3. Prometheus Metrics (Not Surfaced) ❌

**Data Source**: `modules/observability/metrics.py`

**What's Tracked**:
- **LLM Metrics**:
  - `lf_llm_requests_total` (by ecosystem, provider, model, status)
  - `lf_llm_latency_seconds` (histogram)
  - `lf_llm_tokens_used` (summary: prompt, completion, total)
  
- **Tool Metrics**:
  - `lf_tool_calls_total` (by ecosystem, tool_name, status)
  - `lf_tool_latency_seconds` (histogram)
  
- **Agent Metrics**:
  - `lf_agent_runs_total` (by ecosystem, status)
  - `lf_agent_latency_seconds` (histogram)

**Missing**:
- ❌ Real-time metrics dashboard
- ❌ Latency percentile charts
- ❌ Request rate trends
- ❌ Error rate spike detection
- ❌ Provider performance comparison
- ❌ Ecosystem-level metrics aggregation

---

### 4. Prompt Graph Executions ❌

**Data Source**: `prompt_graph_executions` table

**What's Tracked**:
- Execution ID, status (running, completed, failed, cancelled)
- Input/output data
- Performance metrics (start_time, end_time, execution_time_ms, tokens_used, cost)
- Error handling (error_message, error_details, stack_trace)
- Execution logs and node executions (JSON)

**Missing**:
- ❌ Prompt graph execution history
- ❌ Cost tracking per graph
- ❌ Token usage analytics
- ❌ Graph-level performance comparison
- ❌ Error rate tracking

---

### 5. Multi-Database Awareness (Critical) ⚠️

**Architecture**:
- **System Database**: Users, ecosystems, provider definitions
- **Ecosystem Databases**: Agents, conversations, tools, workflows, analytics
- **Per-Ecosystem Configuration**: Different database providers (PostgreSQL, MySQL, MongoDB, SQLite)
- **Cascading**: Ecosystems inherit from Ecosystem 1 (admin) unless configured

**Current Issue**:
- ⚠️ Dashboard queries may not respect database boundaries
- ⚠️ Analytics may miss ecosystem-specific databases
- ⚠️ No visibility into database health per ecosystem

**What's Needed**:
- Query system DB for: Users, ecosystem metadata, provider configs
- Query ecosystem DB for: Agents, conversations, workflows, tools, analytics
- Handle different database providers gracefully
- Show database health metrics per ecosystem

---

### 6. Agent Metrics (Planned but Not Implemented) ❓

**Planned Tables** (from `docs/development/langgraph-migration/database-changes.md`):
- `agent_metrics` - Daily aggregates (total_requests, success/failure counts, avg_response_time, p95_response_time, tool_execution_count, memory_usage_mb)
- `agent_metrics_hourly` - Hourly metrics for detailed analysis

**Status**: 
- ❓ Tables may not exist in current schema
- ❓ If implemented, no API endpoints or UI integration

**If Exists**:
- Need API endpoints to query metrics
- Need aggregation for dashboard display

**If Not Exists**:
- Decide whether to implement or rely on Prometheus metrics
- Prometheus may be sufficient for real-time metrics

---

## Implementation Plan

### Phase 1: Workflow Analytics ⭐

**Backend**:
1. Create `/api/analytics/workflows` endpoint
   - Aggregate executions by status, trigger type, time range
   - Calculate success rate, avg duration, error rate
   - Return top failing workflows, slowest nodes

2. Create `/api/analytics/workflow-nodes` endpoint
   - Aggregate node executions by node type
   - Identify bottleneck nodes
   - Calculate node success rates

**Frontend**:
1. Add workflow section to `DashboardView` (expanded mode)
   - Metrics cards: Total executions, success rate, avg duration
   - Status distribution chart (pie/donut)
   - Trigger type breakdown (bar chart)
   
2. Add workflow section to `AnalyticsView`
   - Execution timeline (line chart over time)
   - Node performance table (sortable)
   - Waterfall chart for recent executions
   - Slowest nodes leaderboard

**Priority**: HIGH (workflows are a core feature)

---

### Phase 2: Enhanced Tool Analytics ⭐

**Backend**:
1. Enhance `/api/analytics/tools/*` endpoints
   - Add time-series data (hourly/daily aggregates)
   - Add percentile calculations (p50, p95, p99)
   - Add cost attribution per tool
   - Add error pattern analysis

**Frontend**:
1. Enhance tool section in `AnalyticsView`
   - Tool usage heatmap (time x ecosystem/agent)
   - Success rate trend chart
   - Latency percentile chart
   - Tool comparison table (sortable by metrics)
   
2. Add tool section to `DashboardView`
   - Top 5 most-used tools
   - Tool error rate (last 24h)
   - Tool latency (avg vs p95)

**Priority**: HIGH (tool usage is critical operational data)

---

### Phase 3: Prometheus Metrics Integration ⭐

**Backend**:
1. Create `/api/metrics/query` endpoint
   - Query Prometheus metrics
   - Aggregate by ecosystem, time range
   - Return dashboard-friendly format

2. Consider Prometheus exporter
   - If Prometheus not deployed, use in-memory aggregation
   - Export metrics from `modules/observability/metrics.py`

**Frontend**:
1. Add metrics section to `DashboardView` (superuser only)
   - Real-time request rate (last 1h)
   - LLM latency chart (p50, p95, p99)
   - Tool call rate chart
   - Agent run latency chart
   
2. Add metrics section to `AnalyticsView`
   - Provider performance comparison
   - Model performance comparison
   - Error rate trends
   - Token usage trends

**Priority**: MEDIUM (real-time ops monitoring)

---

### Phase 4: Multi-Database Query Strategy 🔴

**Backend**:
1. Audit all analytics queries
   - Identify which queries need system DB
   - Identify which queries need ecosystem DB
   
2. Implement database-aware query layer
   - Use `DatabaseProviderFactory.get_provider(ecosystem_id, db)` for ecosystem queries
   - Use system DB session for user/ecosystem metadata queries
   - Handle different database providers gracefully
   
3. Add database health endpoint
   - `/api/admin/database-health` (per ecosystem)
   - Connection status, latency, active queries

**Frontend**:
1. Add database health to `DashboardView` (superuser only)
   - Database status per ecosystem (color-coded)
   - Connection latency chart
   - Database provider distribution
   
2. Handle multi-database loading states
   - Show loading indicators per ecosystem
   - Handle errors gracefully when ecosystem DB unavailable

**Priority**: CRITICAL (correctness, data integrity)

---

### Phase 5: Prompt Graph Analytics

**Backend**:
1. Create `/api/analytics/prompt-graphs` endpoint
   - Aggregate executions by graph, status, time
   - Calculate cost per graph
   - Token usage analytics
   
**Frontend**:
1. Add prompt graph section to `AnalyticsView`
   - Execution history table
   - Cost tracking chart
   - Token usage trends
   - Error rate per graph

**Priority**: LOW (if prompt graphs are actively used)

---

### Phase 6: Agent Metrics Implementation

**Decision Point**: 
- ✅ **Option A**: Use Prometheus metrics (already implemented)
- ❌ **Option B**: Implement `agent_metrics` tables

**If Option A** (Recommended):
- Query Prometheus for agent run counts, latency, error rates
- Display in dashboard via `/api/metrics/query` endpoint

**If Option B**:
- Implement `agent_metrics` and `agent_metrics_hourly` tables
- Create aggregation service (daily cron job)
- Create API endpoints
- Display in dashboard

**Priority**: LOW (Prometheus metrics may be sufficient)

---

## Architecture Considerations

### Data Fetching Strategy

**Current** (`useDashboardData`, `useAnalyticsData`):
```typescript
// Parallel fetching with React Query
const [stats, costs, growth, ...] = await Promise.all([
  getPlatformStats(),
  getPlatformCosts(timeRange),
  getPlatformGrowthTrends(timeRange),
  // ... more API calls
])
```

**Enhanced**:
```typescript
// Add workflow, tool, metrics queries
const [stats, costs, workflows, tools, metrics, ...] = await Promise.all([
  getPlatformStats(),
  getPlatformCosts(timeRange),
  getWorkflowAnalytics(timeRange), // NEW
  getToolAnalytics(timeRange),      // NEW
  getPrometheusMetrics(timeRange),  // NEW
  // ... existing calls
])
```

### Database Query Pattern

**System Database** (PostgreSQL, always same):
```python
# User, ecosystem metadata, provider configs
db.query(User).filter(...).all()
db.query(Ecosystem).filter(...).all()
db.query(DatabaseProvider).filter(...).all()
```

**Ecosystem Database** (PostgreSQL/MySQL/MongoDB, per-ecosystem):
```python
from modules.providers.database.factory import DatabaseProviderFactory

# Get ecosystem-specific database connection
provider = DatabaseProviderFactory.get_provider(ecosystem_id, db)
if provider:
    ecosystem_db = provider.get_session()
    # Query ecosystem-specific data
    ecosystem_db.query(Agent).filter(...).all()
    ecosystem_db.query(WorkflowExecution).filter(...).all()
```

### Performance Optimization

1. **Caching**:
   - React Query: 30s `staleTime` (already implemented)
   - Backend: Consider Redis caching for expensive aggregations
   
2. **Pagination**:
   - Workflow executions: Paginate by default (limit=50)
   - Tool usage: Paginate by default (limit=100)
   
3. **Aggregation**:
   - Pre-aggregate metrics (hourly/daily)
   - Use database indexes on timestamp columns
   - Consider materialized views for complex queries

---

## API Endpoints to Implement

### Workflow Analytics
```
GET /api/analytics/workflows/summary
  ?ecosystem_id=1
  &time_range=7d
  →  { total_executions, success_rate, avg_duration_ms, ... }

GET /api/analytics/workflows/executions
  ?ecosystem_id=1
  &time_range=7d
  &status=failed
  →  [ { workflow_id, execution_id, status, duration_ms, ... } ]

GET /api/analytics/workflows/nodes
  ?ecosystem_id=1
  &time_range=7d
  →  [ { node_type, execution_count, avg_duration_ms, success_rate, ... } ]
```

### Enhanced Tool Analytics
```
GET /api/analytics/tools/timeseries
  ?ecosystem_id=1
  &time_range=7d
  &granularity=hourly
  →  [ { timestamp, tool_id, usage_count, success_rate, ... } ]

GET /api/analytics/tools/comparison
  ?ecosystem_id=1
  &time_range=7d
  →  [ { tool_id, usage_count, success_rate, latency_p50, latency_p95, ... } ]
```

### Prometheus Metrics
```
GET /api/metrics/query
  ?metric=lf_llm_requests_total
  &ecosystem_id=1
  &time_range=1h
  →  { values: [ { timestamp, value } ], labels: { ... } }

GET /api/metrics/aggregate
  ?metrics=lf_llm_latency_seconds,lf_tool_latency_seconds
  &ecosystem_id=1
  &time_range=24h
  →  { llm_latency_p50, llm_latency_p95, tool_latency_p50, ... }
```

### Database Health
```
GET /api/admin/database-health
  ?ecosystem_id=1
  →  { status, provider_name, connection_latency_ms, active_connections, ... }

GET /api/admin/database-health/all
  →  [ { ecosystem_id, status, provider_name, ... } ]
```

---

## Frontend Components to Create

### Workflow Section
```
frontend/src/features/analytics/components/
  - WorkflowExecutionChart.tsx (timeline, status distribution)
  - WorkflowNodePerformanceTable.tsx (sortable table)
  - WorkflowExecutionWaterfall.tsx (execution trace visualization)
```

### Tool Section Enhancement
```
frontend/src/features/analytics/components/
  - ToolUsageHeatmap.tsx (time x ecosystem/agent)
  - ToolLatencyChart.tsx (percentile chart)
  - ToolComparisonTable.tsx (sortable, filterable)
```

### Metrics Section
```
frontend/src/features/dashboard/components/
  - PrometheusMetricsPanel.tsx (real-time metrics)
  - LatencyPercentileChart.tsx (p50/p95/p99)
  - RequestRateChart.tsx (requests/sec)
```

### Database Health Section
```
frontend/src/features/dashboard/components/
  - DatabaseHealthPanel.tsx (ecosystem database status)
  - DatabaseLatencyChart.tsx (connection latency)
```

---

## Success Criteria

### Metrics Coverage
- ✅ Workflow executions visible (status, duration, success rate)
- ✅ Node-level performance analytics
- ✅ Tool usage trends (by time, ecosystem, agent)
- ✅ Tool latency percentiles (p50, p95, p99)
- ✅ Prometheus metrics integration (LLM, tool, agent)
- ✅ Database health monitoring per ecosystem
- ✅ Multi-database query logic implemented

### User Experience
- ✅ Command center shows **all** operational data
- ✅ Superusers see platform-wide metrics
- ✅ Ecosystem admins see tenant-specific metrics
- ✅ Density modes work (summary vs expanded)
- ✅ Time range filters apply to all sections
- ✅ Loading states graceful (partial data OK)
- ✅ Error states informative (show what failed)

### Performance
- ✅ Dashboard loads < 2s (with caching)
- ✅ Analytics loads < 3s (with caching)
- ✅ No N+1 queries
- ✅ Paginated results for large datasets
- ✅ React Query caching effective

---

## Migration Notes

### Backward Compatibility
- All existing dashboard/analytics functionality preserved
- New sections added incrementally
- Graceful degradation if data unavailable

### Database Schema
- No schema changes required (data already tracked)
- May add indexes for performance
- May add materialized views for aggregations

### Configuration
- Prometheus metrics optional (degrade gracefully)
- Multi-database optional (default to system DB)
- All new sections have feature flags

---

## Next Steps

1. **Review this document** with team
2. **Prioritize phases** (recommend: Phase 4 → Phase 1 → Phase 2 → Phase 3)
3. **Create feature branch** (`feature/dashboard-analytics-enhancement`)
4. **Implement Phase 4** (multi-database awareness) FIRST (critical for correctness)
5. **Implement Phase 1** (workflow analytics) SECOND (high user value)
6. **Iterate through remaining phases**

---

## Related Documentation

- `docs/features/DASHBOARD_ANALYTICS_REDESIGN.md` - v0.32.0 redesign summary
- `docs/features/langgraph-workflows/` - Workflow system architecture
- `docs/architecture/MULTI_TENANCY_AND_DYNAMIC_CONFIG.md` - Multi-database architecture
- `docs/features/MULTI_DATABASE_ARCHITECTURE.md` - Database provider system
- `modules/observability/metrics.py` - Prometheus metrics implementation
- `modules/analytics/tool_analytics.py` - Tool analytics service

---

**Version**: 1.0.0  
**Last Updated**: 2025-11-08  
**Status**: 📋 Planning Complete, Ready for Implementation

