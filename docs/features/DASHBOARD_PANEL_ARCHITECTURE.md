# Dashboard Panel-Based Architecture

**Status**: 📋 Design Document  
**Created**: 2025-11-08  
**Goal**: Create a modular, component-based panel system for the unified Dashboard

---

## Problem

Merging Dashboard (827 lines) + Analytics (742 lines) would create a 1,500+ line monolith that's hard to:
- Navigate and understand
- Maintain and modify
- Test in isolation
- Reorder or configure

---

## Solution: Panel Registry Architecture

### Core Concept
Each "section" of the dashboard is a **self-contained Panel component** that:
- Declares its own visibility rules (scope, density, role)
- Manages its own data needs
- Handles its own loading/error states
- Can be reordered via simple config

### Architecture Diagram

```
DashboardView (100 lines)
    ↓
DashboardOrchestrator (150 lines)
    ↓ Reads
PanelRegistry (config)
    ↓ Renders
Individual Panel Components (50-150 lines each)
```

---

## File Structure

```
frontend/src/features/dashboard/
  DashboardView.tsx                    # Entry point (100 lines)
  
  orchestrator/
    DashboardOrchestrator.tsx          # Panel renderer (150 lines)
    PanelRegistry.ts                   # Panel configuration
    types.ts                           # Panel interfaces
  
  panels/
    # Metric panels (simple)
    MetricsPanel.tsx                   # Top metrics band
    
    # Overview panels (snapshot)
    ActivityTrendsPanel.tsx
    TopAgentsPanel.tsx
    SystemOverviewPanel.tsx
    EcosystemActivityPanel.tsx
    
    # Cost panels
    CostSummaryPanel.tsx
    CostByEcosystemPanel.tsx
    CostByProviderPanel.tsx
    
    # Analytics panels (expanded)
    ToolAnalyticsPanel.tsx
    RetryAnalyticsPanel.tsx
    PerformanceAnalyticsPanel.tsx
    WorkflowAnalyticsPanel.tsx
    EnhancedToolAnalyticsPanel.tsx
    
    # System panels (platform expanded)
    SystemHealthPanel.tsx
    DatabaseHealthPanel.tsx
    PrometheusMetricsPanel.tsx
    OperationalAlertsPanel.tsx
    
    # Voice panels
    VoiceAnalyticsPanel.tsx
    VoiceMonitoringPanel.tsx
    
    # Misc
    PredictiveInsightsPanel.tsx
  
  hooks/
    useDashboardData.ts                # Unified data hook
    useDashboardScope.ts               # Scope management ✅
  
  components/
    DashboardFilters.tsx               # Command bar ✅
    InsightPrimitives.tsx              # Shared UI components ✅
```

---

## Panel Interface

Every panel follows this contract:

```typescript
// frontend/src/features/dashboard/orchestrator/types.ts

export type DensityMode = 'summary' | 'expanded'
export type ScopeType = 'platform' | 'ecosystem'

export interface PanelConfig {
  id: string
  component: React.ComponentType<PanelProps>
  
  // Visibility rules
  density: DensityMode[]              // Which modes to show in
  scope: ScopeType[]                  // Which scopes to show in
  requiresSuperuser?: boolean         // Platform-only panels
  
  // Layout
  gridColumn: {
    xs?: number    // Mobile
    sm?: number    // Tablet
    md?: number    // Desktop
    lg?: number    // Large desktop
  }
  
  // Ordering
  order: number                       // Display order (lower = first)
  section?: string                    // Optional grouping
}

export interface PanelProps {
  data: UnifiedDashboardData
  scope: DashboardScope
  isLoading?: boolean
  onRefresh?: () => void
}

// Each panel component
export interface PanelComponent {
  // The component itself
  component: React.FC<PanelProps>
  
  // Self-documented
  displayName: string
  description: string
}
```

---

## Panel Registry

Central configuration file that defines all panels:

```typescript
// frontend/src/features/dashboard/orchestrator/PanelRegistry.ts

import { PanelConfig } from './types'

// Import all panels
import { MetricsPanel } from '../panels/MetricsPanel'
import { ActivityTrendsPanel } from '../panels/ActivityTrendsPanel'
import { TopAgentsPanel } from '../panels/TopAgentsPanel'
// ... etc

export const PANEL_REGISTRY: PanelConfig[] = [
  // METRICS BAND (Always visible)
  {
    id: 'metrics',
    component: MetricsPanel,
    density: ['summary', 'expanded'],
    scope: ['platform', 'ecosystem'],
    gridColumn: { xs: 12 },
    order: 0,
    section: 'header'
  },
  
  // SNAPSHOT PANELS
  {
    id: 'activity-trends',
    component: ActivityTrendsPanel,
    density: ['summary', 'expanded'],
    scope: ['ecosystem'],
    gridColumn: { xs: 12, md: 7 },
    order: 10,
    section: 'overview'
  },
  
  {
    id: 'top-agents',
    component: TopAgentsPanel,
    density: ['summary', 'expanded'],
    scope: ['platform', 'ecosystem'],
    gridColumn: { xs: 12, md: 5 },
    order: 11,
    section: 'overview'
  },
  
  {
    id: 'system-overview',
    component: SystemOverviewPanel,
    density: ['summary'],  // Snapshot only
    scope: ['platform', 'ecosystem'],
    gridColumn: { xs: 12 },
    order: 12,
    section: 'overview'
  },
  
  // EXPANDED PANELS (Platform)
  {
    id: 'cost-by-ecosystem',
    component: CostByEcosystemPanel,
    density: ['expanded'],  // Expanded only
    scope: ['platform'],    // Platform only
    gridColumn: { xs: 12, md: 6 },
    order: 20,
    section: 'costs'
  },
  
  {
    id: 'system-health',
    component: SystemHealthPanel,
    density: ['expanded'],
    scope: ['platform'],
    requiresSuperuser: true,
    gridColumn: { xs: 12, lg: 7 },
    order: 30,
    section: 'monitoring'
  },
  
  {
    id: 'database-health',
    component: DatabaseHealthPanel,
    density: ['expanded'],
    scope: ['platform'],
    requiresSuperuser: true,
    gridColumn: { xs: 12 },
    order: 31,
    section: 'monitoring'
  },
  
  // EXPANDED PANELS (Ecosystem Analytics)
  {
    id: 'tool-analytics',
    component: ToolAnalyticsPanel,
    density: ['expanded'],
    scope: ['ecosystem'],
    gridColumn: { xs: 12, md: 6 },
    order: 40,
    section: 'analytics'
  },
  
  {
    id: 'workflow-analytics',
    component: WorkflowAnalyticsPanel,
    density: ['expanded'],
    scope: ['ecosystem'],
    gridColumn: { xs: 12 },
    order: 41,
    section: 'analytics'
  },
  
  // ... more panels
]

// Helper to get filtered panels
export function getVisiblePanels(
  density: DensityMode,
  scope: ScopeType,
  isSuperuser: boolean
): PanelConfig[] {
  return PANEL_REGISTRY
    .filter(panel => {
      // Check density
      if (!panel.density.includes(density)) return false
      
      // Check scope
      if (!panel.scope.includes(scope)) return false
      
      // Check superuser requirement
      if (panel.requiresSuperuser && !isSuperuser) return false
      
      return true
    })
    .sort((a, b) => a.order - b.order)
}

// Helper to group panels by section
export function groupPanelsBySection(panels: PanelConfig[]): Map<string, PanelConfig[]> {
  const grouped = new Map<string, PanelConfig[]>()
  
  panels.forEach(panel => {
    const section = panel.section || 'default'
    if (!grouped.has(section)) {
      grouped.set(section, [])
    }
    grouped.get(section)!.push(panel)
  })
  
  return grouped
}
```

---

## Panel Orchestrator

The brain that renders panels based on config:

```typescript
// frontend/src/features/dashboard/orchestrator/DashboardOrchestrator.tsx

import React from 'react'
import { Box, Grid, Typography } from '@mui/material'
import { getVisiblePanels, groupPanelsBySection } from './PanelRegistry'
import { DashboardScope, UnifiedDashboardData } from '../hooks/useDashboardData'
import LoadingSpinner from '../../../components/LoadingSpinner'

interface DashboardOrchestratorProps {
  data: UnifiedDashboardData | undefined
  scope: DashboardScope
  isLoading: boolean
  isSuperuser: boolean
  onRefresh: () => void
}

export const DashboardOrchestrator: React.FC<DashboardOrchestratorProps> = ({
  data,
  scope,
  isLoading,
  isSuperuser,
  onRefresh
}) => {
  // Get panels for current context
  const visiblePanels = getVisiblePanels(
    scope.density,
    scope.scopeType,
    isSuperuser
  )
  
  // Group by section for better organization
  const sections = groupPanelsBySection(visiblePanels)
  
  // Show loading state
  if (isLoading && !data) {
    return (
      <Box sx={{ p: 4, display: 'flex', justifyContent: 'center' }}>
        <LoadingSpinner message="Loading dashboard..." size="large" />
      </Box>
    )
  }
  
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
      {Array.from(sections.entries()).map(([sectionName, panels]) => (
        <Box key={sectionName}>
          {/* Optional section header */}
          {sectionName !== 'default' && sectionName !== 'header' && (
            <Typography variant="h6" sx={{ mb: 2, textTransform: 'capitalize' }}>
              {sectionName}
            </Typography>
          )}
          
          {/* Render panels in this section */}
          <Grid container spacing={3}>
            {panels.map(panel => {
              const PanelComponent = panel.component
              
              return (
                <Grid 
                  key={panel.id} 
                  item 
                  {...panel.gridColumn}
                >
                  <PanelComponent
                    data={data}
                    scope={scope}
                    isLoading={isLoading}
                    onRefresh={onRefresh}
                  />
                </Grid>
              )
            })}
          </Grid>
        </Box>
      ))}
    </Box>
  )
}
```

---

## Example Panel Component

Each panel is small, focused, and self-contained:

```typescript
// frontend/src/features/dashboard/panels/TopAgentsPanel.tsx

import React from 'react'
import { Card, CardContent, Typography } from '@mui/material'
import { PanelProps } from '../orchestrator/types'
import { LeaderboardList, EmptyState } from '../components/InsightPrimitives'
import { formatNumber } from '../../../components/AnalyticsCharts'

export const TopAgentsPanel: React.FC<PanelProps> = ({ data, scope, isLoading }) => {
  // Extract relevant data
  const agents = scope.density === 'summary' 
    ? data?.popularAgents?.slice(0, 5)
    : data?.popularAgents?.slice(0, 10)
  
  // Format for display
  const items = agents?.map(agent => ({
    primary: agent.agent_name,
    secondary: agent.ecosystem_name,
    metric: `${formatNumber(agent.conversation_count)} conv`
  })) || []
  
  return (
    <Card>
      <CardContent>
        <Typography variant="h6" sx={{ mb: 2 }}>
          Popular agents
        </Typography>
        
        {isLoading ? (
          <Typography color="text.secondary">Loading...</Typography>
        ) : items.length > 0 ? (
          <LeaderboardList items={items} maxHeight={320} />
        ) : (
          <EmptyState 
            title="No agent data" 
            description="Agent activity is unavailable." 
          />
        )}
      </CardContent>
    </Card>
  )
}

TopAgentsPanel.displayName = 'Top Agents'
```

**File Size**: ~40-50 lines per panel!

---

## Main Dashboard View

Now incredibly simple:

```typescript
// frontend/src/features/dashboard/DashboardView.tsx

import React from 'react'
import { Box, Alert, AlertTitle } from '@mui/material'
import { useSession } from '../../components/SessionManager'
import { useEcosystem } from '../../components/EcosystemProvider'
import LoadingSpinner from '../../components/LoadingSpinner'

import DashboardFilters from './components/DashboardFilters'
import { DashboardOrchestrator } from './orchestrator/DashboardOrchestrator'
import { useDashboardData } from './hooks/useDashboardData'
import { useDashboardScope } from './hooks/useDashboardScope'

const DashboardView: React.FC = () => {
  const { user, isLoading: sessionLoading } = useSession()
  const { loading: ecosystemLoading, error: ecosystemError, id: ecosystemId, slug: ecosystemSlug } = useEcosystem()
  
  const isSuperUser = Boolean(user?.is_superuser)
  
  // Scope management (filters, density, etc)
  const {
    scope,
    setScopeType,
    setTimeRange,
    setDensity,
    setEcosystem,
    ecosystemOptions,
    ecosystemsLoading
  } = useDashboardScope({
    isSuperUser,
    initialEcosystemId: ecosystemId,
    initialEcosystemSlug: ecosystemSlug
  })
  
  // Data fetching
  const {
    data,
    isLoading: dashboardLoading,
    isFetching,
    error: dashboardError,
    refetch
  } = useDashboardData({
    scopeType: scope.scopeType,
    ecosystemId: scope.ecosystemId,
    timeRange: scope.timeRange
  })
  
  // Loading states
  if (sessionLoading || ecosystemLoading) {
    return (
      <Box sx={{ p: 4, display: 'flex', justifyContent: 'center' }}>
        <LoadingSpinner message="Loading dashboard..." size="large" />
      </Box>
    )
  }
  
  if (ecosystemError) {
    return (
      <Box sx={{ p: 4 }}>
        <Alert severity="error">Failed to load ecosystem: {ecosystemError}</Alert>
      </Box>
    )
  }
  
  const heading = scope.scopeType === 'platform'
    ? 'Platform command center'
    : `${ecosystemSlug ?? 'Ecosystem'} · Dashboard`
  
  const subheading = scope.scopeType === 'platform'
    ? 'Cross-ecosystem telemetry, usage, and health.'
    : 'Analytics and operational insights.'
  
  return (
    <Box sx={{ p: 3, display: 'flex', flexDirection: 'column', gap: 3 }}>
      {/* Command bar */}
      <DashboardFilters
        scopeType={scope.scopeType}
        onScopeChange={setScopeType}
        isSuperUser={isSuperUser}
        timeRange={scope.timeRange}
        onTimeRangeChange={setTimeRange}
        density={scope.density}
        onDensityChange={setDensity}
        ecosystemOptions={ecosystemOptions}
        ecosystemsLoading={ecosystemsLoading}
        selectedEcosystemId={scope.ecosystemId}
        onEcosystemChange={setEcosystem}
        heading={heading}
        subheading={subheading}
        onRefresh={refetch}
        refreshing={isFetching}
      />
      
      {/* Error state */}
      {dashboardError && (
        <Alert severity="error">
          <AlertTitle>Unable to load analytics</AlertTitle>
          {dashboardError.message}
        </Alert>
      )}
      
      {/* The magic happens here - orchestrator handles everything */}
      <DashboardOrchestrator
        data={data}
        scope={scope}
        isLoading={dashboardLoading || isFetching}
        isSuperuser={isSuperUser}
        onRefresh={refetch}
      />
    </Box>
  )
}

export default DashboardView
```

**File Size**: ~120 lines (was 827!)

---

## Benefits

### ✅ Modularity
- Each panel: 40-80 lines
- Easy to understand, test, modify
- No giant switch statements

### ✅ Maintainability
- Add panel: Create component + add to registry (2 steps)
- Remove panel: Delete from registry (1 line)
- Reorder panels: Change `order` number
- Test panels: Mount in isolation

### ✅ Configurability
- Want different layouts per role? Duplicate registry
- A/B test panel order? Swap order numbers
- Feature flags? Add `enabled` property
- Conditional panels? Already in visibility rules

### ✅ Performance
- Lazy load panels: `React.lazy()` in registry
- Memoize expensive panels: `React.memo()`
- Skip rendering hidden panels: Orchestrator filters

### ✅ Developer Experience
- Clear file structure
- Easy to find things
- Consistent patterns
- Self-documenting via config

---

## Example Workflow: Adding a New Panel

**1. Create Panel Component** (`panels/CostTrendsPanel.tsx`)
```typescript
export const CostTrendsPanel: React.FC<PanelProps> = ({ data }) => {
  return <Card>...</Card>
}
```

**2. Add to Registry** (`orchestrator/PanelRegistry.ts`)
```typescript
{
  id: 'cost-trends',
  component: CostTrendsPanel,
  density: ['expanded'],
  scope: ['platform', 'ecosystem'],
  gridColumn: { xs: 12, md: 6 },
  order: 25,
  section: 'costs'
}
```

**Done!** The panel now appears automatically in the right contexts.

---

## Migration Path

### Phase 1: Create Infrastructure
1. Create `orchestrator/` directory
2. Create `panels/` directory
3. Build `PanelRegistry.ts`
4. Build `DashboardOrchestrator.tsx`
5. Define `types.ts`

### Phase 2: Extract Panels
1. Start with simplest panels (MetricsPanel, SystemOverviewPanel)
2. Move to medium complexity (ActivityTrendsPanel, TopAgentsPanel)
3. Finish with complex panels (ToolAnalyticsPanel, WorkflowAnalyticsPanel)
4. Reuse existing components where possible (DatabaseHealthPanel, PrometheusMetricsPanel)

### Phase 3: Wire Up
1. Update `DashboardView.tsx` to use orchestrator
2. Delete old monolithic rendering logic
3. Test each density/scope combination

### Phase 4: Clean Up
1. Delete `AnalyticsView.tsx` entirely
2. Move analytics panels to dashboard/panels
3. Update imports

---

## File Size Comparison

| File | Before | After | Change |
|------|--------|-------|--------|
| `DashboardView.tsx` | 827 lines | 120 lines | -707 ✅ |
| `AnalyticsView.tsx` | 742 lines | DELETED | -742 ✅ |
| `DashboardOrchestrator.tsx` | - | 150 lines | +150 |
| `PanelRegistry.ts` | - | 200 lines | +200 |
| `types.ts` | - | 50 lines | +50 |
| Individual panels (avg 60 lines × 20 panels) | - | 1,200 lines | +1,200 |
| **Total** | **1,569 lines** | **1,970 lines** | **+401** |

**But**: 
- Main view: **85% smaller** (120 vs 827)
- Each panel: **Self-contained** (60 lines avg)
- **Zero duplication**
- **Infinitely more maintainable**

---

## Testing Strategy

```typescript
// panels/__tests__/TopAgentsPanel.test.tsx

describe('TopAgentsPanel', () => {
  it('renders top 5 agents in summary mode', () => {
    const mockData = createMockData({ agentCount: 10 })
    const mockScope = { density: 'summary', scopeType: 'platform' }
    
    render(<TopAgentsPanel data={mockData} scope={mockScope} />)
    
    expect(screen.getAllByRole('listitem')).toHaveLength(5)
  })
  
  it('renders top 10 agents in expanded mode', () => {
    const mockData = createMockData({ agentCount: 10 })
    const mockScope = { density: 'expanded', scopeType: 'platform' }
    
    render(<TopAgentsPanel data={mockData} scope={mockScope} />)
    
    expect(screen.getAllByRole('listitem')).toHaveLength(10)
  })
  
  it('shows empty state when no agents', () => {
    const mockData = createMockData({ agentCount: 0 })
    
    render(<TopAgentsPanel data={mockData} scope={mockScope} />)
    
    expect(screen.getByText('No agent data')).toBeInTheDocument()
  })
})
```

Easy to test because panels are pure components!

---

## Advanced: Panel Lazy Loading

```typescript
// For expensive panels, lazy load them
const WorkflowAnalyticsPanel = React.lazy(() => 
  import('../panels/WorkflowAnalyticsPanel')
)

// Registry entry
{
  id: 'workflow-analytics',
  component: WorkflowAnalyticsPanel,  // React.lazy component
  density: ['expanded'],
  // ... rest of config
}

// Orchestrator handles Suspense automatically
<Suspense fallback={<PanelSkeleton />}>
  <PanelComponent {...props} />
</Suspense>
```

---

## Next Steps

1. ✅ **Approve this architecture**
2. Create panel infrastructure (types, registry, orchestrator)
3. Extract panels one by one
4. Test as we go
5. Delete old monolith

**Estimated Time**: 
- Infrastructure: 2 hours
- Extract 20 panels: 4-6 hours (15-20 min per panel)
- Testing & polish: 2 hours
- **Total: 8-10 hours**

---

This approach gives us:
- **Maximum modularity** (each panel ~60 lines)
- **Easy maintenance** (add/remove/reorder panels trivially)
- **Better testing** (test panels in isolation)
- **Future flexibility** (easy to add features, A/B test, etc.)

**Should I proceed with this panel-based architecture?**

