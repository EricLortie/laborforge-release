import React, { useCallback, useMemo, useState } from 'react'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import EventNoteIcon from '@mui/icons-material/EventNote'
import HubIcon from '@mui/icons-material/Hub'
import PublicIcon from '@mui/icons-material/Public'
import RefreshIcon from '@mui/icons-material/Refresh'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import TimelineIcon from '@mui/icons-material/Timeline'
import { Box, CircularProgress, Stack, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { AgentRead, EcosystemSummary, getAgents, listEcosystems } from '../api'
import { useEcosystem } from '../components/EcosystemProvider'
import { useSession } from '../components/SessionManager'
import TraceDrawer from '../components/activity/TraceDrawer'
import {
  ACTIVITY_CATEGORY_OPTIONS,
  ACTIVITY_WINDOW_OPTIONS,
  activityCategoryColor,
  activityCategoryLabel,
  activityStatusTone,
  humanize,
} from '../components/activity/activityMeta'
import {
  GameButton,
  GameCard,
  GameChip,
  GameDataTable,
  GamePaginationControls,
  GameSearchFilterPanel,
  GameStatusDot,
  GameTabs,
} from '../components/game'
import type { GameFilterConfig, GameTab, GameTableColumn } from '../components/game'
import { useActivity } from '../hooks/useActivity'
import type { ActivityEvent, ActivityQueryParams, ActivityScope } from '../types/activity'
import { formatRelativeTime } from '../utils/dateUtils'
import { buildResourceUrl } from '../utils/resourceUrls'
/**
 * ActivityPage — the authenticated, unified, trace-correlated activity surface.
 *
 * The product's single answer to "show me everything that's happened recently,
 * filterable, scoped platform → ecosystem → agent." It reads the visibility-aware
 * `/api/activity` stream and lets any row expand into its full cross-subsystem
 * trace (`/api/traces/{id}`, via TraceDrawer). Built entirely on GameTheme
 * primitives (GameTabs / GameSearchFilterPanel / GameDataTable / GameDialog),
 * mirroring the established page paradigm (cf. ConversationsPage). The ReactFlow
 * Timeline graph stays a separate drill-in, linked per row ("View in Timeline").
 */

const PAGE_SIZE = 25

export default function ActivityPage() {
  const navigate = useNavigate()
  const ecosystem = useEcosystem()
  const { user } = useSession()
  const isSuperuser = user?.is_superuser ?? false

  // ── view state lives in the URL (shareable + deep-linkable); expansion is local.
  //    This is what lets related pages deep-link a pre-scoped view, e.g. an agent
  //    page → `?scope=agent&agent_id=<id>`, or a row → `?trace=<id>`.
  const [searchParams, setSearchParams] = useSearchParams()
  const [expanded, setExpanded] = useState<Set<string>>(new Set())

  const rawScope = (searchParams.get('scope') || 'ecosystem') as ActivityScope
  const scope: ActivityScope =
    rawScope === 'platform' && !isSuperuser
      ? 'ecosystem' // platform is superuser-only — fail soft to ecosystem
      : ['platform', 'ecosystem', 'agent'].includes(rawScope)
        ? rawScope
        : 'ecosystem'
  const agentIdParam = searchParams.get('agent_id')
  const selectedAgentId =
    agentIdParam && Number.isFinite(Number(agentIdParam)) ? Number(agentIdParam) : null
  const category = searchParams.get('category') || ''
  const sinceHours = searchParams.get('since') || 'all'
  const sortOrder: 'asc' | 'desc' = searchParams.get('order') === 'asc' ? 'asc' : 'desc'
  const pageNum = Math.max(1, Number(searchParams.get('page')) || 1)
  const traceId = searchParams.get('trace')

  // Merge-patch the query string (replace history; drop empty values; reset to
  // page 1 on filter changes unless a page is explicitly being set).
  const patch = useCallback(
    (updates: Record<string, string | number | null | undefined>, resetPage = true) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          Object.entries(updates).forEach(([k, v]) => {
            if (v === null || v === undefined || v === '') next.delete(k)
            else next.set(k, String(v))
          })
          if (resetPage && !('page' in updates)) next.delete('page')
          return next
        },
        { replace: true }
      )
    },
    [setSearchParams]
  )

  // ── agent + ecosystem lookups (for display columns + the agent picker) ──────
  const agentsQuery = useQuery<AgentRead[]>({
    queryKey: ['agents', ecosystem.id],
    queryFn: () => getAgents().then((r) => r.data),
    enabled: !!ecosystem.id,
    staleTime: 60000,
  })
  const agentMap = useMemo(() => {
    const m = new Map<number, AgentRead>()
    ;(agentsQuery.data ?? []).forEach((a) => m.set(a.id, a))
    return m
  }, [agentsQuery.data])

  const ecosystemsQuery = useQuery<EcosystemSummary[]>({
    queryKey: ['activity-ecosystems'],
    queryFn: () => listEcosystems(),
    enabled: scope === 'platform' && isSuperuser,
    staleTime: 300000,
  })
  const ecoMap = useMemo(() => {
    const m = new Map<number, EcosystemSummary>()
    ;(ecosystemsQuery.data ?? []).forEach((e) => m.set(e.id, e))
    return m
  }, [ecosystemsQuery.data])

  // ── resolved query params + enablement gate ─────────────────────────────────
  const params: ActivityQueryParams = useMemo(
    () => ({
      scope,
      ecosystem_id: scope === 'ecosystem' ? ecosystem.id : undefined,
      agent_id: scope === 'agent' && selectedAgentId != null ? selectedAgentId : undefined,
      category: category || undefined,
      since_hours: sinceHours === 'all' ? undefined : Number(sinceHours),
      sort_order: sortOrder,
      page: pageNum,
      page_size: PAGE_SIZE,
    }),
    [scope, ecosystem.id, selectedAgentId, category, sinceHours, sortOrder, pageNum]
  )

  const needsAgent = scope === 'agent' && selectedAgentId == null
  const enabled =
    scope === 'platform'
      ? isSuperuser
      : scope === 'ecosystem'
        ? !!ecosystem.id
        : selectedAgentId != null

  const { data, isLoading, isFetching, isError, error, refetch } = useActivity(params, enabled)
  const items = data?.items ?? []

  // ── handlers ────────────────────────────────────────────────────────────────
  const changeScope = (next: ActivityScope) => {
    patch({ scope: next })
    setExpanded(new Set())
  }

  const toggleExpand = (e: ActivityEvent) => {
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(e.event_id)) next.delete(e.event_id)
      else next.add(e.event_id)
      return next
    })
  }

  // ── cell + expanded-row renderers (plain fns → no nested component remounts) ─
  const renderAgentCell = (e: ActivityEvent): React.ReactNode => {
    if (e.agent_id == null) {
      return <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>—</Typography>
    }
    const agent = agentMap.get(e.agent_id)
    if (!agent) {
      return (
        <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
          Agent #{e.agent_id}
        </Typography>
      )
    }
    return (
      <Box
        component="span"
        role="button"
        onClick={(ev) => {
          ev.stopPropagation()
          if (agent.slug) {
            navigate(buildResourceUrl('agent', agent.slug, ecosystem.slug, { useSlug: true }))
          }
        }}
        sx={{
          cursor: agent.slug ? 'pointer' : 'default',
          color: 'var(--game-primary)',
          fontSize: '0.85rem',
          '&:hover': { textDecoration: agent.slug ? 'underline' : 'none' },
        }}
      >
        {agent.display_name || agent.name}
      </Box>
    )
  }

  const renderMeta = (label: string, value: string, isMono = false) => (
    <Box>
      <Typography
        variant="caption"
        sx={{
          display: 'block',
          color: 'var(--game-text-muted)',
          textTransform: 'uppercase',
          letterSpacing: '0.06em',
          fontSize: '0.62rem',
        }}
      >
        {label}
      </Typography>
      <Typography
        variant="caption"
        sx={
          isMono
            ? { fontFamily: 'var(--game-font-mono, monospace)', color: 'var(--game-text-secondary)', wordBreak: 'break-all' }
            : { color: 'var(--game-text-secondary)' }
        }
      >
        {value}
      </Typography>
    </Box>
  )

  const renderExpandedRow = (e: ActivityEvent): React.ReactNode => (
    <Box sx={{ px: 4, py: 1.5, display: 'flex', flexDirection: 'column', gap: 1.25 }}>
      {e.summary && (
        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
          {e.summary}
        </Typography>
      )}
      <Stack direction="row" flexWrap="wrap" gap={3}>
        {renderMeta('Event ID', e.event_id, true)}
        {e.trace_id && renderMeta('Trace', e.trace_id, true)}
        {e.source_type && renderMeta('Source', `${e.source_type}${e.source_id ? ` #${e.source_id}` : ''}`)}
        {typeof e.duration_ms === 'number' && renderMeta('Duration', `${e.duration_ms} ms`)}
        {e.timestamp && renderMeta('When', new Date(e.timestamp).toLocaleString())}
      </Stack>
      <Stack direction="row" spacing={1} flexWrap="wrap">
        <GameButton
          size="sm"
          variant="ghost"
          startIcon={<TimelineIcon sx={{ fontSize: 16 }} />}
          onClick={(ev) => {
            ev.stopPropagation()
            navigate(`/ecosystem/${ecosystem.slug}/timeline?event=${e.event_id}`)
          }}
        >
          View in Timeline
        </GameButton>
        {e.trace_id && (
          <GameButton
            size="sm"
            variant="ghost"
            startIcon={<AccountTreeIcon sx={{ fontSize: 16 }} />}
            onClick={(ev) => {
              ev.stopPropagation()
              patch({ trace: e.trace_id }, false)
            }}
          >
            Expand trace
          </GameButton>
        )}
      </Stack>
    </Box>
  )

  // ── columns ─────────────────────────────────────────────────────────────────
  const columns: GameTableColumn<ActivityEvent>[] = [
    {
      key: 'timestamp',
      label: 'Time',
      width: 150,
      sortable: true,
      render: (_v, e) => (
        <Typography
          variant="caption"
          title={e.timestamp ? new Date(e.timestamp).toLocaleString() : ''}
          sx={{ color: 'var(--game-text-secondary)', whiteSpace: 'nowrap' }}
        >
          {e.timestamp ? formatRelativeTime(e.timestamp) : '—'}
        </Typography>
      ),
    },
    {
      key: 'event',
      label: 'Event',
      render: (_v, e) => (
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="body2" sx={{ fontWeight: 600, color: 'var(--game-text-primary)', lineHeight: 1.3 }}>
            {e.title}
          </Typography>
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
            {humanize(e.event_type)}
          </Typography>
        </Box>
      ),
    },
    {
      key: 'category',
      label: 'Category',
      width: 150,
      render: (_v, e) => (
        <GameChip
          label={activityCategoryLabel(e.category)}
          size="sm"
          variant="soft"
          color={activityCategoryColor(e.category)}
        />
      ),
    },
    {
      key: 'agent',
      label: 'Agent',
      width: 170,
      render: (_v, e) => renderAgentCell(e),
    },
    ...(scope === 'platform'
      ? [
          {
            key: 'ecosystem',
            label: 'Ecosystem',
            width: 150,
            render: (_v: unknown, e: ActivityEvent) => (
              <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                {ecoMap.get(e.ecosystem_id)?.name || `Eco #${e.ecosystem_id}`}
              </Typography>
            ),
          } as GameTableColumn<ActivityEvent>,
        ]
      : []),
    {
      key: 'status',
      label: 'Status',
      width: 130,
      render: (_v, e) => (
        <Stack direction="row" spacing={0.75} alignItems="center">
          <GameStatusDot tone={activityStatusTone(e.status)} size="sm" />
          <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
            {humanize(e.status)}
          </Typography>
        </Stack>
      ),
    },
    {
      key: 'trace',
      label: 'Trace',
      width: 120,
      align: 'center',
      render: (_v, e) =>
        e.trace_id ? (
          <GameButton
            size="sm"
            variant="ghost"
            startIcon={<AccountTreeIcon sx={{ fontSize: 16 }} />}
            onClick={(ev) => {
              ev.stopPropagation()
              patch({ trace: e.trace_id }, false)
            }}
          >
            Expand
          </GameButton>
        ) : (
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
            —
          </Typography>
        ),
    },
  ]

  // ── scope tabs + filters ─────────────────────────────────────────────────────
  const scopeTabs: GameTab[] = useMemo(() => {
    const base: GameTab[] = [
      { value: 'ecosystem', label: 'This Ecosystem', icon: <HubIcon fontSize="small" /> },
      { value: 'agent', label: 'By Agent', icon: <SmartToyIcon fontSize="small" /> },
    ]
    if (isSuperuser) {
      base.push({ value: 'platform', label: 'Platform', icon: <PublicIcon fontSize="small" /> })
    }
    return base
  }, [isSuperuser])

  const filters: GameFilterConfig[] = useMemo(() => {
    const list: GameFilterConfig[] = []
    if (scope === 'agent') {
      list.push({
        key: 'agent',
        label: 'Agent',
        value: selectedAgentId != null ? String(selectedAgentId) : '',
        options: [
          { value: '', label: 'Select an agent…' },
          ...(agentsQuery.data ?? [])
            .slice()
            .sort((a, b) => (a.display_name || a.name).localeCompare(b.display_name || b.name))
            .map((a) => ({ value: String(a.id), label: a.display_name || a.name })),
        ],
        onChange: (v) => patch({ agent_id: v || undefined }),
        width: { xs: 12, sm: 6, md: 3 },
      })
    }
    list.push({
      key: 'category',
      label: 'Category',
      value: category || 'all',
      options: [{ value: 'all', label: 'All categories' }, ...ACTIVITY_CATEGORY_OPTIONS],
      onChange: (v) => patch({ category: v === 'all' ? undefined : v }),
      width: { xs: 12, sm: 6, md: 3 },
    })
    list.push({
      key: 'window',
      label: 'Time window',
      value: sinceHours,
      options: ACTIVITY_WINDOW_OPTIONS,
      onChange: (v) => patch({ since: v === 'all' ? undefined : v }),
      width: { xs: 12, sm: 6, md: 3 },
    })
    list.push({
      key: 'order',
      label: 'Order',
      value: sortOrder,
      options: [
        { value: 'desc', label: 'Newest first' },
        { value: 'asc', label: 'Oldest first' },
      ],
      onChange: (v) => patch({ order: v === 'asc' ? 'asc' : undefined }),
      width: { xs: 12, sm: 6, md: 3 },
    })
    return list
  }, [scope, selectedAgentId, agentsQuery.data, category, sinceHours, sortOrder, patch])

  // ── render ───────────────────────────────────────────────────────────────────
  return (
    <Box sx={{ p: { xs: 2, md: 3 }, maxWidth: 1400, mx: 'auto', width: '100%' }}>
      {/* Header */}
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        justifyContent="space-between"
        alignItems={{ xs: 'flex-start', sm: 'center' }}
        spacing={1.5}
        sx={{ mb: 1 }}
      >
        <Stack direction="row" alignItems="center" spacing={1.5}>
          <EventNoteIcon sx={{ color: 'var(--game-primary)', fontSize: 30 }} />
          <Typography variant="h4" sx={{ fontWeight: 800, color: 'var(--game-text-primary)' }}>
            Activity
          </Typography>
          {isFetching && !isLoading && <CircularProgress size={16} sx={{ color: 'var(--game-primary)' }} />}
        </Stack>
        <Stack direction="row" spacing={1} alignItems="center">
          {data && (
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              {data.total.toLocaleString()} events
            </Typography>
          )}
          <GameButton
            size="sm"
            variant="secondary"
            startIcon={<RefreshIcon sx={{ fontSize: 16 }} />}
            onClick={() => refetch()}
          >
            Refresh
          </GameButton>
        </Stack>
      </Stack>

      <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mb: 2, maxWidth: 760 }}>
        Everything that's happened recently — messages, tools, tasks, workflows, memory and system
        signals — in one stream. Filter and sort it, switch scope across the platform, this ecosystem
        or a single agent, and expand any row into its full trace.
      </Typography>

      {/* Scope selector */}
      <Box sx={{ mb: 2 }}>
        <GameTabs
          tabs={scopeTabs}
          value={scope}
          onChange={(v) => changeScope(v as ActivityScope)}
          variant="pills"
          size="md"
        />
      </Box>

      {/* Filters */}
      <Box sx={{ mb: 2 }}>
        <GameSearchFilterPanel showSearch={false} filters={filters} />
      </Box>

      {/* Body */}
      {isError ? (
        <GameCard>
          <Box sx={{ p: 3 }}>
            <Typography variant="body2" sx={{ color: 'var(--game-danger, #ff3366)' }}>
              {(error as Error)?.message || 'Unable to load activity.'}
            </Typography>
          </Box>
        </GameCard>
      ) : needsAgent ? (
        <GameCard>
          <Stack alignItems="center" justifyContent="center" spacing={1} sx={{ py: 6, px: 3 }}>
            <SmartToyIcon sx={{ fontSize: 36, color: 'var(--game-text-muted)' }} />
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
              Select an agent to view its activity.
            </Typography>
          </Stack>
        </GameCard>
      ) : (
        <>
          <GameDataTable<ActivityEvent>
            data={items}
            columns={columns}
            getRowKey={(e) => e.event_id}
            loading={isLoading}
            loadingRows={8}
            emptyMessage="No activity for this scope and window."
            sortColumn="timestamp"
            sortDirection={sortOrder}
            onSortChange={(_col, dir) => patch({ order: dir === 'asc' ? 'asc' : undefined })}
            onRowClick={(e) => toggleExpand(e)}
            isRowExpandable={(e) =>
              !!(e.summary || (e.metadata && Object.keys(e.metadata).length > 0) || e.trace_id || e.source_type)
            }
            expandedKeys={Array.from(expanded)}
            renderExpandedRow={renderExpandedRow}
          />

          {data && data.total_pages > 1 && (
            <Box sx={{ mt: 2, display: 'flex', justifyContent: 'center' }}>
              <GamePaginationControls
                page={(data.page ?? 1) - 1}
                totalPages={data.total_pages}
                onPageChange={(p) => patch({ page: p + 1 > 1 ? p + 1 : undefined }, false)}
                variant="standard"
              />
            </Box>
          )}
        </>
      )}

      {/* Expand-trace drawer (Phase 4) */}
      <TraceDrawer traceId={traceId} onClose={() => patch({ trace: undefined }, false)} />
    </Box>
  )
}
