# Monitoring Dashboard Visualization Panels

**Status**: Proposal  
**Created**: 2025-01-13  
**Author**: AI Assistant  

---

## Executive Summary

This document proposes **3 square visualization panels** for the top of the `/monitoring` page that provide at-a-glance operational awareness through contextually grouped, real-time metrics.

### Design Philosophy

1. **Information Density**: Each panel maximizes useful data within a compact space
2. **Visual Hierarchy**: Most critical metrics are larger and prominently positioned
3. **Contextual Grouping**: Related metrics are grouped to tell a coherent story
4. **Actionable Insights**: Each panel answers a specific operational question
5. **Real-Time Updates**: All data refreshes automatically (10s polling)

---

## Panel 1: System Health Score 🏥

**Primary Question**: *"Is the system healthy right now?"*

### Visual Design
```
┌─────────────────────────────┐
│  SYSTEM HEALTH              │
│                             │
│      ┌───────────┐          │
│      │           │          │
│      │    92%    │ Doughnut │
│      │  Healthy  │  Chart   │
│      │           │          │
│      └───────────┘          │
│                             │
│  ✅ 145 Success  ⚠️ 8 Warn  │
│  ❌ 12 Errors   ⏳ 3 Active │
└─────────────────────────────┘
```

### Data Sources
- **Primary Metric**: Overall health score (0-100%)
  - Calculated from: `(success_count / total_tasks) * 100` over last hour
- **Secondary Metrics**: 
  - Success count (green)
  - Warning count (yellow, from log_warning events)
  - Error count (red, from task failures + log errors)
  - Active tasks (blue)

### Visualization
- **Chart Type**: Doughnut (center: health %, ring: success/error ratio)
- **Color Coding**:
  - 90-100%: Green (healthy)
  - 70-89%: Yellow (degraded)
  - <70%: Red (unhealthy)
- **Bottom Stats**: 4 chips with icon + count

### Calculation Logic
```typescript
const calculateHealthScore = (metrics: MetricsData) => {
  const { success_count, failure_count, total_tasks } = metrics;
  
  if (total_tasks === 0) return 100; // No tasks = healthy by default
  
  const successRate = (success_count / total_tasks) * 100;
  
  // Weighted: 70% success rate, 30% error severity
  const errorSeverity = failure_count > 10 ? -10 : -failure_count;
  const healthScore = Math.max(0, Math.min(100, successRate + errorSeverity));
  
  return Math.round(healthScore);
};
```

### User Benefit
**At a glance**, operators know:
- ✅ If the system is operating normally
- ⚠️ If there are warnings requiring attention
- ❌ If errors need immediate investigation
- 🔄 Current workload (active tasks)

---

## Panel 2: Task Throughput & Performance ⚡

**Primary Question**: *"How fast and reliably are tasks completing?"*

### Visual Design
```
┌─────────────────────────────┐
│  TASK PERFORMANCE           │
│                             │
│  24.5 tasks/min  ↑ +15%    │
│                             │
│  ┌─────────────────────┐   │
│  │  Line Chart:        │   │
│  │  Last 6 Hours       │   │
│  │  ╱╲  ╱╲╱╲           │   │
│  │ ╱  ╲╱    ╲_         │   │
│  └─────────────────────┘   │
│                             │
│  Avg: 2.3s  P95: 8.1s      │
└─────────────────────────────┘
```

### Data Sources
- **Primary Metric**: Tasks per minute (throughput)
  - From: `metrics.throughput_per_minute`
- **Trend**: Percentage change vs previous hour
- **Time Series**: Throughput over last 6 hours (12 data points, 30min intervals)
- **Secondary Metrics**:
  - Average duration: `metrics.avg_duration_seconds`
  - P95 duration: (would need to add to backend, or show max for now)

### Visualization
- **Chart Type**: Line chart (sparkline style, compact)
- **Y-Axis**: Tasks/min
- **X-Axis**: Time (last 6h, showing only hour labels)
- **Colors**:
  - Line: Blue
  - Area fill: Light blue (transparent)
  - Trend arrow: Green (up) / Red (down)

### Calculation Logic
```typescript
const calculateThroughputTrend = (currentThroughput: number, previousThroughput: number) => {
  if (previousThroughput === 0) return 0;
  
  const change = ((currentThroughput - previousThroughput) / previousThroughput) * 100;
  return Math.round(change);
};

// For time series, maintain a rolling buffer of the last 12 throughput readings
const throughputHistory = [21.3, 22.1, 24.5, 23.8, 24.5, ...]; // last 6 hours
```

### User Benefit
**At a glance**, operators know:
- ⚡ Current system throughput
- 📈 Whether performance is improving or degrading
- ⏱️ Expected task completion times
- 🔍 Historical performance patterns (peaks/valleys)

---

## Panel 3: Resource Utilization 🔧

**Primary Question**: *"Are workers and queues healthy?"*

### Visual Design
```
┌─────────────────────────────┐
│  WORKERS & QUEUES           │
│                             │
│  3/4 Workers Active         │
│                             │
│  ┌─────────────────────┐   │
│  │ High:   ███░  3     │   │
│  │ Default: ██░░  2    │   │
│  │ Low:    ░░░░  0     │   │
│  └─────────────────────┘   │
│                             │
│  Load: 45%  Capacity: OK   │
└─────────────────────────────┘
```

### Data Sources
- **Primary Metric**: Active worker count
  - From: `workerActivity.workers` count
- **Queue Depths**: 
  - High priority: `queue_depths.high_priority`
  - Default: `queue_depths.default`
  - Low priority: `queue_depths.low_priority`
- **Secondary Metrics**:
  - System load: `(active_tasks / (worker_count * concurrency)) * 100`
  - Capacity status: "OK" if load < 80%, "High" if 80-95%, "Critical" if >95%

### Visualization
- **Chart Type**: Horizontal bar chart (queue depths)
- **Color Coding**:
  - High priority: Red
  - Default: Blue
  - Low priority: Gray
- **Progress Bars**: Each queue shows:
  - Filled portion: Current queue depth
  - Max width: 10 tasks (scales if exceeded)
  - Number label: Task count

### Calculation Logic
```typescript
const calculateSystemLoad = (activeTasks: number, workerCount: number, concurrency: number) => {
  const totalCapacity = workerCount * concurrency;
  if (totalCapacity === 0) return 0;
  
  const load = (activeTasks / totalCapacity) * 100;
  return Math.round(load);
};

const getCapacityStatus = (load: number) => {
  if (load < 80) return { label: 'OK', color: 'success.main' };
  if (load < 95) return { label: 'High', color: 'warning.main' };
  return { label: 'Critical', color: 'error.main' };
};
```

### User Benefit
**At a glance**, operators know:
- 👷 How many workers are operational
- 📦 Queue backlogs (which priority levels need attention)
- 🎯 Whether system has capacity for more work
- 🚨 If resources are at critical levels

---

## Technical Implementation

### Component Structure

```
MonitoringPage.tsx
├── MetricsPanels (NEW)
│   ├── SystemHealthPanel
│   │   ├── Doughnut Chart (chart.js)
│   │   └── Stat Chips
│   ├── ThroughputPanel
│   │   ├── Line Chart (chart.js)
│   │   └── Duration Stats
│   └── ResourcePanel
│       ├── Horizontal Bar Chart (chart.js)
│       └── Capacity Indicator
└── [Existing event stream, tabs, etc.]
```

### Data Flow

```typescript
// In MonitoringPage.tsx
const [metricsData, setMetricsData] = useState<MetricsData | null>(null);

useEffect(() => {
  const fetchMetrics = async () => {
    const response = await api.get('/api/celery/metrics', {
      params: { time_window: 3600 } // Last hour
    });
    setMetricsData(response.data);
  };
  
  // Initial fetch
  fetchMetrics();
  
  // Poll every 10 seconds
  const interval = setInterval(fetchMetrics, 10000);
  return () => clearInterval(interval);
}, []);
```

### Layout (MUI Grid)

```tsx
<Grid container spacing={2} sx={{ mb: 3 }}>
  <Grid item xs={12} md={4}>
    <SystemHealthPanel data={metricsData} />
  </Grid>
  <Grid item xs={12} md={4}>
    <ThroughputPanel data={metricsData} history={throughputHistory} />
  </Grid>
  <Grid item xs={12} md={4}>
    <ResourcePanel 
      data={metricsData} 
      workerActivity={workerActivity}
      queueInfo={queueInfo}
    />
  </Grid>
</Grid>
```

---

## Data Requirements

### Existing APIs (Ready to Use)
✅ `/api/celery/metrics` - Provides:
- `total_tasks`, `success_count`, `failure_count`
- `success_rate`, `avg_duration_seconds`
- `throughput_per_minute`
- `state_breakdown`, `task_type_breakdown`
- `queue_depths` (high/default/low)

✅ `/api/celery/workers/activity` - Provides:
- Worker count and status
- `current_tasks_count`, `queued_tasks_count`
- `concurrency` (tasks per worker)

### New Requirements
⚠️ **Missing**: Historical throughput data for time series chart

**Solution Options**:
1. **Client-Side Buffer** (Quick): Store last 12 readings in component state
2. **Redis Cache** (Better): Store hourly throughput in Redis with TTL
3. **Database** (Best): Create `metrics_snapshots` table for historical data

**Recommendation**: Start with #1 (client buffer), upgrade to #2 if needed.

---

## Visual Mockup

```
┌──────────────────────────────────────────────────────────────────────┐
│  Real-Time Monitoring                                     [Platform ▼]│
├──────────────────────────────────────────────────────────────────────┤
│                                                                        │
│  ┌────────────────┐  ┌────────────────┐  ┌────────────────┐        │
│  │ SYSTEM HEALTH  │  │ TASK PERF      │  │ WORKERS/QUEUES │        │
│  │                │  │                │  │                │        │
│  │   ┌──────┐     │  │  24.5/min ↑15% │  │  3/4 Active    │        │
│  │   │      │     │  │  ┌──────────┐  │  │  ┌──────────┐  │        │
│  │   │ 92%  │     │  │  │╱╲  ╱╲╱╲  │  │  │  │H: ███░ 3 │  │        │
│  │   │      │     │  │  │  ╲╱    ╲_│  │  │  │D: ██░░ 2 │  │        │
│  │   └──────┘     │  │  └──────────┘  │  │  │L: ░░░░ 0 │  │        │
│  │                │  │  Avg: 2.3s     │  │  └──────────┘  │        │
│  │  ✅145 ⚠️8     │  │  P95: 8.1s     │  │  Load: 45% OK  │        │
│  │  ❌12  ⏳3     │  │                │  │                │        │
│  └────────────────┘  └────────────────┘  └────────────────┘        │
│                                                                        │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │  [Active Events] [Background Tasks] [Job Workers]          │   │
│  │                                                             │   │
│  │  Event Stream...                                           │   │
│  └──────────────────────────────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────────────┘
```

---

## Benefits Summary

### For Operators
1. **Situational Awareness**: Understand system state in < 3 seconds
2. **Proactive Intervention**: Spot degradation before failures cascade
3. **Resource Planning**: Know when to scale workers
4. **Historical Context**: See trends, not just snapshots

### For System
1. **Reduced MTTR**: Faster diagnosis of issues
2. **Better Capacity Planning**: Data-driven scaling decisions
3. **Performance Baseline**: Establish normal operating ranges
4. **Audit Trail**: Understand what happened during incidents

### Why These 3 Panels?

| Panel | Answers | Drives Action |
|-------|---------|---------------|
| **Health** | "Is everything OK?" | Investigate errors |
| **Throughput** | "Are we keeping up?" | Optimize slow tasks |
| **Resources** | "Do we have capacity?" | Scale workers |

These are the **3 most critical questions** an operator asks when opening `/monitoring`.

---

## Implementation Priority

### Phase 1: Core Panels (2-3 hours)
- [ ] Create `SystemHealthPanel.tsx` with Doughnut chart
- [ ] Create `ThroughputPanel.tsx` with Line chart
- [ ] Create `ResourcePanel.tsx` with Horizontal Bar chart
- [ ] Integrate into `MonitoringPage.tsx`
- [ ] Add metrics polling logic
- [ ] Test with real data

### Phase 2: Polish (1-2 hours)
- [ ] Add loading states
- [ ] Add error boundaries
- [ ] Responsive breakpoints (stack on mobile)
- [ ] Color theme compatibility (dark mode)
- [ ] Accessibility (ARIA labels)

### Phase 3: Enhancements (Future)
- [ ] Historical throughput storage (Redis)
- [ ] P95 duration calculation (backend)
- [ ] Click-through to filtered views
- [ ] Export metrics to CSV
- [ ] Alerting thresholds (configurable)

---

## Alternative Designs Considered

### ❌ Single Large Chart
**Rejected**: Too much cognitive load, hard to scan quickly

### ❌ 4-6 Small Panels
**Rejected**: Information fragmentation, user has to mentally integrate data

### ❌ Text-Only Stats
**Rejected**: No visual pattern recognition, boring, hard to spot trends

### ✅ 3 Square Panels (Selected)
**Why**: Balances information density, visual appeal, and scannability. Follows POS system design (Square Terminal, Toast), which is a project design goal.

---

## Success Metrics

After implementation, measure:
1. **Time to Diagnosis**: How long to identify issue root cause
2. **False Positives**: Are panels showing misleading data?
3. **User Engagement**: Do operators use these panels or ignore them?
4. **Actionability**: Do panels lead to proactive interventions?

---

## Conclusion

These 3 panels transform `/monitoring` from a **reactive log viewer** into a **proactive operations dashboard**. They answer the most critical operational questions at a glance, using real-time data and proven visualization patterns.

**Next Step**: Approve design and implement Phase 1.

