import React from 'react'
import { Box, Typography, type SxProps, type Theme } from '@mui/material'
import { GameChip } from '../../game'
import { DISCOVERY_CARD_TOKENS } from '../cardThemeTokens'
import { resolveSummaryDisplay } from './summaryTextDedupe'

export { dedupeRepeatedParagraphs, normalizeParagraphForDedupe, resolveSummaryDisplay, textsSubstantiallyOverlap } from './summaryTextDedupe'

export interface SummaryAddendumProps {
  title?: string
  /** When false, body text only (no small-caps section label). */
  showTitle?: boolean
  oneLiner?: string | null
  summary?: string | null
  points?: string[]
  maxPoints?: number
  showEmptyState?: boolean
  emptyLabel?: string
  /** `boxed` (default) draws the info panel; `plain` renders text only (no bg/border/padding). */
  variant?: 'boxed' | 'plain'
  /** Max lines for the summary body before truncation. Default 3. */
  lineClamp?: number
  sx?: SxProps<Theme>
}

export function SummaryAddendum({
  title = 'Summary',
  showTitle = true,
  oneLiner,
  summary,
  points = [],
  maxPoints = 2,
  showEmptyState = false,
  emptyLabel = 'No summary yet',
  variant = 'boxed',
  lineClamp = 3,
  sx,
}: SummaryAddendumProps) {
  const { oneLiner: cleanOneLiner, summary: summaryRemainder } = resolveSummaryDisplay(oneLiner, summary)
  const visiblePoints = points.filter(Boolean).slice(0, maxPoints)
  const hasContent =
    cleanOneLiner.length > 0 ||
    summaryRemainder.length > 0 ||
    visiblePoints.length > 0

  if (!hasContent && !showEmptyState) {
    return null
  }

  const boxSx =
    variant === 'plain'
      ? { ...sx }
      : {
          p: 1,
          mb: 1.5,
          borderRadius: 1.25,
          bgcolor: DISCOVERY_CARD_TOKENS.infoBg,
          border: `1px solid ${DISCOVERY_CARD_TOKENS.infoBorder}`,
          ...sx,
        }

  return (
    <Box sx={boxSx}>
      {showTitle && (
        <Typography
          variant="caption"
          sx={{
            display: 'block',
            mb: 0.5,
            color: 'var(--game-text-muted)',
            fontSize: '0.65rem',
            textTransform: 'uppercase',
            letterSpacing: '0.08em',
            fontWeight: 700,
          }}
        >
          {title}
        </Typography>
      )}

      {!hasContent && showEmptyState && (
        <GameChip
          label={emptyLabel}
          size="small"
          sx={{
            height: 20,
            fontSize: '0.64rem',
            color: 'var(--game-text-muted)',
            bgcolor: DISCOVERY_CARD_TOKENS.panelBg,
            border: `1px solid ${DISCOVERY_CARD_TOKENS.panelBorder}`,
            '& .MuiChip-label': { px: 0.9 },
          }}
        />
      )}

      {cleanOneLiner && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-primary)',
            fontSize: '0.82rem',
            lineHeight: 1.45,
            mb: summaryRemainder || visiblePoints.length ? 0.75 : 0,
          }}
        >
          {cleanOneLiner}
        </Typography>
      )}

      {summaryRemainder && (
        <Typography
          variant="body2"
          title={summaryRemainder}
          sx={{
            color: 'var(--game-text-secondary)',
            fontSize: '0.8rem',
            lineHeight: 1.45,
            mb: visiblePoints.length ? 0.75 : 0,
            display: '-webkit-box',
            WebkitLineClamp: lineClamp,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
          }}
        >
          {summaryRemainder}
        </Typography>
      )}

      {visiblePoints.length > 0 && (
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
          {visiblePoints.map((point) => (
            <GameChip
              key={point}
              label={point}
              size="small"
              sx={{
                height: 21,
                fontSize: '0.66rem',
                color: 'var(--game-primary)',
                bgcolor: DISCOVERY_CARD_TOKENS.infoBg,
                border: `1px solid ${DISCOVERY_CARD_TOKENS.infoBorder}`,
                '& .MuiChip-label': { px: 0.9 },
              }}
            />
          ))}
        </Box>
      )}
    </Box>
  )
}

export default SummaryAddendum
