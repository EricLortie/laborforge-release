import React, { useState } from 'react'
import { Box, Collapse, IconButton, Stack, Typography } from '@mui/material'
import ChatIcon from '@mui/icons-material/Chat'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import { GameTooltip } from '../game'
import { ContentOutline, type OutlineHeading } from './ContentOutline'
import { ContentSidebarWidgets } from './ContentSidebarWidgets'

/**
 * Mobile "Contents & tools" strip.
 *
 * A sticky, start-collapsed bar that pins to the top of the article while
 * scrolling. The header carries a quick "open chat" icon (when chat is
 * available) next to the expand/collapse chevron. Expanding reveals the
 * orientation widgets — table of contents + key takeaways. Choosing a TOC
 * entry auto-collapses the strip so the reader lands back on the article.
 *
 * Renders nothing unless there's a real TOC (>= 2 headings) — that's the
 * strip's reason to exist; without it the orientation widgets fall into the
 * normal below-article stack instead (handled by the page).
 */

interface MobileContentToolsProps {
  headings: OutlineHeading[]
  contentId: number
  ecosystemSlug: string
  chatEnabled: boolean
  onOpenChat: () => void
}

export const MobileContentTools: React.FC<MobileContentToolsProps> = ({
  headings,
  contentId,
  ecosystemSlug,
  chatEnabled,
  onOpenChat,
}) => {
  const [open, setOpen] = useState(false)

  if (headings.length < 2) return null

  return (
    <Box
      data-agent-section="mobile-content-tools"
      sx={{
        position: 'sticky',
        top: 8,
        zIndex: 3,
        borderRadius: 'var(--game-radius-md)',
        border: '1px solid var(--game-border-subtle)',
        bgcolor: 'color-mix(in srgb, var(--game-surface-medium) 96%, var(--game-surface-dark))',
        backdropFilter: 'blur(8px)',
        overflow: 'hidden',
        boxShadow: open ? '0 8px 24px color-mix(in srgb, #000 35%, transparent)' : 'none',
      }}
    >
      {/* Sticky header bar — the always-visible part. */}
      <Box
        role="button"
        tabIndex={0}
        aria-expanded={open}
        aria-label={open ? 'Collapse contents & tools' : 'Expand contents & tools'}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            setOpen((o) => !o)
          }
        }}
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 0.5,
          px: 1.5,
          py: 1,
          cursor: 'pointer',
          userSelect: 'none',
          '&:hover': { bgcolor: 'color-mix(in srgb, var(--game-primary) 8%, transparent)' },
        }}
    >
        <Typography
          variant="overline"
          sx={{
            flex: 1,
            color: 'var(--game-text-secondary)',
            letterSpacing: '0.08em',
            lineHeight: 1.4,
          }}
        >
          Contents &amp; tools
        </Typography>

        {chatEnabled && (
          <GameTooltip title="Chat about this content">
            <IconButton
              size="small"
              aria-label="Chat about this content"
              onClick={(e) => {
                e.stopPropagation() // don't toggle the strip
                onOpenChat()
              }}
              sx={{ color: 'var(--game-primary)' }}
            >
              <ChatIcon sx={{ fontSize: 18 }} />
            </IconButton>
          </GameTooltip>
        )}

        <ExpandMoreIcon
          sx={{
            color: 'var(--game-text-muted)',
            transition: 'transform 160ms ease',
            transform: open ? 'rotate(180deg)' : 'none',
          }}
        />
      </Box>

      <Collapse in={open} unmountOnExit>
        <Box sx={{ px: 1.5, pt: 0.5, pb: 1.5 }}>
          <Stack spacing={2}>
            <ContentOutline headings={headings} bare onNavigate={() => setOpen(false)} />
            <ContentSidebarWidgets
              contentId={contentId}
              ecosystemSlug={ecosystemSlug}
              slot="orientation"
            />
          </Stack>
        </Box>
      </Collapse>
    </Box>
  )
}

export default MobileContentTools
