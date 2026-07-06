import React, { forwardRef, useMemo } from 'react'
import { Box, Typography, styled } from '@mui/material'
import { GamePanel } from './GamePanel'
import { GameSparkline } from './GameSparkline'
import { shouldForwardTransientProp } from '../../utils/styled'

/**
 * GameLeaderboardCard Component
 *
 * Ranked list card with horizontal bars sized by relative value. Targets the
 * `popular-agents` / `top-tools` / `top-models` pattern that several
 * dashboard panels currently hand-roll as either an MUI table or a
 * `<Stack>` of bespoke rows.
 *
 * Each row has: rank index, label (with optional sublabel + leading visual),
 * a relative bar, the numeric value, and optional trend (sparkline +
 * delta). The bar width is computed from the max value in the supplied
 * items.
 */

// =============================================================================
// TYPES
// =============================================================================

export type GameLeaderboardSize = 'sm' | 'md'

export interface GameLeaderboardItem {
  /** Stable key for React reconciliation. */
  id: string | number
  /** Primary label (e.g., agent name, tool name). */
  label: string
  /** Optional second-line label (slug, ecosystem, etc.). */
  sublabel?: string
  /** Numeric value used to rank and to size the bar. */
  value: number
  /** Optional pre-formatted value string. Falls back to value.toLocaleString(). */
  valueLabel?: string
  /** Optional leading visual (avatar, icon). */
  leading?: React.ReactNode
  /** Optional trend series for an inline sparkline. */
  trend?: number[]
  /** Optional delta string (e.g., "+12%"). */
  deltaLabel?: string
  /** Optional click handler — row becomes interactive. */
  onClick?: () => void
}

export interface GameLeaderboardCardProps {
  /** Panel title. */
  title?: string
  /** Optional subtitle. */
  subtitle?: string
  /** Panel header icon. */
  icon?: React.ReactNode
  /** Items in rank order (descending value is the convention but not enforced). */
  items: GameLeaderboardItem[]
  /** Max items to render. Extra items are dropped. */
  maxItems?: number
  /** Show numeric rank (#1, #2, …). */
  showRank?: boolean
  /** Show relative bars. */
  showBars?: boolean
  /** Glow color used for top-rank emphasis and bar fill. */
  glowColor?: string
  /** Size variant for row density. */
  size?: GameLeaderboardSize
  /** Empty-state message. */
  emptyMessage?: string
  /** Loading state — panel renders its skeleton. */
  loading?: boolean
  /** Max panel height; rows scroll. */
  maxHeight?: number | string
  /** Panel actions slot. */
  actions?: React.ReactNode

  // Agent accessibility props
  agentId?: string
  agentName?: string
  agentSection?: string
}

// =============================================================================
// SIZE CONFIG
// =============================================================================

const sizeConfig: Record<
  GameLeaderboardSize,
  {
    rowPadding: string
    labelSize: string
    sublabelSize: string
    valueSize: string
    rankSize: string
    barHeight: number
    rowGap: string
  }
> = {
  sm: {
    rowPadding: '6px 8px',
    labelSize: '0.8rem',
    sublabelSize: '0.65rem',
    valueSize: '0.85rem',
    rankSize: '0.75rem',
    barHeight: 3,
    rowGap: '4px',
  },
  md: {
    rowPadding: '10px 12px',
    labelSize: '0.9rem',
    sublabelSize: '0.7rem',
    valueSize: '0.95rem',
    rankSize: '0.85rem',
    barHeight: 4,
    rowGap: '6px',
  },
}

// =============================================================================
// STYLED
// =============================================================================

interface RowProps {
  $size: GameLeaderboardSize
  $glowColor: string
  $clickable: boolean
  $rank: number
}

const Row = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<RowProps>(({ $size, $glowColor, $clickable, $rank }) => {
  const cfg = sizeConfig[$size]
  return {
    display: 'grid',
    gridTemplateColumns: 'auto minmax(0, 1fr) auto',
    alignItems: 'center',
    gap: '12px',
    padding: cfg.rowPadding,
    borderRadius: 'var(--game-radius-sm)',
    borderBottom: '1px solid var(--game-border-subtle)',
    cursor: $clickable ? 'pointer' : 'default',
    transition: 'background-color var(--game-transition-fast) ease',

    '&:last-of-type': {
      borderBottom: 'none',
    },

    '&:hover': $clickable
      ? {
          backgroundColor: `${$glowColor}10`,
        }
      : {},

    // Subtle emphasis on the top three
    ...($rank < 3 && {
      background: `linear-gradient(90deg, ${$glowColor}08 0%, transparent 60%)`,
    }),
  }
})

const RankCell = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameLeaderboardSize; $glowColor: string; $isTop: boolean }>(
  ({ $size, $glowColor, $isTop }) => {
    const cfg = sizeConfig[$size]
    return {
      fontFamily: '"Rajdhani", "Orbitron", var(--game-font-heading)',
      fontWeight: 700,
      fontSize: cfg.rankSize,
      letterSpacing: '0.02em',
      color: $isTop ? $glowColor : 'var(--game-text-muted)',
      minWidth: '24px',
      textAlign: 'center',
      textShadow: $isTop ? `0 0 8px ${$glowColor}60` : 'none',
    }
  },
)

const LabelStack = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameLeaderboardSize }>(({ $size }) => {
  const cfg = sizeConfig[$size]
  return {
    display: 'flex',
    flexDirection: 'column',
    gap: cfg.rowGap,
    minWidth: 0,
  }
})

const LabelText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameLeaderboardSize }>(({ $size }) => {
  const cfg = sizeConfig[$size]
  return {
    fontFamily: 'var(--game-font-body)',
    fontSize: cfg.labelSize,
    fontWeight: 600,
    color: 'var(--game-text-primary)',
    whiteSpace: 'nowrap',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
    lineHeight: 1.2,
  }
})

const SublabelText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameLeaderboardSize }>(({ $size }) => {
  const cfg = sizeConfig[$size]
  return {
    fontFamily: 'var(--game-font-body)',
    fontSize: cfg.sublabelSize,
    color: 'var(--game-text-muted)',
    whiteSpace: 'nowrap',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
    lineHeight: 1.2,
  }
})

const BarTrack = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameLeaderboardSize }>(({ $size }) => {
  const cfg = sizeConfig[$size]
  return {
    height: `${cfg.barHeight}px`,
    width: '100%',
    background: 'var(--game-border-subtle)',
    borderRadius: `${cfg.barHeight}px`,
    overflow: 'hidden',
    marginTop: '4px',
  }
})

const BarFill = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $pct: number; $glowColor: string }>(({ $pct, $glowColor }) => ({
  height: '100%',
  width: `${Math.max(0, Math.min(100, $pct))}%`,
  background: `linear-gradient(90deg, ${$glowColor}80, ${$glowColor})`,
  borderRadius: 'inherit',
  boxShadow: `0 0 6px ${$glowColor}40`,
  transition: 'width var(--game-transition-normal) ease',
}))

const ValueCell = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'flex-end',
  gap: '2px',
  flexShrink: 0,
})

const ValueText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameLeaderboardSize; $glowColor: string }>(
  ({ $size, $glowColor }) => {
    const cfg = sizeConfig[$size]
    return {
      fontFamily: '"Rajdhani", "Orbitron", var(--game-font-heading)',
      fontWeight: 700,
      fontSize: cfg.valueSize,
      color: 'var(--game-text-primary)',
      letterSpacing: '0.02em',
      textShadow: `0 0 8px ${$glowColor}20`,
      lineHeight: 1.1,
    }
  },
)

const DeltaText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameLeaderboardSize }>(({ $size }) => {
  const cfg = sizeConfig[$size]
  return {
    fontFamily: 'var(--game-font-body)',
    fontSize: cfg.sublabelSize,
    color: 'var(--game-text-muted)',
    lineHeight: 1,
  }
})

const LeadingWrapper = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  flexShrink: 0,
})

const EmptyState = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  padding: 'var(--game-space-xl)',
  color: 'var(--game-text-muted)',
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.85rem',
})

// =============================================================================
// COMPONENT
// =============================================================================

export const GameLeaderboardCard = forwardRef<HTMLDivElement, GameLeaderboardCardProps>(
  function GameLeaderboardCard(
    {
      title,
      subtitle,
      icon,
      items,
      maxItems,
      showRank = true,
      showBars = true,
      glowColor = 'var(--game-primary)',
      size = 'md',
      emptyMessage = 'No data to rank yet',
      loading = false,
      maxHeight,
      actions,
      agentId,
      agentName,
      agentSection,
    },
    ref,
  ) {
    const displayItems = useMemo(() => {
      if (!items) return []
      return maxItems ? items.slice(0, maxItems) : items
    }, [items, maxItems])

    const maxValue = useMemo(() => {
      if (displayItems.length === 0) return 0
      return Math.max(...displayItems.map((it) => Math.abs(it.value)), 0)
    }, [displayItems])

    return (
      <GamePanel
        ref={ref}
        title={title}
        subtitle={subtitle}
        icon={icon}
        actions={actions}
        glowColor={glowColor}
        loading={loading}
        maxHeight={maxHeight}
        noPadding
        agentId={agentId}
        agentName={agentName}
        agentSection={agentSection ?? 'leaderboard'}
        data-game-component="leaderboard-card"
      >
        {displayItems.length === 0 ? (
          <EmptyState>{emptyMessage}</EmptyState>
        ) : (
          <Box role="list">
            {displayItems.map((item, index) => {
              const pct = maxValue > 0 ? (Math.abs(item.value) / maxValue) * 100 : 0
              const valueLabel = item.valueLabel ?? item.value.toLocaleString()
              return (
                <Row
                  key={item.id}
                  $size={size}
                  $glowColor={glowColor}
                  $clickable={!!item.onClick}
                  $rank={index}
                  onClick={item.onClick}
                  role="listitem"
                  tabIndex={item.onClick ? 0 : undefined}
                  data-game-component="leaderboard-row"
                  data-rank={index + 1}
                >
                  {showRank ? (
                    <RankCell
                      $size={size}
                      $glowColor={glowColor}
                      $isTop={index < 3}
                    >
                      #{index + 1}
                    </RankCell>
                  ) : item.leading ? (
                    <LeadingWrapper>{item.leading}</LeadingWrapper>
                  ) : (
                    <Box />
                  )}

                  <LabelStack $size={size}>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
                      {showRank && item.leading && (
                        <LeadingWrapper>{item.leading}</LeadingWrapper>
                      )}
                      <LabelText $size={size}>{item.label}</LabelText>
                    </Box>
                    {item.sublabel && (
                      <SublabelText $size={size}>{item.sublabel}</SublabelText>
                    )}
                    {showBars && (
                      <BarTrack $size={size}>
                        <BarFill $pct={pct} $glowColor={glowColor} />
                      </BarTrack>
                    )}
                  </LabelStack>

                  <ValueCell>
                    <ValueText $size={size} $glowColor={glowColor}>
                      {valueLabel}
                    </ValueText>
                    {item.trend && item.trend.length > 0 && (
                      <GameSparkline
                        values={item.trend}
                        size="xs"
                        glowColor={glowColor}
                        showArea={false}
                        agentName={`${item.label} trend`}
                      />
                    )}
                    {item.deltaLabel && (
                      <DeltaText $size={size}>{item.deltaLabel}</DeltaText>
                    )}
                  </ValueCell>
                </Row>
              )
            })}
          </Box>
        )}
      </GamePanel>
    )
  },
)

export default GameLeaderboardCard
