import React, { useMemo } from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import CostIcon from '@mui/icons-material/AttachMoney'
import ContentIcon from '@mui/icons-material/AutoStories'
import ToolIcon from '@mui/icons-material/Build'
import ChatIcon from '@mui/icons-material/Chat'
import MemoryIcon from '@mui/icons-material/Memory'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import MemberIcon from '@mui/icons-material/People'
import SocialIcon from '@mui/icons-material/Public'
import AgentIcon from '@mui/icons-material/SmartToy'
import ScoreboardIcon from '@mui/icons-material/Stars'
import TaskIcon from '@mui/icons-material/TaskAlt'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import { Box, Stack, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { useEcosystem } from '../components/EcosystemProvider'
import {
  GameAlert,
  GameButton,
  GameChip,
  GameLeaderboardCard,
  GameMetricCard,
  GamePanel,
  GameStatsGrid,
} from '../components/game'
import type { GameLeaderboardItem } from '../components/game'
import {
  useDashboardData,
  type DashboardDataPayload,
} from '../features/dashboard/hooks/useDashboardData'
import {
  candidate,
  selectTopMetrics,
  type MetricCandidate,
} from '../utils/dynamicMetrics'

/**
 * Ecosystem Scoreboard
 *
 * Headline page for an ecosystem — "what's happening right now". Reads the
 * same snapshot the dashboard does, but instead of showing every panel it:
 *
 * 1. Dynamically selects the most interesting metrics (top N by value, with
 *    category diversity) and surfaces them as GameMetricCards.
 * 2. Renders the popular-agents and expensive-conversations leaderboards
 *    from the snapshot.
 * 3. Links to /dashboard for deeper drill-in.
 *
 * Routes: /ecosystem/[slug]/scoreboard
 */
export default function EcosystemScoreboardPage() {
  const navigate = useNavigate()
  const { id: ecosystemId, slug: ecosystemSlug, name: ecosystemName } = useEcosystem()

  const query = useDashboardData({
    scopeType: 'ecosystem',
    ecosystemId,
    timeRange: '7d',
  })
  const data = query.data as DashboardDataPayload | undefined
  const isLoading = query.isLoading
  const error = query.error

  const eco = data?.ecosystem ?? null

  // Build the candidate pool from the snapshot. Each candidate carries a
  // category so the selector can ensure diversity (one engagement card,
  // one social card, etc) instead of five cost-related cards in a row.
  const candidates: MetricCandidate[] = useMemo(() => {
    if (!eco) return []

    const stats = eco.stats
    const costs = eco.costs
    const growth = eco.growth
    const extended = eco.extended

    // Cost — display formatting handled by `displayValue`.
    const totalCost = (costs as any)?.total_cost_usd ?? (costs as any)?.total ?? (costs as any)?.llm ?? null
    const costDisplay =
      totalCost != null && Number(totalCost) > 0
        ? Number(totalCost) >= 1000
          ? `$${(Number(totalCost) / 1000).toFixed(1)}K`
          : `$${Number(totalCost).toFixed(2)}`
        : undefined

    // Workflow / tool stats — pulled from the dashboard's existing analytics shapes
    const workflowStats = eco.workflowStats as any
    const toolStats = eco.toolStats as any

    return [
      candidate({
        key: 'agents',
        label: 'Agents',
        value: stats?.agent_count ?? null,
        category: 'engagement',
        icon: <AgentIcon />,
        glowColor: 'var(--game-primary)',
        weight: 1.2,
      }),
      candidate({
        key: 'conversations',
        label: 'Conversations',
        value: stats?.conversation_count ?? null,
        category: 'engagement',
        icon: <ChatIcon />,
        glowColor: 'var(--game-info)',
      }),
      candidate({
        key: 'members',
        label: 'Members',
        value: stats?.user_count ?? null,
        category: 'engagement',
        icon: <MemberIcon />,
        glowColor: 'var(--game-success)',
        tooltip: 'Total users with membership in this ecosystem',
        weight: 1.5, // small numbers but high signal — keep a member count visible
      }),
      candidate({
        key: 'tasks',
        label: 'Tasks',
        value: stats?.task_count ?? null,
        category: 'automation',
        icon: <TaskIcon />,
        glowColor: 'var(--game-warning)',
      }),
      candidate({
        key: 'workflows',
        label: 'Workflow Runs (7d)',
        value: workflowStats?.execution_summary?.total_executions ?? null,
        category: 'automation',
        icon: <WorkflowIcon />,
        glowColor: 'var(--game-primary)',
      }),
      candidate({
        key: 'tool_calls',
        label: 'Tool Calls (7d)',
        value: toolStats?.usage_summary?.total_calls ?? toolStats?.overview?.total_calls ?? null,
        category: 'automation',
        icon: <ToolIcon />,
        glowColor: 'var(--game-info)',
      }),
      candidate({
        key: 'cost',
        label: 'LLM Cost (7d)',
        value: totalCost,
        displayValue: costDisplay,
        category: 'cost',
        icon: <CostIcon />,
        glowColor: 'var(--game-warning)',
        weight: 1.5, // cost surfaces meaningful signal even at small absolute numbers
      }),
      candidate({
        key: 'social_posts',
        label: 'Social Posts',
        value: (extended as any)?.social?.posts_total ?? null,
        category: 'social',
        icon: <SocialIcon />,
        glowColor: 'var(--game-info)',
      }),
      candidate({
        key: 'social_rooms',
        label: 'Social Rooms',
        value: (extended as any)?.social?.rooms_total ?? null,
        category: 'social',
        icon: <SocialIcon />,
        glowColor: 'var(--game-success)',
        weight: 1.3,
      }),
      candidate({
        key: 'content_documents',
        label: 'Documents',
        value: (extended as any)?.content?.documents_total ?? null,
        category: 'content',
        icon: <ContentIcon />,
        glowColor: 'var(--game-primary)',
      }),
      candidate({
        key: 'content_summaries',
        label: 'Summaries',
        value: (extended as any)?.content?.summaries_total ?? null,
        category: 'content',
        icon: <ContentIcon />,
        glowColor: 'var(--game-info)',
      }),
      candidate({
        key: 'memories',
        label: 'Memories',
        value: (extended as any)?.memory?.total_memories ?? null,
        category: 'memory',
        icon: <MemoryIcon />,
        glowColor: 'var(--game-info)',
      }),
      candidate({
        key: 'conversations_new_7d',
        label: 'New Conversations (7d)',
        value: (growth as any)?.conversations_new ?? null,
        category: 'engagement',
        icon: <TrendingUpIcon />,
        glowColor: 'var(--game-success)',
        weight: 1.4, // growth is high-signal
      }),
      candidate({
        key: 'messages_new_7d',
        label: 'New Messages (7d)',
        value: (growth as any)?.messages_new ?? null,
        category: 'engagement',
        icon: <ChatIcon />,
        glowColor: 'var(--game-success)',
      }),
    ].filter((c): c is MetricCandidate => c !== null)
  }, [eco])

  const topMetrics = useMemo(
    () => selectTopMetrics(candidates, { count: 8, categoryDiversity: true }),
    [candidates],
  )

  const agentLeaderboard: GameLeaderboardItem[] = useMemo(() => {
    const agents = eco?.popularAgents ?? []
    return agents.slice(0, 10).map((a: any) => ({
      id: a.agent_id,
      label: a.agent_name,
      sublabel: a.description || undefined,
      value: a.conversation_count,
      valueLabel: a.conversation_count.toLocaleString(),
      onClick: () => navigate(`/ecosystem/${ecosystemSlug}/agent/${a.agent_id}`),
    }))
  }, [eco?.popularAgents, ecosystemSlug, navigate])

  const expensiveConvos: GameLeaderboardItem[] = useMemo(() => {
    const convos = eco?.expensiveConversations ?? []
    return convos.slice(0, 10).map((c: any) => ({
      id: c.conversation_id,
      label: c.title || `Conversation #${c.conversation_id}`,
      sublabel: `${c.username || 'unknown'} · ${c.message_count} messages · ${c.total_tokens.toLocaleString()} tokens`,
      value: c.total_cost,
      valueLabel:
        c.total_cost >= 1
          ? `$${c.total_cost.toFixed(2)}`
          : `$${c.total_cost.toFixed(4)}`,
      onClick: () => navigate(`/ecosystem/${ecosystemSlug}/conversation/${c.conversation_id}`),
    }))
  }, [eco?.expensiveConversations, ecosystemSlug, navigate])

  const headerActions = (
    <Stack direction="row" spacing={1}>
      <GameButton
        variant="ghost"
        size="sm"
        endIcon={<OpenInNewIcon fontSize="small" />}
        onClick={() => navigate(`/ecosystem/${ecosystemSlug}/dashboard`)}
      >
        Full Dashboard
      </GameButton>
      <GameButton
        variant="ghost"
        size="sm"
        endIcon={<OpenInNewIcon fontSize="small" />}
        onClick={() => navigate(`/ecosystem/${ecosystemSlug}/costs`)}
      >
        Cost Analytics
      </GameButton>
    </Stack>
  )

  if (isLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <GamePanel
          title="Scoreboard"
          icon={<ScoreboardIcon />}
          loading
          agentId="ecosystem-scoreboard"
        >
          <Box />
        </GamePanel>
      </Box>
    )
  }

  if (error || !eco) {
    return (
      <Box sx={{ p: 3 }}>
        <GamePanel
          title="Scoreboard"
          icon={<ScoreboardIcon />}
          agentId="ecosystem-scoreboard"
        >
          <GameAlert severity="error">
            Couldn't load the snapshot for this ecosystem.{' '}
            {error?.message ?? 'No data returned.'}
          </GameAlert>
        </GamePanel>
      </Box>
    )
  }

  const snapshotAt = (data as any)?.snapshotAt as string | undefined
  const snapshotAge = snapshotAt
    ? Math.max(0, Math.round((Date.now() - new Date(snapshotAt).getTime()) / 60_000))
    : null

  return (
    <Box sx={{ p: 3 }}>
      <Stack spacing={3}>
        {/* Hero */}
        <Box>
          <Box
            sx={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'flex-start',
              flexWrap: 'wrap',
              gap: 2,
              mb: 1,
            }}
          >
            <Box>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 0.5 }}>
                <ScoreboardIcon
                  sx={{ color: 'var(--game-primary)', fontSize: 28 }}
                />
                <Typography
                  sx={{
                    fontFamily: 'var(--game-font-heading)',
                    fontSize: '1.75rem',
                    fontWeight: 700,
                    color: 'var(--game-text-primary)',
                    letterSpacing: '0.02em',
                    textShadow: '0 0 20px var(--game-primary-glow)',
                  }}
                >
                  {ecosystemName || 'Ecosystem'} Scoreboard
                </Typography>
              </Box>
              <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.9rem' }}>
                What's happening across this ecosystem right now — top metrics
                selected from the latest snapshot.
              </Typography>
            </Box>
            {headerActions}
          </Box>

          {snapshotAt && (
            <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', mt: 1 }}>
              <GameChip
                label={
                  snapshotAge === null
                    ? 'Snapshot age unknown'
                    : snapshotAge === 0
                      ? 'Just now'
                      : `${snapshotAge}m ago`
                }
                size="sm"
                variant="outlined"
                color={snapshotAge != null && snapshotAge > 60 ? 'warning' : 'default'}
              />
              <GameChip label="7d window" size="sm" variant="outlined" />
            </Box>
          )}
        </Box>

        {/* Top metrics — dynamically selected */}
        {topMetrics.length > 0 ? (
          <GameStatsGrid density="comfortable" agentSection="scoreboard-top-metrics">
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
            No measurable activity yet. As agents start running, the scoreboard
            will populate from the snapshot (refreshed every 30 minutes).
          </GameAlert>
        )}

        {/* Side-by-side leaderboards */}
        <Box
          sx={{
            display: 'grid',
            gap: 2,
            gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
          }}
        >
          <GameLeaderboardCard
            title="Most Active Agents"
            subtitle="Ranked by conversation count"
            icon={<AgentIcon />}
            items={agentLeaderboard}
            glowColor="var(--game-primary)"
            size="md"
            emptyMessage="No agent activity yet"
            agentId="scoreboard-top-agents"
          />
          <GameLeaderboardCard
            title="Most Expensive Conversations"
            subtitle="Ranked by total LLM cost"
            icon={<CostIcon />}
            items={expensiveConvos}
            glowColor="var(--game-warning)"
            size="md"
            emptyMessage="No cost data yet"
            agentId="scoreboard-expensive-conversations"
          />
        </Box>
      </Stack>
    </Box>
  )
}
