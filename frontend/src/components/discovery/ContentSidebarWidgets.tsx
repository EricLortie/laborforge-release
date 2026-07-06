import React from 'react'
import { Box, Link, Stack, Typography } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { GameCard, GameChip } from '../game'
import { normalizeDiscoverContentCategorySegment } from '../../utils/publicDiscoverLinks'
import {
  useContentSidebar,
  type CollectionNavData,
  type KeyTakeawaysData,
  type RelatedReadsData,
  type SidebarWidget,
} from '../../hooks/useContentSidebar'

/**
 * Renders the server-resolved sidebar widget stack for a public content
 * piece (Phase 1.3 of CONTENT_SIDEBAR_WIDGETS_PLAN.md).
 *
 * Additive by design: this mounts ABOVE the existing chat sidebar without
 * touching it. The chat/voice migration into this stack (so chat becomes
 * one widget among many, deduping the sidebar's own summary/picker) is the
 * follow-up Phase 1.3b. Until then a small amount of overlap with the chat
 * sidebar below is expected and intentional.
 */

/**
 * Which subset of widgets to render. Interim classification by widget type;
 * in Phase 2 this becomes a per-widget `placement` field in the cascading
 * manifest (tenant-overridable). Orientation widgets go in the mobile
 * "Contents & tools" strip; engagement widgets sit below the article.
 */
export type SidebarSlot = 'all' | 'orientation' | 'engagement'

const ORIENTATION_TYPES = new Set<string>(['key_takeaways'])
const ENGAGEMENT_TYPES = new Set<string>(['related_reads', 'collection_nav'])

function widgetInSlot(type: string, slot: SidebarSlot): boolean {
  if (slot === 'orientation') return ORIENTATION_TYPES.has(type)
  if (slot === 'engagement') return ENGAGEMENT_TYPES.has(type)
  return true
}

interface ContentSidebarWidgetsProps {
  contentId: number
  ecosystemSlug: string
  /** Render only a subset of widgets by intent. Defaults to all. */
  slot?: SidebarSlot
}

const WidgetHeader: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <Typography
    variant="overline"
    sx={{
      color: 'var(--game-text-muted)',
      letterSpacing: '0.08em',
      display: 'block',
      mb: 1,
      lineHeight: 1.4,
    }}
  >
    {children}
  </Typography>
)

const cardSx = { p: 2 } as const

/** Public content-view URL by id; resolves regardless of the category segment. */
function contentHref(
  ecosystemSlug: string,
  item: { id: number; category?: string | null },
): string {
  const seg = normalizeDiscoverContentCategorySegment(item.category || undefined)
  return `/discover/ecosystem/${ecosystemSlug}/content/${seg}/view/${item.id}`
}

const KeyTakeawaysWidget: React.FC<{ data: KeyTakeawaysData }> = ({ data }) => (
  <GameCard variant="default" size="md" sx={cardSx} data-agent-section="sidebar-key-takeaways">
    <WidgetHeader>Key takeaways</WidgetHeader>
    {data.key_points.length > 0 && (
      <Box
        component="ul"
        sx={{ pl: 2.5, m: 0, mb: data.tags.length ? 1.5 : 0 }}
      >
        {data.key_points.map((point, i) => (
          <Typography
            component="li"
            variant="body2"
            key={i}
            sx={{ color: 'var(--game-text-secondary)', mb: 0.5 }}
          >
            {point}
          </Typography>
        ))}
      </Box>
    )}
    {data.tags.length > 0 && (
      <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap">
        {data.tags.map((tag) => (
          <GameChip
            key={tag}
            label={tag}
            size="small"
            variant="outlined"
            sx={{ borderColor: 'var(--game-primary-dim)', color: 'var(--game-primary)' }}
          />
        ))}
      </Stack>
    )}
  </GameCard>
)

const RelatedReadsWidget: React.FC<{ data: RelatedReadsData; ecosystemSlug: string }> = ({
  data,
  ecosystemSlug,
}) => (
  <GameCard variant="default" size="md" sx={cardSx} data-agent-section="sidebar-related-reads">
    <WidgetHeader>Related reads</WidgetHeader>
    <Stack spacing={0.5}>
      {data.items.map((item) => (
        <Link
          key={item.id}
          component={RouterLink}
          to={contentHref(ecosystemSlug, item)}
          underline="none"
          sx={{
            display: 'block',
            p: 0.75,
            borderRadius: 1,
            '&:hover': { bgcolor: 'var(--game-surface-medium)' },
          }}
        >
          <Typography
            variant="body2"
            sx={{ color: 'var(--game-text-primary)', fontWeight: 600 }}
          >
            {item.title || item.slug}
          </Typography>
          {item.one_liner && (
            <Typography
              variant="caption"
              sx={{ color: 'var(--game-text-muted)', display: 'block' }}
            >
              {item.one_liner}
            </Typography>
          )}
        </Link>
      ))}
    </Stack>
  </GameCard>
)

const CollectionNavWidget: React.FC<{ data: CollectionNavData; ecosystemSlug: string }> = ({
  data,
  ecosystemSlug,
}) => (
  <GameCard variant="default" size="md" sx={cardSx} data-agent-section="sidebar-collection-nav">
    <WidgetHeader>{data.collection.title}</WidgetHeader>
    <Typography
      variant="caption"
      sx={{ color: 'var(--game-text-muted)', display: 'block', mb: 1 }}
    >
      Part {data.position} of {data.total}
    </Typography>
    <Stack direction="row" justifyContent="space-between" spacing={1}>
      {data.prev ? (
        <Link
          component={RouterLink}
          to={contentHref(ecosystemSlug, data.prev)}
          underline="hover"
          sx={{ color: 'var(--game-primary)', fontSize: '0.8rem', minWidth: 0 }}
        >
          ← {data.prev.title || 'Previous'}
        </Link>
      ) : (
        <span />
      )}
      {data.next ? (
        <Link
          component={RouterLink}
          to={contentHref(ecosystemSlug, data.next)}
          underline="hover"
          sx={{
            color: 'var(--game-primary)',
            fontSize: '0.8rem',
            minWidth: 0,
            textAlign: 'right',
          }}
        >
          {data.next.title || 'Next'} →
        </Link>
      ) : (
        <span />
      )}
    </Stack>
  </GameCard>
)

function renderWidget(widget: SidebarWidget, ecosystemSlug: string): React.ReactNode {
  switch (widget.type) {
    case 'key_takeaways':
      return widget.data ? <KeyTakeawaysWidget data={widget.data as KeyTakeawaysData} /> : null
    // 'agent_panel' is rendered by PublicContentChatSidebar as the clickable
    // agent roster (it drives the chat target), so it's intentionally not
    // drawn here — avoids a duplicate roster above the chat.
    case 'related_reads':
      return widget.data ? (
        <RelatedReadsWidget data={widget.data as RelatedReadsData} ecosystemSlug={ecosystemSlug} />
      ) : null
    case 'collection_nav':
      return widget.data ? (
        <CollectionNavWidget data={widget.data as CollectionNavData} ecosystemSlug={ecosystemSlug} />
      ) : null
    default:
      // Forward-compat: chat/voice/cta and other future widget types are
      // not rendered here yet. Unknown types are silently ignored.
      return null
  }
}

export const ContentSidebarWidgets: React.FC<ContentSidebarWidgetsProps> = ({
  contentId,
  ecosystemSlug,
  slot = 'all',
}) => {
  const { data } = useContentSidebar(contentId)
  const widgets = data?.widgets ?? []

  const rendered = widgets
    .filter((w) => widgetInSlot(w.type, slot))
    .map((w) => ({ key: w.type, node: renderWidget(w, ecosystemSlug) }))
    .filter((r) => r.node !== null)

  // Purely additive: render nothing until there's something to show, so the
  // chat sidebar below is never affected by this component's state.
  if (rendered.length === 0) return null

  return (
    <Stack spacing={2} sx={{ mb: 2 }} data-agent-section="content-sidebar-widgets">
      {rendered.map((r) => (
        <Box key={r.key}>{r.node}</Box>
      ))}
    </Stack>
  )
}

export default ContentSidebarWidgets
