import React from 'react'
import TimeIcon from '@mui/icons-material/AccessTime'
import ContentIcon from '@mui/icons-material/Article'
import NewIcon from '@mui/icons-material/Celebration'
import ConversationIcon from '@mui/icons-material/Forum'
import AgentIcon from '@mui/icons-material/SmartToy'
import SpendIcon from '@mui/icons-material/AttachMoney'
import { Box, Typography } from '@mui/material'
import { differenceInDays, formatDistanceToNow, parseISO } from 'date-fns'
import { GameCard, GameTooltip } from '../../../game'
import { formatMetricDisplay } from '../../../../types/platformMetrics'

interface EcosystemQuickStatsProps {
  agentCount?: number
  contentCount?: number
  conversationCount?: number
  trackedSpend24h?: number | null
  trackedSpend7d?: number | null
  ledgerRows24h?: number | null
  lastActivity?: string | null
  createdAt?: string | null
  onNavigateToTab: (tab: string) => void
}

interface StatItemProps {
  icon: React.ReactNode
  value: string | number
  label: string
  subtext?: string
  onClick?: () => void
  highlight?: boolean
}

function StatItem({ icon, value, label, subtext, onClick, highlight }: StatItemProps) {
  const isClickable = typeof onClick === 'function'
  const content = (
    <Box
      component={isClickable ? 'button' : 'div'}
      type={isClickable ? 'button' : undefined}
      onClick={onClick}
      sx={{
        width: '100%',
        height: '100%',
        minHeight: 72,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        p: { xs: 1, sm: 1.25 },
        borderRadius: 1,
        bgcolor: highlight ? 'color-mix(in srgb, var(--game-primary) 8%, transparent)' : 'transparent',
        border: highlight ? '1px solid var(--game-primary-dim)' : '1px solid transparent',
        cursor: isClickable ? 'pointer' : 'default',
        transition: [
          'background-color 0.2s ease',
          'border-color 0.2s ease',
          'box-shadow 0.2s ease',
          'transform 0.2s ease',
        ].join(', '),
        textAlign: 'center',
        font: 'inherit',
        color: 'inherit',
        appearance: 'none',
        WebkitTapHighlightColor: 'transparent',
        touchAction: 'manipulation',
        '&:hover': isClickable
          ? {
              bgcolor: 'color-mix(in srgb, var(--game-primary) 12%, transparent)',
              borderColor: 'var(--game-primary)',
              transform: 'translateY(-1px)',
            }
          : {},
        '&:focus-visible': isClickable
          ? {
              outline: '2px solid var(--game-primary)',
              outlineOffset: 2,
              borderColor: 'var(--game-primary)',
            }
          : {},
      }}
    >
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 0.5,
          mb: 0.25,
        }}
      >
        <Box sx={{ color: 'var(--game-primary)', display: 'flex' }}>{icon}</Box>
        <Typography
          variant="h6"
          sx={{
            fontWeight: 700,
            fontFamily: 'var(--game-font-heading)',
            fontVariantNumeric: 'tabular-nums',
            color: 'var(--game-text-primary)',
            fontSize: { xs: '0.95rem', sm: '1.1rem' },
            whiteSpace: 'nowrap',
          }}
        >
          {value}
        </Typography>
      </Box>
      <Typography
        variant="caption"
        sx={{
          color: 'var(--game-text-muted)',
          fontWeight: 600,
          textTransform: 'uppercase',
          letterSpacing: '0.03em',
          fontSize: '0.6rem',
          whiteSpace: 'nowrap',
        }}
      >
        {label}
      </Typography>
    </Box>
  )

  return subtext ? <GameTooltip title={subtext}>{content}</GameTooltip> : content
}

/**
 * Quick stats band showing ecosystem vitality at a glance.
 * Clickable stats navigate to relevant tabs.
 */
export function EcosystemQuickStats({
  agentCount = 0,
  contentCount = 0,
  conversationCount = 0,
  trackedSpend24h,
  trackedSpend7d,
  ledgerRows24h,
  lastActivity,
  createdAt,
  onNavigateToTab,
}: EcosystemQuickStatsProps) {
  // Compute activity status
  const getActivityStatus = () => {
    if (!lastActivity) return { text: 'No activity', isRecent: false }
    try {
      const activityDate = parseISO(lastActivity)
      const daysSince = differenceInDays(new Date(), activityDate)
      if (daysSince === 0) return { text: 'Active today', isRecent: true }
      if (daysSince <= 1) return { text: 'Active yesterday', isRecent: true }
      if (daysSince <= 7) return { text: `Active ${daysSince}d ago`, isRecent: true }
      return { text: formatDistanceToNow(activityDate, { addSuffix: true }), isRecent: false }
    } catch {
      return { text: 'Unknown', isRecent: false }
    }
  }

  // Check if ecosystem is new (created within last 30 days)
  const isNewEcosystem = () => {
    if (!createdAt) return false
    try {
      const created = parseISO(createdAt)
      return differenceInDays(new Date(), created) <= 30
    } catch {
      return false
    }
  }

  const activityStatus = getActivityStatus()
  const isNew = isNewEcosystem()

  return (
    <GameCard
      variant="default"
      size="sm"
      sx={{
        p: { xs: 1, sm: 1.25 },
        width: '100%',
      }}
    >
      <Box
        sx={{
          display: 'grid',
          width: '100%',
          gridTemplateColumns: 'repeat(auto-fit, minmax(108px, 1fr))',
          gap: { xs: 0.75, sm: 1 },
          alignItems: 'stretch',
        }}
      >
      <StatItem
        icon={<AgentIcon sx={{ fontSize: 18 }} />}
        value={agentCount}
        label="Agents"
        onClick={() => onNavigateToTab('agents')}
      />

      <StatItem
        icon={<ContentIcon sx={{ fontSize: 18 }} />}
        value={contentCount}
        label="Content"
        onClick={() => onNavigateToTab('content')}
      />

      <StatItem
        icon={<ConversationIcon sx={{ fontSize: 18 }} />}
        value={conversationCount}
        label="Chats"
        onClick={() => onNavigateToTab('conversations')}
      />

      {trackedSpend24h != null && (
        <StatItem
          icon={<SpendIcon sx={{ fontSize: 18 }} />}
          value={formatMetricDisplay(trackedSpend24h, 'currency_usd')}
          label="Spend (24h)"
          subtext={[
            trackedSpend7d != null ? `${formatMetricDisplay(trackedSpend7d, 'currency_usd')} tracked (7d)` : null,
            ledgerRows24h != null ? `${ledgerRows24h.toLocaleString()} ledger rows` : null,
          ].filter(Boolean).join(' · ') || undefined}
        />
      )}

      <StatItem
        icon={<TimeIcon sx={{ fontSize: 18 }} />}
        value={activityStatus.text}
        label="Activity"
        highlight={activityStatus.isRecent}
        onClick={() => onNavigateToTab('activity')}
      />

      {isNew && (
        <StatItem
          icon={<NewIcon sx={{ fontSize: 18, color: 'var(--game-warning)' }} />}
          value="New"
          label="Ecosystem"
          highlight
        />
      )}
      </Box>
    </GameCard>
  )
}
