import React from 'react'
import { Box, Typography } from '@mui/material'
import { GameButton, GameCard } from '../game'
import type { PublicErrorAction } from './PublicErrorState'

export type PublicEmptyStateProps = {
  title: string
  message?: string
  actions?: PublicErrorAction[]
  icon?: React.ReactNode
}

function getGameButtonVariant(action: PublicErrorAction): React.ComponentProps<typeof GameButton>['variant'] {
  if (action.color === 'error') return 'danger'
  if (action.color === 'success') return 'success'
  if (action.variant === 'contained') return 'primary'
  if (action.variant === 'text') return 'ghost'
  return 'secondary'
}

export function PublicEmptyState({
  title,
  message,
  actions = [],
  icon,
}: PublicEmptyStateProps) {
  return (
    <GameCard
      variant="default"
      size="lg"
      disableAnimations
      sx={{
        p: { xs: 3, sm: 4 },
        textAlign: 'center',
        background: 'color-mix(in srgb, var(--game-surface-medium) 92%, transparent)',
      }}
    >
      {icon && (
        <Box
          sx={{
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            mb: 1.5,
            width: 48,
            height: 48,
            borderRadius: 'var(--game-radius-sm)',
            color: 'var(--game-primary)',
            bgcolor: 'color-mix(in srgb, var(--game-primary) 12%, transparent)',
            border: '1px solid color-mix(in srgb, var(--game-primary) 24%, transparent)',
          }}
        >
          {icon}
        </Box>
      )}
      <Typography
        variant="h6"
        sx={{
          color: 'var(--game-text-primary)',
          fontFamily: 'var(--game-font-heading)',
          fontWeight: 900,
          mb: message ? 0.75 : 0,
        }}
      >
        {title}
      </Typography>
      {message && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-secondary)',
            maxWidth: 560,
            mx: 'auto',
          }}
        >
          {message}
        </Typography>
      )}
      {actions.length > 0 && (
        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', justifyContent: 'center', mt: 2 }}>
          {actions.map((action) => (
            <GameButton
              key={action.key}
              variant={getGameButtonVariant(action)}
              size="sm"
              onClick={action.onClick}
              startIcon={action.startIcon}
            >
              {action.label}
            </GameButton>
          ))}
        </Box>
      )}
    </GameCard>
  )
}

export default PublicEmptyState
