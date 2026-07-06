import React from 'react'
import { Box, Link, Stack, Typography } from '@mui/material'
import { GameCard } from '../game'

/**
 * Table-of-contents widget for the content view (Phase 1.4).
 *
 * Presentational: the page extracts headings from the rendered content DOM
 * (assigning ids so the anchors are guaranteed to match) and passes them
 * here. This is the headline content of the mobile "Contents & tools"
 * strip and sits at the top of the desktop sidebar rail.
 */

export interface OutlineHeading {
  id: string
  text: string
  level: number // 1–6
}

interface ContentOutlineProps {
  headings: OutlineHeading[]
  /** Render without the card chrome (e.g. inside the mobile strip). */
  bare?: boolean
  /** Called after a heading is chosen (e.g. to collapse the mobile strip). */
  onNavigate?: () => void
}

function jumpTo(e: React.MouseEvent, id: string) {
  e.preventDefault()
  const el = typeof document !== 'undefined' ? document.getElementById(id) : null
  if (el) {
    el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    try {
      window.history.replaceState(null, '', `#${id}`)
    } catch {
      // ignore — navigation still worked
    }
  }
}

const OutlineList: React.FC<{ headings: OutlineHeading[]; onNavigate?: () => void }> = ({
  headings,
  onNavigate,
}) => {
  // Indent relative to the shallowest heading present, so a doc that starts
  // at h2 doesn't get a wasted left gutter.
  const minLevel = Math.min(...headings.map((h) => h.level))
  return (
    <Stack spacing={0} component="nav" aria-label="Table of contents">
      {headings.map((h, i) => (
        <Link
          key={`${h.id}-${i}`}
          href={`#${h.id}`}
          onClick={(e) => {
            jumpTo(e, h.id)
            onNavigate?.()
          }}
          underline="none"
          sx={{
            display: 'block',
            pl: (h.level - minLevel) * 1.5,
            py: 0.4,
            fontSize: '0.85rem',
            lineHeight: 1.35,
            color: 'var(--game-text-secondary)',
            borderLeft: '2px solid transparent',
            ml: '-2px',
            transition: 'color 120ms ease, border-color 120ms ease',
            '&:hover': { color: 'var(--game-primary)', borderColor: 'var(--game-primary)' },
          }}
        >
          {h.text}
        </Link>
      ))}
    </Stack>
  )
}

export const ContentOutline: React.FC<ContentOutlineProps> = ({ headings, bare, onNavigate }) => {
  if (headings.length < 2) return null // a single heading isn't a contents list
  if (bare) return <OutlineList headings={headings} onNavigate={onNavigate} />
  return (
    <GameCard variant="default" size="md" sx={{ p: 2 }} data-agent-section="content-outline">
      <Typography
        variant="overline"
        sx={{ color: 'var(--game-text-muted)', letterSpacing: '0.08em', display: 'block', mb: 1 }}
      >
        On this page
      </Typography>
      <OutlineList headings={headings} onNavigate={onNavigate} />
    </GameCard>
  )
}

export default ContentOutline
