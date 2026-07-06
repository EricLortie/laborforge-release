import React, { useMemo } from 'react'
import { Box, IconButton, type SxProps, type Theme } from '@mui/material'
import { GameButton, GameTooltip } from '../game'
import type { DisplayLink, LinkDisplayMode } from './types'
import { getLinkIcon, getLinkLabel, getLinkTooltip, sortLinks } from './presentation'
import { LinkCard } from './LinkCard'

export interface LinkListProps {
  links: DisplayLink[]
  /** How to render the set. Defaults to `cards`. */
  mode?: LinkDisplayMode
  /** Render only pinned links (e.g. a profile header). */
  pinnedOnly?: boolean
  sx?: SxProps<Theme>
  agentSection?: string
}

/**
 * Reusable, GameTheme-based renderer for a set of links — the single source of
 * truth for how links look across the platform (profiles, agents, ecosystems,
 * donate). Pick a `mode`:
 *  - `icons`   — compact icon strip
 *  - `cards`   — full cards (default), with unfurl previews when enriched
 *  - `list`    — denser card list
 *  - `buttons` — labelled buttons (donate "support via", CTAs)
 */
export function LinkList({
  links,
  mode = 'cards',
  pinnedOnly = false,
  sx,
  agentSection = 'links',
}: LinkListProps) {
  const sorted = useMemo(() => sortLinks(links || [], pinnedOnly), [links, pinnedOnly])
  if (sorted.length === 0) return null

  if (mode === 'icons') {
    return (
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap', ...sx }}>
        {sorted.map((link) => (
          <GameTooltip key={link.id} title={getLinkTooltip(link)}>
            <IconButton
              component="a"
              href={link.url}
              target="_blank"
              rel="noopener noreferrer"
              sx={{
                color: 'var(--game-text-muted)',
                '&:hover': {
                  color: link.color || 'var(--game-accent)',
                  bgcolor: 'rgba(var(--game-accent-rgb), 0.1)',
                },
              }}
              data-agent-id={`link-${link.id}`}
              data-agent-section={agentSection}
            >
              {getLinkIcon(link)}
            </IconButton>
          </GameTooltip>
        ))}
      </Box>
    )
  }

  if (mode === 'buttons') {
    return (
      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, ...sx }}>
        {sorted.map((link) => (
          <GameButton
            key={link.id}
            variant="secondary"
            size="sm"
            startIcon={getLinkIcon(link)}
            onClick={() => window.open(link.url, '_blank', 'noopener,noreferrer')}
          >
            {getLinkLabel(link)}
          </GameButton>
        ))}
      </Box>
    )
  }

  // 'cards' (default) and 'list' (denser) both render LinkCards.
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: mode === 'list' ? 0.5 : 1, ...sx }}>
      {sorted.map((link) => (
        <LinkCard key={link.id} link={link} agentSection={agentSection} />
      ))}
    </Box>
  )
}

export default LinkList
