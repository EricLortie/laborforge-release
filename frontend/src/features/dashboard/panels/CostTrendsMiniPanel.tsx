import React from 'react'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import TrendingDownIcon from '@mui/icons-material/TrendingDown'
import TrendingFlatIcon from '@mui/icons-material/TrendingFlat'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import { Box, Skeleton, Stack, Typography } from '@mui/material'
import { useCostTimeSeries } from '../../../hooks/useCostAnalytics'
import {
  GameButton,
  GameChip,
  GamePanel,
  GameSparkline,
} from '../../../components/game'

/**
 * Cost Trends Mini Panel
 *
 * Compact panel for the main dashboard: 7-day cost total, trend vs.
 * previous period, and an inline GameSparkline of daily costs. Replaces
 * the inline Chart.js line with GameSparkline so the panel doesn't pull
 * the full chart bundle for what is conceptually a sparkline.
 *
 * Migrated to game primitives — see
 * docs/architecture/STATS_AND_REPORTING_AUDIT.md.
 */

interface CostTrendsMiniPanelProps {
  ecosystemId: number
  ecosystemSlug?: string
  onViewDetails?: () => void
}

const formatCurrency = (value: number): string => {
  if (value >= 1000) {
    return `$${(value / 1000).toFixed(1)}K`
  }
  if (value >= 1) {
    return `$${value.toFixed(2)}`
  }
  return `$${value.toFixed(4)}`
}

const CostTrendsMiniPanel: React.FC<CostTrendsMiniPanelProps> = ({
  ecosystemId,
  onViewDetails,
}) => {
  const { data, isLoading, isError } = useCostTimeSeries({
    scope: 'ecosystem',
    ecosystem_id: ecosystemId,
    range: '7d',
    granularity: 'day',
    include_comparison: true,
  })

  if (isLoading) {
    return (
      <GamePanel title="Cost Trend" agentId="cost-trends-mini-panel">
        <Skeleton
          variant="rectangular"
          height={80}
          sx={{
            bgcolor: 'var(--game-border-subtle)',
            borderRadius: 'var(--game-radius-sm)',
          }}
        />
      </GamePanel>
    )
  }

  if (isError || !data) {
    return (
      <GamePanel title="Cost Trend" agentId="cost-trends-mini-panel">
        <Typography sx={{ color: 'var(--game-text-muted)' }}>
          Unable to load cost data
        </Typography>
      </GamePanel>
    )
  }

  const series = data.series || []
  const comparison = data.comparison
  const currentTotal = comparison?.current_total || 0
  const sparklineValues = series.map((d) => d.cost_usd)

  const TrendIcon =
    comparison?.direction === 'up'
      ? TrendingUpIcon
      : comparison?.direction === 'down'
        ? TrendingDownIcon
        : TrendingFlatIcon

  // For cost: down is good, up is bad.
  const trendGlow =
    comparison?.direction === 'up'
      ? 'var(--game-danger)'
      : comparison?.direction === 'down'
        ? 'var(--game-success)'
        : 'var(--game-text-muted)'

  const sparklineGlow =
    comparison?.direction === 'up'
      ? 'var(--game-danger)'
      : 'var(--game-primary)'

  return (
    <GamePanel
      title="Cost Trend"
      glowColor="var(--game-primary)"
      actions={
        onViewDetails ? (
          <GameButton
            size="sm"
            variant="ghost"
            endIcon={<OpenInNewIcon fontSize="small" />}
            onClick={onViewDetails}
          >
            Details
          </GameButton>
        ) : undefined
      }
      agentId="cost-trends-mini-panel"
      agentSection="cost-trends"
    >
      <Stack spacing={1}>
        <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 1 }}>
          <Typography
            sx={{
              fontFamily: '"Rajdhani", "Orbitron", var(--game-font-heading)',
              fontWeight: 700,
              fontSize: '2rem',
              color: 'var(--game-text-primary)',
              textShadow: '0 0 20px var(--game-primary-glow)',
              lineHeight: 1.1,
            }}
          >
            {formatCurrency(currentTotal)}
          </Typography>
          <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.75rem' }}>
            last 7 days
          </Typography>
        </Box>

        {comparison && comparison.change_percent !== 0 && (
          <Box>
            <GameChip
              icon={<TrendIcon sx={{ fontSize: 14, color: trendGlow }} />}
              label={`${comparison.change_percent > 0 ? '+' : ''}${comparison.change_percent.toFixed(1)}% vs prev`}
              size="sm"
              variant="outlined"
              sx={{ color: trendGlow, borderColor: trendGlow }}
            />
          </Box>
        )}

        <Box sx={{ mt: 1, display: 'flex', justifyContent: 'center' }}>
          <GameSparkline
            values={sparklineValues}
            width={320}
            height={60}
            glowColor={sparklineGlow}
            showArea
            showLastPoint
            agentName="7-day cost trend"
          />
        </Box>
      </Stack>
    </GamePanel>
  )
}

export default CostTrendsMiniPanel
