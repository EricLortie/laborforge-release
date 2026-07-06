# Monitoring Page Diagnostic Report
**Date**: 2025-01-XX  
**Issue**: Multiple UX elements not properly wired to data sources

---

## Issues Identified

### 1. Event Counter Buttons Showing All Zeros ❌

**Location**: "All Events", "Tasks", "Agents", "Workflows", "Costs", "Task Errors", "Log Errors" buttons

**Problem**: All showing `0` despite there being 24 tasks in the queue and active work happening.

**Root Cause**:
- These counters are based on the `events` array
- The `events` array is populated **only from WebSocket messages**
- The event types being counted (`task_*`, `agent_*`, `workflow_*`, etc.) are not being emitted via WebSocket

**Code**:
```typescript
// frontend/src/pages/MonitoringPage.tsx lines 278-295
const taskEventsCount = events.filter(e => 
  e.event_type.startsWith('task_')
).length;  // Always 0 because no task_* events in WebSocket stream
```

**Why WebSocket Isn't Emitting Events**:
- The monitoring WebSocket endpoint (`/api/ws/monitoring`) expects events to be emitted via `MonitoringEventBus`
- Most system events (task creation, agent invocations, workflow starts) are **NOT being emitted** to the event bus
- The event bus is only used in specific places, not comprehensively

**Expected Behavior**: Should show real-time counts of tasks, agent calls, workflows, etc.

**Actual Behavior**: Shows 0 for everything because WebSocket stream is empty.

---

### 2. System Health "Warning Count" Not Wired ⚠️

**Location**: SystemHealthPanel - "0 Warn" chip

**Problem**: Warning count is calculated from WebSocket events that aren't being emitted.

**Code**:
```typescript
// frontend/src/pages/MonitoringPage.tsx line 444-446
warningCount={
  events.filter(e => e.event_type === 'log_warning').length
}
```

**Root Cause**:
- `warningCount` comes from `events` array (WebSocket only)
- `log_warning` events are only emitted if `EventBusErrorHandler` is active
- The handler is registered but errors/warnings might not be emitting properly

**Better Source**: The `/api/celery/metrics` endpoint returns `state_breakdown` which could include retry counts or other warning indicators, but doesn't have a dedicated warning count.

---

### 3. "Active Tasks" Count Inaccurate ❓

**Location**: 
- SystemHealthPanel: "8 Active"
- ResourcePanel: Used for "System Load" calculation

**Problem**: Shows `8 Active` tasks but queue shows `24` in high priority.

**Code**:
```typescript
// frontend/src/pages/MonitoringPage.tsx line 447-449
activeTasks={
  metricsData.state_breakdown?.STARTED || 0
}
```

**Root Cause**:
- `activeTasks` is calculated from `state_breakdown.STARTED` in Flower's task data
- Flower's `/tasks` endpoint shows tasks that are **currently executing**
- The `24` in queue are **reserved (queued) but not yet started**
- These are two different metrics:
  - **STARTED**: Tasks actively running (8)
  - **Reserved**: Tasks queued waiting to run (24)

**Is This Correct?**: 
- **Maybe.** If there are 8 tasks running and 24 queued, this is accurate.
- **But confusing.** Users expect "Active" to include queued tasks.

**Recommendation**: Clarify terminology or show both metrics separately.

---

### 4. Queue Depths Showing Duplicates 🔄

**Location**: Bottom "Queue Depths" section shows:
- High Priority: 24
- "celery: 12 tasks" (listed twice)

**Problem**: Queue depth shows 24, but breakdown shows "celery: 12 tasks" twice = 24 total. This suggests:
1. The 24 count is correct
2. There are 2 workers, each with 12 reserved tasks
3. The UI is showing per-worker breakdowns, but it's confusing

**Root Cause**:
- Queue depth calculation uses `inspector.reserved()` which returns tasks **per worker**
- The API aggregates across all workers: `queue_depths['high_priority'] += 1` for each task
- The UI at the bottom is showing the raw per-worker breakdown

**Code**:
```python
# modules/api/celery_monitoring.py lines 809-817
for worker_name, tasks in reserved.items():
    for task in tasks:
        routing_key = task.get('delivery_info', {}).get('routing_key', '')
        if 'high_priority' in routing_key:
            queue_depths['high_priority'] += 1
```

**Is This Correct?**: Yes, the math is right (12 + 12 = 24), but the UI presentation is confusing.

---

### 5. Worker Count Discrepancy 🤔

**Location**: ResourcePanel shows "2 / 2" workers online

**Problem**: Unclear if this is accurate without checking `/api/celery/workers` and `/api/celery/workers/activity`.

**Data Sources**:
- `activeWorkers`: From `workerActivity` API (`/api/celery/workers/activity`)
- `totalWorkers`: From `celeryWorkers` API (`/api/celery/workers`)

**Code**:
```typescript
// frontend/src/pages/MonitoringPage.tsx lines 469-476
activeWorkers={
  workerActivity?.workers 
    ? Object.keys(workerActivity.workers).length 
    : 0
}
totalWorkers={
  celeryWorkers?.count || 0
}
```

**Potential Issue**: If APIs fail to fetch, defaults to `0`, making calculations wrong.

**Recommendation**: Check API responses for these endpoints.

---

### 6. System Load Calculation 💯

**Location**: ResourcePanel shows "100%" and "CRITICAL"

**Problem**: 100% load seems wrong if only 8 tasks are active.

**Code**:
```typescript
// frontend/src/components/monitoring/ResourcePanel.tsx lines 32-38
const calculateSystemLoad = (): number => {
  const totalCapacity = activeWorkers * workerConcurrency;
  if (totalCapacity === 0) return 0;
  
  const load = (activeTasks / totalCapacity) * 100;
  return Math.min(100, Math.round(load));
};
```

**With Current Values**:
- `activeWorkers` = 2
- `workerConcurrency` = 4 (from screenshot)
- `activeTasks` = 8 (from metricsData.state_breakdown.STARTED)
- **Calculation**: `(8 / (2 * 4)) * 100 = (8 / 8) * 100 = 100%`

**Is This Correct?**: 
- **Technically yes**, if 2 workers with 4× concurrency can handle 8 tasks max, and 8 are running, load is 100%.
- **But misleading**, because 24 tasks are queued waiting to run, suggesting the system is overwhelmed.

**Root Cause**: 
- Concurrency value might be wrong (showing 4× but actual might be higher)
- OR the system is actually at 100% capacity

**Recommendation**: Verify actual worker concurrency settings in Celery config.

---

## Summary of Data Flow Issues

### What Works ✅
1. `/api/celery/metrics` endpoint returns data correctly
2. `/api/celery/tasks/active` and `/api/celery/tasks/recent` work
3. `/api/celery/workers` and `/api/celery/workers/activity` likely work (need to verify)
4. Metrics panels (SystemHealth, Throughput, Resource) render correctly with data

### What's Broken ❌
1. **WebSocket event stream is empty** - no events being emitted to MonitoringEventBus
2. **Event counter buttons show all zeros** - no events in stream to count
3. **Warning count is zero** - log warnings not emitted to event bus

### What's Confusing 🤔
1. **"Active Tasks" terminology** - running vs queued distinction unclear
2. **Queue depth breakdown** - per-worker details confusing in UI
3. **System Load 100%** - accurate but alarming (need to investigate capacity)

---

## Recommended Fixes

### Priority 1: Fix WebSocket Event Emission
**Problem**: No events being emitted to MonitoringEventBus  
**Solution**: Add event emissions at key points in the codebase:

1. **Task Events**:
   - Emit `task_created` when Celery task is queued
   - Emit `task_started` when task execution begins
   - Emit `task_completed` / `task_failed` on task finish

2. **Agent Events**:
   - Emit `agent_invoked` when agent processes a message
   - Emit `agent_tool_call` when agent uses a tool
   - Emit `agent_completed` when agent finishes response

3. **Workflow Events**:
   - Emit `workflow_started` / `workflow_completed` / `workflow_failed`
   - These already exist in `modules/workflows/executor.py` but might not be reaching frontend

4. **Log Events**:
   - Ensure `EventBusErrorHandler` is properly registered for ERROR/WARNING logs
   - Verify logs are being emitted to event bus

**Implementation**:
```python
# Example: In Celery task decorator
from modules.monitoring.event_bus import emit_monitoring_event_sync

@celery_app.task(bind=True)
def some_task(self, **kwargs):
    emit_monitoring_event_sync(
        event_type=MonitoringEventType.TASK_STARTED,
        task_id=self.request.id,
        task_name=self.name,
        ecosystem_id=kwargs.get('ecosystem_id')
    )
    # ... task logic ...
```

### Priority 2: Add Real-Time Metrics to Event Bus
**Problem**: Metrics only update every 10 seconds via polling  
**Solution**: Emit metrics updates via WebSocket for true real-time display

```python
# In metrics calculation
await emit_monitoring_event(
    event_type=MonitoringEventType.METRICS_UPDATE,
    metrics=metrics_data
)
```

### Priority 3: Clarify UI Terminology
**Problem**: "Active Tasks" is ambiguous  
**Solution**: Show both metrics clearly:
- **Running**: Tasks actively executing (8)
- **Queued**: Tasks waiting to execute (24)
- **Total Active**: Running + Queued (32)

### Priority 4: Improve Queue Depth Display
**Problem**: Per-worker breakdown is confusing  
**Solution**: Either:
1. Show aggregated totals only (24 tasks in high priority)
2. OR show per-worker details in expandable section

### Priority 5: Investigate Worker Capacity
**Problem**: System Load showing 100%  
**Action Items**:
1. Verify actual worker concurrency settings in Celery config
2. Check if workers are truly at capacity or if calculation is wrong
3. Consider increasing worker concurrency if system is overwhelmed

---

## Files to Modify

### Backend Event Emissions
1. `modules/celery_tasks.py` - Add task lifecycle events
2. `modules/conversations/executor.py` - Add agent invocation events
3. `modules/workflows/executor.py` - Verify workflow events are emitted
4. `modules/log_handlers/event_bus_handler.py` - Ensure log events work

### Frontend Display
1. `frontend/src/pages/MonitoringPage.tsx` - Update event counting logic
2. `frontend/src/components/monitoring/SystemHealthPanel.tsx` - Add fallback for warningCount
3. `frontend/src/components/monitoring/ResourcePanel.tsx` - Clarify active vs queued

### API Endpoints
1. `modules/api/celery_monitoring.py` - Add warning count to metrics response
2. `modules/api/monitoring_websocket.py` - Verify event emission

---

## Next Steps

1. **Immediate**: Test WebSocket connection and log what events (if any) are being emitted
2. **Short-term**: Add comprehensive event emissions across codebase
3. **Medium-term**: Refactor monitoring to use event-driven architecture consistently
4. **Long-term**: Consider replacing some polling with real-time WebSocket updates

---

## Testing Plan

After implementing fixes:

1. **WebSocket Events**:
   - Open `/monitoring` page
   - Trigger a background task (e.g., document upload)
   - Verify `task_created` event appears in WebSocket stream
   - Verify event counter buttons update

2. **Metrics Accuracy**:
   - Compare Flower UI counts with monitoring page counts
   - Verify queue depths match `celery inspect reserved`
   - Check worker counts match `celery inspect active_queues`

3. **Real-Time Updates**:
   - Open monitoring page
   - Watch counters update as tasks execute
   - Verify no stale data (should update within 10 seconds max)

---

## Conclusion

The monitoring page **is partially wired** but key event emissions are missing, causing:
- Event counters showing 0
- Warning counts showing 0
- Confusing terminology around "active" tasks

The metrics panels are working correctly with data from `/api/celery/metrics`, but the WebSocket event stream is essentially empty.

**Root Cause**: Event emission is not comprehensive across the codebase. The infrastructure exists (`MonitoringEventBus`, WebSocket endpoint), but events aren't being emitted at the right places.

**Solution**: Add event emissions at key points (task lifecycle, agent invocations, workflow execution, log errors) to populate the real-time stream.

