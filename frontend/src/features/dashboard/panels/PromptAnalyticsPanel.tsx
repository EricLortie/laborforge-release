import React from 'react'
import RefinementIcon from '@mui/icons-material/AutoFixHigh'
import ToolsIcon from '@mui/icons-material/Build'
import TruncateIcon from '@mui/icons-material/ContentCut'
import TokenIcon from '@mui/icons-material/DataObject'
import MemoryIcon from '@mui/icons-material/Memory'
import SpeedIcon from '@mui/icons-material/Speed'
import { Box, Stack, Typography } from '@mui/material'
import { EmptyState } from '../components/InsightPrimitives'
import { formatNumber, formatPercentage } from '../utils/formatters'
import {
  GameAlert,
  GameChip,
  GameLeaderboardCard,
  GameMetricCard,
  GamePanel,
  GameProgressBar,
  GameStatsGrid,
} from '../../../components/game'
import type { GameLeaderboardItem } from '../../../components/game'

/**
 * Prompt Analytics Panel
 *
 * Token budget efficiency, truncation rate, build performance, semantic
 * tool refinement, section-token breakdown. Migrated to game primitives —
 * see docs/architecture/STATS_AND_REPORTING_AUDIT.md.
 */

interface PromptMetrics {
  time_range?: string
  messages_with_metrics?: number
  avg_budget_used_pct?: number | null
  truncation_rate_pct?: number | null
  avg_prompt_build_ms?: number | null
  semantic_refinement_rate_pct?: number | null
  avg_tools_active?: number | null
  avg_tools_total?: number | null
  section_token_avg?: Record<string, number>
}

interface PromptAnalyticsPanelProps {
  data: any
  scope: {
    scopeType: 'platform' | 'ecosystem'
    timeRange: string
  }
}

const budgetGlow = (pct: number): string => {
  if (pct < 70) return 'var(--game-success)'
  if (pct < 90) return 'var(--game-warning)'
  return 'var(--game-danger)'
}

const buildTimeGlow = (ms: number): string => {
  if (ms < 50) return 'var(--game-success)'
  if (ms < 150) return 'var(--game-warning)'
  return 'var(--game-danger)'
}

const truncationGlow = (pct: number): string =>
  pct > 20 ? 'var(--game-warning)' : 'var(--game-success)'

const utilizationGlow = (pct: number): string => {
  if (pct < 50) return 'var(--game-success)'
  if (pct < 80) return 'var(--game-warning)'
  return 'var(--game-danger)'
}

const formatSectionName = (section: string): string =>
  section.replace(/_/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase())

const sectionLabelSx = {
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.85rem',
  color: 'var(--game-text-muted)',
  textTransform: 'uppercase' as const,
  letterSpacing: '0.05em',
  mb: 1,
}

export const PromptAnalyticsPanel: React.FC<PromptAnalyticsPanelProps> = ({
  data,
  scope,
}) => {
  const promptMetricsByWindow = (data as any)?.promptMetricsByWindow
  const promptMetrics: PromptMetrics =
    promptMetricsByWindow?.[scope.timeRange] ?? (data as any)?.promptMetrics ?? {}

  const hasData =
    promptMetrics.messages_with_metrics && promptMetrics.messages_with_metrics > 0

  if (!hasData) {
    return (
      <GamePanel
        title="Prompt Analytics"
        subtitle="Token budget efficiency and prompt building performance"
        agentId="prompt-analytics-panel"
      >
        <EmptyState
          title="No Prompt Data"
          description="No prompt metrics available yet. Metrics are collected during agent conversations."
        />
      </GamePanel>
    )
  }

  const budgetUsed = promptMetrics.avg_budget_used_pct ?? 0
  const truncationRate = promptMetrics.truncation_rate_pct ?? 0
  const buildTime = promptMetrics.avg_prompt_build_ms ?? 0
  const refinementRate = promptMetrics.semantic_refinement_rate_pct ?? 0
  const avgToolsActive = promptMetrics.avg_tools_active ?? 0
  const avgToolsTotal = promptMetrics.avg_tools_total ?? 0
  const sectionTokens = promptMetrics.section_token_avg ?? {}
  const messagesAnalyzed = promptMetrics.messages_with_metrics ?? 0

  const toolUtilization = avgToolsTotal > 0 ? (avgToolsActive / avgToolsTotal) * 100 : 0

  // Build the section-token leaderboard items
  const totalSectionTokens = Object.values(sectionTokens).reduce(
    (sum, t) => sum + (t as number),
    0,
  )
  const sectionItems: GameLeaderboardItem[] = Object.entries(sectionTokens)
    .sort(([, a], [, b]) => (b as number) - (a as number))
    .slice(0, 10)
    .map(([section, tokens], index) => {
      const pct = totalSectionTokens > 0 ? ((tokens as number) / totalSectionTokens) * 100 : 0
      return {
        id: section,
        label: formatSectionName(section),
        sublabel: `${formatPercentage(pct)} of prompt`,
        value: tokens as number,
        valueLabel: formatNumber(Math.round(tokens as number)),
        leading: <TokenIcon fontSize="small" sx={{ color: 'var(--game-text-muted)' }} />,
      }
    })

  return (
    <GamePanel
      title="Prompt Analytics"
      subtitle={`Last ${scope.timeRange} • ${formatNumber(messagesAnalyzed)} messages analyzed`}
      glowColor="var(--game-primary)"
      agentId="prompt-analytics-panel"
      agentSection="prompt-analytics"
    >
      <Stack spacing={3}>
        {/* KPI overview */}
        <GameStatsGrid density="comfortable" agentSection="prompt-kpis">
          <GameMetricCard
            value={formatPercentage(budgetUsed)}
            label="Avg Budget Used"
            icon={<MemoryIcon />}
            glowColor={budgetGlow(budgetUsed)}
            tooltip={
              budgetUsed < 70
                ? 'Efficient — average token-budget usage stays well under limit'
                : budgetUsed < 90
                  ? 'Moderate — average token-budget usage'
                  : 'Near limit — prompts run close to token budget'
            }
          />
          <GameMetricCard
            value={formatPercentage(truncationRate)}
            label="Truncation Rate"
            icon={<TruncateIcon />}
            glowColor={truncationGlow(truncationRate)}
            tooltip={
              truncationRate < 10
                ? 'Minimal — content rarely truncated'
                : truncationRate < 30
                  ? 'Some truncation — occasional content drops'
                  : 'Frequent — content often truncated to fit budget'
            }
          />
          <GameMetricCard
            value={Math.round(buildTime)}
            suffix="ms"
            label="Avg Build Time"
            icon={<SpeedIcon />}
            glowColor={buildTimeGlow(buildTime)}
            tooltip={
              buildTime < 50
                ? 'Fast prompt assembly'
                : buildTime < 150
                  ? 'Moderate prompt assembly'
                  : 'Slow — investigate prompt assembly hot spots'
            }
          />
          <GameMetricCard
            value={formatPercentage(refinementRate)}
            label="Semantic Refinement"
            icon={<RefinementIcon />}
            glowColor="var(--game-info)"
            tooltip="Percentage of prompts using semantic tool ordering for relevance"
          />
        </GameStatsGrid>

        {/* Tool efficiency + Budget health side-by-side */}
        <Box
          sx={{
            display: 'grid',
            gap: 2,
            gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
          }}
        >
          <Box>
            <Typography sx={sectionLabelSx}>Tool Selection Efficiency</Typography>
            <Stack spacing={1.5}>
              <Box>
                <Box
                  sx={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    mb: 0.5,
                  }}
                >
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <ToolsIcon
                      fontSize="small"
                      sx={{ color: 'var(--game-primary)' }}
                    />
                    <Typography sx={{ fontSize: '0.9rem', color: 'var(--game-text-primary)' }}>
                      Active Tools per Prompt
                    </Typography>
                  </Box>
                  <Typography sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}>
                    {avgToolsActive.toFixed(1)} / {avgToolsTotal.toFixed(1)}
                  </Typography>
                </Box>
                <GameProgressBar
                  value={toolUtilization}
                  glowColor={utilizationGlow(toolUtilization)}
                  size="md"
                />
                <Typography
                  sx={{
                    color: 'var(--game-text-muted)',
                    fontSize: '0.8rem',
                    mt: 0.5,
                  }}
                >
                  {formatPercentage(toolUtilization)} of available tools selected per prompt
                </Typography>
              </Box>

              <GameAlert severity="info" variant="standard">
                Lower tool counts improve prompt efficiency. Semantic refinement
                selects only relevant tools based on message context.
              </GameAlert>
            </Stack>
          </Box>

          <Box>
            <Typography sx={sectionLabelSx}>Budget Health</Typography>
            <Stack spacing={1.5}>
              <GameProgressBar
                value={Math.min(budgetUsed, 100)}
                label={`Budget Utilization — ${formatPercentage(budgetUsed)}`}
                labelPosition="top"
                glowColor={budgetGlow(budgetUsed)}
                size="md"
              />
              <GameProgressBar
                value={Math.min(truncationRate, 100)}
                label={`Truncation Rate — ${formatPercentage(truncationRate)}`}
                labelPosition="top"
                glowColor={truncationGlow(truncationRate)}
                size="md"
              />

              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mt: 1 }}>
                <GameChip
                  label={`${formatNumber(messagesAnalyzed)} messages`}
                  size="sm"
                  variant="outlined"
                />
                {refinementRate > 0 && (
                  <GameChip
                    label="Semantic ordering active"
                    size="sm"
                    color="info"
                    variant="outlined"
                  />
                )}
              </Box>
            </Stack>
          </Box>
        </Box>

        {/* Section token breakdown */}
        {sectionItems.length > 0 && (
          <GameLeaderboardCard
            title="Average Tokens by Section"
            items={sectionItems}
            glowColor="var(--game-primary)"
            size="md"
            agentId="prompt-section-tokens-leaderboard"
          />
        )}
      </Stack>
    </GamePanel>
  )
}

export default PromptAnalyticsPanel
