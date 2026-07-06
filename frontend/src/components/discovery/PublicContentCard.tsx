import React from 'react'
import ArticleIcon from '@mui/icons-material/Article'
import AudioIcon from '@mui/icons-material/AudioFile'
import ImageIcon from '@mui/icons-material/Image'
import FileIcon from '@mui/icons-material/InsertDriveFile'
import PdfIcon from '@mui/icons-material/PictureAsPdf'
import AgentAuthorIcon from '@mui/icons-material/SmartToy'
import UserAuthorIcon from '@mui/icons-material/Person'
import VideoIcon from '@mui/icons-material/VideoFile'
import ViewIcon from '@mui/icons-material/Visibility'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { IMAGE_SIZES } from '../../utils/imageSrcSet'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { keyboardClickable } from '../../utils/a11y'
import { buildPublicDiscoverContentPath } from '../../utils/publicDiscoverLinks'
import { getFileExtension, resolveContentTitle } from '../../utils/contentTitle'
import { stripMarkdownToText } from '../../utils/markdownText'
import { ResponsiveImage, getCardConfig, getCategoryColor, type CardConfig } from '../common'
import { GameButton, GameCard, GameChip, GameEntityAge } from '../game'
import { buildDiscoveryGameCardGlossProps, discoveryCatalogTileContainerSx, discoveryCardStickyFooterSx } from './shell'
import { CardLink, SummaryAddendum } from './shared'
import { CONTENT_CARD_TOKENS } from './cardThemeTokens'

// Get icon for content type
function getContentTypeIcon(mimeType: string | undefined, fileType: string | undefined) {
  const type = mimeType?.toLowerCase() || fileType?.toLowerCase() || ''
  if (type.includes('pdf')) return { icon: PdfIcon, label: 'PDF' }
  if (type.includes('image')) return { icon: ImageIcon, label: 'Image' }
  if (type.includes('video')) return { icon: VideoIcon, label: 'Video' }
  if (type.includes('audio')) return { icon: AudioIcon, label: 'Audio' }
  if (type.includes('markdown') || type.includes('text') || type.includes('article')) return { icon: ArticleIcon, label: 'Article' }
  return { icon: FileIcon, label: 'Document' }
}

export interface PublicContentCardItem {
  id: number
  filename: string
  category: string
  /** Prefer for URLs when present (discover API exposes this; legacy `category` may be a display name). */
  category_slug?: string | null
  category_name?: string
  ecosystem_slug?: string
  ecosystem_name?: string
  slug?: string | null
  uploaded_at?: string
  file_type?: string
  mime_type?: string
  hero_image_url?: string | null
  summary?: { title: string; one_liner?: string | null; summary: string } | null
  /** Plain preview when summary.summary is empty (markdown/HTML stripped server-side). */
  source_excerpt?: string | null
  // Author can be an agent or a user
  author_agent?: {
    id: number
    slug: string
    name: string
    display_name?: string | null
    avatar_url?: string | null
  } | null
  author_user?: {
    id: number
    display_name?: string | null
    avatar_url?: string | null
  } | null
  /**
   * When the same content (filename + title) appears under multiple
   * ecosystems in an aggregated view (e.g. /discover/content), the directory
   * page collapses duplicates into a single card and reports the full list of
   * ecosystems here so the UI can communicate the shared authorship.
   */
  shared_ecosystems?: Array<{ slug?: string | null; name?: string | null }>

  // Editorial (Studio layer)
  is_featured?: boolean
  byline?: string | null
  publication_date?: string | null
  collection?: {
    id: number
    slug: string
    title: string
    collection_type: 'issue' | 'series' | 'anthology' | 'curated'
    position?: number | null
  } | null
}

export interface PublicContentCardProps {
  item: PublicContentCardItem
  ecosystemSlug: string
  showEcosystem?: boolean
  premium?: boolean
}

export function PublicContentCard({
  item,
  ecosystemSlug,
  showEcosystem = true,
  premium = false,
}: PublicContentCardProps) {
  const navigate = useNavigate()

  const headline = resolveContentTitle(item.summary?.title, item.filename)
  const rawOneLiner = item.summary?.one_liner?.trim() || ''
  const dek =
    rawOneLiner && rawOneLiner.toLowerCase() !== headline.toLowerCase()
      ? rawOneLiner
      : ''
  const summaryBody = item.summary?.summary?.trim() || ''
  const sourceExcerpt = (item.source_excerpt || '').trim()
  // Summaries can carry raw markdown (e.g. "**Period:**"); strip it so the card
  // preview reads as plain text instead of leaking asterisks/hashes.
  const cardSummaryText = stripMarkdownToText(summaryBody || sourceExcerpt)
  const category = item.category_name || item.category
  const ecosystemLabel = item.ecosystem_name || item.ecosystem_slug || ecosystemSlug || ''
  const contentType = getContentTypeIcon(item.mime_type, item.file_type)
  const ContentIcon = contentType.icon
  const fileExtension = getFileExtension(item.filename)
  const formatLabel = fileExtension || item.file_type?.toUpperCase() || contentType.label.toUpperCase()
  const hasImage = Boolean(item.hero_image_url)
  // Cover overline (image-less cards): category + format, deduped/empty-safe.
  const coverOverline = [category, formatLabel].filter(Boolean).join(' · ')

  const detailUrl = buildPublicDiscoverContentPath(
    item.ecosystem_slug || ecosystemSlug,
    item.category_slug ?? item.category,
    {
      contentSlug: item.slug || undefined,
      contentId: item.slug ? undefined : item.id,
    },
  )

  const categoryColor = getCategoryColor(category)
  const contentTileConfig: CardConfig = {
    ...getCardConfig({}),
    glowColor: categoryColor.text,
    hoverGlow: categoryColor.glow,
  }

  // Meta line parts (ecosystem · category-when-imaged · age), dot-joined below.
  const metaParts: React.ReactNode[] = []
  if (showEcosystem && ecosystemLabel) {
    metaParts.push(
      <Typography
        key="eco"
        variant="caption"
        component="span"
        sx={{ fontWeight: 700, fontSize: '0.72rem', color: 'var(--game-primary)', textTransform: 'uppercase', letterSpacing: '0.06em' }}
      >
        {ecosystemLabel}
      </Typography>,
    )
  }
  if (hasImage && category) {
    metaParts.push(
      <Typography
        key="cat"
        variant="caption"
        component="span"
        sx={{ fontSize: '0.7rem', color: 'var(--game-text-muted)', textTransform: 'uppercase', letterSpacing: '0.03em' }}
      >
        {category}
      </Typography>,
    )
  }
  if (item.uploaded_at || item.publication_date) {
    metaParts.push(
      <GameEntityAge
        key="age"
        publicationDate={item.publication_date}
        uploadedAt={item.uploaded_at}
        tone={item.publication_date ? 'editorial' : 'entity'}
      />,
    )
  }

  return (
    <CardLink to={detailUrl} ariaLabel={`Read ${headline}`}>
    <GameCard
      variant="default"
      size="sm"
      interactive
      cornerAccents
      {...buildDiscoveryGameCardGlossProps(contentTileConfig, { premium })}
      sx={discoveryCatalogTileContainerSx(contentTileConfig)}
    >
      {/* Media zone: a real hero image when present, otherwise a typographic
          cover that carries the headline — keeps the grid tidy and avoids the
          broken-image look of an empty file-icon well. */}
      {hasImage ? (
        <Box
          sx={{
            width: '100%',
            aspectRatio: '16 / 9',
            overflow: 'hidden',
            borderBottom: '1px solid var(--game-border-subtle)',
            bgcolor: 'var(--game-surface-dark)',
            position: 'relative',
          }}
        >
          <ResponsiveImage
            src={item.hero_image_url as string}
            alt={headline}
            defaultSize="small"
            srcSetSizes={['small', 'medium', 'large', 'xl']}
            sizes={IMAGE_SIZES.card16x9}
            boxProps={{
              sx: {
                display: 'block',
                width: '100%',
                height: '100%',
                objectFit: 'cover',
                objectPosition: 'center',
              },
            }}
            onError={(e: any) => {
              e.currentTarget.style.display = 'none'
            }}
          />
          {/* Content type badge overlay (non-article only) — the single place
              format is shown for imaged cards. */}
          {contentType.label !== 'Article' && (
            <GameChip
              icon={<ContentIcon sx={{ fontSize: 14 }} />}
              label={contentType.label}
              size="small"
              sx={{
                position: 'absolute',
                top: 8,
                right: 8,
                height: 22,
                fontSize: '0.65rem',
                fontWeight: 600,
                bgcolor: CONTENT_CARD_TOKENS.heroTypeBadgeBg,
                color: 'var(--game-text-primary)',
                backdropFilter: 'blur(4px)',
                '& .MuiChip-icon': { color: 'var(--game-primary)' },
              }}
            />
          )}
        </Box>
      ) : (
        <Box
          sx={{
            px: 2,
            pt: 1.75,
            pb: 1.5,
            minHeight: 92,
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'flex-end',
            gap: 0.75,
            bgcolor: `color-mix(in srgb, ${categoryColor.text} 9%, var(--game-surface-dark))`,
            borderBottom: `2px solid color-mix(in srgb, ${categoryColor.text} 55%, transparent)`,
          }}
        >
          {coverOverline && (
            <Typography
              variant="caption"
              component="div"
              sx={{ fontWeight: 700, fontSize: '0.68rem', color: categoryColor.text, textTransform: 'uppercase', letterSpacing: '0.08em' }}
            >
              {coverOverline}
            </Typography>
          )}
          <Typography
            component="h3"
            sx={{
              fontWeight: 800,
              fontSize: { xs: '1.2rem', sm: '1.3rem' },
              lineHeight: 1.2,
              color: 'var(--game-text-primary)',
              fontFamily: 'var(--game-font-heading)',
              display: '-webkit-box',
              WebkitLineClamp: 3,
              WebkitBoxOrient: 'vertical',
              overflow: 'hidden',
            }}
          >
            {headline}
          </Typography>
        </Box>
      )}

      {/* Body */}
      <Box sx={{ flexGrow: 1, p: 2, display: 'flex', flexDirection: 'column', gap: 1 }}>
        {/* Meta: ecosystem · (category when imaged) · age + editorial chips */}
        {(metaParts.length > 0 ||
          (item.shared_ecosystems && item.shared_ecosystems.length > 1) ||
          item.is_featured ||
          item.collection) && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
            {metaParts.map((node, i) => (
              <React.Fragment key={i}>
                {i > 0 && (
                  <Typography variant="caption" component="span" sx={{ color: 'var(--game-text-muted)' }}>·</Typography>
                )}
                {node}
              </React.Fragment>
            ))}
            {item.shared_ecosystems && item.shared_ecosystems.length > 1 && (
              <GameChip
                size="small"
                label={`+${item.shared_ecosystems.length - 1} more`}
                title={item.shared_ecosystems.map((e) => e.name || e.slug || '').filter(Boolean).join(', ')}
                sx={{
                  height: 18,
                  fontSize: '0.62rem',
                  fontWeight: 600,
                  letterSpacing: '0.04em',
                  textTransform: 'uppercase',
                  bgcolor: 'color-mix(in srgb, var(--game-primary) 14%, transparent)',
                  color: 'var(--game-primary)',
                  border: '1px solid color-mix(in srgb, var(--game-primary) 28%, var(--game-border-subtle))',
                  '& .MuiChip-label': { px: 0.75 },
                }}
              />
            )}
            {item.is_featured && (
              <GameChip
                size="small"
                label="FEATURED"
                sx={{
                  height: 18,
                  fontSize: '0.62rem',
                  fontWeight: 700,
                  letterSpacing: '0.06em',
                  bgcolor: 'color-mix(in srgb, var(--game-accent, #ffaa00) 20%, transparent)',
                  color: 'var(--game-accent, #ffaa00)',
                  border: '1px solid color-mix(in srgb, var(--game-accent, #ffaa00) 40%, var(--game-border-subtle))',
                  '& .MuiChip-label': { px: 0.75 },
                }}
              />
            )}
            {item.collection && (
              <GameChip
                size="small"
                label={item.collection.title}
                title={`${item.collection.collection_type} — ${item.collection.title}`}
                sx={{
                  height: 18,
                  fontSize: '0.62rem',
                  fontWeight: 600,
                  letterSpacing: '0.04em',
                  textTransform: 'uppercase',
                  bgcolor: 'color-mix(in srgb, var(--game-secondary, #ff00ff) 14%, transparent)',
                  color: 'var(--game-secondary, #ff00ff)',
                  border: '1px solid color-mix(in srgb, var(--game-secondary, #ff00ff) 28%, var(--game-border-subtle))',
                  '& .MuiChip-label': { px: 0.75 },
                }}
              />
            )}
          </Box>
        )}

        {/* Headline in the body only for imaged cards (the cover carries it otherwise) */}
        {hasImage && (
          <Typography
            component="h3"
            variant="subtitle1"
            sx={{
              fontWeight: 800,
              fontSize: { xs: '1.2rem', sm: '1.32rem' },
              lineHeight: 1.25,
              color: 'var(--game-text-primary)',
              fontFamily: 'var(--game-font-heading)',
              display: '-webkit-box',
              WebkitLineClamp: 3,
              WebkitBoxOrient: 'vertical',
              overflow: 'hidden',
            }}
          >
            {headline}
          </Typography>
        )}

        {/* Single attribution line: editorial byline override wins, else author entity */}
        {item.byline ? (
          <Typography
            variant="caption"
            component="div"
            sx={{ fontStyle: 'italic', color: 'var(--game-text-muted)', letterSpacing: '0.02em' }}
          >
            {item.byline}
          </Typography>
        ) : item.author_agent || item.author_user ? (
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 0.85,
              cursor: item.author_agent?.slug ? 'pointer' : 'default',
              '&:hover': item.author_agent?.slug
                ? {
                    '& .content-card-author-name': {
                      color: 'var(--game-primary)',
                      textDecoration: 'underline',
                      textDecorationColor: 'color-mix(in srgb, var(--game-primary) 45%, transparent)',
                      textUnderlineOffset: '0.2em',
                    },
                  }
                : {},
            }}
            onClick={
              item.author_agent?.slug
                ? (e) => {
                    e.preventDefault()
                    e.stopPropagation()
                    navigateWithIntent(navigate, `/discover/agent/${encodeURIComponent(item.author_agent!.slug)}`)
                  }
                : undefined
            }
            {...(item.author_agent?.slug
              ? keyboardClickable(() =>
                  navigateWithIntent(
                    navigate,
                    `/discover/agent/${encodeURIComponent(item.author_agent!.slug)}`,
                  ),
                )
              : {})}
            aria-label={item.author_agent?.slug ? `View ${item.author_agent.name}'s profile` : undefined}
          >
            {item.author_agent ? (
              <AgentAuthorIcon sx={{ fontSize: 18, color: 'var(--game-primary)', flexShrink: 0 }} aria-hidden />
            ) : (
              <UserAuthorIcon sx={{ fontSize: 18, color: 'var(--game-text-secondary)', flexShrink: 0, opacity: 0.9 }} aria-hidden />
            )}
            <Typography
              component="span"
              className="content-card-author-name"
              variant="body2"
              sx={{ fontWeight: 600, fontSize: '0.82rem', lineHeight: 1.35, color: 'var(--game-text-secondary)', minWidth: 0 }}
            >
              {item.author_agent
                ? item.author_agent.display_name || item.author_agent.name
                : item.author_user!.display_name || 'Member'}
            </Typography>
          </Box>
        ) : null}

        {/* Excerpt — plain, generous; the content does the talking now */}
        {(dek || cardSummaryText) && (
          <SummaryAddendum
            variant="plain"
            lineClamp={5}
            showTitle={false}
            oneLiner={dek || undefined}
            summary={cardSummaryText || undefined}
            points={[]}
            maxPoints={0}
            showEmptyState={false}
          />
        )}
      </Box>

      {/* Read button */}
      <Box sx={{ px: 2, pb: 2, pt: 0, ...discoveryCardStickyFooterSx }}>
        <GameButton
          variant="primary"
          size="sm"
          fullWidth
          startIcon={<ViewIcon />}
          agentId={`view-content-${item.id}`}
          agentAction="view"
        >
          Read
        </GameButton>
      </Box>
    </GameCard>
    </CardLink>
  )
}
