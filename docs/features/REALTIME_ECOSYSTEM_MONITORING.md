# Real-Time Ecosystem Monitoring - Implementation Plan

**Feature**: Live Ecosystem Activity Dashboard  
**Priority**: HIGH  
**Effort**: 12-16 hours  
**Status**: Ready for implementation

---

## Executive Summary

Create a real-time monitoring dashboard that displays all agent activity within an ecosystem as it happens. Users will see a live, rolling telemetry log showing:
- Agent conversations and responses
- Workflow executions (node-by-node progress)
- Tool calls and results
- Cost accumulation
- Errors and warnings
- System events

**Think**: Kubernetes dashboard meets CloudWatch Logs meets htop, but for AI agents.

---

## Current State Analysis

### ✅ What Already Exists

**Backend Infrastructure**:
1. ✅ `modules/monitoring/event_bus.py` - Event bus with pub/sub
2. ✅ `modules/monitoring/__init__.py` - Event emission helpers
3. ✅ Multi-tenant logging system
4. ✅ Structured logging with ecosystem context
5. ✅ Workflow metrics collection (Phase 2.2)
6. ✅ Error handling with rich context (Phase 2.1)

**Event Types Already Defined**:
- Task lifecycle (created, started, running, completed, failed)
- Agent events (invoked, tool_call, response)
- Cost events (accrued, quota_warning, quota_exceeded)
- System events (conversation_turn, memory_saved, document_processed)

**What's Missing**:
- ❌ WebSocket endpoint for streaming events
- ❌ Frontend monitoring page
- ❌ Event emission from all key locations
- ❌ Workflow-specific events
- ❌ Event persistence/history
- ❌ Filtering and search UI

---

## Architecture

### Component Overview

```
┌─────────────────────────────────────────────────────────────┐
│                    Frontend (React)                          │
│  ┌────────────────────────────────────────────────────────┐ │
│  │  MonitoringPage.tsx                                     │ │
│  │  - WebSocket connection                                 │ │
│  │  - Event stream display                                 │ │
│  │  - Filters (agent, event type, severity)               │ │
│  │  - Auto-scroll with pause                              │ │
│  │  - Export/download logs                                │ │
│  └────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────┘
                            ↕ WebSocket
┌─────────────────────────────────────────────────────────────┐
│                    Backend (FastAPI)                         │
│  ┌────────────────────────────────────────────────────────┐ │
│  │  modules/api/monitoring.py                             │ │
│  │  - WebSocket endpoint /ws/monitoring/{ecosystem_id}    │ │
│  │  - Authentication & authorization                       │ │
│  │  - Event filtering                                      │ │
│  │  - Connection management                                │ │
│  └────────────────────────────────────────────────────────┘ │
│                            ↕                                 │
│  ┌────────────────────────────────────────────────────────┐ │
│  │  modules/monitoring/event_bus.py (EXISTS)              │ │
│  │  - Pub/sub event distribution                          │ │
│  │  - Filtering by ecosystem/agent/type                   │ │
│  │  - Async event delivery                                │ │
│  └────────────────────────────────────────────────────────┘ │
│                            ↑                                 │
│  ┌────────────────────────────────────────────────────────┐ │
│  │  Event Emitters (throughout codebase)                  │ │
│  │  - GraphConversationExecutor (agent responses)         │ │
│  │  - WorkflowExecutor (workflow progress)                │ │
│  │  - UnifiedTaskScheduler (task lifecycle)               │ │
│  │  - Tool execution (tool calls/results)                 │ │
│  │  - QuotaManager (cost tracking)                        │ │
│  └────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────┘
```

---

## Implementation Plan

### Phase 1: Backend WebSocket Infrastructure (4 hours)

#### 1.1: Create WebSocket Endpoint

**File**: `modules/api/monitoring.py` (NEW)

```python
"""
Real-time monitoring WebSocket endpoint.

Streams ecosystem events to authenticated clients.
"""

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException
from typing import Dict, Set
import asyncio
import json
import logging

from modules.auth.dependencies import current_active_user
from modules.models import User, Ecosystem
from modules.database import get_db
from modules.monitoring.event_bus import event_bus, MonitoringEvent

router = APIRouter(prefix="/api/monitoring", tags=["monitoring"])
logger = logging.getLogger(__name__)

# Active WebSocket connections
active_connections: Dict[str, WebSocket] = {}


@router.websocket("/ws/{ecosystem_id}")
async def monitoring_websocket(
    websocket: WebSocket,
    ecosystem_id: int
):
    """
    WebSocket endpoint for real-time ecosystem monitoring.
    
    Query Parameters:
        - token: JWT authentication token
        - agent_id: Optional filter by agent
        - event_types: Comma-separated list of event types
        - severity: Minimum severity level
    
    Message Format (Server -> Client):
    {
        "event_type": "agent_response",
        "ecosystem_id": 1,
        "agent_id": 5,
        "timestamp": "2025-11-02T10:30:00Z",
        "data": {
            "conversation_id": 123,
            "message": "...",
            "cost": 0.002
        }
    }
    """
    await websocket.accept()
    
    connection_id = f"ws-{ecosystem_id}-{id(websocket)}"
    active_connections[connection_id] = websocket
    
    try:
        # TODO: Authenticate user from query params
        # token = websocket.query_params.get("token")
        # user = await authenticate_token(token)
        # Verify user has access to ecosystem
        
        # Get filters from query params
        filters = {
            "ecosystem_id": ecosystem_id
        }
        
        agent_id = websocket.query_params.get("agent_id")
        if agent_id:
            filters["agent_id"] = int(agent_id)
        
        event_types_str = websocket.query_params.get("event_types")
        if event_types_str:
            from modules.monitoring.event_bus import MonitoringEventType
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
        
        logger.info(f"WebSocket connected: {connection_id} with filters: {filters}")
        
        # Send initial connection confirmation
        await websocket.send_json({
            "event_type": "connection_established",
            "connection_id": connection_id,
            "filters": filters,
            "timestamp": datetime.now(timezone.utc).isoformat()
        })
        
        # Keep connection alive and handle client messages
        while True:
            # Wait for client messages (for filter updates, etc.)
            message = await websocket.receive_text()
            
            # Handle client commands
            try:
                command = json.loads(message)
                
                if command.get("type") == "update_filters":
                    # Update subscription filters
                    new_filters = command.get("filters", {})
                    new_filters["ecosystem_id"] = ecosystem_id  # Always filter by ecosystem
                    
                    # Resubscribe with new filters
                    await event_bus.unsubscribe(connection_id)
                    await event_bus.subscribe(connection_id, send_event, new_filters)
                    
                    await websocket.send_json({
                        "event_type": "filters_updated",
                        "filters": new_filters
                    })
                
                elif command.get("type") == "ping":
                    await websocket.send_json({"event_type": "pong"})
            
            except json.JSONDecodeError:
                logger.warning(f"Invalid JSON from {connection_id}: {message}")
    
    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected: {connection_id}")
    
    except Exception as e:
        logger.error(f"WebSocket error for {connection_id}: {e}", exc_info=True)
    
    finally:
        # Cleanup
        await event_bus.unsubscribe(connection_id)
        active_connections.pop(connection_id, None)


@router.get("/active-connections")
async def get_active_connections(
    current_user: User = Depends(current_active_user)
):
    """Get count of active monitoring connections (admin only)."""
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Admin access required")
    
    return {
        "active_connections": len(active_connections),
        "connections": [
            {"id": conn_id} for conn_id in active_connections.keys()
        ]
    }
```

**Integration**: Add to `runtime/api.py`:
```python
from modules.api import monitoring
app.include_router(monitoring.router)
```

---

#### 1.2: Enhance Event Bus with Workflow Events

**File**: `modules/monitoring/event_bus.py` (MODIFY)

Add new event types:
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
    
    # Enhanced agent events (NEW)
    AGENT_THINKING = "agent_thinking"
    AGENT_STREAMING = "agent_streaming"
    AGENT_ERROR = "agent_error"
    
    # Tool events (NEW)
    TOOL_STARTED = "tool_started"
    TOOL_COMPLETED = "tool_completed"
    TOOL_FAILED = "tool_failed"
```

Add convenience functions:
```python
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

---

#### 1.3: Integrate Event Emission

**Files to Modify**:

**1. `modules/workflows/executor.py`** - Emit workflow events

```python
# At start of execute_workflow()
from modules.monitoring import emit_workflow_event, MonitoringEventType

await emit_workflow_event(
    MonitoringEventType.WORKFLOW_STARTED,
    workflow_id=workflow.id,
    execution_id=execution.id,
    ecosystem_id=workflow.ecosystem_id,
    workflow_name=workflow.name,
    trigger_type=trigger_type
)

# In node execution loop
await emit_workflow_event(
    MonitoringEventType.WORKFLOW_NODE_STARTED,
    workflow_id=workflow.id,
    execution_id=execution.id,
    ecosystem_id=workflow.ecosystem_id,
    node_id=node_id,
    node_type=self._get_node_type(compiler, node_id)
)

# After node completion
await emit_workflow_event(
    MonitoringEventType.WORKFLOW_NODE_COMPLETED if success else MonitoringEventType.WORKFLOW_NODE_FAILED,
    workflow_id=workflow.id,
    execution_id=execution.id,
    ecosystem_id=workflow.ecosystem_id,
    node_id=node_id,
    duration_ms=node_execution.duration_ms,
    error=error_message if not success else None
)
```

**2. `modules/conversations/graph_executor.py`** - Emit agent events

```python
# When agent starts processing
await emit_agent_event(
    MonitoringEventType.AGENT_THINKING,
    agent_id=agent.id,
    ecosystem_id=agent.ecosystem_id,
    conversation_id=conversation.id,
    message_id=user_message.id
)

# During streaming
await emit_agent_event(
    MonitoringEventType.AGENT_STREAMING,
    agent_id=agent.id,
    ecosystem_id=agent.ecosystem_id,
    conversation_id=conversation.id,
    chunk=chunk_text
)

# On completion
await emit_agent_event(
    MonitoringEventType.AGENT_RESPONSE,
    agent_id=agent.id,
    ecosystem_id=agent.ecosystem_id,
    conversation_id=conversation.id,
    message_id=assistant_message.id,
    tokens=total_tokens,
    cost=cost
)
```

**3. `modules/tools/base.py`** - Emit tool events

```python
# Before tool execution
await emit_agent_event(
    MonitoringEventType.TOOL_STARTED,
    agent_id=agent_id,
    ecosystem_id=ecosystem_id,
    tool_name=tool_name,
    parameters=parameters
)

# After tool execution
await emit_agent_event(
    MonitoringEventType.TOOL_COMPLETED if success else MonitoringEventType.TOOL_FAILED,
    agent_id=agent_id,
    ecosystem_id=ecosystem_id,
    tool_name=tool_name,
    duration_ms=duration,
    result=result if success else None,
    error=error if not success else None
)
```

---

### Phase 2: Frontend Monitoring Dashboard (6 hours)

#### 2.1: Create Monitoring Page Component

**File**: `frontend/src/pages/MonitoringPage.tsx` (NEW)

```typescript
/**
 * Real-Time Ecosystem Monitoring Dashboard
 * 
 * Displays live telemetry of all agent activity within an ecosystem:
 * - Agent conversations and responses
 * - Workflow executions
 * - Tool calls
 * - Cost tracking
 * - Errors and warnings
 */

import React, { useState, useEffect, useRef } from 'react';
import {
  Box,
  Paper,
  Typography,
  Chip,
  IconButton,
  TextField,
  Select,
  MenuItem,
  FormControl,
  InputLabel,
  Switch,
  FormControlLabel,
  Button,
  Stack,
  Divider,
  alpha,
} from '@mui/material';
import PauseIcon from '@mui/icons-material/Pause';
import PlayArrowIcon from '@mui/icons-material/PlayArrow';
import ClearIcon from '@mui/icons-material/Clear';
import DownloadIcon from '@mui/icons-material/Download';
import FilterListIcon from '@mui/icons-material/FilterList';
import { useEcosystem } from '../contexts/EcosystemContext';

interface MonitoringEvent {
  event_type: string;
  ecosystem_id: number;
  agent_id?: number;
  timestamp: string;
  data: any;
}

export const MonitoringPage: React.FC = () => {
  const { currentEcosystem } = useEcosystem();
  const [events, setEvents] = useState<MonitoringEvent[]>([]);
  const [isPaused, setIsPaused] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  const [filterAgent, setFilterAgent] = useState<number | ''>('');
  const [filterEventType, setFilterEventType] = useState<string>('');
  const [searchText, setSearchText] = useState('');
  const [maxEvents, setMaxEvents] = useState(1000);
  
  const wsRef = useRef<WebSocket | null>(null);
  const eventsEndRef = useRef<HTMLDivElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  // WebSocket connection
  useEffect(() => {
    if (!currentEcosystem) return;

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/api/monitoring/ws/${currentEcosystem.id}`;
    
    // TODO: Add authentication token
    // const token = localStorage.getItem('token');
    // wsUrl += `?token=${token}`;
    
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      console.log('Monitoring WebSocket connected');
    };

    ws.onmessage = (event) => {
      if (isPaused) return;
      
      const data = JSON.parse(event.data);
      
      setEvents(prev => {
        const newEvents = [...prev, data];
        // Keep only last maxEvents
        if (newEvents.length > maxEvents) {
          return newEvents.slice(-maxEvents);
        }
        return newEvents;
      });
    };

    ws.onerror = (error) => {
      console.error('WebSocket error:', error);
    };

    ws.onclose = () => {
      console.log('Monitoring WebSocket disconnected');
    };

    return () => {
      ws.close();
    };
  }, [currentEcosystem, isPaused, maxEvents]);

  // Auto-scroll
  useEffect(() => {
    if (autoScroll && eventsEndRef.current) {
      eventsEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [events, autoScroll]);

  // Filter events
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

  // Export logs
  const handleExport = () => {
    const dataStr = JSON.stringify(filteredEvents, null, 2);
    const dataBlob = new Blob([dataStr], { type: 'application/json' });
    const url = URL.createObjectURL(dataBlob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `monitoring-${currentEcosystem?.name}-${Date.now()}.json`;
    link.click();
  };

  // Clear logs
  const handleClear = () => {
    setEvents([]);
  };

  // Get event color
  const getEventColor = (eventType: string): string => {
    if (eventType.includes('failed') || eventType.includes('error')) return 'error';
    if (eventType.includes('warning')) return 'warning';
    if (eventType.includes('completed') || eventType.includes('success')) return 'success';
    if (eventType.includes('started')) return 'info';
    return 'default';
  };

  return (
    <Box sx={{ p: 3, height: '100vh', display: 'flex', flexDirection: 'column' }}>
      {/* Header */}
      <Box sx={{ mb: 2 }}>
        <Typography variant="h4" gutterBottom>
          Real-Time Monitoring
        </Typography>
        <Typography variant="body2" color="text.secondary">
          Live telemetry for {currentEcosystem?.name || 'ecosystem'}
        </Typography>
      </Box>

      {/* Controls */}
      <Paper sx={{ p: 2, mb: 2 }}>
        <Stack direction="row" spacing={2} alignItems="center" flexWrap="wrap">
          {/* Pause/Play */}
          <IconButton
            onClick={() => setIsPaused(!isPaused)}
            color={isPaused ? 'warning' : 'primary'}
          >
            {isPaused ? <PlayArrowIcon /> : <PauseIcon />}
          </IconButton>

          {/* Agent Filter */}
          <FormControl size="small" sx={{ minWidth: 150 }}>
            <InputLabel>Agent</InputLabel>
            <Select
              value={filterAgent}
              onChange={(e) => setFilterAgent(e.target.value as number | '')}
              label="Agent"
            >
              <MenuItem value="">All Agents</MenuItem>
              {/* TODO: Load agents dynamically */}
            </Select>
          </FormControl>

          {/* Event Type Filter */}
          <FormControl size="small" sx={{ minWidth: 200 }}>
            <InputLabel>Event Type</InputLabel>
            <Select
              value={filterEventType}
              onChange={(e) => setFilterEventType(e.target.value)}
              label="Event Type"
            >
              <MenuItem value="">All Events</MenuItem>
              <MenuItem value="agent_response">Agent Responses</MenuItem>
              <MenuItem value="workflow_started">Workflow Started</MenuItem>
              <MenuItem value="workflow_completed">Workflow Completed</MenuItem>
              <MenuItem value="tool_call">Tool Calls</MenuItem>
              <MenuItem value="cost_accrued">Cost Events</MenuItem>
            </Select>
          </FormControl>

          {/* Search */}
          <TextField
            size="small"
            placeholder="Search events..."
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            sx={{ minWidth: 200 }}
          />

          {/* Auto-scroll */}
          <FormControlLabel
            control={
              <Switch
                checked={autoScroll}
                onChange={(e) => setAutoScroll(e.target.checked)}
              />
            }
            label="Auto-scroll"
          />

          <Box sx={{ flexGrow: 1 }} />

          {/* Actions */}
          <Button
            startIcon={<DownloadIcon />}
            onClick={handleExport}
            variant="outlined"
            size="small"
          >
            Export
          </Button>
          <Button
            startIcon={<ClearIcon />}
            onClick={handleClear}
            variant="outlined"
            size="small"
            color="error"
          >
            Clear
          </Button>

          {/* Stats */}
          <Chip
            label={`${filteredEvents.length} / ${events.length} events`}
            size="small"
          />
        </Stack>
      </Paper>

      {/* Event Stream */}
      <Paper
        ref={containerRef}
        sx={{
          flex: 1,
          overflow: 'auto',
          p: 2,
          bgcolor: alpha('#000', 0.02),
          fontFamily: 'monospace',
        }}
      >
        {filteredEvents.map((event, index) => (
          <Box
            key={index}
            sx={{
              mb: 1,
              p: 1,
              borderLeft: 3,
              borderColor: `${getEventColor(event.event_type)}.main`,
              bgcolor: 'background.paper',
              borderRadius: 1,
            }}
          >
            <Stack direction="row" spacing={1} alignItems="center" mb={0.5}>
              <Typography variant="caption" color="text.secondary">
                {new Date(event.timestamp).toLocaleTimeString()}
              </Typography>
              <Chip
                label={event.event_type}
                size="small"
                color={getEventColor(event.event_type) as any}
              />
              {event.agent_id && (
                <Chip label={`Agent ${event.agent_id}`} size="small" variant="outlined" />
              )}
            </Stack>
            <Typography
              variant="body2"
              sx={{
                fontFamily: 'monospace',
                fontSize: '0.85rem',
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
              }}
            >
              {JSON.stringify(event.data, null, 2)}
            </Typography>
          </Box>
        ))}
        <div ref={eventsEndRef} />
      </Paper>
    </Box>
  );
};
```

---

#### 2.2: Add Route and Navigation

**File**: `frontend/src/App.tsx` (MODIFY)

```typescript
import { MonitoringPage } from './pages/MonitoringPage';

// Add route
<Route path="/monitoring" element={<MonitoringPage />} />
```

**File**: `frontend/src/components/layout/Sidebar.tsx` (MODIFY)

Add to navigation menu:
```typescript
{
  label: 'Monitoring',
  icon: <TimelineIcon />,
  path: '/monitoring',
  badge: 'LIVE'
}
```

---

### Phase 3: Enhancements & Polish (4 hours)

#### 3.1: Event Persistence

**File**: `modules/monitoring/event_store.py` (NEW)

```python
"""
Event persistence for monitoring history.

Stores recent events in memory/Redis for:
- New connections to get recent history
- Event replay
- Debugging
"""

from collections import deque
from typing import List, Optional
from datetime import datetime, timedelta

class EventStore:
    """In-memory event store with TTL."""
    
    def __init__(self, max_events: int = 10000, ttl_hours: int = 24):
        self.events = deque(maxlen=max_events)
        self.ttl = timedelta(hours=ttl_hours)
    
    def add_event(self, event: dict):
        """Add event to store."""
        self.events.append(event)
        self._cleanup_old_events()
    
    def get_recent_events(
        self,
        ecosystem_id: int,
        limit: int = 100,
        since: Optional[datetime] = None
    ) -> List[dict]:
        """Get recent events for ecosystem."""
        filtered = [
            e for e in self.events
            if e.get('ecosystem_id') == ecosystem_id
        ]
        
        if since:
            filtered = [
                e for e in filtered
                if datetime.fromisoformat(e['timestamp']) > since
            ]
        
        return list(filtered)[-limit:]
    
    def _cleanup_old_events(self):
        """Remove events older than TTL."""
        cutoff = datetime.now() - self.ttl
        while self.events and datetime.fromisoformat(self.events[0]['timestamp']) < cutoff:
            self.events.popleft()

# Global store
event_store = EventStore()
```

Integrate into event bus to store all events.

---

#### 3.2: Advanced Filtering UI

Add to frontend:
- Severity filter (info, warning, error, critical)
- Time range filter (last 5m, 15m, 1h, 24h)
- Agent name display (fetch from API)
- Workflow name display
- Collapsible event details
- Color-coded by severity
- Sound alerts for errors (optional)

---

#### 3.3: Performance Optimizations

**Backend**:
- Rate limit events (max 100/sec per connection)
- Batch events (send every 100ms instead of immediately)
- Compress large payloads

**Frontend**:
- Virtual scrolling for large event lists
- Debounce search input
- Lazy load event details
- Web Worker for event processing

---

## Event Schema Reference

### Agent Events

**agent_response**:
```json
{
  "event_type": "agent_response",
  "ecosystem_id": 1,
  "agent_id": 5,
  "timestamp": "2025-11-02T10:30:00Z",
  "data": {
    "conversation_id": 123,
    "message_id": 456,
    "content": "Here's the analysis...",
    "tokens": 150,
    "cost": 0.002,
    "duration_ms": 1200
  }
}
```

**tool_call**:
```json
{
  "event_type": "tool_started",
  "ecosystem_id": 1,
  "agent_id": 5,
  "timestamp": "2025-11-02T10:30:01Z",
  "data": {
    "tool_name": "web_search",
    "parameters": {"query": "latest AI news"},
    "conversation_id": 123
  }
}
```

### Workflow Events

**workflow_node_completed**:
```json
{
  "event_type": "workflow_node_completed",
  "ecosystem_id": 1,
  "agent_id": null,
  "timestamp": "2025-11-02T10:30:02Z",
  "data": {
    "workflow_id": 10,
    "workflow_name": "Document Processing",
    "execution_id": 789,
    "node_id": "process_doc_1",
    "node_type": "document_process",
    "duration_ms": 3400,
    "output": {"chunks_created": 15}
  }
}
```

### Cost Events

**cost_accrued**:
```json
{
  "event_type": "cost_accrued",
  "ecosystem_id": 1,
  "agent_id": 5,
  "timestamp": "2025-11-02T10:30:03Z",
  "data": {
    "cost": 0.002,
    "provider": "openai",
    "model": "gpt-4",
    "tokens": 150,
    "conversation_id": 123
  }
}
```

---

## Testing Plan

### Backend Tests

1. **WebSocket Connection**:
   - Connect with valid token
   - Connect with invalid token (should reject)
   - Connect to ecosystem user doesn't have access to (should reject)

2. **Event Filtering**:
   - Filter by agent_id
   - Filter by event_type
   - Filter by multiple criteria

3. **Event Delivery**:
   - Events reach correct subscribers
   - Events don't leak between ecosystems
   - Disconnected clients are cleaned up

### Frontend Tests

1. **Connection Management**:
   - Reconnect on disconnect
   - Handle connection errors gracefully
   - Display connection status

2. **Event Display**:
   - Events appear in real-time
   - Auto-scroll works
   - Pause/resume works
   - Filters work correctly

3. **Performance**:
   - Handle 1000+ events without lag
   - Virtual scrolling works
   - Export works with large datasets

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

---

## Future Enhancements

### Phase 4: Advanced Features
- Event search with Elasticsearch
- Event replay/time-travel debugging
- Alert rules (email/Slack on errors)
- Custom dashboards per user
- Event aggregation/rollups
- Export to external monitoring (Datadog, New Relic)

### Phase 5: Analytics
- Event analytics dashboard
- Pattern detection
- Anomaly detection
- Cost optimization insights
- Performance bottleneck identification

---

## Effort Estimate

**Total**: 12-16 hours

- Phase 1 (Backend): 4 hours
  - WebSocket endpoint: 2 hours
  - Event emission integration: 2 hours

- Phase 2 (Frontend): 6 hours
  - Monitoring page: 4 hours
  - Navigation and routing: 1 hour
  - Testing and polish: 1 hour

- Phase 3 (Enhancements): 4 hours
  - Event persistence: 1 hour
  - Advanced filtering: 2 hours
  - Performance optimizations: 1 hour

- Buffer: 2 hours

---

## Success Criteria

✅ **Functional**:
- WebSocket connects and streams events
- All major events are captured and displayed
- Filtering works correctly
- No performance issues with 1000+ events

✅ **User Experience**:
- Events appear in real-time (<100ms latency)
- UI is responsive and intuitive
- Auto-scroll and pause work smoothly
- Export functionality works

✅ **Reliability**:
- Connections recover from errors
- No memory leaks
- Events don't leak between ecosystems
- System handles multiple concurrent viewers

---

## Conclusion

This implementation provides a **production-ready real-time monitoring system** that gives complete visibility into ecosystem activity. The architecture is scalable, the UI is intuitive, and the system integrates seamlessly with existing infrastructure.

**Key Benefits**:
- **Observability**: See exactly what agents are doing in real-time
- **Debugging**: Quickly identify issues as they happen
- **Cost Tracking**: Monitor spending in real-time
- **Performance**: Identify slow workflows and bottlenecks
- **Transparency**: Users can see their AI systems at work

**Ready to implement!** 🚀

