import React, { useMemo } from 'react'
import CostIcon from '@mui/icons-material/AttachMoney'
import ActionPointsIcon from '@mui/icons-material/AutoAwesome'
import RateLimitIcon from '@mui/icons-material/AvTimer'
import ToolCallIcon from '@mui/icons-material/Bolt'
import ChatIcon from '@mui/icons-material/Chat'
import EmailIcon from '@mui/icons-material/Email'
import MemoryIcon from '@mui/icons-material/Memory'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import AgentIcon from '@mui/icons-material/SmartToy'
import ScoreboardIcon from '@mui/icons-material/Stars'
import ConcurrentIcon from '@mui/icons-material/Timer'
import { Avatar, Box, Stack, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import {
  getAgentBySlug,
  getAgentMemoryCount,
  getAgentQuota,
  getConversationsByAgent,
} from '../api'
import { useEcosystem } from '../components/EcosystemProvider'
import {
  GameAlert,
  GameButton,
  GameChip,
  GameLeaderboardCard,
  GameMetricCard,
  GamePanel,
  GameProgressBar,
  GameStatsGrid,
} from '../components/game'
import type { GameLeaderboardItem } from '../components/game'
import {
  useDashboardData,
  type DashboardDataPayload,
} from '../features/dashboard/hooks/useDashboardData'
import { useDocumentTitle } from '../hooks/useDocumentTitle'
import { formatRelativeTime } from '../utils/dateUtils'
import {
  candidate,
  selectTopMetrics,
  type MetricCandidate,
} from '../utils/dynamicMetrics'

/**
 * Agent Stats — scoreboard view for a single agent.
 *
 * Composes data from multiple sources:
 * - Agent details (name, model, persona)
 * - Quota (action points, rate limits, exhaustion state)
 * - Recent conversations (count + last activity)
 * - Memory count
 * - The agent's slice of the ecosystem dashboard snapshot (for popularity
 *   ranking vs. peers)
 *
 * Dynamically selects the top metrics so the page surfaces what's actually
 * interesting about this agent — a quiet agent might headline "memories"
 * while a busy one headlines "conversations" and "cost".
 *
 * Route: /ecosystem/[slug]/agent/[agentSlug]/stats
 */
export default function AgentStatsPage() {
  const navigate = useNavigate()
  const { agentSlug } = useParams<{ agentSlug: string }>()
  const { id: ecosystemId, slug: ecosystemSlug, name: ecosystemName } = useEcosystem()

  const { data: agent, isLoading: agentLoading, error: agentError } = useQuery({
    queryKey: ['agent-by-slug', agentSlug],
    queryFn: async () => {
      if (!agentSlug) throw new Error('agentSlug required')
      const res = await getAgentBySlug(agentSlug)
      return res.data
    },
    enabled: !!agentSlug,
  })

  const agentId = agent?.id

  // Per-page document title — pattern from PR #535. The hook's `scope` slot
  // takes the ecosystem name so multi-tenant sessions can disambiguate
  // ("Buddy Stats · Eric Lortie | LaborForge" vs. another tenant's Buddy).
  useDocumentTitle(agent ? `${agent.name} Stats` : null, { scope: ecosystemName })

  const { data: quota } = useQuery({
    queryKey: ['agent-quota', agentId],
    queryFn: async () => {
      if (!agentId) throw new Error('agentId required')
      const res = await getAgentQuota(agentId)
      return res.data
    },
    enabled: !!agentId,
    refetchInterval: 30_000,
  })

  const { data: memoryCount } = useQuery({
    queryKey: ['agent-memory-count', agentId],
    queryFn: async () => {
      if (!agentId) throw new Error('agentId required')
      const res = await getAgentMemoryCount(agentId)
      return res.data
    },
    enabled: !!agentId,
  })

  const { data: conversations } = useQuery({
    queryKey: ['agent-conversations', agentId, { limit: 10 }],
    queryFn: async () => {
      if (!agentId) throw new Error('agentId required')
      const result = await getConversationsByAgent(agentId, { limit: 10 })
      // getConversationsByAgent returns the array directly (not wrapped in .data)
      return result as unknown as Array<{
        id: number
        title?: string
        message_count?: number
        updated_at?: string | null
      }>
    },
    enabled: !!agentId,
  })

  const ecoQuery = useDashboardData({
    scopeType: 'ecosystem',
    ecosystemId,
    timeRange: '7d',
  })
  const ecoSnapshot = ecoQuery.data as DashboardDataPayload | undefined

  // Find this agent's slot in the ecosystem's popular-agents leaderboard, if any.
  const agentInLeaderboard = useMemo(() => {
    const popular = (ecoSnapshot?.ecosystem?.popularAgents ?? []) as Array<{
      agent_id: number
      conversation_count: number
    }>
    return popular.find((p) => p.agent_id === agentId)
  }, [ecoSnapshot, agentId])

  const agentRank = useMemo(() => {
    const popular = (ecoSnapshot?.ecosystem?.popularAgents ?? []) as Array<{
      agent_id: number
    }>
    const idx = popular.findIndex((p) => p.agent_id === agentId)
    return idx >= 0 ? idx + 1 : null
  }, [ecoSnapshot, agentId])

  // Build the candidate pool — same approach as the ecosystem scoreboard, but
  // scoped to per-agent fields.
  const candidates: MetricCandidate[] = useMemo(() => {
    if (!agent) return []

    const apMax = quota?.max_action_points ?? 0
    const apCurrent = quota?.current_action_points ?? 0
    const apUsed = Math.max(0, apMax - apCurrent)
    const apUsedPct = apMax > 0 ? (apUsed / apMax) * 100 : 0

    return [
      candidate({
        key: 'conversations',
        label: 'Conversations',
        value: agentInLeaderboard?.conversation_count ?? conversations?.length ?? null,
        category: 'engagement',
        icon: <ChatIcon />,
        glowColor: 'var(--game-primary)',
        weight: 1.3,
      }),
      candidate({
        key: 'memories',
        label: 'Memories',
        value: (memoryCount as any)?.count ?? (memoryCount as any)?.total ?? null,
        category: 'memory',
        icon: <MemoryIcon />,
        glowColor: 'var(--game-info)',
      }),
      candidate({
        key: 'action_points_used',
        label: 'Action Points Used',
        value: apUsed > 0 ? apUsed : null,
        displayValue: apMax > 0 ? `${apUsed.toLocaleString()} / ${apMax.toLocaleString()}` : undefined,
        category: 'automation',
        icon: <ActionPointsIcon />,
        glowColor:
          apUsedPct >= 90
            ? 'var(--game-danger)'
            : apUsedPct >= 70
              ? 'var(--game-warning)'
              : 'var(--game-success)',
        tooltip: `${apCurrent.toLocaleString()} remaining (${(100 - apUsedPct).toFixed(0)}% available)`,
        weight: 1.4, // quota is high-signal
      }),
      candidate({
        key: 'actions_today',
        label: 'Actions Today',
        value: quota?.actions_today ?? null,
        category: 'automation',
        icon: <ToolCallIcon />,
        glowColor: 'var(--game-info)',
      }),
      candidate({
        key: 'actions_per_hour',
        label: 'Actions Last Hour',
        value: quota?.actions_last_hour ?? null,
        displayValue:
          quota?.rate_limit_enabled && (quota.actions_per_hour ?? 0) > 0
            ? `${quota.actions_last_hour} / ${quota.actions_per_hour}`
            : undefined,
        category: 'automation',
        icon: <RateLimitIcon />,
        glowColor: 'var(--game-warning)',
      }),
      candidate({
        key: 'actions_in_progress',
        label: 'In Flight',
        value: quota?.actions_in_progress ?? null,
        category: 'automation',
        icon: <ConcurrentIcon />,
        glowColor: 'var(--game-info)',
        weight: 1.5, // small numbers but very high signal
        tooltip: 'Actions currently being processed',
      }),
    ].filter((c): c is MetricCandidate => c !== null)
  }, [agent, agentInLeaderboard, conversations, memoryCount, quota])

  const topMetrics = useMemo(
    () => selectTopMetrics(candidates, { count: 6, categoryDiversity: true }),
    [candidates],
  )

  const conversationLeaderboard: GameLeaderboardItem[] = useMemo(() => {
    return (conversations ?? []).slice(0, 10).map((c) => ({
      id: c.id,
      label: c.title || `Conversation #${c.id}`,
      sublabel: c.updated_at ? `Last activity: ${formatRelativeTime(c.updated_at)}` : undefined,
      value: c.message_count ?? 0,
      valueLabel: String(c.message_count ?? 0),
      onClick: () => navigate(`/ecosystem/${ecosystemSlug}/conversation/${c.id}`),
    }))
  }, [conversations, ecosystemSlug, navigate])

  if (agentLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <GamePanel
          title="Agent Stats"
          icon={<ScoreboardIcon />}
          loading
          agentId="agent-stats-page"
        >
          <Box />
        </GamePanel>
      </Box>
    )
  }

  if (agentError || !agent) {
    return (
      <Box sx={{ p: 3 }}>
        <GamePanel title="Agent Stats" icon={<ScoreboardIcon />} agentId="agent-stats-page">
          <GameAlert severity="error">
            Couldn't load agent. {agentError?.message ?? 'Agent not found.'}
          </GameAlert>
        </GamePanel>
      </Box>
    )
  }

  const apMax = quota?.max_action_points ?? 0
  const apCurrent = quota?.current_action_points ?? 0
  const apUsed = Math.max(0, apMax - apCurrent)
  const apUsedPct = apMax > 0 ? (apUsed / apMax) * 100 : 0
  const utilizationGlow =
    apUsedPct >= 90
      ? 'var(--game-danger)'
      : apUsedPct >= 70
        ? 'var(--game-warning)'
        : 'var(--game-success)'

  return (
    <Box sx={{ p: 3 }}>
      <Stack spacing={3}>
        {/* Agent header */}
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 2,
            flexWrap: 'wrap',
          }}
        >
          <Avatar
            src={(agent as any).avatar_url || undefined}
            sx={{
              width: 64,
              height: 64,
              bgcolor: 'var(--game-primary)',
              color: 'var(--game-surface-dark)',
              fontFamily: 'var(--game-font-heading)',
              fontWeight: 700,
              boxShadow: '0 0 16px var(--game-primary-glow)',
            }}
          >
            {agent.name?.charAt(0).toUpperCase() ?? 'A'}
          </Avatar>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
              <Typography
                component="h1"
                sx={{
                  fontFamily: 'var(--game-font-heading)',
                  fontSize: '1.5rem',
                  fontWeight: 700,
                  color: 'var(--game-text-primary)',
                }}
              >
                {agent.name}
              </Typography>
              {agentRank && (
                <GameChip
                  label={`#${agentRank} in ecosystem`}
                  size="sm"
                  color="success"
                  variant="outlined"
                />
              )}
              {!agent.enabled && (
                <GameChip label="Disabled" size="sm" color="default" variant="outlined" />
              )}
            </Box>
            <Typography
              sx={{
                color: 'var(--game-text-muted)',
                fontSize: '0.85rem',
                fontFamily: 'monospace',
              }}
            >
              @{agent.slug}
            </Typography>
            {(agent as any).persona && (
              <Typography
                sx={{
                  color: 'var(--game-text-secondary)',
                  fontSize: '0.9rem',
                  mt: 0.5,
                  display: '-webkit-box',
                  WebkitLineClamp: 2,
                  WebkitBoxOrient: 'vertical',
                  overflow: 'hidden',
                }}
              >
                {(agent as any).persona}
              </Typography>
            )}
          </Box>
          <Stack direction="row" spacing={1}>
            <GameButton
              variant="ghost"
              size="sm"
              endIcon={<OpenInNewIcon fontSize="small" />}
              onClick={() => navigate(`/ecosystem/${ecosystemSlug}/agent/${agentSlug}`)}
            >
              Agent Detail
            </GameButton>
            <GameButton
              variant="ghost"
              size="sm"
              endIcon={<OpenInNewIcon fontSize="small" />}
              onClick={() => navigate(`/ecosystem/${ecosystemSlug}/scoreboard`)}
            >
              Ecosystem Scoreboard
            </GameButton>
            <GameButton
              variant="ghost"
              size="sm"
              endIcon={<OpenInNewIcon fontSize="small" />}
              onClick={() => navigate(`/ecosystem/${ecosystemSlug}/activity?scope=agent&agent_id=${agentId}`)}
            >
              View Activity
            </GameButton>
          </Stack>
        </Box>

        {/* Agent identity chips */}
        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          {(agent as any).model && (
            <GameChip
              label={(agent as any).model}
              size="sm"
              variant="outlined"
              icon={<AgentIcon />}
            />
          )}
          {(agent as any).provider && (
            <GameChip label={(agent as any).provider} size="sm" variant="outlined" />
          )}
          {(agent as any).email && (
            <GameChip label={(agent as any).email} size="sm" variant="outlined" icon={<EmailIcon />} />
          )}
          {(agent as any).is_platform_agent && (
            <GameChip label="Platform Agent" size="sm" color="info" variant="outlined" />
          )}
        </Box>

        {/* Top metrics — dynamically selected */}
        {topMetrics.length > 0 ? (
          <GameStatsGrid density="comfortable" agentSection="agent-top-metrics">
            {topMetrics.map((m) => (
              <GameMetricCard
                key={m.key}
                value={m.displayValue ?? m.value ?? 0}
                suffix={m.displayValue ? undefined : m.suffix}
                label={m.label}
                icon={m.icon}
                glowColor={m.glowColor || 'var(--game-primary)'}
                tooltip={m.tooltip}
              />
            ))}
          </GameStatsGrid>
        ) : (
          <GameAlert severity="info">
            No measurable activity yet for this agent.
          </GameAlert>
        )}

        {/* Quota detail.
            Always render the panel when we have a quota row so the user
            sees the same surface for "enforced", "disabled", and
            "exhausted" states — matches the AgentialWorkflowsDashboard
            card and the AgentViewPage sidebar treatment. */}
        {quota && (
          <GamePanel
            title="Action Points"
            icon={<ActionPointsIcon />}
            glowColor={
              quota.action_points_enabled && apMax > 0
                ? utilizationGlow
                : 'var(--game-text-muted)'
            }
            agentId="agent-stats-quota"
          >
            <Stack spacing={1.5}>
              {quota.action_points_enabled && apMax > 0 ? (
                <Box>
                  <Box
                    sx={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'baseline',
                      mb: 0.5,
                    }}
                  >
                    <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.85rem' }}>
                      Used / Max
                    </Typography>
                    <Typography
                      sx={{
                        fontFamily: 'var(--game-font-heading)',
                        color: 'var(--game-text-primary)',
                        fontSize: '0.95rem',
                        fontWeight: 600,
                      }}
                    >
                      {apUsed.toLocaleString()} / {apMax.toLocaleString()}
                    </Typography>
                  </Box>
                  <GameProgressBar
                    value={Math.min(apUsedPct, 100)}
                    glowColor={utilizationGlow}
                    size="md"
                  />
                  <Typography
                    sx={{
                      color: 'var(--game-text-muted)',
                      fontSize: '0.75rem',
                      mt: 0.5,
                      display: 'block',
                    }}
                  >
                    {apCurrent.toLocaleString()} remaining · regenerates{' '}
                    {quota.regeneration_rate.toLocaleString()}/hour
                  </Typography>
                </Box>
              ) : (
                <GameAlert severity="info" variant="standard">
                  Action-point quotas are not enforced for this agent.
                </GameAlert>
              )}
              {quota.quota_exhausted && (
                <GameAlert severity="error" variant="standard">
                  Quota exhausted{quota.quota_exhausted_reason ? `: ${quota.quota_exhausted_reason}` : ''}
                </GameAlert>
              )}
              {quota.suspended && (
                <GameAlert severity="warning" variant="standard">
                  Suspended{quota.suspension_reason ? `: ${quota.suspension_reason}` : ''}
                </GameAlert>
              )}
            </Stack>
          </GamePanel>
        )}

        {/* Recent conversations leaderboard */}
        <GameLeaderboardCard
          title="Recent Conversations"
          subtitle="Ranked by message count"
          icon={<ChatIcon />}
          items={conversationLeaderboard}
          glowColor="var(--game-primary)"
          size="md"
          emptyMessage="No conversations yet for this agent"
          agentId="agent-stats-recent-conversations"
        />
      </Stack>
    </Box>
  )
}
