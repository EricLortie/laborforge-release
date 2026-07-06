import React, { useEffect, useState } from 'react'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import AvatarIcon from '@mui/icons-material/Face'
import VisualizerIcon from '@mui/icons-material/GraphicEq'
import InfoIcon from '@mui/icons-material/Info'
import KeyboardIcon from '@mui/icons-material/Keyboard'
import MicIcon from '@mui/icons-material/Mic'
import RealtimeIcon from '@mui/icons-material/Podcasts'
import SettingsIcon from '@mui/icons-material/Settings'
import TextIcon from '@mui/icons-material/TextFields'
import TouchIcon from '@mui/icons-material/TouchApp'
import {
  Box,
  Collapse,
  Divider,
  FormControlLabel,
  IconButton,
  Switch,
  Typography,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import { logger } from '../../utils/logger'
import { shouldForwardTransientProp } from '../../utils/styled'
import type { VoiceMode } from './useGameVoice'
import { GameTooltip } from '../game'

const settingsLog = logger.scope('useVoiceSettings')
/**
 * GameVoiceSettings Component
 *
 * Voice configuration panel for selecting modes, preferences, and shortcuts.
 *
 * Phase 4: Advanced Modes
 */

/** Voice input mode options */
export type VoiceInputPreference = 'push-to-talk' | 'click-to-send' | 'realtime'

/** Visual display preference */
export type VisualPreference = 'avatar' | 'visualizer' | 'minimal'

/** Voice settings state */
export interface VoiceSettings {
  /** Preferred input mode */
  inputMode: VoiceInputPreference
  /** Visual display preference */
  visualMode: VisualPreference
  /** Auto-connect voice when conversation starts */
  autoConnect: boolean
  /** Keyboard shortcut key for push-to-talk */
  pushToTalkKey: string
  /** Enable keyboard shortcuts */
  enableShortcuts: boolean
  /** Play sound on send */
  playSoundOnSend: boolean
  /** Show transcription in real-time */
  showLiveTranscription: boolean
}

/** Default voice settings */
export const DEFAULT_VOICE_SETTINGS: VoiceSettings = {
  inputMode: 'push-to-talk',
  visualMode: 'minimal',
  autoConnect: false,
  pushToTalkKey: ' ',
  enableShortcuts: true,
  playSoundOnSend: false,
  showLiveTranscription: true,
}

/** Props for GameVoiceSettings */
export interface GameVoiceSettingsProps {
  /** Current settings */
  settings: VoiceSettings
  /** Called when settings change */
  onSettingsChange: (settings: VoiceSettings) => void
  /** Available voice modes based on agent capability */
  availableModes?: VoiceInputPreference[]
  /** Whether realtime mode is available */
  realtimeAvailable?: boolean
  /** Whether avatar is available */
  avatarAvailable?: boolean
  /** Whether to show as expanded by default */
  defaultExpanded?: boolean
  /** Compact mode */
  compact?: boolean
}

const SettingsContainer = styled(Box)({
  backgroundColor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
  border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
  borderRadius: '12px',
  overflow: 'hidden',
})

const SettingsHeader = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  padding: '12px 16px',
  backgroundColor: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
  cursor: 'pointer',
  transition: 'background-color 0.2s ease',
  '&:hover': {
    backgroundColor: 'var(--game-surface-light, rgba(50, 61, 79, 0.6))',
  },
})

const SettingsTitle = styled(Typography)({
  display: 'flex',
  alignItems: 'center',
  gap: 8,
  fontSize: '0.9rem',
  fontWeight: 600,
  fontFamily: 'var(--game-font-heading)',
  color: 'var(--game-text-primary, #ffffff)',
})

const SettingsContent = styled(Box)({
  padding: '16px',
})

const Section = styled(Box)({
  marginBottom: 20,
  '&:last-child': {
    marginBottom: 0,
  },
})

const SectionTitle = styled(Typography)({
  fontSize: '0.75rem',
  fontWeight: 600,
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  color: 'var(--game-text-muted, #64748b)',
  marginBottom: 12,
  fontFamily: 'var(--game-font-body)',
})

const ModeSelector = styled(Box)({
  display: 'flex',
  gap: 8,
  flexWrap: 'wrap',
})

interface ModeButtonProps {
  $selected: boolean
  $disabled: boolean
}

const ModeButton = styled(motion.button, {
  shouldForwardProp: shouldForwardTransientProp,
})<ModeButtonProps>(({ $selected, $disabled }) => ({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  gap: 6,
  padding: '12px 16px',
  minWidth: 80,
  backgroundColor: $selected
    ? 'var(--game-primary, #00f0ff)'
    : 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
  border: `1px solid ${$selected ? 'var(--game-primary, #00f0ff)' : 'var(--game-border-subtle, rgba(0, 240, 255, 0.1))'}`,
  borderRadius: '8px',
  color: $selected ? '#000000' : 'var(--game-text-secondary, #a0aec0)',
  cursor: $disabled ? 'not-allowed' : 'pointer',
  opacity: $disabled ? 0.5 : 1,
  transition: 'all 0.2s ease',
  fontFamily: 'var(--game-font-body)',

  '&:hover': {
    ...(!$disabled && !$selected && {
      backgroundColor: 'var(--game-surface-light, rgba(50, 61, 79, 0.8))',
      borderColor: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
    }),
  },

  '& .MuiSvgIcon-root': {
    fontSize: 24,
  },
}))

const ModeLabel = styled(Typography)({
  fontSize: '0.7rem',
  fontWeight: 500,
  textAlign: 'center',
})

const SettingRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  padding: '8px 0',
})

const SettingLabel = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: 8,
})

const SettingText = styled(Typography)({
  fontSize: '0.85rem',
  color: 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-body)',
})

const SettingDescription = styled(Typography)({
  fontSize: '0.7rem',
  color: 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-body)',
})

const ShortcutKey = styled(Box)({
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  minWidth: 32,
  height: 24,
  padding: '0 8px',
  backgroundColor: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  borderRadius: '4px',
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-mono, monospace)',
  color: 'var(--game-text-secondary, #a0aec0)',
})

const StyledSwitch = styled(Switch)({
  '& .MuiSwitch-switchBase.Mui-checked': {
    color: 'var(--game-primary, #00f0ff)',
  },
  '& .MuiSwitch-switchBase.Mui-checked + .MuiSwitch-track': {
    backgroundColor: 'var(--game-primary, #00f0ff)',
  },
  '& .MuiSwitch-track': {
    backgroundColor: 'var(--game-surface-light, rgba(50, 61, 79, 0.8))',
  },
})

const StyledDivider = styled(Divider)({
  borderColor: 'var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  margin: '16px 0',
})

/** Voice mode configurations */
const VOICE_MODES: Array<{
  mode: VoiceInputPreference
  icon: React.ReactNode
  label: string
  description: string
}> = [
  {
    mode: 'push-to-talk',
    icon: <TouchIcon />,
    label: 'Push to Talk',
    description: 'Hold to record, release to send',
  },
  {
    mode: 'click-to-send',
    icon: <MicIcon />,
    label: 'Click to Send',
    description: 'Record, preview, then send',
  },
  {
    mode: 'realtime',
    icon: <RealtimeIcon />,
    label: 'Realtime',
    description: 'Natural conversation mode',
  },
]

/** Visual mode configurations */
const VISUAL_MODES: Array<{
  mode: VisualPreference
  icon: React.ReactNode
  label: string
}> = [
  { mode: 'avatar', icon: <AvatarIcon />, label: 'Avatar' },
  { mode: 'visualizer', icon: <VisualizerIcon />, label: 'Visualizer' },
  { mode: 'minimal', icon: <TextIcon />, label: 'Minimal' },
]

/**
 * GameVoiceSettings - Voice configuration panel
 *
 * Allows users to configure voice input mode, visual preferences,
 * and keyboard shortcuts.
 */
export function GameVoiceSettings({
  settings,
  onSettingsChange,
  availableModes = ['push-to-talk', 'click-to-send'],
  realtimeAvailable = false,
  avatarAvailable = true,
  defaultExpanded = false,
  compact = false,
}: GameVoiceSettingsProps) {
  const [isExpanded, setIsExpanded] = useState(defaultExpanded)

  // Update a single setting
  const updateSetting = <K extends keyof VoiceSettings>(
    key: K,
    value: VoiceSettings[K]
  ) => {
    onSettingsChange({
      ...settings,
      [key]: value,
    })
  }

  // Check if a mode is available
  const isModeAvailable = (mode: VoiceInputPreference): boolean => {
    if (mode === 'realtime') return realtimeAvailable
    return availableModes.includes(mode)
  }

  // Get display text for shortcut key
  const getShortcutKeyDisplay = (key: string): string => {
    if (key === ' ') return 'Space'
    return key.toUpperCase()
  }

  return (
    <SettingsContainer>
      {/* Header - clickable to expand/collapse */}
      <SettingsHeader onClick={() => setIsExpanded(!isExpanded)}>
        <SettingsTitle>
          <SettingsIcon sx={{ fontSize: 18, color: 'var(--game-primary)' }} />
          Voice Settings
        </SettingsTitle>
        <IconButton size="small" sx={{ color: 'var(--game-text-muted)' }}>
          {isExpanded ? <CollapseIcon /> : <ExpandIcon />}
        </IconButton>
      </SettingsHeader>

      {/* Content */}
      <Collapse in={isExpanded}>
        <SettingsContent>
          {/* Input Mode Selection */}
          <Section>
            <SectionTitle>Input Mode</SectionTitle>
            <ModeSelector>
              {VOICE_MODES.map(({ mode, icon, label, description }) => {
                const available = isModeAvailable(mode)
                const selected = settings.inputMode === mode
                return (
                  <GameTooltip
                    key={mode}
                    title={!available ? 'Not available for this agent' : description}
                    arrow
                  >
                    <ModeButton
                      $selected={selected}
                      $disabled={!available}
                      onClick={() => available && updateSetting('inputMode', mode)}
                      whileHover={available ? { scale: 1.02 } : {}}
                      whileTap={available ? { scale: 0.98 } : {}}
                    >
                      {icon}
                      <ModeLabel>{label}</ModeLabel>
                    </ModeButton>
                  </GameTooltip>
                )
              })}
            </ModeSelector>
          </Section>

          <StyledDivider />

          {/* Visual Mode Selection */}
          {!compact && (
            <>
              <Section>
                <SectionTitle>Visual Mode</SectionTitle>
                <ModeSelector>
                  {VISUAL_MODES.map(({ mode, icon, label }) => {
                    const available = mode !== 'avatar' || avatarAvailable
                    const selected = settings.visualMode === mode
                    return (
                      <GameTooltip
                        key={mode}
                        title={!available ? 'Avatar not configured for this agent' : ''}
                        arrow
                      >
                        <ModeButton
                          $selected={selected}
                          $disabled={!available}
                          onClick={() => available && updateSetting('visualMode', mode)}
                          whileHover={available ? { scale: 1.02 } : {}}
                          whileTap={available ? { scale: 0.98 } : {}}
                        >
                          {icon}
                          <ModeLabel>{label}</ModeLabel>
                        </ModeButton>
                      </GameTooltip>
                    )
                  })}
                </ModeSelector>
              </Section>

              <StyledDivider />
            </>
          )}

          {/* Keyboard Shortcuts */}
          <Section>
            <SectionTitle>Keyboard Shortcuts</SectionTitle>

            <SettingRow>
              <SettingLabel>
                <KeyboardIcon sx={{ fontSize: 18, color: 'var(--game-text-muted)' }} />
                <Box>
                  <SettingText>Enable Shortcuts</SettingText>
                  <SettingDescription>Use keyboard for voice control</SettingDescription>
                </Box>
              </SettingLabel>
              <StyledSwitch
                checked={settings.enableShortcuts}
                onChange={(e) => updateSetting('enableShortcuts', e.target.checked)}
                size="small"
              />
            </SettingRow>

            {settings.enableShortcuts && settings.inputMode === 'push-to-talk' && (
              <SettingRow>
                <SettingLabel>
                  <Box>
                    <SettingText>Push-to-Talk Key</SettingText>
                    <SettingDescription>Hold this key to record</SettingDescription>
                  </Box>
                </SettingLabel>
                <ShortcutKey>{getShortcutKeyDisplay(settings.pushToTalkKey)}</ShortcutKey>
              </SettingRow>
            )}
          </Section>

          <StyledDivider />

          {/* Additional Options */}
          <Section>
            <SectionTitle>Options</SectionTitle>

            <SettingRow>
              <SettingLabel>
                <Box>
                  <SettingText>Auto-connect</SettingText>
                  <SettingDescription>Connect voice when chat opens</SettingDescription>
                </Box>
              </SettingLabel>
              <StyledSwitch
                checked={settings.autoConnect}
                onChange={(e) => updateSetting('autoConnect', e.target.checked)}
                size="small"
              />
            </SettingRow>

            <SettingRow>
              <SettingLabel>
                <Box>
                  <SettingText>Live Transcription</SettingText>
                  <SettingDescription>Show speech as you talk</SettingDescription>
                </Box>
              </SettingLabel>
              <StyledSwitch
                checked={settings.showLiveTranscription}
                onChange={(e) => updateSetting('showLiveTranscription', e.target.checked)}
                size="small"
              />
            </SettingRow>
          </Section>
        </SettingsContent>
      </Collapse>
    </SettingsContainer>
  )
}

export default GameVoiceSettings

/**
 * Hook to persist voice settings in localStorage
 */
export function useVoiceSettings(ecosystemId?: number): [VoiceSettings, (settings: VoiceSettings) => void] {
  const storageKey = `voice_settings_${ecosystemId || 'default'}`

  const [settings, setSettingsState] = useState<VoiceSettings>(() => {
    try {
      const stored = localStorage.getItem(storageKey)
      if (stored) {
        return { ...DEFAULT_VOICE_SETTINGS, ...JSON.parse(stored) }
      }
    } catch (e) {
      settingsLog.warn('Failed to load settings:', e)
    }
    return DEFAULT_VOICE_SETTINGS
  })

  const setSettings = (newSettings: VoiceSettings) => {
    setSettingsState(newSettings)
    try {
      localStorage.setItem(storageKey, JSON.stringify(newSettings))
    } catch (e) {
      settingsLog.warn('Failed to save settings:', e)
    }
  }

  return [settings, setSettings]
}
