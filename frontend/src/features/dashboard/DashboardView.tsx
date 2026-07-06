import React from 'react'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import { Box, Button, Grid, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { StatusBriefArtifactPanel } from '../../components/artifacts/StatusBriefArtifact'
import { getCurrentEcosystemId, useEcosystem } from '../../components/EcosystemProvider'
import { GameButton, motion } from '../../components/game'
import LoadingSpinner from '../../components/LoadingSpinner'
import { useSession } from '../../components/SessionManager'
import { useNotices } from '../../hooks/useNotices'
import { useMarkRouteReady } from '../../stores/routeLoadingStore'
import { buildStatusBriefArtifact } from '../../utils/statusBriefArtifact'
import DashboardFilters from './components/DashboardFilters'
import { EmptyState } from './components/InsightPrimitives'
import { useDashboardData } from './hooks/useDashboardData'
import { useDashboardScope } from './hooks/useDashboardScope'
import { ActivityTrendsPanel } from './panels/ActivityTrendsPanel'
import { CostBreakdownPanel } from './panels/CostBreakdownPanel'
import { DatabaseHealthPanel } from './panels/DatabaseHealthPanel'
import { ExtendedTokenMetricsPanel } from './panels/ExtendedTokenMetricsPanel'
import { EcosystemActivityPanel } from './panels/EcosystemActivityPanel'
import EmailAnalyticsPanel from './panels/EmailAnalyticsPanel'
import { ExpensiveConversationsPanel } from './panels/ExpensiveConversationsPanel'
import FederationMetricsPanel from './panels/FederationMetricsPanel'
import { LogStatsPanel } from './panels/LogStatsPanel'
import { MetricsPanel } from './panels/MetricsPanel'
import { PopularAgentsPanel } from './panels/PopularAgentsPanel'
import { PrometheusMetricsPanel } from './panels/PrometheusMetricsPanel'
import PromptAnalyticsPanel from './panels/PromptAnalyticsPanel'
import RagAnalyticsPanel from './panels/RagAnalyticsPanel'
import { RecentActivityPanel } from './panels/RecentActivityPanel'
import { RecentConversationsPanel } from './panels/RecentConversationsPanel'
import StorageAnalyticsPanel from './panels/StorageAnalyticsPanel'
import { SystemOverviewPanel } from './panels/SystemOverviewPanel'
import ToolAnalyticsPanel from './panels/ToolAnalyticsPanel'
import VoiceMetricsPanel from './panels/VoiceMetricsPanel'
import WorkflowAnalyticsPanel from './panels/WorkflowAnalyticsPanel'
/**
 * Unified Dashboard View
 * 
 * Single dashboard that adapts to both platform (superuser) and ecosystem (admin/member) contexts.
 * Uses direct component composition for clarity and maintainability.
 */




// Import all panel components

// New analytics panels (v0.32.6)

// Extended metrics panels (voice, federation)


/**
 * Game-styled section divider with animated line and glowing label
 */
const SectionDivider: React.FC<{ label: string; agentId?: string }> = ({ label, agentId }) => (
  <Box
    component={motion.div}
    initial={{ opacity: 0, scaleX: 0 }}
    animate={{ opacity: 1, scaleX: 1 }}
    transition={{ duration: 0.5, ease: [0.4, 0, 0.2, 1] }}
    sx={{ my: 4, display: 'flex', alignItems: 'center', gap: 2 }}
    data-game-component="section-divider"
    data-agent-id={agentId}
  >
    <Box
      sx={{
        flex: 1,
        height: '1px',
        background: 'linear-gradient(90deg, transparent, var(--game-primary), var(--game-primary-dim))',
      }}
    />
    <Typography
      variant="h5"
      sx={{
        fontFamily: 'var(--game-font-heading)',
        fontWeight: 600,
        letterSpacing: '0.1em',
        textTransform: 'uppercase',
        color: 'var(--game-primary)',
        textShadow: '0 0 15px var(--game-primary-glow)',
        whiteSpace: 'nowrap',
      }}
    >
      {label}
    </Typography>
    <Box
      sx={{
        flex: 1,
        height: '1px',
        background: 'linear-gradient(90deg, var(--game-primary-dim), var(--game-primary), transparent)',
      }}
    />
  </Box>
)

/**
 * DashboardView
 *
 * Unified dashboard that automatically adapts based on:
 * - User role (superuser sees platform, others see ecosystem)
 * - Density mode (summary = key insights, expanded = detailed analytics)
 * - Time range filter
 */
const DashboardView: React.FC = () => {
  const { user } = useSession()
  const currentEcosystem = useEcosystem()
  const navigate = useNavigate()
  const currentEcosystemId = currentEcosystem?.id ?? getCurrentEcosystemId()
  
  // Platform toggle should only be visible for superusers in ecosystem 1 (admin ecosystem)
  // Use currentEcosystem?.id for reliable check (it's always set when ecosystem is loaded)
  const canAccessPlatform = (user?.is_superuser ?? false) && (currentEcosystem?.id === 1)
  
  // Dashboard scope management
  const {
    scope,
    setScopeType,
    setTimeRange
  } = useDashboardScope({
    isSuperUser: canAccessPlatform,
    initialEcosystemId: currentEcosystemId,
    initialEcosystemSlug: currentEcosystem?.slug
  })
  
  // Unified data fetching
  const {
    data,
    isLoading: dashboardLoading,
    error: dashboardError,
    isFetching,
    refetch: refetchDashboard
  } = useDashboardData({
    scopeType: scope.scopeType,
    ecosystemId: getCurrentEcosystemId(),
    timeRange: scope.timeRange
  })

  useMarkRouteReady(dashboardLoading || isFetching)

  const isSuperuser = user?.is_superuser ?? false
  const isPlatform = scope.scopeType === 'platform'
  const publicEcosystemPath = currentEcosystem?.slug ? `/discover/ecosystem/${currentEcosystem.slug}` : null
  const briefEcosystemId = isPlatform ? null : (currentEcosystemId ?? null)
  const { notices: statusBriefNotices, capabilitySummary } = useNotices({
    ecosystemId: briefEcosystemId,
    refetchInterval: 60_000,
  })
  
  // Show platform toggle only if user can access platform (superuser in ecosystem 1)
  const showPlatformToggle = canAccessPlatform
  
  // Extract the correct data
  const dashboardData = data?.scopeType === 'platform' ? data.platform : data?.ecosystem

  // Snapshot v2 supports explicit windows; fall back to current selection if unknown.
  const supportedWindows = (dashboardData as any)?.meta?.windows?.supported as string[] | undefined
  const defaultWindow = (dashboardData as any)?.meta?.windows?.default as string | undefined
  const effectiveTimeRange = (supportedWindows && supportedWindows.includes(scope.timeRange))
    ? scope.timeRange
    : ((defaultWindow as any) || scope.timeRange)
  const effectiveScope = { ...scope, timeRange: effectiveTimeRange }

  const statusBriefArtifact = React.useMemo(() => {
    const integrityStatus = (dashboardData?.integrity?.status || '').toLowerCase()
    const criticalNoticeCount = statusBriefNotices.filter((notice) => notice.severity === 'critical' || notice.severity === 'error').length
    const status: 'ok' | 'warn' | 'fail' =
      capabilitySummary?.impact_level === 'hard' || integrityStatus === 'fail' || criticalNoticeCount > 0
        ? 'fail'
        : capabilitySummary?.active || integrityStatus === 'warn' || statusBriefNotices.length > 0
          ? 'warn'
          : 'ok'

    const summary = capabilitySummary?.active
      ? capabilitySummary.degradation?.message || capabilitySummary.display.message
      : isPlatform
        ? 'This dashboard starts with the same reusable operational brief Curator can surface in context, so notices and platform health are visible before deeper analytics.'
        : 'This ecosystem dashboard now opens with an operational brief so current notices and capability hints are visible before analytics.'

    return buildStatusBriefArtifact({
      artifactId: isPlatform ? 'dashboard-platform-status-brief' : `dashboard-ecosystem-status-brief-${briefEcosystemId ?? 'current'}`,
      title: isPlatform ? 'Dashboard Operational Brief' : `${currentEcosystem?.name || 'Ecosystem'} Operational Brief`,
      scope: isPlatform ? 'platform' : 'ecosystem',
      scopeLabel: isPlatform ? 'Platform dashboard' : `${currentEcosystem?.name || 'Ecosystem'} dashboard`,
      status,
      summary,
      generatedAt: data?.snapshotAt || dashboardData?.meta?.generatedAt,
      notices: statusBriefNotices,
      capabilitySummary,
      keyMetrics: [
        { label: 'Active notices', value: statusBriefNotices.length, tone: statusBriefNotices.length > 0 ? 'warning' : 'success' },
        { label: 'Critical notices', value: criticalNoticeCount, tone: criticalNoticeCount > 0 ? 'error' : 'success' },
        { label: 'Capability hints', value: capabilitySummary?.capability_hints?.length ?? 0, tone: capabilitySummary?.active ? 'warning' : 'success' },
        ...(isPlatform && integrityStatus
          ? [{ label: 'Integrity', value: integrityStatus, tone: integrityStatus === 'fail' ? 'error' as const : integrityStatus === 'warn' ? 'warning' as const : 'success' as const }]
          : []),
      ],
      highlights: [
        capabilitySummary?.active ? capabilitySummary.degradation?.title || capabilitySummary.display.title : '',
        isPlatform && dashboardData?.integrity?.lastRunAt ? `Integrity checked ${new Date(String(dashboardData.integrity.lastRunAt)).toLocaleString()}` : '',
        !statusBriefNotices.length && !capabilitySummary?.active ? 'No active public notices in this scope.' : '',
      ],
      actions: [
        { label: isPlatform ? 'Open status' : 'Platform status', url: '/status', variant: 'primary' },
        ...(!isPlatform && publicEcosystemPath ? [{ label: 'Public view', url: publicEcosystemPath, variant: 'secondary' as const }] : []),
        ...(isPlatform ? [{ label: 'Diagnostics', url: '/status/diagnostics', variant: 'text' as const }] : []),
      ],
      awarenessLabel: isPlatform ? 'Curator-ready brief' : 'Shared ops brief',
    })
  }, [briefEcosystemId, capabilitySummary, currentEcosystem?.name, dashboardData, data?.snapshotAt, isPlatform, publicEcosystemPath, statusBriefNotices])
  
  // Loading state
  if (dashboardLoading || isFetching) {
    return (
      <Box sx={{ p: 3 }}>
        <DashboardFilters
          scopeType={scope.scopeType}
          onScopeChange={setScopeType}
          showPlatformToggle={showPlatformToggle}
          timeRange={scope.timeRange}
          onTimeRangeChange={setTimeRange}
          heading={isPlatform ? 'Platform Dashboard' : 'Ecosystem Dashboard'}
          subheading={isPlatform ? 'System-wide metrics and monitoring' : `${currentEcosystem?.name || 'Current ecosystem'} analytics`}
          snapshotAt={data?.snapshotAt}
          rightActions={
            !isPlatform ? (
              <Button
                variant="outlined"
                startIcon={<OpenInNewIcon />}
                onClick={() => publicEcosystemPath && navigate(publicEcosystemPath)}
                disabled={!publicEcosystemPath}
              >
                Public view
              </Button>
            ) : null
          }
          onRefresh={refetchDashboard}
          refreshing={isFetching}
        />
        <Box sx={{ py: 8 }}>
          <LoadingSpinner message="Loading dashboard data..." size="large" />
        </Box>
      </Box>
    )
  }

  // Error state
  if (dashboardError || !dashboardData) {
    return (
      <Box sx={{ p: 3 }}>
        <DashboardFilters
          scopeType={scope.scopeType}
          onScopeChange={setScopeType}
          showPlatformToggle={showPlatformToggle}
          timeRange={scope.timeRange}
          onTimeRangeChange={setTimeRange}
          heading={isPlatform ? 'Platform Dashboard' : 'Ecosystem Dashboard'}
          subheading={isPlatform ? 'System-wide metrics and monitoring' : `${currentEcosystem?.name || 'Current ecosystem'} analytics`}
          snapshotAt={data?.snapshotAt}
          rightActions={
            !isPlatform ? (
              <Button
                variant="outlined"
                startIcon={<OpenInNewIcon />}
                onClick={() => publicEcosystemPath && navigate(publicEcosystemPath)}
                disabled={!publicEcosystemPath}
              >
                Public view
              </Button>
            ) : null
          }
          onRefresh={refetchDashboard}
          refreshing={isFetching}
        />
        <Box sx={{ mt: 3 }}>
          <EmptyState
            title="No Dashboard Data"
            description="Unable to load dashboard data. Please try again."
          />
        </Box>
      </Box>
    )
  }

  // Shared panel props
  const panelProps = {
    data: dashboardData,
    scope: effectiveScope,
    isLoading: false,
    isSuperuser,
    onRefresh: refetchDashboard
  }

  return (
    <Box
      sx={{ p: 3, pb: 6, overflowX: 'hidden', width: '100%', minWidth: 0 }}
      data-game-component="dashboard-view"
      data-agent-section="dashboard"
    >
      {/* Command bar */}
      <DashboardFilters
        scopeType={scope.scopeType}
        onScopeChange={setScopeType}
        showPlatformToggle={showPlatformToggle}
        timeRange={effectiveScope.timeRange}
        onTimeRangeChange={setTimeRange}
        allowedTimeRanges={(supportedWindows as any) || undefined}
        disableTimeRange={false}
        heading={isPlatform ? 'Platform Dashboard' : 'Ecosystem Dashboard'}
        subheading={isPlatform ? 'System-wide metrics and monitoring' : `${currentEcosystem?.name || 'Current ecosystem'} analytics`}
        snapshotAt={data?.snapshotAt}
        rightActions={
          !isPlatform ? (
            <GameButton
              variant="ghost"
              size="sm"
              startIcon={<OpenInNewIcon />}
              onClick={() => publicEcosystemPath && navigate(publicEcosystemPath)}
              disabled={!publicEcosystemPath}
              agentId="public-view-btn"
              agentAction="navigate-public"
            >
              Public view
            </GameButton>
          ) : null
        }
        onRefresh={refetchDashboard}
        refreshing={isFetching}
      />

      <Box sx={{ mt: 3 }}>
        <StatusBriefArtifactPanel artifact={statusBriefArtifact} sx={{ mb: 3 }} />
        {/* HEADER: Always visible metrics */}
        <MetricsPanel {...panelProps} />
        
        {/* SUMMARY SECTION: Key insights */}
        <Grid container spacing={3} sx={{ mt: 3 }}>
          {/* Platform Summary */}
          {isPlatform && isSuperuser && (
            <>
              {/* System Overview - Full Width, Horizontal Layout */}
              <Grid item xs={12}>
                <SystemOverviewPanel {...panelProps} />
              </Grid>
              
              {/* Activity Panels - 50/50 Split */}
              <Grid item xs={12} md={6}>
                <EcosystemActivityPanel {...panelProps} />
              </Grid>
              <Grid item xs={12} md={6}>
                <PopularAgentsPanel {...panelProps} />
              </Grid>
            </>
          )}
          
          {/* Ecosystem Summary */}
          {!isPlatform && (
            <>
              {/* Activity Panels - 50/50 Split */}
              <Grid item xs={12} md={6}>
                <PopularAgentsPanel {...panelProps} />
              </Grid>
              <Grid item xs={12} md={6}>
                <RecentConversationsPanel {...panelProps} />
              </Grid>
            </>
          )}
        </Grid>
        
        {/* Recent Activity — live feed from the unified, trace-correlated activity read-layer */}
        <SectionDivider label="Recent Activity" agentId="section-activity" />
        <Grid container spacing={3}>
          <Grid item xs={12}>
            <RecentActivityPanel {...panelProps} />
          </Grid>
        </Grid>

        {/* Costs & spend */}
        <SectionDivider label="Costs & Efficiency" agentId="section-costs" />
        <Grid container spacing={3}>
          {isPlatform && (
            <Grid item xs={12} md={6}>
              <ExpensiveConversationsPanel {...panelProps} />
            </Grid>
          )}
          <Grid item xs={12} md={isPlatform ? 6 : 12}>
            <CostBreakdownPanel {...panelProps} />
          </Grid>
          {/* Extended Token Metrics - Cache efficiency, reasoning, retries */}
          <Grid item xs={12}>
            <ExtendedTokenMetricsPanel
              data={dashboardData}
              scope={effectiveScope}
            />
          </Grid>
          {/* Prompt Analytics - Token budget efficiency */}
          <Grid item xs={12}>
            <PromptAnalyticsPanel
              data={dashboardData}
              scope={effectiveScope}
            />
          </Grid>
        </Grid>
        
        {/* RAG & Storage Section */}
        <SectionDivider label="Content & Storage" agentId="section-storage" />
        <Grid container spacing={3}>
          <Grid item xs={12}>
            <RagAnalyticsPanel 
              data={dashboardData}
              scope={scope}
            />
          </Grid>
          <Grid item xs={12}>
            <StorageAnalyticsPanel 
              data={dashboardData}
              scope={scope}
            />
          </Grid>
        </Grid>
        
        {/* Email Section */}
        <SectionDivider label="Email Integration" agentId="section-email" />
        <Grid container spacing={3}>
          <Grid item xs={12}>
            <EmailAnalyticsPanel
              data={dashboardData}
              scope={scope}
            />
          </Grid>
        </Grid>

        {/* Voice & Phone Section */}
        <SectionDivider label="Voice & Phone" agentId="section-voice" />
        <Grid container spacing={3}>
          <Grid item xs={12}>
            <VoiceMetricsPanel
              data={dashboardData}
              scope={effectiveScope}
            />
          </Grid>
        </Grid>

        {/* Federation Network Section */}
        <SectionDivider label="Federation Network" agentId="section-federation" />
        <Grid container spacing={3}>
          <Grid item xs={12}>
            <FederationMetricsPanel
              data={dashboardData}
              scope={effectiveScope}
            />
          </Grid>
        </Grid>
        </Box>
    </Box>
  )
}

export default DashboardView
