import type { SxProps, Theme } from '@mui/material'

/**
 * In-card section titles on public ecosystem overview (distinct from main tab chrome).
 * Tune here for future customize / theme hooks.
 */
export const ecosystemDetailSectionTitleSx: SxProps<Theme> = {
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.8125rem',
  fontWeight: 600,
  color: 'var(--game-text-secondary)',
  letterSpacing: '0.02em',
  textTransform: 'none',
  mb: 1.5,
  pl: 1.125,
  borderLeft: '3px solid color-mix(in srgb, var(--game-primary) 50%, transparent)',
  lineHeight: 1.35,
  display: 'block',
}

/** Section heading with leading icon (Capabilities, Meet the team, etc.) */
export const ecosystemDetailSectionInlineTitleSx: SxProps<Theme> = {
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.8125rem',
  fontWeight: 600,
  color: 'var(--game-text-secondary)',
  letterSpacing: '0.02em',
  textTransform: 'none',
  display: 'flex',
  alignItems: 'center',
  gap: 0.75,
  lineHeight: 1.35,
}
