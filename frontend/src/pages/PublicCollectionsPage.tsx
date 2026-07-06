import React, { useEffect, useMemo, useState } from 'react'
import { Box, Container, Grid, Skeleton } from '@mui/material'
import { useParams, useSearchParams } from 'react-router-dom'

import { PublicEmptyState } from '../components/common/PublicEmptyState'
import { PublicErrorState } from '../components/common/PublicErrorState'
import { CollectionCard } from '../components/content/CollectionCard'
import { GameCard, GameDiscoverHeader, GameSearchFilterPanel } from '../components/game'
import { useDiscoverEcosystemCollections } from '../hooks/useDiscoverCollections'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import type { CollectionType } from '../api/discover'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { buildPublicUrl, generateDiscoverHubMeta } from '../utils/seo'

/**
 * PublicCollectionsPage — lists published Content collections for an ecosystem.
 * Route: /discover/:ecosystemSlug/collections
 */

const COLLECTION_TYPE_OPTIONS: Array<{ value: '' | CollectionType; label: string }> = [
  { value: '', label: 'All collections' },
  { value: 'issue', label: 'Issues' },
  { value: 'series', label: 'Series' },
  { value: 'anthology', label: 'Anthologies' },
  { value: 'curated', label: 'Curated' },
]

export default function PublicCollectionsPage() {
  const { ecosystemSlug } = useParams<{ ecosystemSlug: string }>()
  const [searchParams, setSearchParams] = useSearchParams()

  const [collectionType, setCollectionType] = useState<'' | CollectionType>(
    (searchParams.get('type') as CollectionType) || '',
  )
  const [featuredOnly, setFeaturedOnly] = useState<boolean>(searchParams.get('featured') === '1')

  const collectionsMeta = useMemo(() => {
    const path = ecosystemSlug ? `/discover/${ecosystemSlug}/collections` : '/discover/content'
    return {
      ...generateDiscoverHubMeta({
        path,
        title: `Collections — ${ecosystemSlug || 'LaborForge'}`,
        description:
          'Editorial collections — issues, series, anthologies, and curated sets — from this ecosystem.',
      }),
      url: buildPublicUrl(path),
    }
  }, [ecosystemSlug])
  usePublicPageSeo(collectionsMeta)

  useEffect(() => {
    const sp = new URLSearchParams()
    if (collectionType) sp.set('type', collectionType)
    if (featuredOnly) sp.set('featured', '1')
    setSearchParams(sp, { replace: true })
  }, [collectionType, featuredOnly, setSearchParams])

  const { data, isLoading, error, refetch } = useDiscoverEcosystemCollections(
    ecosystemSlug,
    {
      collection_type: collectionType || undefined,
      featured_only: featuredOnly || undefined,
      limit: 60,
    },
    Boolean(ecosystemSlug),
  )

  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading)

  const collections = useMemo(() => data?.results || [], [data?.results])

  if (!ecosystemSlug) {
    return (
      <Container maxWidth="xl" sx={{ py: 6 }}>
        <PublicErrorState
          title="Missing ecosystem"
          message="No ecosystem slug was provided in the URL."
        />
      </Container>
    )
  }

  return (
    <Container maxWidth="xl" sx={{ py: { xs: 3, md: 5 } }}>
      <GameDiscoverHeader
        title="Collections"
        description="Editorial groupings — issues, series, anthologies, and curated sets."
        agentId="collections-directory-header"
        compact
      />

      <Box sx={{ mb: 3 }}>
        <GameSearchFilterPanel
          showSearch={false}
          searchValue=""
          searchPlaceholder=""
          filters={[
            {
              key: 'type',
              label: 'Type',
              value: collectionType,
              options: COLLECTION_TYPE_OPTIONS.map((o) => ({ value: o.value, label: o.label })),
              onChange: (value) => setCollectionType((value as '' | CollectionType) || ''),
              width: { xs: 12, sm: 6, md: 4 },
            },
            {
              key: 'featured',
              label: 'Editorial',
              value: featuredOnly ? 'featured' : '',
              options: [
                { value: '', label: 'All collections' },
                { value: 'featured', label: 'Featured only' },
              ],
              onChange: (value) => setFeaturedOnly(value === 'featured'),
              width: { xs: 12, sm: 6, md: 3 },
            },
          ]}
          wrapped={false}
        />
      </Box>

      {isLoading ? (
        <Grid container spacing={3}>
          {Array.from({ length: 6 }).map((_, idx) => (
            <Grid item key={idx} xs={12} sm={6} md={4}>
              <GameCard variant="default" size="md" sx={{ p: 2 }}>
                <Skeleton width="40%" />
                <Skeleton width="80%" height={32} />
                <Skeleton width="60%" />
              </GameCard>
            </Grid>
          ))}
        </Grid>
      ) : error ? (
        <PublicErrorState
          title="Failed to load collections"
          message={error instanceof Error ? error.message : 'An unexpected error occurred.'}
          actions={[
            { key: 'retry', label: 'Retry', onClick: () => void refetch(), variant: 'contained' },
          ]}
        />
      ) : collections.length === 0 ? (
        <PublicEmptyState
          title="No collections published yet."
          message="Published issues, series, anthologies, and curated sets will appear here when this ecosystem has public editorial groupings."
        />
      ) : (
        <Grid container spacing={3}>
          {collections.map((c) => (
            <Grid item key={c.id} xs={12} sm={6} md={4}>
              <CollectionCard ecosystemSlug={ecosystemSlug} collection={c} />
            </Grid>
          ))}
        </Grid>
      )}
    </Container>
  )
}
