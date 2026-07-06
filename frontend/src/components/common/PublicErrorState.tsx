import React, { useMemo } from 'react'
import {
  Box,
  Typography
} from '@mui/material'
import { GameAlert, GameButton, GameCard } from '../game'
import {
  getPublicResourceError,
  type PublicResourceLabel,
} from '../../utils/publicApiErrors'


export type PublicErrorAction = {
  key: string
  label: string
  onClick: () => void
  variant?: 'text' | 'outlined' | 'contained'
  color?: 'inherit' | 'primary' | 'secondary' | 'success' | 'error' | 'info' | 'warning'
  startIcon?: React.ReactNode
}

export type PublicErrorStateProps = {
  title?: string
  message?: string
  error?: unknown
  resourceLabel?: PublicResourceLabel
  actions?: PublicErrorAction[]
  severity?: 'error' | 'warning' | 'info'
}

function getGameButtonVariant(action: PublicErrorAction): React.ComponentProps<typeof GameButton>['variant'] {
  if (action.color === 'error') return 'danger'
  if (action.color === 'success') return 'success'
  if (action.variant === 'contained') return 'primary'
  if (action.variant === 'text') return 'ghost'
  return 'secondary'
}

function getGlowColor(severity: PublicErrorStateProps['severity']) {
  if (severity === 'warning') return 'var(--game-warning)'
  if (severity === 'info') return 'var(--game-info)'
  return 'var(--game-danger)'
}

/**
 * PublicErrorState
 *
 * A reusable error panel for public /discover surfaces:
 * - Consistent headline + description
 * - Optional action buttons (Retry, Browse ecosystems, Sign in, etc.)
 */
export function PublicErrorState({
  title: titleProp,
  message: messageProp,
  error,
  resourceLabel = 'page',
  actions = [],
  severity = 'error',
}: PublicErrorStateProps) {
  const derived = useMemo(() => {
    if (error) return getPublicResourceError(error, resourceLabel)
    return null
  }, [error, resourceLabel])

  const title = titleProp ?? derived?.title ?? 'Unable to load'
  const message = messageProp ?? derived?.message ?? 'Something went wrong. Please try again.'

  const glowColor = getGlowColor(severity)

  return (
    <GameCard
      variant="outlined"
      size="lg"
      glowIntensity="subtle"
      glowColor={glowColor}
      disableAnimations
      sx={{
        borderColor: `color-mix(in srgb, ${glowColor} 42%, var(--game-border-subtle))`,
        background: 'color-mix(in srgb, var(--game-surface-medium) 92%, transparent)',
      }}
    >
      <GameAlert
        severity={severity}
        title={title}
        sx={{
          mb: actions.length ? 2 : 0,
        }}
      >
        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
          {message}
        </Typography>
      </GameAlert>

      {actions.length > 0 && (
        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          {actions.map((a) => (
            <GameButton
              key={a.key}
              variant={getGameButtonVariant(a)}
              size="sm"
              onClick={a.onClick}
              startIcon={a.startIcon}
            >
              {a.label}
            </GameButton>
          ))}
        </Box>
      )}
    </GameCard>
  )
}


