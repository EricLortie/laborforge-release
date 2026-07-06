import React from 'react'
import { Box } from '@mui/material'
import { IS_BETA, RELEASE_LABEL } from '../../constants/release'

/**
 * BetaBadge — a small "Beta" maturity tag. Renders nothing once the platform
 * leaves beta (driven by RELEASE_STAGE), so call sites don't need their own
 * gating. See docs/RELEASE_STAGE.md.
 *
 * - `overlay`: absolutely-positioned corner tag (for riding a wordmark/logo).
 *   The parent must be `position: relative`.
 * - default: an inline pill (footers, headers, panels).
 */
export interface BetaBadgeProps {
  overlay?: boolean
  /** Override the visibility gate (e.g. always show in a style guide). */
  force?: boolean
  sx?: any
}

export function BetaBadge({ overlay = false, force = false, sx }: BetaBadgeProps) {
  if (!IS_BETA && !force) return null
  return (
    <Box
      component="span"
      data-game-component="beta-badge"
      sx={{
        display: 'inline-block',
        fontFamily: 'var(--game-font-display, "Orbitron", sans-serif)',
        fontWeight: 700,
        fontSize: overlay ? '0.5em' : '0.62rem',
        lineHeight: 1.2,
        letterSpacing: '0.14em',
        textTransform: 'uppercase',
        color: '#0b0e13',
        background: 'var(--game-warning, #f0b000)',
        borderRadius: '4px',
        padding: overlay ? '1px 4px' : '2px 6px',
        WebkitTextFillColor: '#0b0e13', // defeat any inherited gradient text-fill
        ...(overlay
          ? { position: 'absolute', top: '-0.5em', right: '-1.4em', pointerEvents: 'none' }
          : {}),
        ...sx,
      }}
    >
      {RELEASE_LABEL}
    </Box>
  )
}

export default BetaBadge
