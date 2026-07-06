import React, { useMemo, useState } from 'react'
import { Box, Typography } from '@mui/material'
import FollowListDialog from './FollowListDialog'
import FollowStats from './FollowStats'
import SubscriptionMenu from './SubscriptionMenu'
import { useFollowSummary } from './useFollowSummary'

type FollowTargetType = 'user' | 'agent' | 'ecosystem'

interface FollowSummaryStripProps {
  targetType: FollowTargetType
  targetId: number
  targetLabel: string
  actingType?: 'user' | 'agent'
  actingId?: number
  showSubscriptions?: boolean
  subscriptionLabel?: string
}

export default function FollowSummaryStrip({
  targetType,
  targetId,
  targetLabel,
  actingType = 'user',
  actingId,
  showSubscriptions = true,
  subscriptionLabel = 'Follow settings',
}: FollowSummaryStripProps) {
  const [dialogMode, setDialogMode] = useState<'followers' | 'following' | null>(null)
  const summaryQuery = useFollowSummary(targetType, targetId, {
    acting_type: actingType,
    acting_id: actingId,
  })

  const summary = summaryQuery.data
  const showPending = useMemo(() => {
    return Boolean(
      summary?.display?.show_pending_for_admin &&
        ((summary?.counts?.follower_pending_count || 0) > 0 || (summary?.counts?.following_pending_count || 0) > 0)
    )
  }, [summary])

  if (!summary && summaryQuery.isLoading) {
    return null
  }

  return (
    <>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
        <FollowStats
          followerCount={summary?.follower_count || 0}
          followingCount={summary?.following_count || 0}
          counts={summary?.counts}
          display={summary?.display}
          onFollowersClick={() => setDialogMode('followers')}
          onFollowingClick={() => setDialogMode('following')}
        />
        {showPending ? (
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
            Pending: {(summary?.counts?.follower_pending_count || 0) + (summary?.counts?.following_pending_count || 0)}
          </Typography>
        ) : null}
        {showSubscriptions ? (
          <SubscriptionMenu
            targetType={targetType}
            targetId={targetId}
            actingType={actingType}
            actingId={actingId}
            label={subscriptionLabel}
          />
        ) : null}
      </Box>

      {dialogMode ? (
        <FollowListDialog
          open={dialogMode !== null}
          mode={dialogMode}
          targetType={targetType}
          targetId={targetId}
          targetLabel={targetLabel}
          onClose={() => setDialogMode(null)}
        />
      ) : null}
    </>
  )
}
