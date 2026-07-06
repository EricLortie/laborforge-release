import React from 'react'
import { Box, Typography, type SxProps, type Theme } from '@mui/material'
import { GameCard, type GameCardProps } from '../game'



export interface AuthenticatedSectionCardProps {
  /** DOM id forwarded to the underlying GameCard — lets consumers deep-link
   *  to a specific settings section via `#section-id`. */
  id?: string
  title?: string
  description?: string
  actions?: React.ReactNode
  children: React.ReactNode
  sx?: SxProps<Theme>
  cardProps?: Omit<GameCardProps, 'children' | 'sx'>
}

export function AuthenticatedSectionCard({
  id,
  title,
  description,
  actions,
  children,
  sx,
  cardProps,
}: AuthenticatedSectionCardProps) {
  return (
    <GameCard
      id={id}
      variant="default"
      size="md"
      glowIntensity="subtle"
      sx={sx}
      data-game-component="authenticated-section-card"
      {...cardProps}
    >
      {(title || description || actions) && (
        <Box
          sx={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'flex-start',
            gap: 2,
            mb: 2.5,
            flexWrap: 'wrap',
          }}
        >
          <Box sx={{ minWidth: 0, flex: 1 }}>
            {title ? (
              <Typography
                component="h2"
                variant="h6"
                sx={{
                  fontFamily: 'var(--game-font-heading)',
                  color: 'var(--game-text-primary)',
                  fontWeight: 700,
                  mb: description ? 0.5 : 0,
                }}
              >
                {title}
              </Typography>
            ) : null}
            {description ? (
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                {description}
              </Typography>
            ) : null}
          </Box>
          {actions ? <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>{actions}</Box> : null}
        </Box>
      )}
      {children}
    </GameCard>
  )
}

export default AuthenticatedSectionCard
