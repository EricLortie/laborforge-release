import SettingsIcon from '@mui/icons-material/Settings'
import { Box, IconButton } from '@mui/material'
import React from 'react'
import type { ChatMode } from '../chat/ChatModeSelector'
import ChatModeSelector from '../chat/ChatModeSelector'
import { GameVoiceModeSwitcher } from '../game-chat/GameVoiceModeSwitcher'
import OperatingModeSelector from '../game-chat/OperatingModeSelector'
import type { ChatSessionHUD } from '../../types/chatSessionHud'
import type { VoiceModeType } from '../../hooks/useVoiceCapability'
import { GameTooltip } from '../game'

export interface ChatSessionControlsProps {
  hud: ChatSessionHUD | null
  conversationSlug?: string | null
  conversationId?: number | null
  /** Presentation mode (text vs avatar family) */
  chatMode?: ChatMode
  onChatModeChange?: (mode: ChatMode) => void
  avatarEnabled?: boolean
  wireframeEnabled?: boolean
  visualizerEnabled?: boolean
  podcastEnabled?: boolean
  /** Voice */
  voiceEnabled?: boolean
  voicePreferenceMode?: 'push-to-talk' | 'click-to-send'
  onVoicePreferenceChange?: (mode: 'push-to-talk' | 'click-to-send') => void
  realtimeAvailable?: boolean
  voiceDisabled?: boolean
  onVoiceSettingsOpen?: () => void
  disabled?: boolean
  compact?: boolean
}

/**
 * Capability-gated control strip: presentation, operating mode, voice.
 */
export function ChatSessionControls({
  hud,
  conversationSlug,
  conversationId,
  chatMode,
  onChatModeChange,
  avatarEnabled = false,
  wireframeEnabled = false,
  visualizerEnabled = false,
  podcastEnabled = false,
  voiceEnabled = false,
  voicePreferenceMode = 'push-to-talk',
  onVoicePreferenceChange,
  realtimeAvailable = false,
  voiceDisabled = false,
  onVoiceSettingsOpen,
  disabled = false,
  compact = false,
}: ChatSessionControlsProps) {
  const caps = hud?.capabilities
  const slug = conversationSlug || (conversationId ? String(conversationId) : undefined)

  const showPresentation =
    caps?.show_presentation_modes && chatMode != null && onChatModeChange
  const showOperating = caps?.show_operating_modes && slug
  const showVoice = (caps?.show_voice_controls || voiceEnabled) && onVoicePreferenceChange

  if (!showPresentation && !showOperating && !showVoice) {
    return null
  }

  return (
    <Box
      data-testid="chat-session-controls"
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: compact ? 0.5 : 1,
        flexWrap: 'wrap',
      }}
    >
      {showPresentation && (
        <ChatModeSelector
          currentMode={chatMode!}
          onModeChange={onChatModeChange!}
          avatarEnabled={avatarEnabled}
          wireframeEnabled={wireframeEnabled}
          visualizerEnabled={visualizerEnabled}
          podcastEnabled={podcastEnabled}
          size={compact ? 'small' : 'medium'}
          disabled={disabled}
        />
      )}

      {showOperating && (
        <OperatingModeSelector conversationSlug={slug!} disabled={disabled} />
      )}

      {showVoice && (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.25 }}>
          <GameVoiceModeSwitcher
            mode={voicePreferenceMode}
            onModeChange={onVoicePreferenceChange}
            availableModes={['push-to-talk', 'click-to-send']}
            realtimeAvailable={realtimeAvailable}
            disabled={voiceDisabled || disabled}
            size="sm"
            variant="dropdown"
          />
          {onVoiceSettingsOpen && (
            <GameTooltip title="Voice settings">
              <IconButton
                size="small"
                onClick={onVoiceSettingsOpen}
                disabled={disabled}
                aria-label="Voice settings"
                sx={{ color: 'var(--game-primary)' }}
              >
                <SettingsIcon fontSize="small" />
              </IconButton>
            </GameTooltip>
          )}
        </Box>
      )}
    </Box>
  )
}

export default ChatSessionControls
