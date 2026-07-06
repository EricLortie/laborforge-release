import React from 'react'
import AutoStories from '@mui/icons-material/AutoStories'
import CollectionsBookmark from '@mui/icons-material/CollectionsBookmark'
import LibraryBooks from '@mui/icons-material/LibraryBooks'
import MenuBook from '@mui/icons-material/MenuBook'
import { Box, Stack, Typography } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import type { DiscoverCollectionSummary } from '../../api/discover'
import { GameCard, GameChip } from '../game'
import FeaturedBadge from './FeaturedBadge'
import { buildPublicDiscoverCollectionPath } from '../../utils/publicDiscoverLinks'

/**
 * CollectionCard — public listing card for a ContentCollection (issue / series /
 * anthology / curated). Links to the collection detail page for the given
 * ecosystem.
 */

const TYPE_META: Record<
  DiscoverCollectionSummary['collection_type'],
  { label: string; icon: React.ReactNode; color: 'default' | 'primary' | 'secondary' | 'info' | 'success' | 'warning' | 'error' }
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
  return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

export interface CollectionCardProps {
  ecosystemSlug: string
  collection: DiscoverCollectionSummary
  compact?: boolean
}

export function CollectionCard({ ecosystemSlug, collection, compact = false }: CollectionCardProps) {
  const meta = TYPE_META[collection.collection_type] || TYPE_META.curated
  const dateText = formatDate(collection.published_at || collection.created_at)
  const href = buildPublicDiscoverCollectionPath(ecosystemSlug, collection.slug)

  return (
    <GameCard
      variant="outlined"
      interactive
      glowIntensity="subtle"
      cornerAccents
      sx={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'stretch',
        color: 'inherit',
        textDecoration: 'none',
        overflow: 'hidden',
      }}
    >
      <Box
        component={RouterLink}
        to={href}
        sx={{
          flex: 1,
          display: 'flex',
          flexDirection: 'column',
          color: 'inherit',
          textDecoration: 'none',
        }}
      >
        {collection.hero_image_url && !compact && (
          <Box
            component="img"
            src={collection.hero_image_url}
            alt=""
            loading="lazy"
            sx={{
              width: '100%',
              aspectRatio: '16 / 9',
              objectFit: 'cover',
              display: 'block',
              borderBottom: '1px solid var(--game-border-subtle)',
            }}
          />
        )}
        <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 1 }}>
          <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
            <GameChip
              icon={meta.icon as React.ReactElement}
              label={meta.label}
              size="small"
              color={meta.color}
              variant="outlined"
            />
            {collection.is_featured && <FeaturedBadge size="small" />}
            {typeof collection.item_count === 'number' && (
              <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                {collection.item_count} {collection.item_count === 1 ? 'piece' : 'pieces'}
              </Typography>
            )}
          </Stack>

          <Typography
            variant="h6"
            component="h3"
            sx={{
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-text-primary)',
              fontWeight: 900,
              lineHeight: 1.25,
            }}
          >
            {collection.title}
          </Typography>

          {collection.subtitle && (
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', fontStyle: 'italic' }}>
              {collection.subtitle}
            </Typography>
          )}

          {!compact && collection.description && (
            <Typography
              variant="body2"
              sx={{
                color: 'var(--game-text-secondary)',
                display: '-webkit-box',
                WebkitLineClamp: 3,
                WebkitBoxOrient: 'vertical',
                overflow: 'hidden',
              }}
            >
              {collection.description}
            </Typography>
          )}

          {dateText && (
            <Typography
              variant="caption"
              sx={{
                mt: 'auto',
                color: 'var(--game-text-muted)',
                fontFamily: 'var(--game-font-heading)',
              }}
            >
              {collection.published_at ? 'Published' : 'Created'} {dateText}
            </Typography>
          )}
        </Box>
      </Box>
    </GameCard>
  )
}

export default CollectionCard
