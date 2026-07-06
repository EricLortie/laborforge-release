import React, { forwardRef } from 'react'
import {
  Box,
  TextField,
  TextFieldProps,
  Typography,
  styled
} from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameTextArea Component
 *
 * A video game-styled multi-line text input for longer content.
 * Features glow effects, character count, and game-themed styling.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameTextAreaSize = 'sm' | 'md' | 'lg'

export interface GameTextAreaProps extends Omit<TextFieldProps, 'size' | 'multiline'> {
  /** Size variant */
  size?: GameTextAreaSize
  /** Number of rows */
  rows?: number
  /** Minimum rows (for auto-resize) */
  minRows?: number
  /** Maximum rows (for auto-resize) */
  maxRows?: number
  /** Maximum character count */
  maxLength?: number
  /** Show character count */
  showCharCount?: boolean
  /** Custom glow color */
  glowColor?: string
  /** Resize behavior */
  resize?: 'none' | 'vertical' | 'horizontal' | 'both'

  // Agent accessibility props
  agentId?: string
  agentName?: string
}

// =============================================================================
// SIZE CONFIG
// =============================================================================

const sizeConfig = {
  sm: {
    fontSize: '0.85rem',
    padding: '10px 12px',
    borderRadius: '8px',
    minHeight: '80px',
  },
  md: {
    fontSize: '0.95rem',
    padding: '12px 14px',
    borderRadius: '10px',
    minHeight: '100px',
  },
  lg: {
    fontSize: '1.05rem',
    padding: '14px 16px',
    borderRadius: '12px',
    minHeight: '120px',
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledTextAreaProps {
  $size: GameTextAreaSize
  $glowColor: string
  $resize: string
}

const TextAreaWrapper = styled(Box)({
  position: 'relative',
  width: '100%',
})

const StyledTextField = styled(TextField, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledTextAreaProps>(({ $size, $glowColor, $resize }) => {
  const config = sizeConfig[$size]

  return {
    width: '100%',

    '& .MuiInputBase-root': {
      fontFamily: 'var(--game-font-body)',
      fontSize: config.fontSize,
      color: 'var(--game-text-primary)',
      backgroundColor: 'rgba(0, 0, 0, 0.3)',
      borderRadius: config.borderRadius,
      border: '1px solid rgba(255, 255, 255, 0.1)',
      minHeight: config.minHeight,
      transition: 'all var(--game-transition-fast) ease',
      alignItems: 'flex-start',

      '&:hover': {
        borderColor: 'rgba(255, 255, 255, 0.2)',
        backgroundColor: 'rgba(0, 0, 0, 0.35)',
      },

      '&.Mui-focused': {
        borderColor: $glowColor,
        boxShadow: `
          0 0 0 1px ${$glowColor}40,
          0 0 12px ${$glowColor}30,
          inset 0 0 8px ${$glowColor}10
        `,
        backgroundColor: 'rgba(0, 0, 0, 0.4)',
      },

      '&.Mui-error': {
        borderColor: 'var(--game-danger)',
        boxShadow: '0 0 8px rgba(var(--game-danger-rgb), 0.3)',
      },

      '&.Mui-disabled': {
        backgroundColor: 'rgba(0, 0, 0, 0.2)',
        borderColor: 'rgba(255, 255, 255, 0.05)',
        opacity: 0.6,
      },
    },

    '& .MuiInputBase-input': {
      padding: config.padding,
      resize: $resize,
      minHeight: `calc(${config.minHeight} - ${config.padding.split(' ')[0]} * 2)`,

      '&::placeholder': {
        color: 'var(--game-text-muted)',
        opacity: 0.7,
      },

      '&::-webkit-scrollbar': {
        width: '6px',
      },
      '&::-webkit-scrollbar-track': {
        background: 'rgba(0, 0, 0, 0.2)',
        borderRadius: '3px',
      },
      '&::-webkit-scrollbar-thumb': {
        background: `${$glowColor}40`,
        borderRadius: '3px',
        '&:hover': {
          background: `${$glowColor}60`,
        },
      },
    },

    '& .MuiOutlinedInput-notchedOutline': {
      border: 'none',
    },

    '& .MuiFormLabel-root': {
      fontFamily: 'var(--game-font-body)',
      color: 'var(--game-text-muted)',
      fontSize: config.fontSize,

      '&.Mui-focused': {
        color: $glowColor,
      },

      '&.Mui-error': {
        color: 'var(--game-danger)',
      },
    },

    '& .MuiFormHelperText-root': {
      fontFamily: 'var(--game-font-body)',
      fontSize: '0.75rem',
      color: 'var(--game-text-muted)',
      marginTop: '6px',

      '&.Mui-error': {
        color: 'var(--game-danger)',
      },
    },
  }
})

const CharCountWrapper = styled(Box)({
  display: 'flex',
  justifyContent: 'flex-end',
  marginTop: '4px',
})

const CharCount = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $nearLimit: boolean; $atLimit: boolean }>(
  ({ $nearLimit, $atLimit }) => ({
    fontFamily: 'var(--game-font-body)',
    fontSize: '0.7rem',
    color: $atLimit
      ? 'var(--game-danger)'
      : $nearLimit
        ? 'var(--game-warning, #f59e0b)'
        : 'var(--game-text-muted)',
    transition: 'color var(--game-transition-fast) ease',
  })
)

// =============================================================================
// COMPONENT
// =============================================================================

export const GameTextArea = forwardRef<HTMLDivElement, GameTextAreaProps>(
  function GameTextArea(
    {
      size = 'md',
      rows,
      minRows = 3,
      maxRows,
      maxLength,
      showCharCount = false,
      glowColor = 'var(--game-primary)',
      resize = 'vertical',
      value,
      onChange,
      agentId,
      agentName,
      ...props
    },
    ref
  ) {
    const charCount = typeof value === 'string' ? value.length : 0
    const nearLimit = maxLength ? charCount >= maxLength * 0.8 : false
    const atLimit = maxLength ? charCount >= maxLength : false

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'textarea',
      'data-size': size,
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
    }

    return (
      <TextAreaWrapper ref={ref}>
        <StyledTextField
          $size={size}
          $glowColor={glowColor}
          $resize={resize}
          multiline
          rows={rows}
          minRows={rows ? undefined : minRows}
          maxRows={rows ? undefined : maxRows}
          value={value}
          onChange={onChange}
          inputProps={{
            maxLength,
            ...agentDataAttrs,
          }}
          {...props}
        />
        {showCharCount && maxLength && (
          <CharCountWrapper>
            <CharCount $nearLimit={nearLimit} $atLimit={atLimit}>
              {charCount} / {maxLength}
            </CharCount>
          </CharCountWrapper>
        )}
      </TextAreaWrapper>
    )
  }
)

export default GameTextArea
