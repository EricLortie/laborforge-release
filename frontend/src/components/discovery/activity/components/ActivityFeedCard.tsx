import React from 'react'
import ContentIcon from '@mui/icons-material/Article'
import SummaryIcon from '@mui/icons-material/AutoAwesome'
import StateIcon from '@mui/icons-material/CenterFocusWeak'
import DocumentIcon from '@mui/icons-material/Description'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import AvatarIcon from '@mui/icons-material/Face'
import SocialIcon from '@mui/icons-material/Forum'
import OpenIcon from '@mui/icons-material/OpenInNew'
import {
  Box,
  Collapse,
  IconButton,
  Typography
} from '@mui/material'
import { format, formatDistanceToNow } from 'date-fns'
import { AnimatePresence, motion } from 'framer-motion'
import { useNavigate } from 'react-router-dom'
import { getCategoryColor } from '../../../../types/activity'
import { navigateWithIntent } from '../../../../utils/navigationLoading'
import { normalizePublicDiscoverUrl } from '../../../../utils/publicDiscoverLinks'
import type { ActivityTableItem } from '../../../../types/activity'
import { SafeAvatar } from '../../../common/SafeAvatar'
import { GameCard, GameChip, GameTooltip } from '../../../game'
import { collapseVariants } from '../../../game/animations'
/**
 * ActivityFeedCard Component
 *
 * Expandable card for displaying a single activity item in feed view.
 */

// Event type icons mapping
const EVENT_ICONS: Record<string, React.ReactNode> = {
  social: <SocialIcon sx={{ fontSize: 18 }} />,
  content: <ContentIcon sx={{ fontSize: 18 }} />,
  document: <DocumentIcon sx={{ fontSize: 18 }} />,
  summary: <SummaryIcon sx={{ fontSize: 18 }} />,
  avatar: <AvatarIcon sx={{ fontSize: 18 }} />,
  state: <StateIcon sx={{ fontSize: 18 }} />,
}

export interface ActivityFeedCardProps {
  item: ActivityTableItem
  isExpanded: boolean
  onToggleExpand: () => void
  index: number
}

export function ActivityFeedCard({
  item,
  isExpanded,
  onToggleExpand,
  index,
}: ActivityFeedCardProps) {
  const navigate = useNavigate()
  const categoryColor = getCategoryColor(item.category)
  const publicTargetUrl = normalizePublicDiscoverUrl(item.resource_url)
  const hasExpandableContent = !!(
    item.description &&
    item.description.length > 100
  ) || !!item.metadata

  const handleViewDetails = (e: React.MouseEvent) => {
    e.stopPropagation()
    if (publicTargetUrl) {
      navigateWithIntent(navigate, publicTargetUrl)
    }
  }

  // Truncate description for preview
  const previewDescription = item.description
    ? item.description.length > 120
      ? `${item.description.slice(0, 120)}...`
      : item.description
    : null

  return (
    <GameCard
      component={motion.div}
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.03, duration: 0.2 }}
      variant="default"
      size="sm"
      glowIntensity="none"
      disableAnimations
      interactive={hasExpandableContent}
      sx={{
        mb: 1.5,
        cursor: hasExpandableContent ? 'pointer' : 'default',
        transition: 'border-color 0.2s ease',
        '&:hover': {
          borderColor: 'var(--game-border-medium)',
        },
      }}
      onClick={hasExpandableContent ? onToggleExpand : undefined}
      data-activity-id={item.id}
    >
      {/* Header: Agent + Timestamp */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          mb: 1.5,
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
          {item.agent_name && (
            <>
              <SafeAvatar
                src={item.agent_avatar_url}
                alt={item.agent_name}
                sx={{
                  width: 32,
                  height: 32,
                  fontSize: '0.75rem',
                  border: '1px solid var(--game-border-subtle)',
                }}
              >
                {item.agent_name[0]}
              </SafeAvatar>
              <Typography
                variant="body2"
                sx={{
                  fontWeight: 600,
                  color: 'var(--game-text-primary)',
                  fontFamily: 'var(--game-font-heading)',
                }}
              >
                {item.agent_name}
              </Typography>
            </>
          )}
        </Box>
        <GameTooltip title={format(new Date(item.timestamp), 'PPpp')}>
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted)', fontSize: '0.75rem' }}
          >
            {formatDistanceToNow(new Date(item.timestamp), { addSuffix: true })}
          </Typography>
        </GameTooltip>
      </Box>

      {/* Divider */}
      <Box
        sx={{
          height: '1px',
          bgcolor: 'var(--game-border-subtle)',
          mb: 1.5,
          mx: -2,
        }}
      />

      {/* Event Type & Label */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
        <Box
          sx={{
            width: 28,
            height: 28,
            borderRadius: '50%',
            bgcolor: `${categoryColor}20`,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: categoryColor,
            flexShrink: 0,
          }}
        >
          {EVENT_ICONS[item.category] || <ContentIcon sx={{ fontSize: 16 }} />}
        </Box>
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-primary)',
            fontWeight: 500,
          }}
        >
          {item.event_label}
        </Typography>
      </Box>

      {/* Description Preview */}
      {previewDescription && !isExpanded && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-secondary)',
            lineHeight: 1.5,
            mb: 1.5,
          }}
        >
          {previewDescription}
        </Typography>
      )}

      {/* Expanded Content */}
      <AnimatePresence>
        {isExpanded && (
          <motion.div
            variants={collapseVariants}
            initial="collapsed"
            animate="expanded"
            exit="collapsed"
            style={{ overflow: 'hidden' }}
          >
            {/* Full Description */}
            {item.description && (
              <Typography
                variant="body2"
                sx={{
                  color: 'var(--game-text-secondary)',
                  lineHeight: 1.6,
                  mb: 2,
                }}
              >
                {item.description}
              </Typography>
            )}

            {/* Metadata */}
            {item.metadata && Object.keys(item.metadata).length > 0 && (
              <Box
                sx={{
                  bgcolor: 'var(--game-surface-dark)',
                  borderRadius: 1,
                  p: 1.5,
                  mb: 1.5,
                }}
              >
                <Typography
                  variant="caption"
                  sx={{
                    color: 'var(--game-text-muted)',
                    fontWeight: 600,
                    textTransform: 'uppercase',
                    letterSpacing: '0.1em',
                    display: 'block',
                    mb: 1,
                  }}
                >
                  Details
                </Typography>
                {Object.entries(item.metadata).map(([key, value]) => (
                  <Box
                    key={key}
                    sx={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'flex-start',
                      py: 0.5,
                    }}
                  >
                    <Typography
                      variant="caption"
                      sx={{ color: 'var(--game-text-muted)' }}
                    >
                      {key.replace(/_/g, ' ')}
                    </Typography>
                    <Typography
                      variant="caption"
                      sx={{
                        color: 'var(--game-text-secondary)',
                        fontWeight: 500,
                        maxWidth: '60%',
                        textAlign: 'right',
                        wordBreak: 'break-word',
                      }}
                    >
                      {typeof value === 'object'
                        ? JSON.stringify(value)
                        : String(value)}
                    </Typography>
                  </Box>
                ))}
              </Box>
            )}
          </motion.div>
        )}
      </AnimatePresence>

      {/* Footer: Category + Actions */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          mt: 1,
        }}
      >
        <GameChip
          label={item.category.charAt(0).toUpperCase() + item.category.slice(1)}
          size="small"
          sx={{
            bgcolor: 'transparent',
            color: categoryColor,
            border: `1px solid ${categoryColor}`,
            fontWeight: 600,
            fontSize: '0.65rem',
            height: 22,
          }}
        />

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
          {publicTargetUrl && (
            <GameTooltip title="View Details">
              <IconButton
                size="small"
                onClick={handleViewDetails}
                sx={{
                  color: 'var(--game-text-muted)',
                  '&:hover': { color: 'var(--game-primary)' },
                }}
              >
                <OpenIcon sx={{ fontSize: 16 }} />
              </IconButton>
            </GameTooltip>
          )}
          {hasExpandableContent && (
            <IconButton
              size="small"
              onClick={(e) => {
                e.stopPropagation()
                onToggleExpand()
              }}
              sx={{
                color: 'var(--game-text-muted)',
                '&:hover': { color: 'var(--game-primary)' },
              }}
            >
              {isExpanded ? (
                <CollapseIcon sx={{ fontSize: 18 }} />
              ) : (
                <ExpandIcon sx={{ fontSize: 18 }} />
              )}
            </IconButton>
          )}
        </Box>
      </Box>
    </GameCard>
  )
}

export default ActivityFeedCard
