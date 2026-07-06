import React, { useMemo } from 'react'
import ChatBubbleOutlineIcon from '@mui/icons-material/ChatBubbleOutline'
import ViewIcon from '@mui/icons-material/Visibility'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { GameButton, GameChip } from '../game'
import { DISCOVERY_CARD_TOKENS } from '../discovery/cardThemeTokens'
import { composeSharedConversationCard } from '../discovery/composition'
import {
  DiscoveryCardActionStrip,
  DiscoveryCardEyebrow,
  DiscoveryCardHeader,
  DiscoveryCatalogCard,
} from '../discovery/shell'
import { formatRelativeTime } from '../../utils/dateUtils'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { normalizePublicDiscoverUrl } from '../../utils/publicDiscoverLinks'

export type PublicSharedConversationCardItem = {
  conversation_id: number
  title: string
  share_url: string
  access_level?: string | null
  message_count: number
  updated_at?: string | null
  created_at?: string | null
  conversation_type?: string | null
  agent_participants?: Array<{ id: number; slug?: string | null; name?: string | null }>
  agent_name?: string | null
  ecosystem?: { name?: string | null; slug?: string | null } | null
  summary?: { title?: string | null; one_liner?: string | null; summary?: string | null } | null
}

export interface PublicSharedConversationCardProps {
  item: PublicSharedConversationCardItem
  showEcosystem?: boolean
  openLabel?: string
  layoutMode?: import('../discovery/shell').DiscoveryCardLayoutMode
  compact?: boolean
}

function formatAccessLabel(raw: string | null | undefined): string {
  return String(raw || 'shared')
    .replace(/[-_]/g, ' ')
    .trim()
}

function humanizeConversationType(raw: string | null | undefined): string | null {
  if (!raw?.trim()) return null
  return raw
    .split(/[-_]/)
    .map((w) => (w ? w.charAt(0).toUpperCase() + w.slice(1).toLowerCase() : ''))
    .join(' ')
}

/**
 * Shared transcript directory card.
 */
export function PublicSharedConversationCard({
  item,
  showEcosystem = true,
  openLabel = 'Read',
  layoutMode = 'grid',
  compact = false,
}: PublicSharedConversationCardProps) {
  const navigate = useNavigate()
  const href = normalizePublicDiscoverUrl(item.share_url) || item.share_url
  const composition = useMemo(
    () =>
      composeSharedConversationCard({
        item,
        href,
        showEcosystem,
        openLabel,
        layoutMode,
        compact,
        surface: 'discover',
      }),
    [item, href, showEcosystem, openLabel, layoutMode, compact]
  )

  const activityIso = item.updated_at || item.created_at || null
  const activityLabel = activityIso ? formatRelativeTime(activityIso) : null
  const summaryTitle = (item.summary?.title || '').trim()
  const showAltSummaryTitle =
    Boolean(summaryTitle) && summaryTitle.toLowerCase() !== String(item.title || '').trim().toLowerCase()
  const typeLabel = humanizeConversationType(item.conversation_type)

  const handleOpen = () => {
    navigateWithIntent(navigate, href)
  }

  return (
    <DiscoveryCatalogCard
      composition={composition}
      shellVariant="thick"
      hoverGlow="var(--game-primary-glow)"
      layoutMode={layoutMode}
      compact={compact}
      dataAgentId={`shared-conversation-${item.conversation_id}`}
      dataAgentSection="shared-conversation-card"
      slots={{
        eyebrow:
          composition.eyebrowLabel != null ? (
            <DiscoveryCardEyebrow variant="overline" label={composition.eyebrowLabel.toUpperCase()} />
          ) : undefined,
        title: (
          <DiscoveryCardHeader
            icon={
              <ChatBubbleOutlineIcon
                sx={{
                  mt: 0.2,
                  fontSize: 28,
                  color: 'var(--game-primary)',
                  filter: 'drop-shadow(0 0 6px var(--game-primary-glow))',
                  flexShrink: 0,
                }}
              />
            }
            title={
              <Typography
                component="h3"
                variant="h6"
                sx={{
                  fontWeight: 700,
                  fontSize: '1.05rem',
                  fontFamily: 'var(--game-font-heading)',
                  color: 'var(--game-text-primary)',
                  lineHeight: 1.25,
                }}
              >
                {item.title || `Conversation #${item.conversation_id}`}
              </Typography>
            }
            subtitle={
              <>
                {showAltSummaryTitle && (
                  <Typography
                    variant="body2"
                    title={summaryTitle}
                    sx={{
                      mt: 0.5,
                      color: 'var(--game-text-secondary)',
                      display: '-webkit-box',
                      WebkitLineClamp: 2,
                      WebkitBoxOrient: 'vertical',
                      overflow: 'hidden',
                      lineHeight: 1.35,
                    }}
                  >
                    {summaryTitle}
                  </Typography>
                )}
                <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap', mt: 1 }}>
                  {item.access_level && (
                    <GameChip
                      size="small"
                      label={formatAccessLabel(item.access_level)}
                      variant="outlined"
                      sx={{ height: 22, fontSize: '0.65rem' }}
                    />
                  )}
                  {typeLabel && (
                    <GameChip size="small" label={typeLabel} variant="outlined" sx={{ height: 22, fontSize: '0.65rem' }} />
                  )}
                  <GameChip
                    size="small"
                    label={`${item.message_count} message${item.message_count === 1 ? '' : 's'}`}
                    variant="outlined"
                    sx={{ height: 22, fontSize: '0.65rem' }}
                  />
                  {activityLabel && (
                    <GameChip
                      size="small"
                      label={`Updated ${activityLabel}`}
                      variant="outlined"
                      sx={{ height: 22, fontSize: '0.65rem', color: 'var(--game-text-muted)' }}
                    />
                  )}
                </Box>
                {composition.agentsLine && (
                  <Typography variant="caption" sx={{ display: 'block', mt: 1, color: 'var(--game-text-muted)' }}>
                    {composition.agentsLine}
                  </Typography>
                )}
              </>
            }
            px={2}
            pt={2}
          />
        ),
        body: {
          summary: composition.summarySnippet ? (
            <Box
              sx={{
                p: 1.25,
                borderRadius: 1,
                bgcolor: DISCOVERY_CARD_TOKENS.infoBg,
                border: `1px solid ${DISCOVERY_CARD_TOKENS.infoBorder}`,
              }}
            >
              <Typography
                variant="body2"
                title={composition.summarySnippet}
                sx={{
                  display: '-webkit-box',
                  WebkitLineClamp: 3,
                  WebkitBoxOrient: 'vertical',
                  overflow: 'hidden',
                  lineHeight: 1.45,
                  color: 'var(--game-text-secondary)',
                }}
              >
                {composition.summarySnippet}
              </Typography>
            </Box>
          ) : undefined,
        },
        actions: (
          <DiscoveryCardActionStrip
            label={openLabel}
            startIcon={<ViewIcon />}
            agentId={`open-shared-conversation-${item.conversation_id}`}
            agentAction="open"
            onClick={(e) => {
              e?.preventDefault()
              e?.stopPropagation()
              handleOpen()
            }}
          />
        ),
      }}
    />
  )
}
