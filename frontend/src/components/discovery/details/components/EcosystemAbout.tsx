import React from 'react'
import ArrowIcon from '@mui/icons-material/ArrowForward'
import ChatIcon from '@mui/icons-material/Chat'
import CheckIcon from '@mui/icons-material/CheckCircle'
import PersonIcon from '@mui/icons-material/Person'
import { Box, Skeleton, Typography } from '@mui/material'
import { SafeAvatar } from '../../../common/SafeAvatar'
import { GameButton, GameCard, GameChip } from '../../../game'
import type { EcosystemSummaryData } from '../EcosystemDetails'
import { ecosystemDetailSectionTitleSx } from '../detailSectionStyles'
import {
  isReservedEcosystemSummary,
  stripReservedSummarizationText,
} from '../../../../utils/ecosystemHeroBlurb'

interface EcosystemAboutProps {
  ecosystemName: string
  ecosystemSummary?: EcosystemSummaryData
  loading?: boolean
  primaryAgent?: {
    id: number
    name: string
    slug: string
    avatar_url?: string
    public_description?: string | null
    chat_enabled?: boolean
    chat_policy?: string
  }
  onChatWithAgent: (agentSlug: string) => void
  onNavigateToAgents: () => void
}

/**
 * About section with AI-generated summary and "Best For" recommendations.
 * Includes quick access to primary agent without duplicating the full card.
 */
export function EcosystemAbout({
  ecosystemName,
  ecosystemSummary,
  loading = false,
  primaryAgent,
  onChatWithAgent,
  onNavigateToAgents,
}: EcosystemAboutProps) {
  const summaryText = stripReservedSummarizationText(ecosystemSummary?.summary)
  const hasSummary =
    Boolean(ecosystemSummary?.has_summary) &&
    Boolean(summaryText) &&
    !isReservedEcosystemSummary(ecosystemSummary)
  const hasBestFor = ecosystemSummary?.best_for && ecosystemSummary.best_for.length > 0
  const hasKeyPoints = ecosystemSummary?.key_points && ecosystemSummary.key_points.length > 0

  // Don't show title if it's just the ecosystem name (redundant with header)
  const showTitle =
    ecosystemSummary?.title && ecosystemSummary.title.toLowerCase() !== ecosystemName.toLowerCase()

  return (
    <GameCard variant="default" size="md" sx={{ p: { xs: 1.5, sm: 2.5 }, height: '100%' }}>
      <Typography component="h2" sx={ecosystemDetailSectionTitleSx}>
        About
      </Typography>

      {loading ? (
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
          <Skeleton variant="text" width="80%" height={24} sx={{ bgcolor: 'var(--game-surface-light)' }} />
          <Skeleton variant="text" width="100%" height={20} sx={{ bgcolor: 'var(--game-surface-light)' }} />
          <Skeleton variant="text" width="90%" height={20} sx={{ bgcolor: 'var(--game-surface-light)' }} />
          <Box sx={{ display: 'flex', gap: 1, mt: 1 }}>
            <Skeleton variant="rounded" width={100} height={28} sx={{ bgcolor: 'var(--game-surface-light)' }} />
            <Skeleton variant="rounded" width={100} height={28} sx={{ bgcolor: 'var(--game-surface-light)' }} />
          </Box>
        </Box>
      ) : hasSummary ? (
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          {/* Title (only if different from ecosystem name) */}
          {showTitle && (
            <Typography
              variant="subtitle1"
              sx={{
                color: 'var(--game-text-primary)',
                fontWeight: 700,
                fontFamily: 'var(--game-font-heading)',
              }}
            >
              {ecosystemSummary.title}
            </Typography>
          )}

          {/* Summary text */}
          <Typography
            variant="body2"
            sx={{
              color: 'var(--game-text-secondary)',
              fontFamily: 'var(--game-font-body)',
              lineHeight: 1.7,
            }}
          >
            {summaryText}
          </Typography>

          {/* Key points as a compact list */}
          {hasKeyPoints && (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.75 }}>
              {ecosystemSummary.key_points!.slice(0, 3).map((point, idx) => (
                <Box key={idx} sx={{ display: 'flex', alignItems: 'flex-start', gap: 1 }}>
                  <CheckIcon
                    sx={{
                      fontSize: 16,
                      color: 'var(--game-success)',
                      mt: 0.25,
                      flexShrink: 0,
                    }}
                  />
                  <Typography
                    variant="body2"
                    sx={{
                      color: 'var(--game-text-secondary)',
                      fontFamily: 'var(--game-font-body)',
                      fontSize: '0.85rem',
                    }}
                  >
                    {point}
                  </Typography>
                </Box>
              ))}
            </Box>
          )}

          {/* Best For section - the unique value this provides */}
          {hasBestFor && (
            <Box
              sx={{
                mt: 1,
                p: 1.5,
                borderRadius: 1,
                bgcolor: 'color-mix(in srgb, var(--game-primary) %, transparent)',
                border: '1px solid var(--game-border-subtle)',
              }}
            >
              <Typography
                variant="caption"
                sx={{
                  color: 'var(--game-text-muted)',
                  fontWeight: 700,
                  textTransform: 'uppercase',
                  letterSpacing: '0.1em',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 0.5,
                  mb: 1,
                }}
              >
                <PersonIcon sx={{ fontSize: 14 }} />
                Best For
              </Typography>
              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.75 }}>
                {ecosystemSummary.best_for!.slice(0, 5).map((item, idx) => (
                  <GameChip
                    key={idx}
                    label={item}
                    size="small"
                    sx={{
                      bgcolor: 'color-mix(in srgb, var(--game-primary) %, transparent)',
                      color: 'var(--game-text-primary)',
                      fontWeight: 600,
                      fontSize: '0.75rem',
                      height: 26,
                      '& .MuiChip-label': { px: 1.5 },
                    }}
                  />
                ))}
              </Box>
            </Box>
          )}

          {/* Primary agent quick access - compact inline */}
          {primaryAgent && (
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                gap: 1.5,
                pt: 1.5,
                borderTop: '1px solid var(--game-border-subtle)',
              }}
            >
              <SafeAvatar
                src={primaryAgent.avatar_url}
                alt={primaryAgent.name}
                variant_size="small"
                sx={{
                  width: 36,
                  height: 36,
                  border: '2px solid var(--game-primary-dim)',
                }}
              />
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography
                  variant="caption"
                  sx={{
                    color: 'var(--game-text-muted)',
                    fontWeight: 600,
                    textTransform: 'uppercase',
                    letterSpacing: '0.05em',
                    display: 'block',
                    fontSize: '0.6rem',
                  }}
                >
                  Primary Agent
                </Typography>
                <Typography
                  variant="body2"
                  sx={{
                    color: 'var(--game-text-primary)',
                    fontWeight: 600,
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {primaryAgent.name}
                </Typography>
              </Box>
              <Box sx={{ display: 'flex', gap: 0.5 }}>
                {primaryAgent.chat_enabled !== false && (
                  <GameButton
                    variant="primary"
                    size="sm"
                    startIcon={<ChatIcon sx={{ fontSize: 16 }} />}
                    onClick={() => onChatWithAgent(primaryAgent.slug)}
                    agentId={`quick-chat-${primaryAgent.slug}`}
                  >
                    Chat
                  </GameButton>
                )}
                <GameButton
                  variant="ghost"
                  size="sm"
                  onClick={onNavigateToAgents}
                  agentId="view-agents-link"
                >
                  All
                </GameButton>
              </Box>
            </Box>
          )}
        </Box>
      ) : (
        // Fallback when no summary - just show primary agent access
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <Typography
            variant="body2"
            sx={{
              color: 'var(--game-text-muted)',
              fontFamily: 'var(--game-font-body)',
              fontStyle: 'italic',
            }}
          >
            {ecosystemSummary?.generation_pending
              ? 'Summary being generated...'
              : 'Explore this ecosystem to discover what it offers.'}
          </Typography>

          {primaryAgent && (
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                gap: 1.5,
                p: 1.5,
                borderRadius: 1,
                bgcolor: 'var(--game-surface-light)',
              }}
            >
              <SafeAvatar
                src={primaryAgent.avatar_url}
                alt={primaryAgent.name}
                variant_size="small"
                sx={{
                  width: 48,
                  height: 48,
                  border: '2px solid var(--game-primary-dim)',
                }}
              />
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography
                  variant="body2"
                  sx={{
                    color: 'var(--game-text-primary)',
                    fontWeight: 700,
                    fontFamily: 'var(--game-font-heading)',
                  }}
                >
                  {primaryAgent.name}
                </Typography>
                <Typography
                  variant="caption"
                  sx={{
                    color: 'var(--game-text-muted)',
                    display: '-webkit-box',
                    WebkitLineClamp: 1,
                    WebkitBoxOrient: 'vertical',
                    overflow: 'hidden',
                  }}
                >
                  {primaryAgent.public_description || 'Primary agent for this ecosystem'}
                </Typography>
              </Box>
              <Box sx={{ display: 'flex', gap: 1 }}>
                {primaryAgent.chat_enabled !== false && (
                  <GameButton
                    variant="primary"
                    size="sm"
                    startIcon={<ChatIcon />}
                    onClick={() => onChatWithAgent(primaryAgent.slug)}
                    agentId={`chat-primary-${primaryAgent.slug}`}
                  >
                    Chat
                  </GameButton>
                )}
              </Box>
            </Box>
          )}

          <GameButton
            variant="secondary"
            size="sm"
            onClick={onNavigateToAgents}
            agentId="browse-agents"
          >
            Browse all agents
          </GameButton>
        </Box>
      )}
    </GameCard>
  )
}
