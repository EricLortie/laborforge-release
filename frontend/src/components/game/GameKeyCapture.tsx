import React, { useState, useCallback } from 'react'
import { Box, Stack, Typography, styled } from '@mui/material'

import { GameChip } from './GameChip'
import { GameButton } from './GameButton'
import { comboFromEvent, comboLabel } from '../../hotkeys/keys'

/**
 * GameKeyCapture — capture a keyboard shortcut by pressing it.
 *
 * Focus the field and press a combo; it records the normalized combo string
 * (the `keys` grammar from the hotkey system). Modifier-only presses are
 * ignored until a non-modifier key lands. Reuses GameTheme primitives.
 */

export interface GameKeyCaptureProps {
  value: string
  onChange: (combo: string) => void
  disabled?: boolean
  placeholder?: string
  hasError?: boolean
}

const CaptureSurface = styled(Box, {
  shouldForwardProp: (prop) => prop !== '$capturing' && prop !== '$hasError',
})<{ $capturing: boolean; $hasError: boolean }>(({ $capturing, $hasError }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: 8,
  minHeight: 40,
  padding: '6px 12px',
  borderRadius: 8,
  cursor: 'pointer',
  outline: 'none',
  background: 'var(--game-surface-medium)',
  border: `1px solid ${
    $hasError
      ? 'var(--game-danger, #ff5470)'
      : $capturing
        ? 'var(--game-primary, #00f0ff)'
        : 'var(--game-border-subtle)'
  }`,
  transition: 'border-color 120ms ease',
}))

// Tokens we never accept as a standalone shortcut "key".
const MODIFIER_KEYS = new Set(['control', 'shift', 'alt', 'meta', 'os', 'capslock'])

export const GameKeyCapture: React.FC<GameKeyCaptureProps> = ({
  value,
  onChange,
  disabled = false,
  placeholder = 'Press keys to set a shortcut…',
  hasError = false,
}) => {
  const [capturing, setCapturing] = useState(false)

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (disabled) return
      e.preventDefault()
      e.stopPropagation()
      const key = (e.key || '').toLowerCase()
      // Ignore modifier-only presses; wait for a real key.
      if (MODIFIER_KEYS.has(key)) return
      if (key === 'escape') {
        setCapturing(false)
        ;(e.target as HTMLElement).blur()
        return
      }
      const combo = comboFromEvent(e.nativeEvent)
      if (combo) onChange(combo)
    },
    [disabled, onChange],
  )

  return (
    <Stack direction="row" gap={1} alignItems="center">
      <CaptureSurface
        tabIndex={disabled ? -1 : 0}
        role="textbox"
        aria-label="Keyboard shortcut capture"
        $capturing={capturing}
        $hasError={hasError}
        onKeyDown={handleKeyDown}
        onFocus={() => setCapturing(true)}
        onBlur={() => setCapturing(false)}
        data-game-component="key-capture"
        sx={{ flex: 1 }}
      >
        {value ? (
          <Stack direction="row" gap={0.5} alignItems="center" flexWrap="wrap">
            {comboLabel(value)
              .replace(/\+/g, ' ')
              .split(' ')
              .filter(Boolean)
              .map((t, i) => (
                <GameChip key={`${t}-${i}`} label={t} color="primary" variant="soft" size="sm" />
              ))}
          </Stack>
        ) : (
          <Typography
            sx={{
              fontFamily: 'var(--game-font-body)',
              fontSize: '0.85rem',
              color: 'var(--game-text-muted)',
              fontStyle: 'italic',
            }}
          >
            {capturing ? 'Listening… press a combo' : placeholder}
          </Typography>
        )}
      </CaptureSurface>
      {value && !disabled && (
        <GameButton
          variant="ghost"
          size="sm"
          onClick={() => onChange('')}
          aria-label="Clear shortcut"
        >
          Clear
        </GameButton>
      )}
    </Stack>
  )
}

export default GameKeyCapture
