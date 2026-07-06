/**
 * @deprecated Landing no longer uses this callout — AI disclosure lives in the
 * sticky header. Kept for discover/ecosystem surfaces that may still import it.
 */
import React from 'react'
import { Typography } from '@mui/material'
import { DismissibleCallout } from '../common/DismissibleCallout'
import { PLATFORM_AI_DISCLOSURE } from './platformCopy'

export function PublicAiBuiltDisclosureCallout({
  statement,
}: {
  statement?: string | null
} = {}) {
  const seeded = statement?.trim()
  return (
    <DismissibleCallout
      storageKey="public-ai-built-disclosure"
      title="Transparency"
      severity="info"
      sx={{ mt: 2, maxWidth: 560 }}
    >
      <Typography variant="body2" sx={{ lineHeight: 1.7, fontWeight: 600, mb: seeded ? 1 : 0 }}>
        {PLATFORM_AI_DISCLOSURE}
      </Typography>
      {seeded ? (
        <Typography variant="body2" sx={{ lineHeight: 1.7 }}>
          {seeded}
        </Typography>
      ) : null}
    </DismissibleCallout>
  )
}
