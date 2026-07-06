## Dashboard & Analytics Command Center Redesign (v0.32.0)

**Status**: ✅ Complete — 2025-11-06  
**Owner**: Frontend Platform  
**Related Code**: `frontend/src/features/dashboard`, `frontend/src/features/analytics`

### Overview

We replaced the legacy single-file dashboard/analytics pages with a modular command-center experience that scales across tenants and user roles.

- **Superuser View**: Platform-wide telemetry, cross-ecosystem leaderboards, cost controls, trend analytics, and system health in one place.
- **Ecosystem Admin View**: Focused operational insights for a single workspace (agent throughput, engagement, cost distribution, tool performance, and voice analytics).
- **Shared Command Bar**: Time range, scope (platform vs ecosystem), and density (summary vs expanded) filters persisted per user.

### Architecture

```
frontend/src/features/
  dashboard/
    DashboardView.tsx          # Entry point rendered by DashboardPage
    hooks/
      useDashboardScope.ts     # Manages scope + filter state with persistence
      useDashboardData.ts      # Aggregates dashboard metrics via react-query
    components/
      DashboardFilters.tsx     # Shared command bar (scope/time/density)
      InsightPrimitives.tsx    # MetricsBand, LeaderboardList, EmptyState

  analytics/
    AnalyticsView.tsx          # Entry point rendered by AnalyticsPage
    hooks/
      useAnalyticsData.ts      # Deep analytics data assembler
```

Key principles:

1. **Scope-Aware Data Fetching** — Both hooks aggregate all required backend calls per scope (`platform` vs `ecosystem`) and cache results with React Query.
2. **Composable Sections** — Each view stitches together cards, charts, and leaderboards instead of monolithic JSX.
3. **Density Modes** — `summary` for quick scans, `expanded` for full command-center detail (tool analytics, voice observability, predictive placeholders).
4. **Role Adaptation** — Superusers gain platform dashboards by default; ecosystem admins land on their tenant’s analytics but can opt into platform data (when permitted).

### UX Enhancements

- **Metrics Band**: Uniform cards with iconography, secondary metrics, and optional progress bars.
- **Trend & Cost Visualizations**: Shared chart utilities (`LineChart`, `BarChart`, `DoughnutChart`, `RadarChart`) receive normalized datasets from the hooks.
- **Operational Alerts**: Recent error feed leveraging `getLogStats()` contextualized by scope.
- **Command Filters**: Time range (`1w`, `1m`, `3m`, `6m`) and density selections persisted in `localStorage` for returning users.
- **Advanced Modules** (Expanded density)
  - Superuser: System monitoring panel, provider/ecosystem cost breakdown, debate insights.
  - Ecosystem Admin: Tool analytics, retry analytics, performance analytics, voice analytics/monitoring.

### Extensibility Notes

- **Adding a Metric**: Extend the metric arrays in `DashboardView` or `AnalyticsView`; provide an icon and aggregated value from the corresponding hook.
- **Injecting New Data**: Add the API call in `useDashboardData` or `useAnalyticsData` and expose results via dedicated sections.
- **Custom Modules**: Leverage `MetricsBand`, `LeaderboardList`, and the shared chart utilities to keep look & feel consistent.
- **Provider-Specific Analytics**: Introduce optional sections based on availability flags from the data hooks.

### Migration Summary

- ❌ Deleted monolithic pages `AdminAnalyticsPage.tsx` and `EcosystemAnalyticsPage.tsx`.
- ✅ `DashboardPage.tsx` and `AnalyticsPage.tsx` now delegate to the feature views for clarity.
- ✅ Centralized filter logic (`useDashboardScope`) reused across dashboard and analytics.
- ✅ All sections rely on real backend data (no placeholders) with graceful fallbacks when data is unavailable.

### Follow-Up

- [ ] Add automated snapshot tests for new views once visual regression tooling is configured.
- [ ] Expand predictive analytics placeholders with real models when cost telemetry is finalized.
- [ ] Explore user-configurable dashboards utilizing the shared primitives.
