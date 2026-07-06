import { useEffect, useMemo, useRef, useState } from 'react'
import AutoModeIcon from '@mui/icons-material/AutoMode'
import HearingIcon from '@mui/icons-material/Hearing'
import InsightsIcon from '@mui/icons-material/Insights'
import Mic from '@mui/icons-material/Mic'
import MicOff from '@mui/icons-material/MicOff'
import SettingsIcon from '@mui/icons-material/Settings'
import {
  Box,
  Collapse,
  Divider,
  FormControlLabel,
  IconButton,
  Paper,
  Stack,
  Switch,
  Typography
} from '@mui/material'
import { useLocation } from 'react-router-dom'
import { getConversationDetails } from '../../api'
import {
  useVoiceSession,
  type VoiceSessionRequest,
} from '../../contexts/VoiceSessionContext'
import type { VoiceSurface } from '../../contexts/VoiceSessionContext'
import { getVoiceErrorDisplay } from '../../utils/voiceErrorDisplay'
import { GameChip, GameTooltip } from '../game'

interface PersistentVoiceFooterProps {
  conversationId?: number
  conversationSlug?: string
  ecosystemId: number
  agentId: number
  agentName: string
  isPublicAgent?: boolean
  autoConnect?: boolean
  onExitVoice?: () => void
  onTranscriptMessage?: (text: string) => void
  onAgentMessage?: (text: string) => void
  onProcessingChange?: (isProcessing: boolean) => void
  onAudioElementChange?: (element: HTMLAudioElement | null) => void
  chatPath?: string
  surface?: VoiceSurface
}

export function PersistentVoiceFooter({
  conversationId,
  conversationSlug,
  ecosystemId,
  agentId,
  agentName,
  isPublicAgent = false,
  autoConnect = false,
  onExitVoice,
  onTranscriptMessage,
  onAgentMessage,
  onProcessingChange,
  onAudioElementChange,
  chatPath,
  surface = 'inline-footer',
}: PersistentVoiceFooterProps) {
  const location = useLocation()
  const voiceSession = useVoiceSession()
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [resolvedConversationId, setResolvedConversationId] = useState<number | null>(conversationId ?? null)
  const autoConnectAttemptRef = useRef<string | null>(null)
  const transcriptSeqRef = useRef(voiceSession.transcriptEvent.seq)
  const responseSeqRef = useRef(voiceSession.responseEvent.seq)
  const ttsStartSeqRef = useRef(voiceSession.ttsStartSeq)
  const ttsEndSeqRef = useRef(voiceSession.ttsEndSeq)

  useEffect(() => {
    if (typeof conversationId === 'number' && Number.isFinite(conversationId)) {
      setResolvedConversationId(conversationId)
      return
    }

    if (!conversationSlug) {
      setResolvedConversationId(null)
      return
    }

    let cancelled = false
    getConversationDetails(conversationSlug, { ecosystemId })
      .then((details) => {
        if (!cancelled) {
          setResolvedConversationId(details.id)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setResolvedConversationId(null)
        }
      })

    return () => {
      cancelled = true
    }
  }, [conversationId, conversationSlug, ecosystemId])

  const sessionRequest = useMemo<VoiceSessionRequest>(
    () => ({
      backend: 'websocket',
      agentId,
      agentName,
      conversationId: resolvedConversationId || 0,
      conversationSlug,
      ecosystemId,
      isPublic: isPublicAgent,
      chatPath: chatPath || `${location.pathname}${location.search}`,
      surface,
    }),
    [agentId, agentName, chatPath, ecosystemId, isPublicAgent, location.pathname, location.search, resolvedConversationId, surface]
  )

  const isActiveSession =
    Boolean(resolvedConversationId) && voiceSession.matchesSession(sessionRequest)

  useEffect(() => {
    if (!autoConnect || !resolvedConversationId) return
    const attemptKey = `${agentId}:${ecosystemId}:${resolvedConversationId}:${isPublicAgent ? 'public' : 'auth'}`
    if (autoConnectAttemptRef.current === attemptKey) return

    const alreadyAttached =
      isActiveSession ||
      voiceSession.activeSession?.conversationId === resolvedConversationId

    if (alreadyAttached && voiceSession.connectionState !== 'disconnected') {
      autoConnectAttemptRef.current = attemptKey
      return
    }

    autoConnectAttemptRef.current = attemptKey
    void voiceSession.startSession(sessionRequest)
  }, [
    agentId,
    autoConnect,
    ecosystemId,
    isActiveSession,
    isPublicAgent,
    resolvedConversationId,
    sessionRequest,
    voiceSession,
  ])

  useEffect(() => {
    transcriptSeqRef.current = voiceSession.transcriptEvent.seq
    responseSeqRef.current = voiceSession.responseEvent.seq
    ttsStartSeqRef.current = voiceSession.ttsStartSeq
    ttsEndSeqRef.current = voiceSession.ttsEndSeq
  }, [isActiveSession])

  useEffect(() => {
    if (!isActiveSession) return
    onProcessingChange?.(voiceSession.isProcessing)
  }, [isActiveSession, onProcessingChange, voiceSession.isProcessing])

  useEffect(() => {
    if (!isActiveSession) return
    onAudioElementChange?.(voiceSession.audioElement)
  }, [isActiveSession, onAudioElementChange, voiceSession.audioElement])

  useEffect(() => {
    if (!isActiveSession) return
    const event = voiceSession.transcriptEvent
    if (event.seq === transcriptSeqRef.current) return
    transcriptSeqRef.current = event.seq
    onTranscriptMessage?.(event.text)
  }, [isActiveSession, onTranscriptMessage, voiceSession.transcriptEvent])

  useEffect(() => {
    if (!isActiveSession) return
    const event = voiceSession.responseEvent
    if (event.seq === responseSeqRef.current) return
    responseSeqRef.current = event.seq
    onAgentMessage?.(event.text)
  }, [isActiveSession, onAgentMessage, voiceSession.responseEvent])

  useEffect(() => {
    if (!isActiveSession) return
    if (voiceSession.ttsStartSeq === ttsStartSeqRef.current) return
    ttsStartSeqRef.current = voiceSession.ttsStartSeq
    onAgentMessage?.('')
  }, [isActiveSession, onAgentMessage, voiceSession.ttsStartSeq])

  useEffect(() => {
    if (!isActiveSession) return
    if (voiceSession.ttsEndSeq === ttsEndSeqRef.current) return
    ttsEndSeqRef.current = voiceSession.ttsEndSeq
    onAgentMessage?.('\u0000')
  }, [isActiveSession, onAgentMessage, voiceSession.ttsEndSeq])

  const handleConnect = async () => {
    if (!resolvedConversationId) return
    await voiceSession.startSession(sessionRequest)
  }

  const connectionState = isActiveSession ? voiceSession.connectionState : 'disconnected'
  const canRecord = isActiveSession && connectionState === 'connected'
  const errorDisplay = isActiveSession ? getVoiceErrorDisplay(voiceSession.error) : null
  const showPreview = isActiveSession && (voiceSession.transcript || voiceSession.response || voiceSession.statusMessage || errorDisplay?.message)
  const chipLabel = errorDisplay?.kind === 'agent_unavailable' ? errorDisplay.label : connectionState
  const chipColor =
    errorDisplay?.tone === 'warning'
      ? 'warning'
      : errorDisplay?.tone === 'error'
        ? 'error'
        : connectionState === 'connected'
          ? 'success'
          : connectionState === 'error'
            ? 'error'
            : 'default'

  return (
    <Box>
      <Collapse in={settingsOpen} unmountOnExit>
        <Paper sx={{ p: 2, mb: 1 }}>
          <Stack spacing={1.5}>
            <Typography variant="subtitle2">Persistent voice session</Typography>
            <Typography variant="body2" color="text.secondary">
              Voice stays attached to this conversation while you move around the shell. Use the mini-player to return to chat or disconnect from another page.
            </Typography>
            <Divider />
            <FormControlLabel
              control={<Switch checked disabled />}
              label="Persistent navigation-safe voice"
            />
          </Stack>
        </Paper>
      </Collapse>

      <Paper
        sx={{
          p: 1.5,
          borderRadius: 2,
          border: '1px solid',
          borderColor: 'divider',
        }}
      >
        <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between">
          <Box sx={{ minWidth: 0, flex: 1 }}>
            <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 0.5 }}>
              <Typography variant="body2" fontWeight={700} noWrap>
                {agentName}
              </Typography>
              <GameChip
                size="small"
                label={chipLabel}
                color={chipColor}
              />
            </Stack>
            {showPreview && (
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }} noWrap>
                {voiceSession.response || voiceSession.transcript || errorDisplay?.message || voiceSession.statusMessage}
              </Typography>
            )}
          </Box>

          <Stack direction="row" spacing={0.25} alignItems="center">
            <GameTooltip title="Voice status">
              <span>
                <IconButton size="small" disabled>
                  {voiceSession.isProcessing ? <InsightsIcon fontSize="small" /> : <HearingIcon fontSize="small" />}
                </IconButton>
              </span>
            </GameTooltip>

            <GameTooltip title={settingsOpen ? 'Hide voice details' : 'Show voice details'}>
              <IconButton size="small" onClick={() => setSettingsOpen((prev) => !prev)}>
                <SettingsIcon fontSize="small" />
              </IconButton>
            </GameTooltip>

            <GameTooltip title={canRecord ? (voiceSession.isRecording ? 'Stop talking' : 'Start talking') : 'Connect voice'}>
              <span>
                <IconButton
                  size="small"
                  color={voiceSession.isRecording ? 'error' : 'primary'}
                  disabled={!resolvedConversationId}
                  onClick={() => {
                    if (!isActiveSession || connectionState === 'disconnected' || connectionState === 'error') {
                      void handleConnect()
                      return
                    }
                    void voiceSession.toggleRecording()
                  }}
                >
                  {voiceSession.isRecording ? <MicOff fontSize="small" /> : <Mic fontSize="small" />}
                </IconButton>
              </span>
            </GameTooltip>

            <GameTooltip title="Return to chat page">
              <IconButton size="small" onClick={voiceSession.goToChat}>
                <AutoModeIcon fontSize="small" />
              </IconButton>
            </GameTooltip>

            <GameTooltip title="Exit voice">
              <IconButton
                size="small"
                onClick={() => {
                  void voiceSession.disconnect()
                  onExitVoice?.()
                }}
              >
                <MicOff fontSize="small" />
              </IconButton>
            </GameTooltip>
          </Stack>
        </Stack>
      </Paper>
      {!resolvedConversationId && (
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.75, px: 0.5 }}>
          Resolving conversation for voice session…
        </Typography>
      )}
    </Box>
  )
}

export default PersistentVoiceFooter
