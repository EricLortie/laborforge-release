import React from 'react'
import { Box, Typography } from '@mui/material'
import { GameCard } from '../game'
import type { DisplayLink } from './types'
import { getLinkIcon, getLinkLabel, getLinkHandle } from './presentation'

export interface LinkCardProps {
  link: DisplayLink
  /** Tag for agent-readable UI grouping. */
  agentSection?: string
}

/**
 * A single link as a GameTheme card: a leading favicon/icon, the label, and a
 * secondary line (the unfurled description when present, else the URL handle).
 * When `metadata.image_url` is present it also renders a thumbnail — the Open
 * Graph "unfurl" preview. Clicking opens the URL in a new tab.
 */
export function LinkCard({ link, agentSection = 'links' }: LinkCardProps) {
  const accent = link.color || 'var(--game-accent)'
  const meta = link.metadata
  const label = getLinkLabel(link)
  const secondary = (meta?.description && meta.description.trim()) || getLinkHandle(link)
  const open = () => window.open(link.url, '_blank', 'noopener,noreferrer')

  return (
    <GameCard
      variant="default"
      size="sm"
      interactive
      glowColor={link.color || undefined}
      sx={{ p: 1.5 }}
      onClick={open}
      agentId={`link-${link.id}`}
      agentContext={{ section: agentSection }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
        {meta?.favicon_url ? (
          <Box
            component="img"
            src={meta.favicon_url}
            alt=""
            sx={{ width: 22, height: 22, borderRadius: '4px', flexShrink: 0, objectFit: 'contain' }}
          />
        ) : (
          <Box sx={{ color: accent, display: 'flex', flexShrink: 0 }}>{getLinkIcon(link)}</Box>
        )}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography
            variant="body2"
            sx={{
              color: 'var(--game-text-primary)',
              fontWeight: 500,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {label}
          </Typography>
          <Typography
            variant="caption"
            sx={{
              color: 'var(--game-text-muted)',
              display: 'block',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {secondary}
          </Typography>
        </Box>
        {meta?.image_url ? (
          <Box
            component="img"
            src={meta.image_url}
            alt=""
            sx={{ width: 56, height: 56, borderRadius: '6px', objectFit: 'cover', flexShrink: 0 }}
          />
        ) : null}
      </Box>
    </GameCard>
  )
}

export default LinkCard
