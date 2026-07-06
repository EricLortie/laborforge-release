import DisconnectIcon from '@mui/icons-material/CallEnd'
import ChatIcon from '@mui/icons-material/Chat'
import VoiceIcon from '@mui/icons-material/GraphicEq'
import MicIcon from '@mui/icons-material/Mic'
import MicOffIcon from '@mui/icons-material/MicOff'
import {
  Box,
  IconButton,
  Paper,
  Stack,
  Typography
} from '@mui/material'
import { useVoiceSession } from '../../contexts/VoiceSessionContext'
import { getVoiceErrorDisplay } from '../../utils/voiceErrorDisplay'
import { GameChip, GameTooltip } from '../game'

interface PersistentVoiceBarProps {
  bottomOffset?: string | number
}

function getStatusLabel(connectionState: string, isProcessing: boolean, isSpeaking: boolean) {
  if (isSpeaking) return 'Speaking'
  if (isProcessing) return 'Processing'
  switch (connectionState) {
    case 'connected':
      return 'Connected'
    case 'connecting':
      return 'Connecting'
    case 'reconnecting':
      return 'Reconnecting'
    case 'error':
      return 'Error'
    default:
      return 'Disconnected'
  }
}

export function PersistentVoiceBar({ bottomOffset = 24 }: PersistentVoiceBarProps) {
  const voiceSession = useVoiceSession()

  if (!voiceSession.activeSession || voiceSession.isOnFullChatRoute) {
    return null
  }

  const { activeSession } = voiceSession
  const errorDisplay = getVoiceErrorDisplay(voiceSession.error)
  const statusLabel = getStatusLabel(
    voiceSession.connectionState,
    voiceSession.isProcessing,
    voiceSession.isSpeaking
  )
  const resolvedStatusLabel = errorDisplay?.kind === 'agent_unavailable' ? errorDisplay.label : statusLabel
  const previewText =
    voiceSession.response ||
    voiceSession.transcript ||
    errorDisplay?.message ||
    voiceSession.statusMessage ||
    (activeSession.backend === 'livekit'
      ? 'Live voice remains active while you browse.'
      : 'Voice session remains active while you browse.')

  return (
    <Paper
      elevation={8}
      sx={{
        position: 'fixed',
        left: { xs: 12, md: 'auto' },
        right: { xs: 12, md: 24 },
        bottom: bottomOffset,
        zIndex: (theme) => theme.zIndex.snackbar,
        width: { xs: 'auto', md: 420 },
        maxWidth: 'calc(100vw - 24px)',
        borderRadius: 3,
        border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
        background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.96))',
        color: 'var(--game-text-primary, #fff)',
        overflow: 'hidden',
      }}
    >
      <Box sx={{ px: 2, py: 1.5 }}>
        <Stack direction="row" spacing={1.25} alignItems="flex-start">
          <Box
            sx={{
              width: 40,
              height: 40,
              borderRadius: '50%',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              bgcolor: 'rgba(0, 240, 255, 0.12)',
              color: 'var(--game-primary, #00f0ff)',
              flexShrink: 0,
            }}
          >
            <VoiceIcon />
          </Box>

          <Box sx={{ minWidth: 0, flex: 1 }}>
            <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 0.5 }}>
              <Typography
                variant="body2"
                sx={{ fontWeight: 700, minWidth: 0 }}
                noWrap
              >
                {activeSession.agentName}
              </Typography>
              <GameChip
                size="small"
                            label={resolvedStatusLabel}
                sx={{
                  height: 22,
                              bgcolor:
                                errorDisplay?.tone === 'warning'
                                  ? 'rgba(245, 158, 11, 0.16)'
                                  : errorDisplay?.tone === 'error'
                                    ? 'rgba(255, 107, 107, 0.16)'
                                    : 'rgba(0, 240, 255, 0.12)',
                              color:
                                errorDisplay?.tone === 'warning'
                                  ? 'var(--game-warning, #f59e0b)'
                                  : errorDisplay?.tone === 'error'
                                    ? 'var(--game-error, #ff6b6b)'
                                    : 'var(--game-primary, #00f0ff)',
                }}
              />
            </Stack>
            <Typography
              variant="caption"
              sx={{
                display: 'block',
                color: 'var(--game-text-secondary, #a0aec0)',
                lineHeight: 1.45,
              }}
            >
              {previewText}
            </Typography>
          </Box>

          <Stack direction="row" spacing={0.5} alignItems="center">
            {activeSession.backend === 'livekit' ? (
              <GameTooltip title={voiceSession.isMuted ? 'Unmute' : 'Mute'}>
                <IconButton
                  size="small"
                  onClick={voiceSession.toggleMute}
                  sx={{ color: 'var(--game-text-primary, #fff)' }}
                >
                  {voiceSession.isMuted ? <MicOffIcon fontSize="small" /> : <MicIcon fontSize="small" />}
                </IconButton>
              </GameTooltip>
            ) : (
              <GameTooltip title={voiceSession.isRecording ? 'Stop talking' : 'Start talking'}>
                <IconButton
                  size="small"
                  onClick={() => {
                    if (voiceSession.connectionState === 'connected') {
                      void voiceSession.toggleRecording()
                    } else {
                      void voiceSession.retry()
                    }
                  }}
                  sx={{ color: 'var(--game-text-primary, #fff)' }}
                >
                  {voiceSession.isRecording ? <MicOffIcon fontSize="small" /> : <MicIcon fontSize="small" />}
                </IconButton>
              </GameTooltip>
            )}

            <GameTooltip title="Return to chat">
              <IconButton
                size="small"
                onClick={voiceSession.goToChat}
                sx={{ color: 'var(--game-primary, #00f0ff)' }}
              >
                <ChatIcon fontSize="small" />
              </IconButton>
            </GameTooltip>

            <GameTooltip title="Disconnect voice session">
              <IconButton
                size="small"
                onClick={() => {
                  void voiceSession.disconnect()
                }}
                sx={{ color: 'var(--game-error, #ff6b6b)' }}
              >
                <DisconnectIcon fontSize="small" />
              </IconButton>
            </GameTooltip>
          </Stack>
        </Stack>
      </Box>
    </Paper>
  )
}

export default PersistentVoiceBar
