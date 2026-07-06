import React, { useMemo } from 'react'
import { Box, Container, Grid, Skeleton } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { EmptyState, PublicErrorState } from '../components/common'
import {
  DISCOVER_PAGE_CONTAINER_SX,
  DISCOVER_SECTION_SX,
  PublicSharedConversationCard,
  useDiscoverUrlState,
} from '../components/discover'
import { DiscoverResultsToolbar } from '../components/discover/DiscoverShared'
import {
  GameDiscoverHeader,
  GameSearchFilterPanel,
  motion,
  staggerContainerVariants,
  staggerItemVariants,
} from '../components/game'
import { navigateWithIntent } from '../utils/navigationLoading'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta } from '../utils/seo'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { useWebMCP } from '../webmcp'

type PublicConversationListItem = {
  conversation_id: number
  title: string
  conversation_type?: string | null
  message_count: number
  updated_at?: string | null
  created_at?: string | null
  share_token: string
  share_url: string
  access_level?: string | null
  agent_participants?: Array<{
    id: number
    slug?: string | null
    name?: string | null
  }>
  summary?: {
    found?: boolean
    summary_id?: number
    title?: string | null
    summary?: string | null
    one_liner?: string | null
    status?: string | null
    sentiment?: string | null
    category?: string | null
    tags?: any
    updated_at?: string | null
  } | null
  ecosystem?: {
    id?: number | null
    slug?: string | null
    name?: string | null
    logo_url?: string | null
    access_level?: string | null
  } | null
}

type PublicConversationListResponse = {
  total: number
  skip: number
  limit: number
  results: PublicConversationListItem[]
}

export default function PublicConversationsPage() {
  useWebMCP('discover-conversations')
  const navigate = useNavigate()
  const { search, setSearch } = useDiscoverUrlState()

  const conversationsMeta = useMemo(
    () => generateDiscoverHubMeta({ path: '/discover/conversations' }),
    [],
  )
  usePublicPageSeo(conversationsMeta)

  const { data, isLoading, error, refetch } = useQuery<PublicConversationListResponse>({
    queryKey: ['public-conversations', search],
    queryFn: async () => {
      const resp = await api.get('/api/public/conversations', {
        params: {
          q: search || undefined,
          skip: 0,
          limit: 100,
        },
      })
      return resp.data
    },
    retry: false,
    staleTime: 15_000,
  })
  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading)

  const results = data?.results || []

  const resultsCount = useMemo(() => {
    const total = typeof data?.total === 'number' ? data.total : results.length
    if (search.trim()) return `${total} conversation${total === 1 ? '' : 's'} matching "${search.trim()}"`
    return `${total} shareable conversation${total === 1 ? '' : 's'}`
  }, [data?.total, results.length, search])

  return (
    <Container maxWidth="xl" sx={DISCOVER_PAGE_CONTAINER_SX}>
      <Box
        component={motion.div}
        initial={{ opacity: 0, y: -10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        sx={{ mb: 2 }}
      >
        <GameDiscoverHeader
          title="Conversations"
          description="Shareable conversation links across the platform."
          agentId="discover-conversations"
        />
      </Box>

      <GameSearchFilterPanel
        searchPlaceholder="Search by title..."
        searchValue={search}
        onSearchChange={setSearch}
        searchAriaLabel="Search shared conversations by title"
        sx={DISCOVER_SECTION_SX.filters}
      />

      {!isLoading && !error && (
        <DiscoverResultsToolbar
          shown={results.length}
          total={data?.total ?? results.length}
          entityName="conversations"
          caption={resultsCount}
          onClearFilters={search.trim() ? () => setSearch('') : undefined}
        />
      )}

      {isLoading ? (
        <Box sx={{ py: 2 }}>
          <Skeleton variant="rounded" height={200} sx={{ mb: 2, bgcolor: 'var(--game-surface-medium)' }} />
          <Skeleton variant="rounded" height={200} sx={{ mb: 2, bgcolor: 'var(--game-surface-medium)' }} />
          <Skeleton variant="rounded" height={200} sx={{ bgcolor: 'var(--game-surface-medium)' }} />
        </Box>
      ) : error ? (
        <PublicErrorState
          title="Failed to load conversations"
          message={error instanceof Error ? error.message : 'An unexpected error occurred.'}
          actions={[
            {
              key: 'retry',
              label: 'Retry',
              onClick: () => void refetch(),
              variant: 'contained',
            },
            {
              key: 'discover',
              label: 'Browse ecosystems',
              onClick: () => navigateWithIntent(navigate, '/discover'),
              variant: 'outlined',
            },
          ]}
        />
      ) : results.length === 0 ? (
        <EmptyState
          title="No shareable conversations found"
          message="This directory only shows conversations that were explicitly shared. Try a different search, or browse ecosystems and agents."
          isFiltered={!!search.trim()}
          actions={[
            ...(search.trim() ? [{ label: 'Clear search', onClick: () => setSearch('') }] : []),
            { label: 'Browse ecosystems', onClick: () => navigateWithIntent(navigate, '/discover') },
            { label: 'Explore agents', onClick: () => navigateWithIntent(navigate, '/discover/agents') },
          ]}
        />
      ) : (
        <Grid
          container
          spacing={2}
          component={motion.div}
          variants={staggerContainerVariants}
          initial="hidden"
          animate="visible"
        >
          {results.map((c) => (
            <Grid
              item
              xs={12}
              md={6}
              lg={4}
              key={c.conversation_id}
              component={motion.div}
              variants={staggerItemVariants}
              sx={{ display: 'flex', '& > *': { flex: 1, minHeight: 0, width: '100%' } }}
            >
              <PublicSharedConversationCard
                showEcosystem
                item={{
                  conversation_id: c.conversation_id,
                  title: c.title,
                  share_url: c.share_url,
                  access_level: c.access_level,
                  message_count: c.message_count,
                  updated_at: c.updated_at,
                  created_at: c.created_at,
                  conversation_type: c.conversation_type,
                  agent_participants: c.agent_participants,
                  ecosystem: c.ecosystem,
                  summary: c.summary,
                }}
              />
            </Grid>
          ))}
        </Grid>
      )}
    </Container>
  )
}
