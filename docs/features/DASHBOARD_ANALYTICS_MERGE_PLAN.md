# Dashboard & Analytics Merge Plan

**Status**: ✅ COMPLETE  
**Created**: 2025-11-08  
**Completed**: 2025-11-08  
**Version**: 0.32.2  
**Goal**: Consolidate Dashboard and Analytics into a single unified view using Snapshot/Expanded density modes

---

## Problem Statement

Currently, Dashboard and Analytics are two separate pages that show nearly identical content:
- Both have the same Tool Analytics, Retry Analytics, Performance Analytics sections
- Both show similar metrics bands with slight variations
- Both use the same filters (scope, time range, density)
- The distinction between them is unclear to users

**The Snapshot/Expanded toggle already provides the differentiation we need:**
- **Snapshot** = Quick overview, high-level status
- **Expanded** = Deep dive, detailed analytics

---

## Proposed Solution

### Single Unified View: "Dashboard"
- **Route**: `/ecosystem/{slug}/dashboard` (remove `/analytics` route)
- **Navigation**: Single "Dashboard" menu item (remove "Analytics" menu item)
- **Modes**:
  - **Snapshot**: Quick overview (current state, key metrics, recent activity)
  - **Expanded**: Comprehensive analytics (trends, deep dives, comparisons, predictions)

---

## Content Distribution

### SNAPSHOT Mode (Quick Overview)
**Goal**: Answer "What's happening right now?"

**Platform Scope (Superuser)**:
```
Metrics Band:
├─ Ecosystems (total/active)
├─ Platform Users
├─ Agents
├─ Conversations
├─ Avg Response Time
└─ Cost (time range)

Cards (3-column grid):
├─ Ecosystem activity (top 5)
├─ Popular agents (top 5)
└─ System overview (status, uptime, DB/storage usage)
```

**Ecosystem Scope (Admin)**:
```
Metrics Band:
├─ Members
├─ Agents
├─ Conversations
├─ Cost
├─ Completion rate
└─ Engagement

Cards (2-column grid):
├─ Activity trends (line chart)
├─ Top agents (top 5)
├─ Cost summary
└─ Recent activity
```

### EXPANDED Mode (Deep Dive)
**Goal**: Answer "What are the patterns and how do we optimize?"

**Platform Scope (Superuser)**:
```
All Snapshot content +

Growth & Trends:
├─ Growth trends chart (users, agents, conversations)
├─ Cost by ecosystem (donut chart)
└─ Cost by provider (bar chart)

Leaderboards (3-column):
├─ Ecosystem activity (top 10)
├─ Popular agents (top 10)
└─ Expensive conversations (top 10)

System Health & Monitoring:
├─ System health details (CPU, memory, disk, DB connections)
├─ Operational alerts (recent errors)
├─ Database health (all ecosystems)
└─ Prometheus metrics (LLM/tool/agent rates & latency)

Advanced Analytics:
├─ Workflow Analytics (execution metrics, node performance)
└─ Enhanced Tool Analytics (time-series, percentiles, comparison)
```

**Ecosystem Scope (Admin)**:
```
All Snapshot content +

Operational Analytics:
├─ Tool Analytics (usage, success rates)
├─ Retry Analytics
├─ Performance Analytics
├─ Voice Analytics
└─ Voice Monitoring

Deep Dive:
├─ Workflow Analytics (if workflows executed)
├─ Enhanced Tool Analytics (if tools used)
├─ Agent performance comparison
└─ User engagement trends

System:
├─ Operational alerts
└─ Predictive insights (placeholders)
```

---

## Implementation Plan

### Phase 1: Content Audit ✅
**Files to Analyze**:
- `frontend/src/features/dashboard/DashboardView.tsx`
- `frontend/src/features/analytics/AnalyticsView.tsx`

**Audit Results**:

| Content Section | Dashboard | Analytics | Keep In | Notes |
|----------------|-----------|-----------|---------|-------|
| Metrics Band | ✅ Platform/Ecosystem | ✅ Ecosystem focus | Both modes | Different metrics per mode |
| Activity Trends | ✅ | ✅ | Snapshot | Same content |
| Top Agents | ✅ | ✅ | Snapshot | Same content |
| Cost Summary | ✅ | ✅ | Snapshot | Same content |
| Growth Trends | ✅ Platform | ❌ | Expanded | Platform only |
| Cost Breakdown | ✅ Platform | ✅ Ecosystem | Expanded | Different per scope |
| Tool Analytics | ✅ | ✅ | Expanded | **Duplicate - consolidate** |
| Retry Analytics | ✅ | ✅ | Expanded | **Duplicate - consolidate** |
| Performance Analytics | ✅ | ✅ | Expanded | **Duplicate - consolidate** |
| Voice Analytics | ✅ | ✅ | Expanded | **Duplicate - consolidate** |
| Voice Monitoring | ❌ | ✅ | Expanded | Add to unified |
| System Health | ✅ Platform | ❌ | Expanded | Platform only |
| Database Health | ✅ Platform | ❌ | Expanded | Platform only |
| Prometheus Metrics | ✅ Platform | ❌ | Expanded | Platform only |
| Operational Alerts | ❌ | ✅ | Expanded | Add to unified |
| Workflow Analytics | ❌ | ✅ | Expanded | Add to unified |
| Enhanced Tool Analytics | ❌ | ✅ | Expanded | Add to unified |
| Predictive Insights | ✅ | ✅ | Expanded | Same content |

---

### Phase 2: Hook Consolidation

**Current State**:
- `useDashboardData.ts` - Fetches dashboard metrics
- `useAnalyticsData.ts` - Fetches analytics metrics
- `useDashboardScope.ts` - Shared scope management ✅

**Target State**:
- **Merge into**: `useDashboardData.ts` (keep the name, it's already well-known)
- **Consolidate API calls**: Remove duplicates, fetch everything once

**New Hook Structure**:
```typescript
// frontend/src/features/dashboard/hooks/useDashboardData.ts

interface UnifiedDashboardData {
  // Snapshot mode essentials
  stats: Stats
  overview: Overview
  costs: CostSummary
  growth: GrowthTrends
  health: HealthSummary
  
  // Expanded mode additions
  toolAnalytics: ToolAnalytics
  retryAnalytics: RetryAnalytics
  performanceAnalytics: PerformanceAnalytics
  voiceAnalytics: VoiceAnalytics
  voiceMonitoring: VoiceMonitoring
  workflowAnalytics: WorkflowAnalytics
  enhancedToolAnalytics: EnhancedToolAnalytics
  operationalAlerts: Alert[]
  databaseHealth: DatabaseHealth
  prometheusMetrics: PrometheusMetrics
  
  // Leaderboards
  popularAgents: Agent[]
  expensiveConversations: Conversation[]
  ecosystemComparison: Ecosystem[]
}

export const useDashboardData = ({
  scopeType,
  ecosystemId,
  timeRange
}) => {
  return useQuery({
    queryKey: ['unified-dashboard', scopeType, ecosystemId, timeRange],
    queryFn: async () => {
      // Fetch ALL data in parallel
      // Components decide what to render based on density mode
      const results = await Promise.all([
        // Core data (for Snapshot)
        getStats(),
        getOverview(),
        getCosts(),
        
        // Extended data (for Expanded)
        getToolAnalytics().catch(() => null),
        getWorkflowAnalytics().catch(() => null),
        // ... etc
      ])
      
      return buildUnifiedData(results)
    }
  })
}
```

---

### Phase 3: Component Structure

**New File Structure**:
```
frontend/src/features/dashboard/
  DashboardView.tsx                    # Single unified view
  hooks/
    useDashboardData.ts                # Merged hook
    useDashboardScope.ts               # Keep as-is ✅
  components/
    DashboardFilters.tsx               # Keep as-is ✅
    InsightPrimitives.tsx              # Keep as-is ✅
    
    # Snapshot mode components
    SnapshotView.tsx                   # Lightweight overview
    
    # Expanded mode components  
    ExpandedView.tsx                   # Comprehensive view
    
    # Shared sections
    sections/
      MetricsSection.tsx
      ActivitySection.tsx
      CostSection.tsx
      LeaderboardSection.tsx
      
    # Expanded-only sections
    analytics/
      ToolAnalyticsSection.tsx         # From both views
      RetryAnalyticsSection.tsx        # From both views
      PerformanceAnalyticsSection.tsx  # From both views
      VoiceAnalyticsSection.tsx        # From both views
      VoiceMonitoringSection.tsx       # From Analytics
      WorkflowAnalyticsSection.tsx     # From Analytics
      EnhancedToolAnalyticsSection.tsx # From Analytics
      
    # Platform-only sections
    platform/
      SystemHealthSection.tsx          # From Dashboard
      DatabaseHealthSection.tsx        # From Dashboard
      PrometheusMetricsSection.tsx     # From Dashboard
      
frontend/src/features/analytics/     # DELETE entire directory
```

**New DashboardView Structure**:
```typescript
const DashboardView = () => {
  const { scope, setScopeType, setTimeRange, setDensity, ... } = useDashboardScope()
  const { data, isLoading, error } = useDashboardData({ 
    scopeType: scope.scopeType,
    ecosystemId: scope.ecosystemId,
    timeRange: scope.timeRange
  })
  
  return (
    <Box>
      <DashboardFilters {...filterProps} />
      
      {scope.density === 'summary' ? (
        <SnapshotView data={data} scope={scope} />
      ) : (
        <ExpandedView data={data} scope={scope} />
      )}
    </Box>
  )
}
```

---

### Phase 4: API Endpoint Consolidation

**Current Endpoints** (many duplicates between dashboard/analytics):

**Dashboard-specific**:
- `GET /api/analytics/platform-stats`
- `GET /api/analytics/costs/platform`
- `GET /api/analytics/growth-trends/platform`
- `GET /api/system-health`
- `GET /api/admin/database-health`
- `GET /api/metrics/summary` (Prometheus)

**Analytics-specific**:
- `GET /api/analytics/platform-overview` ← Redundant with platform-stats
- `GET /api/analytics/ecosystem/{id}` ← Overlaps with ecosystem-stats
- `GET /api/workflows/analytics/*` (3 endpoints)
- `GET /api/tools/timeseries`
- `GET /api/tools/comparison`

**Shared** (used by both):
- Tool analytics
- Retry analytics  
- Performance analytics
- Voice analytics
- Log stats

**Action Items**:
1. ✅ **Keep** all unique endpoints (no changes needed)
2. ✅ **Consolidate** redundant endpoints:
   - Remove `/api/analytics/platform-overview` (use `/api/analytics/platform-stats`)
   - Document which endpoint serves which purpose
3. ✅ **No new endpoints needed** - all data already available

---

### Phase 5: Routing Changes

**Current Routes**:
```typescript
// frontend/src/App.tsx or routing config
<Route path="/ecosystem/:slug/dashboard" element={<DashboardPage />} />
<Route path="/ecosystem/:slug/analytics" element={<AnalyticsPage />} />  // REMOVE
```

**New Routes**:
```typescript
<Route path="/ecosystem/:slug/dashboard" element={<DashboardPage />} />
// Redirect old analytics route for backward compatibility
<Route path="/ecosystem/:slug/analytics" element={<Navigate to="../dashboard" replace />} />
```

**Page Components**:
```typescript
// frontend/src/pages/DashboardPage.tsx
export const DashboardPage = () => {
  return <DashboardView />  // Now contains everything
}

// frontend/src/pages/AnalyticsPage.tsx - DELETE
```

---

### Phase 6: Navigation Updates

**Current Sidebar**:
```typescript
{
  itemKey: 'dashboard',
  label: 'Dashboard',
  description: 'Overview of activity and status',
  icon: <DashboardIcon />,
  path: '/ecosystem/admin/dashboard'
},
{
  itemKey: 'analytics',  // REMOVE
  label: 'Analytics',
  description: 'Usage, costs, and performance trends',
  icon: <AnalyticsIcon />,
  path: '/ecosystem/admin/analytics'
}
```

**New Sidebar**:
```typescript
{
  itemKey: 'dashboard',
  label: 'Dashboard',
  description: 'Analytics and operational insights',  // Updated
  icon: <DashboardIcon />,
  path: '/ecosystem/admin/dashboard'
}
```

**Tooltip/Hint**:
Add a small hint in the Dashboard filters:
```
"Use Snapshot for quick overview or Expanded for detailed analytics"
```

---

### Phase 7: Migration Checklist

#### Frontend Changes
- [ ] Create `SnapshotView.tsx` and `ExpandedView.tsx` components
- [ ] Merge `useDashboardData` and `useAnalyticsData` hooks
- [ ] Move all analytics sections to `dashboard/components/analytics/`
- [ ] Update `DashboardView.tsx` to use new structure
- [ ] Add redirect from `/analytics` to `/dashboard`
- [ ] Update sidebar to remove Analytics menu item
- [ ] Delete `frontend/src/features/analytics/` directory
- [ ] Delete `frontend/src/pages/AnalyticsPage.tsx`

#### Backend Changes  
- [ ] Document endpoint consolidation (no code changes needed)
- [ ] Add deprecation notice to redundant endpoints (optional)

#### Documentation
- [ ] Update `DASHBOARD_ANALYTICS_REDESIGN.md` with merge details
- [ ] Update README with new navigation structure
- [ ] Update `.cursorrules` to reflect single Dashboard view
- [ ] Create migration guide for users

#### Testing
- [ ] Verify Snapshot mode shows correct content
- [ ] Verify Expanded mode shows correct content  
- [ ] Verify Platform scope works correctly
- [ ] Verify Ecosystem scope works correctly
- [ ] Test density toggle transitions smoothly
- [ ] Verify all data loads correctly
- [ ] Check for broken links/routes
- [ ] Test backward compatibility redirect

---

## Benefits

### For Users
✅ **Clarity**: One place for all analytics, clear Snapshot vs Expanded distinction  
✅ **Simplicity**: Less navigation, fewer clicks  
✅ **Consistency**: Same interface for overview and deep dive  
✅ **Discoverability**: Users naturally explore Expanded mode from Snapshot

### For Developers
✅ **Reduced Duplication**: ~40% less component code  
✅ **Single Source of Truth**: One data hook, one view structure  
✅ **Easier Maintenance**: Update one place instead of two  
✅ **Clearer Architecture**: Density modes map directly to use cases

### For the Codebase
✅ **Delete**:
  - `frontend/src/features/analytics/` (~1,500 lines)
  - `frontend/src/pages/AnalyticsPage.tsx` (~50 lines)
  - Duplicate sections in both views (~800 lines)
  
✅ **Consolidate**:
  - 2 data hooks → 1 hook
  - 2 views → 1 view with 2 modes
  - 2 navigation items → 1 item

**Total Code Reduction**: ~2,350 lines removed, ~500 lines consolidated

---

## Risks & Mitigations

### Risk 1: Users expect separate Analytics page
**Mitigation**: 
- Redirect old route with `?density=expanded` to show deep view immediately
- Add tooltip: "Tip: Use Expanded mode for detailed analytics"

### Risk 2: Too much data fetching for Snapshot mode
**Mitigation**:
- Use lazy loading: Only fetch Expanded data when density changes
- Or: Fetch all in parallel but with lower priority for expanded data
- Cache results effectively with React Query

### Risk 3: Breaking existing bookmarks/links
**Mitigation**:
- Keep redirect route forever: `/analytics` → `/dashboard`
- Preserve query params when redirecting

---

## Success Criteria

✅ Single Dashboard page serves all analytics needs  
✅ Snapshot mode loads < 1s  
✅ Expanded mode loads < 2s  
✅ No duplicate content between modes  
✅ All functionality preserved  
✅ Navigation simplified (one menu item)  
✅ Code reduction of ~2,000+ lines  
✅ Zero broken links or routes  
✅ User confusion eliminated (based on feedback)

---

## Rollout Plan

### Step 1: Create Feature Branch
```bash
git checkout -b feature/merge-dashboard-analytics
```

### Step 2: Implement in Order
1. Create new section components
2. Create SnapshotView and ExpandedView
3. Merge data hooks
4. Update DashboardView to use new structure
5. Add routing redirect
6. Update navigation
7. Delete old analytics feature

### Step 3: Test Thoroughly
- Manual testing of all modes/scopes
- Check all data displays correctly
- Verify no console errors
- Test loading states

### Step 4: Deploy
- Merge to main
- Deploy backend (no changes needed)
- Deploy frontend
- Monitor for issues

### Step 5: Clean Up
- After 1 week with no issues, mark analytics endpoints as deprecated (comments only)
- Update all documentation
- Archive old analytics code for reference

---

## Timeline Estimate

- **Phase 1-2**: Content audit & hook design - 1 hour ✅ (Done in this doc)
- **Phase 3-4**: Component refactoring - 3-4 hours
- **Phase 5-6**: Routing & navigation - 1 hour
- **Phase 7**: Testing & documentation - 2 hours

**Total**: ~7-8 hours of focused development

---

## Implementation Summary

### ✅ All Phases Completed

1. ✅ **Phase 1**: Audit and map content
2. ✅ **Phase 2**: Design unified structure
3. ✅ **Phase 3**: Merge DashboardView and AnalyticsView components
4. ✅ **Phase 4**: Consolidate data hooks
5. ✅ **Phase 5**: Update routing and navigation
6. ✅ **Phase 6**: Clean up unused files and endpoints
7. ✅ **Phase 7**: Update documentation

### Key Decisions

**Panel-Based Architecture**: Instead of a direct merge, implemented a modular panel-based architecture to address modularity concerns raised during implementation. This provides:
- 12 reusable panels that self-configure visibility
- Central PanelRegistry for easy panel management
- DashboardOrchestrator for automatic rendering
- Massive code reduction: 77-line DashboardView vs. 1,569 lines before

See `docs/features/DASHBOARD_PANEL_ARCHITECTURE.md` for complete architecture details.

### Results

- ✅ Single unified Dashboard view
- ✅ Snapshot/Expanded toggle provides clear UX differentiation
- ✅ Removed `/analytics` route and menu item
- ✅ Consolidated data fetching (useDashboardData)
- ✅ Removed ~1,600 lines of duplicate code
- ✅ Created modular, maintainable architecture
- ✅ All functionality preserved

