# Unified Event Backbone Architecture

## Executive Summary

**Key Finding from Audit:** LaborForge already has robust event infrastructure. Rather than creating a new `PlatformEvent` table, we **extend existing systems**:

- `AgentEvent` already has `parent_event_id`, `root_event_id`, `depth`, `trace_id`, `span_id`
- `EventAggregator` already normalizes from 10+ source tables
- `MonitoringEventBus` already handles real-time pub/sub with trace correlation

**Strategy:** Extend, don't duplicate.

---

## Problem Statement

LaborForge has multiple event systems that are partially connected:
- `MonitoringEventBus` - async in-memory with trace correlation
- `Timeline/AgentEvent` - DB-persisted, 17 categories, 60+ event types
- `EventAggregator` - Normalizes 10+ sources into AgentEvent
- `DegradationEvent` - Separate audit trail (NOT yet in EventAggregator)
- `LogEntry` - Structured logs with trace IDs
- `ActivityPub` - Federation inbox/outbox

**Gaps to Address:**
1. DegradationEvent not flowing into unified timeline
2. No MCP tools for agents to query event chains
3. No job for automated event analysis
4. Agent lifecycle events (enabled/disabled) not captured in timeline
5. Auditor agent lacks timeline analysis capabilities

---

## Design Goals

1. **Single Timeline** - All platform events in `agent_events` table
2. **Causal Chains** - Leverage existing `parent_event_id` / `root_event_id`
3. **Real-time + Historical** - MonitoringEventBus (live) + AgentEvent (stored)
4. **Multi-tenant** - Existing ecosystem_id scoping
5. **Agent-Queryable** - MCP tools for timeline analysis
6. **Job-Driven** - Event auditor job for pattern detection

---

## Current Infrastructure (What We Have)

### AgentEvent Model (`_models_core.py:10190`)

```python
class AgentEvent(Base):
    """Already has comprehensive fields for unified timeline"""
    __tablename__ = "agent_events"

    id = Column(BigInteger, primary_key=True)
    event_id = Column(UUID, unique=True, index=True)

    # Causality Chain (ALREADY EXISTS)
    parent_event_id = Column(UUID, ForeignKey("agent_events.event_id"), nullable=True)
    root_event_id = Column(UUID, index=True)
    depth = Column(Integer, default=0)

    # Multi-tenant (ALREADY EXISTS)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)

    # Classification (ALREADY EXISTS - 17 categories, 60+ types)
    category = Column(String(50), index=True)  # conversation, tool, system, social, etc.
    event_type = Column(String(100), index=True)  # message_sent, tool_invoked, etc.
    severity = Column(String(20), default="info")

    # Tracing (ALREADY EXISTS)
    trace_id = Column(String(32), index=True)
    span_id = Column(String(16))
    parent_span_id = Column(String(16))

    # Content
    title = Column(String(500))
    description = Column(Text)
    data = Column(JSONB, default={})

    timestamp = Column(TIMESTAMP(timezone=True), server_default=func.now(), index=True)
    duration_ms = Column(Integer)

    # Source tracking
    source_type = Column(String(50))
    source_id = Column(BigInteger)
```

**Existing Categories:** `conversation`, `tool`, `system`, `social`, `workflow`, `task`, `memory`, `content`, `federation`, `notification`, `error`, `metric`, `audit`, `agent`, `user`, `integration`, `search`

### EventAggregator (`modules/timeline/event_aggregator.py`)

**Already normalizes from:**
- `Message` → conversation events
- `ToolCall` → tool invocation events
- `TaskExecution` → task lifecycle events
- `Notification` → notification events
- `LogEntry` → system/error events
- `SocialPost` / `SocialComment` → social events
- `WorkflowExecution` → workflow events
- `ActivityPubActivity` → federation events

**Gap:** Does NOT yet aggregate:
- `DegradationEvent` → degradation/recovery events
- Agent lifecycle (enabled/disabled state changes)

### MonitoringEventBus (`modules/monitoring/event_bus.py`)

```python
class MonitoringEventBus:
    """Async singleton with 33 event types, trace correlation"""

    async def emit(self, event_type: MonitoringEventType, data: dict):
        # Auto-captures OpenTelemetry trace context
        # Fires to registered subscribers
```

**Event Types:** `AGENT_STARTED`, `AGENT_COMPLETED`, `TASK_STARTED`, `TASK_COMPLETED`, `TOOL_INVOKED`, `DEGRADATION_DETECTED`, `RECOVERY_COMPLETED`, etc.

---

## Implementation Plan (Extend, Don't Duplicate)

### Phase 1: Extend EventAggregator for Missing Sources

**Goal:** Get DegradationEvent and agent lifecycle into the unified timeline.

#### 1.1 Add DegradationEvent Aggregation

```python
# In modules/timeline/event_aggregator.py

def _aggregate_degradation_events(self, since: datetime, until: datetime, batch_size: int):
    """Normalize DegradationEvent into AgentEvent timeline"""
    events = self.db.query(DegradationEvent).filter(
        DegradationEvent.created_at >= since,
        DegradationEvent.created_at < until
    ).limit(batch_size).all()

    for de in events:
        # Map DegradationEvent to AgentEvent
        agent_event = AgentEvent(
            event_id=uuid4(),
            ecosystem_id=de.ecosystem_id,
            agent_id=de.entity_id if de.entity_type == 'agent' else None,
            category='degradation',
            event_type=f"degradation.{de.event_type}",  # threshold_exceeded, entity_disabled, etc.
            severity=self._degradation_severity(de.event_type),
            title=de.message,
            description=de.details,
            data={
                'entity_type': de.entity_type,
                'entity_id': de.entity_id,
                'metrics': de.metrics,
                'threshold': de.threshold,
                'actual_value': de.actual_value,
            },
            source_type='degradation_event',
            source_id=de.id,
            timestamp=de.created_at,
        )
        self.db.add(agent_event)
```

#### 1.2 Add Agent Lifecycle Events

Emit to MonitoringEventBus when agent state changes:

```python
# In modules/services/integrity_check_service.py or degradation_action_service.py

async def _disable_agent(self, agent: Agent, reason: str):
    agent.enabled = False
    self.db.commit()

    # Emit lifecycle event
    await self.event_bus.emit(
        MonitoringEventType.AGENT_LIFECYCLE,
        {
            'agent_id': agent.id,
            'ecosystem_id': agent.ecosystem_id,
            'action': 'disabled',
            'reason': reason,
            'previous_state': True,
        }
    )
```

### Phase 2: Add Timeline Capabilities to Taxonomy

**Goal:** Enable capability-based job matching for timeline analysis.

Add to `capability_taxonomy.yaml`:

```yaml
# Timeline operations - Event chain analysis and audit
timeline:
  query:
    description: "Query and filter timeline events"
    keywords: ["query_events", "search_timeline", "get_events", "timeline_search", "event_search"]

  analyze:
    description: "Analyze event patterns and anomalies"
    keywords: ["analyze_events", "detect_patterns", "find_anomalies", "event_analysis", "timeline_analysis"]

  correlate:
    description: "Trace causal chains and correlations"
    keywords: ["trace_chain", "get_event_chain", "correlate_events", "find_root_cause", "causal_analysis"]

  summarize:
    description: "Generate timeline summaries and reports"
    keywords: ["summarize_timeline", "timeline_report", "event_summary", "incident_report", "timeline_digest"]
```

### Phase 3: Create Event Auditor Job

**Goal:** Scheduled job for automated event analysis, assigned to Auditor agent via capability matching.

```yaml
# imports/packages/jobs/event-auditor/job.yaml
name: Event Auditor
slug: event-auditor
description: |
  Analyzes platform event streams for patterns, anomalies, and incidents.
  Generates timeline summaries and identifies recurring issues.

required_capabilities:
  - timeline.query
  - timeline.analyze
  - timeline.correlate
  - timeline.summarize
  - admin.diagnostics
  - admin.logs

schedule:
  type: cron
  cron: "0 */4 * * *"  # Every 4 hours

tool_policy:
  always_include:
    - get_event_chain
    - search_events
    - get_timeline_summary
    - analyze_event_patterns
    - get_recent_logs
    - get_degradation_events

instructions: |
  Analyze recent platform events for:
  1. Error chains - trace root causes
  2. Degradation patterns - recurring failures
  3. Recovery success rates
  4. Anomalous event sequences

  Generate a summary of findings. Flag any critical patterns
  that require human attention.

seed_assignments:
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.5
```

### Phase 4: Add MCP Tools for Timeline Access

**Goal:** Expose timeline analysis to agents via MCP.

#### 4.1 `get_event_chain` Tool

```yaml
name: get_event_chain
description: Trace the causal chain leading to an event
inputs:
  event_id: UUID of any event
  direction: "causes" | "effects" | "both"
  max_depth: int (default 10)
returns:
  chain: List of events from root to target (or target to effects)
  root_cause: The originating event
  summary: Human-readable narrative
```

**Implementation in `modules/mcp_servers/admin/tools/timeline_tools.py`:**

```python
async def get_event_chain(event_id: str, direction: str = "causes", max_depth: int = 10):
    """Trace causal chain using existing parent_event_id relationships"""
    event = db.query(AgentEvent).filter(AgentEvent.event_id == event_id).first()

    if direction == "causes":
        # Walk up parent_event_id chain
        chain = [event]
        current = event
        while current.parent_event_id and len(chain) < max_depth:
            parent = db.query(AgentEvent).filter(
                AgentEvent.event_id == current.parent_event_id
            ).first()
            if parent:
                chain.insert(0, parent)
                current = parent
            else:
                break
        return {"chain": chain, "root_cause": chain[0]}

    elif direction == "effects":
        # Walk down - find events where parent_event_id == this event
        effects = db.query(AgentEvent).filter(
            AgentEvent.root_event_id == event.root_event_id or event.event_id,
            AgentEvent.depth > event.depth
        ).order_by(AgentEvent.timestamp).limit(max_depth * 10).all()
        return {"chain": [event] + effects}
```

#### 4.2 `search_events` Tool

```yaml
name: search_events
description: Search platform events with filters
inputs:
  ecosystem_id: Optional filter
  category: Optional (degradation, conversation, tool, etc.)
  event_type: Optional (degradation.entity_disabled, tool.failed, etc.)
  agent_id: Optional
  severity: Optional (info, warning, error, critical)
  trace_id: Optional (correlate across request)
  since: Timestamp
  until: Timestamp
  limit: int
returns:
  events: List of matching events
  total_count: int
```

#### 4.3 `analyze_event_patterns` Tool

```yaml
name: analyze_event_patterns
description: Detect patterns and anomalies in event streams
inputs:
  ecosystem_id: Optional filter
  window_hours: int (default 24)
  min_occurrence: int (default 3)
returns:
  patterns:
    - pattern_type: "recurring_error" | "degradation_cascade" | "recovery_loop"
      event_types: [list of event types]
      occurrence_count: int
      affected_entities: [list]
      first_seen: timestamp
      last_seen: timestamp
```

### Phase 5: Extend Auditor Agent

**Goal:** Give Auditor explicit timeline analysis responsibilities.

Update `imports/packages/platform/ecosystems/admin/agents/auditor.yaml`:

```yaml
# Add to capabilities
capabilities:
  - timeline.query
  - timeline.analyze
  - timeline.correlate
  - timeline.summarize
  # ... existing capabilities

# Add to instructions
instructions: |
  # ... existing instructions ...

  ## Timeline Analysis

  You have access to the platform's unified event timeline. Use it to:

  1. **Root Cause Analysis** - When investigating failures, use `get_event_chain`
     to trace the causal chain back to the originating event.

  2. **Pattern Detection** - Run `analyze_event_patterns` to identify recurring
     issues, degradation cascades, or recovery loops.

  3. **Incident Correlation** - Use `trace_id` to correlate events across a
     single request or operation.

  4. **Event Queries** - Use `search_events` to filter timeline by category,
     severity, agent, or ecosystem.

  When creating incident reports, always include the relevant event chain
  to provide full context.
```

---

## Event Domains and Types (Extended)

### NEW Domain: `degradation`
| Event Type | Description |
|------------|-------------|
| `degradation.threshold_exceeded` | Metric crossed threshold |
| `degradation.entity_degraded` | Entity entered degraded state |
| `degradation.entity_disabled` | Entity fully disabled |
| `degradation.recovery_attempted` | Recovery check ran |
| `degradation.recovery_blocked` | Recovery blocked (with reason) |
| `degradation.entity_recovered` | Entity recovered |

### NEW Domain: `lifecycle`
| Event Type | Description |
|------------|-------------|
| `lifecycle.agent_enabled` | Agent activated |
| `lifecycle.agent_disabled` | Agent deactivated |
| `lifecycle.ecosystem_enabled` | Ecosystem activated |
| `lifecycle.ecosystem_disabled` | Ecosystem deactivated |

### Existing Domains (Already Supported)
- `conversation` - Message events
- `tool` - Tool invocation events
- `task` - Task lifecycle events
- `workflow` - Workflow execution events
- `social` - Social posts/comments
- `federation` - ActivityPub events
- `system` - System health events
- `error` - Error events

---

## Migration Strategy

### Step 1: Add to EventAggregator (No Schema Changes)

1. Add `_aggregate_degradation_events()` method
2. Add `_aggregate_lifecycle_events()` method
3. Include in aggregation schedule

### Step 2: Add Timeline Capabilities

1. Add timeline category to `capability_taxonomy.yaml`
2. Create event-auditor job
3. Test capability matching with Auditor

### Step 3: Add MCP Tools

1. Create `modules/mcp_servers/admin/tools/timeline_tools.py`
2. Register in admin MCP server
3. Test tool availability

### Step 4: Extend Auditor Agent

1. Add timeline capabilities to Auditor
2. Update instructions
3. Verify job assignment

---

## Example: Tracing a Degradation Incident

**Scenario:** Agent "Admin" was disabled. User asks: "Why is Admin disabled?"

**Using new tools:**

```python
# Find the disable event
events = search_events(
    agent_id=admin.id,
    event_type="degradation.entity_disabled",
    limit=1
)
disable_event = events[0]

# Trace the causal chain
chain = get_event_chain(
    event_id=disable_event.event_id,
    direction="causes"
)
```

**Result:**
```
Chain (oldest → newest):

1. [credential] credential.cascade_failed
   "OpenRouter API key not found for ecosystem 8"
   trace_id: abc123

2. [tool] tool.failed (parent: event #1)
   "Embedding generation failed: Provider not configured"

3. [task] task.failed (parent: event #2)
   "RAG document processing failed"

4. [degradation] degradation.threshold_exceeded (parent: event #3)
   "Agent error_rate exceeded 0.5 (actual: 0.73)"

5. [lifecycle] lifecycle.agent_disabled (parent: event #4)
   "Agent Admin disabled due to high error rate"

Root Cause: credential.cascade_failed
Fix: Set is_platform=true for ecosystem 8
```

---

## Performance Considerations

1. **Batch Processing** - EventAggregator already processes in batches (limit=1000)
2. **Existing Indexes** - AgentEvent has comprehensive indexes for all query patterns
3. **Celery Beat** - Aggregation runs every 5 minutes via existing scheduler
4. **Deduplication** - EventAggregator dedupes by source_type/source_id

---

## Files to Create/Modify

| File | Action |
|------|--------|
| `imports/packages/platform/system/capability_taxonomy.yaml` | ADD timeline category |
| `imports/packages/jobs/event-auditor/job.yaml` | CREATE job manifest |
| `imports/packages/jobs/event-auditor/manifest.json` | CREATE package manifest |
| `modules/timeline/event_aggregator.py` | ADD degradation aggregation |
| `modules/mcp_servers/admin/tools/timeline_tools.py` | CREATE MCP tools |
| `modules/mcp_servers/admin/tools/__init__.py` | REGISTER timeline tools |
| `imports/packages/platform/ecosystems/admin/agents/auditor.yaml` | ADD timeline capabilities |

---

## Summary

This approach:
- **Reuses** existing AgentEvent model with its parent/root/depth fields
- **Extends** EventAggregator to include DegradationEvent
- **Leverages** capability-based job assignment
- **Follows** existing MCP patterns
- **Integrates** with Celery Beat scheduling
- **Avoids** schema duplication or new tables
