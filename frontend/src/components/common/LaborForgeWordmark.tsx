import React from 'react'
import { Box } from '@mui/material'
import { BetaBadge } from './BetaBadge'

/**
 * LaborForgeWordmark — the gradient "LaborForge" brand wordmark.
 *
 * Single source of truth so the landing header, the loading overlay, and any
 * future surface render the exact same mark. Themed entirely through GameTheme
 * `--game-*` vars so per-ecosystem brand overrides flow through. Renders as an
 * <a> when `href`/`onClick` is provided (header logo), otherwise static text
 * (loading popup).
 */

export type LaborForgeWordmarkSize = 'sm' | 'md' | 'lg' | 'xl'

const FONT_SIZES: Record<LaborForgeWordmarkSize, { xs: string; sm: string }> = {
  sm: { xs: '1rem', sm: '1.1rem' },
  md: { xs: '1.15rem', sm: '1.3rem' },
  lg: { xs: '1.4rem', sm: '1.7rem' },
  xl: { xs: '1.8rem', sm: '2.2rem' },
}

export interface LaborForgeWordmarkProps {
  /** Visual size preset. Default 'md'. */
  size?: LaborForgeWordmarkSize
  /** Render as an <a> to this href (adds the pointer affordance). Omit for static text. */
  href?: string
  /** Click handler (e.g. the header's smooth-scroll-to-top). */
  onClick?: (e: React.MouseEvent) => void
  /** Accessible label, e.g. "LaborForge home". */
  ariaLabel?: string
  /** Show the release-stage tag (e.g. "Beta") riding the wordmark. Default true;
   *  it self-hides once the platform leaves beta. Set false to suppress. */
  beta?: boolean
  /** MUI sx override (e.g. `mr: 'auto'` in the header, `mb` in the loading card). */
  sx?: any
}

export function LaborForgeWordmark({
  size = 'md',
  href,
  onClick,
  ariaLabel,
  beta = true,
  sx,
}: LaborForgeWordmarkProps) {
  const interactive = Boolean(href || onClick)
  return (
    // Relative wrapper carries layout (sx) and anchors the Beta corner tag; the
    // inner element stays the interactive/gradient wordmark.
    <Box sx={{ position: 'relative', display: 'inline-block', ...sx }}>
      <Box
        component={href ? 'a' : 'span'}
        {...(href ? { href } : {})}
        {...(onClick ? { onClick } : {})}
        {...(ariaLabel ? { 'aria-label': ariaLabel } : {})}
        data-game-component="laborforge-wordmark"
        sx={{
          display: 'inline-block',
          fontFamily: 'var(--game-font-display, "Orbitron", sans-serif)',
          fontWeight: 700,
          fontSize: FONT_SIZES[size],
          letterSpacing: '0.06em',
          lineHeight: 1.1,
          textDecoration: 'none',
          cursor: interactive ? 'pointer' : 'default',
          background: 'linear-gradient(135deg, #ffffff 0%, var(--game-primary, #00f0ff) 100%)',
          backgroundClip: 'text',
          WebkitBackgroundClip: 'text',
          color: 'transparent',
        }}
      >
        LaborForge
      </Box>
      {beta && <BetaBadge overlay />}
    </Box>
  )
}

export default LaborForgeWordmark
