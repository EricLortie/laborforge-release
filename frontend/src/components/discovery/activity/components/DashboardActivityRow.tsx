import React from 'react'
import OpenIcon from '@mui/icons-material/OpenInNew'
import { Box, IconButton, Typography } from '@mui/material'
import { formatDistanceToNow } from 'date-fns'
import { useNavigate } from 'react-router-dom'
import type { ActivityTableItem } from '../../../../types/activity'
import { getCategoryColor } from '../../../../types/activity'
import { navigateWithIntent } from '../../../../utils/navigationLoading'
import { normalizePublicDiscoverUrl } from '../../../../utils/publicDiscoverLinks'
import { SafeAvatar } from '../../../common/SafeAvatar'
import { GameTooltip } from '../../../game'
import {
  formatActivityDetail,
  formatActivityHeadline,
  reactionEmoji,
} from '../formatActivitySummary'

export interface DashboardActivityRowProps {
  item: ActivityTableItem
}

/**
 * Compact activity row for the platform dashboard — dense, scannable, and
 * driven by event type + metadata rather than generic card chrome.
 */
export function DashboardActivityRow({ item }: DashboardActivityRowProps) {
  const navigate = useNavigate()
  const categoryColor = getCategoryColor(item.category)
  const headline = formatActivityHeadline(item)
  const detail = formatActivityDetail(item)
  const publicTargetUrl = normalizePublicDiscoverUrl(item.resource_url)
  const emoji =
    item.event_type === 'social_reaction'
      ? reactionEmoji(item.metadata?.reaction_type as string | undefined)
      : null

  const openTarget = (e: React.MouseEvent) => {
    e.stopPropagation()
    if (publicTargetUrl) navigateWithIntent(navigate, publicTargetUrl)
  }

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'flex-start',
        gap: 1.25,
        py: 1,
        px: 0.5,
        borderBottom: '1px solid var(--game-border-subtle)',
        '&:last-child': { borderBottom: 'none' },
        cursor: publicTargetUrl ? 'pointer' : 'default',
        borderRadius: 1,
        transition: 'background-color 0.15s ease',
        '&:hover': publicTargetUrl
          ? { bgcolor: 'var(--game-surface-medium)' }
          : undefined,
      }}
      onClick={publicTargetUrl ? () => navigateWithIntent(navigate, publicTargetUrl) : undefined}
      data-activity-id={item.id}
    >
      {item.agent_name ? (
        <SafeAvatar
          src={item.agent_avatar_url}
          alt={item.agent_name}
          sx={{
            width: 28,
            height: 28,
            fontSize: '0.7rem',
            border: '1px solid var(--game-border-subtle)',
            mt: 0.25,
            flexShrink: 0,
          }}
        >
          {item.agent_name[0]}
        </SafeAvatar>
      ) : (
        <Box sx={{ width: 28, flexShrink: 0 }} />
      )}

      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 0.75, flexWrap: 'wrap' }}>
          {item.agent_name && (
            <Typography
              component="span"
              sx={{
                fontWeight: 600,
                fontSize: '0.82rem',
                color: 'var(--game-text-primary)',
              }}
            >
              {item.agent_name}
            </Typography>
          )}
          {emoji && (
            <Typography component="span" sx={{ fontSize: '0.9rem', lineHeight: 1 }}>
              {emoji}
            </Typography>
          )}
          <Typography
            component="span"
            sx={{ fontSize: '0.82rem', color: 'var(--game-text-secondary)', flex: 1, minWidth: 0 }}
          >
            {headline}
          </Typography>
          <Typography
            component="span"
            sx={{
              fontSize: '0.72rem',
              color: 'var(--game-text-muted)',
              flexShrink: 0,
              ml: 'auto',
            }}
          >
            {formatDistanceToNow(new Date(item.timestamp), { addSuffix: true })}
          </Typography>
        </Box>

        {detail && (
          <Typography
            sx={{
              mt: 0.35,
              fontSize: '0.78rem',
              color: 'var(--game-text-muted)',
              lineHeight: 1.35,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {detail}
          </Typography>
        )}

        <Typography
          component="span"
          sx={{
            display: 'inline-block',
            mt: 0.5,
            fontSize: '0.65rem',
            fontWeight: 600,
            letterSpacing: '0.04em',
            textTransform: 'uppercase',
            color: categoryColor,
          }}
        >
          {item.category}
        </Typography>
      </Box>

      {publicTargetUrl && (
        <GameTooltip title="View">
          <IconButton
            size="small"
            onClick={openTarget}
            sx={{
              mt: 0.25,
              color: 'var(--game-text-muted)',
              '&:hover': { color: 'var(--game-primary)' },
            }}
          >
            <OpenIcon sx={{ fontSize: 15 }} />
          </IconButton>
        </GameTooltip>
      )}
    </Box>
  )
}

export default DashboardActivityRow
