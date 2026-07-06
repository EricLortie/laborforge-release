import React from 'react'
import CacheIcon from '@mui/icons-material/Cached'
import ReasoningIcon from '@mui/icons-material/Psychology'
import RetryIcon from '@mui/icons-material/Replay'
import EfficiencyIcon from '@mui/icons-material/Speed'
import WarningIcon from '@mui/icons-material/Warning'
import { Box, Stack, Typography } from '@mui/material'
import { EmptyState } from '../components/InsightPrimitives'
import { formatNumber, formatPercentage } from '../utils/formatters'
import {
  GameAlert,
  GameChip,
  GameMetricCard,
  GamePanel,
  GameProgressBar,
  GameStatsGrid,
} from '../../../components/game'

/**
 * Extended Token Metrics Panel
 *
 * Displays advanced token metrics including:
 * - Reasoning tokens (Claude 3.5+ thinking tokens)
 * - Cache efficiency (prompt caching hit rate)
 * - Retry waste (tokens lost to failed requests)
 * - Context utilization
 *
 * Migrated to game primitives — see docs/architecture/STATS_AND_REPORTING_AUDIT.md.
 */

interface ExtendedTokenMetrics {
  reasoning_tokens?: number
  cache_read_tokens?: number
  cache_creation_tokens?: number
  retry_tokens?: number
  context_tokens_avg?: number
  context_tokens_max?: number
  cache_hit_ratio?: number
  retry_waste_ratio?: number
}

interface ExtendedTokenMetricsPanelProps {
  data: any
  scope: {
    scopeType: 'platform' | 'ecosystem'
    timeRange: string
  }
}

// Threshold → glow color (game-theme tokens, not MUI palette names)
const cacheEfficiencyGlow = (ratio: number): string => {
  if (ratio >= 50) return 'var(--game-success)'
  if (ratio >= 20) return 'var(--game-warning)'
  return 'var(--game-danger)'
}

const retryWasteGlow = (ratio: number): string => {
  if (ratio < 2) return 'var(--game-success)'
  if (ratio < 10) return 'var(--game-warning)'
  return 'var(--game-danger)'
}

const cacheLabelFor = (ratio: number): string =>
  ratio >= 50 ? 'Excellent' : ratio >= 20 ? 'Good' : 'Low'

const retryLabelFor = (ratio: number): string =>
  ratio < 2 ? 'Minimal' : ratio < 10 ? 'Some waste' : 'High waste'

const reasoningLabelFor = (count: number): string =>
  count > 100000 ? 'High usage' : count > 10000 ? 'Moderate' : 'Light'

export const ExtendedTokenMetricsPanel: React.FC<ExtendedTokenMetricsPanelProps> = ({
  data,
  scope,
}) => {
  const costsByWindow = (data as any)?.costsByWindow?.[scope.timeRange]
  const costs = costsByWindow || (data as any)?.costs || {}
  const extendedTokens: ExtendedTokenMetrics = costs?.extended_tokens || {}

  const hasData =
    (extendedTokens.reasoning_tokens && extendedTokens.reasoning_tokens > 0) ||
    (extendedTokens.cache_read_tokens && extendedTokens.cache_read_tokens > 0) ||
    (extendedTokens.retry_tokens && extendedTokens.retry_tokens > 0) ||
    (extendedTokens.cache_hit_ratio && extendedTokens.cache_hit_ratio > 0)

  if (!hasData) {
    return (
      <GamePanel
        title="Extended Token Metrics"
        subtitle="Cache efficiency, reasoning tokens, and retry analysis"
        agentId="extended-token-metrics-panel"
      >
        <EmptyState
          title="No Extended Metrics"
          description="Extended token metrics are collected during LLM operations. Start some conversations to see data here."
        />
      </GamePanel>
    )
  }

  const reasoningTokens = extendedTokens.reasoning_tokens ?? 0
  const cacheReadTokens = extendedTokens.cache_read_tokens ?? 0
  const cacheCreationTokens = extendedTokens.cache_creation_tokens ?? 0
  const retryTokens = extendedTokens.retry_tokens ?? 0
  const cacheHitRatio = (extendedTokens.cache_hit_ratio ?? 0) * 100
  const retryWasteRatio = (extendedTokens.retry_waste_ratio ?? 0) * 100

  const cacheGlow = cacheEfficiencyGlow(cacheHitRatio)
  const retryGlow = retryWasteGlow(retryWasteRatio)

  const headerAction =
    retryWasteRatio > 5 ? (
      <GameChip
        icon={<WarningIcon />}
        label={`${retryWasteRatio.toFixed(1)}% retry waste`}
        color="warning"
        size="sm"
      />
    ) : cacheHitRatio > 30 ? (
      <GameChip
        icon={<CacheIcon />}
        label={`${cacheHitRatio.toFixed(0)}% cache hits`}
        color="success"
        size="sm"
      />
    ) : null

  return (
    <GamePanel
      title="Extended Token Metrics"
      subtitle={`Last ${scope.timeRange} • Cache, reasoning, and retry analysis`}
      actions={headerAction}
      agentId="extended-token-metrics-panel"
      agentSection="extended-tokens"
    >
      <Stack spacing={3}>
        {/* KPI overview */}
        <GameStatsGrid density="comfortable" agentSection="extended-token-kpis">
          <GameMetricCard
            value={formatPercentage(cacheHitRatio)}
            label="Cache Hit Rate"
            icon={<CacheIcon />}
            glowColor={cacheGlow}
            tooltip={`${cacheLabelFor(
              cacheHitRatio,
            )} — percentage of prompt tokens served from cache`}
          />
          <GameMetricCard
            value={formatPercentage(retryWasteRatio)}
            label="Retry Waste"
            icon={<RetryIcon />}
            glowColor={retryGlow}
            tooltip={`${retryLabelFor(
              retryWasteRatio,
            )} — percentage of tokens wasted on failed requests`}
          />
          <GameMetricCard
            value={reasoningTokens}
            label="Reasoning Tokens"
            icon={<ReasoningIcon />}
            glowColor="var(--game-info)"
            tooltip={`${reasoningLabelFor(
              reasoningTokens,
            )} — tokens used for model "thinking" (Claude 3.5+)`}
          />
          <GameMetricCard
            value={cacheReadTokens}
            label="Cached Tokens"
            icon={<EfficiencyIcon />}
            glowColor="var(--game-primary)"
            tooltip="Tokens served from prompt cache (~90% cheaper than regular input)"
          />
        </GameStatsGrid>

        {/* Cache + Retry breakdown side-by-side */}
        <Box
          sx={{
            display: 'grid',
            gap: 2,
            gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
          }}
        >
          {/* Cache Performance */}
          <Box>
            <Typography
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontSize: '0.85rem',
                color: 'var(--game-text-muted)',
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                mb: 1,
              }}
            >
              Cache Performance
            </Typography>
            <Stack spacing={1.5}>
              <GameProgressBar
                value={Math.min(cacheHitRatio, 100)}
                label={`Cache Hit Rate — ${formatPercentage(cacheHitRatio)}`}
                labelPosition="top"
                glowColor={cacheGlow}
                size="md"
              />

              <Box
                sx={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                }}
              >
                <Typography
                  sx={{
                    color: 'var(--game-text-muted)',
                    fontSize: '0.85rem',
                  }}
                >
                  Tokens read from cache
                </Typography>
                <Typography
                  sx={{
                    color: 'var(--game-success)',
                    fontWeight: 600,
                    fontSize: '0.9rem',
                  }}
                >
                  {formatNumber(cacheReadTokens)}
                </Typography>
              </Box>

              <Box
                sx={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                }}
              >
                <Typography
                  sx={{
                    color: 'var(--game-text-muted)',
                    fontSize: '0.85rem',
                  }}
                >
                  Tokens cached (creation)
                </Typography>
                <Typography
                  sx={{
                    color: 'var(--game-info)',
                    fontWeight: 600,
                    fontSize: '0.9rem',
                  }}
                >
                  {formatNumber(cacheCreationTokens)}
                </Typography>
              </Box>

              <GameAlert severity="info" variant="standard">
                Prompt caching reduces costs by ~90% for repeated context.
                Higher hit rates = lower costs.
              </GameAlert>
            </Stack>
          </Box>

          {/* Retry Analysis */}
          <Box>
            <Typography
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontSize: '0.85rem',
                color: 'var(--game-text-muted)',
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                mb: 1,
              }}
            >
              Retry Analysis
            </Typography>
            <Stack spacing={1.5}>
              <GameProgressBar
                value={Math.min(retryWasteRatio * 5, 100)}
                label={`Retry Waste Rate — ${formatPercentage(retryWasteRatio)}`}
                labelPosition="top"
                glowColor={retryGlow}
                size="md"
              />

              <Box
                sx={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                }}
              >
                <Typography
                  sx={{
                    color: 'var(--game-text-muted)',
                    fontSize: '0.85rem',
                  }}
                >
                  Tokens wasted on retries
                </Typography>
                <Typography
                  sx={{
                    color: retryTokens > 0 ? 'var(--game-warning)' : 'var(--game-text-muted)',
                    fontWeight: 600,
                    fontSize: '0.9rem',
                  }}
                >
                  {formatNumber(retryTokens)}
                </Typography>
              </Box>

              {retryWasteRatio > 5 ? (
                <GameAlert severity="warning" variant="standard">
                  High retry rate detected. Check provider health and rate
                  limits. Consider enabling fallback providers.
                </GameAlert>
              ) : (
                <GameAlert severity="info" variant="standard">
                  Retries waste tokens on failed requests. Low retry rates
                  indicate stable provider connectivity.
                </GameAlert>
              )}
            </Stack>
          </Box>
        </Box>
      </Stack>
    </GamePanel>
  )
}

export default ExtendedTokenMetricsPanel
