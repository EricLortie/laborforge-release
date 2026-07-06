import React from 'react'
import { Box, Typography } from '@mui/material'
import { CardStatsBar, type StatItem } from '../shared'

export interface DiscoveryCardHeaderProps {
  icon?: React.ReactNode
  title: React.ReactNode
  badges?: React.ReactNode
  subtitle?: React.ReactNode
  inlineStats?: StatItem[]
  compact?: boolean
  px?: number
  pt?: number
}

/**
 * Icon/avatar + title + badges row used across catalogue cards.
 */
export function DiscoveryCardHeader({
  icon,
  title,
  badges,
  subtitle,
  inlineStats,
  compact = false,
  px = 2,
  pt = 1,
}: DiscoveryCardHeaderProps) {
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'flex-start',
        gap: compact ? 1 : 1.5,
        px,
        pt,
        pb: 0,
      }}
    >
      {icon}
      <Box sx={{ minWidth: 0, flex: 1 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, flexWrap: 'wrap', mb: subtitle || inlineStats ? 0.35 : 0 }}>
          {typeof title === 'string' ? (
            <Typography
              component="h3"
              variant="h6"
              title={title}
              sx={{
                fontWeight: 700,
                fontSize: { xs: '1.05rem', sm: '1.12rem' },
                lineHeight: 1.2,
                fontFamily: 'var(--game-font-heading)',
                color: 'var(--game-text-primary)',
                display: '-webkit-box',
                WebkitLineClamp: 2,
                WebkitBoxOrient: 'vertical',
                overflow: 'hidden',
                wordBreak: 'break-word',
              }}
            >
              {title}
            </Typography>
          ) : (
            title
          )}
          {badges}
        </Box>
        {subtitle ? <Box sx={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 1 }}>{subtitle}</Box> : null}
        {inlineStats && inlineStats.length > 0 && (
          <Box sx={{ mt: 0.5 }}>
            <CardStatsBar items={inlineStats} variant="compact" gap={1.5} iconSize={14} />
          </Box>
        )}
      </Box>
    </Box>
  )
}
