import React, { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { AgentRead, getAgents } from '../../../api'
import RecentActivityCard from '../../../components/activity/RecentActivityCard'
import TraceDrawer from '../../../components/activity/TraceDrawer'
import { useEcosystem } from '../../../components/EcosystemProvider'
import { useActivity } from '../../../hooks/useActivity'
import type { ActivityQueryParams } from '../../../types/activity'
import { PanelProps } from '../orchestrator/types'
/**
 * RecentActivityPanel
 *
 * Dashboard panel that surfaces the unified, trace-correlated activity stream as
 * an at-a-glance feed. Unlike the snapshot-fed sibling panels, this one
 * self-fetches from the `/api/activity` read-layer (via useActivity) — a live
 * "early data endpoint" demonstration — while still honoring the dashboard's
 * scope controls (platform vs ecosystem, time range, density). Any row with a
 * trace can be expanded into its full operation via the shared TraceDrawer.
 */

const TIME_RANGE_HOURS: Record<string, number> = { '1d': 24, '7d': 168, '30d': 720, '90d': 2160 }

export const RecentActivityPanel: React.FC<PanelProps> = ({ scope, isSuperuser }) => {
  const navigate = useNavigate()
  const ecosystem = useEcosystem()
  const [traceId, setTraceId] = useState<string | null>(null)

  const usePlatform = scope.scopeType === 'platform' && !!isSuperuser
  const ecosystemId = scope.ecosystemId ?? ecosystem.id
  const slug = scope.ecosystemSlug ?? ecosystem.slug
  const sinceHours = TIME_RANGE_HOURS[scope.timeRange] ?? 168
  const maxRows = scope.density === 'summary' ? 6 : 12

  const params: ActivityQueryParams = useMemo(
    () => ({
      scope: usePlatform ? 'platform' : 'ecosystem',
      ecosystem_id: usePlatform ? undefined : ecosystemId,
      since_hours: sinceHours,
      sort_order: 'desc',
      page: 1,
      page_size: maxRows,
    }),
    [usePlatform, ecosystemId, sinceHours, maxRows]
  )
  const enabled = usePlatform || !!ecosystemId
  const { data, isLoading, isError, error } = useActivity(params, enabled)

  // Resolve agent_id → name (shares the React Query cache with the Activity page
  // and the agent pickers, so this rarely costs an extra request).
  const agentsQuery = useQuery<AgentRead[]>({
    queryKey: ['agents', ecosystem.id],
    queryFn: () => getAgents().then((r) => r.data),
    enabled: !!ecosystem.id,
    staleTime: 60000,
  })
  const agentNameById = useMemo(() => {
    const m = new Map<number, string>()
    ;(agentsQuery.data ?? []).forEach((a) => m.set(a.id, a.display_name || a.name))
    return m
  }, [agentsQuery.data])

  const viewAllHref = `/ecosystem/${slug}/activity${usePlatform ? '?scope=platform' : ''}`

  return (
    <>
      <RecentActivityCard
        events={data?.items ?? []}
        loading={isLoading}
        error={isError ? (error as Error)?.message || 'Unable to load activity.' : null}
        subtitle={usePlatform ? 'Across the platform' : 'In this ecosystem'}
        agentNameById={agentNameById}
        maxRows={maxRows}
        onViewAll={slug ? () => navigate(viewAllHref) : undefined}
        onOpenTrace={(tid) => setTraceId(tid)}
      />
      <TraceDrawer traceId={traceId} onClose={() => setTraceId(null)} />
    </>
  )
}

export default RecentActivityPanel
