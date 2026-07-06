import React from 'react'
import { Box, Button, Typography } from '@mui/material'
import type { FollowCountBreakdown, FollowDisplayConfig } from '../../types/social'

interface FollowStatsProps {
  followerCount: number
  followingCount: number
  counts?: FollowCountBreakdown
  display?: FollowDisplayConfig
  onFollowersClick?: () => void
  onFollowingClick?: () => void
}

function formatCount(value: number, compact: boolean): string {
  if (!compact) return String(value)
  return new Intl.NumberFormat('en', {
    notation: 'compact',
    maximumFractionDigits: value >= 10_000 ? 0 : 1,
  }).format(value)
}

export default function FollowStats({
  followerCount,
  followingCount,
  counts,
  display,
  onFollowersClick,
  onFollowingClick,
}: FollowStatsProps) {
  const showCounts = display?.enabled !== false && display?.show_counts !== false
  if (!showCounts) return null

  const compact = display?.formatting?.compact_numbers !== false
  const showZeros = display?.formatting?.show_zero_counts === true
  const showBreakdown = display?.show_breakdowns === true
  const canOpenLists = display?.surfaces?.follow_lists !== false

  const stats = [
    {
      key: 'followers',
      value: followerCount,
      label: 'Followers',
      onClick: onFollowersClick,
      breakdown: counts ? counts.follower_remote_count : 0,
    },
    {
      key: 'following',
      value: followingCount,
      label: 'Following',
      onClick: onFollowingClick,
      breakdown: counts ? counts.following_remote_count : 0,
    },
  ].filter((item) => showZeros || item.value > 0)

  if (!stats.length) return null

  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
      {stats.map((item) => (
        <Button
          key={item.key}
          variant="text"
          size="small"
          onClick={canOpenLists ? item.onClick : undefined}
          sx={{
            minWidth: 0,
            px: 1,
            py: 0.5,
            borderRadius: 2,
            color: 'var(--game-text-secondary)',
            fontFamily: 'var(--game-font-body)',
            textTransform: 'none',
            justifyContent: 'flex-start',
            '&:hover': {
              bgcolor: 'rgba(var(--game-primary-rgb), 0.08)',
              color: 'var(--game-text-primary)',
            },
          }}
        >
          <Typography variant="body2" sx={{ fontWeight: 700, mr: 0.75 }}>
            {formatCount(item.value, compact)}
          </Typography>
          <Typography variant="body2" sx={{ color: 'inherit' }}>
            {item.label}
          </Typography>
          {showBreakdown && item.breakdown > 0 ? (
            <Typography variant="caption" sx={{ ml: 0.75, color: 'var(--game-text-muted)' }}>
              {formatCount(item.breakdown, compact)} remote
            </Typography>
          ) : null}
        </Button>
      ))}
    </Box>
  )
}
