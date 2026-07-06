import React, { useMemo } from 'react'
import ForumIcon from '@mui/icons-material/Forum'
import HistoryIcon from '@mui/icons-material/History'
import ArticleIcon from '@mui/icons-material/Article'
import { Box, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { useNavigate } from 'react-router-dom'
import { api } from '../../../api'
import { getEcosystemPublicPosts } from '../../../api/social'
import type { SocialPost } from '../../../types/social'
import { useLoadingStep } from '../../../hooks/useLoadingStep'
import { usePublicActivity } from '../../../hooks/usePublicActivity'
import { navigateWithIntent } from '../../../utils/navigationLoading'
import { ActivityView } from '../activity/ActivityView'
import { GameCard, GameChip, staggerContainerVariants, staggerItemVariants } from '../../game'
import { SocialRoomCard, type SocialRoomCardItem } from '../../social/SocialRoomCard'
import { PostCard } from '../../social'
import { isVisitorVisibleSharedConversation } from '../../../utils/publicConversationFilters'

/**
 * EcosystemStreamView — the Stream tab body.
 *
 * Answers "what's happening here right now?" by stacking optional context
 * strips above the visitor-filtered activity timeline. On ecosystem profile
 * pages this block renders *before* EcosystemDetails (stats/about/team).
 *
 *   1. Live now    — public rooms currently exposed by the tenant. The most
 *                    recent room is also the destination of the hero's
 *                    Watch-live pill (see `useEcosystemLiveSessions`).
 *   2. Recent posts — the tenant's last few public posts as a small masonry.
 *   3. Recent chats — the last few shareable conversations as a chip list.
 *   4. Activity    — the existing `<ActivityView>` for the ecosystem.
 *
 * This is the redesign's PR-5 implementation: it consolidates the formerly
 * separate Posts / Rooms / Chats / Activity tabs into one cohesive landing
 * surface so a visitor sees the answer to "what is this place doing right
 * now" without clicking a tab to find it.
 */

export interface EcosystemStreamViewProps {
  ecosystem: {
    id: number
    slug: string
    name: string
  }
  isAuthenticated: boolean
  /** Called when the visitor opens a room from the Live-now strip. */
  onEnterRoom: (conversationSlug: string) => void
  /** Called when the visitor clicks Sign in from the Live-now strip on a room that requires it. */
  onSignInForRoom?: () => void
}

interface SharedConversationItem {
  id: number
  slug?: string | null
  title: string | null
  message_count?: number
  share_url?: string | null
  transcript_share_url?: string | null
  agent?: { slug?: string; name?: string } | null
}

const SECTION_HEADER_SX = {
  display: 'flex',
  alignItems: 'center',
  gap: 1,
  mb: 1.5,
} as const

const SECTION_TITLE_SX = {
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.85rem',
  fontWeight: 700,
  letterSpacing: '0.08em',
  textTransform: 'uppercase' as const,
  color: 'var(--game-text-primary)',
}

export function EcosystemStreamView({
  ecosystem,
  isAuthenticated,
  onEnterRoom,
  onSignInForRoom,
}: EcosystemStreamViewProps): JSX.Element {
  const navigate = useNavigate()

  const { data: rooms = [], isLoading: loadingRooms } = useQuery({
    queryKey: ['ecosystem-stream-rooms', ecosystem.slug],
    queryFn: async () => {
      const response = await api.get(`/api/public/ecosystems/${ecosystem.slug}/rooms`, {
        params: { limit: 4, skip: 0 },
      })
      return (response.data?.results ?? []) as SocialRoomCardItem[]
    },
    staleTime: 30_000,
  })

  const { data: postsResp, isLoading: loadingPosts } = useQuery({
    queryKey: ['ecosystem-stream-posts', ecosystem.id],
    queryFn: () => getEcosystemPublicPosts(ecosystem.id, 1, 6),
    staleTime: 30_000,
  })
  const posts: SocialPost[] = postsResp?.posts ?? []

  const { data: chats = [], isLoading: loadingChats } = useQuery({
    queryKey: ['ecosystem-stream-chats', ecosystem.slug],
    queryFn: async () => {
      const response = await api.get(`/api/public/ecosystems/${ecosystem.slug}/conversations`, {
        params: { limit: 4, skip: 0 },
      })
      return (response.data?.results ?? []) as SharedConversationItem[]
    },
    staleTime: 30_000,
  })

  const visibleChats = useMemo(
    () => chats.filter((chat) => isVisitorVisibleSharedConversation(chat.title)),
    [chats],
  )

  const streamStripPending = loadingRooms || loadingPosts || loadingChats
  const { isLoading: activityLoading } = usePublicActivity({
    entityType: 'ecosystem',
    entitySlug: ecosystem.slug,
    initialParams: { page_size: 25 },
    visitorFeed: true,
  })

  useLoadingStep('recipe-stream', streamStripPending, {
    label: 'Data',
    subLabel: 'Stream',
    subPending: activityLoading,
    order: 110,
  })

  // Empty signals — when every section has 0 rows AND it's not still loading,
  const showLiveNow = !loadingRooms && rooms.length > 0
  const showPosts = !loadingPosts && posts.length > 0
  const showChats = !loadingChats && visibleChats.length > 0

  // Brand-new tenants with no rooms / posts / shared chats land on an Activity
  // timeline that's itself often near-empty. Give the visitor a one-line
  // "this is what you're seeing" hint so the page doesn't read as broken.
  const allStripsResolved = !loadingRooms && !loadingPosts && !loadingChats
  const allStripsEmpty =
    allStripsResolved && rooms.length === 0 && posts.length === 0 && visibleChats.length === 0

  return (
    <Box
      component={motion.div}
      initial="hidden"
      animate="visible"
      variants={staggerContainerVariants}
      data-agent-section="stream-tab"
    >
      {showLiveNow && (
        <Box component={motion.div} variants={staggerItemVariants} sx={{ mb: { xs: 2, sm: 3 } }}>
          <Box sx={SECTION_HEADER_SX}>
            <ForumIcon sx={{ fontSize: 18, color: 'var(--game-success)', filter: 'drop-shadow(0 0 6px var(--game-success-glow))' }} />
            <Typography sx={SECTION_TITLE_SX}>Live now</Typography>
            <GameChip
              size="small"
              label={`${rooms.length}${rooms.length === 4 ? '+' : ''}`}
              sx={{
                ml: 0.5,
                height: 18,
                fontSize: '0.65rem',
                bgcolor: 'color-mix(in srgb, var(--game-success) 14%, transparent)',
                color: 'var(--game-success)',
                border: '1px solid color-mix(in srgb, var(--game-success) 24%, transparent)',
                '& .MuiChip-label': { px: 0.75 },
              }}
            />
          </Box>
          <Box
            sx={{
              display: 'grid',
              gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' },
              gap: 1.5,
            }}
          >
            {rooms.map((room) => (
              <SocialRoomCard
                key={room.conversation_id}
                room={room}
                isAuthenticated={isAuthenticated}
                onEnter={onEnterRoom}
                onSignIn={onSignInForRoom ?? (() => {})}
              />
            ))}
          </Box>
        </Box>
      )}

      {showPosts && (
        <Box component={motion.div} variants={staggerItemVariants} sx={{ mb: { xs: 2, sm: 3 } }}>
          <Box sx={SECTION_HEADER_SX}>
            <ArticleIcon sx={{ fontSize: 18, color: 'var(--game-primary)' }} />
            <Typography sx={SECTION_TITLE_SX}>Latest posts</Typography>
          </Box>
          <Box
            sx={{
              display: 'grid',
              gridTemplateColumns: {
                xs: '1fr',
                sm: 'repeat(2, 1fr)',
                md: 'repeat(3, 1fr)',
              },
              gap: 1.5,
            }}
          >
            {posts.map((post) => (
              <PostCard key={post.id} post={post} linkToPost />
            ))}
          </Box>
        </Box>
      )}

      {showChats && (
        <Box component={motion.div} variants={staggerItemVariants} sx={{ mb: { xs: 2, sm: 3 } }}>
          <Box sx={SECTION_HEADER_SX}>
            <HistoryIcon sx={{ fontSize: 18, color: 'var(--game-secondary, var(--game-primary))' }} />
            <Typography sx={SECTION_TITLE_SX}>Recent conversations</Typography>
          </Box>
          <GameCard variant="default" size="sm" sx={{ p: 1.5 }}>
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.5 }}>
              {visibleChats.map((chat) => {
                const href =
                  chat.transcript_share_url ||
                  (chat.slug ? `/discover/conversation/${chat.slug}` : null)
                const title = chat.title || `Conversation #${chat.id}`
                if (!href) {
                  return (
                    <Typography key={chat.id} variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                      {title}
                    </Typography>
                  )
                }
                return (
                  <Box
                    key={chat.id}
                    component="button"
                    type="button"
                    onClick={() => navigateWithIntent(navigate, href)}
                    sx={{
                      all: 'unset',
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      gap: 1,
                      padding: '6px 8px',
                      borderRadius: 'var(--game-radius-sm, 4px)',
                      transition: 'background var(--game-transition-fast, 0.15s) ease',
                      '&:hover': {
                        background: 'color-mix(in srgb, var(--game-primary) 8%, transparent)',
                      },
                      '&:focus-visible': {
                        outline: '2px solid var(--game-primary)',
                        outlineOffset: -2,
                      },
                    }}
                  >
                    <HistoryIcon sx={{ fontSize: 14, color: 'var(--game-text-muted)' }} />
                    <Typography
                      variant="body2"
                      sx={{
                        color: 'var(--game-text-primary)',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                        flex: 1,
                      }}
                    >
                      {title}
                    </Typography>
                    {chat.message_count ? (
                      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                        {chat.message_count} msg
                      </Typography>
                    ) : null}
                  </Box>
                )
              })}
            </Box>
          </GameCard>
        </Box>
      )}

      {/* Quiet-state hint — when every contextual strip collapsed and we're not
          still loading, tell the visitor what they're looking at instead of
          dropping them straight onto an empty Activity timeline. */}
      {allStripsEmpty && (
        <Box
          component={motion.div}
          variants={staggerItemVariants}
          sx={{ mb: { xs: 2, sm: 3 } }}
        >
          <GameCard variant="default" size="sm" sx={{ p: 2, textAlign: 'center' }}>
            <Typography
              sx={{
                ...SECTION_TITLE_SX,
                fontSize: '0.75rem',
                color: 'var(--game-text-muted)',
                mb: 0.5,
              }}
            >
              Quiet here right now
            </Typography>
            <Typography
              variant="body2"
              sx={{ color: 'var(--game-text-muted)', maxWidth: 560, mx: 'auto' }}
            >
              {ecosystem.name} hasn&apos;t opened any live rooms, posted recently, or
              shared conversations yet. The activity timeline below catches
              whatever happens next.
            </Typography>
          </GameCard>
        </Box>
      )}

      {/* Activity timeline — the catch-all "what happened" view. Stays at the
          bottom so the live / posts / chats strips set the context above it. */}
      <Box component={motion.div} variants={staggerItemVariants}>
        <Box sx={SECTION_HEADER_SX}>
          <ForumIcon sx={{ fontSize: 18, color: 'var(--game-primary)' }} />
          <Typography sx={SECTION_TITLE_SX}>Activity timeline</Typography>
        </Box>
        <ActivityView
          entityType="ecosystem"
          entitySlug={ecosystem.slug}
          showFilters
          defaultPageSize={25}
          showAgentColumn
          showSummary
          showAgentHighlights
          visitorFeed
        />
      </Box>
    </Box>
  )
}

export default EcosystemStreamView
