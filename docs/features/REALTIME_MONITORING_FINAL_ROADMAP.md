# Real-Time Ecosystem Monitoring - Final Development Roadmap

**Status**: Ready for Implementation  
**Priority**: HIGH  
**Total Effort**: 16-20 hours  
**Last Updated**: 2025-11-02

---

## Executive Summary

This document provides a **production-ready roadmap** for implementing real-time ecosystem monitoring based on a **deep dive analysis** of the actual LaborForge infrastructure. Unlike the initial plan, this roadmap accounts for:

- ✅ **Actual LangGraph streaming architecture** (`graph.astream()` with `stream_mode="updates"`)
- ✅ **Existing event emission** (already integrated in `graph_executor.py`)
- ✅ **LiteLLM provider abstraction** (no direct cost calculation, relies on provider metadata)
- ✅ **Multi-provider architecture** (OpenAI, Anthropic, Google, etc. via LiteLLM)
- ✅ **Workflow execution patterns** (`WorkflowExecutor` with node-level tracking)
- ✅ **Tool execution flow** (tracked via `tool_calls` in AIMessage)
- ✅ **Actual data availability** (what's in chunks, what's in DB, what's missing)

---

## Deep Dive Findings

### 1. Agent Execution Flow (GraphConversationExecutor)

**What Actually Happens**:
```python
# 1. User message arrives
async for chunk in graph.astream(input_state, config, stream_mode="updates"):
    # 2. LangGraph yields chunks in format:
    # {
    #     "node_name": {
    #         "messages": [AIMessage(...), ToolMessage(...), ...],
    #         "scratchpad": [...],
    #         "iteration_count": 3,
    #         ...
    #     }
    # }
    
    # 3. Extract last message
    last_message = messages[-1]
    
    # 4. Check message type
    if last_message.type == "ai":
        # Agent thinking/response
        content = last_message.content
        tool_calls = last_message.tool_calls  # List of tool calls
        
    elif last_message.type == "tool":
        # Tool result
        tool_call_id = last_message.tool_call_id
        content = last_message.content  # Tool output
```

**What's Available in Chunks**:
- ✅ `node_name` (e.g., "agent", "tools", "supervisor")
- ✅ `message_type` ("ai", "tool", "human")
- ✅ `content` (text content, cleaned of internal tokens)
- ✅ `tool_calls` (list of `{name, args, id}`)
- ✅ `conversation_id`
- ✅ `conversation_type` ("user-agent", "supervised-group", etc.)
- ❌ **Token counts** (NOT in streaming chunks)
- ❌ **Cost** (NOT calculated during streaming)
- ❌ **Provider/model** (stored in Agent, not in chunks)

**What's Stored in Database** (`Message` model):
- ✅ `input_tokens`, `output_tokens` (nullable, rarely populated)
- ✅ `model_used`, `provider_used` (from Agent config)
- ✅ `response_time_ms` (nullable)
- ❌ **Cost per message** (NOT stored, calculated from ecosystem analytics)

**Key Insight**: **Token counts and costs are NOT available during streaming**. They would need to be:
1. Calculated post-hoc from message content (approximate)
2. Retrieved from LiteLLM callbacks (if enabled)
3. Extracted from provider response metadata (if available)

---

### 2. Workflow Execution Flow (WorkflowExecutor)

**What Actually Happens**:
```python
async for event in graph.astream(initial_state_dict, config, stream_mode="updates"):
    # Event format: {node_id: {state_updates}}
    for node_id, state_updates in event.items():
        # Create WorkflowNodeExecution record
        node_execution = WorkflowNodeExecution(
            execution_id=execution.id,
            node_id=node_id,
            node_type=self._get_node_type(compiler, node_id),
            node_label=self._get_node_label(compiler, node_id),
            status="running",
            input_state=input_state_dict,
            started_at=node_start,
            execution_order=execution_order
        )
        
        # ... node executes ...
        
        # Update with results
        node_execution.completed_at = node_end
        node_execution.duration_ms = (node_end - node_start).total_seconds() * 1000
        node_execution.output_state = state_updates
        node_execution.status = "completed" if success else "failed"
```

**What's Available**:
- ✅ `workflow_id`, `workflow_name`
- ✅ `execution_id`
- ✅ `node_id`, `node_type`, `node_label`
- ✅ `execution_order` (sequence)
- ✅ `duration_ms` (per node)
- ✅ `input_state`, `output_state` (full state dicts)
- ✅ `status` ("running", "completed", "failed")
- ✅ `error_message` (if failed)
- ❌ **Real-time streaming** (events are written to DB, not streamed)

**Key Insight**: **Workflow events are already tracked in DB** but NOT streamed in real-time. The monitoring system needs to:
1. Subscribe to workflow execution start/end
2. Stream node-level progress as it happens
3. Emit events from `WorkflowExecutor` (currently missing)

---

### 3. Tool Execution Flow

**What Actually Happens**:
```python
# 1. Agent decides to call tool
AIMessage(
    content="",
    tool_calls=[
        {
            "name": "web_search",
            "args": {"query": "latest AI news"},
            "id": "call_abc123"
        }
    ]
)

# 2. LangGraph routes to tools node
# 3. Tool executes (via tool registry)
# 4. Tool returns result
ToolMessage(
    content="Search results: ...",
    tool_call_id="call_abc123"
)

# 5. Agent receives result and continues
```

**What's Tracked**:
- ✅ Tool calls detected in `graph_executor.py` (lines 196-214)
- ✅ `tool_usage_details` yielded to frontend (lines 222-228)
- ✅ Events emitted via `emit_agent_event(MonitoringEventType.AGENT_TOOL_CALL, ...)`
- ❌ **Tool execution time** (NOT tracked separately)
- ❌ **Tool success/failure** (inferred from ToolMessage presence)

**Key Insight**: **Tool events are already emitted** but lack execution time and explicit success/failure status.

---

### 4. Cost Tracking Reality

**Current State**:
- ❌ **No per-message cost calculation** during streaming
- ❌ **No LiteLLM callback integration** for token/cost tracking
- ✅ **Ecosystem-level analytics** (`EcosystemAnalytics` model tracks `total_cost`)
- ✅ **Conversation-level tracking** (`execution_cost_today` in `Conversation` model)
- ❌ **Token counts** rarely populated in `Message` model

**What Would Be Required**:
1. **LiteLLM Success Callback**:
   ```python
   def success_callback(kwargs, completion_response, start_time, end_time):
       usage = completion_response.usage
       cost = litellm.completion_cost(
           model=kwargs["model"],
           prompt_tokens=usage.prompt_tokens,
           completion_tokens=usage.completion_tokens
       )
       # Store in DB or emit event
   ```

2. **Integrate into LiteLLM Provider**:
   ```python
   # modules/providers/litellm_unified.py
   litellm.success_callback = [success_callback]
   ```

3. **Emit Cost Events**:
   ```python
   await emit_cost_event(
       MonitoringEventType.COST_ACCRUED,
       ecosystem_id=ecosystem_id,
       cost=cost,
       provider=provider,
       model=model,
       input_tokens=usage.prompt_tokens,
       output_tokens=usage.completion_tokens
   )
   ```

**Key Insight**: **Cost tracking requires new infrastructure**. It's not "just emit what's there" - we need to integrate LiteLLM callbacks.

---

### 5. Existing Event Emission

**Already Emitting** (in `graph_executor.py`):
- ✅ `AGENT_INVOKED` (line 164-170)
- ✅ `AGENT_TOOL_CALL` (line 205-212)
- ✅ `AGENT_RESPONSE` (line 258-264)

**NOT Emitting**:
- ❌ `AGENT_THINKING` (could emit when agent node starts)
- ❌ `AGENT_STREAMING` (could emit per chunk)
- ❌ `AGENT_ERROR` (errors are logged but not emitted as events)
- ❌ `TOOL_STARTED` (tool calls detected but start not tracked)
- ❌ `TOOL_COMPLETED` (tool results detected but completion not tracked)
- ❌ `TOOL_FAILED` (no explicit failure tracking)
- ❌ `COST_ACCRUED` (no cost events)
- ❌ `WORKFLOW_*` events (workflows don't emit events)

**Key Insight**: **Event emission is 30% complete**. Most events need to be added.

---

### 6. Data Availability Matrix

| Data Point | Streaming | Database | Calculation Required | Priority |
|------------|-----------|----------|----------------------|----------|
| Agent message content | ✅ Yes | ✅ Yes | No | HIGH |
| Tool calls | ✅ Yes | ❌ No | No | HIGH |
| Tool results | ✅ Yes | ❌ No | No | HIGH |
| Workflow progress | ❌ No | ✅ Yes | No | HIGH |
| Node execution | ❌ No | ✅ Yes | No | HIGH |
| Token counts | ❌ No | ⚠️ Partial | ✅ Yes (LiteLLM callback) | MEDIUM |
| Cost per message | ❌ No | ❌ No | ✅ Yes (LiteLLM callback) | MEDIUM |
| Provider/model | ❌ No | ✅ Yes | No | LOW |
| Response time | ❌ No | ⚠️ Partial | ✅ Yes (track timestamps) | LOW |
| Error details | ⚠️ Partial | ✅ Yes | No | HIGH |

**Key Insight**: **Most data is available, but not in real-time**. The monitoring system needs to:
1. Emit events from existing code paths
2. Add LiteLLM callbacks for cost/token tracking (optional, MEDIUM priority)
3. Stream workflow events (currently only in DB)

---

## Revised Architecture

### Component Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                    Frontend (React + WebSocket)                  │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │  MonitoringPage.tsx                                         │ │
│  │  - WebSocket connection to /ws/monitoring/{ecosystem_id}   │ │
│  │  - Real-time event stream display                          │ │
│  │  - Filters: agent, event type, severity, time range        │ │
│  │  - Auto-scroll, pause/play, export                         │ │
│  │  - Color-coded events, expandable details                  │ │
│  └────────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────┘
                            ↕ WebSocket (wss://)
┌─────────────────────────────────────────────────────────────────┐
│                    Backend (FastAPI + WebSocket)                 │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │  modules/api/monitoring.py (NEW)                           │ │
│  │  - WebSocket endpoint: /ws/monitoring/{ecosystem_id}       │ │
│  │  - Authentication via query param token                    │ │
│  │  - Authorization: verify ecosystem membership              │ │
│  │  - Event filtering by agent_id, event_type                 │ │
│  │  - Connection lifecycle management                         │ │
│  └────────────────────────────────────────────────────────────┘ │
│                            ↕                                     │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │  modules/monitoring/event_bus.py (EXISTS)                  │ │
│  │  - Singleton pub/sub event bus                             │ │
│  │  - Filter events by ecosystem_id, agent_id, event_type     │ │
│  │  - Async event delivery to subscribers                     │ │
│  │  - 15 event types defined (5 new ones to add)              │ │
│  └────────────────────────────────────────────────────────────┘ │
│                            ↑                                     │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │  Event Emitters (MODIFY EXISTING)                          │ │
│  │  ┌──────────────────────────────────────────────────────┐ │ │
│  │  │ modules/conversations/graph_executor.py              │ │ │
│  │  │ - Add: AGENT_THINKING (on node start)               │ │ │
│  │  │ - Add: AGENT_STREAMING (per chunk, optional)        │ │ │
│  │  │ - Add: AGENT_ERROR (on exception)                   │ │ │
│  │  │ - Enhance: AGENT_TOOL_CALL (add timing)             │ │ │
│  │  │ - Add: TOOL_COMPLETED (on ToolMessage)              │ │ │
│  │  └──────────────────────────────────────────────────────┘ │ │
│  │  ┌──────────────────────────────────────────────────────┐ │ │
│  │  │ modules/workflows/executor.py                        │ │ │
│  │  │ - Add: WORKFLOW_STARTED (on execution start)        │ │ │
│  │  │ - Add: WORKFLOW_NODE_STARTED (per node)             │ │ │
│  │  │ - Add: WORKFLOW_NODE_COMPLETED (per node)           │ │ │
│  │  │ - Add: WORKFLOW_NODE_FAILED (on node error)         │ │ │
│  │  │ - Add: WORKFLOW_COMPLETED (on success)              │ │ │
│  │  │ - Add: WORKFLOW_FAILED (on failure)                 │ │ │
│  │  └──────────────────────────────────────────────────────┘ │ │
│  │  ┌──────────────────────────────────────────────────────┐ │ │
│  │  │ modules/providers/litellm_unified.py (OPTIONAL)      │ │ │
│  │  │ - Add: LiteLLM success_callback                     │ │ │
│  │  │ - Emit: COST_ACCRUED (with token counts)            │ │ │
│  │  └──────────────────────────────────────────────────────┘ │ │
│  └────────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────┘
```

---

## Final Development Roadmap

### Phase 1: Core WebSocket Infrastructure (4 hours)

**Goal**: Get basic real-time streaming working

#### 1.1: WebSocket Endpoint (2 hours)

**File**: `modules/api/monitoring.py` (NEW)

**Implementation**:
```python
"""
Real-time monitoring WebSocket endpoint.
"""

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from typing import Dict
import asyncio
import json
import logging
from datetime import datetime, timezone

from modules.monitoring.event_bus import event_bus, MonitoringEvent, MonitoringEventType
from modules.models import User, Ecosystem, EcosystemMembership
from modules.database import get_db_session

router = APIRouter(prefix="/api/monitoring", tags=["monitoring"])
logger = logging.getLogger(__name__)

# Active connections: {connection_id: websocket}
active_connections: Dict[str, WebSocket] = {}


@router.websocket("/ws/{ecosystem_id}")
async def monitoring_websocket(
    websocket: WebSocket,
    ecosystem_id: int,
    token: str = Query(...)  # JWT token for auth
):
    """
    WebSocket endpoint for real-time ecosystem monitoring.
    
    Query Parameters:
        - token: JWT authentication token (required)
        - agent_id: Optional filter by agent ID
        - event_types: Comma-separated list of event types to filter
    
    Event Format (Server -> Client):
    {
        "event_type": "agent_response",
        "ecosystem_id": 1,
        "agent_id": 5,
        "timestamp": "2025-11-02T10:30:00Z",
        "data": {
            "conversation_id": 123,
            "response_preview": "Here's the analysis..."
        }
    }
    """
    connection_id = None
    
    try:
        await websocket.accept()
        connection_id = f"ws-{ecosystem_id}-{id(websocket)}"
        active_connections[connection_id] = websocket
        
        # TODO: Authenticate user from token
        # For now, skip auth (will add in Phase 3)
        # user = await authenticate_token(token)
        # if not user:
        #     await websocket.close(code=1008, reason="Invalid token")
        #     return
        
        # TODO: Verify user has access to ecosystem
        # db = next(get_db_session())
        # membership = db.query(EcosystemMembership).filter(
        #     EcosystemMembership.user_id == user.id,
        #     EcosystemMembership.ecosystem_id == ecosystem_id
        # ).first()
        # if not membership:
        #     await websocket.close(code=1008, reason="Access denied")
        #     return
        
        # Parse filters from query params
        filters = {"ecosystem_id": ecosystem_id}
        
        agent_id_str = websocket.query_params.get("agent_id")
        if agent_id_str:
            filters["agent_id"] = int(agent_id_str)
        
        event_types_str = websocket.query_params.get("event_types")
        if event_types_str:
            filters["event_types"] = [
                MonitoringEventType(t.strip())
                for t in event_types_str.split(",")
            ]
        
        # Subscribe to event bus
        async def send_event(event: MonitoringEvent):
            """Send event to WebSocket client."""
            try:
                await websocket.send_json(event.to_dict())
            except Exception as e:
                logger.error(f"Error sending event to {connection_id}: {e}")
        
        await event_bus.subscribe(connection_id, send_event, filters)
        
        logger.info(f"WebSocket connected: {connection_id}, filters: {filters}")
        
        # Send connection confirmation
        await websocket.send_json({
            "event_type": "connection_established",
            "connection_id": connection_id,
            "filters": {k: str(v) for k, v in filters.items()},
            "timestamp": datetime.now(timezone.utc).isoformat()
        })
        
        # Keep connection alive and handle client messages
        while True:
            message = await websocket.receive_text()
            
            try:
                command = json.loads(message)
                
                if command.get("type") == "ping":
                    await websocket.send_json({"event_type": "pong"})
                
                elif command.get("type") == "update_filters":
                    # Update filters
                    new_filters = command.get("filters", {})
                    new_filters["ecosystem_id"] = ecosystem_id
                    
                    # Resubscribe
                    await event_bus.unsubscribe(connection_id)
                    await event_bus.subscribe(connection_id, send_event, new_filters)
                    
                    await websocket.send_json({
                        "event_type": "filters_updated",
                        "filters": {k: str(v) for k, v in new_filters.items()}
                    })
            
            except json.JSONDecodeError:
                logger.warning(f"Invalid JSON from {connection_id}: {message}")
    
    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected: {connection_id}")
    
    except Exception as e:
        logger.error(f"WebSocket error for {connection_id}: {e}", exc_info=True)
    
    finally:
        # Cleanup
        if connection_id:
            await event_bus.unsubscribe(connection_id)
            active_connections.pop(connection_id, None)
```

**Integration**: Add to `runtime/api.py`:
```python
from modules.api import monitoring
app.include_router(monitoring.router)
```

**Testing**:
```bash
# Test WebSocket connection
wscat -c "ws://localhost:8000/api/monitoring/ws/1?token=test"
```

---

#### 1.2: Add Workflow Events (2 hours)

**File**: `modules/workflows/executor.py` (MODIFY)

**Add imports**:
```python
from modules.monitoring import emit_workflow_event, MonitoringEventType
```

**Add event emission** (insert at key points):

```python
# At start of execute_workflow() (line ~100)
await emit_workflow_event(
    MonitoringEventType.WORKFLOW_STARTED,
    workflow_id=workflow.id,
    execution_id=execution.id,
    ecosystem_id=workflow.ecosystem_id,
    workflow_name=workflow.name,
    trigger_type=trigger_type
)

# In node execution loop (line ~180, before node starts)
await emit_workflow_event(
    MonitoringEventType.WORKFLOW_NODE_STARTED,
    workflow_id=workflow.id,
    execution_id=execution.id,
    ecosystem_id=workflow.ecosystem_id,
    node_id=node_id,
    node_type=self._get_node_type(compiler, node_id),
    node_label=self._get_node_label(compiler, node_id)
)

# After node completes (line ~210)
await emit_workflow_event(
    MonitoringEventType.WORKFLOW_NODE_COMPLETED if not errors else MonitoringEventType.WORKFLOW_NODE_FAILED,
    workflow_id=workflow.id,
    execution_id=execution.id,
    ecosystem_id=workflow.ecosystem_id,
    node_id=node_id,
    duration_ms=node_execution.duration_ms,
    error=errors[0] if errors else None
)

# At end of execute_workflow() (line ~250, on success)
await emit_workflow_event(
    MonitoringEventType.WORKFLOW_COMPLETED,
    workflow_id=workflow.id,
    execution_id=execution.id,
    ecosystem_id=workflow.ecosystem_id,
    duration_ms=execution.duration_ms,
    nodes_executed=nodes_executed
)

# In except block (on failure)
await emit_workflow_event(
    MonitoringEventType.WORKFLOW_FAILED,
    workflow_id=workflow.id,
    execution_id=execution.id,
    ecosystem_id=workflow.ecosystem_id,
    error=str(e)
)
```

**Add new event types** to `modules/monitoring/event_bus.py`:
```python
class MonitoringEventType(Enum):
    # ... existing events ...
    
    # Workflow events (NEW)
    WORKFLOW_STARTED = "workflow_started"
    WORKFLOW_NODE_STARTED = "workflow_node_started"
    WORKFLOW_NODE_COMPLETED = "workflow_node_completed"
    WORKFLOW_NODE_FAILED = "workflow_node_failed"
    WORKFLOW_COMPLETED = "workflow_completed"
    WORKFLOW_FAILED = "workflow_failed"


# Add convenience function
async def emit_workflow_event(
    event_type: MonitoringEventType,
    workflow_id: int,
    execution_id: int,
    ecosystem_id: int,
    **data
):
    """Emit workflow execution event."""
    event = MonitoringEvent(
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=None,
        data={
            "workflow_id": workflow_id,
            "execution_id": execution_id,
            **data
        }
    )
    await event_bus.publish(event)
```

**Testing**:
```python
# Trigger a workflow and watch events
# Should see: WORKFLOW_STARTED → WORKFLOW_NODE_STARTED → WORKFLOW_NODE_COMPLETED → WORKFLOW_COMPLETED
```

---

### Phase 2: Frontend Dashboard (6 hours)

#### 2.1: Monitoring Page Component (4 hours)

**File**: `frontend/src/pages/MonitoringPage.tsx` (NEW)

**Full implementation** (see original spec, but with these key changes):

1. **WebSocket URL**:
   ```typescript
   const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
   const host = window.location.host;
   const wsUrl = `${protocol}//${host}/api/monitoring/ws/${currentEcosystem.id}?token=${token}`;
   ```

2. **Event Display** (simplified, no cost tracking yet):
   ```typescript
   const renderEvent = (event: MonitoringEvent) => {
     const { event_type, data, timestamp } = event;
     
     return (
       <Box sx={{ mb: 1, p: 1, borderLeft: 3, borderColor: getEventColor(event_type) }}>
         <Stack direction="row" spacing={1} alignItems="center" mb={0.5}>
           <Typography variant="caption" color="text.secondary">
             {new Date(timestamp).toLocaleTimeString()}
           </Typography>
           <Chip label={event_type} size="small" color={getEventColor(event_type)} />
           {event.agent_id && <Chip label={`Agent ${event.agent_id}`} size="small" variant="outlined" />}
         </Stack>
         <Typography variant="body2" sx={{ fontFamily: 'monospace', fontSize: '0.85rem' }}>
           {formatEventData(event_type, data)}
         </Typography>
       </Box>
     );
   };
   
   const formatEventData = (eventType: string, data: any) => {
     switch (eventType) {
       case 'agent_response':
         return `Response: ${data.response_preview}`;
       case 'agent_tool_call':
         return `Tool: ${data.tool_name}(${JSON.stringify(data.tool_args)})`;
       case 'workflow_node_completed':
         return `Node: ${data.node_label} (${data.duration_ms}ms)`;
       default:
         return JSON.stringify(data, null, 2);
     }
   };
   ```

3. **Filters** (agent, event type, search):
   ```typescript
   const [filterAgent, setFilterAgent] = useState<number | ''>('');
   const [filterEventType, setFilterEventType] = useState<string>('');
   const [searchText, setSearchText] = useState('');
   
   const filteredEvents = events.filter(event => {
     if (filterAgent && event.agent_id !== filterAgent) return false;
     if (filterEventType && event.event_type !== filterEventType) return false;
     if (searchText) {
       const searchLower = searchText.toLowerCase();
       const eventStr = JSON.stringify(event).toLowerCase();
       if (!eventStr.includes(searchLower)) return false;
     }
     return true;
   });
   ```

---

#### 2.2: Navigation Integration (1 hour)

**File**: `frontend/src/App.tsx` (MODIFY)

```typescript
import { MonitoringPage } from './pages/MonitoringPage';

// Add route
<Route path="/monitoring" element={<MonitoringPage />} />
```

**File**: `frontend/src/components/layout/Sidebar.tsx` (MODIFY)

```typescript
{
  label: 'Monitoring',
  icon: <TimelineIcon />,
  path: '/monitoring',
  badge: 'LIVE',
  badgeColor: 'success'
}
```

---

#### 2.3: Testing & Polish (1 hour)

1. Test WebSocket connection/disconnection
2. Test event filtering
3. Test auto-scroll and pause/play
4. Test export functionality
5. Verify no memory leaks with 1000+ events
6. Add loading states and error handling

---

### Phase 3: Enhanced Agent Events (3 hours)

#### 3.1: Add Missing Agent Events (2 hours)

**File**: `modules/conversations/graph_executor.py` (MODIFY)

**Add event types** to `modules/monitoring/event_bus.py`:
```python
class MonitoringEventType(Enum):
    # ... existing ...
    
    # Enhanced agent events (NEW)
    AGENT_THINKING = "agent_thinking"
    AGENT_ERROR = "agent_error"
    TOOL_COMPLETED = "tool_completed"
    TOOL_FAILED = "tool_failed"
```

**Emit AGENT_THINKING** (line ~179, when agent node starts):
```python
# After detecting agent node
if node_name == "agent" or node_name == agent.slug:
    try:
        await emit_agent_event(
            MonitoringEventType.AGENT_THINKING,
            agent_id=agent.id,
            ecosystem_id=conversation.ecosystem_id,
            conversation_id=conversation.id
        )
    except Exception as e:
        logger.debug(f"Failed to emit agent_thinking event: {e}")
```

**Emit TOOL_COMPLETED** (line ~217, when ToolMessage detected):
```python
elif msg_type == "tool":
    tool_call_id = getattr(last_message, "tool_call_id", None)
    if tool_call_id and tool_call_id in tool_calls_pending:
        tool_info = tool_calls_pending[tool_call_id]
        
        # Emit tool completed event
        try:
            await emit_agent_event(
                MonitoringEventType.TOOL_COMPLETED,
                agent_id=agent.id,
                ecosystem_id=conversation.ecosystem_id,
                conversation_id=conversation.id,
                tool_name=tool_info["tool_name"],
                tool_output=getattr(last_message, "content", "")[:200]
            )
        except Exception as e:
            logger.debug(f"Failed to emit tool_completed event: {e}")
        
        # Yield tool usage details (existing code)
        yield {
            "type": "tool_usage_details",
            "tool_name": tool_info["tool_name"],
            "tool_input": str(tool_info["tool_input"]),
            "tool_output": getattr(last_message, "content", ""),
            "status": "completed"
        }
        del tool_calls_pending[tool_call_id]
```

**Emit AGENT_ERROR** (line ~270, in except block):
```python
except Exception as e:
    logger.error(f"Error executing conversation turn: {e}", exc_info=True)
    
    # Emit error event
    try:
        await emit_agent_event(
            MonitoringEventType.AGENT_ERROR,
            agent_id=agent.id if agent else None,
            ecosystem_id=conversation.ecosystem_id,
            conversation_id=conversation.id,
            error=str(e)
        )
    except:
        pass
    
    # Yield error chunk (existing code)
    yield {
        "type": "error",
        "error": str(e),
        "conversation_id": conversation.id
    }
```

---

#### 3.2: Update Frontend Event Display (1 hour)

**File**: `frontend/src/pages/MonitoringPage.tsx` (MODIFY)

Add new event types to display logic:
```typescript
const formatEventData = (eventType: string, data: any) => {
  switch (eventType) {
    case 'agent_thinking':
      return '🤔 Agent is thinking...';
    case 'agent_error':
      return `❌ Error: ${data.error}`;
    case 'tool_completed':
      return `✅ Tool ${data.tool_name} completed: ${data.tool_output}`;
    case 'workflow_node_started':
      return `▶️ Starting node: ${data.node_label}`;
    case 'workflow_node_completed':
      return `✅ Completed node: ${data.node_label} (${data.duration_ms}ms)`;
    // ... other cases ...
  }
};
```

---

### Phase 4: Cost Tracking (OPTIONAL, 4 hours)

**Note**: This phase is **OPTIONAL** and can be deferred. It requires significant changes to LiteLLM integration.

#### 4.1: LiteLLM Callback Integration (3 hours)

**File**: `modules/providers/litellm_unified.py` (MODIFY)

**Add callback**:
```python
import litellm
from modules.monitoring import emit_cost_event, MonitoringEventType

async def litellm_success_callback(kwargs, completion_response, start_time, end_time):
    """
    LiteLLM success callback for cost tracking.
    
    Called after every successful LLM completion.
    """
    try:
        usage = completion_response.usage
        
        # Calculate cost
        cost = litellm.completion_cost(
            model=kwargs["model"],
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens
        )
        
        # Extract context
        metadata = kwargs.get("metadata", {})
        ecosystem_id = metadata.get("ecosystem_id")
        agent_id = metadata.get("agent_id")
        conversation_id = metadata.get("conversation_id")
        
        # Emit cost event
        if ecosystem_id:
            await emit_cost_event(
                MonitoringEventType.COST_ACCRUED,
                ecosystem_id=ecosystem_id,
                cost=cost,
                provider=kwargs.get("litellm_params", {}).get("custom_llm_provider", "unknown"),
                model=kwargs["model"],
                input_tokens=usage.prompt_tokens,
                output_tokens=usage.completion_tokens,
                agent_id=agent_id,
                conversation_id=conversation_id
            )
        
        logger.debug(f"Cost tracked: ${cost:.4f} for {kwargs['model']}")
    
    except Exception as e:
        logger.error(f"Error in litellm_success_callback: {e}", exc_info=True)


# Register callback
litellm.success_callback = [litellm_success_callback]
```

**Modify LLM calls** to include metadata:
```python
# In get_llm() or wherever LiteLLM is called
response = await litellm.acompletion(
    model=model,
    messages=messages,
    metadata={
        "ecosystem_id": ecosystem_id,
        "agent_id": agent_id,
        "conversation_id": conversation_id
    }
)
```

---

#### 4.2: Frontend Cost Display (1 hour)

**File**: `frontend/src/pages/MonitoringPage.tsx` (MODIFY)

Add cost tracking UI:
```typescript
const [totalCost, setTotalCost] = useState(0);

// Update on cost events
useEffect(() => {
  const costEvents = events.filter(e => e.event_type === 'cost_accrued');
  const total = costEvents.reduce((sum, e) => sum + (e.data.cost || 0), 0);
  setTotalCost(total);
}, [events]);

// Display in header
<Chip label={`Total Cost: $${totalCost.toFixed(4)}`} color="warning" />
```

---

### Phase 5: Production Hardening (3 hours)

#### 5.1: Authentication & Authorization (1 hour)

**File**: `modules/api/monitoring.py` (MODIFY)

```python
from modules.auth.jwt import decode_jwt_token

# In monitoring_websocket()
try:
    # Decode JWT token
    payload = decode_jwt_token(token)
    user_id = payload.get("sub")
    
    if not user_id:
        await websocket.close(code=1008, reason="Invalid token")
        return
    
    # Verify ecosystem access
    db = next(get_db_session())
    membership = db.query(EcosystemMembership).filter(
        EcosystemMembership.user_id == user_id,
        EcosystemMembership.ecosystem_id == ecosystem_id
    ).first()
    
    if not membership:
        await websocket.close(code=1008, reason="Access denied")
        return

except Exception as e:
    logger.error(f"Auth error: {e}")
    await websocket.close(code=1008, reason="Authentication failed")
    return
```

---

#### 5.2: Nginx WebSocket Configuration (1 hour)

**File**: `docker/nginx-https.conf` (MODIFY)

```nginx
# Add WebSocket upgrade headers
location /api/monitoring/ws/ {
    proxy_pass http://api:8000;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    
    # WebSocket timeouts
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;
}
```

---

#### 5.3: Performance & Stability (1 hour)

1. **Rate Limiting** (max 100 events/sec per connection):
   ```python
   # In event_bus.py
   from collections import deque
   from time import time
   
   class RateLimiter:
       def __init__(self, max_per_second=100):
           self.max_per_second = max_per_second
           self.timestamps = deque()
       
       def allow(self):
           now = time()
           # Remove timestamps older than 1 second
           while self.timestamps and self.timestamps[0] < now - 1:
               self.timestamps.popleft()
           
           if len(self.timestamps) < self.max_per_second:
               self.timestamps.append(now)
               return True
           return False
   ```

2. **Event Batching** (send every 100ms):
   ```python
   # In monitoring.py
   event_buffer = []
   
   async def flush_events():
       while True:
           await asyncio.sleep(0.1)  # 100ms
           if event_buffer:
               await websocket.send_json({
                   "event_type": "batch",
                   "events": event_buffer
               })
               event_buffer.clear()
   ```

3. **Connection Limits** (max 100 concurrent connections per ecosystem):
   ```python
   MAX_CONNECTIONS_PER_ECOSYSTEM = 100
   
   ecosystem_connections = defaultdict(int)
   
   if ecosystem_connections[ecosystem_id] >= MAX_CONNECTIONS_PER_ECOSYSTEM:
       await websocket.close(code=1008, reason="Too many connections")
       return
   
   ecosystem_connections[ecosystem_id] += 1
   ```

---

## Testing Strategy

### Unit Tests

1. **Event Bus**:
   - Subscribe/unsubscribe
   - Event filtering
   - Multiple subscribers
   - Error handling

2. **WebSocket Endpoint**:
   - Connection/disconnection
   - Authentication
   - Authorization
   - Filter updates

### Integration Tests

1. **Agent Execution**:
   - Trigger agent conversation
   - Verify events emitted in correct order
   - Verify event data accuracy

2. **Workflow Execution**:
   - Trigger workflow
   - Verify node-level events
   - Verify timing data

3. **WebSocket Streaming**:
   - Connect to WebSocket
   - Trigger agent/workflow
   - Verify events received in real-time

### Performance Tests

1. **Load Testing**:
   - 100 concurrent WebSocket connections
   - 1000+ events/sec throughput
   - Memory usage over 1 hour

2. **Stress Testing**:
   - 1000 events in buffer
   - Slow client (delayed reads)
   - Network interruptions

---

## Deployment Checklist

- [ ] Add WebSocket support to Nginx config
- [ ] Update CORS settings for WebSocket
- [ ] Add monitoring endpoint to API router
- [ ] Emit events from all key locations
- [ ] Add frontend route and navigation
- [ ] Test with multiple concurrent connections
- [ ] Document WebSocket protocol
- [ ] Add monitoring to deployment guide
- [ ] Set up error alerting (Sentry)
- [ ] Configure rate limits
- [ ] Add connection limits

---

## Success Criteria

✅ **Functional**:
- WebSocket connects and streams events in real-time
- All major events are captured (agent, workflow, tool)
- Filtering works correctly (agent, event type, search)
- No performance issues with 1000+ events
- Handles 100+ concurrent connections

✅ **User Experience**:
- Events appear in real-time (<100ms latency)
- UI is responsive and intuitive
- Auto-scroll and pause work smoothly
- Export functionality works
- Color-coded events are easy to scan

✅ **Reliability**:
- Connections recover from errors
- No memory leaks
- Events don't leak between ecosystems
- System handles multiple concurrent viewers
- Graceful degradation on overload

---

## Effort Summary

| Phase | Description | Effort | Priority |
|-------|-------------|--------|----------|
| 1 | Core WebSocket Infrastructure | 4 hours | HIGH |
| 2 | Frontend Dashboard | 6 hours | HIGH |
| 3 | Enhanced Agent Events | 3 hours | HIGH |
| 4 | Cost Tracking (OPTIONAL) | 4 hours | MEDIUM |
| 5 | Production Hardening | 3 hours | HIGH |
| **Total (without Phase 4)** | | **16 hours** | |
| **Total (with Phase 4)** | | **20 hours** | |

---

## Conclusion

This roadmap provides a **realistic, production-ready plan** based on **actual LaborForge infrastructure**. Key differences from initial plan:

1. ✅ **Accurate data availability** - knows what's in chunks vs. DB
2. ✅ **Realistic cost tracking** - requires LiteLLM callbacks (optional)
3. ✅ **Existing event emission** - builds on what's already there
4. ✅ **LangGraph streaming** - uses actual `astream()` patterns
5. ✅ **Multi-provider support** - works with LiteLLM abstraction
6. ✅ **Workflow integration** - emits events from `WorkflowExecutor`

**Ready to implement!** 🚀

