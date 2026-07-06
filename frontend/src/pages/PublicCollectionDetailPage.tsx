import React, { useMemo } from 'react'
import AutoStories from '@mui/icons-material/AutoStories'
import CollectionsBookmark from '@mui/icons-material/CollectionsBookmark'
import LibraryBooks from '@mui/icons-material/LibraryBooks'
import MenuBook from '@mui/icons-material/MenuBook'
import {
  Box,
  Container,
  Divider,
  Grid,
  Link as MuiLink,
  Skeleton,
  Stack,
  Typography
} from '@mui/material'
import { Link as RouterLink, useParams } from 'react-router-dom'

import { PublicErrorState } from '../components/common/PublicErrorState'
import { PublicEmptyState } from '../components/common/PublicEmptyState'
import { ContentByline } from '../components/content/ContentByline'
import { FeaturedBadge } from '../components/content/FeaturedBadge'
import StartReadingIcon from '@mui/icons-material/MenuBookOutlined'
import { useNavigate } from 'react-router-dom'
import { GameButton, GameCard, GameChip } from '../components/game'
import { useDiscoverEcosystemCollectionDetail } from '../hooks/useDiscoverCollections'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import type { DiscoverCollectionDetail, DiscoverCollectionItem } from '../api/discover'
import { navigateWithIntent } from '../utils/navigationLoading'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateCollectionMeta } from '../utils/seo'

/**
 * PublicCollectionDetailPage — a single collection with its ordered items.
 * Route: /discover/:ecosystemSlug/collections/:collectionSlug
 */

const TYPE_META: Record<
  DiscoverCollectionDetail['collection_type'],
  { label: string; icon: React.ReactElement; color: 'primary' | 'secondary' | 'info' | 'success' }
> = {
  issue: { label: 'Issue', icon: <MenuBook fontSize="small" />, color: 'primary' },
  series: { label: 'Series', icon: <LibraryBooks fontSize="small" />, color: 'secondary' },
  anthology: { label: 'Anthology', icon: <AutoStories fontSize="small" />, color: 'info' },
  curated: { label: 'Curated', icon: <CollectionsBookmark fontSize="small" />, color: 'success' },
}

function formatDate(iso?: string | null): string | null {
  if (!iso) return null
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })
}

function CollectionItemRow({
  ecosystemSlug,
  item,
}: {
  ecosystemSlug: string
  item: DiscoverCollectionItem
}) {
  const title =
    item.summary?.title?.trim() || item.filename.replace(/\.[^/.]+$/, '').replace(/[-_]/g, ' ')
  const dek = item.summary?.one_liner?.trim() || ''
  const href = item.slug
    ? `/discover/ecosystem/${ecosystemSlug}/content/${item.category || '_'}/${item.slug}`
    : `/discover/content`
  return (
    <GameCard
      variant="ghost"
      interactive
      glowIntensity="subtle"
      sx={{
        py: 2,
        px: { xs: 1.5, sm: 2 },
        borderColor: 'var(--game-border-subtle)',
      }}
    >
      <Stack direction="row" spacing={2} alignItems="flex-start">
        {typeof item.collection_position === 'number' && (
          <Typography
            variant="overline"
            sx={{
              minWidth: 28,
              fontWeight: 800,
              pt: 0.5,
              color: 'var(--game-primary)',
              fontFamily: 'var(--game-font-heading)',
            }}
          >
            {item.collection_position}
          </Typography>
        )}
        <Box sx={{ flex: 1 }}>
          <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 0.5 }}>
            {item.is_featured && <FeaturedBadge size="small" showLabel={false} />}
            <MuiLink
              component={RouterLink}
              to={href}
              underline="hover"
              sx={{
                color: 'var(--game-text-primary)',
                fontWeight: 800,
                fontSize: '1.08rem',
              }}
            >
              {title}
            </MuiLink>
          </Stack>
          {dek && (
            <Typography variant="body2" sx={{ mb: 0.75, color: 'var(--game-text-secondary)' }}>
              {dek}
            </Typography>
          )}
          <ContentByline
            byline={item.byline}
            authorAgent={
              item.author_agent
                ? { ...item.author_agent, ecosystem_slug: ecosystemSlug }
                : null
            }
            publicationDate={item.publication_date}
            uploadedAt={item.uploaded_at}
            size="small"
          />
        </Box>
      </Stack>
    </GameCard>
  )
}

export default function PublicCollectionDetailPage() {
  const navigate = useNavigate()
  const { ecosystemSlug, collectionSlug } = useParams<{
    ecosystemSlug: string
    collectionSlug: string
  }>()

  const { data, isLoading, error, refetch } = useDiscoverEcosystemCollectionDetail(
    ecosystemSlug,
    collectionSlug,
    { limit: 100 },
    Boolean(ecosystemSlug && collectionSlug),
  )

  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading)

  const pageMeta = useMemo(() => {
    if (!data || !ecosystemSlug) return null
    return generateCollectionMeta(
      {
        slug: data.slug,
        title: data.title,
        subtitle: data.subtitle,
        description: data.description,
        hero_image_url: data.hero_image_url,
      },
      ecosystemSlug,
    )
  }, [data, ecosystemSlug])
  usePublicPageSeo(pageMeta)

  const items = useMemo(() => data?.items?.results || [], [data?.items?.results])

  // First item in the reading path — drives the hero "Start reading" CTA.
  // The collection is the closest analog to the agent page's "Chat with me"
  // primary action: a single click that drops the visitor into the curated
  // experience instead of forcing them to scan the items list and pick.
  // We honour collection_position when present so series/issue ordering wins,
  // and fall back to API order (which is already sorted server-side).
  const firstReadingItem = useMemo<DiscoverCollectionItem | null>(() => {
    if (!items.length) return null
    const ordered = [...items].sort((a, b) => {
      const ap =
        typeof a.collection_position === 'number' ? a.collection_position : Number.POSITIVE_INFINITY
      const bp =
        typeof b.collection_position === 'number' ? b.collection_position : Number.POSITIVE_INFINITY
      return ap - bp
    })
    return ordered[0] ?? null
  }, [items])

  const firstReadingHref = useMemo(() => {
    if (!firstReadingItem || !ecosystemSlug) return null
    const slug = firstReadingItem.slug
    if (!slug) return null
    const category = firstReadingItem.category || '_'
    return `/discover/ecosystem/${ecosystemSlug}/content/${category}/${slug}`
  }, [firstReadingItem, ecosystemSlug])

  const handleStartReading = () => {
    if (!firstReadingHref) return
    navigateWithIntent(navigate, firstReadingHref)
  }

  if (!ecosystemSlug || !collectionSlug) {
    return (
      <Container maxWidth="md" sx={{ py: 6 }}>
        <PublicErrorState title="Missing parameters" message="Ecosystem or collection slug missing from URL." />
      </Container>
    )
  }

  return (
    <Container maxWidth="md" sx={{ py: { xs: 3, md: 5 } }}>
      <GameCard
        variant="ghost"
        size="sm"
        disableAnimations
        sx={{
          display: 'inline-flex',
          mb: 2,
          py: 1,
          px: 1.5,
        }}
      >
        <MuiLink
          component={RouterLink}
          to={`/discover/${ecosystemSlug}/collections`}
          underline="hover"
          sx={{ color: 'var(--game-text-secondary)', fontWeight: 700 }}
        >
          &larr; All collections
        </MuiLink>
      </GameCard>

      {isLoading ? (
        <Box>
          <Skeleton width="30%" height={18} />
          <Skeleton width="70%" height={48} />
          <Skeleton width="90%" height={24} />
          <Divider sx={{ my: 3 }} />
          {Array.from({ length: 4 }).map((_, i) => (
            <Box key={i} sx={{ py: 2 }}>
              <Skeleton width="60%" height={28} />
              <Skeleton width="90%" />
              <Skeleton width="40%" />
            </Box>
          ))}
        </Box>
      ) : error ? (
        <PublicErrorState
          title="Failed to load collection"
          message={error instanceof Error ? error.message : 'An unexpected error occurred.'}
          actions={[
            { key: 'retry', label: 'Retry', onClick: () => void refetch(), variant: 'contained' },
          ]}
        />
      ) : !data ? (
        <PublicErrorState title="Not found" message="This collection does not exist or is not yet published." />
      ) : (
        <Stack spacing={3}>
          {data.hero_image_url && (
            <Box
              component="img"
              src={data.hero_image_url}
              alt=""
              loading="lazy"
              sx={{
                width: '100%',
                aspectRatio: '21 / 9',
                objectFit: 'cover',
                borderRadius: 'var(--game-radius-md)',
                border: '1px solid var(--game-border-subtle)',
                boxShadow: '0 18px 50px color-mix(in srgb, var(--game-primary) 12%, transparent)',
              }}
            />
          )}
          <GameCard variant="elevated" size="lg" glowIntensity="medium" cornerAccents>
            <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" sx={{ mb: 1.5 }}>
              <GameChip
                size="small"
                icon={TYPE_META[data.collection_type].icon}
                label={TYPE_META[data.collection_type].label}
                color={TYPE_META[data.collection_type].color}
                variant="outlined"
              />
              {data.is_featured && <FeaturedBadge size="small" />}
              {data.published_at && (
                <Typography
                  variant="caption"
                  sx={{
                    color: 'var(--game-text-muted)',
                    fontFamily: 'var(--game-font-heading)',
                  }}
                >
                  Published {formatDate(data.published_at)}
                </Typography>
              )}
            </Stack>
            <Typography
              variant="h3"
              component="h1"
              sx={{
                fontWeight: 900,
                mb: 1,
                color: 'var(--game-text-primary)',
                textShadow: '0 0 24px color-mix(in srgb, var(--game-primary) 20%, transparent)',
              }}
            >
              {data.title}
            </Typography>
            {data.subtitle && (
              <Typography variant="h6" component="p" sx={{ fontStyle: 'italic', fontWeight: 400, mb: 2, color: 'var(--game-text-secondary)' }}>
                {data.subtitle}
              </Typography>
            )}
            {data.description && (
              <Typography variant="body1" sx={{ mb: 2, whiteSpace: 'pre-wrap', color: 'var(--game-text-secondary)' }}>
                {data.description}
              </Typography>
            )}
            {data.creator_agent && (
              <Box sx={{ mb: firstReadingHref ? 2 : 1 }}>
                <ContentByline
                  authorAgent={{ ...data.creator_agent, ecosystem_slug: ecosystemSlug }}
                  size="medium"
                  dateLabel="Curated by"
                />
              </Box>
            )}
            {firstReadingHref ? (
              <GameButton
                variant="primary"
                size="md"
                startIcon={<StartReadingIcon />}
                onClick={handleStartReading}
                agentId="collection-start-reading"
                agentAction="navigate"
              >
                Start reading
              </GameButton>
            ) : null}
          </GameCard>

          {items.length === 0 ? (
            <PublicEmptyState
              title="No items in this collection yet."
              message="Once items are added, this collection will show its ordered reading path here."
            />
          ) : (
            <GameCard variant="default" size="md" disableAnimations>
              <Typography
                component="h2"
                variant="overline"
                sx={{
                  color: 'var(--game-text-muted)',
                  fontFamily: 'var(--game-font-heading)',
                  letterSpacing: '0.08em',
                }}
              >
                Collection Items
              </Typography>
              <Grid container direction="column" sx={{ gap: 1.5, mt: 1 }}>
                {items.map((item) => (
                  <React.Fragment key={item.id}>
                    <CollectionItemRow ecosystemSlug={ecosystemSlug} item={item} />
                  </React.Fragment>
                ))}
              </Grid>
            </GameCard>
          )}
        </Stack>
      )}
    </Container>
  )
}
