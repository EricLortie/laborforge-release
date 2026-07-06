# Dashboard Metrics Roadmap (Future Work)

**Purpose**: Capture high-value dashboard metric ideas for future iterations, split by **platform** vs **ecosystem** scope.  
**Context**: The LaborForge dashboard reads from **pre-computed snapshots** (scheduled task output) rather than live queries. Any new metric requires:

- **Backend**: Add metric computation to `modules/services/dashboard_snapshot_service.py` (snapshot generator)
- **Scheduler**: Ensure the seeded dashboard snapshot task continues to run (`modules/seed_dashboard_snapshot_task.py`)
- **Frontend**: Surface fields from `dashboard_data` (v2 uses `counts` + `activityByWindow`/`costsByWindow`)

## Legend

- **(P0 – activity-critical)**: Strong signal about usage, throughput, reliability, or operational health.
- **(P1 – high value)**: Strong product/ops value; next tier after P0.
- **(P2 – nice)**: Useful but not required for core visibility.

---

## Platform Dashboard – Candidate Metrics

### Usage & Engagement

- **DAU / WAU / MAU (users)** *(P0)*: Active users in 1d/7d/30d windows.
- **Active ecosystems (windowed)** *(P0)*: Ecosystems with any activity in the window.
- **New users (windowed)** *(P1)*: Registrations in range.
- **Returning users (windowed)** *(P1)*: Users active in current + previous window (retention proxy).
- **Sessions/day + median session duration** *(P2)*: If session tracking is reliable.

### Conversations & Messaging

- **Conversations created (windowed)** *(P0)*
- **Messages sent (windowed)** *(P0)*
- **Agent turns executed (windowed)** *(P0)*: More meaningful than raw message count if tracked.
- **Error rate (windowed)** *(P0)*: % of turns/messages ending in error.
- **Rate-limit count (windowed)** *(P0)*: Count of confirmed HTTP 429s.
- **Latency p50 / p95 (windowed)** *(P0)*: Response-time distribution, not just averages.
- **Tool-call density** *(P1)*: Avg tool calls per conversation/turn.

### Agents

- **Active agents (windowed)** *(P0)*: Agents that produced output or ran workflows in range.
- **Utilization distribution** *(P1)*: Top N agents by turns/messages/tool calls + count of “inactive” agents.
- **Agent failure rate** *(P1)*: Errors per agent in range.
- **Cost concentration** *(P1)*: Spend concentration by agent (known cost).
- **Provider distribution** *(P2)*: Share of activity by provider (no model hardcoding).

### Workflows & Tasks

- **Workflow executions (windowed) + success rate** *(P0)*
- **Task backlog counts** *(P0)*: pending/queued/running/failed.
- **Oldest pending age** *(P0)*: One of the strongest “system is stuck” signals.
- **Retry churn** *(P1)*: retries per window, % tasks retried.
- **Time-to-complete p50/p95** *(P1)* for tasks and/or workflow executions.
- **Failure taxonomy** *(P1)*: top error categories (validation/connection/provider/internal).

### MCP Health (Tool Availability)

- **Servers healthy / degraded / down** *(P0)*
- **Tool discovery failures (windowed)** *(P0)*
- **Per-server tool count vs expected minimum** *(P0)*: highlight regressions like “only health_check discovered.”
- **Most-used MCP tools (windowed)** *(P1)* + error rate per tool.
- **Agent manifest completeness** *(P1)*: % agents meeting minimum tool requirements (coarse signal).

### RAG / Vector Pipeline

- **Vectorization status distribution** *(P0)*: pending/queued/processing/completed/failed/not_eligible.
- **Aging buckets** *(P0)*: pending > 1h / 6h / 24h.
- **Vectorization throughput (windowed)** *(P1)*: documents processed per window.
- **Failure reasons (top N)** *(P1)*: categorize vector errors.
- **Search usage (windowed)** *(P2)*: vector searches per window; “0-result rate.”

### Storage

- **Uploads (windowed) + bytes uploaded** *(P1)*
- **Storage growth rate** *(P2)*: bytes/day.
- **Orphan detection** *(P1)*: content rows without files (or vice versa).
- **Provider error rate** *(P2)*: storage provider errors per window (if tracked).

### Social (Platform-wide)

- **Active posters (windowed)** *(P1)*: distinct authors posting in range.
- **Visibility mix** *(P2)*: public vs ecosystem vs private distribution.
- **Engagement ratios** *(P2)*: reactions per post, comments per post.

### Reliability / Platform Health

- **API 5xx rate (windowed)** *(P0)*, ideally by endpoint group (public/discover vs internal).
- **Worker health** *(P1)*: queue depth by queue, worker online count.
- **Scheduler health** *(P1)*: “snapshot last ran X minutes ago”, missed-run detection.
- **DB health** *(P2)*: connection saturation, slow query count (if available).

### Security / Integrity

- **Schema/migration status** *(P1)*: “DB up-to-date” boolean and/or last migration head (esp. dev).
- **Recent integrity report summary** *(P1)*: surface pass/warn/fail counts and last run age.

---

## Ecosystem Dashboard – Candidate Metrics

Ecosystem scope should focus on **tenant activity + health** and avoid features not enabled in a given ecosystem (e.g., social).

### Usage & Engagement

- **Active members (windowed)** *(P0)*
- **New members/invites (windowed)** *(P1)*
- **Returning members (retention proxy)** *(P2)*

### Conversations & Messaging

- **Conversations created (windowed)** *(P0)*
- **Messages sent (windowed)** *(P0)*
- **Error + rate-limit counts (windowed)** *(P0)*
- **Latency p50/p95 (windowed)** *(P0)*

### Agents

- **Active agents (windowed)** *(P0)*
- **Top agents by activity** *(P1)* (turns/tool calls)
- **Agent errors (top N)** *(P1)*

### Workflows & Tasks

- **Backlog + oldest pending age** *(P0)*
- **Workflow executions + success rate** *(P0)*
- **Time-to-complete p50/p95** *(P1)*

### Content & RAG Pipeline

- **Uploads (windowed) + bytes** *(P0/P1 depending on product focus)*
- **Vectorization status + aging buckets** *(P0)*
- **Search usage (windowed)** *(P2)*

### MCP Health

- **Servers healthy/degraded** *(P0)* for servers used by that ecosystem.
- **Top MCP tools + error rate** *(P1)*

### Conditional (only if enabled/configured)

- **Email integration** *(P1)*: inbound/outbound counts, failures, last poll/webhook time.
- **Social** *(P2)*: only if ecosystem has discoverability + posting enabled.
- **Public discoverability** *(P2)*: visitor counts/views, public content/posts.

---

## Recommended Implementation Order

- **P0**: backlog + aging, error/rate-limit counts, p95 latency, MCP degraded/down, vector pending/failed aging
- **P1**: DAU/WAU, active agents, workflow success rate, upload throughput, tool-call density
- **P2**: retention proxy, engagement ratios, visibility splits, deeper cost attribution

---

## Notes / Constraints

- Avoid hardcoding provider/model names; use dynamic config and aggregated categories.
- Prefer **additive** changes to snapshot schema (e.g., `dashboard_data.counts.*`) to avoid breaking older UIs.
- Any new windowed metric should be added under the v2 envelope (`activityByWindow`, `costsByWindow`, etc.).


