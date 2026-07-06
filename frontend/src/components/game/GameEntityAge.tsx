import React, { useMemo } from 'react'
import NewIcon from '@mui/icons-material/FiberNew'
import TimeIcon from '@mui/icons-material/Schedule'
import { Box, Typography, type SxProps, type Theme } from '@mui/material'
import {
  formatEntityAgeFromOrigin,
  type EntityAgeTone,
  type ResolveEntityOriginInput,
} from '../../utils/entityAge'
import { GameTooltip } from './GameTooltip'

export interface GameEntityAgeProps extends ResolveEntityOriginInput {
  /** Shorthand when only one origin timestamp is known. */
  originAt?: string | Date | null
  /** Force tone; defaults to editorial when publicationDate is set. */
  tone?: EntityAgeTone
  showIcon?: boolean
  iconSize?: number
  sx?: SxProps<Theme>
}

/**
 * Discovery-card age caption (birthday-style for entities, editorial for published content).
 */
export function GameEntityAge({
  originAt,
  createdAt,
  publicationDate,
  uploadedAt,
  tone,
  showIcon = true,
  iconSize = 14,
  sx,
}: GameEntityAgeProps) {
  const formatted = useMemo(
    () =>
      formatEntityAgeFromOrigin(
        {
          createdAt: createdAt ?? originAt,
          publicationDate,
          uploadedAt,
        },
        { tone },
      ),
    [createdAt, originAt, publicationDate, uploadedAt, tone],
  )

  if (!formatted) return null

  const Icon = formatted.isNew ? NewIcon : TimeIcon
  const iconColor = formatted.isNew ? 'var(--game-success)' : undefined

  return (
    <GameTooltip title={formatted.absoluteTooltip} arrow placement="top">
      <Box
        component="span"
        sx={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: 0.5,
          color: formatted.isNew ? 'var(--game-success)' : 'var(--game-text-muted)',
          ...sx,
        }}
        data-game-component="entity-age"
      >
        {showIcon ? (
          <Icon sx={{ fontSize: iconSize, color: iconColor, opacity: formatted.isNew ? 1 : 0.7 }} />
        ) : null}
        <Typography
          component="span"
          variant="caption"
          sx={{
            fontSize: '0.7rem',
            fontWeight: formatted.isNew ? 600 : 400,
            color: 'inherit',
            lineHeight: 1.2,
          }}
        >
          {formatted.label}
        </Typography>
      </Box>
    </GameTooltip>
  )
}

export default GameEntityAge
