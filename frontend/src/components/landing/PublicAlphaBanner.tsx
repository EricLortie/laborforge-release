import React, { useEffect, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import { Box, IconButton, Typography } from '@mui/material'

import { ReportBugButton } from '../public/ReportBugButton'
import { GameLearnMoreLink } from '../game'
import {
  ABOUT_PROJECT_URL,
  ABOUT_PROJECT_LINK_LABEL,
} from '../../constants/aboutProject'
import {
  PLATFORM_BANNER_FALLBACK,
  PLATFORM_BANNER_FALLBACK_SHORT,
} from './platformCopy'

export const PUBLIC_ALPHA_BANNER_STORAGE_KEY = 'public-alpha-banner-dismissed'
const STORAGE_KEY = PUBLIC_ALPHA_BANNER_STORAGE_KEY

/**
 * Full-width banner: self-funded art project / basement-budget expectation.
 *
 * `statement` is the platform guidance line from the admin ecosystem (seeded
 * YAML). When absent, a hardcoded fallback keeps the strip from going blank.
 */
export function PublicAlphaBanner({
  statement,
  fullStatement,
}: {
  /** Budget-focused line (mobile / compact). */
  statement?: string | null
  /** Full guidance when short enough for the banner (desktop). */
  fullStatement?: string | null
} = {}) {
  const compact = statement?.trim()
  const full = fullStatement?.trim()
  const desktopLine =
    full && full.length <= 160 ? full : compact || full
  const [dismissed, setDismissed] = useState(true)

  useEffect(() => {
    const stored = localStorage.getItem(STORAGE_KEY)
    setDismissed(stored === 'true')
  }, [])

  const handleDismiss = () => {
    setDismissed(true)
    localStorage.setItem(STORAGE_KEY, 'true')
    window.dispatchEvent(new CustomEvent('public-alpha-banner-dismissed'))
  }

  if (dismissed) return null

  return (
    <Box
      component="aside"
      role="note"
      aria-label="Site announcement"
      sx={{
        width: '100%',
        background: `
          linear-gradient(
            90deg,
            color-mix(in srgb, var(--game-surface-medium) 92%, transparent) 0%,
            color-mix(in srgb, var(--game-primary) 10%, var(--game-surface-medium)) 50%,
            color-mix(in srgb, var(--game-surface-medium) 92%, transparent) 100%
          )
        `,
        borderBottom: '1px solid color-mix(in srgb, var(--game-primary) 22%, var(--game-border-subtle))',
        boxShadow: 'inset 0 -1px 0 color-mix(in srgb, var(--game-primary) 10%, transparent)',
        py: 1.25,
        // Mobile gutter rebalance: keep the same total horizontal space as before
        // (24 + 72 ≈ the old 16 + 80) but shift it so the centered text gets a real
        // left gutter instead of sitting flush to the window edge. The action
        // buttons are absolutely positioned on the right and still clear via pr.
        pl: { xs: 3, sm: 3 },
        pr: { xs: 9, sm: 12 },
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        position: 'relative',
        flexShrink: 0,
        zIndex: 0,
        pointerEvents: 'auto',
      }}
    >
      <Typography
        variant="body2"
        sx={{
          color: 'var(--game-text-primary, #fff)',
          fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
          textAlign: 'center',
          fontSize: { xs: '0.75rem', sm: '0.875rem' },
          whiteSpace: 'normal',
          overflowWrap: 'anywhere',
          lineHeight: 1.45,
          maxWidth: 920,
        }}
      >
        <Box component="span" sx={{ display: { xs: 'inline', sm: 'none' } }}>
          {compact || PLATFORM_BANNER_FALLBACK_SHORT}
        </Box>
        <Box component="span" sx={{ display: { xs: 'none', sm: 'inline' } }}>
          {desktopLine || PLATFORM_BANNER_FALLBACK}
        </Box>
        {' '}
        <GameLearnMoreLink to={ABOUT_PROJECT_URL} agentAction="about-project">
          {ABOUT_PROJECT_LINK_LABEL}
        </GameLearnMoreLink>
      </Typography>

      <Box
        sx={{
          position: 'absolute',
          right: 8,
          top: '50%',
          transform: 'translateY(-50%)',
          display: 'flex',
          alignItems: 'center',
          gap: 0.75,
        }}
      >
        <ReportBugButton placement="banner" />
        <IconButton
          size="small"
          onClick={handleDismiss}
          sx={{
            color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.7))',
            '&:hover': {
              color: 'var(--game-text-primary, #fff)',
              bgcolor: 'color-mix(in srgb, var(--game-text-primary) 10%, transparent)',
            },
          }}
          aria-label="Dismiss banner"
        >
          <CloseIcon sx={{ fontSize: 18 }} />
        </IconButton>
      </Box>
    </Box>
  )
}
