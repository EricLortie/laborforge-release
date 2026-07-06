# Real-Time Monitoring System - Feature Specification

## Executive Summary

**Feature**: Real-Time Monitoring Dashboard  
**Menu Location**: Mind → Real-Time Monitoring  
**Purpose**: Live observability into agent tasks, ecosystem activity, and platform operations  
**Priority**: High (operational necessity for multi-tenant AI platform)  
**Status**: New feature request

---

## Feature Overview

A comprehensive real-time monitoring system that provides live visibility into:
- All agential tasks (system-wide or per-ecosystem)
- All ecosystem tasks (scheduled, running, completed)
- Agent execution logs (per-agent, per-ecosystem, or platform-wide)
- Cost tracking in real-time
- Tool usage patterns
- Conversation analysis workflows
- System health metrics

**Target Users**: 
- Platform admins (monitoring all ecosystems)
- Ecosystem admins (monitoring their tenants)
- Developers (debugging agent behavior)
- Power users (understanding their AI operations)

---

## Architecture

### Backend: WebSocket Streaming Infrastructure

#### 1. Event Bus System
**File**: `modules/monitoring/event_bus.py` (NEW)

```python
"""
Centralized event bus for real-time monitoring.

Emits events for:
- Agent task lifecycle (started, running, completed, failed)
- Conversation turns
- Tool calls
- Cost accumulation
- Resource quotas
- System metrics
"""

from typing import Dict, Set, Optional, Any, Callable
import asyncio
import json
from datetime import datetime, timezone
from enum import Enum

class MonitoringEventType(Enum):
    """Types of monitoring events."""
    # Task events
    TASK_CREATED = "task_created"
    TASK_STARTED = "task_started"
    TASK_RUNNING = "task_running"
    TASK_COMPLETED = "task_completed"
    TASK_FAILED = "task_failed"
    
    # Agent events
    AGENT_INVOKED = "agent_invoked"
    AGENT_TOOL_CALL = "agent_tool_call"
    AGENT_RESPONSE = "agent_response"
    
    # Cost events
    COST_ACCRUED = "cost_accrued"
    QUOTA_WARNING = "quota_warning"
    QUOTA_EXCEEDED = "quota_exceeded"
    
    # System events
    CONVERSATION_TURN = "conversation_turn"
    MEMORY_SAVED = "memory_saved"
    DOCUMENT_PROCESSED = "document_processed"


class MonitoringEvent:
    """Standard event structure."""
    def __init__(
        self,
        event_type: MonitoringEventType,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        data: Dict[str, Any]
    ):
        self.event_type = event_type
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self.data = data
        self.timestamp = datetime.now(timezone.utc).isoformat()
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_type": self.event_type.value,
            "ecosystem_id": self.ecosystem_id,
            "agent_id": self.agent_id,
            "timestamp": self.timestamp,
            "data": self.data
        }


class MonitoringEventBus:
    """
    Central event bus for real-time monitoring.
    
    Publishers (throughout codebase):
    - Scheduler (task events)
    - GraphExecutor (agent events)
    - QuotaManager (cost events)
    - Various services (system events)
    
    Subscribers:
    - WebSocket connections (UI clients)
    - Metrics aggregator (analytics)
    - Alert system (notifications)
    - Audit logger (compliance)
    """
    
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._subscribers = {}
            cls._instance._lock = asyncio.Lock()
        return cls._instance
    
    async def subscribe(
        self,
        subscriber_id: str,
        callback: Callable,
        filters: Optional[Dict[str, Any]] = None
    ):
        """
        Subscribe to monitoring events.
        
        Args:
            subscriber_id: Unique ID for this subscription
            callback: Async function to call with events
            filters: Optional filters (ecosystem_id, agent_id, event_type)
        """
        async with self._lock:
            self._subscribers[subscriber_id] = {
                "callback": callback,
                "filters": filters or {}
            }
    
    async def unsubscribe(self, subscriber_id: str):
        """Remove subscription."""
        async with self._lock:
            self._subscribers.pop(subscriber_id, None)
    
    async def publish(self, event: MonitoringEvent):
        """
        Publish event to all matching subscribers.
        
        Applies filters to only send relevant events.
        """
        async with self._lock:
            subscribers = list(self._subscribers.items())
        
        for sub_id, sub_data in subscribers:
            # Check filters
            filters = sub_data["filters"]
            
            if "ecosystem_id" in filters and filters["ecosystem_id"] != event.ecosystem_id:
                continue
            
            if "agent_id" in filters and filters["agent_id"] != event.agent_id:
                continue
            
            if "event_types" in filters and event.event_type not in filters["event_types"]:
                continue
            
            # Call subscriber
            try:
                await sub_data["callback"](event)
            except Exception as e:
                import logging
                logger = logging.getLogger(__name__)
                logger.error(f"Error in monitoring subscriber {sub_id}: {e}")


# Global singleton
event_bus = MonitoringEventBus()


# Convenience functions for publishers
async def emit_task_event(
    event_type: MonitoringEventType,
    task_id: str,
    ecosystem_id: int,
    agent_id: Optional[int],
    **data
):
    """Emit task lifecycle event."""
    event = MonitoringEvent(
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        data={"task_id": task_id, **data}
    )
    await event_bus.publish(event)


async def emit_agent_event(
    event_type: MonitoringEventType,
    agent_id: int,
    ecosystem_id: int,
    **data
):
    """Emit agent execution event."""
    event = MonitoringEvent(
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        data=data
    )
    await event_bus.publish(event)


async def emit_cost_event(
    event_type: MonitoringEventType,
    ecosystem_id: int,
    cost: float,
    **data
):
    """Emit cost tracking event."""
    event = MonitoringEvent(
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=None,
        data={"cost": cost, **data}
    )
    await event_bus.publish(event)
```

#### 2. WebSocket Manager
**File**: `modules/api/monitoring_websocket.py` (NEW)

```python
"""
WebSocket endpoint for real-time monitoring.

Endpoint: /ws/monitoring
Query params:
  - scope: "platform" | "ecosystem" | "agent"
  - ecosystem_id: int (required if scope=ecosystem or agent)
  - agent_id: int (required if scope=agent)
  - event_types: comma-separated list (optional)
"""

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, Query
from typing import Optional, List
import json
import uuid

from modules.monitoring.event_bus import event_bus, MonitoringEventType
from modules.auth import current_active_user, User
from modules.database import SessionLocal
from modules.models import Agent, Ecosystem

router = APIRouter()


class MonitoringConnection:
    """Manages a single WebSocket connection."""
    
    def __init__(
        self,
        websocket: WebSocket,
        connection_id: str,
        user: User,
        scope: str,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        event_types: Optional[List[str]]
    ):
        self.websocket = websocket
        self.connection_id = connection_id
        self.user = user
        self.scope = scope
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self.event_types = event_types
    
    async def send_event(self, event):
        """Send event to WebSocket client."""
        try:
            await self.websocket.send_json(event.to_dict())
        except Exception:
            # Client disconnected
            pass


@router.websocket("/ws/monitoring")
async def monitoring_websocket(
    websocket: WebSocket,
    scope: str = Query(..., regex="^(platform|ecosystem|agent)$"),
    ecosystem_id: Optional[int] = Query(None),
    agent_id: Optional[int] = Query(None),
    event_types: Optional[str] = Query(None)
):
    """
    WebSocket endpoint for real-time monitoring.
    
    Scopes:
    - platform: See all events across all ecosystems (superadmin only)
    - ecosystem: See all events in one ecosystem (ecosystem admin)
    - agent: See events for one specific agent
    
    Event types (optional filter):
    - task_created, task_started, task_completed, task_failed
    - agent_invoked, agent_tool_call, agent_response
    - cost_accrued, quota_warning, quota_exceeded
    - conversation_turn, memory_saved, document_processed
    """
    await websocket.accept()
    
    connection_id = str(uuid.uuid4())
    
    try:
        # Get user from WebSocket (simplified - needs proper auth)
        # For now, accept connection and validate scope
        
        # Validate scope and permissions
        db = SessionLocal()
        try:
            if scope == "ecosystem" and not ecosystem_id:
                await websocket.send_json({"error": "ecosystem_id required for ecosystem scope"})
                await websocket.close()
                return
            
            if scope == "agent":
                if not agent_id:
                    await websocket.send_json({"error": "agent_id required for agent scope"})
                    await websocket.close()
                    return
                
                # Get agent's ecosystem
                agent = db.query(Agent).get(agent_id)
                if not agent:
                    await websocket.send_json({"error": "Agent not found"})
                    await websocket.close()
                    return
                
                ecosystem_id = agent.ecosystem_id
            
            # TODO: Check user permissions for scope
            # - platform scope: requires superadmin
            # - ecosystem scope: requires ecosystem membership
            # - agent scope: requires agent access
            
        finally:
            db.close()
        
        # Parse event type filters
        event_type_filter = None
        if event_types:
            event_type_filter = [
                MonitoringEventType(et.strip())
                for et in event_types.split(",")
            ]
        
        # Build subscription filters
        filters = {}
        if scope == "ecosystem":
            filters["ecosystem_id"] = ecosystem_id
        elif scope == "agent":
            filters["agent_id"] = agent_id
        
        if event_type_filter:
            filters["event_types"] = event_type_filter
        
        # Create callback that sends to WebSocket
        async def send_to_websocket(event):
            try:
                await websocket.send_json(event.to_dict())
            except:
                # Connection closed, will be cleaned up in finally block
                pass
        
        # Subscribe to event bus
        await event_bus.subscribe(
            subscriber_id=connection_id,
            callback=send_to_websocket,
            filters=filters
        )
        
        # Send connection success
        await websocket.send_json({
            "event_type": "connected",
            "connection_id": connection_id,
            "scope": scope,
            "filters": filters
        })
        
        # Keep connection alive and handle client messages
        while True:
            # Receive messages (client can send filter updates, etc.)
            message = await websocket.receive_text()
            data = json.loads(message)
            
            # Handle client messages
            if data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
            elif data.get("type") == "update_filters":
                # Update subscription filters (advanced feature)
                pass
    
    except WebSocketDisconnect:
        pass
    except Exception as e:
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"WebSocket error: {e}", exc_info=True)
    finally:
        # Cleanup
        await event_bus.unsubscribe(connection_id)
        try:
            await websocket.close()
        except:
            pass
```

#### 3. Integration Points (Emit Events)

**In Scheduler** (`modules/scheduler/__init__.py`):
```python
# Add to _execute_agent_task
from modules.monitoring.event_bus import emit_task_event, emit_agent_event, MonitoringEventType

async def _execute_agent_task(self, task: Task, db: Session):
    # Emit task started
    await emit_task_event(
        MonitoringEventType.TASK_STARTED,
        task_id=task.task_id,
        ecosystem_id=task.ecosystem_id,
        agent_id=task.target_agent_id,
        task_type=task.task_type,
        description=task.description[:100]
    )
    
    try:
        # ... execution ...
        
        # Emit task completed
        await emit_task_event(
            MonitoringEventType.TASK_COMPLETED,
            task_id=task.task_id,
            ecosystem_id=task.ecosystem_id,
            agent_id=task.target_agent_id,
            duration_ms=duration,
            cost=cost
        )
        
    except Exception as e:
        # Emit task failed
        await emit_task_event(
            MonitoringEventType.TASK_FAILED,
            task_id=task.task_id,
            ecosystem_id=task.ecosystem_id,
            agent_id=task.target_agent_id,
            error=str(e)
        )
```

**In GraphExecutor** (`modules/conversations/graph_executor.py`):
```python
# Add to execute_turn
from modules.monitoring.event_bus import emit_agent_event, MonitoringEventType

async def execute_turn(self, conversation, user_input, agent_override=None):
    agent = agent_override or conversation.agent
    
    # Emit agent invoked
    await emit_agent_event(
        MonitoringEventType.AGENT_INVOKED,
        agent_id=agent.id,
        ecosystem_id=agent.ecosystem_id,
        conversation_id=conversation.id,
        user_input_preview=user_input[:50] if user_input else None
    )
    
    # ... execution ...
    
    # Emit tool calls
    for tool_call in tool_usage:
        await emit_agent_event(
            MonitoringEventType.AGENT_TOOL_CALL,
            agent_id=agent.id,
            ecosystem_id=agent.ecosystem_id,
            tool_name=tool_call["tool_name"],
            tool_args=tool_call.get("args", {})
        )
    
    # Emit agent response
    await emit_agent_event(
        MonitoringEventType.AGENT_RESPONSE,
        agent_id=agent.id,
        ecosystem_id=agent.ecosystem_id,
        response_preview=response[:100],
        tokens_used=tokens
    )
```

**In QuotaManager** (`modules/resource_management.py`):
```python
# Add to track_action
from modules.monitoring.event_bus import emit_cost_event, MonitoringEventType

async def track_action(self, agent_id, cost):
    # ... existing tracking ...
    
    # Emit cost event
    await emit_cost_event(
        MonitoringEventType.COST_ACCRUED,
        ecosystem_id=agent.ecosystem_id,
        cost=cost,
        agent_id=agent_id,
        total_today=quota.usage_today
    )
    
    # Emit quota warnings
    if quota.usage_today > quota.daily_limit * 0.9:
        await emit_cost_event(
            MonitoringEventType.QUOTA_WARNING,
            ecosystem_id=agent.ecosystem_id,
            cost=0,
            usage_percent=quota.usage_today / quota.daily_limit * 100
        )
```

---

### Frontend: Real-Time Monitoring Dashboard

#### 1. Navigation Integration
**File**: `frontend/src/components/layout/CollapsibleSidebar.tsx`

```tsx
// Add to "Mind" section
{
  label: 'Mind',
  icon: <BrainIcon />,
  subItems: [
    { label: 'Agents', path: '/ecosystem/admin/agents', icon: <AgentIcon /> },
    { label: 'Memory', path: '/ecosystem/admin/memory', icon: <MemoryIcon /> },
    { label: 'Tasks', path: '/ecosystem/admin/tasks', icon: <TaskIcon /> },
    { label: 'Real-Time Monitoring', path: '/ecosystem/admin/monitoring', icon: <MonitorIcon /> }, // NEW
    { label: 'Analytics', path: '/ecosystem/admin/analytics', icon: <AnalyticsIcon /> },
  ]
}
```

#### 2. Monitoring Dashboard Component
**File**: `frontend/src/pages/MonitoringPage.tsx` (NEW)

```tsx
/**
 * Real-Time Monitoring Dashboard
 * 
 * Features:
 * - Live event stream with filtering
 * - Scope selector (platform/ecosystem/agent)
 * - Event type filters
 * - Auto-scroll with pause
 * - Event details modal
 * - Cost tracking widget
 * - Active agents widget
 * - Task queue widget
 */

import React, { useState, useEffect, useRef } from 'react';
import {
  Box,
  Typography,
  Paper,
  Grid,
  Card,
  CardContent,
  FormControl,
  InputLabel,
  Select,
  MenuItem,
  Chip,
  Switch,
  FormControlLabel,
  List,
  ListItem,
  ListItemText,
  IconButton,
  Tooltip,
  Badge
} from '@mui/material';
import {
  PlayArrow as PlayIcon,
  Pause as PauseIcon,
  Clear as ClearIcon,
  Info as InfoIcon
} from '@mui/icons-material';
import { useEcosystem } from '../components/EcosystemProvider';

interface MonitoringEvent {
  event_type: string;
  ecosystem_id: number;
  agent_id: number | null;
  timestamp: string;
  data: any;
}

export default function MonitoringPage() {
  const { id: ecosystemId } = useEcosystem();
  
  const [scope, setScope] = useState<'ecosystem' | 'agent' | 'platform'>('ecosystem');
  const [selectedAgentId, setSelectedAgentId] = useState<number | null>(null);
  const [eventTypes, setEventTypes] = useState<string[]>([]);
  const [events, setEvents] = useState<MonitoringEvent[]>([]);
  const [isPaused, setIsPaused] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  
  const wsRef = useRef<WebSocket | null>(null);
  const eventListRef = useRef<HTMLDivElement>(null);
  
  // WebSocket connection
  useEffect(() => {
    const params = new URLSearchParams();
    params.append('scope', scope);
    if (scope === 'ecosystem' || scope === 'agent') {
      params.append('ecosystem_id', ecosystemId.toString());
    }
    if (scope === 'agent' && selectedAgentId) {
      params.append('agent_id', selectedAgentId.toString());
    }
    if (eventTypes.length > 0) {
      params.append('event_types', eventTypes.join(','));
    }
    
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws/monitoring?${params}`;
    
    const ws = new WebSocket(wsUrl);
    
    ws.onopen = () => {
      console.log('Monitoring WebSocket connected');
    };
    
    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);
      
      if (data.event_type === 'connected') {
        console.log('Monitoring connection established:', data);
        return;
      }
      
      if (!isPaused) {
        setEvents(prev => [...prev, data].slice(-100)); // Keep last 100
      }
    };
    
    ws.onerror = (error) => {
      console.error('WebSocket error:', error);
    };
    
    ws.onclose = () => {
      console.log('WebSocket closed');
    };
    
    wsRef.current = ws;
    
    return () => {
      ws.close();
    };
  }, [scope, ecosystemId, selectedAgentId, eventTypes, isPaused]);
  
  // Auto-scroll to bottom
  useEffect(() => {
    if (autoScroll && eventListRef.current) {
      eventListRef.current.scrollTop = eventListRef.current.scrollHeight;
    }
  }, [events, autoScroll]);
  
  const clearEvents = () => {
    setEvents([]);
  };
  
  const getEventColor = (eventType: string) => {
    if (eventType.includes('failed')) return 'error';
    if (eventType.includes('completed')) return 'success';
    if (eventType.includes('warning')) return 'warning';
    return 'info';
  };
  
  return (
    <Box sx={{ p: 3 }}>
      <Typography variant="h4" gutterBottom>
        Real-Time Monitoring
      </Typography>
      
      {/* Controls */}
      <Paper sx={{ p: 2, mb: 3 }}>
        <Grid container spacing={2} alignItems="center">
          <Grid item xs={12} md={3}>
            <FormControl fullWidth size="small">
              <InputLabel>Scope</InputLabel>
              <Select
                value={scope}
                onChange={(e) => setScope(e.target.value as any)}
                label="Scope"
              >
                <MenuItem value="ecosystem">This Ecosystem</MenuItem>
                <MenuItem value="agent">Specific Agent</MenuItem>
                <MenuItem value="platform">Entire Platform</MenuItem>
              </Select>
            </FormControl>
          </Grid>
          
          {scope === 'agent' && (
            <Grid item xs={12} md={3}>
              <FormControl fullWidth size="small">
                <InputLabel>Agent</InputLabel>
                <Select
                  value={selectedAgentId || ''}
                  onChange={(e) => setSelectedAgentId(e.target.value as number)}
                  label="Agent"
                >
                  {/* Load agents here */}
                  <MenuItem value={1}>Admin Agent</MenuItem>
                  <MenuItem value={2}>Summarizer</MenuItem>
                </Select>
              </FormControl>
            </Grid>
          )}
          
          <Grid item xs={12} md={3}>
            <FormControlLabel
              control={
                <Switch
                  checked={!isPaused}
                  onChange={() => setIsPaused(!isPaused)}
                />
              }
              label="Live Updates"
            />
          </Grid>
          
          <Grid item xs={12} md={3}>
            <FormControlLabel
              control={
                <Switch
                  checked={autoScroll}
                  onChange={() => setAutoScroll(!autoScroll)}
                />
              }
              label="Auto-scroll"
            />
          </Grid>
          
          <Grid item xs={12} md={12}>
            <Box sx={{ display: 'flex', gap: 1 }}>
              <Chip label="All Events" size="small" onClick={() => setEventTypes([])} />
              <Chip label="Tasks" size="small" onClick={() => setEventTypes(['task_started', 'task_completed', 'task_failed'])} />
              <Chip label="Agents" size="small" onClick={() => setEventTypes(['agent_invoked', 'agent_tool_call'])} />
              <Chip label="Costs" size="small" onClick={() => setEventTypes(['cost_accrued', 'quota_warning'])} />
            </Box>
          </Grid>
        </Grid>
      </Paper>
      
      {/* Widgets */}
      <Grid container spacing={3} sx={{ mb: 3 }}>
        <Grid item xs={12} md={4}>
          <Card>
            <CardContent>
              <Typography variant="h6">Cost Today</Typography>
              <Typography variant="h3" color="primary">$12.47</Typography>
              <Typography variant="caption" color="text.secondary">
                83% of daily budget
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} md={4}>
          <Card>
            <CardContent>
              <Typography variant="h6">Active Tasks</Typography>
              <Typography variant="h3" color="success.main">7</Typography>
              <Typography variant="caption" color="text.secondary">
                12 pending, 3 failed
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} md={4}>
          <Card>
            <CardContent>
              <Typography variant="h6">Events/min</Typography>
              <Typography variant="h3" color="info.main">24</Typography>
              <Typography variant="caption" color="text.secondary">
                Average over last 5 min
              </Typography>
            </CardContent>
          </Card>
        </Grid>
      </Grid>
      
      {/* Event Stream */}
      <Paper sx={{ p: 2 }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 2 }}>
          <Typography variant="h6">
            Event Stream
            <Badge badgeContent={events.length} color="primary" sx={{ ml: 2 }} />
          </Typography>
          <IconButton size="small" onClick={clearEvents}>
            <ClearIcon />
          </IconButton>
        </Box>
        
        <Box
          ref={eventListRef}
          sx={{
            height: 500,
            overflow: 'auto',
            bgcolor: 'grey.900',
            color: 'grey.100',
            p: 2,
            borderRadius: 1,
            fontFamily: 'monospace',
            fontSize: '0.875rem'
          }}
        >
          {events.map((event, index) => (
            <Box
              key={index}
              sx={{
                mb: 1,
                pb: 1,
                borderBottom: '1px solid rgba(255,255,255,0.1)'
              }}
            >
              <Box sx={{ display: 'flex', gap: 1, alignItems: 'center' }}>
                <Chip
                  label={event.event_type}
                  size="small"
                  color={getEventColor(event.event_type) as any}
                />
                <Typography variant="caption" color="grey.400">
                  {new Date(event.timestamp).toLocaleTimeString()}
                </Typography>
                {event.agent_id && (
                  <Chip label={`Agent ${event.agent_id}`} size="small" variant="outlined" />
                )}
              </Box>
              <Box sx={{ mt: 0.5, pl: 1 }}>
                <pre style={{ margin: 0, whiteSpace: 'pre-wrap' }}>
                  {JSON.stringify(event.data, null, 2)}
                </pre>
              </Box>
            </Box>
          ))}
          
          {events.length === 0 && (
            <Box sx={{ textAlign: 'center', py: 4, color: 'grey.500' }}>
              Waiting for events...
            </Box>
          )}
        </Box>
      </Paper>
    </Box>
  );
}
```

#### 3. Routing
**File**: `frontend/src/App.tsx`

```tsx
import MonitoringPage from './pages/MonitoringPage';

// Add route
<Route path="monitoring" element={<MonitoringPage />} />
```

---

## Development Roadmap Integration

### Phase 1: Core Infrastructure (Week 1)
**Goal**: Event bus and basic WebSocket endpoint

**Tasks**:
1. Create `modules/monitoring/event_bus.py`
   - MonitoringEvent class
   - MonitoringEventBus (pub/sub)
   - Convenience emit functions
   - **Time**: 4 hours

2. Create `modules/api/monitoring_websocket.py`
   - WebSocket endpoint
   - Scope filtering (platform/ecosystem/agent)
   - Event type filtering
   - **Time**: 6 hours

3. Integration points (emit events):
   - Scheduler: task lifecycle events
   - GraphExecutor: agent execution events
   - QuotaManager: cost/quota events
   - **Time**: 4 hours

4. Testing:
   - Unit tests for event bus
   - WebSocket connection test
   - Event filtering test
   - **Time**: 4 hours

**Total**: 18 hours

---

### Phase 2: Frontend Dashboard (Week 2)
**Goal**: Functional monitoring UI

**Tasks**:
1. Create `MonitoringPage.tsx`
   - Scope selector (ecosystem/agent/platform)
   - WebSocket connection management
   - Event list with auto-scroll
   - Pause/resume controls
   - **Time**: 8 hours

2. Add to navigation
   - "Mind" → "Real-Time Monitoring"
   - Icon and permissions
   - **Time**: 1 hour

3. Widgets:
   - Cost tracker widget
   - Active tasks widget
   - Event rate widget
   - **Time**: 6 hours

4. Event filtering UI:
   - Event type chips
   - Agent selector
   - Time range (future)
   - **Time**: 4 hours

5. Styling & polish:
   - Dark terminal-style event log
   - Color-coded event types
   - Responsive layout
   - **Time**: 3 hours

**Total**: 22 hours

---

### Phase 3: Advanced Features (Week 3)
**Goal**: Enhanced observability

**Tasks**:
1. Event details modal
   - Full event JSON
   - Related events
   - Copy to clipboard
   - **Time**: 4 hours

2. Historical playback:
   - Load past events from database
   - Timeline scrubber
   - **Time**: 8 hours

3. Metrics aggregation:
   - Real-time stats (events/min, cost/hour)
   - Alert triggers
   - **Time**: 6 hours

4. Export functionality:
   - Download event log (JSON/CSV)
   - Share monitoring view
   - **Time**: 4 hours

5. Advanced filters:
   - Regex search in events
   - Complex filter builder
   - **Time**: 6 hours

**Total**: 28 hours

---

### Phase 4: Production Hardening (Week 4)
**Goal**: Scale and reliability

**Tasks**:
1. Performance optimization:
   - Event batching
   - WebSocket compression
   - Client-side buffering
   - **Time**: 6 hours

2. Security:
   - Permission checks per scope
   - Rate limiting on WebSocket
   - Audit logging
   - **Time**: 6 hours

3. Persistence:
   - Store events to database
   - Retention policies
   - Query historical events
   - **Time**: 8 hours

4. Alert system integration:
   - Email/Slack on critical events
   - Custom alert rules
   - **Time**: 6 hours

5. Documentation:
   - User guide
   - Developer guide (emitting events)
   - **Time**: 4 hours

**Total**: 30 hours

---

## Total Development Effort

| Phase | Focus | Time |
|-------|-------|------|
| Phase 1 | Core Infrastructure | 18 hours |
| Phase 2 | Frontend Dashboard | 22 hours |
| Phase 3 | Advanced Features | 28 hours |
| Phase 4 | Production Hardening | 30 hours |
| **Total** | **Complete Feature** | **98 hours (~2.5 weeks)** |

---

## Success Criteria

### MVP (Phase 1 + 2): 40 hours
- ✅ Event bus emitting task lifecycle events
- ✅ WebSocket endpoint with scope filtering
- ✅ Frontend dashboard showing live events
- ✅ Navigation integration under "Mind" menu
- ✅ Basic filtering (event types, agents)

### Production-Ready (Phase 1-4): 98 hours
- ✅ All event types covered
- ✅ Historical playback
- ✅ Metrics and alerts
- ✅ Export functionality
- ✅ Security and performance optimizations
- ✅ Documentation

---

## Integration with Conversation Analysis Workflow

The real-time monitoring system will make the conversation analysis workflow **transparent and debuggable**:

1. **Task Creation**: See when Summarizer tasks are created
2. **Task Execution**: Watch agent invoke, tool calls, completion
3. **Cascading**: See follow-up tasks created (Robopsychologist, Admin Agent)
4. **Cost Tracking**: Monitor analysis costs in real-time
5. **Errors**: Immediate visibility into failures

**Example Flow** (visible in monitoring dashboard):
```
[task_created] analysis_15_1360c6b8 | Summarizer | Ecosystem 1
[task_started] analysis_15_1360c6b8 | Running analysis
[agent_invoked] Summarizer | Conversation 15
[agent_tool_call] Summarizer | create_agent_task → Robopsychologist
[agent_response] Summarizer | Analysis complete
[task_completed] analysis_15_1360c6b8 | Duration: 1.2s | Cost: $0.0023
[task_created] coaching_15_abc123 | Robopsychologist | Ecosystem 1
```

---

## Conclusion

The real-time monitoring system is **not a niche feature** - it's **core operational infrastructure** for LaborForge. It provides:

- **Transparency** into what agents are doing
- **Debugging** capability for developers
- **Governance** for admins monitoring costs/usage
- **Trust** for users understanding AI operations

**Priority**: High (implement after Phase 1 of conversation analysis workflow is working)

