import React, { useRef, useState } from 'react'
import CheckIcon from '@mui/icons-material/Check'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import MicIcon from '@mui/icons-material/Mic'
import RealtimeIcon from '@mui/icons-material/Podcasts'
import TouchIcon from '@mui/icons-material/TouchApp'
import {
  Box,
  ClickAwayListener,
  Paper,
  Popper,
  Typography,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import type { VoiceInputPreference } from './GameVoiceSettings'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameTooltip } from '../game'

/**
 * GameVoiceModeSwitcher Component
 *
 * Compact mode switcher for quick voice mode selection.
 * Shows as a dropdown or segmented control near the voice input.
 *
 * Phase 4: Advanced Modes
 */

/** Props for GameVoiceModeSwitcher */
export interface GameVoiceModeSwitcherProps {
  /** Current selected mode */
  mode: VoiceInputPreference
  /** Called when mode changes */
  onModeChange: (mode: VoiceInputPreference) => void
  /** Available modes */
  availableModes?: VoiceInputPreference[]
  /** Whether realtime mode is available */
  realtimeAvailable?: boolean
  /** Disabled state */
  disabled?: boolean
  /** Size variant */
  size?: 'sm' | 'md'
  /** Variant: dropdown or segmented */
  variant?: 'dropdown' | 'segmented'
}

/** Mode configuration */
interface ModeConfig {
  mode: VoiceInputPreference
  icon: React.ReactNode
  label: string
  shortLabel: string
  description: string
}

const MODES: ModeConfig[] = [
  {
    mode: 'push-to-talk',
    icon: <TouchIcon />,
    label: 'Push to Talk',
    shortLabel: 'PTT',
    description: 'Hold to record',
  },
  {
    mode: 'click-to-send',
    icon: <MicIcon />,
    label: 'Click to Send',
    shortLabel: 'Click',
    description: 'Record then send',
  },
  {
    mode: 'realtime',
    icon: <RealtimeIcon />,
    label: 'Realtime',
    shortLabel: 'Live',
    description: 'Natural conversation',
  },
]

const DropdownTrigger = styled(motion.button, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'sm' | 'md'; $disabled: boolean }>(
  ({ $size, $disabled }) => ({
    display: 'flex',
    alignItems: 'center',
    gap: 4,
    padding: $size === 'sm' ? '4px 8px' : '6px 12px',
    backgroundColor: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
    border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
    borderRadius: '6px',
    color: 'var(--game-text-secondary, #a0aec0)',
    cursor: $disabled ? 'not-allowed' : 'pointer',
    opacity: $disabled ? 0.5 : 1,
    fontFamily: 'var(--game-font-body)',
    fontSize: $size === 'sm' ? '0.7rem' : '0.75rem',
    transition: 'all 0.2s ease',

    '&:hover': {
      ...(!$disabled && {
        borderColor: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
        backgroundColor: 'var(--game-surface-light, rgba(50, 61, 79, 0.8))',
      }),
    },

    '& .MuiSvgIcon-root': {
      fontSize: $size === 'sm' ? 14 : 16,
    },
  })
)

const DropdownPaper = styled(Paper)({
  backgroundColor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.98))',
  border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
  borderRadius: '8px',
  overflow: 'hidden',
  minWidth: 160,
  marginTop: 4,
})

const DropdownItem = styled(motion.button, { shouldForwardProp: shouldForwardTransientProp })<{ $selected: boolean; $disabled: boolean }>(
  ({ $selected, $disabled }) => ({
    display: 'flex',
    alignItems: 'center',
    width: '100%',
    gap: 10,
    padding: '10px 12px',
    backgroundColor: $selected
      ? 'rgba(0, 240, 255, 0.1)'
      : 'transparent',
    border: 'none',
    color: $selected
      ? 'var(--game-primary, #00f0ff)'
      : 'var(--game-text-secondary, #a0aec0)',
    cursor: $disabled ? 'not-allowed' : 'pointer',
    opacity: $disabled ? 0.5 : 1,
    fontFamily: 'var(--game-font-body)',
    textAlign: 'left',
    transition: 'all 0.15s ease',

    '&:hover': {
      ...(!$disabled && {
        backgroundColor: 'rgba(0, 240, 255, 0.05)',
      }),
    },

    '& .MuiSvgIcon-root': {
      fontSize: 18,
    },
  })
)

const ItemContent = styled(Box)({
  flex: 1,
})

const ItemLabel = styled(Typography)({
  fontSize: '0.85rem',
  fontWeight: 500,
})

const ItemDescription = styled(Typography)({
  fontSize: '0.7rem',
  color: 'var(--game-text-muted, #64748b)',
})

// Segmented control styles
const SegmentedContainer = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'sm' | 'md' }>(({ $size }) => ({
  display: 'flex',
  backgroundColor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  borderRadius: '8px',
  padding: 2,
  gap: 2,
}))

const SegmentButton = styled(motion.button)<{
  $selected: boolean
  $disabled: boolean
  $size: 'sm' | 'md'
}>(({ $selected, $disabled, $size }) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  gap: 4,
  padding: $size === 'sm' ? '4px 8px' : '6px 12px',
  backgroundColor: $selected
    ? 'var(--game-primary, #00f0ff)'
    : 'transparent',
  border: 'none',
  borderRadius: '6px',
  color: $selected
    ? '#000000'
    : 'var(--game-text-secondary, #a0aec0)',
  cursor: $disabled ? 'not-allowed' : 'pointer',
  opacity: $disabled ? 0.5 : 1,
  fontFamily: 'var(--game-font-body)',
  fontSize: $size === 'sm' ? '0.65rem' : '0.7rem',
  fontWeight: $selected ? 600 : 400,
  transition: 'all 0.2s ease',

  '&:hover': {
    ...(!$disabled && !$selected && {
      backgroundColor: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
    }),
  },

  '& .MuiSvgIcon-root': {
    fontSize: $size === 'sm' ? 12 : 14,
  },
}))

/**
 * GameVoiceModeSwitcher - Quick voice mode selector
 *
 * Can be displayed as a dropdown or segmented control.
 */
export function GameVoiceModeSwitcher({
  mode,
  onModeChange,
  availableModes = ['push-to-talk', 'click-to-send'],
  realtimeAvailable = false,
  disabled = false,
  size = 'md',
  variant = 'dropdown',
}: GameVoiceModeSwitcherProps) {
  const [isOpen, setIsOpen] = useState(false)
  const anchorRef = useRef<HTMLButtonElement>(null)

  // Get current mode config
  const currentMode = MODES.find((m) => m.mode === mode) || MODES[0]

  // Check if a mode is available
  const isModeAvailable = (m: VoiceInputPreference): boolean => {
    if (m === 'realtime') return realtimeAvailable
    return availableModes.includes(m)
  }

  // Handle mode selection
  const handleSelect = (selectedMode: VoiceInputPreference) => {
    if (!disabled && isModeAvailable(selectedMode)) {
      onModeChange(selectedMode)
      setIsOpen(false)
    }
  }

  // Render dropdown variant
  if (variant === 'dropdown') {
    return (
      <>
        <GameTooltip title="Voice input mode" placement="top">
          <DropdownTrigger
            ref={anchorRef}
            $size={size}
            $disabled={disabled}
            onClick={() => !disabled && setIsOpen(!isOpen)}
            whileHover={!disabled ? { scale: 1.02 } : {}}
            whileTap={!disabled ? { scale: 0.98 } : {}}
          >
            {currentMode.icon}
            <span>{currentMode.shortLabel}</span>
            <ExpandIcon
              sx={{
                fontSize: 14,
                transform: isOpen ? 'rotate(180deg)' : 'none',
                transition: 'transform 0.2s ease',
              }}
            />
          </DropdownTrigger>
        </GameTooltip>

        <Popper
          open={isOpen}
          anchorEl={anchorRef.current}
          placement="top-start"
          style={{ zIndex: 1300 }}
        >
          <ClickAwayListener onClickAway={() => setIsOpen(false)}>
            <DropdownPaper elevation={8}>
              <AnimatePresence>
                {MODES.map((modeConfig, index) => {
                  const available = isModeAvailable(modeConfig.mode)
                  const selected = mode === modeConfig.mode
                  return (
                    <DropdownItem
                      key={modeConfig.mode}
                      $selected={selected}
                      $disabled={!available}
                      onClick={() => handleSelect(modeConfig.mode)}
                      initial={{ opacity: 0, x: -10 }}
                      animate={{ opacity: 1, x: 0 }}
                      transition={{ delay: index * 0.05 }}
                    >
                      {modeConfig.icon}
                      <ItemContent>
                        <ItemLabel>{modeConfig.label}</ItemLabel>
                        <ItemDescription>
                          {!available ? 'Not available' : modeConfig.description}
                        </ItemDescription>
                      </ItemContent>
                      {selected && (
                        <CheckIcon
                          sx={{ fontSize: 16, color: 'var(--game-primary)' }}
                        />
                      )}
                    </DropdownItem>
                  )
                })}
              </AnimatePresence>
            </DropdownPaper>
          </ClickAwayListener>
        </Popper>
      </>
    )
  }

  // Render segmented variant
  return (
    <SegmentedContainer $size={size}>
      {MODES.map((modeConfig) => {
        const available = isModeAvailable(modeConfig.mode)
        const selected = mode === modeConfig.mode
        return (
          <GameTooltip
            key={modeConfig.mode}
            title={!available ? 'Not available' : modeConfig.description}
            placement="top"
          >
            <SegmentButton
              $selected={selected}
              $disabled={!available || disabled}
              $size={size}
              onClick={() => handleSelect(modeConfig.mode)}
              whileHover={!disabled && available ? { scale: 1.02 } : {}}
              whileTap={!disabled && available ? { scale: 0.98 } : {}}
            >
              {modeConfig.icon}
              <span>{modeConfig.shortLabel}</span>
            </SegmentButton>
          </GameTooltip>
        )
      })}
    </SegmentedContainer>
  )
}

export default GameVoiceModeSwitcher
