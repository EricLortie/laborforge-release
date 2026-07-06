import React from 'react'
import { Container, Typography } from '@mui/material'

import type { SectionIntro as SectionIntroData } from '../../../lib/pages/types'

/**
 * Centered title + lead paragraph that introduces a landing section band.
 *
 * Extracted from the repeated intro markup in the old LandingPage. The old
 * bands had small per-band differences (only the ecosystems intro set
 * lineHeight; container/subheading bottom margins varied) — those are exposed
 * as props so each band renders byte-identically to before, not normalised.
 */
export interface SectionIntroProps {
  intro: SectionIntroData
  /** Container bottom margin (spacing units). Omit for no margin. */
  containerMb?: number
  /** Subheading max width (px). */
  subheadingMaxWidth?: number
  /** Subheading bottom margin (spacing units). Omit for none. */
  subheadingMb?: number
  /** Subheading line height. Omit to inherit. */
  subheadingLineHeight?: number
}

export function SectionIntro({
  intro,
  containerMb,
  subheadingMaxWidth = 640,
  subheadingMb,
  subheadingLineHeight,
}: SectionIntroProps) {
  return (
    <Container maxWidth="lg" sx={containerMb == null ? undefined : { mb: containerMb }}>
      <Typography
        variant="h3"
        sx={{
          textAlign: 'center',
          fontWeight: 700,
          mb: 2,
          fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
          color: 'var(--game-text-primary, #fff)',
          letterSpacing: '0.05em',
        }}
      >
        {intro.heading}
      </Typography>
      {intro.subheading && (
        <Typography
          sx={{
            textAlign: 'center',
            color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.72))',
            maxWidth: subheadingMaxWidth,
            mx: 'auto',
            ...(subheadingMb == null ? {} : { mb: subheadingMb }),
            ...(subheadingLineHeight == null ? {} : { lineHeight: subheadingLineHeight }),
            fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
          }}
        >
          {intro.subheading}
        </Typography>
      )}
    </Container>
  )
}

export default SectionIntro
