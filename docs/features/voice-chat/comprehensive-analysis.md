# LaborForge Voice Chat System - Comprehensive Analysis
Generated: 2025-09-13T09:34:02.957733
================================================================================

## Executive Summary

This document contains a comprehensive analysis of the LaborForge voice chat system.
The system implements real-time voice chat using LaborForge agents with ElevenLabs TTS/STT.

### Current Status
- ✅ Frontend infrastructure complete
- ✅ WebSocket communication working
- ✅ Authentication and session management
- ❌ ElevenLabs STT API integration (400 Bad Request)
- ❌ Agent integration gap
- ❌ Audio format pipeline issues

## System Architecture Overview

```
Frontend (React + WebSocket)
    ↓
WebSocket API (/api/elevenlabs/realtime)
    ↓
Voice Chat Service
    ↓
ElevenLabs STT API ← ❌ BROKEN
    ↓
Agent Processing ← ❌ NOT INTEGRATED
    ↓
ElevenLabs TTS API
    ↓
Audio Response to Frontend
```

## Frontend Components

### frontend\src\components\voice\VoiceChatModal.tsx
**Size:** 1730 bytes | **Lines:** 72 | **Modified:** 2025-09-12T22:18:07.927236

```
import React from 'react';
import RealtimeVoiceChatModal from './RealtimeVoiceChatModal';

interface VoiceChatModalProps {
  open: boolean;
  onClose: () => void;
  onVoiceMessage?: (message: string) => void;
  conversationId?: number;
  ecosystemId?: number;
  agentId?: number;
  hasMicrophonePermission?: boolean;
  voiceSettings?: {
    provider: string;
    voiceModel: string;
    autoPlay: boolean;
    audioQuality: 'low' | 'medium' | 'high';
    vadThreshold: number;
    maxDuration: number;
    playbackSpeed: number;
    volume: number;
    enableVAD: boolean;
    enableNoiseSuppression: boolean;
    enableEchoCancellation: boolean;
  };
}

const VoiceChatModal: React.FC<VoiceChatModalProps> = ({
  open,
  onClose,
  onVoiceMessage,
  conversationId,
  ecosystemId = 1,
  agentId = 1,
  hasMicrophonePermission = true,
  voiceSettings = {
    provider: 'elevenlabs',
    voiceModel: 'eleven_multilingual_v2',
    autoPlay: true,
    audioQuality: 'high',
    vadThreshold: 0.3,
    maxDuration: 30000,
    playbackSpeed: 1.0,
    volume: 1.0,
    enableVAD: true,
    enableNoiseSuppression: true,
    enableEchoCancellation: true
  }
}) => {
  // Convert old voice settings to new format
  const realtimeVoiceSettings = {
    voiceId: 'Rachel', // Default voice
    modelId: voiceSettings.voiceModel,
    stability: 0.5,
    similarity_boost: 0.75,
    style: 0.0,
    use_speaker_boost: true
  };

  // Use the new real-time voice chat modal
  return (
    <RealtimeVoiceChatModal
      open={open}
      onClose={onClose}
      conversationId={conversationId || 0}
      ecosystemId={ecosystemId}
      agentId={agentId}
      voiceSettings={realtimeVoiceSettings}
    />
  );
};

export default VoiceChatModal;
```

### frontend\src\components\voice\RealtimeVoiceChatModal.tsx
**Size:** 20464 bytes | **Lines:** 622 | **Modified:** 2025-09-12T22:18:08.079698

```
import React, { useState, useRef, useEffect, useCallback } from 'react';
import {
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  Button,
  Box,
  Typography,
  IconButton,
  Chip,
  CircularProgress,
  Alert,
  useTheme,
  Paper,
  Divider,
  Switch,
  FormControlLabel,
  Slider,
  Tooltip,
  Fade,
  Badge,
  LinearProgress
} from '@mui/material';
import {
  Mic as MicIcon,
  MicOff as MicOffIcon,
  VolumeUp as VolumeUpIcon,
  Settings as SettingsIcon,
  Close as CloseIcon,
  Error as ErrorIcon,
  PlayArrow as PlayIcon,
  Stop as StopIcon,
  Headset as HeadsetIcon,
  CheckCircle as CheckCircleIcon,
  Refresh as RefreshIcon,
  VolumeOff as VolumeOffIcon,
  RecordVoiceOver as RecordVoiceOverIcon,
  AudioFile as MicSelectIcon
} from '@mui/icons-material';
import RealtimeVoiceChatService, { VoiceChatConfig, VoiceChatState } from '../../services/realtimeVoiceChatService';
import { useSession } from '../SessionManager';

interface RealtimeVoiceChatModalProps {
  open: boolean;
  onClose: () => void;
  conversationId: number;
  ecosystemId: number;
  agentId: number;
  voiceSettings?: {
    voiceId: string;
    modelId: string;
    stability: number;
    similarity_boost: number;
    style?: number;
    use_speaker_boost?: boolean;
  };
}

export default function RealtimeVoiceChatModal({
  open,
  onClose,
  conversationId,
  ecosystemId,
  agentId,
  voiceSettings = {
    voiceId: 'Rachel',
    modelId: 'eleven_multilingual_v2',
    stability: 0.5,
    similarity_boost: 0.75,
    style: 0.0,
    use_speaker_boost: true
  }
}: RealtimeVoiceChatModalProps) {
  const theme = useTheme();
  const { user } = useSession();
  const token = localStorage.getItem('access_token');
  const voiceServiceRef = useRef<RealtimeVoiceChatService | null>(null);
  const [state, setState] = useState<VoiceChatState>({
    isConnected: false,
    isConnecting: false,
    isProcessing: false,
    isUserSpeaking: false,
    isAgentSpeaking: false,
    sessionId: null,
    error: null,
    audioLevel: 0,
    isVoiceActive: false
  });

  const [transcript, setTranscript] = useState<string>('');
  const [agentResponse, setAgentResponse] = useState<string>('');
  const [showSettings, setShowSettings] = useState(false);
  const [availableMicrophones, setAvailableMicrophones] = useState<MediaDeviceInfo[]>([]);
  const [selectedMicrophone, setSelectedMicrophone] = useState<string>('');
  const [showMicrophoneSelector, setShowMicrophoneSelector] = useState(false);
  const [customVoiceSettings, setCustomVoiceSettings] = useState(voiceSettings);

  // Initialize voice service
  useEffect(() => {
    if (!voiceServiceRef.current) {
      voiceServiceRef.current = new RealtimeVoiceChatService();
    }

    return () => {
      if (voiceServiceRef.current) {
        voiceServiceRef.current.disconnect();
      }
    };
  }, []);

  // Connect when modal opens
  useEffect(() => {
    if (open && token && !state.isConnected && !state.isConnecting) {
      connectToVoiceChat();
    }
  }, [open, token]);

  // Load available microphones when modal opens
  useEffect(() => {
    if (open && voiceServiceRef.current) {
      loadAvailableMicrophones();
    }
  }, [open]);

  const loadAvailableMicrophones = async () => {
    if (voiceServiceRef.current) {
      try {
        const mics = await voiceServiceRef.current.getAvailableMicrophones();
        setAvailableMicrophones(mics);
        // Set default microphone if none selected
        if (!selectedMicrophone && mics.length > 0) {
          setSelectedMicrophone(mics[0].deviceId);
        }
      } catch (error) {
        console.error('Error loading microphones:', error);
      }
    }
  };

  const connectToVoiceChat = useCallback(async () => {
    if (!voiceServiceRef.current || !token) return;

    try {
      setState(prev => ({ ...prev, isConnecting: true, error: null }));

      await voiceServiceRef.current.connect(
        ecosystemId,
        conversationId,
        token,
        {
          onConnectionEstablished: (sessionId) => {
            console.log('✅ WebSocket connection established, sessionId:', sessionId);
            setState(prev => ({ ...prev, isConnected: true, isConnecting: false, sessionId }));
            console.log('🎤 Calling startVoiceSession...');
            // Small delay to ensure WebSocket is fully ready
            setTimeout(() => {
              startVoiceSession();
            }, 100);
          },
          onConnectionClosed: () => {
            setState(prev => ({ ...prev, isConnected: false, isConnecting: false, sessionId: null }));
          },
          onUserStartedSpeaking: () => {
            setState(prev => ({ ...prev, isUserSpeaking: true }));
          },
          onUserStoppedSpeaking: () => {
            setState(prev => ({ ...prev, isUserSpeaking: false }));
          },
          onAgentStartedSpeaking: () => {
            setState(prev => ({ ...prev, isAgentSpeaking: true }));
          },
          onAgentStoppedSpeaking: () => {
            setState(prev => ({ ...prev, isAgentSpeaking: false }));
          },
          onAudioLevel: (level) => {
            setState(prev => ({ ...prev, audioLevel: level }));
          },
          onVoiceActivity: (isActive) => {
            setState(prev => ({ ...prev, isVoiceActive: isActive }));
          },
          onError: (error) => {
            setState(prev => ({ ...prev, error, isConnecting: false, isProcessing: false }));
          },
          onTranscript: (transcript) => {
            setTranscript(transcript);
          },
          onAgentResponse: (response) => {
            setAgentResponse(response);
          }
        }
      );
    } catch (error) {
      console.error('Failed to connect to voice chat:', error);
      setState(prev => ({ 
        ...prev, 
        error: 'Failed to connect to voice chat', 
        isConnecting: false 
      }));
    }
  }, [ecosystemId, conversationId, token]);

  const startVoiceSession = useCallback(async () => {
    if (!voiceServiceRef.current) {
      console.log('❌ Cannot start voice session - service not ready');
      return;
    }
    
    // Check WebSocket connection directly instead of state
    if (!voiceServiceRef.current.ws || voiceServiceRef.current.ws.readyState !== WebSocket.OPEN) {
      console.log('❌ Cannot start voice session - WebSocket not ready, state:', voiceServiceRef.current.ws?.readyState);
      return;
    }

    try {
      console.log('🎤 Starting voice session...');
      const config: VoiceChatConfig = {
        agentId,
        voiceId: customVoiceSettings.voiceId,
        modelId: customVoiceSettings.modelId,
        voiceSettings: {
          stability: customVoiceSettings.stability,
          similarity_boost: customVoiceSettings.similarity_boost,
          style: customVoiceSettings.style,
          use_speaker_boost: customVoiceSettings.use_speaker_boost
        }
      };

      console.log('🎤 Sending start_conversation message:', config);
      await voiceServiceRef.current.startSession(config);
      console.log('✅ Voice session start message sent');
    } catch (error) {
      console.error('❌ Failed to start voice session:', error);
      setState(prev => ({ ...prev, error: 'Failed to start voice session' }));
    }
  }, [agentId, customVoiceSettings, state.isConnected]);

  const handleStartRecording = useCallback(async () => {
    if (!voiceServiceRef.current || state.isProcessing) return;

    try {
      await voiceServiceRef.current.startRecording(selectedMicrophone);
    } catch (error) {
      console.error('Failed to start recording:', error);
      setState(prev => ({ ...prev, error: 'Failed to start recording' }));
    }
  }, [state.isProcessing, selectedMicrophone]);

  const handleStopRecording = useCallback(async () => {
    if (!voiceServiceRef.current) return;

    try {
      await voiceServiceRef.current.stopRecording();
    } catch (error) {
      console.error('Failed to stop recording:', error);
      setState(prev => ({ ...prev, error: 'Failed to stop recording' }));
    }
  }, []);

  const handleDisconnect = useCallback(async () => {
    if (voiceServiceRef.current) {
      await voiceServiceRef.current.disconnect();
    }
  }, []);

  const handleClose = useCallback(async () => {
    await handleDisconnect();
    setTranscript('');
    setAgentResponse('');
    setState({
      isConnected: false,
      isConnecting: false,
      isProcessing: false,
      isUserSpeaking: false,
      isAgentSpeaking: false,
      sessionId: null,
      error: null,
      audioLevel: 0,
      isVoiceActive: false
    });
    onClose();
  }, [handleDisconnect, onClose]);

  const getStatusColor = () => {
    if (state.error) return theme.palette.error.main;
    if (state.isConnected) return theme.palette.success.main;
    if (state.isConnecting) return theme.palette.warning.main;
    return theme.palette.grey[500];
  };

  const getStatusText = () => {
    if (state.error) return 'Error';
    if (state.isConnecting) return 'Connecting...';
    if (state.isConnected) return 'Connected';
    return 'Disconnected';
  };

  return (
    <Dialog
      open={open}
      onClose={handleClose}
      maxWidth="md"
      fullWidth
      PaperProps={{
        sx: {
          borderRadius: 2,
          background: theme.palette.background.paper,
          minHeight: '500px'
        }
      }}
    >
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <RecordVoiceOverIcon color="primary" />
          <Typography variant="h6">Real-time Voice Chat</Typography>
          <Chip 
            label="REAL-TIME" 
            size="small" 
            color="primary" 
            variant="outlined"
          />
        </Box>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Chip
            icon={<CheckCircleIcon />}
            label={getStatusText()}
            size="small"
            sx={{ 
              color: getStatusColor(),
              borderColor: getStatusColor(),
              '& .MuiChip-icon': { color: getStatusColor() }
            }}
          />
          <IconButton onClick={() => setShowSettings(!showSettings)}>
            <SettingsIcon />
          </IconButton>
          <IconButton onClick={handleClose}>
            <CloseIcon />
          </IconButton>
        </Box>
      </DialogTitle>

      {/* Microphone Selection */}
      <Box sx={{ px: 3, py: 1, borderBottom: 1, borderColor: 'divider' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <MicSelectIcon fontSize="small" />
          <Typography variant="body2" color="text.secondary">
            Microphone:
          </Typography>
          <Chip
            label={availableMicrophones.find(mic => mic.deviceId === selectedMicrophone)?.label || 'Default'}
            size="small"
            variant="outlined"
            onClick={() => setShowMicrophoneSelector(!showMicrophoneSelector)}
            icon={<MicSelectIcon />}
            clickable
          />
        </Box>
        
        {showMicrophoneSelector && (
          <Fade in={showMicrophoneSelector}>
            <Box sx={{ mt: 1 }}>
              {availableMicrophones.map((mic) => (
                <Box
                  key={mic.deviceId}
                  sx={{
                    p: 1,
                    cursor: 'pointer',
                    borderRadius: 1,
                    backgroundColor: selectedMicrophone === mic.deviceId ? 'action.selected' : 'transparent',
                    '&:hover': { backgroundColor: 'action.hover' }
                  }}
                  onClick={() => {
                    setSelectedMicrophone(mic.deviceId);
                    setShowMicrophoneSelector(false);
                  }}
                >
                  <Typography variant="body2">
                    {mic.label || `Microphone ${mic.deviceId.slice(0, 8)}`}
                  </Typography>
                </Box>
              ))}
            </Box>
          </Fade>
        )}
      </Box>

      <DialogContent sx={{ p: 3 }}>
        {state.error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {state.error}
          </Alert>
        )}

        {state.isConnecting && (
          <Box sx={{ mb: 2 }}>
            <LinearProgress />
            <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
              Connecting to voice chat...
            </Typography>
          </Box>
        )}

        {/* Voice Activity Indicator */}
        <Paper 
          elevation={1} 
          sx={{ 
            p: 3, 
            mb: 3, 
            textAlign: 'center',
            background: state.isVoiceActive ? theme.palette.primary.light : theme.palette.background.default,
            transition: 'background-color 0.3s ease'
          }}
        >
          <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2 }}>
            <Badge
              overlap="circular"
              anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
              badgeContent={
                <Box
                  sx={{
                    width: 20,
                    height: 20,
                    borderRadius: '50%',
                    background: state.isVoiceActive ? theme.palette.success.main : theme.palette.grey[400],
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center'
                  }}
                >
                  <VolumeUpIcon sx={{ fontSize: 12, color: 'white' }} />
                </Box>
              }
            >
              <Box
                sx={{
                  width: 80,
                  height: 80,
                  borderRadius: '50%',
                  background: state.isUserSpeaking 
                    ? theme.palette.error.main 
                    : state.isAgentSpeaking 
                    ? theme.palette.success.main 
                    : theme.palette.grey[300],
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  transition: 'all 0.3s ease',
                  transform: state.isVoiceActive ? 'scale(1.1)' : 'scale(1)',
                  boxShadow: state.isVoiceActive 
                    ? `0 0 20px ${theme.palette.primary.main}40`
                    : 'none'
                }}
              >
                {state.isUserSpeaking ? (
                  <MicIcon sx={{ fontSize: 40, color: 'white' }} />
                ) : state.isAgentSpeaking ? (
                  <VolumeUpIcon sx={{ fontSize: 40, color: 'white' }} />
                ) : (
                  <HeadsetIcon sx={{ fontSize: 40, color: theme.palette.text.secondary }} />
                )}
              </Box>
            </Badge>

            <Typography variant="h6" color="text.primary">
              {state.isUserSpeaking 
                ? 'Listening...' 
                : state.isAgentSpeaking 
                ? 'Agent Speaking...' 
                : state.isProcessing 
                ? 'Processing...' 
                : 'Ready to Chat'}
            </Typography>

            <Typography variant="body2" color="text.secondary">
              Audio Level: {Math.round(state.audioLevel * 100)}%
            </Typography>

            {/* Audio Level Visualization */}
            <Box sx={{ width: '100%', maxWidth: 200 }}>
              <LinearProgress
                variant="determinate"
                value={state.audioLevel * 100}
                sx={{
                  height: 8,
                  borderRadius: 4,
                  '& .MuiLinearProgress-bar': {
                    borderRadius: 4,
                    background: state.isVoiceActive 
                      ? `linear-gradient(90deg, ${theme.palette.success.main}, ${theme.palette.warning.main}, ${theme.palette.error.main})`
                      : theme.palette.primary.main
                  }
                }}
              />
            </Box>
          </Box>
        </Paper>

        {/* Transcript and Response Display */}
        {(transcript || agentResponse) && (
          <Paper elevation={1} sx={{ p: 2, mb: 2 }}>
            {transcript && (
              <Box sx={{ mb: agentResponse ? 2 : 0 }}>
                <Typography variant="subtitle2" color="primary" gutterBottom>
                  You said:
                </Typography>
                <Typography variant="body1">{transcript}</Typography>
              </Box>
            )}
            
            {agentResponse && (
              <Box>
                <Typography variant="subtitle2" color="secondary" gutterBottom>
                  Agent responded:
                </Typography>
                <Typography variant="body1">{agentResponse}</Typography>
              </Box>
            )}
          </Paper>
        )}

        {/* Settings Panel */}
        {showSettings && (
          <Fade in={showSettings}>
            <Paper elevation={1} sx={{ p: 2, mb: 2 }}>
              <Typography variant="h6" gutterBottom>
                Voice Settings
              </Typography>
              
              <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                <Box>
                  <Typography variant="body2" gutterBottom>
                    Stability: {customVoiceSettings.stability}
                  </Typography>
                  <Slider
                    value={customVoiceSettings.stability}
                    onChange={(_, value) => setCustomVoiceSettings(prev => ({ 
                      ...prev, 
                      stability: value as number 
                    }))}
                    min={0}
                    max={1}
                    step={0.1}
                    marks={[
                      { value: 0, label: 'Variable' },
                      { value: 1, label: 'Stable' }
                    ]}
                  />
                </Box>

                <Box>
                  <Typography variant="body2" gutterBottom>
                    Similarity Boost: {customVoiceSettings.similarity_boost}
                  </Typography>
                  <Slider
                    value={customVoiceSettings.similarity_boost}
                    onChange={(_, value) => setCustomVoiceSettings(prev => ({ 
                      ...prev, 
                      similarity_boost: value as number 
                    }))}
                    min={0}
                    max={1}
                    step={0.1}
                    marks={[
                      { value: 0, label: 'Different' },
                      { value: 1, label: 'Similar' }
                    ]}
                  />
                </Box>

                <FormControlLabel
                  control={
                    <Switch
                      checked={customVoiceSettings.use_speaker_boost || false}
                      onChange={(e) => setCustomVoiceSettings(prev => ({ 
                        ...prev, 
                        use_speaker_boost: e.target.checked 
                      }))}
                    />
                  }
                  label="Speaker Boost"
                />
              </Box>
            </Paper>
          </Fade>
        )}
      </DialogContent>

      <DialogActions sx={{ p: 3, pt: 0 }}>
        <Box sx={{ display: 'flex', gap: 2, width: '100%' }}>
          <Button
            variant="outlined"
            onClick={handleDisconnect}
            disabled={!state.isConnected}
            startIcon={<StopIcon />}
          >
            Disconnect
          </Button>

          <Box sx={{ flexGrow: 1 }} />

          <Button
            variant="contained"
            onClick={state.isUserSpeaking ? handleStopRecording : handleStartRecording}
            disabled={!state.isConnected || state.isProcessing}
            startIcon={
              state.isUserSpeaking ? (
                <StopIcon />
              ) : (
                <MicIcon />
              )
            }
            color={state.isUserSpeaking ? 'error' : 'primary'}
            sx={{ minWidth: 140 }}
          >
            {state.isUserSpeaking ? 'Stop Recording' : 'Start Recording'}
          </Button>
        </Box>
      </DialogActions>
    </Dialog>
  );
}

```

### frontend\src\components\voice\RealTimeVoiceChat.tsx
**Size:** 13685 bytes | **Lines:** 468 | **Modified:** 2025-09-12T11:28:21.419203

```
/**
 * RealTimeVoiceChat Component
 * Modern real-time voice chat using ElevenLabs Real-time Conversation API
 */

import React, { useState, useCallback } from 'react'
import {
  Box,
  Typography,
  Paper,
  Button,
  IconButton,
  Chip,
  LinearProgress,
  Alert,
  Fade,
  Tooltip,
  Badge,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  TextField,
  FormControl,
  InputLabel,
  Select,
  MenuItem,
  Slider,
  Switch,
  FormControlLabel
} from '@mui/material'
import {
  Mic as MicIcon,
  MicOff as MicOffIcon,
  VolumeUp as VolumeUpIcon,
  VolumeOff as VolumeOffIcon,
  Stop as StopIcon,
  PlayArrow as PlayIcon,
  Pause as PauseIcon,
  Refresh as RefreshIcon,
  Close as CloseIcon,
  Settings as SettingsIcon,
  RecordVoiceOver as RecordVoiceOverIcon
} from '@mui/icons-material'
import { useElevenLabsRealTimeConversation } from '../../hooks/useElevenLabsRealTimeConversation'
import AudioWaveform from './AudioWaveform'

export interface RealTimeVoiceChatProps {
  conversationId: number
  agentId: number
  agentName: string
  onMessage?: (message: { type: 'user' | 'agent', content: string, timestamp: Date }) => void
  onError?: (error: string) => void
  onStatus?: (status: string) => void
  disabled?: boolean
  showTranscript?: boolean
  showStatus?: boolean
  compact?: boolean
}

export const RealTimeVoiceChat: React.FC<RealTimeVoiceChatProps> = ({
  conversationId,
  agentId,
  agentName,
  onMessage,
  onError,
  onStatus,
  disabled = false,
  showTranscript = true,
  showStatus = true,
  compact = false
}) => {
  const [isExpanded, setIsExpanded] = useState(!compact)
  const [showSettings, setShowSettings] = useState(false)
  const [voiceSettings, setVoiceSettings] = useState({
    voiceId: 'default',
    modelId: 'eleven_multilingual_v2',
    stability: 0.5,
    similarity_boost: 0.75,
    style: 0.0,
    use_speaker_boost: true
  })

  // ElevenLabs real-time conversation configuration
  const realTimeConfig = {
    voiceId: voiceSettings.voiceId,
    modelId: voiceSettings.modelId,
    voiceSettings: {
      stability: voiceSettings.stability,
      similarity_boost: voiceSettings.similarity_boost,
      style: voiceSettings.style,
      use_speaker_boost: voiceSettings.use_speaker_boost
    },
    agentConfig: {
      prompt: `You are ${agentName}, an AI assistant having a real-time voice conversation. Respond naturally and conversationally.`,
      language: 'en',
      response_delay: 0.5,
      interruption_threshold: 0.3
    }
  }

  const {
    isConnected,
    isConnecting,
    isUserSpeaking,
    isAgentSpeaking,
    connectionId,
    error,
    audioLevel,
    isVoiceActive,
    status,
    messages,
    startConversation,
    stopConversation,
    sendTextMessage,
    startAudioStreaming,
    stopAudioStreaming,
    clearMessages
  } = useElevenLabsRealTimeConversation(conversationId, realTimeConfig, {
    onMessage,
    onError,
    onStatus
  })

  const handleStartConversation = useCallback(async () => {
    if (disabled) return
    
    try {
      await startConversation()
      // Start audio streaming after connection is established
      setTimeout(() => {
        startAudioStreaming()
      }, 1000)
    } catch (error) {
      console.error('Failed to start conversation:', error)
      onError?.('Failed to start voice conversation')
    }
  }, [disabled, startConversation, startAudioStreaming, onError])

  const handleStopConversation = useCallback(async () => {
    try {
      await stopConversation()
      stopAudioStreaming()
    } catch (error) {
      console.error('Failed to stop conversation:', error)
      onError?.('Failed to stop voice conversation')
    }
  }, [stopConversation, stopAudioStreaming, onError])

  const getConnectionStatusColor = () => {
    if (isConnected) return 'success'
    if (isConnecting) return 'warning'
    if (error) return 'error'
    return 'default'
  }

  const getConnectionStatusText = () => {
    if (isConnected) return 'Connected'
    if (isConnecting) return 'Connecting...'
    if (error) return 'Error'
    return 'Disconnected'
  }

  const getRecordingButtonColor = () => {
    if (isUserSpeaking) return 'error'
    if (isConnected) return 'primary'
    return 'action'
  }

  if (compact) {
    return (
      <Paper 
        elevation={1} 
        sx={{ 
          p: 2, 
          display: 'flex', 
          alignItems: 'center', 
          gap: 2,
          bgcolor: 'background.paper'
        }}
      >
        {/* Connection Status */}
        <Badge 
          color={getConnectionStatusColor() as any} 
          variant="dot"
          overlap="circular"
        >
          <RecordVoiceOverIcon color="primary" />
        </Badge>

        {/* Status Text */}
        <Typography variant="body2" color="text.secondary" sx={{ flex: 1 }}>
          {getConnectionStatusText()}
        </Typography>

        {/* Quick Actions */}
        <Box sx={{ display: 'flex', gap: 1 }}>
          {!isConnected ? (
            <Button
              size="small"
              variant="contained"
              onClick={handleStartConversation}
              disabled={disabled || isConnecting}
              startIcon={<PlayIcon />}
            >
              Start
            </Button>
          ) : (
            <Button
              size="small"
              variant="outlined"
              onClick={handleStopConversation}
              disabled={disabled}
              startIcon={<StopIcon />}
            >
              Stop
            </Button>
          )}
        </Box>
      </Paper>
    )
  }

  return (
    <Paper elevation={2} sx={{ overflow: 'hidden' }}>
      {/* Header */}
      <Box
        sx={{
          p: 2,
          bgcolor: 'primary.main',
          color: 'primary.contrastText',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between'
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          <Badge 
            color={getConnectionStatusColor() as any} 
            variant="dot"
            overlap="circular"
          >
            <RecordVoiceOverIcon />
          </Badge>
          <Box>
            <Typography variant="h6" component="div">
              Real-time Voice Chat
            </Typography>
            <Typography variant="body2" sx={{ opacity: 0.8 }}>
              {getConnectionStatusText()}
            </Typography>
          </Box>
        </Box>

        <Box sx={{ display: 'flex', gap: 1 }}>
          <Tooltip title="Settings">
            <IconButton
              size="small"
              onClick={() => setShowSettings(true)}
              sx={{ color: 'inherit' }}
            >
              <SettingsIcon />
            </IconButton>
          </Tooltip>
          
          <Tooltip title={isExpanded ? 'Collapse' : 'Expand'}>
            <IconButton
              size="small"
              onClick={() => setIsExpanded(!isExpanded)}
              sx={{ color: 'inherit' }}
            >
              {isExpanded ? <CloseIcon /> : <RefreshIcon />}
            </IconButton>
          </Tooltip>
        </Box>
      </Box>

      {/* Error Display */}
      {error && (
        <Alert severity="error" sx={{ m: 2, mb: 0 }}>
          {error}
        </Alert>
      )}

      {/* Main Content */}
      <Fade in={isExpanded}>
        <Box sx={{ p: 3 }}>
          {/* Connection Progress */}
          {isConnecting && (
            <Box sx={{ mb: 2 }}>
              <LinearProgress color="primary" />
              <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                Connecting to voice chat...
              </Typography>
            </Box>
          )}

          {/* Audio Visualization */}
          {isConnected && (
            <Box sx={{ mb: 3, display: 'flex', justifyContent: 'center' }}>
              <AudioWaveform
                isActive={isUserSpeaking || isAgentSpeaking}
                audioLevel={audioLevel || 0}
                audioData={null}
                timeDomainData={null}
                style="bars"
                size="large"
                showVoiceActivity={true}
                voiceActivityColor={isUserSpeaking ? '#ff4444' : isAgentSpeaking ? '#44ff44' : '#1976d2'}
                color={isUserSpeaking ? '#ff4444' : isAgentSpeaking ? '#44ff44' : '#1976d2'}
              />
            </Box>
          )}

          {/* Control Panel */}
          <Box sx={{ display: 'flex', justifyContent: 'center', gap: 2, mb: 3 }}>
            {!isConnected ? (
              <Button
                variant="contained"
                size="large"
                onClick={handleStartConversation}
                disabled={disabled || isConnecting}
                startIcon={<PlayIcon />}
                sx={{ minWidth: 140 }}
              >
                Start Chat
              </Button>
            ) : (
              <Button
                variant="outlined"
                size="large"
                onClick={handleStopConversation}
                disabled={disabled}
                startIcon={<StopIcon />}
                sx={{ minWidth: 140 }}
              >
                Stop Chat
              </Button>
            )}
          </Box>

          {/* Status and Transcript */}
          {showStatus && (
            <Box sx={{ mt: 2 }}>
              <Typography variant="body2" color="text.secondary">
                Status: {status}
              </Typography>
              
              {isUserSpeaking && (
                <Chip 
                  label="You are speaking..." 
                  size="small" 
                  color="error" 
                  variant="filled"
                  icon={<MicIcon />}
                  sx={{ mt: 1, mr: 1 }}
                />
              )}
              
              {isAgentSpeaking && (
                <Chip 
                  label="Agent is responding..." 
                  size="small" 
                  color="success" 
                  variant="filled"
                  icon={<VolumeUpIcon />}
                  sx={{ mt: 1, mr: 1 }}
                />
              )}
            </Box>
          )}

          {/* Message History */}
          {showTranscript && messages.length > 0 && (
            <Box sx={{ mt: 3 }}>
              <Typography variant="subtitle2" gutterBottom>
                Conversation
              </Typography>
              <Box sx={{ maxHeight: 200, overflow: 'auto' }}>
                {messages.map((message, index) => (
                  <Paper
                    key={index}
                    elevation={1}
                    sx={{
                      p: 1,
                      mb: 1,
                      bgcolor: message.type === 'user' ? 'primary.light' : 'grey.100',
                      color: message.type === 'user' ? 'primary.contrastText' : 'text.primary'
                    }}
                  >
                    <Typography variant="body2">
                      <strong>{message.type === 'user' ? 'You' : agentName}:</strong> {message.content}
                    </Typography>
                  </Paper>
                ))}
              </Box>
              
              {messages.length > 0 && (
                <Button
                  size="small"
                  onClick={clearMessages}
                  sx={{ mt: 1 }}
                >
                  Clear History
                </Button>
              )}
            </Box>
          )}
        </Box>
      </Fade>

      {/* Settings Dialog */}
      <Dialog open={showSettings} onClose={() => setShowSettings(false)} maxWidth="sm" fullWidth>
        <DialogTitle>Voice Chat Settings</DialogTitle>
        <DialogContent>
          <Box sx={{ pt: 2 }}>
            <FormControl fullWidth sx={{ mb: 3 }}>
              <InputLabel>Voice Model</InputLabel>
              <Select
                value={voiceSettings.modelId}
                onChange={(e) => setVoiceSettings(prev => ({ ...prev, modelId: e.target.value }))}
                label="Voice Model"
              >
                <MenuItem value="eleven_multilingual_v2">ElevenLabs Multilingual v2</MenuItem>
                <MenuItem value="eleven_monolingual_v1">ElevenLabs Monolingual v1</MenuItem>
              </Select>
            </FormControl>

            <Typography gutterBottom>Stability: {voiceSettings.stability}</Typography>
            <Slider
              value={voiceSettings.stability}
              onChange={(_, value) => setVoiceSettings(prev => ({ ...prev, stability: value as number }))}
              min={0}
              max={1}
              step={0.1}
              sx={{ mb: 3 }}
            />

            <Typography gutterBottom>Similarity Boost: {voiceSettings.similarity_boost}</Typography>
            <Slider
              value={voiceSettings.similarity_boost}
              onChange={(_, value) => setVoiceSettings(prev => ({ ...prev, similarity_boost: value as number }))}
              min={0}
              max={1}
              step={0.1}
              sx={{ mb: 3 }}
            />

            <FormControlLabel
              control={
                <Switch
                  checked={voiceSettings.use_speaker_boost}
                  onChange={(e) => setVoiceSettings(prev => ({ ...prev, use_speaker_boost: e.target.checked }))}
                />
              }
              label="Use Speaker Boost"
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setShowSettings(false)}>Close</Button>
        </DialogActions>
      </Dialog>
    </Paper>
  )
}

export default RealTimeVoiceChat
```

### frontend\src\components\ChatWindow.tsx
**Size:** 45721 bytes | **Lines:** 1268 | **Modified:** 2025-09-12T22:18:08.010260

```
import React, { useState, useRef, useCallback, useEffect } from 'react'
import {
  Box,
  Typography,
  TextField,
  Button,
  Chip,
  CircularProgress,
  Alert,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  Paper,
  Accordion,
  AccordionSummary,
  AccordionDetails,
  Tabs,
  Tab,
  IconButton,
  Tooltip,
  LinearProgress
} from '@mui/material'
import { 
  Send as SendIcon, 
  ExpandMore as ExpandMoreIcon,
  AttachFile as AttachFileIcon,
  Mic as MicIcon,
  VolumeUp as VolumeUpIcon,
  Close as CloseIcon
} from '@mui/icons-material'
import { VoiceMessage, VoiceSettings, useVoiceChat } from './voice'
import StreamlinedChatInput from './chat/StreamlinedChatInput'
import { ContextUsageBar } from './chat/ContextUsageBar'
import VoiceChatModal from './voice/VoiceChatModal'
import { useVoiceChatModal } from '../hooks/useVoiceChatModal'
import { useNavigate, useParams } from 'react-router-dom'
import { sendConversationMessageStream, getConversationMetrics } from '../api'
import { getCurrentEcosystemId } from './EcosystemProvider'
import { Message, ChatWindowProps } from '../types/chat'
import { voiceApi } from '../services/voiceApi'
import { useStreamingChatHandler } from './StreamingChatHandler'
import { useConversationHandler } from './ConversationHandler'
import { MessageRenderer } from './MessageRenderer'

const ChatWindow: React.FC<ChatWindowProps> = React.memo(({
  agentId,
  agentName,
  provider,
  model,
  onSendMessage,
  title,
  interaction_type,
  streamingMode = true,
  conversationId,
  useConversations = true,
  chatMode = 'auto',
  conversationType = 'user_to_agent',
  participants = [],
  ecosystemId
}) => {
  const navigate = useNavigate()
  const { slug } = useParams<{ slug: string }>()
  
  // State
  const [messages, setMessages] = useState<Message[]>([])
  const [inputValue, setInputValue] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [toolUsage, setToolUsage] = useState<any>(null)
  const [reasoningDialog, setReasoningDialog] = useState({ open: false, reasoning: '' })
  const [toolUsageDialog, setToolUsageDialog] = useState({ open: false, tool: '', status: '', result: '', meta: null })
  const [rawResponseDialog, setRawResponseDialog] = useState({ 
    open: false, 
    activeTab: 'config',
    rawResponse: '', 
    hasToolUsage: false,
    hasReasoning: false,
    toolCount: 0,
    reasoningLength: 0,
    reasoningDetails: '',
    fullPrompt: '',
    userInput: '',
    conversationHistory: [],
    memoryContext: '',
    availableTools: [],
    inputTimestamp: '',
    toolUsageDetails: []
  })
  const [toolUsageDetailsDialog, setToolUsageDetailsDialog] = useState({ open: false, toolDetails: [] })
  const [showVoiceSettings, setShowVoiceSettings] = useState(false)
  const [conversationCollection, setConversationCollection] = useState<{ name: string; id: number } | null>(null)
  const [conversationStats, setConversationStats] = useState<{
    current_tokens: number;
    model_context_limit: number;
    tools_count: number;
    file_count: number;
    context_usage_percentage: number;
  } | null>(null)
  
  // Audio upload state
  const [audioFile, setAudioFile] = useState<File | null>(null)
  const [audioUploading, setAudioUploading] = useState(false)
  const [audioUploadProgress, setAudioUploadProgress] = useState(0)
  const fileInputRef = useRef<HTMLInputElement>(null)
  
  // Voice chat state
  const {
    mode: voiceMode,
    changeMode: setVoiceMode,
    isRecording,
    isPlaying,
    sessionToken,
    voiceSettings,
    updateVoiceSettings,
    error: voiceError,
    setError: setVoiceError,
    hasMicrophonePermission,
    isRequestingPermission,
    requestMicrophonePermission,
    startRecording,
    stopRecording,
    checkBrowserSupport
  } = useVoiceChat()

  // Voice chat modal functionality
  const {
    isOpen: isVoiceModalOpen,
    isRecording: isModalRecording,
    currentTranscription,
    error: voiceModalError,
    audioLevel,
    hasMicrophonePermission: modalHasMicrophonePermission,
    voiceSettings: modalVoiceSettings,
    openModal: openVoiceModal,
    closeModal: closeVoiceModal,
    startRecording: startModalRecording,
    stopRecording: stopModalRecording,
    handleVoiceMessage: handleModalVoiceMessage
  } = useVoiceChatModal()

  // Debug logging for modal state
  console.log('🎤 ChatWindow modal state - isVoiceModalOpen:', isVoiceModalOpen, 'hasMicrophonePermission:', hasMicrophonePermission);

  // Voice session management
  useEffect(() => {
    if (conversationId && voiceMode === 'voice' && !sessionToken) {
      // Create voice session when entering voice mode
      voiceApi.createVoiceSession(conversationId, ecosystemId)
        .then(session => {
          // Update session token in voice chat hook
          // This would need to be implemented in the hook
          console.log('Voice session created:', session)
        })
        .catch(error => {
          console.error('Failed to create voice session:', error)
          setVoiceError('Failed to create voice session')
        })
    }
  }, [conversationId, voiceMode, sessionToken])

  // Cleanup voice session on unmount
  useEffect(() => {
    return () => {
      if (sessionToken && conversationId) {
        voiceApi.cleanupVoiceSession(conversationId, sessionToken)
          .catch(error => {
            console.error('Failed to cleanup voice session:', error)
          })
      }
    }
  }, [sessionToken, conversationId])
  
  // Refs
  const inputRef = useRef<HTMLInputElement>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  
  // Determine effective chat mode
  const effectiveChatMode = chatMode === 'auto' 
    ? (agentId ? 'agent' : 'direct')
    : chatMode

  // Conversation handler
  const {
    currentConversationId,
    isNewConversation,
    setCurrentConversationId
  } = useConversationHandler({
    agentId,
    conversationId,
    useConversations,
    effectiveChatMode,
    loading,
    onConversationCreated: useCallback((id) => setCurrentConversationId(id), []),
    onMessagesLoaded: useCallback((msgs) => setMessages(msgs), []),
    onNewConversation: useCallback(() => {}, []) // We'll handle this in the streaming handler
  })

  // Streaming handler
  const {
    streamingMessage,
    streamingHasReasoning,
    isStreaming,
    handleStreamingResponse,
    startStreaming
  } = useStreamingChatHandler({
    onMessageComplete: (message) => {
      setMessages(prev => [...prev, message])
      setLoading(false)
    },
    onStreamingUpdate: () => {},
    onError: (error) => {
      setError(error)
      setLoading(false)
    },
    effectiveChatMode,
    setToolUsage
  })

  // Auto-scroll to bottom
  const scrollToBottom = useCallback(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [])

  useEffect(() => {
    scrollToBottom()
  }, [messages, streamingMessage, scrollToBottom])

  // Load conversation stats
  const loadConversationStats = useCallback(async () => {
    if (!currentConversationId) {
      console.log('No currentConversationId, skipping stats load')
      return
    }
    
    try {
      console.log('Loading conversation stats for conversation:', currentConversationId)
      const stats = await getConversationMetrics(currentConversationId)
      console.log('Loaded conversation stats:', stats)
      setConversationStats(stats)
    } catch (error) {
      console.error('Failed to load conversation stats:', error)
      // Set fallback stats so the UI still works
      setConversationStats({
        current_tokens: 0,
        model_context_limit: 128000,
        tools_count: 0,
        file_count: 0,
        context_usage_percentage: 0
      })
    }
  }, [currentConversationId])

  // Load stats when conversation changes
  useEffect(() => {
    loadConversationStats()
  }, [loadConversationStats])

  // Handle agent chat
  const handleAgentChat = async (messageText: string) => {
    if (!agentId || !currentConversationId) {
      throw new Error('Agent ID and conversation ID are required')
    }

    setLoading(true)
    startStreaming()

    try {
      await sendConversationMessageStream(
        currentConversationId,
        { content: messageText, content_type: 'text', role: 'user' },
        (chunk: string) => handleStreamingResponse({ type: 'content', content: chunk }),
        (error: string) => handleStreamingResponse({ type: 'error', error }),
        () => handleStreamingResponse({ type: 'end' }),
        (toolUsage: any) => handleStreamingResponse({ type: 'tool_usage', ...toolUsage }),
        (metadata: any) => handleStreamingResponse(metadata)
      )
    } catch (error) {
      console.error('Error in agent chat:', error)
      setError('Failed to send message')
      setLoading(false)
    }
  }

  // Handle direct model chat
  const handleDirectModelChat = async (messageText: string) => {
    if (!provider || !model) {
      throw new Error('Provider and model are required')
    }

    setLoading(true)
    startStreaming()

    try {
      // Use the streaming test endpoint for direct model testing
      const controller = new AbortController()
      const timeoutId = setTimeout(() => {
        controller.abort()
      }, 600000) // 10 minutes timeout

      const response = await fetch(`${getBaseURL()}/api/settings/providers/${provider}/models/${model}/test/stream`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${localStorage.getItem('access_token')}`,
          'X-Ecosystem-ID': localStorage.getItem('ecosystemId') || ''
        },
        body: JSON.stringify({ prompt: messageText }),
        signal: controller.signal,
      })

      clearTimeout(timeoutId)

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`)
      }

      const reader = response.body?.getReader()
      if (!reader) {
        throw new Error('No response body')
      }

      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        
        if (done) {
          handleStreamingResponse({ type: 'end' })
          break
        }

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              const data = JSON.parse(line.slice(6))
              console.log('🔄 Direct model API received chunk:', data)
              
              if (data.type === 'content' && data.content) {
                handleStreamingResponse({ type: 'content', content: data.content })
              } else if (data.type === 'error' && data.error) {
                handleStreamingResponse({ type: 'error', error: data.error })
              } else if (data.type === 'end') {
                handleStreamingResponse({ type: 'end' })
                return
              }
            } catch (e) {
              console.error('Error parsing SSE data:', e)
            }
          }
        }
      }
    } catch (error) {
      console.error('Error in direct model chat:', error)
      setError('Failed to send message')
      setLoading(false)
    }
  }

  // Voice message handling
  const handleVoiceMessage = async (audioBlob: Blob, transcript?: string) => {
    if (!conversationId) {
      setVoiceError('No conversation ID available')
      return
    }

    try {
      setLoading(true)
      setVoiceError(null)

      // Create audio file from blob
      const audioFile = new File([audioBlob], 'voice_message.webm', { type: 'audio/webm' })

      // Send voice message using API service
      const result = await voiceApi.sendVoiceMessage(
        conversationId,
        audioFile,
        sessionToken,
        voiceMode,
        {
          voice_id: voiceSettings.voiceId,
          voice_model: voiceSettings.voiceModel,
          quality: voiceSettings.quality,
          transcript: transcript
        }
      )
      
      // Add user message to conversation
      const userMessage: Message = {
        sender: 'user',
        text: result.transcript || 'Voice message',
        timestamp: new Date(result.created_at),
        content_type: 'voice',
        metadata: {
          audio_url: result.user_audio_url,
          transcript: result.transcript,
          session_token: result.session_token,
          duration_ms: result.duration_ms
        }
      }

      // Add agent response
      const agentMessage: Message = {
        sender: 'agent',
        text: result.agent_response,
        timestamp: new Date(result.created_at),
        content_type: 'voice',
        metadata: {
          tts_audio_url: result.tts_audio_url,
          voice_provider: result.metadata?.voice_provider || 'elevenlabs',
          session_token: result.session_token,
          message_id: result.message_id
        }
      }

      // Update messages
      setMessages(prev => [...prev, userMessage, agentMessage])
      
      // Auto-play agent response if TTS is available
      if (result.tts_audio_url && voiceSettings.autoPlay) {
        // This would trigger audio playback
        // Implementation depends on your audio player component
      }

    } catch (error) {
      console.error('Error sending voice message:', error)
      setVoiceError(error instanceof Error ? error.message : 'Failed to send voice message')
    } finally {
      setLoading(false)
    }
  }

  // Audio upload functions
  const handleAudioFileSelect = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    if (file) {
      // Validate file type
      const validTypes = ['audio/mpeg', 'audio/mp3', 'audio/wav', 'audio/ogg', 'audio/webm']
      if (!validTypes.includes(file.type)) {
        setError('Please select a valid audio file (MP3, WAV, OGG, or WebM)')
        return
      }
      
      // Validate file size (25MB max)
      const maxSize = 25 * 1024 * 1024
      if (file.size > maxSize) {
        setError('Audio file size must be less than 25MB')
        return
      }
      
      setAudioFile(file)
      setError(null)
    }
  }

  const handleAudioUpload = async () => {
    if (!audioFile) return
    
    setAudioUploading(true)
    setAudioUploadProgress(0)
    setError(null)
    
    try {
      const formData = new FormData()
      formData.append('file', audioFile)
      formData.append('ecosystem_id', ecosystemId.toString())
      
      const response = await fetch('/api/files/upload', {
        method: 'POST',
        body: formData,
      })
      
      if (!response.ok) {
        throw new Error('Failed to upload audio file')
      }
      
      const result = await response.json()
      
      if (result.success) {
        // Send message with audio file
        const messageText = `[Audio file: ${audioFile.name}]`
        await sendMessageWithAudio(messageText, result.url)
        setAudioFile(null)
        if (fileInputRef.current) {
          fileInputRef.current.value = ''
        }
      } else {
        throw new Error(result.error_message || 'Upload failed')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to upload audio file')
    } finally {
      setAudioUploading(false)
      setAudioUploadProgress(0)
    }
  }

  const sendMessageWithAudio = async (messageText: string, audioUrl: string) => {
    if (!messageText.trim() || loading) return

    setLoading(true)
    setError(null)

    try {
      const newMessage: Message = {
        id: Date.now().toString(),
        content: messageText,
        role: 'user',
        timestamp: new Date().toISOString(),
        metadata: {
          audio_url: audioUrl,
          audio_filename: audioFile?.name || 'audio_file'
        }
      }

      setMessages(prev => [...prev, newMessage])

      // Send message with audio context
      const response = await sendConversationMessageStream({
        message: messageText,
        conversation_id: currentConversationId,
        agent_id: agentId,
        provider,
        model,
        ecosystem_id: ecosystemId,
        metadata: {
          audio_url: audioUrl,
          audio_filename: audioFile?.name || 'audio_file'
        }
      })

      if (response.ok) {
        const reader = response.body?.getReader()
        if (reader) {
          await handleStreamingResponse(reader, newMessage.id)
        }
      } else {
        throw new Error('Failed to send message')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send message')
    } finally {
      setLoading(false)
    }
  }

  const removeAudioFile = () => {
    setAudioFile(null)
    if (fileInputRef.current) {
      fileInputRef.current.value = ''
    }
  }

  // Handle message submission
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!inputValue.trim() || loading) return

    const messageText = inputValue.trim()
    setInputValue('')
    
    // Add user message
    const userMessage: Message = {
      sender: 'user',
      text: messageText,
      timestamp: new Date()
    }
    setMessages(prev => [...prev, userMessage])

    try {
      if (effectiveChatMode === 'agent') {
        await handleAgentChat(messageText)
      } else {
        await handleDirectModelChat(messageText)
      }
    } catch (error) {
      console.error('Error sending message:', error)
      setError('Failed to send message')
    }
  }

  // Handle reasoning dialog
  const handleReasoningClick = (reasoning: string) => {
    setReasoningDialog({ open: true, reasoning })
  }

  const handleReasoningClose = () => {
    setReasoningDialog({ open: false, reasoning: '' })
  }

  // Handle tool usage dialog
  const handleToolUsageClick = (tool: string, status: string, result?: string, meta?: any) => {
    setToolUsageDialog({ open: true, tool, status, result, meta })
  }

  const handleToolUsageClose = () => {
    setToolUsageDialog({ open: false, tool: '', status: '', result: '', meta: null })
  }

  const handleRawResponseClick = (
    rawResponse: string, 
    hasToolUsage: boolean = false, 
    hasReasoning: boolean = false, 
    toolCount: number = 0, 
    reasoningLength: number = 0, 
    reasoningDetails: string = '',
    fullPrompt: string = '',
    userInput: string = '',
    conversationHistory: any[] = [],
    memoryContext: string = '',
    availableTools: any[] = [],
    inputTimestamp: string = '',
    toolUsageDetails: any[] = []
  ) => {
    console.log('🔍 Raw response click with debug data:', {
      rawResponse: rawResponse?.substring(0, 100),
      fullPrompt: fullPrompt?.substring(0, 100),
      userInput,
      conversationHistory: conversationHistory?.length,
      availableTools: availableTools?.length,
      toolUsageDetails: toolUsageDetails?.length
    })
    
    setRawResponseDialog({ 
      open: true, 
      activeTab: 'config',
      rawResponse,
      hasToolUsage,
      hasReasoning,
      toolCount,
      reasoningLength,
      reasoningDetails,
      fullPrompt,
      userInput,
      conversationHistory,
      memoryContext,
      availableTools,
      inputTimestamp,
      toolUsageDetails
    })
  }

  const handleRawResponseClose = () => {
    setRawResponseDialog({ 
      open: false, 
      rawResponse: '', 
      hasToolUsage: false,
      hasReasoning: false,
      toolCount: 0,
      reasoningLength: 0
    })
  }

  const handleToolUsageDetailsClick = (toolDetails: any[]) => {
    setToolUsageDetailsDialog({ open: true, toolDetails })
  }

  const handleToolUsageDetailsClose = () => {
    setToolUsageDetailsDialog({ open: false, toolDetails: [] })
  }

  // Local getBaseURL function
  const getBaseURL = () => {
    const protocol = window.location.protocol
    const hostname = window.location.hostname
    const port = window.location.port
    return `${protocol}//${hostname}${port ? `:${port}` : ''}`
  }

  return (
    <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      {/* Header */}
      <Box sx={{ mb: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
            {/* Debug logging */}
            {console.log('Header render - effectiveChatMode:', effectiveChatMode, 'agentId:', agentId, 'conversationStats:', conversationStats)}
            {effectiveChatMode === 'direct' && (
              <Chip 
                label="Direct Model Test" 
                color="info" 
                size="small" 
                variant="outlined"
              />
            )}
            {conversationStats && conversationStats.file_count > 0 && (
              <Chip 
                label={`${conversationStats.file_count} files`}
                color="primary" 
                size="small" 
                variant="outlined"
              />
            )}
          </Box>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            {!hasMicrophonePermission && (
              <Chip 
                label="Microphone disabled" 
                color="warning" 
                size="small" 
                variant="outlined"
              />
            )}
          </Box>
        </Box>
      </Box>

      {/* Conversation Collection Indicator */}
      {conversationCollection && (
        <Box sx={{ mb: 2 }}>
          <Alert 
            severity="info" 
            sx={{ 
              '& .MuiAlert-message': { 
                display: 'flex', 
                alignItems: 'center', 
                gap: 1 
              } 
            }}
          >
            <Typography variant="body2">
              📁 Conversation collection created: <strong>{conversationCollection.name}</strong>
            </Typography>
            <Chip 
              label={`ID: ${conversationCollection.id}`} 
              size="small" 
              variant="outlined"
              sx={{ ml: 1 }}
            />
          </Alert>
        </Box>
      )}

      {/* Messages */}
      <Box sx={{ flex: 1, overflow: 'auto', mb: 2 }}>
        {messages.map((message, index) => (
          <MessageRenderer
            key={index}
            message={message}
            index={index}
            agentName={agentName || 'Assistant'}
            effectiveChatMode={effectiveChatMode}
            onReasoningClick={handleReasoningClick}
            onToolUsageClick={handleToolUsageClick}
            onRawResponseClick={handleRawResponseClick}
            onToolUsageDetailsClick={handleToolUsageDetailsClick}
            conversationType={conversationType}
            participants={participants}
            isSuperadmin={true} // TODO: Get from user context
          />
        ))}
        
        {/* Streaming message */}
        {isStreaming && streamingMessage && (
          <MessageRenderer
            message={{
              sender: 'agent',
              text: streamingMessage,
              timestamp: new Date(),
              hasReasoning: streamingHasReasoning
            }}
            index={messages.length}
            agentName={agentName || 'Assistant'}
            effectiveChatMode={effectiveChatMode}
            onReasoningClick={handleReasoningClick}
            onToolUsageClick={handleToolUsageClick}
            onRawResponseClick={handleRawResponseClick}
            onToolUsageDetailsClick={handleToolUsageDetailsClick}
            conversationType={conversationType}
            participants={participants}
            isSuperadmin={true} // TODO: Get from user context
          />
        )}
        
        {/* Loading indicator */}
        {loading && !isStreaming && (
          <Box sx={{ mb: 2, display: 'flex', gap: 2 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <CircularProgress size={16} />
              <Typography variant="body2" color="text.secondary">
                Thinking...
              </Typography>
            </Box>
          </Box>
        )}
        
        <div ref={messagesEndRef} />
      </Box>

      {/* Error display */}
      {error && (
        <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      {/* Audio file preview */}
      {audioFile && (
        <Box sx={{ mb: 2, p: 2, bgcolor: 'primary.50', borderRadius: 1, border: 1, borderColor: 'primary.200' }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
            <MicIcon color="primary" />
            <Box sx={{ flex: 1 }}>
              <Typography variant="body2" sx={{ fontWeight: 'medium' }}>
                {audioFile.name}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                {(audioFile.size / 1024 / 1024).toFixed(2)} MB • {audioFile.type}
              </Typography>
            </Box>
            <Button
              variant="contained"
              onClick={handleAudioUpload}
              disabled={audioUploading}
              startIcon={audioUploading ? <CircularProgress size={16} /> : <SendIcon />}
            >
              {audioUploading ? 'Uploading...' : 'Send Audio'}
            </Button>
            <IconButton onClick={removeAudioFile} size="small">
              <CloseIcon />
            </IconButton>
          </Box>
          {audioUploading && (
            <LinearProgress 
              variant="determinate" 
              value={audioUploadProgress} 
              sx={{ mt: 1 }}
            />
          )}
        </Box>
      )}

      {/* Voice Settings */}
      {showVoiceSettings && (
        <VoiceSettings
          settings={voiceSettings}
          onSettingsChange={updateVoiceSettings}
          disabled={loading}
          ecosystemId={ecosystemId}
          hasMicrophonePermission={hasMicrophonePermission}
          isRequestingPermission={isRequestingPermission}
          onRequestPermission={requestMicrophonePermission}
        />
      )}

      {/* Real-time Voice Chat is now handled by VoiceChatModal */}

      {/* Voice Error Display */}
      {voiceError && (
        <Alert 
          severity="error" 
          sx={{ mb: 2 }} 
          onClose={() => setVoiceError(null)}
          action={
            <Button
              size="small"
              onClick={() => {
                const browserInfo = checkBrowserSupport();
                console.log('Browser Support Debug Info:', browserInfo);
                setVoiceError(`Debug info logged to console. Browser: ${browserInfo.browser.isOpera ? 'Opera GX' : 'Other'}, MediaDevices: ${browserInfo.checks.mediaDevices}, Legacy: ${browserInfo.checks.legacyGetUserMedia}`);
              }}
            >
              Debug
            </Button>
          }
        >
          {voiceError}
        </Alert>
      )}

      {/* Streamlined Chat Input */}
      <StreamlinedChatInput
        value={inputValue}
        onChange={setInputValue}
        onSend={(message) => {
          if (!loading && message.trim()) {
            handleSubmit(new Event('submit') as any);
          }
        }}
        onFileUpload={async (files) => {
          // Files are already uploaded by the StreamlinedChatInput component
          // Add file upload messages to the chat
          if (files && files.length > 0) {
            const fileUploadMessage: Message = {
              id: Date.now(),
              content: `Uploaded ${files.length} file${files.length > 1 ? 's' : ''}`,
              role: 'user',
              timestamp: new Date().toISOString(),
              content_type: 'file_upload',
              metadata: {
                files: files.map(file => ({
                  id: file.id,
                  filename: file.name,
                  size: file.size,
                  type: file.type,
                  uploadTime: new Date(file.lastModified).toISOString(),
                  processingStatus: file.status === 'success' ? 'not_applicable' : file.status,
                  extractedContent: file.extractedContent,  // NEW
                  contentPreview: file.contentPreview       // NEW
                }))
              }
            };
            
            setMessages(prev => [...prev, fileUploadMessage]);
            
            // Add extracted content to agent conversation context
            if (conversationId && files.some(f => f.extractedContent)) {
              try {
                const { addFileContentToConversation } = await import('../api');
                
                for (const file of files) {
                  if (file.extractedContent) {
                    await addFileContentToConversation(conversationId, {
                      file_id: file.id,
                      filename: file.filename,
                      extracted_content: file.extractedContent
                    });
                  }
                }
                
                console.log('File content added to conversation context');
                
                // Set conversation collection info for display
                // The collection name follows the pattern: collection_{dimension}d_agent_{agentId}_conv_{conversationId}
                if (agentId && conversationId) {
                  setConversationCollection({
                    name: `collection_1024d_agent_${agentId}_conv_${conversationId}`, // This will be updated with actual collection info
                    id: conversationId
                  });
                }
              } catch (error) {
                console.error('Failed to add file content to conversation:', error);
              }
            }
          }
        }}
        onVoiceToggle={async () => {
          // Open voice chat modal instead of direct voice mode
          console.log('🎤 Microphone button clicked, opening voice modal...');
          openVoiceModal();
        }}
        onVoiceSettings={() => setShowVoiceSettings(!showVoiceSettings)}
        isRecording={isRecording}
        hasMicrophonePermission={hasMicrophonePermission}
        isRequestingPermission={isRequestingPermission}
        disabled={loading}
        placeholder="Type your message..."
        maxLength={4000}
        showVoiceControls={true}
        agentId={agentId}
        conversationId={conversationId}
        modelContextCaps={{
          max_context: 128000, // Default high context limit
          feature_restrictions: {
            file_upload: true // Allow file uploads by default
          },
          restriction_warnings: {}
        }}
        tokenCount={conversationStats?.current_tokens}
        contextLimit={conversationStats?.model_context_limit}
      />

      {/* Reasoning Dialog */}
      <Dialog open={reasoningDialog.open} onClose={handleReasoningClose} maxWidth="md" fullWidth>
        <DialogTitle>Agent Reasoning</DialogTitle>
        <DialogContent>
          <Paper sx={{ p: 2, bgcolor: 'background.default' }}>
            <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap' }}>
              {reasoningDialog.reasoning}
            </Typography>
          </Paper>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleReasoningClose}>Close</Button>
        </DialogActions>
      </Dialog>

      {/* Tool Usage Dialog */}
      <Dialog open={toolUsageDialog.open} onClose={handleToolUsageClose} maxWidth="md" fullWidth>
        <DialogTitle>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <Typography variant="h6">
              {toolUsageDialog.tool.replace('_', ' ').toUpperCase()} Tool Usage
            </Typography>
          </Box>
        </DialogTitle>
        <DialogContent>
          <Box sx={{ mb: 2 }}>
            <Typography variant="subtitle1" gutterBottom>
              Status: {toolUsageDialog.status}
            </Typography>
            {toolUsageDialog.result && (
              <Box sx={{ mt: 2 }}>
                <Typography variant="subtitle2" gutterBottom>
                  Result:
                </Typography>
                <Paper sx={{ p: 2, bgcolor: 'background.default' }}>
                  <Typography variant="body2">{toolUsageDialog.result}</Typography>
                </Paper>
              </Box>
            )}
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleToolUsageClose}>Close</Button>
        </DialogActions>
      </Dialog>

      {/* Raw Response Dialog (Superadmin Only) */}
      <Dialog open={rawResponseDialog.open} onClose={handleRawResponseClose} maxWidth="xl" fullWidth>
        <DialogTitle>Raw LLM Response (Debug)</DialogTitle>
        <DialogContent>
          <Tabs value={rawResponseDialog.activeTab} onChange={(e, newValue) => setRawResponseDialog(prev => ({ ...prev, activeTab: newValue }))} sx={{ mb: 2 }}>
            <Tab label="Agent Config" value="config" />
            <Tab label="Full Prompt" value="prompt" />
            <Tab label="Input Context" value="input" />
            <Tab label="Raw Output" value="output" />
            <Tab label="Reasoning" value="reasoning" />
            <Tab label="Tool Usage" value="tools" />
            <Tab label="Metrics" value="metrics" />
          </Tabs>
          
          {/* Agent Configuration Tab */}
          {rawResponseDialog.activeTab === 'config' && (
            <Box>
              <Typography variant="subtitle2" gutterBottom>
                Agent Configuration:
              </Typography>
              <Paper sx={{ p: 2, bgcolor: 'background.default', mb: 2 }}>
                <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace' }}>
                  {JSON.stringify({
                    agent_config: {
                      provider: provider,
                      model: model,
                      agent_name: agentName,
                      agent_id: agentId,
                      conversation_id: conversationId,
                      ecosystem_id: ecosystemId || 'unknown'
                    },
                    conversation_context: {
                      timestamp: new Date().toISOString(),
                      chat_mode: 'agent',
                      streaming_enabled: true
                    }
                  }, null, 2)}
                </Typography>
              </Paper>
            </Box>
          )}
          
          {/* Full Prompt Tab */}
          {rawResponseDialog.activeTab === 'prompt' && (
            <Box>
              <Typography variant="subtitle2" gutterBottom>
                Complete System Prompt:
              </Typography>
              <Paper sx={{ p: 2, bgcolor: 'background.default', mb: 2 }}>
                <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace' }}>
                  {rawResponseDialog.fullPrompt || 'No prompt data available'}
                </Typography>
              </Paper>
            </Box>
          )}
          
          {/* Input Context Tab */}
          {rawResponseDialog.activeTab === 'input' && (
            <Box>
              <Typography variant="subtitle2" gutterBottom>
                Input Context and Data:
              </Typography>
              <Paper sx={{ p: 2, bgcolor: 'background.default', mb: 2 }}>
                <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace' }}>
                  {JSON.stringify({
                    user_input: rawResponseDialog.userInput,
                    conversation_history: rawResponseDialog.conversationHistory,
                    memory_context: rawResponseDialog.memoryContext,
                    available_tools: rawResponseDialog.availableTools,
                    input_metadata: {
                      timestamp: rawResponseDialog.inputTimestamp,
                      input_length: rawResponseDialog.userInput?.length || 0,
                      history_length: rawResponseDialog.conversationHistory?.length || 0
                    }
                  }, null, 2)}
                </Typography>
              </Paper>
            </Box>
          )}
          
          {/* Raw Output Tab */}
          {rawResponseDialog.activeTab === 'output' && (
            <Box>
              <Typography variant="subtitle2" gutterBottom>
                Raw LLM Output:
              </Typography>
              <Paper sx={{ p: 2, bgcolor: 'background.default', mb: 2 }}>
                <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace' }}>
                  {rawResponseDialog.rawResponse || 'No raw response available'}
                </Typography>
              </Paper>
            </Box>
          )}
          
          {/* Reasoning Tab */}
          {rawResponseDialog.activeTab === 'reasoning' && (
            <Box>
              <Typography variant="subtitle2" gutterBottom>
                Agent Reasoning:
              </Typography>
              <Paper sx={{ p: 2, bgcolor: 'background.default', mb: 2 }}>
                <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace' }}>
                  {rawResponseDialog.reasoningDetails || 'No reasoning details available'}
                </Typography>
              </Paper>
            </Box>
          )}
          
          {/* Tool Usage Tab */}
          {rawResponseDialog.activeTab === 'tools' && (
            <Box>
              <Typography variant="subtitle2" gutterBottom>
                Tool Usage Details:
              </Typography>
              <Paper sx={{ p: 2, bgcolor: 'background.default', mb: 2 }}>
                <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace' }}>
                  {JSON.stringify(rawResponseDialog.toolUsageDetails || [], null, 2)}
                </Typography>
              </Paper>
            </Box>
          )}
          
          {/* Metrics Tab */}
          {rawResponseDialog.activeTab === 'metrics' && (
            <Box>
              <Typography variant="subtitle2" gutterBottom>
                Response Metrics and Performance:
              </Typography>
              <Paper sx={{ p: 2, bgcolor: 'background.default', mb: 2 }}>
                <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace' }}>
                  {JSON.stringify({
                    response_metrics: {
                      timestamp: new Date().toISOString(),
                      response_length: rawResponseDialog.rawResponse?.length || 0,
                      response_length_chars: rawResponseDialog.rawResponse?.length || 0,
                      response_length_words: rawResponseDialog.rawResponse?.split(' ').length || 0,
                      has_tool_usage: rawResponseDialog.hasToolUsage,
                      has_reasoning: rawResponseDialog.hasReasoning,
                      tool_count: rawResponseDialog.toolCount,
                      reasoning_length: rawResponseDialog.reasoningLength,
                      reasoning_length_chars: rawResponseDialog.reasoningLength,
                      reasoning_length_words: rawResponseDialog.reasoningLength > 0 ? rawResponseDialog.reasoningLength.split(' ').length : 0
                    },
                    performance: {
                      response_complexity: rawResponseDialog.rawResponse?.length > 100 ? 'high' : rawResponseDialog.rawResponse?.length > 50 ? 'medium' : 'low',
                      tool_efficiency: rawResponseDialog.hasToolUsage ? (rawResponseDialog.toolCount > 1 ? 'multi_tool' : 'single_tool') : 'no_tools',
                      reasoning_depth: rawResponseDialog.hasReasoning ? (rawResponseDialog.reasoningLength > 200 ? 'deep' : rawResponseDialog.reasoningLength > 50 ? 'moderate' : 'shallow') : 'none',
                      response_type: rawResponseDialog.hasToolUsage ? 'tool_enhanced' : rawResponseDialog.hasReasoning ? 'reasoned' : 'direct'
                    },
                    optimization: {
                      tool_usage_optimal: rawResponseDialog.hasToolUsage && rawResponseDialog.toolCount <= 3,
                      reasoning_optimal: rawResponseDialog.hasReasoning && rawResponseDialog.reasoningLength > 50 && rawResponseDialog.reasoningLength < 500,
                      response_length_optimal: (rawResponseDialog.rawResponse?.length || 0) > 20 && (rawResponseDialog.rawResponse?.length || 0) < 1000,
                      suggestions: [
                        ...(rawResponseDialog.hasToolUsage && rawResponseDialog.toolCount > 3 ? ['Consider reducing tool calls for efficiency'] : []),
                        ...(rawResponseDialog.hasReasoning && rawResponseDialog.reasoningLength < 50 ? ['Reasoning could be more detailed'] : []),
                        ...(rawResponseDialog.hasReasoning && rawResponseDialog.reasoningLength > 500 ? ['Reasoning is very verbose, consider condensing'] : []),
                        ...(!rawResponseDialog.hasReasoning && rawResponseDialog.hasToolUsage ? ['Consider adding reasoning for better transparency'] : []),
                        ...((rawResponseDialog.rawResponse?.length || 0) < 10 ? ['Response is very brief, consider more detail'] : []),
                        ...((rawResponseDialog.rawResponse?.length || 0) > 1000 ? ['Response is very long, consider condensing'] : [])
                      ]
                    },
                    token_estimates: {
                      input_tokens: Math.ceil((rawResponseDialog.rawResponse?.length || 0) * 0.7),
                      output_tokens: Math.ceil((rawResponseDialog.rawResponse?.length || 0) * 0.3),
                      total_tokens: Math.ceil((rawResponseDialog.rawResponse?.length || 0) * 1.0),
                      reasoning_tokens: Math.ceil((rawResponseDialog.reasoningLength || 0) * 1.0),
                      tool_usage_tokens: Math.ceil((rawResponseDialog.toolCount || 0) * 50)
                    },
                    debug_flags: {
                      has_raw_response: !!rawResponseDialog.rawResponse,
                      has_reasoning: rawResponseDialog.hasReasoning,
                      has_tool_usage: rawResponseDialog.hasToolUsage,
                      has_tool_details: rawResponseDialog.toolCount > 0,
                      metadata_complete: rawResponseDialog.hasReasoning || rawResponseDialog.hasToolUsage
                    }
                  }, null, 2)}
                </Typography>
              </Paper>
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={handleRawResponseClose}>Close</Button>
        </DialogActions>
      </Dialog>

      {/* Tool Usage Details Dialog */}
      <Dialog open={toolUsageDetailsDialog.open} onClose={handleToolUsageDetailsClose} maxWidth="lg" fullWidth>
        <DialogTitle>Tool Usage Details</DialogTitle>
        <DialogContent>
          <Box sx={{ mb: 2 }}>
            {toolUsageDetailsDialog.toolDetails.map((tool, index) => (
              <Accordion key={index} sx={{ mb: 1 }}>
                <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <Typography variant="subtitle1">
                      {tool.tool_name || tool.tool}
                    </Typography>
                    <Chip 
                      label={tool.status} 
                      color={tool.status === 'completed' ? 'success' : 'warning'} 
                      size="small" 
                    />
                  </Box>
                </AccordionSummary>
                <AccordionDetails>
                  <Box sx={{ mb: 2 }}>
                    <Typography variant="subtitle2" gutterBottom>
                      Input:
                    </Typography>
                    <Paper sx={{ p: 1, bgcolor: 'background.default' }}>
                      <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace' }}>
                        {JSON.stringify(tool.tool_input || tool.input, null, 2)}
                      </Typography>
                    </Paper>
                  </Box>
                  {tool.tool_output && (
                    <Box sx={{ mb: 2 }}>
                      <Typography variant="subtitle2" gutterBottom>
                        Output:
                      </Typography>
                      <Paper sx={{ p: 1, bgcolor: 'background.default' }}>
                        <Typography variant="body2">
                          {tool.tool_output}
                        </Typography>
                      </Paper>
                    </Box>
                  )}
                </AccordionDetails>
              </Accordion>
            ))}
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleToolUsageDetailsClose}>Close</Button>
        </DialogActions>
      </Dialog>

      {/* Voice Chat Modal */}
      <VoiceChatModal
        open={isVoiceModalOpen}
        onClose={closeVoiceModal}
        onVoiceMessage={handleModalVoiceMessage}
        conversationId={currentConversationId}
        ecosystemId={ecosystemId}
        agentId={agentId}
        hasMicrophonePermission={hasMicrophonePermission}
        voiceSettings={modalVoiceSettings}
      />

    </Box>
  )
})

export default ChatWindow

```

## Frontend Services

### frontend\src\services\elevenLabsRealTimeService.ts
**Size:** 14904 bytes | **Lines:** 505 | **Modified:** 2025-09-12T22:18:07.683886

```
/**
 * ElevenLabs Real-time Conversation API Service
 * Handles bidirectional audio streaming for real-time voice chat
 */

export interface ElevenLabsRealTimeConfig {
  voiceId: string
  modelId: string
  voiceSettings: {
    stability: number
    similarity_boost: number
    style?: number
    use_speaker_boost?: boolean
  }
  agentConfig: {
    prompt: string
    language?: string
    response_delay?: number
    interruption_threshold?: number
  }
}

export interface RealTimeConversationState {
  isConnected: boolean
  isConnecting: boolean
  isUserSpeaking: boolean
  isAgentSpeaking: boolean
  connectionId: string | null
  error: string | null
  audioLevel: number
  isVoiceActive: boolean
}

export interface RealTimeConversationCallbacks {
  onConnectionEstablished?: (connectionId: string) => void
  onConnectionClosed?: () => void
  onUserStartedSpeaking?: () => void
  onUserStoppedSpeaking?: () => void
  onAgentStartedSpeaking?: () => void
  onAgentStoppedSpeaking?: () => void
  onAudioLevel?: (level: number) => void
  onVoiceActivity?: (isActive: boolean) => void
  onError?: (error: string) => void
  onTranscript?: (transcript: string) => void
  onAgentResponse?: (response: string) => void
}

export class ElevenLabsRealTimeService {
  private ws: WebSocket | null = null
  private state: RealTimeConversationState = {
    isConnected: false,
    isConnecting: false,
    isUserSpeaking: false,
    isAgentSpeaking: false,
    connectionId: null,
    error: null,
    audioLevel: 0,
    isVoiceActive: false
  }
  private callbacks: RealTimeConversationCallbacks = {}
  private audioContext: AudioContext | null = null
  private mediaStream: MediaStream | null = null
  private analyser: AnalyserNode | null = null
  private dataArray: Uint8Array | null = null
  private animationFrameId: number | null = null
  private baseUrl: string = 'wss://api.elevenlabs.io/v1/convai/conversation'
  private voiceApi: any = null

  constructor() {
    // Import voice API dynamically to avoid circular dependencies
    import('./voiceApi').then(module => {
      this.voiceApi = module.voiceApi
    })
  }

  /**
   * Start a real-time conversation
   */
  async startConversation(
    config: ElevenLabsRealTimeConfig,
    conversationId: number,
    callbacks: RealTimeConversationCallbacks = {}
  ): Promise<void> {
    console.log('🎤 ElevenLabsRealTimeService.startConversation called with:', { config, conversationId, callbacks });
    
    if (this.state.isConnected || this.state.isConnecting) {
      console.log('🎤 Conversation already active, resetting state and retrying');
      // Reset state and allow retry
      this.state.isConnected = false
      this.state.isConnecting = false
      this.state.error = null
    }

    this.callbacks = callbacks
    this.state.isConnecting = true
    this.state.error = null

    try {
      // Initialize audio context
      await this.initializeAudioContext()
      
      // Get user media
      await this.getUserMedia()
      
      // Connect to ElevenLabs Real-time API
      await this.connectToElevenLabs(config, conversationId)
      
      // Start audio monitoring
      this.startAudioMonitoring()
      
      this.state.isConnecting = false
      this.state.isConnected = true
      
      this.callbacks.onConnectionEstablished?.(this.state.connectionId!)
      
    } catch (error) {
      this.state.isConnecting = false
      this.state.error = error instanceof Error ? error.message : 'Unknown error'
      this.callbacks.onError?.(this.state.error)
      throw error
    }
  }

  /**
   * Stop the real-time conversation
   */
  async stopConversation(): Promise<void> {
    if (!this.state.isConnected) {
      return
    }

    try {
      // Stop audio monitoring
      this.stopAudioMonitoring()
      
      // Close WebSocket connection
      if (this.ws) {
        this.ws.close(1000, 'User requested disconnect')
        this.ws = null
      }
      
      // Stop media stream
      if (this.mediaStream) {
        this.mediaStream.getTracks().forEach(track => track.stop())
        this.mediaStream = null
      }
      
      // Close audio context
      if (this.audioContext && this.audioContext.state !== 'closed') {
        await this.audioContext.close()
        this.audioContext = null
      }
      
      this.state = {
        isConnected: false,
        isConnecting: false,
        isUserSpeaking: false,
        isAgentSpeaking: false,
        connectionId: null,
        error: null,
        audioLevel: 0,
        isVoiceActive: false
      }
      
      this.callbacks.onConnectionClosed?.()
      
    } catch (error) {
      console.error('Error stopping conversation:', error)
      this.state.error = error instanceof Error ? error.message : 'Error stopping conversation'
      this.callbacks.onError?.(this.state.error)
    }
  }

  /**
   * Send audio data to our backend ElevenLabs service
   */
  sendAudio(audioData: ArrayBuffer): void {
    if (!this.state.isConnected || !this.ws) {
      console.warn('Not connected to ElevenLabs backend')
      return
    }

    try {
      // Convert ArrayBuffer to base64
      const uint8Array = new Uint8Array(audioData)
      const base64 = btoa(String.fromCharCode(...uint8Array))
      
      // Send audio data to our backend
      this.ws.send(JSON.stringify({
        type: 'audio_chunk',
        data: base64
      }))
      
    } catch (error) {
      console.error('Error sending audio:', error)
      this.state.error = 'Failed to send audio data'
      this.callbacks.onError?.(this.state.error)
    }
  }

  /**
   * Send text message to our backend ElevenLabs service
   */
  sendTextMessage(text: string): void {
    if (!this.state.isConnected || !this.ws) {
      console.warn('Not connected to ElevenLabs backend')
      return
    }

    try {
      this.ws.send(JSON.stringify({
        type: 'text_message',
        text: text
      }))
      
    } catch (error) {
      console.error('Error sending text message:', error)
      this.state.error = 'Failed to send text message'
      this.callbacks.onError?.(this.state.error)
    }
  }

  /**
   * Get current conversation state
   */
  getState(): RealTimeConversationState {
    return { ...this.state }
  }

  /**
   * Initialize audio context for real-time audio processing
   */
  private async initializeAudioContext(): Promise<void> {
    try {
      const AudioContextClass = window.AudioContext || (window as any).webkitAudioContext
      if (!AudioContextClass) {
        throw new Error('AudioContext not supported in this browser')
      }

      this.audioContext = new AudioContextClass({
        sampleRate: 16000 // ElevenLabs recommended sample rate
      })

      // Resume context if suspended
      if (this.audioContext.state === 'suspended') {
        await this.audioContext.resume()
      }

    } catch (error) {
      throw new Error(`Failed to initialize audio context: ${error instanceof Error ? error.message : 'Unknown error'}`)
    }
  }

  /**
   * Get user media stream
   */
  private async getUserMedia(): Promise<void> {
    try {
      // Check if getUserMedia is available
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error('getUserMedia is not supported in this browser or context')
      }
      
      this.mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true
        }
      })

      // Setup audio analysis
      if (this.audioContext) {
        const source = this.audioContext.createMediaStreamSource(this.mediaStream)
        this.analyser = this.audioContext.createAnalyser()
        this.analyser.fftSize = 256
        this.analyser.smoothingTimeConstant = 0.8
        
        source.connect(this.analyser)
        
        const bufferLength = this.analyser.frequencyBinCount
        this.dataArray = new Uint8Array(bufferLength)
      }

    } catch (error) {
      throw new Error(`Failed to get microphone access: ${error instanceof Error ? error.message : 'Unknown error'}`)
    }
  }

  /**
   * Connect to ElevenLabs Real-time API via our backend
   */
  private async connectToElevenLabs(config: ElevenLabsRealTimeConfig, conversationId: number): Promise<void> {
    return new Promise((resolve, reject) => {
      try {
        // Use our backend WebSocket instead of direct ElevenLabs API
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
        const host = window.location.host
        const ecosystemId = localStorage.getItem('ecosystemId') || '1'
        const token = localStorage.getItem('access_token')
        console.log('🎤 WebSocket connection - token:', token ? `${token.substring(0, 20)}...` : 'null')
        
        // Add authentication token as query parameter
        const wsUrl = `${protocol}//${host}/api/elevenlabs/realtime/${ecosystemId}/${conversationId}?token=${encodeURIComponent(token || '')}`
        console.log('🎤 WebSocket URL:', wsUrl.replace(/token=[^&]+/, 'token=***'))
        this.ws = new WebSocket(wsUrl)

        this.ws.onopen = () => {
          console.log('Connected to ElevenLabs Real-time API via backend')
          
          // Send start conversation message
          this.ws!.send(JSON.stringify({
            type: 'start_conversation',
            voice_id: config.voiceId,
            model_id: config.modelId,
            voice_settings: config.voiceSettings,
            agent_config: config.agentConfig
          }))
          
          // Resolve the promise to indicate connection is established
          resolve()
        }

        this.ws.onmessage = (event) => {
          try {
            const data = JSON.parse(event.data)
            this.handleElevenLabsMessage(data)
          } catch (error) {
            console.error('Error parsing ElevenLabs message:', error)
          }
        }

        this.ws.onclose = (event) => {
          console.log('ElevenLabs connection closed:', event.code, event.reason)
          this.state.isConnected = false
          this.callbacks.onConnectionClosed?.()
        }

        this.ws.onerror = (error) => {
          console.error('ElevenLabs WebSocket error:', error)
          this.state.error = 'WebSocket connection error'
          this.callbacks.onError?.(this.state.error)
          reject(new Error('WebSocket connection failed'))
        }

        // Set up connection timeout
        setTimeout(() => {
          if (!this.state.isConnected) {
            reject(new Error('Connection timeout'))
          }
        }, 10000)

      } catch (error) {
        reject(error)
      }
    })
  }

  /**
   * Handle messages from our backend ElevenLabs service
   */
  private handleElevenLabsMessage(data: any): void {
    switch (data.type) {
      case 'connection_established':
        this.state.connectionId = data.connection_id
        this.state.isConnected = true
        this.state.isConnecting = false
        console.log('Connection established:', data.connection_id)
        this.callbacks.onConnectionEstablished?.(data.connection_id)
        break

      case 'conversation_started':
        this.state.connectionId = data.connection_id
        this.state.isConnected = true
        this.state.isConnecting = false
        console.log('Conversation started:', data.connection_id)
        this.callbacks.onConnectionEstablished?.(data.connection_id)
        break

      case 'audio_response':
        // Handle incoming audio from agent
        this.handleAgentAudio(data.data)
        break

      case 'transcript':
        // Handle transcript updates
        this.callbacks.onTranscript?.(data.text)
        break

      case 'agent_response':
        // Handle agent text response
        this.callbacks.onAgentResponse?.(data.text)
        break

      case 'user_started_speaking':
        this.state.isUserSpeaking = true
        this.callbacks.onUserStartedSpeaking?.()
        break

      case 'user_stopped_speaking':
        this.state.isUserSpeaking = false
        this.callbacks.onUserStoppedSpeaking?.()
        break

      case 'agent_started_speaking':
        this.state.isAgentSpeaking = true
        this.callbacks.onAgentStartedSpeaking?.()
        break

      case 'agent_stopped_speaking':
        this.state.isAgentSpeaking = false
        this.callbacks.onAgentStoppedSpeaking?.()
        break

      case 'error':
        this.state.error = data.error
        this.callbacks.onError?.(data.error)
        break

      default:
        console.log('Unknown backend message type:', data.type)
    }
  }

  /**
   * Handle incoming audio from agent
   */
  private handleAgentAudio(audioData: string): void {
    try {
      // Convert base64 to ArrayBuffer
      const binaryString = atob(audioData)
      const bytes = new Uint8Array(binaryString.length)
      for (let i = 0; i < binaryString.length; i++) {
        bytes[i] = binaryString.charCodeAt(i)
      }
      
      // Create audio blob and play
      const audioBlob = new Blob([bytes], { type: 'audio/mpeg' })
      const audioUrl = URL.createObjectURL(audioBlob)
      const audio = new Audio(audioUrl)
      
      audio.onended = () => {
        URL.revokeObjectURL(audioUrl)
      }
      
      audio.play().catch(error => {
        console.error('Error playing agent audio:', error)
      })
      
    } catch (error) {
      console.error('Error handling agent audio:', error)
    }
  }

  /**
   * Start audio monitoring for voice activity detection
   */
  private startAudioMonitoring(): void {
    if (!this.analyser || !this.dataArray) {
      return
    }

    const monitor = () => {
      if (!this.analyser || !this.dataArray) {
        return
      }

      this.analyser.getByteFrequencyData(this.dataArray)
      
      // Calculate audio level
      const sum = this.dataArray.reduce((acc, value) => acc + value, 0)
      const average = sum / this.dataArray.length
      const normalizedLevel = average / 255
      
      this.state.audioLevel = normalizedLevel
      this.callbacks.onAudioLevel?.(normalizedLevel)
      
      // Voice activity detection
      const isVoiceActive = normalizedLevel > 0.1
      if (isVoiceActive !== this.state.isVoiceActive) {
        this.state.isVoiceActive = isVoiceActive
        this.callbacks.onVoiceActivity?.(isVoiceActive)
      }
      
      this.animationFrameId = requestAnimationFrame(monitor)
    }
    
    monitor()
  }

  /**
   * Stop audio monitoring
   */
  private stopAudioMonitoring(): void {
    if (this.animationFrameId) {
      cancelAnimationFrame(this.animationFrameId)
      this.animationFrameId = null
    }
  }
}

// Export singleton instance
export const elevenLabsRealTimeService = new ElevenLabsRealTimeService()

```

### frontend\src\services\realtimeVoiceChatService.ts
**Size:** 13244 bytes | **Lines:** 480 | **Modified:** 2025-09-12T22:18:08.043090

```
/**
 * Real-time Voice Chat Service
 * Handles real-time voice chat using LaborForge agents with ElevenLabs TTS/STT
 */

export interface VoiceChatConfig {
  voiceId: string
  modelId: string
  agentId: number
  deviceId?: string // Microphone device ID
  voiceSettings: {
    stability: number
    similarity_boost: number
    style?: number
    use_speaker_boost?: boolean
  }
}

export interface VoiceChatState {
  isConnected: boolean
  isConnecting: boolean
  isProcessing: boolean
  isUserSpeaking: boolean
  isAgentSpeaking: boolean
  sessionId: string | null
  error: string | null
  audioLevel: number
  isVoiceActive: boolean
}

export interface VoiceChatCallbacks {
  onConnectionEstablished?: (sessionId: string) => void
  onConnectionClosed?: () => void
  onUserStartedSpeaking?: () => void
  onUserStoppedSpeaking?: () => void
  onAgentStartedSpeaking?: () => void
  onAgentStoppedSpeaking?: () => void
  onAudioLevel?: (level: number) => void
  onVoiceActivity?: (isActive: boolean) => void
  onError?: (error: string) => void
  onTranscript?: (transcript: string) => void
  onAgentResponse?: (response: string) => void
  onAudioResponse?: (audioBlob: Blob) => void
}

export class RealtimeVoiceChatService {
  private ws: WebSocket | null = null
  private state: VoiceChatState = {
    isConnected: false,
    isConnecting: false,
    isProcessing: false,
    isUserSpeaking: false,
    isAgentSpeaking: false,
    sessionId: null,
    error: null,
    audioLevel: 0,
    isVoiceActive: false
  }
  
  private callbacks: VoiceChatCallbacks = {}
  private mediaRecorder: MediaRecorder | null = null
  private audioContext: AudioContext | null = null
  private analyser: AnalyserNode | null = null
  private microphone: MediaStreamAudioSourceNode | null = null
  private stream: MediaStream | null = null
  private audioChunks: Blob[] = []
  private isRecording = false
  private recordingTimer: NodeJS.Timeout | null = null

  constructor() {
    this.setupAudioContext()
  }

  async connect(
    ecosystemId: number,
    conversationId: number,
    token: string,
    callbacks: VoiceChatCallbacks = {}
  ): Promise<void> {
    if (this.state.isConnecting || this.state.isConnected) {
      throw new Error('Already connecting or connected')
    }

    this.callbacks = callbacks
    this.state.isConnecting = true
    this.state.error = null

    try {
      const wsUrl = `wss://laborforge.local:8080/api/elevenlabs/realtime/${ecosystemId}/${conversationId}?token=${token}`
      this.ws = new WebSocket(wsUrl)

      this.ws.onopen = () => {
        this.state.isConnected = true
        this.state.isConnecting = false
        console.log('Real-time voice chat connected')
      }

      this.ws.onmessage = (event) => {
        this.handleWebSocketMessage(event.data)
      }

      this.ws.onclose = () => {
        this.state.isConnected = false
        this.state.isConnecting = false
        this.state.sessionId = null
        console.log('Real-time voice chat disconnected')
        this.callbacks.onConnectionClosed?.()
      }

      this.ws.onerror = (error) => {
        this.state.isConnecting = false
        this.state.error = 'Connection failed'
        console.error('WebSocket error:', error)
        this.callbacks.onError?.('Connection failed')
      }

    } catch (error) {
      this.state.isConnecting = false
      this.state.error = 'Failed to connect'
      console.error('Connection error:', error)
      throw error
    }
  }

  async startSession(config: VoiceChatConfig): Promise<void> {
    if (!this.ws || !this.state.isConnected) {
      throw new Error('Not connected to WebSocket')
    }

    const message = {
      type: 'start_conversation',
      voice_id: config.voiceId,
      model_id: config.modelId,
      voice_settings: config.voiceSettings
    }

    this.ws.send(JSON.stringify(message))
  }

  async startRecording(deviceId?: string): Promise<void> {
    if (this.isRecording) {
      return
    }

    try {
      const constraints: MediaStreamConstraints = {
        audio: {
          deviceId: deviceId ? { exact: deviceId } : undefined,
          echoCancellation: true,
          noiseSuppression: true,
          sampleRate: 16000
        }
      }
      
      this.stream = await navigator.mediaDevices.getUserMedia(constraints)

      this.mediaRecorder = new MediaRecorder(this.stream, {
        mimeType: 'audio/webm;codecs=opus'
      })

      this.audioChunks = []
      this.isRecording = true
      this.state.isUserSpeaking = true

      // Send audio chunks in real-time for better responsiveness
      this.mediaRecorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          this.audioChunks.push(event.data)
          // Process and send audio in chunks to avoid memory issues
          this.processAudioChunk(event.data)
        }
      }

      this.mediaRecorder.onstop = () => {
        this.processRecording()
      }

      // Start recording with time slices for chunked audio
      this.mediaRecorder.start(1000) // Send data every 1 second
      this.callbacks.onUserStartedSpeaking?.()

      // Auto-stop recording after 5 seconds of silence or 30 seconds max
      this.startRecordingTimer()

    } catch (error) {
      console.error('Error starting recording:', error)
      this.callbacks.onError?.('Failed to start recording')
    }
  }

  async stopRecording(): Promise<void> {
    if (!this.isRecording || !this.mediaRecorder) {
      return
    }

    this.isRecording = false
    this.state.isUserSpeaking = false
    this.state.isProcessing = true

    if (this.recordingTimer) {
      clearTimeout(this.recordingTimer)
      this.recordingTimer = null
    }

    this.mediaRecorder.stop()
    this.callbacks.onUserStoppedSpeaking?.()
  }

  async getAvailableMicrophones(): Promise<MediaDeviceInfo[]> {
    try {
      const devices = await navigator.mediaDevices.enumerateDevices()
      return devices.filter(device => device.kind === 'audioinput')
    } catch (error) {
      console.error('Error getting microphones:', error)
      return []
    }
  }

  async stopSession(): Promise<void> {
    if (!this.ws || !this.state.isConnected) {
      return
    }

    const message = {
      type: 'stop_conversation'
    }

    this.ws.send(JSON.stringify(message))
  }

  async disconnect(): Promise<void> {
    if (this.mediaRecorder && this.isRecording) {
      this.stopRecording()
    }

    if (this.stream) {
      this.stream.getTracks().forEach(track => track.stop())
      this.stream = null
    }

    if (this.audioContext) {
      await this.audioContext.close()
      this.audioContext = null
    }

    if (this.ws) {
      this.ws.close()
      this.ws = null
    }

    this.state.isConnected = false
    this.state.isConnecting = false
    this.state.sessionId = null
    this.state.error = null
  }

  private setupAudioContext(): void {
    try {
      this.audioContext = new (window.AudioContext || (window as any).webkitAudioContext)()
      this.analyser = this.audioContext.createAnalyser()
      this.analyser.fftSize = 256
      
      // Start monitoring audio levels
      this.monitorAudioLevel()
    } catch (error) {
      console.error('Error setting up audio context:', error)
    }
  }

  private monitorAudioLevel(): void {
    if (!this.analyser) return

    const dataArray = new Uint8Array(this.analyser.frequencyBinCount)
    
    const checkLevel = () => {
      if (this.analyser && this.stream) {
        this.analyser.getByteFrequencyData(dataArray)
        
        // Calculate average audio level
        let sum = 0
        for (let i = 0; i < dataArray.length; i++) {
          sum += dataArray[i]
        }
        const average = sum / dataArray.length
        const level = average / 255 // Normalize to 0-1
        
        this.state.audioLevel = level
        this.state.isVoiceActive = level > 0.01 // Threshold for voice activity
        
        this.callbacks.onAudioLevel?.(level)
        this.callbacks.onVoiceActivity?.(this.state.isVoiceActive)
        
        // Auto-stop recording if voice activity stops for 2 seconds
        if (this.isRecording && level < 0.01) {
          if (!this.recordingTimer) {
            this.recordingTimer = setTimeout(() => {
              this.stopRecording()
            }, 2000)
          }
        } else if (this.recordingTimer && level > 0.01) {
          clearTimeout(this.recordingTimer)
          this.recordingTimer = null
        }
      }
      
      requestAnimationFrame(checkLevel)
    }
    
    checkLevel()
  }

  private startRecordingTimer(): void {
    // Auto-stop recording after 30 seconds maximum
    this.recordingTimer = setTimeout(() => {
      if (this.isRecording) {
        this.stopRecording()
      }
    }, 30000)
  }

  private async processRecording(): Promise<void> {
    if (this.audioChunks.length === 0) {
      this.state.isProcessing = false
      return
    }

    try {
      // Combine audio chunks
      const audioBlob = new Blob(this.audioChunks, { type: 'audio/webm' })
      this.audioChunks = []

      // Convert to base64 in chunks to avoid stack overflow
      const arrayBuffer = await audioBlob.arrayBuffer()
      const base64Audio = await this.arrayBufferToBase64(arrayBuffer)

      // Send to server
      if (this.ws && this.state.isConnected) {
        const message = {
          type: 'audio_chunk',
          data: base64Audio
        }

        this.ws.send(JSON.stringify(message))
      }

    } catch (error) {
      console.error('Error processing recording:', error)
      this.callbacks.onError?.('Failed to process audio')
      this.state.isProcessing = false
    }
  }

  private async arrayBufferToBase64(buffer: ArrayBuffer): Promise<string> {
    const bytes = new Uint8Array(buffer)
    const chunkSize = 8192 // Process in 8KB chunks
    let result = ''
    
    for (let i = 0; i < bytes.length; i += chunkSize) {
      const chunk = bytes.slice(i, i + chunkSize)
      result += btoa(String.fromCharCode(...chunk))
    }
    
    return result
  }

  private async processAudioChunk(audioChunk: Blob): Promise<void> {
    try {
      // Convert chunk to base64
      const arrayBuffer = await audioChunk.arrayBuffer()
      const base64Audio = await this.arrayBufferToBase64(arrayBuffer)

      // Send chunk to server immediately for real-time processing
      if (this.ws && this.state.isConnected) {
        const message = {
          type: 'audio_chunk',
          data: base64Audio,
          isChunk: true // Flag to indicate this is a chunk, not final audio
        }

        this.ws.send(JSON.stringify(message))
      }
    } catch (error) {
      console.error('Error processing audio chunk:', error)
    }
  }

  private handleWebSocketMessage(data: string): void {
    try {
      const message = JSON.parse(data)
      
      switch (message.type) {
        case 'connection_established':
          this.state.sessionId = message.connection_id
          this.callbacks.onConnectionEstablished?.(message.connection_id)
          break

        case 'conversation_started':
          console.log('Voice conversation started')
          break

        case 'transcript':
          this.callbacks.onTranscript?.(message.text)
          break

        case 'agent_response':
          this.callbacks.onAgentResponse?.(message.response)
          break

        case 'audio_response':
          this.handleAudioResponse(message.audio_data)
          break

        case 'conversation_stopped':
          this.state.isProcessing = false
          break

        case 'error':
          this.state.error = message.error
          this.state.isProcessing = false
          this.callbacks.onError?.(message.error)
          break

        default:
          console.log('Unknown message type:', message.type)
      }
    } catch (error) {
      console.error('Error parsing WebSocket message:', error)
    }
  }

  private handleAudioResponse(base64Audio: string): void {
    try {
      // Convert base64 to blob
      const binaryString = atob(base64Audio)
      const bytes = new Uint8Array(binaryString.length)
      for (let i = 0; i < binaryString.length; i++) {
        bytes[i] = binaryString.charCodeAt(i)
      }
      const audioBlob = new Blob([bytes], { type: 'audio/mpeg' })

      // Play audio
      this.playAudio(audioBlob)
      
      // Notify callback
      this.callbacks.onAudioResponse?.(audioBlob)

    } catch (error) {
      console.error('Error handling audio response:', error)
    }
  }

  private playAudio(audioBlob: Blob): void {
    const audio = new Audio()
    const audioUrl = URL.createObjectURL(audioBlob)
    
    audio.src = audioUrl
    audio.play()
    
    this.state.isAgentSpeaking = true
    this.callbacks.onAgentStartedSpeaking?.()
    
    audio.onended = () => {
      this.state.isAgentSpeaking = false
      this.callbacks.onAgentStoppedSpeaking?.()
      URL.revokeObjectURL(audioUrl)
    }
    
    audio.onerror = () => {
      this.state.isAgentSpeaking = false
      this.callbacks.onAgentStoppedSpeaking?.()
      URL.revokeObjectURL(audioUrl)
    }
  }

  getState(): VoiceChatState {
    return { ...this.state }
  }
}

export default RealtimeVoiceChatService

```

### frontend\src\services\voiceApi.ts
**Size:** 7823 bytes | **Lines:** 320 | **Modified:** 2025-09-12T22:18:06.414963

```
/**
 * Voice API Service
 * Handles all voice-related API calls
 */

export interface VoiceSession {
  session_token: string
  conversation_id: number
  expires_at: string
  created_at: string
}

export interface VoiceMessageRequest {
  conversation_id: number
  session_token?: string
  mode: 'voice' | 'upload' | 'text'
  metadata?: Record<string, any>
}

export interface VoiceMessageResponse {
  message_id: number
  conversation_id: number
  user_audio_url?: string
  transcript?: string
  agent_response: string
  tts_audio_url?: string
  session_token: string
  duration_ms?: number
  created_at: string
  metadata: Record<string, any>
}

export interface VoiceMessageListResponse {
  messages: VoiceMessageResponse[]
  total_count: number
  has_more: boolean
}

export class VoiceApiService {
  private baseUrl: string

  constructor(baseUrl: string = '/api') {
    this.baseUrl = baseUrl
  }

  /**
   * Create a new voice session
   */
  async createVoiceSession(conversationId: number, ecosystemId: number): Promise<VoiceSession> {
    const response = await fetch(`${this.baseUrl}/voice/conversations/${conversationId}/voice-session`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${localStorage.getItem('access_token')}`,
        'X-Ecosystem-ID': ecosystemId.toString(),
      },
    })

    if (!response.ok) {
      const errorData = await response.json()
      throw new Error(errorData.detail || 'Failed to create voice session')
    }

    return response.json()
  }

  /**
   * Send a voice message
   */
  async sendVoiceMessage(
    conversationId: number,
    audioFile: File,
    sessionToken?: string,
    mode: 'voice' | 'upload' | 'text' = 'voice',
    metadata?: Record<string, any>
  ): Promise<VoiceMessageResponse> {
    const formData = new FormData()
    formData.append('audio_file', audioFile)
    
    if (sessionToken) {
      formData.append('session_token', sessionToken)
    }
    
    formData.append('mode', mode)
    
    if (metadata) {
      formData.append('metadata', JSON.stringify(metadata))
    }

    const response = await fetch(`${this.baseUrl}/voice/conversations/${conversationId}/voice-message`, {
      method: 'POST',
      body: formData,
    })

    if (!response.ok) {
      const errorData = await response.json()
      throw new Error(errorData.detail || 'Failed to send voice message')
    }

    return response.json()
  }

  /**
   * Get voice messages for a conversation
   */
  async getVoiceMessages(
    conversationId: number,
    limit: number = 50,
    offset: number = 0,
    sessionToken?: string
  ): Promise<VoiceMessageListResponse> {
    const params = new URLSearchParams({
      limit: limit.toString(),
      offset: offset.toString(),
    })

    if (sessionToken) {
      params.append('session_token', sessionToken)
    }

    const response = await fetch(
      `${this.baseUrl}/voice/conversations/${conversationId}/voice-messages?${params}`,
      {
        method: 'GET',
        headers: {
          'Content-Type': 'application/json',
        },
      }
    )

    if (!response.ok) {
      const errorData = await response.json()
      throw new Error(errorData.detail || 'Failed to get voice messages')
    }

    return response.json()
  }

  /**
   * Get voice session status
   */
  async getVoiceSessionStatus(
    conversationId: number,
    sessionToken: string
  ): Promise<{
    session_token: string
    conversation_id: number
    is_active: boolean
    created_at: string
    expires_at: string
  }> {
    const response = await fetch(
      `${this.baseUrl}/voice/conversations/${conversationId}/voice-session/status?session_token=${sessionToken}`,
      {
        method: 'GET',
        headers: {
          'Content-Type': 'application/json',
        },
      }
    )

    if (!response.ok) {
      const errorData = await response.json()
      throw new Error(errorData.detail || 'Failed to get voice session status')
    }

    return response.json()
  }

  /**
   * Cleanup voice session
   */
  async cleanupVoiceSession(conversationId: number, sessionToken: string): Promise<void> {
    const response = await fetch(
      `${this.baseUrl}/voice/conversations/${conversationId}/voice-session?session_token=${sessionToken}`,
      {
        method: 'DELETE',
        headers: {
          'Content-Type': 'application/json',
        },
      }
    )

    if (!response.ok) {
      const errorData = await response.json()
      throw new Error(errorData.detail || 'Failed to cleanup voice session')
    }
  }

  /**
   * Send voice message with streaming response
   */
  async sendVoiceMessageStream(
    conversationId: number,
    audioFile: File,
    sessionToken?: string,
    mode: 'voice' | 'upload' | 'text' = 'voice',
    metadata?: Record<string, any>,
    onProgress?: (data: any) => void
  ): Promise<VoiceMessageResponse> {
    const formData = new FormData()
    formData.append('audio_file', audioFile)
    
    if (sessionToken) {
      formData.append('session_token', sessionToken)
    }
    
    formData.append('mode', mode)
    
    if (metadata) {
      formData.append('metadata', JSON.stringify(metadata))
    }

    const response = await fetch(`${this.baseUrl}/voice/conversations/${conversationId}/voice-message/stream`, {
      method: 'POST',
      body: formData,
    })

    if (!response.ok) {
      const errorData = await response.json()
      throw new Error(errorData.detail || 'Failed to send voice message')
    }

    // Handle streaming response
    const reader = response.body?.getReader()
    if (!reader) {
      throw new Error('No response body')
    }

    const decoder = new TextDecoder()
    let buffer = ''
    let result: VoiceMessageResponse | null = null

    while (true) {
      const { done, value } = await reader.read()
      
      if (done) {
        break
      }

      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          try {
            const data = JSON.parse(line.slice(6))
            
            if (onProgress) {
              onProgress(data)
            }

            if (data.type === 'complete') {
              // Extract final result from the last message
              result = data.result || result
            }
          } catch (e) {
            console.error('Error parsing streaming data:', e)
          }
        }
      }
    }

    if (!result) {
      throw new Error('No result received from streaming response')
    }

    return result
  }

  /**
   * Create WebSocket connection for real-time voice streaming
   */
  createVoiceWebSocket(
    conversationId: number,
    sessionToken: string,
    ecosystemId: number,
    onMessage?: (data: any) => void,
    onError?: (error: Event) => void,
    onClose?: (event: CloseEvent) => void
  ): WebSocket {
    const wsUrl = `${this.baseUrl.replace('http', 'ws')}/voice/conversations/${conversationId}/voice-stream?session_token=${sessionToken}&ecosystem_id=${ecosystemId}`
    
    const ws = new WebSocket(wsUrl)
    
    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        if (onMessage) {
          onMessage(data)
        }
      } catch (e) {
        console.error('Error parsing WebSocket message:', e)
      }
    }
    
    ws.onerror = (error) => {
      console.error('WebSocket error:', error)
      if (onError) {
        onError(error)
      }
    }
    
    ws.onclose = (event) => {
      console.log('WebSocket closed:', event)
      if (onClose) {
        onClose(event)
      }
    }
    
    return ws
  }
}

// Export singleton instance
export const voiceApi = new VoiceApiService()




```

## Frontend Hooks

### frontend\src\hooks\useElevenLabsRealTimeConversation.ts
**Size:** 9137 bytes | **Lines:** 354 | **Modified:** 2025-09-12T22:18:07.804726

```
import { useState, useCallback, useEffect, useRef, useMemo } from 'react'
import { elevenLabsRealTimeService, ElevenLabsRealTimeConfig, RealTimeConversationCallbacks } from '../services/elevenLabsRealTimeService'

export interface RealTimeConversationOptions {
  autoStart?: boolean
  onMessage?: (message: { type: 'user' | 'agent', content: string, timestamp: Date }) => void
  onError?: (error: string) => void
  onStatus?: (status: string) => void
}

export interface RealTimeConversationState {
  isConnected: boolean
  isConnecting: boolean
  isUserSpeaking: boolean
  isAgentSpeaking: boolean
  connectionId: string | null
  error: string | null
  audioLevel: number
  isVoiceActive: boolean
  status: string
  messages: Array<{ type: 'user' | 'agent', content: string, timestamp: Date }>
}

export const useElevenLabsRealTimeConversation = (
  conversationId: number,
  config: ElevenLabsRealTimeConfig,
  options: RealTimeConversationOptions = {}
) => {
  console.log('🎤 useElevenLabsRealTimeConversation called - conversationId:', conversationId, 'config:', config);
  const {
    autoStart = true,
    onMessage,
    onError,
    onStatus
  } = options

  const [state, setState] = useState<RealTimeConversationState>({
    isConnected: false,
    isConnecting: false,
    isUserSpeaking: false,
    isAgentSpeaking: false,
    connectionId: null,
    error: null,
    audioLevel: 0,
    isVoiceActive: false,
    status: 'Ready',
    messages: []
  })

  const audioChunksRef = useRef<ArrayBuffer[]>([])
  const isRecordingRef = useRef(false)
  const mediaRecorderRef = useRef<MediaRecorder | null>(null)

  // Callbacks for ElevenLabs service
  const callbacks: RealTimeConversationCallbacks = useMemo(() => ({
    onConnectionEstablished: (connectionId) => {
      setState(prev => ({
        ...prev,
        isConnected: true,
        isConnecting: false,
        connectionId,
        status: 'Connected',
        error: null
      }))
      onStatus?.('Connected to real-time voice chat')
    },

    onConnectionClosed: () => {
      setState(prev => ({
        ...prev,
        isConnected: false,
        isConnecting: false,
        status: 'Disconnected'
      }))
      onStatus?.('Disconnected from voice chat')
    },

    onUserStartedSpeaking: () => {
      setState(prev => ({
        ...prev,
        isUserSpeaking: true,
        status: 'User speaking...'
      }))
      onStatus?.('User started speaking')
    },

    onUserStoppedSpeaking: () => {
      setState(prev => ({
        ...prev,
        isUserSpeaking: false,
        status: 'Processing...'
      }))
      onStatus?.('User stopped speaking')
    },

    onAgentStartedSpeaking: () => {
      setState(prev => ({
        ...prev,
        isAgentSpeaking: true,
        status: 'Agent responding...'
      }))
      onStatus?.('Agent started speaking')
    },

    onAgentStoppedSpeaking: () => {
      setState(prev => ({
        ...prev,
        isAgentSpeaking: false,
        status: 'Ready'
      }))
      onStatus?.('Agent finished speaking')
    },

    onAudioLevel: (level) => {
      setState(prev => ({
        ...prev,
        audioLevel: level
      }))
    },

    onVoiceActivity: (isActive) => {
      setState(prev => ({
        ...prev,
        isVoiceActive: isActive
      }))
    },

    onError: (error) => {
      setState(prev => ({
        ...prev,
        error,
        status: 'Error'
      }))
      onError?.(error)
    },

    onTranscript: (transcript) => {
      const message = {
        type: 'user' as const,
        content: transcript,
        timestamp: new Date()
      }
      
      setState(prev => ({
        ...prev,
        messages: [...prev.messages, message]
      }))
      
      onMessage?.(message)
    },

    onAgentResponse: (response) => {
      const message = {
        type: 'agent' as const,
        content: response,
        timestamp: new Date()
      }
      
      setState(prev => ({
        ...prev,
        messages: [...prev.messages, message]
      }))
      
      onMessage?.(message)
    }
  }), [onStatus, onError, onMessage])

  // Start conversation
  const startConversation = useCallback(async () => {
    console.log('🎤 startConversation called - state:', state);
    if (state.isConnected || state.isConnecting) {
      console.log('🎤 Already connected or connecting, returning');
      return
    }

    try {
      console.log('🎤 Starting conversation with config:', config, 'conversationId:', conversationId);
      setState(prev => ({
        ...prev,
        isConnecting: true,
        status: 'Connecting...',
        error: null
      }))

      await elevenLabsRealTimeService.startConversation(config, conversationId, callbacks)
      
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Failed to start conversation'
      setState(prev => ({
        ...prev,
        isConnecting: false,
        error: errorMessage,
        status: 'Error'
      }))
      onError?.(errorMessage)
    }
  }, [state.isConnected, state.isConnecting, config, conversationId, callbacks, onError])

  // Stop conversation
  const stopConversation = useCallback(async () => {
    if (!state.isConnected) {
      return
    }

    try {
      await elevenLabsRealTimeService.stopConversation()
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Failed to stop conversation'
      onError?.(errorMessage)
    }
  }, [state.isConnected, onError])

  // Send text message
  const sendTextMessage = useCallback((text: string) => {
    if (!state.isConnected) {
      onError?.('Not connected to voice chat')
      return
    }

    try {
      elevenLabsRealTimeService.sendTextMessage(text)
      
      const message = {
        type: 'user' as const,
        content: text,
        timestamp: new Date()
      }
      
      setState(prev => ({
        ...prev,
        messages: [...prev.messages, message]
      }))
      
      onMessage?.(message)
      
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Failed to send text message'
      onError?.(errorMessage)
    }
  }, [state.isConnected, onMessage, onError])

  // Start continuous audio streaming
  const startAudioStreaming = useCallback(async () => {
    if (!state.isConnected) {
      onError?.('Not connected to voice chat')
      return
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true
        }
      })

      const mediaRecorder = new MediaRecorder(stream, {
        mimeType: 'audio/webm;codecs=opus'
      })

      mediaRecorderRef.current = mediaRecorder
      audioChunksRef.current = []
      isRecordingRef.current = true

      mediaRecorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          audioChunksRef.current.push(event.data)
          
          // Convert to ArrayBuffer and send
          event.data.arrayBuffer().then(arrayBuffer => {
            elevenLabsRealTimeService.sendAudio(arrayBuffer)
          })
        }
      }

      mediaRecorder.start(100) // Send data every 100ms
      
      setState(prev => ({
        ...prev,
        status: 'Streaming audio...'
      }))
      
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Failed to start audio streaming'
      onError?.(errorMessage)
    }
  }, [state.isConnected, onError])

  // Stop audio streaming
  const stopAudioStreaming = useCallback(() => {
    if (mediaRecorderRef.current && isRecordingRef.current) {
      mediaRecorderRef.current.stop()
      isRecordingRef.current = false
      
      // Stop all tracks
      if (mediaRecorderRef.current.stream) {
        mediaRecorderRef.current.stream.getTracks().forEach(track => track.stop())
      }
      
      setState(prev => ({
        ...prev,
        status: 'Ready'
      }))
    }
  }, [])

  // Clear messages
  const clearMessages = useCallback(() => {
    setState(prev => ({
      ...prev,
      messages: []
    }))
  }, [])

  // Auto-start if enabled
  useEffect(() => {
    console.log('🎤 Auto-start check - autoStart:', autoStart, 'isConnected:', state.isConnected, 'isConnecting:', state.isConnecting);
    if (autoStart && !state.isConnected && !state.isConnecting) {
      console.log('🎤 Auto-starting conversation...');
      startConversation()
    }
  }, [autoStart, state.isConnected, state.isConnecting, startConversation])

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      if (state.isConnected) {
        stopConversation()
      }
      if (isRecordingRef.current) {
        stopAudioStreaming()
      }
    }
  }, [])

  return {
    // State
    ...state,
    
    // Actions
    startConversation,
    stopConversation,
    sendTextMessage,
    startAudioStreaming,
    stopAudioStreaming,
    clearMessages,
    
    // Service state
    serviceState: elevenLabsRealTimeService.getState()
  }
}

```

### frontend\src\hooks\useVoiceChatModal.ts
**Size:** 6769 bytes | **Lines:** 240 | **Modified:** 2025-09-11T21:59:01.957855

```
import { useState, useCallback, useRef } from 'react';
import { useVoiceChat } from '../components/voice/hooks/useVoiceChat';

interface VoiceChatModalState {
  isOpen: boolean;
  isRecording: boolean;
  currentTranscription: string;
  error: string | null;
  audioLevel: number;
}

export const useVoiceChatModal = () => {
  const [modalState, setModalState] = useState<VoiceChatModalState>({
    isOpen: false,
    isRecording: false,
    currentTranscription: '',
    error: null,
    audioLevel: 0
  });

  const audioContextRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const animationRef = useRef<number | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);

  // Get existing voice chat functionality
  const {
    isRecording: voiceChatRecording,
    hasMicrophonePermission,
    startRecording: startVoiceRecording,
    stopRecording: stopVoiceRecording,
    voiceSettings,
    mode: voiceMode,
    requestMicrophonePermission,
    checkMicrophonePermission
  } = useVoiceChat();

  const openModal = useCallback(() => {
    console.log('🎤 Opening voice chat modal...');
    setModalState(prev => ({ ...prev, isOpen: true, error: null }));
  }, []);

  const closeModal = useCallback(() => {
    // Stop any ongoing recording
    if (modalState.isRecording) {
      stopVoiceRecording();
    }
    
    // Clean up audio resources
    cleanupAudioResources();
    
    setModalState({
      isOpen: false,
      isRecording: false,
      currentTranscription: '',
      error: null,
      audioLevel: 0
    });
  }, [modalState.isRecording, stopVoiceRecording]);

  const cleanupAudioResources = useCallback(() => {
    if (animationRef.current) {
      cancelAnimationFrame(animationRef.current);
      animationRef.current = null;
    }
    
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach(track => track.stop());
      mediaStreamRef.current = null;
    }
    
    if (audioContextRef.current && audioContextRef.current.state !== 'closed') {
      audioContextRef.current.close();
      audioContextRef.current = null;
    }
    
    analyserRef.current = null;
  }, []);

  const initializeAudioAnalysis = useCallback(async () => {
    try {
      if (!hasMicrophonePermission) {
        throw new Error('Microphone permission not granted');
      }

      // Clean up any existing audio context first
      if (audioContextRef.current) {
        await cleanupAudioResources();
      }

      // Get user media
      const stream = await navigator.mediaDevices.getUserMedia({ 
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true
        } 
      });
      
      mediaStreamRef.current = stream;

      // Create audio context with proper error handling
      const AudioContextClass = window.AudioContext || (window as any).webkitAudioContext;
      if (!AudioContextClass) {
        throw new Error('Web Audio API not supported');
      }

      audioContextRef.current = new AudioContextClass();
      
      // Resume audio context if suspended
      if (audioContextRef.current.state === 'suspended') {
        await audioContextRef.current.resume();
      }
      
      const source = audioContextRef.current.createMediaStreamSource(stream);
      
      // Create analyser
      analyserRef.current = audioContextRef.current.createAnalyser();
      analyserRef.current.fftSize = 256;
      analyserRef.current.smoothingTimeConstant = 0.8;
      
      source.connect(analyserRef.current);
      
      // Start audio level monitoring
      startAudioLevelMonitoring();
      
      return true;
    } catch (error) {
      console.error('Failed to initialize audio analysis:', error);
      setModalState(prev => ({ 
        ...prev, 
        error: error instanceof Error ? error.message : 'Failed to access microphone' 
      }));
      return false;
    }
  }, [hasMicrophonePermission]);

  const startAudioLevelMonitoring = useCallback(() => {
    if (!analyserRef.current) return;
    
    const bufferLength = analyserRef.current.frequencyBinCount;
    const dataArray = new Uint8Array(bufferLength);
    
    const updateAudioLevel = () => {
      if (!analyserRef.current) return;
      
      analyserRef.current.getByteFrequencyData(dataArray);
      const average = dataArray.reduce((sum, value) => sum + value, 0) / bufferLength;
      
      setModalState(prev => ({ ...prev, audioLevel: average }));
      
      animationRef.current = requestAnimationFrame(updateAudioLevel);
    };
    
    updateAudioLevel();
  }, []);

  const startRecording = useCallback(async () => {
    try {
      setModalState(prev => ({ ...prev, error: null }));
      
      // Initialize audio analysis if not already done
      if (!audioContextRef.current) {
        const success = await initializeAudioAnalysis();
        if (!success) return;
      }
      
      // Start recording using existing voice chat system
      await startVoiceRecording();
      
      setModalState(prev => ({ 
        ...prev, 
        isRecording: true,
        currentTranscription: ''
      }));
      
    } catch (error) {
      console.error('Failed to start recording:', error);
      setModalState(prev => ({ 
        ...prev, 
        error: error instanceof Error ? error.message : 'Failed to start recording' 
      }));
    }
  }, [initializeAudioAnalysis, startVoiceRecording]);

  const stopRecording = useCallback(async () => {
    try {
      await stopVoiceRecording();
      
      setModalState(prev => ({ 
        ...prev, 
        isRecording: false 
      }));
      
    } catch (error) {
      console.error('Failed to stop recording:', error);
      setModalState(prev => ({ 
        ...prev, 
        error: error instanceof Error ? error.message : 'Failed to stop recording' 
      }));
    }
  }, [stopVoiceRecording]);

  const handleVoiceMessage = useCallback((message: string) => {
    // This would be called when a voice message is completed
    setModalState(prev => ({ 
      ...prev, 
      currentTranscription: message 
    }));
  }, []);

  // Sync with existing voice chat state
  const isRecording = modalState.isRecording || voiceChatRecording;

  return {
    // Modal state
    isOpen: modalState.isOpen,
    isRecording,
    currentTranscription: modalState.currentTranscription,
    error: modalState.error,
    audioLevel: modalState.audioLevel,
    
    // Voice chat state
    hasMicrophonePermission,
    voiceSettings,
    voiceMode,
    
    // Actions
    openModal,
    closeModal,
    startRecording,
    stopRecording,
    handleVoiceMessage,
    
    // Utilities
    cleanupAudioResources
  };
};

export default useVoiceChatModal;

```

## Backend API

### modules\api\elevenlabs_realtime.py
**Size:** 18480 bytes | **Lines:** 509 | **Modified:** 2025-09-12T22:18:08.162629

```
"""
ElevenLabs Real-time Conversation API
WebSocket endpoint for bidirectional audio streaming with LangChain integration
"""

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException
from fastapi.websockets import WebSocketState
from typing import Dict, List, Optional, Any
import json
import asyncio
import logging
import uuid
import base64
from datetime import datetime

from modules.database import get_db, SessionLocal
from modules.models import Conversation, Message, Agent, User
from modules.logging_utils import get_logger
from modules.services.realtime_voice_chat_service import get_realtime_voice_service
from modules.cascading_config import CascadingConfigManager
from modules.api.auth import get_current_user
import jwt
import os

router = APIRouter(prefix="/elevenlabs", tags=["elevenlabs-realtime"])
logger = get_logger("elevenlabs_realtime")

SECRET = os.getenv("AUTH_SECRET", "CHANGE_ME")

async def get_user_from_websocket(websocket: WebSocket) -> User:
    """Get user from WebSocket headers (for WebSocket authentication)"""
    # Get token from query parameters or headers
    token = None
    
    logger.info(f"WebSocket connection attempt - query params: {websocket.query_params}")
    logger.info(f"WebSocket connection attempt - headers: {dict(websocket.headers)}")
    
    # Try to get token from query parameters first
    if websocket.query_params.get("token"):
        token = websocket.query_params.get("token")
        logger.info(f"Token found in query params: {token[:20]}...")
    # Try to get token from headers
    elif websocket.headers.get("authorization"):
        auth_header = websocket.headers.get("authorization")
        logger.info(f"Authorization header found: {auth_header[:20]}...")
        if auth_header.startswith("Bearer "):
            token = auth_header.split(" ")[1]
            logger.info(f"Token extracted from header: {token[:20]}...")
    
    if not token:
        logger.error("No authentication token found in WebSocket request")
        await websocket.close(code=1008, reason="Authentication required")
        raise HTTPException(status_code=401, detail="Authentication required")
    
    try:
        payload = jwt.decode(token, SECRET, algorithms=["HS256"])
        user_id = int(payload.get("sub"))
        
        db = SessionLocal()
        try:
            user = db.query(User).filter_by(id=user_id, is_active=True).first()
            if not user:
                await websocket.close(code=1008, reason="User not found")
                raise HTTPException(status_code=401, detail="User not found or inactive")
            return user
        finally:
            db.close()
    except jwt.PyJWTError:
        await websocket.close(code=1008, reason="Invalid token")
        raise HTTPException(status_code=401, detail="Invalid token")

# WebSocket connection manager
class ElevenLabsConnectionManager:
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}
        self.connection_sessions: Dict[str, Dict[str, Any]] = {}
    
    async def connect(self, websocket: WebSocket, connection_id: str, user_id: int, ecosystem_id: int):
        """Accept a WebSocket connection"""
        await websocket.accept()
        
        self.active_connections[connection_id] = websocket
        self.connection_sessions[connection_id] = {
            "user_id": user_id,
            "ecosystem_id": ecosystem_id,
            "connected_at": datetime.utcnow(),
            "is_active": True
        }
        
        logger.info(f"ElevenLabs WebSocket connected: {connection_id}")
        
        # Send connection confirmation
        await self.send_message(connection_id, {
            "type": "connection_established",
            "connection_id": connection_id,
            "timestamp": datetime.utcnow().isoformat()
        })
    
    async def disconnect(self, connection_id: str):
        """Disconnect a WebSocket connection"""
        if connection_id in self.active_connections:
            websocket = self.active_connections[connection_id]
            await websocket.close()
            del self.active_connections[connection_id]
            
        if connection_id in self.connection_sessions:
            del self.connection_sessions[connection_id]
        
        logger.info(f"ElevenLabs WebSocket disconnected: {connection_id}")
    
    async def send_message(self, connection_id: str, message: Dict[str, Any]):
        """Send a message to a specific connection"""
        if connection_id in self.active_connections:
            websocket = self.active_connections[connection_id]
            try:
                await websocket.send_text(json.dumps(message))
            except Exception as e:
                logger.error(f"Error sending message to {connection_id}: {e}")
    
    async def broadcast_to_connection(self, connection_id: str, message: Dict[str, Any]):
        """Broadcast a message to a specific connection"""
        await self.send_message(connection_id, message)
    
    def get_connection_info(self, connection_id: str) -> Optional[Dict[str, Any]]:
        """Get connection information"""
        return self.connection_sessions.get(connection_id)
    
    def is_connected(self, connection_id: str) -> bool:
        """Check if a connection is active"""
        return connection_id in self.active_connections

# Global connection manager
connection_manager = ElevenLabsConnectionManager()

@router.websocket("/realtime/{ecosystem_id}/{conversation_id}")
async def elevenlabs_realtime_websocket(
    websocket: WebSocket,
    ecosystem_id: int,
    conversation_id: int
):
    """WebSocket endpoint for ElevenLabs real-time conversation"""
    
    connection_id = str(uuid.uuid4())
    
    try:
        # Authenticate user from WebSocket
        user = await get_user_from_websocket(websocket)
        user_id = user.id
        # Validate conversation exists
        db = SessionLocal()
        try:
            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id,
                Conversation.ecosystem_id == ecosystem_id
            ).first()
            
            if not conversation:
                await websocket.close(code=1008, reason="Conversation not found")
                return
            
            # Connect to WebSocket manager
            await connection_manager.connect(websocket, connection_id, user_id, ecosystem_id)
            
            # Main message loop
            while True:
                try:
                    # Receive message from client
                    data = await websocket.receive_text()
                    message = json.loads(data)
                    
                    # Process different message types
                    await process_realtime_message(
                        connection_id,
                        conversation_id,
                        message,
                        db,
                        ecosystem_id,
                        user_id
                    )
                    
                except WebSocketDisconnect:
                    logger.info(f"ElevenLabs WebSocket disconnected: {connection_id}")
                    break
                except json.JSONDecodeError:
                    await connection_manager.send_message(connection_id, {
                        "type": "error",
                        "error": "Invalid JSON message"
                    })
                except Exception as e:
                    logger.error(f"Error processing ElevenLabs message: {e}")
                    await connection_manager.send_message(connection_id, {
                        "type": "error",
                        "error": f"Processing error: {str(e)}"
                    })
        
        finally:
            db.close()
    
    except Exception as e:
        logger.error(f"ElevenLabs WebSocket connection error: {e}")
    finally:
        await connection_manager.disconnect(connection_id)

async def process_realtime_message(
    connection_id: str,
    conversation_id: int,
    message: Dict[str, Any],
    db: SessionLocal,
    ecosystem_id: int,
    user_id: int
):
    """Process a real-time message from WebSocket"""
    
    try:
        message_type = message.get("type")
        
        if message_type == "start_conversation":
            await handle_start_conversation(connection_id, conversation_id, message, db, ecosystem_id, user_id)
        
        elif message_type == "audio_chunk":
            await handle_audio_chunk(connection_id, conversation_id, message, db, ecosystem_id)
        
        elif message_type == "text_message":
            await handle_text_message(connection_id, conversation_id, message, db, ecosystem_id)
        
        elif message_type == "stop_conversation":
            await handle_stop_conversation(connection_id, conversation_id, message, db, ecosystem_id)
        
        elif message_type == "ping":
            await connection_manager.send_message(connection_id, {
                "type": "pong",
                "timestamp": datetime.utcnow().isoformat()
            })
        
        else:
            await connection_manager.send_message(connection_id, {
                "type": "error",
                "error": f"Unknown message type: {message_type}"
            })
    
    except Exception as e:
        logger.error(f"Error processing real-time message: {e}")
        await connection_manager.send_message(connection_id, {
            "type": "error",
            "error": f"Processing error: {str(e)}"
        })

async def handle_start_conversation(
    connection_id: str,
    conversation_id: int,
    message: Dict[str, Any],
    db: SessionLocal,
    ecosystem_id: int,
    user_id: int
):
    """Handle start conversation request"""
    
    try:
        logger.info(f"🎤 Received start_conversation message: {message}")
        
        # Get conversation and agent
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id,
            Conversation.ecosystem_id == ecosystem_id
        ).first()
        
        if not conversation:
            await connection_manager.send_message(connection_id, {
                "type": "error",
                "error": "Conversation not found"
            })
            return
        
        agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
        if not agent:
            await connection_manager.send_message(connection_id, {
                "type": "error",
                "error": "Agent not found"
            })
            return
        
        # Get voice configuration
        voice_id = message.get("voice_id", "default")
        model_id = message.get("model_id", "eleven_multilingual_v2")
        voice_settings = message.get("voice_settings", {})
        
        # Start voice session using TTS/STT approach
        voice_service = get_realtime_voice_service()
        result = await voice_service.start_voice_session(
            session_id=connection_id,
            conversation_id=conversation_id,
            agent_id=agent.id,
            ecosystem_id=ecosystem_id,
            user_id=user_id,
            voice_id=voice_id,
            model_id=model_id,
            voice_settings=voice_settings
        )
        
        await connection_manager.send_message(connection_id, {
            "type": "conversation_started",
            "connection_id": connection_id,
            "conversation_id": conversation_id,
            "agent_id": agent.id,
            "agent_name": agent.name,
            "voice_id": voice_id,
            "model_id": model_id,
            "timestamp": datetime.utcnow().isoformat()
        })
        
        logger.info(f"Started ElevenLabs conversation: {connection_id} for conversation {conversation_id}")
        
    except Exception as e:
        logger.error(f"Error starting conversation: {e}")
        await connection_manager.send_message(connection_id, {
            "type": "error",
            "error": f"Failed to start conversation: {str(e)}"
        })

async def handle_audio_chunk(
    connection_id: str,
    conversation_id: int,
    message: Dict[str, Any],
    db: SessionLocal,
    ecosystem_id: int
):
    """Handle audio chunk from client"""
    
    try:
        # Decode base64 audio data
        audio_data = base64.b64decode(message.get("data", ""))
        
        # Process audio using TTS/STT approach
        voice_service = get_realtime_voice_service()
        is_chunk = message.get('isChunk', False)
        await voice_service.process_audio_input(
            session_id=connection_id,
            audio_data=audio_data,
            is_chunk=is_chunk,
            on_transcript=lambda transcript: asyncio.create_task(
                handle_transcript(connection_id, transcript)
            ),
            on_agent_response=lambda response: asyncio.create_task(
                handle_agent_response(connection_id, response)
            ),
            on_audio_response=lambda audio_bytes: asyncio.create_task(
                handle_audio_response(connection_id, audio_bytes)
            ),
            on_error=lambda error: asyncio.create_task(
                handle_processing_error(connection_id, error)
            )
        )
        
    except Exception as e:
        logger.error(f"Error handling audio chunk: {e}")
        await connection_manager.send_message(connection_id, {
            "type": "error",
            "error": f"Audio processing error: {str(e)}"
        })

async def handle_text_message(
    connection_id: str,
    conversation_id: int,
    message: Dict[str, Any],
    db: SessionLocal,
    ecosystem_id: int
):
    """Handle text message from client"""
    
    try:
        text = message.get("text", "")
        
        if not text:
            await connection_manager.send_message(connection_id, {
                "type": "error",
                "error": "Empty text message"
            })
            return
        
        # Process text with agent (similar to audio processing)
        # This would integrate with the same LangChain processing
        
        await connection_manager.send_message(connection_id, {
            "type": "text_received",
            "text": text,
            "timestamp": datetime.utcnow().isoformat()
        })
        
    except Exception as e:
        logger.error(f"Error handling text message: {e}")
        await connection_manager.send_message(connection_id, {
            "type": "error",
            "error": f"Text processing error: {str(e)}"
        })

async def handle_stop_conversation(
    connection_id: str,
    conversation_id: int,
    message: Dict[str, Any],
    db: SessionLocal,
    ecosystem_id: int
):
    """Handle stop conversation request"""
    
    try:
        # Stop voice session
        voice_service = get_realtime_voice_service()
        result = await voice_service.stop_session(connection_id)
        
        await connection_manager.send_message(connection_id, {
            "type": "conversation_stopped",
            "connection_id": connection_id,
            "timestamp": datetime.utcnow().isoformat()
        })
        
        logger.info(f"Stopped ElevenLabs conversation: {connection_id}")
        
    except Exception as e:
        logger.error(f"Error stopping conversation: {e}")
        await connection_manager.send_message(connection_id, {
            "type": "error",
            "error": f"Failed to stop conversation: {str(e)}"
        })

async def handle_audio_response(connection_id: str, audio_response: bytes):
    """Handle audio response from ElevenLabs"""
    
    try:
        # Encode audio response as base64
        audio_base64 = base64.b64encode(audio_response).decode('utf-8')
        
        await connection_manager.send_message(connection_id, {
            "type": "audio_response",
            "data": audio_base64,
            "timestamp": datetime.utcnow().isoformat()
        })
        
    except Exception as e:
        logger.error(f"Error handling audio response: {e}")

async def handle_transcript(connection_id: str, transcript: str):
    """Handle transcript from STT"""
    
    try:
        await connection_manager.send_message(connection_id, {
            "type": "transcript",
            "text": transcript,
            "timestamp": datetime.utcnow().isoformat()
        })
        
    except Exception as e:
        logger.error(f"Error handling transcript: {e}")

async def handle_agent_response(connection_id: str, response: str):
    """Handle agent text response"""
    
    try:
        await connection_manager.send_message(connection_id, {
            "type": "agent_response",
            "response": response,
            "timestamp": datetime.utcnow().isoformat()
        })
        
    except Exception as e:
        logger.error(f"Error handling agent response: {e}")

async def handle_processing_error(connection_id: str, error: str):
    """Handle processing error"""
    
    try:
        await connection_manager.send_message(connection_id, {
            "type": "error",
            "error": error,
            "timestamp": datetime.utcnow().isoformat()
        })
        
    except Exception as e:
        logger.error(f"Error handling processing error: {e}")

@router.get("/connections/{connection_id}/status")
async def get_connection_status(connection_id: str):
    """Get status of a connection"""
    
    try:
        voice_service = get_realtime_voice_service()
        # Get connection status from active sessions
        if connection_id in voice_service.active_sessions:
            status = {"status": "active", "connection_id": connection_id}
        else:
            status = {"status": "inactive", "connection_id": connection_id}
        return status
        
    except Exception as e:
        logger.error(f"Error getting connection status: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/connections")
async def list_connections():
    """List all active connections"""
    
    try:
        voice_service = get_realtime_voice_service()
        connections = list(voice_service.active_sessions.keys())
        return {"connections": connections}
        
    except Exception as e:
        logger.error(f"Error listing connections: {e}")
        raise HTTPException(status_code=500, detail=str(e))


```

### ❌ modules/api/realtime_voice_chat.py (FILE NOT FOUND)

## Backend Services

### modules\services\realtime_voice_chat_service.py
**Size:** 13667 bytes | **Lines:** 351 | **Modified:** 2025-09-12T22:18:08.237083

```
"""
Real-time Voice Chat Service
Provides real-time voice chat using LaborForge agents with ElevenLabs TTS/STT
"""

import asyncio
import json
import logging
import uuid
import time
import io
import wave
from typing import Dict, Any, Optional, Callable, AsyncGenerator
from datetime import datetime

from modules.providers.factory import get_llm_client
from modules.cascading_config import CascadingConfigManager
from modules.logging_utils import get_logger
from modules.database import SessionLocal
from modules.models import Agent
from tools.voice.speak_text import SpeakTextTool
from tools.voice.transcribe_audio import TranscribeAudioTool
from modules.services.voice_service import get_voice_service

logger = get_logger("realtime_voice_chat")

class RealtimeVoiceChatService:
    """Real-time voice chat service using LaborForge agents with ElevenLabs TTS/STT"""
    
    def __init__(self):
        self.config_manager = CascadingConfigManager()
        self.active_sessions: Dict[str, Dict[str, Any]] = {}
        
    async def start_voice_session(
        self,
        session_id: str,
        conversation_id: int,
        agent_id: int,
        ecosystem_id: int,
        user_id: int,
        voice_id: str,
        model_id: str = "eleven_multilingual_v2",
        voice_settings: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Start a real-time voice chat session"""
        
        try:
            # Store ecosystem_id for this session
            self.ecosystem_id = ecosystem_id
            
            # Get agent configuration
            agent_config = await self._get_agent_config(agent_id)
            
            # Get voice configuration
            if not voice_settings:
                voice_settings = await self._get_voice_config(voice_id)
            
            # Initialize voice tools
            speak_tool = SpeakTextTool(ecosystem_id)
            transcribe_tool = TranscribeAudioTool(ecosystem_id)
            
            # Store session info
            self.active_sessions[session_id] = {
                "conversation_id": conversation_id,
                "agent_id": agent_id,
                "ecosystem_id": ecosystem_id,
                "user_id": user_id,
                "voice_id": voice_id,
                "model_id": model_id,
                "voice_settings": voice_settings,
                "agent_config": agent_config,
                "speak_tool": speak_tool,
                "transcribe_tool": transcribe_tool,
                "is_active": True,
                "created_at": datetime.now(),
                "message_history": []
            }
            
            logger.info(f"Started voice session {session_id} for conversation {conversation_id}, total sessions: {len(self.active_sessions)}")
            
            return {
                "status": "success",
                "session_id": session_id,
                "message": "Voice session started successfully"
            }
            
        except Exception as e:
            logger.error(f"Error starting voice session: {e}")
            raise
    
    async def process_audio_input(
        self,
        session_id: str,
        audio_data: bytes,
        is_chunk: bool = False,
        on_transcript: Optional[Callable[[str], None]] = None,
        on_agent_response: Optional[Callable[[str], None]] = None,
        on_audio_response: Optional[Callable[[bytes], None]] = None,
        on_error: Optional[Callable[[str], None]] = None
    ) -> Dict[str, Any]:
        """Process audio input and generate voice response"""
        
        try:
            logger.info(f"Processing audio for session {session_id}, active sessions: {list(self.active_sessions.keys())}")
            if session_id not in self.active_sessions:
                raise ValueError(f"Session {session_id} not found")
            
            session = self.active_sessions[session_id]
            
            # Handle chunked audio
            if is_chunk:
                # Accumulate audio chunks for processing
                if "audio_chunks" not in session:
                    session["audio_chunks"] = []
                session["audio_chunks"].append(audio_data)
                
                # For chunks, we can do real-time transcription or wait for final chunk
                # For now, we'll process chunks individually for real-time feedback
                logger.info(f"Processing audio chunk for session {session_id}")
                
                # Use audio data directly for transcription
            else:
                # Process complete audio
                logger.info(f"Transcribing complete audio for session {session_id}")
                
                # Use audio data directly for transcription
            
            try:
                # Transcribe using existing tool with audio data directly
                transcribe_result = await session["transcribe_tool"]._execute({
                    "audio_data": audio_data,
                    "audio_format": "wav",
                    "model_id": "scribe_v1",
                    "language": "en",
                    "timestamps": True,
                    "punctuate": True
                })
                
                if transcribe_result.get("status") != "completed":
                    raise Exception(f"Transcription failed: {transcribe_result.get('error', 'Unknown error')}")
                
                transcript = transcribe_result["output"]["transcript"]
                logger.info(f"Transcribed: {transcript}")
                
                # Notify frontend of transcript
                if on_transcript:
                    on_transcript(transcript)
                
                # Step 2: Get agent response
                logger.info(f"Getting agent response for session {session_id}")
                agent_response = await self._get_agent_response(
                    session, transcript
                )
                
                if not agent_response:
                    raise Exception("Failed to get agent response")
                
                logger.info(f"Agent response: {agent_response}")
                
                # Notify frontend of text response
                if on_agent_response:
                    on_agent_response(agent_response)
                
                # Step 3: Convert response to speech
                logger.info(f"Converting response to speech for session {session_id}")
                
                speak_result = await session["speak_tool"]._execute({
                    "text": agent_response,
                    "voice_id": session["voice_id"],
                    "model_id": session["model_id"],
                    "format": "mp3",
                    **session["voice_settings"]
                })
                
                if speak_result.get("status") != "completed":
                    raise Exception(f"TTS failed: {speak_result.get('error', 'Unknown error')}")
                
                # Download the generated audio
                audio_url = speak_result["output"]["audio_url"]
                audio_bytes = await self._download_audio(audio_url)
                
                # Notify frontend of audio response
                if on_audio_response:
                    on_audio_response(audio_bytes)
                
                # Store in message history
                session["message_history"].append({
                    "timestamp": datetime.now(),
                    "user_transcript": transcript,
                    "agent_response": agent_response,
                    "audio_processed": True
                })
                
                return {
                    "status": "success",
                    "transcript": transcript,
                    "agent_response": agent_response,
                    "audio_processed": True
                }
                
            finally:
                # No cleanup needed since we're processing audio data directly
                logger.debug(f"Audio processing completed for session {session_id}")
                
        except Exception as e:
            logger.error(f"Error processing audio input: {e}")
            if on_error:
                on_error(str(e))
            raise
    
    async def stop_session(self, session_id: str) -> Dict[str, Any]:
        """Stop a voice chat session"""
        
        try:
            if session_id in self.active_sessions:
                self.active_sessions[session_id]["is_active"] = False
                del self.active_sessions[session_id]
                logger.info(f"Stopped voice session {session_id}")
            
            return {
                "status": "success",
                "message": "Session stopped successfully"
            }
            
        except Exception as e:
            logger.error(f"Error stopping session: {e}")
            raise
    
    async def _get_agent_config(self, agent_id: int) -> Dict[str, Any]:
        """Get agent configuration from database"""
        
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            
            db = SessionLocal()
            try:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if not agent:
                    raise ValueError(f"Agent {agent_id} not found")
                
                # Get ecosystem settings
                settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
                
                return {
                    "agent_id": agent.id,
                    "name": agent.name,
                    "instructions": agent.instructions,
                    "persona": agent.persona,
                    "confidence": agent.confidence,
                    "provider": settings.get("llm_provider", "ollama"),
                    "model": settings.get("default_model_text_generation", "llama3.1"),
                    "temperature": agent.confidence or 0.7,
                    "tools": agent.tools or [],
                    "system_prompt": settings.get("system_prompt", ""),
                    "ecosystem_prompt": settings.get("ecosystem_prompt", "")
                }
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Error getting agent config: {e}")
            raise
    
    async def _get_voice_config(self, voice_id: str) -> Dict[str, Any]:
        """Get voice configuration"""
        
        return {
            "voice_id": voice_id,
            "stability": 0.5,
            "similarity_boost": 0.75,
            "style": 0.0,
            "use_speaker_boost": True
        }
    
    async def _get_agent_response(self, session: Dict[str, Any], user_message: str) -> str:
        """Get agent response using LaborForge chat API"""
        
        try:
            from modules.api.conversations import _generate_agent_response
            from modules.database import SessionLocal
            from modules.models import Conversation, Agent, Message
            
            db = SessionLocal()
            try:
                # Get the conversation and agent
                conversation = db.query(Conversation).filter(
                    Conversation.id == session["conversation_id"]
                ).first()
                
                if not conversation:
                    raise ValueError(f"Conversation {session['conversation_id']} not found")
                
                agent = db.query(Agent).filter(Agent.id == session["agent_id"]).first()
                if not agent:
                    raise ValueError(f"Agent {session['agent_id']} not found")
                
                # Create a user message in the conversation
                user_msg = Message(
                    conversation_id=session["conversation_id"],
                    role="user",
                    content=user_message,
                    created_at=datetime.now()
                )
                db.add(user_msg)
                db.flush()  # Get the ID without committing
                
                # Get agent response using existing system with correct signature
                agent_response = await _generate_agent_response(
                    conversation=conversation,
                    agent=agent,
                    user_message=user_msg,
                    db=db
                )
                
                # Commit the transaction
                db.commit()
                
                return agent_response.content
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Error getting agent response: {e}")
            raise
    
    async def _download_audio(self, audio_url: str) -> bytes:
        """Download audio from URL and return bytes"""
        
        try:
            import httpx
            
            async with httpx.AsyncClient() as client:
                response = await client.get(audio_url)
                response.raise_for_status()
                return response.content
                
        except Exception as e:
            logger.error(f"Error downloading audio: {e}")
            raise
    


# Global service instance
_realtime_voice_service = RealtimeVoiceChatService()

def get_realtime_voice_service() -> RealtimeVoiceChatService:
    """Get the global realtime voice chat service instance"""
    return _realtime_voice_service

```

### modules\services\elevenlabs_realtime_service.py
**Size:** 13780 bytes | **Lines:** 363 | **Modified:** 2025-09-12T22:18:07.870722

```
"""
ElevenLabs Real-time Conversation Service
Handles bidirectional audio streaming with LangChain agent integration
"""

import asyncio
import json
import logging
import base64
import websockets
from typing import Dict, Any, Optional, Callable, AsyncGenerator
from datetime import datetime
import io
import wave

from modules.providers.factory import get_llm_client
from modules.cascading_config import CascadingConfigManager
from modules.logging_utils import get_logger

logger = get_logger("elevenlabs_realtime")

class ElevenLabsRealTimeService:
    def __init__(self):
        self.config_manager = CascadingConfigManager()
        self.active_connections: Dict[str, Dict[str, Any]] = {}
        self.base_url = "https://api.elevenlabs.io/v1"
        
    async def start_conversation(
        self,
        connection_id: str,
        conversation_id: int,
        agent_id: int,
        ecosystem_id: int,
        voice_id: str,
        model_id: str = "eleven_multilingual_v2",
        voice_settings: Optional[Dict[str, Any]] = None,
        agent_config: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Start a real-time conversation with ElevenLabs"""
        
        try:
            # Store ecosystem_id for this connection
            self.ecosystem_id = ecosystem_id
            # Get ElevenLabs API key for this ecosystem
            from modules.ecosystem_api_keys import ecosystem_api_key_manager
            from modules.database import SessionLocal
            
            db = SessionLocal()
            try:
                api_key = ecosystem_api_key_manager.get_api_key(db, ecosystem_id, "elevenlabs")
                if not api_key:
                    raise ValueError(f"ElevenLabs API key not found for ecosystem {ecosystem_id}")
            finally:
                db.close()
            
            # Get agent configuration
            agent_config = await self._get_agent_config(agent_id)
            
            # Get voice configuration
            voice_config = await self._get_voice_config(voice_id, voice_settings)
            
            # Connect to ElevenLabs real-time conversation API
            elevenlabs_ws = await self._connect_to_elevenlabs(
                api_key=api_key,
                voice_id=voice_id,
                model_id=model_id,
                voice_settings=voice_config,
                agent_config=agent_config
            )
            
            # Store connection info with ElevenLabs WebSocket
            self.active_connections[connection_id] = {
                "conversation_id": conversation_id,
                "agent_id": agent_id,
                "voice_id": voice_id,
                "model_id": model_id,
                "voice_settings": voice_config,
                "agent_config": agent_config,
                "elevenlabs_ws": elevenlabs_ws,
                "api_key": api_key,
                "started_at": datetime.utcnow(),
                "is_active": True
            }
            
            logger.info(f"Started ElevenLabs real-time conversation: {connection_id}")
            
            return {
                "connection_id": connection_id,
                "status": "started",
                "voice_id": voice_id,
                "model_id": model_id,
                "voice_settings": voice_config,
                "agent_config": agent_config
            }
            
        except Exception as e:
            logger.error(f"Error starting ElevenLabs conversation: {e}")
            raise
    
    async def _connect_to_elevenlabs(
        self,
        api_key: str,
        voice_id: str,
        model_id: str,
        voice_settings: Dict[str, Any],
        agent_config: Dict[str, Any]
    ) -> websockets.WebSocketServerProtocol:
        """Connect to ElevenLabs real-time conversation API"""
        
        try:
            # Build the WebSocket URL with authentication
            ws_url = f"{self.base_url}?api_key={api_key}"
            
            # Connect to ElevenLabs WebSocket
            websocket = await websockets.connect(ws_url)
            
            # Send initial configuration
            config_message = {
                "type": "conversation_initiation_v2",
                "conversation_config": {
                    "agent_id": agent_config.get("agent_id", "default"),
                    "turn_detection": {
                        "type": "server_vad",
                        "threshold": 0.5,
                        "prefix_padding_ms": 300,
                        "silence_duration_ms": 200
                    },
                    "turn_detection_v2": {
                        "type": "server_vad",
                        "threshold": 0.5,
                        "prefix_padding_ms": 300,
                        "silence_duration_ms": 200,
                        "min_speech_duration_ms": 100
                    }
                },
                "voice": {
                    "voice_id": voice_id,
                    "model_id": model_id,
                    "voice_settings": voice_settings
                }
            }
            
            await websocket.send(json.dumps(config_message))
            
            # Wait for confirmation
            response = await websocket.recv()
            response_data = json.loads(response)
            
            if response_data.get("type") == "conversation_initiation_metadata":
                logger.info("Successfully connected to ElevenLabs real-time conversation API")
                return websocket
            else:
                raise Exception(f"Failed to initialize conversation: {response_data}")
                
        except Exception as e:
            logger.error(f"Error connecting to ElevenLabs: {e}")
            raise

    async def process_audio_stream(
        self,
        connection_id: str,
        audio_data: bytes,
        on_response: Callable[[bytes], None],
        on_transcript: Callable[[str], None],
        on_error: Callable[[str], None]
    ) -> None:
        """Process incoming audio stream through ElevenLabs real-time API"""
        
        if connection_id not in self.active_connections:
            on_error("Connection not found")
            return
        
        try:
            connection_info = self.active_connections[connection_id]
            elevenlabs_ws = connection_info.get("elevenlabs_ws")
            
            if not elevenlabs_ws:
                on_error("ElevenLabs WebSocket connection not found")
                return
            
            # Send audio data to ElevenLabs
            audio_message = {
                "type": "audio",
                "audio": base64.b64encode(audio_data).decode('utf-8')
            }
            
            await elevenlabs_ws.send(json.dumps(audio_message))
            
            # Listen for responses from ElevenLabs
            try:
                while True:
                    response = await asyncio.wait_for(elevenlabs_ws.recv(), timeout=1.0)
                    response_data = json.loads(response)
                    
                    if response_data.get("type") == "audio":
                        # Received audio response from ElevenLabs
                        audio_response = base64.b64decode(response_data.get("audio", ""))
                        on_response(audio_response)
                        
                    elif response_data.get("type") == "transcript":
                        # Received transcript from ElevenLabs
                        transcript = response_data.get("transcript", "")
                        if transcript:
                            on_transcript(transcript)
                            
                    elif response_data.get("type") == "conversation_end":
                        # Conversation ended
                        logger.info("ElevenLabs conversation ended")
                        break
                        
                    elif response_data.get("type") == "error":
                        # Error from ElevenLabs
                        error_msg = response_data.get("error", "Unknown error")
                        on_error(f"ElevenLabs error: {error_msg}")
                        break
                        
            except asyncio.TimeoutError:
                # No response received, continue
                pass
            
        except Exception as e:
            logger.error(f"Error processing audio stream: {e}")
            on_error(f"Audio processing error: {str(e)}")
    
    async def stop_conversation(self, connection_id: str) -> Dict[str, Any]:
        """Stop a real-time conversation"""
        
        if connection_id in self.active_connections:
            connection_info = self.active_connections[connection_id]
            
            # Close ElevenLabs WebSocket connection
            elevenlabs_ws = connection_info.get("elevenlabs_ws")
            if elevenlabs_ws:
                try:
                    # Send conversation end message
                    end_message = {
                        "type": "conversation_end"
                    }
                    await elevenlabs_ws.send(json.dumps(end_message))
                    await elevenlabs_ws.close()
                except Exception as e:
                    logger.warning(f"Error closing ElevenLabs WebSocket: {e}")
            
            # Mark as inactive and remove from active connections
            self.active_connections[connection_id]["is_active"] = False
            del self.active_connections[connection_id]
            
            logger.info(f"Stopped ElevenLabs real-time conversation: {connection_id}")
            
            return {
                "connection_id": connection_id,
                "status": "stopped"
            }
        
        return {
            "connection_id": connection_id,
            "status": "not_found"
        }
    
    async def _get_agent_config(self, agent_id: int) -> Dict[str, Any]:
        """Get agent configuration for LangChain integration"""
        
        try:
            # Get agent from database
            from modules.database import SessionLocal
            from modules.models import Agent
            
            db = SessionLocal()
            try:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if not agent:
                    raise ValueError(f"Agent {agent_id} not found")
                
                # Get ecosystem settings
                settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
                
                return {
                    "agent_id": agent.id,
                    "name": agent.name,
                    "instructions": agent.instructions,
                    "persona": agent.persona,
                    "confidence": agent.confidence,
                    "provider": settings.get("llm_provider", "ollama"),
                    "model": settings.get("default_model_text_generation", "llama3.1"),
                    "temperature": agent.confidence or 0.7,
                    "tools": agent.tools or [],
                    "system_prompt": settings.get("system_prompt", ""),
                    "ecosystem_prompt": settings.get("ecosystem_prompt", "")
                }
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Error getting agent config: {e}")
            raise
    
    async def _get_voice_config(
        self, 
        voice_id: str, 
        voice_settings: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Get voice configuration for ElevenLabs"""
        
        default_settings = {
            "stability": 0.5,
            "similarity_boost": 0.75,
            "style": 0.0,
            "use_speaker_boost": True
        }
        
        if voice_settings:
            default_settings.update(voice_settings)
        
        return {
            "voice_id": voice_id,
            "settings": default_settings
        }
    
    # Note: STT is now handled by ElevenLabs real-time conversation API
    
    # Note: Agent processing is now handled by ElevenLabs real-time conversation API
    
    # Note: TTS is now handled by ElevenLabs real-time conversation API
    
    async def get_connection_status(self, connection_id: str) -> Dict[str, Any]:
        """Get status of a connection"""
        
        if connection_id in self.active_connections:
            connection = self.active_connections[connection_id]
            return {
                "connection_id": connection_id,
                "is_active": connection["is_active"],
                "started_at": connection["started_at"].isoformat(),
                "conversation_id": connection["conversation_id"],
                "agent_id": connection["agent_id"],
                "voice_id": connection["voice_id"]
            }
        
        return {
            "connection_id": connection_id,
            "is_active": False,
            "error": "Connection not found"
        }
    
    async def list_active_connections(self) -> list:
        """List all active connections"""
        
        return [
            {
                "connection_id": conn_id,
                "conversation_id": conn["conversation_id"],
                "agent_id": conn["agent_id"],
                "voice_id": conn["voice_id"],
                "started_at": conn["started_at"].isoformat(),
                "is_active": conn["is_active"]
            }
            for conn_id, conn in self.active_connections.items()
        ]

# Global service instance
elevenlabs_realtime_service = ElevenLabsRealTimeService()


```

### modules\services\voice_service.py
**Size:** 10656 bytes | **Lines:** 246 | **Modified:** 2025-09-11T21:58:53.473583

```
"""
Voice Service

This module provides voice services including auto-TTS generation for agent responses.
"""

import asyncio
import logging
import uuid
import time
from typing import Dict, Any, Optional, List
from modules.database import SessionLocal
from modules.cascading_config import CascadingConfigManager
from modules.services.file_storage_service import FileStorageService
from modules.analytics.tool_analytics import get_tool_analytics_service
from tools.voice.speak_text import SpeakTextTool
from .voice_cache import get_voice_cache_service
from .voice_rate_limiter import get_voice_protection_service
from .voice_monitoring import get_voice_monitoring_service

logger = logging.getLogger(__name__)


class VoiceService:
    """Service for voice operations including auto-TTS."""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.db = SessionLocal()
    
    async def __aenter__(self):
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self.db.close()
    
    async def generate_auto_tts(self, text: str, message_id: int, 
                              conversation_id: int) -> Optional[Dict[str, Any]]:
        """
        Generate TTS for agent responses automatically with optimizations.
        
        Args:
            text: The text to convert to speech
            message_id: ID of the message being processed
            conversation_id: ID of the conversation
            
        Returns:
            Dict containing audio URL and metadata, or None if TTS is disabled
        """
        start_time = time.time()
        monitoring_service = get_voice_monitoring_service(self.ecosystem_id)
        
        try:
            # Check if auto-TTS is enabled for this ecosystem
            config_manager = CascadingConfigManager()
            settings = config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            voice_config = settings.get("provider_configs", {}).get("elevenlabs", {})
            
            if not voice_config.get("enabled", False):
                logger.debug(f"Voice not enabled for ecosystem {self.ecosystem_id}")
                return None
            
            auto_tts_enabled = voice_config.get("auto_tts", {}).get("enabled", False)
            if not auto_tts_enabled:
                logger.debug(f"Auto-TTS not enabled for ecosystem {self.ecosystem_id}")
                return None
            
            # Get auto-TTS configuration
            auto_tts_config = voice_config.get("auto_tts", {})
            voice_id = auto_tts_config.get("voice_id", voice_config.get("default_voice_id", "Rachel"))
            model_id = auto_tts_config.get("model_id", voice_config.get("default_tts_model", "eleven_multilingual_v2"))
            
            # Check text length limits
            max_length = auto_tts_config.get("max_text_length", 1000)
            if len(text) > max_length:
                logger.debug(f"Text too long for auto-TTS: {len(text)} > {max_length}")
                return None
            
            # Skip if text contains certain patterns that shouldn't be spoken
            skip_patterns = auto_tts_config.get("skip_patterns", [
                "```", "`", "http://", "https://", "[", "]", "{", "}"
            ])
            
            if any(pattern in text for pattern in skip_patterns):
                logger.debug(f"Text contains skip patterns, skipping auto-TTS")
                return None
            
            # Prepare voice settings
            voice_settings = {
                "stability": auto_tts_config.get("stability", 0.5),
                "similarity_boost": auto_tts_config.get("similarity_boost", 0.75),
                "style": auto_tts_config.get("style", 0.0),
                "use_speaker_boost": auto_tts_config.get("use_speaker_boost", True)
            }
            
            # Check cache first
            cache_service = get_voice_cache_service(self.ecosystem_id)
            cached_result = cache_service.get_cached_audio(
                text, voice_id, model_id, voice_settings
            )
            
            if cached_result:
                logger.info(f"Using cached audio for auto-TTS: {cached_result['cache_age']:.1f}s old")
                await monitoring_service.record_operation("auto_tts", True, 0, None)
                return cached_result
            
            # Use protection service for rate limiting and circuit breaker
            protection_service = get_voice_protection_service(self.ecosystem_id)
            
            async def _generate_tts():
                speak_tool = SpeakTextTool(self.ecosystem_id)
                tool_args = {
                    "text": text,
                    "voice_id": voice_id,
                    "model_id": model_id,
                    "format": auto_tts_config.get("format", "mp3"),
                    **voice_settings
                }
                return await speak_tool._execute(tool_args)
            
            # Execute with protection
            protection_result = await protection_service.check_and_execute(
                "auto_tts", _generate_tts
            )
            
            latency = (time.time() - start_time) * 1000
            
            if protection_result["success"]:
                result = protection_result["result"]
                
                if result.get("status") == "completed":
                    audio_url = result["output"]["audio_url"]
                    
                    # Cache the result
                    cache_service.cache_audio(
                        text, voice_id, model_id, voice_settings,
                        audio_url, auto_tts_config.get("format", "mp3"),
                        {"message_id": message_id, "conversation_id": conversation_id}
                    )
                    
                    # Track analytics
                    await self._track_auto_tts_analytics(
                        message_id=message_id,
                        conversation_id=conversation_id,
                        text_length=len(text),
                        audio_url=audio_url,
                        voice_id=voice_id,
                        model_id=model_id,
                        success=True
                    )
                    
                    # Record monitoring metrics
                    await monitoring_service.record_operation("auto_tts", True, latency, None)
                    
                    return {
                        "audio_url": audio_url,
                        "voice_id": voice_id,
                        "model_id": model_id,
                        "text_length": len(text),
                        "auto_generated": True,
                        "cached": False
                    }
                else:
                    error_msg = result.get("error", "Unknown error")
                    await monitoring_service.record_operation("auto_tts", False, latency, "generation_failed")
                    logger.error(f"Auto-TTS generation failed: {error_msg}")
                    return None
            else:
                error_type = protection_result.get("error_type", "unknown")
                await monitoring_service.record_operation("auto_tts", False, latency, error_type)
                logger.warning(f"Auto-TTS blocked by protection: {protection_result.get('error')}")
                return None
                
        except Exception as e:
            latency = (time.time() - start_time) * 1000
            await monitoring_service.record_operation("auto_tts", False, latency, "exception")
            logger.error(f"Error in auto-TTS generation: {e}")
            return None
    
    async def _track_auto_tts_analytics(self, message_id: int, conversation_id: int,
                                      text_length: int, audio_url: Optional[str],
                                      voice_id: str, model_id: str, success: bool,
                                      error: Optional[str] = None):
        """Track analytics for auto-TTS usage."""
        try:
            analytics_service = get_tool_analytics_service()
            await analytics_service.track_tool_call(
                ecosystem_id=self.ecosystem_id,
                tool_name="auto_tts",
                tool_id=f"auto_tts_{message_id}_{uuid.uuid4()}",
                success=success,
                response_time_ms=0,  # Will be calculated by the tool
                metadata={
                    "message_id": message_id,
                    "conversation_id": conversation_id,
                    "text_length": text_length,
                    "audio_url": audio_url,
                    "voice_id": voice_id,
                    "model_id": model_id,
                    "auto_generated": True,
                    "error": error
                }
            )
        except Exception as e:
            logger.error(f"Failed to track auto-TTS analytics: {e}")
    
    async def get_voice_analytics(self, conversation_id: Optional[int] = None,
                                limit: int = 100) -> Dict[str, Any]:
        """Get voice usage analytics for the ecosystem."""
        try:
            # This would query the voice_usage_analytics table
            # For now, return a placeholder structure
            return {
                "total_tts_calls": 0,
                "total_stt_calls": 0,
                "total_audio_duration_ms": 0,
                "average_latency_ms": 0,
                "success_rate": 0.0,
                "voice_usage": [],
                "recent_calls": []
            }
        except Exception as e:
            logger.error(f"Error getting voice analytics: {e}")
            return {}
    
    async def update_voice_config(self, config: Dict[str, Any]) -> bool:
        """Update voice configuration for the ecosystem."""
        try:
            # This would update the voice configuration in the database
            # For now, return True as a placeholder
            logger.info(f"Updating voice config for ecosystem {self.ecosystem_id}")
            return True
        except Exception as e:
            logger.error(f"Error updating voice config: {e}")
            return False


# Global voice service instance
_voice_services: Dict[int, VoiceService] = {}


def get_voice_service(ecosystem_id: int) -> VoiceService:
    """Get or create a voice service instance for the ecosystem."""
    if ecosystem_id not in _voice_services:
        _voice_services[ecosystem_id] = VoiceService(ecosystem_id)
    return _voice_services[ecosystem_id]

```

## Voice Tools

### tools\voice\base.py
**Size:** 6241 bytes | **Lines:** 143 | **Modified:** 2025-09-13T07:44:41.632714

```
"""
Base Voice Tool Infrastructure

This module provides common functionality for voice tools, handling configuration
retrieval, analytics tracking, and error handling.
"""

import asyncio
import logging
import uuid
import time
from typing import Dict, Any, Optional
from modules.cascading_config import CascadingConfigManager
from modules.analytics.tool_analytics import get_tool_analytics_service

logger = logging.getLogger(__name__)


class BaseVoiceTool:
    """Base class for voice tools."""
    
    def __init__(self, tool_id: str, name: str, description: str, ecosystem_id: int):
        self.tool_id = tool_id
        self.name = name
        self.description = description
        self.category = "voice"
        self.provider = "elevenlabs"
        self.ecosystem_id = ecosystem_id
    
    async def _get_voice_config(self) -> Dict[str, Any]:
        """Get voice configuration for the ecosystem."""
        try:
            from modules.ecosystem_api_keys import EcosystemAPIKeyManager
            from modules.database import SessionLocal
            
            # Check if provider is enabled
            config_manager = CascadingConfigManager()
            settings = config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            provider_config = settings.get("provider_configs", {}).get("elevenlabs", {})
            
            if not provider_config.get("is_enabled", True):
                raise ValueError("ElevenLabs voice is not enabled for this ecosystem")
            
            # Get API key from the proper API key manager
            db = SessionLocal()
            try:
                api_key = EcosystemAPIKeyManager.get_api_key(db, self.ecosystem_id, "elevenlabs")
                if not api_key:
                    raise ValueError("ElevenLabs API key not configured")
                
                # Return provider config with API key
                voice_config = provider_config.copy()
                voice_config["api_key"] = api_key
                return voice_config
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Failed to get voice config for ecosystem {self.ecosystem_id}: {e}")
            raise
    
    async def _track_voice_analytics(self, tool_name: str, success: bool, 
                                   response_time_ms: int, metadata: Dict[str, Any]):
        """Track voice usage analytics."""
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            
            db = SessionLocal()
            try:
                # Find the primary agent for this ecosystem to use for analytics
                primary_agent = db.query(Agent).filter(
                    Agent.ecosystem_id == self.ecosystem_id,
                    Agent.is_active == True
                ).first()
                
                if primary_agent:
                    analytics_service = get_tool_analytics_service(db)
                    analytics_service.track_tool_call(
                        tool_id=tool_name,
                        agent_id=primary_agent.id,  # Use primary agent for voice tool analytics
                        ecosystem_id=self.ecosystem_id,
                        success=success,
                        response_time_ms=response_time_ms,
                        error_message=None if success else metadata.get("error", "Unknown error"),
                        tool_input=metadata.get("input"),
                        tool_output=metadata.get("output")
                    )
                else:
                    logger.warning(f"No active agent found in ecosystem {self.ecosystem_id} for voice analytics")
                    
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Failed to track voice analytics: {e}")
            # Don't raise here as analytics failure shouldn't break the tool
    
    async def _validate_voice_input(self, args: Dict[str, Any], required_fields: list) -> None:
        """Validate voice tool input parameters."""
        for field in required_fields:
            if field not in args or not args[field]:
                raise ValueError(f"Required field '{field}' is missing or empty")
        
        # Additional voice-specific validations
        if 'text' in args and len(args['text']) > 5000:
            raise ValueError("Text length exceeds maximum limit of 5000 characters")
        
        if 'audio_url' in args and not args['audio_url'].startswith(('http://', 'https://')):
            raise ValueError("Audio URL must be a valid HTTP/HTTPS URL")
    
    def _format_voice_error(self, error: Exception, context: str = "") -> str:
        """Format voice-specific error messages."""
        error_msg = str(error)
        
        if "API key" in error_msg:
            return "Voice service configuration error. Please check API key settings."
        elif "rate limit" in error_msg.lower():
            return "Voice service rate limit exceeded. Please try again later."
        elif "audio" in error_msg.lower():
            return f"Audio processing error: {error_msg}"
        elif "network" in error_msg.lower() or "timeout" in error_msg.lower():
            return "Voice service temporarily unavailable. Please try again."
        else:
            return f"Voice processing error: {error_msg}"
    
    async def _execute_with_retry(self, operation, max_retries: int = 2, 
                                delay: float = 1.0) -> Any:
        """Execute an operation with retry logic."""
        last_error = None
        
        for attempt in range(max_retries + 1):
            try:
                return await operation()
            except Exception as e:
                last_error = e
                if attempt < max_retries:
                    logger.warning(f"Voice operation attempt {attempt + 1} failed: {e}. Retrying...")
                    await asyncio.sleep(delay * (2 ** attempt))  # Exponential backoff
                else:
                    logger.error(f"Voice operation failed after {max_retries + 1} attempts: {e}")
        
        raise last_error

```

### tools\voice\transcribe_audio.py
**Size:** 6971 bytes | **Lines:** 173 | **Modified:** 2025-09-13T07:44:41.627672

```
"""
Speech-to-Text Tool

This module implements the transcribe_audio tool for converting speech to text using ElevenLabs STT API.
"""

import asyncio
import httpx
import time
import logging
from typing import Dict, Any
from .base import BaseVoiceTool
from modules.storage.factory import StorageProviderFactory

logger = logging.getLogger(__name__)


async def fetch_to_bytes(url: str) -> bytes:
    """Fetch file from URL or storage and return as bytes."""
    try:
        # If it's a URL, fetch directly
        if url.startswith(('http://', 'https://')):
            async with httpx.AsyncClient() as client:
                response = await client.get(url)
                response.raise_for_status()
                return response.content
        
        # Otherwise, try to get from storage
        # This is a simplified version - in practice you'd need to know the storage provider
        # For now, we'll just try to fetch as URL
        async with httpx.AsyncClient() as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.content
            
    except Exception as e:
        logger.error(f"Failed to fetch file to bytes: {e}")
        raise


class TranscribeAudioTool(BaseVoiceTool):
    """Transcribe audio to text using ElevenLabs STT."""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(
            tool_id="transcribe_audio",
            name="Speech to Text",
            description="Transcribe audio to text using ElevenLabs",
            ecosystem_id=ecosystem_id
        )
    
    async def _execute(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the speech-to-text conversion."""
        start_time = time.perf_counter()
        
        try:
            # Validate input - accept either audio_url or audio_data
            if 'audio_url' in args:
                await self._validate_voice_input(args, ['audio_url'])
                audio_url = args["audio_url"]
                # Fetch audio file using existing storage service
                audio_bytes, mime_type = await fetch_to_bytes(audio_url)
            elif 'audio_data' in args:
                await self._validate_voice_input(args, ['audio_data'])
                audio_bytes = args["audio_data"]
                audio_format = args.get("audio_format", "wav")
                mime_type = f"audio/{audio_format}"
            else:
                raise ValueError("Either 'audio_url' or 'audio_data' must be provided")
            
            # Get voice configuration
            voice_config = await self._get_voice_config()
            
            # Extract parameters
            model_id = args.get("model_id") or voice_config.get("default_stt_model", "scribe_v1")
            language = args.get("language")
            timestamps = args.get("timestamps", True)
            diarize = args.get("diarize", False)
            punctuate = args.get("punctuate", True)
            
            # Transcribe audio using ElevenLabs STT API
            transcription_result = await self._transcribe_audio(
                audio_bytes, mime_type, model_id, language, 
                timestamps, diarize, punctuate, voice_config
            )
            
            latency_ms = int((time.perf_counter() - start_time) * 1000)
            
            # Track analytics
            await self._track_voice_analytics(
                tool_name="transcribe_audio",
                success=True,
                response_time_ms=latency_ms,
                metadata={
                    "model_id": model_id,
                    "language": language,
                    "audio_size_bytes": len(audio_bytes),
                    "transcript_length": len(transcription_result.get("text", "")),
                    "segments_count": len(transcription_result.get("segments", []))
                }
            )
            
            return {
                "status": "completed",
                "output": {
                    "text": transcription_result.get("text", ""),
                    "segments": transcription_result.get("segments", []),
                    "language": transcription_result.get("language"),
                    "provider": "elevenlabs",
                    "model_id": model_id,
                    "latency_ms": latency_ms,
                    "audio_size_bytes": len(audio_bytes)
                },
                "parent_audio_url": audio_url
            }
            
        except Exception as e:
            latency_ms = int((time.perf_counter() - start_time) * 1000)
            
            # Track error analytics
            await self._track_voice_analytics(
                tool_name="transcribe_audio",
                success=False,
                response_time_ms=latency_ms,
                metadata={"error": str(e)}
            )
            
            return {
                "status": "error",
                "error": self._format_voice_error(e, "STT transcription"),
                "output": None
            }
    
    async def _transcribe_audio(self, audio_bytes: bytes, mime_type: str, 
                              model_id: str, language: str, timestamps: bool,
                              diarize: bool, punctuate: bool, 
                              voice_config: Dict[str, Any]) -> Dict[str, Any]:
        """Transcribe audio using ElevenLabs STT API."""
        
        async def _api_call():
            headers = {"xi-api-key": voice_config["api_key"]}
            files = {"file": ("input.wav", audio_bytes, mime_type or "audio/wav")}
            
            data = {"model_id": model_id}
            if language:
                data["language"] = language
            if timestamps is not None:
                data["timestamps"] = str(timestamps).lower()
            if diarize is not None:
                data["diarize"] = str(diarize).lower()
            if punctuate is not None:
                data["punctuate"] = str(punctuate).lower()
            
            logger.info(f"Making STT request with model_id={model_id}, audio_size={len(audio_bytes)} bytes, mime_type={mime_type}")
            logger.info(f"Request data: {data}")
            
            async with httpx.AsyncClient(timeout=120) as client:
                response = await client.post(
                    "https://api.elevenlabs.io/v1/speech-to-text",
                    headers=headers,
                    data=data,
                    files=files
                )
                
                # Log response details for debugging
                logger.info(f"STT API response status: {response.status_code}")
                if response.status_code != 200:
                    logger.error(f"STT API error response: {response.text}")
                
                response.raise_for_status()
                return response.json()
        
        return await self._execute_with_retry(_api_call)

```

### tools\voice\speak_text.py
**Size:** 6324 bytes | **Lines:** 161 | **Modified:** 2025-09-10T10:08:30.788390

```
"""
Text-to-Speech Tool

This module implements the speak_text tool for converting text to speech using ElevenLabs TTS API.
"""

import asyncio
import httpx
import uuid
import time
import io
import logging
from typing import Dict, Any
from .base import BaseVoiceTool
from modules.services.file_storage_service import FileStorageService
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


class SpeakTextTool(BaseVoiceTool):
    """Convert text to speech using ElevenLabs TTS."""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(
            tool_id="speak_text",
            name="Text to Speech",
            description="Convert text to speech using ElevenLabs",
            ecosystem_id=ecosystem_id
        )
    
    async def _execute(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the text-to-speech conversion."""
        start_time = time.perf_counter()
        
        try:
            # Validate input
            await self._validate_voice_input(args, ['text'])
            
            # Get voice configuration
            voice_config = await self._get_voice_config()
            
            # Extract parameters with defaults
            text = args["text"]
            voice_id = args.get("voice_id") or voice_config.get("default_voice_id", "Rachel")
            model_id = args.get("model_id") or voice_config.get("default_tts_model", "eleven_multilingual_v2")
            audio_format = args.get("format", "mp3")
            
            # Voice settings
            voice_settings = {
                "stability": args.get("stability", voice_config.get("voice_settings", {}).get("stability", 0.5)),
                "similarity_boost": args.get("similarity_boost", voice_config.get("voice_settings", {}).get("similarity_boost", 0.75)),
                "style": args.get("style", voice_config.get("voice_settings", {}).get("style", 0.0)),
                "use_speaker_boost": args.get("use_speaker_boost", voice_config.get("voice_settings", {}).get("use_speaker_boost", True))
            }
            
            # Generate audio using ElevenLabs API
            audio_bytes = await self._generate_audio(text, voice_id, model_id, audio_format, voice_settings, voice_config)
            
            # Store audio file using existing storage service
            audio_url = await self._store_audio_file(audio_bytes, audio_format)
            
            latency_ms = int((time.perf_counter() - start_time) * 1000)
            
            # Track analytics
            await self._track_voice_analytics(
                tool_name="speak_text",
                success=True,
                response_time_ms=latency_ms,
                metadata={
                    "voice_id": voice_id,
                    "model_id": model_id,
                    "format": audio_format,
                    "text_length": len(text),
                    "audio_size_bytes": len(audio_bytes)
                }
            )
            
            return {
                "status": "completed",
                "output": {
                    "audio_url": audio_url,
                    "format": audio_format,
                    "provider": "elevenlabs",
                    "model_id": model_id,
                    "voice_id": voice_id,
                    "latency_ms": latency_ms,
                    "text_length": len(text),
                    "audio_size_bytes": len(audio_bytes)
                }
            }
            
        except Exception as e:
            latency_ms = int((time.perf_counter() - start_time) * 1000)
            
            # Track error analytics
            await self._track_voice_analytics(
                tool_name="speak_text",
                success=False,
                response_time_ms=latency_ms,
                metadata={"error": str(e)}
            )
            
            return {
                "status": "error",
                "error": self._format_voice_error(e, "TTS generation"),
                "output": None
            }
    
    async def _generate_audio(self, text: str, voice_id: str, model_id: str, 
                            audio_format: str, voice_settings: Dict[str, Any], 
                            voice_config: Dict[str, Any]) -> bytes:
        """Generate audio using ElevenLabs TTS API."""
        
        async def _api_call():
            headers = {
                "xi-api-key": voice_config["api_key"],
                "Accept": f"audio/{audio_format if audio_format != 'mp3' else 'mpeg'}"
            }
            
            body = {
                "text": text,
                "model_id": model_id,
                "voice_settings": voice_settings
            }
            
            endpoint = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format={audio_format}"
            
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(endpoint, headers=headers, json=body)
                response.raise_for_status()
                return response.content
        
        return await self._execute_with_retry(_api_call)
    
    async def _store_audio_file(self, audio_bytes: bytes, audio_format: str) -> str:
        """Store audio file using existing file storage service."""
        db = SessionLocal()
        try:
            storage_service = FileStorageService(db, self.ecosystem_id)
            file_path = f"tts/{self.ecosystem_id}/{uuid.uuid4()}.{audio_format}"
            
            # Create a file-like object from bytes
            audio_file = io.BytesIO(audio_bytes)
            audio_file.name = f"tts_{uuid.uuid4()}.{audio_format}"
            
            result = await storage_service.upload_file(
                file_data=audio_file,
                filename=audio_file.name,
                content_type=f"audio/{audio_format if audio_format != 'mp3' else 'mpeg'}",
                agent_id=None,  # Voice tools are ecosystem-level
                user_id=None
            )
            
            if not result.get('success'):
                raise ValueError(f"File storage failed: {result.get('error_message', 'Unknown error')}")
            
            return result.get('url')
            
        finally:
            db.close()

```

## Configuration

### docker\docker-compose.dev.yml
**Size:** 7593 bytes | **Lines:** 273 | **Modified:** 2025-09-12T22:18:07.498762

```
name: laborforge-dev

services:
  postgres:
    image: postgres:15
    ports:
      - "127.0.0.1:15432:5432"
    environment:
      - POSTGRES_DB=app_db
      - POSTGRES_USER=postgres
      - POSTGRES_PASSWORD=postgres
      - POSTGRES_INITDB_ARGS=--encoding=UTF-8 --lc-collate=C --lc-ctype=C
    volumes:
      - postgres_data:/var/lib/postgresql/data
    networks: [laborforge_network]
    restart: unless-stopped
    mem_limit: 256m
    cpus: "0.25"
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -d app_db"]
      interval: 10s
      timeout: 5s
      retries: 30
      start_period: 10s

  redis:
    image: redis:7-alpine
    ports:
      - "127.0.0.1:6379:6379"
    command: redis-server --appendonly yes --maxmemory 128mb --maxmemory-policy allkeys-lru
    volumes:
      - redis_data:/data
    networks: [laborforge_network]
    restart: unless-stopped
    mem_limit: 128m
    cpus: "0.25"
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 5s
      retries: 30
      start_period: 10s

  # ---- Vector DBs: enable ONE via profiles ----
  chroma:
    image: chromadb/chroma:0.5.4
    environment:
      CHROMA_SERVER_HOST: 0.0.0.0
      CHROMA_SERVER_HTTP_PORT: 8000
      CHROMA_SERVER_CORS_ALLOW_ORIGINS: '["*"]'
    ports:
      - "127.0.0.1:8001:8000"
    volumes:
      - chroma_data:/chroma/chroma
    networks: [laborforge_network]
    restart: unless-stopped
    mem_limit: 1g
    cpus: "1.0"
    healthcheck:
      test: ["CMD-SHELL", "wget -qO- http://127.0.0.1:8000/api/v1/version || curl -f http://127.0.0.1:8000/api/v1/version || exit 1"]
      interval: 15s
      timeout: 10s
      retries: 30
      start_period: 30s

  qdrant:
    image: qdrant/qdrant:1.11.0
    profiles: ["vdb_qdrant"]
    ports:
      - "127.0.0.1:6333:6333"
      - "127.0.0.1:6334:6334"
    volumes:
      - qdrant_data:/qdrant/storage
    networks: [laborforge_network]
    restart: unless-stopped
    mem_limit: 1g
    cpus: "1.0"
    healthcheck:
      test: ["CMD-SHELL", "wget -qO- http://127.0.0.1:6333/ready || exit 1"]
      interval: 10s
      timeout: 5s
      retries: 20

  milvus:
    image: milvusdb/milvus:v2.5.0-standalone
    profiles: ["vdb_milvus"]
    ports:
      - "127.0.0.1:19530:19530"
      - "127.0.0.1:9091:9091"
    volumes:
      - milvus_data:/var/lib/milvus
    networks: [laborforge_network]
    restart: unless-stopped
    mem_limit: 2g
    cpus: "2.0"
    healthcheck:
      test: ["CMD-SHELL", "wget -qO- http://127.0.0.1:9091/healthz || exit 1"]
      interval: 10s
      timeout: 5s
      retries: 30

  api:
    build:
      context: ..
      dockerfile: docker/Dockerfile
    ports:
      - "127.0.0.1:8000:8000"
    extra_hosts:
      - "host.docker.internal:host-gateway"
    volumes:
      - ..:/app
      - ../frontend:/app/frontend
    env_file:
      - .env
    environment:
      - DATABASE_URL=postgresql+psycopg2://postgres:postgres@postgres:5432/app_db
      - POSTGRES_HOST=postgres
      - POSTGRES_PORT=5432
      - POSTGRES_DB=app_db
      - POSTGRES_USER=postgres
      - POSTGRES_PASSWORD=postgres
      - REDIS_HOST=redis
      - REDIS_PORT=6379
      - REDIS_DB=0
      - CHROMA_HOST=chroma
      - CHROMA_PORT=8000
      - QDRANT_HOST=qdrant
      - QDRANT_PORT=6333
      - MILVUS_HOST=milvus
      - MILVUS_PORT=19530
      - MINIO_ENDPOINT=http://minio:9000
      - MINIO_ACCESS_KEY=minioadmin
      - MINIO_SECRET_KEY=minioadmin
      - MINIO_BUCKET=laborforge
      - DEFAULT_STORAGE_PROVIDER=minio
      - UVICORN_WORKERS=1
      - UVICORN_LOOP=asyncio
      - MAX_WORKERS=1
      - WORKER_MEMORY_LIMIT=256m
      - UVICORN_RELOAD=false
      - PYTHONUNBUFFERED=1
      - PYTHONDONTWRITEBYTECODE=1
      # OAuth2 Configuration (for external integrations)
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
      minio:
        condition: service_healthy
    networks: [laborforge_network]
    restart: unless-stopped
    mem_limit: 3g
    cpus: "1.5"
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"
    healthcheck:
      test:
        [
          "CMD-SHELL",
          "python - <<'PY'\nimport urllib.request,sys,json\ntry:\n response = urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)\n if response.getcode() == 200:\n   data = json.loads(response.read().decode())\n   if data.get('status') == 'healthy':\n     sys.exit(0)\n   else:\n     sys.exit(1)\n else:\n   sys.exit(1)\nexcept Exception:\n sys.exit(1)\nPY",
        ]
      interval: 15s
      timeout: 10s
      retries: 20
      start_period: 30s

  frontend:
    build:
      context: ../frontend
      dockerfile: ../docker/Dockerfile.frontend
    command: sh -lc "npm ci --include=optional --legacy-peer-deps && npm run dev -- --host 0.0.0.0 --port 3000"
    ports:
      - "127.0.0.1:3000:3000"  # Restored to localhost-only access
    volumes:
      - ../frontend:/app
      - frontend_node_modules:/app/node_modules
    environment:
      VITE_API_URL: https://laborforge.local:8080/api
      VITE_API_TARGET: http://api:8000
      NODE_OPTIONS: --max-old-space-size=1024
      NODE_ENV: development
      VITE_DEV_SERVER_HOST: 0.0.0.0
      VITE_DEV_SERVER_PORT: 3000
      VITE_HTTPS_ENABLED: true
    healthcheck:
      test:
        [
          "CMD-SHELL",
          "node -e \"require('http').get('http://127.0.0.1:3000', r=>process.exit(r.statusCode===200?0:1)).on('error',()=>process.exit(1))\"",
        ]
      interval: 10s
      timeout: 5s
      retries: 36
      start_period: 15s
    networks: [laborforge_network]
    restart: unless-stopped
    mem_limit: 1.5g
    cpus: "1.0"
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"

  nginx:
    image: nginx:alpine
    ports:
      - "8080:443"  # HTTPS port on 8080
      - "8081:80"   # HTTP port on 8081 (redirects to HTTPS)
    volumes:
      - ./nginx-https.conf:/etc/nginx/nginx.conf
      - ../docker/ssl:/etc/nginx/ssl:ro  # SSL certificates
    depends_on:
      api:
        condition: service_healthy
      frontend:
        condition: service_healthy
    networks: [laborforge_network]
    restart: unless-stopped
    mem_limit: 256m
    cpus: "0.5"
    healthcheck:
      test: ["CMD-SHELL", "nc -z 127.0.0.1 80 && nc -z 127.0.0.1 443 || exit 1"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 30s


  # MinIO for S3-compatible local storage
  minio:
    image: minio/minio:latest
    ports:
      - "127.0.0.1:9000:9000"
      - "127.0.0.1:9001:9001"
    environment:
      MINIO_ROOT_USER: minioadmin
      MINIO_ROOT_PASSWORD: minioadmin
      # Development overrides
      LABORFORGE_ECOSYSTEM_ID: ${LABORFORGE_ECOSYSTEM_ID:-1}
      LABORFORGE_USER_ID: ${LABORFORGE_USER_ID:-1}
      LABORFORGE_USER_EMAIL: ${LABORFORGE_USER_EMAIL:-admin@laborforge.local}
      LABORFORGE_ECOSYSTEM_SLUG: ${LABORFORGE_ECOSYSTEM_SLUG:-admin}
      LABORFORGE_API_URL: ${LABORFORGE_API_URL:-http://api:8000}
    command: server /data --console-address ":9001"
    volumes:
      - minio_data:/data
    networks: [laborforge_network]
    restart: unless-stopped
    mem_limit: 256m
    cpus: "0.25"
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:9000/minio/health/live"]
      interval: 30s
      timeout: 20s
      retries: 3

networks:
  laborforge_network:
    driver: bridge

volumes:
  postgres_data:
  redis_data:
  chroma_data:
  qdrant_data:
  milvus_data:
  frontend_node_modules:
  minio_data: 

```

### docker\nginx-https.conf
**Size:** 3477 bytes | **Lines:** 106 | **Modified:** 2025-09-12T22:18:07.411474

```
events {
    worker_connections 1024;
}

http {
    upstream api_upstream {
        server api:8000;
    }

    upstream frontend_upstream {
        server frontend:3000;
    }

    # HTTP to HTTPS redirect
    server {
        listen 80;
        server_name laborforge.local;
        return 301 https://$server_name:8080$request_uri;
    }

    # HTTPS server
    server {
        listen 443 ssl http2;
        server_name laborforge.local;

        # SSL configuration
        ssl_certificate /etc/nginx/ssl/server-cert.pem;
        ssl_certificate_key /etc/nginx/ssl/server-key.pem;
        ssl_protocols TLSv1.2 TLSv1.3;
        ssl_ciphers ECDHE-RSA-AES256-GCM-SHA512:DHE-RSA-AES256-GCM-SHA512:ECDHE-RSA-AES256-GCM-SHA384:DHE-RSA-AES256-GCM-SHA384;
        ssl_prefer_server_ciphers off;
        ssl_session_cache shared:SSL:10m;
        ssl_session_timeout 10m;

        # Security headers
        add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
        add_header X-Frame-Options DENY always;
        add_header X-Content-Type-Options nosniff always;
        add_header Referrer-Policy "strict-origin-when-cross-origin" always;

        # API routes
        location /api/ {
            proxy_pass http://api_upstream;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            
            # WebSocket support
            proxy_http_version 1.1;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";
            
            # Timeouts
            proxy_read_timeout 120s;
            proxy_send_timeout 120s;
            proxy_connect_timeout 30s;
            
            # Handle timeouts gracefully
            proxy_intercept_errors on;
            error_page 504 = @api_timeout_handler;
        }

        # Frontend routes
        location / {
            proxy_pass http://frontend_upstream;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            
            # WebSocket support for dev server
            proxy_http_version 1.1;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";
            
            # Timeouts
            proxy_read_timeout 60s;
            proxy_send_timeout 60s;
            proxy_connect_timeout 30s;
            
            # Handle timeouts gracefully
            proxy_intercept_errors on;
            error_page 504 = @frontend_timeout_handler;
        }

        # Static files
        location /static/ {
            alias /usr/share/nginx/html/static/;
            expires 1y;
            add_header Cache-Control "public, immutable";
        }

        # Timeout handlers
        location @api_timeout_handler {
            add_header Content-Type application/json always;
            return 504 '{"error": "API request timeout", "message": "The request took too long to process"}';
        }

        location @frontend_timeout_handler {
            add_header Content-Type text/html always;
            return 504 '<html><body><h1>Request Timeout</h1><p>The request took too long to process</p></body></html>';
        }
    }
}


```

## Core System Integration

### modules\api\conversations.py
**Size:** 130960 bytes | **Lines:** 2672 | **Modified:** 2025-09-11T22:45:27.202916

```
from fastapi import APIRouter, HTTPException, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from datetime import datetime
import time
import json
import re # Added for cleaning up streaming response
import uuid # Added for request ID
import tiktoken # For token counting
import asyncio # For async TTS generation

from modules.database import get_db, SessionLocal
from modules.models import Conversation, Message, ConversationAnalytics, Agent, User, UserEcosystemMembership
from modules.logging_utils import get_logger, performance_logger
from modules.providers.factory import get_llm_client
from modules.utils import get_embedding, init_vector_store
from modules.memory import create_conversation_memory
# from modules.langchain_core import LangChainProvider  # REMOVED - Phase 3 architecture
from modules.api.auth import current_active_user
from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.conversation_logging import get_conversation_logger, ConversationEventType, ToolStatus
from modules.models import EcosystemToolConfig, AgentToolConfig
from modules.llm_cleanup import clean_llm_response, clean_streaming_llm_response
from modules.error_handler import ErrorHandler
from modules.streaming.unified_manager import unified_streaming_manager, langchain_integration
from modules.cascading_config import CascadingConfigManager
from modules.analytics.tool_analytics import get_tool_analytics_service
from modules.validation.tool_validation import get_tool_validator
from modules.retry.tool_retry_service import get_tool_retry_service

router = APIRouter(prefix="/conversations", tags=["conversations"])

async def execute_tool_with_retry(tool_func, tool_name: str, *args, **kwargs):
    """Execute a tool function with retry logic."""
    retry_service = get_tool_retry_service()
    
    async def tool_call_wrapper():
        return await tool_func(*args, **kwargs)
    
    return await retry_service.retry_tool_call(tool_call_wrapper, tool_name)
logger = get_logger("conversations")
error_handler = ErrorHandler()

def _make_chunk_serializable(chunk):
    """Convert LangChain objects in chunk to JSON-serializable format."""
    if isinstance(chunk, dict):
        serializable = {}
        for key, value in chunk.items():
            if key == "messages" and isinstance(value, list):
                # Convert LangChain messages to dict format
                serializable[key] = []
                for msg in value:
                    if hasattr(msg, 'content') and hasattr(msg, 'type'):
                        serializable[key].append({
                            "type": msg.type,
                            "content": msg.content
                        })
                    else:
                        serializable[key].append(str(msg))
            else:
                serializable[key] = _make_chunk_serializable(value)
        return serializable
    elif isinstance(chunk, list):
        return [_make_chunk_serializable(item) for item in chunk]
    else:
        # For other types, convert to string if not JSON serializable
        try:
            json.dumps(chunk)
            return chunk
        except (TypeError, ValueError):
            return str(chunk)

# Token management constants
MAX_TOKENS = 8000  # Conservative limit
RESERVE_TOKENS = 1000  # Reserve for response
MAX_MESSAGES = 20  # Fallback limit

class MessageResponse(BaseModel):
    id: int
    conversation_id: int
    role: str
    content: str
    created_at: datetime


class FileContentDTO(BaseModel):
    file_id: int
    filename: str
    extracted_content: str

class ConversationResponse(BaseModel):
    id: int
    agent_id: int
    ecosystem_id: int
    title: Optional[str] = None
    status: str
    created_at: datetime
    updated_at: datetime
    message_count: int
    first_message: Optional[str] = None
    agent_name: Optional[str] = None
    agent_persona: Optional[str] = None

class ConversationDetailResponse(BaseModel):
    id: int
    agent_id: int
    ecosystem_id: int
    title: Optional[str] = None
    status: str
    created_at: datetime
    updated_at: datetime
    message_count: int
    agent_name: Optional[str] = None
    agent_persona: Optional[str] = None
    created_by_user_id: int
    created_by_username: Optional[str] = None
    messages: List[MessageResponse]

class ConversationCreateDTO(BaseModel):
    agent_id: int
    title: Optional[str] = None
    use_hardcoded_prompt: Optional[bool] = False

class MessageCreateDTO(BaseModel):
    content: str
    content_type: str = "text"
    metadata: Optional[Dict] = None

class MessageResponseDTO(BaseModel):
    id: int
    conversation_id: int
    sender: str
    content: str
    content_type: str
    role: str
    tokens_used: Optional[int] = None
    model_used: Optional[str] = None
    provider_used: Optional[str] = None
    response_time_ms: Optional[int] = None
    reasoning: Optional[str] = None
    confidence: Optional[float] = None
    tools_used: Optional[List] = None
    created_at: datetime
    # New: Sender information for dynamic labeling
    sender_info: Optional[Dict[str, Any]] = None
    # Enhanced metadata for debugging and tool usage
    raw_response: Optional[str] = None  # Raw LLM response (superadmin only)
    tool_usage_details: Optional[List[Dict[str, Any]]] = None  # Detailed tool usage info
    reasoning_details: Optional[str] = None  # Chain of thought reasoning
    has_tool_usage: Optional[bool] = None  # Flag for tool usage
    has_reasoning: Optional[bool] = None  # Flag for reasoning

class ConversationResponseDTO(BaseModel):
    id: int
    agent_id: int
    title: Optional[str]
    status: str
    message_count: int
    total_tokens: int
    created_at: datetime
    updated_at: datetime

class ConversationAnalyticsDTO(BaseModel):
    id: int
    conversation_id: int
    avg_response_time: Optional[float]
    user_message_count: int
    agent_message_count: int
    sentiment_score: Optional[float]
    topic_keywords: List[str]
    complexity_score: Optional[float]
    total_tokens: int
    total_cost: float
    summary: Optional[str]
    key_insights: List[str]
    action_items: List[str]
    created_at: datetime
    updated_at: datetime

#  API Endpoints 
@router.post("", response_model=ConversationResponseDTO)
@performance_logger("create_conversation")
async def create_conversation(
    payload: ConversationCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can create conversations in any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    # Verify agent exists and is in the same ecosystem
    agent = db.query(Agent).filter(Agent.id == payload.agent_id, Agent.ecosystem_id == ecosystem_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found in this ecosystem")
    # Create conversation
    conversation_metadata = {}
    if hasattr(payload, 'use_hardcoded_prompt') and payload.use_hardcoded_prompt:
        conversation_metadata["use_hardcoded_prompt"] = True
    
    conversation = Conversation(
        agent_id=payload.agent_id,
        title=payload.title or f"Conversation with {agent.name}",
        status="active",
        ecosystem_id=ecosystem_id,
        created_by_user_id=user.id,
        can_continue_user_ids=[user.id],  # Only the creator can continue by default
        conversation_metadata=conversation_metadata
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation

@router.get("/list", response_model=List[ConversationResponse])
async def get_conversations(
    skip: int = 0,
    limit: int = 50,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get list of conversations with summary information"""
    query = db.query(Conversation)
    
    # Filter by ecosystem if specified
    if ecosystem_id:
        query = query.filter(Conversation.ecosystem_id == ecosystem_id)
    else:
        # Default to current ecosystem from request headers
        query = query.filter(Conversation.ecosystem_id == current_ecosystem_id)
    
    # Filter by agent if specified
    if agent_id:
        query = query.filter(Conversation.agent_id == agent_id)
    
    # Get conversations with message count and first message
    conversations = query.offset(skip).limit(limit).all()
    
    result = []
    for conv in conversations:
        # Get message count
        message_count = db.query(Message).filter(Message.conversation_id == conv.id).count()
        
        # Get first message
        first_message = db.query(Message).filter(
            Message.conversation_id == conv.id,
            Message.role == "user"
        ).order_by(Message.created_at.asc()).first()
        
        # Get agent info
        agent = db.query(Agent).filter(Agent.id == conv.agent_id).first()
        
        result.append(ConversationResponse(
            id=conv.id,
            agent_id=conv.agent_id,
            ecosystem_id=conv.ecosystem_id,
            title=conv.title,
            status=conv.status,
            created_at=conv.created_at,
            updated_at=conv.updated_at,
            message_count=message_count,
            first_message=first_message.content if first_message else None,
            agent_name=agent.name if agent else None,
            agent_persona=agent.persona if agent else None
        ))
    
    return result

@router.get("", response_model=List[ConversationResponseDTO])
@performance_logger("list_conversations")
def list_conversations(
    agent_id: Optional[int] = None,
    status: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    query = db.query(Conversation).filter(Conversation.ecosystem_id == ecosystem_id)
    if agent_id:
        query = query.filter(Conversation.agent_id == agent_id)
    if status:
        query = query.filter(Conversation.status == status)
    conversations = query.order_by(Conversation.updated_at.desc()).offset(offset).limit(limit).all()
    return conversations

@router.get("/{conversation_id}", response_model=ConversationResponseDTO)
@performance_logger("get_conversation")
def get_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can access conversations from any ecosystem
    if user.is_superuser:
        # Superusers can access any conversation
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
    else:
        # Regular users need ecosystem membership and conversation must be in their ecosystem
        require_ecosystem_membership(user, ecosystem_id)
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.ecosystem_id == ecosystem_id).first()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")
    return conversation

@router.post("/{conversation_id}/messages", response_model=MessageResponseDTO)
@performance_logger("add_message")
async def add_message(
    conversation_id: int,
    message: MessageCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can add messages in any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    logger.info(f"Adding message to conversation {conversation_id}")
    
    # Get conversation and verify it exists
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.ecosystem_id == ecosystem_id).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")
    
    # Check if user can continue this conversation
    if not can_user_continue_conversation(user, conversation):
        raise HTTPException(status_code=403, detail="You cannot continue this conversation. Only the creator or authorized users can continue it.")
    
    if conversation.status != "active":
        raise HTTPException(status_code=400, detail="Conversation is not active")
    
    # Get agent
    agent = db.query(Agent).filter(Agent.id == conversation.agent_id, Agent.ecosystem_id == ecosystem_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found in this ecosystem")
    
    # Calculate tokens for user message
    
    try:
        # Use appropriate tokenizer based on agent's model
        if "gpt" in agent.model.lower():
            try:
                tokenizer = tiktoken.encoding_for_model(agent.model)
                user_tokens = len(tokenizer.encode(message.content))
            except Exception:
                # Fallback for unknown GPT models
                tokenizer = tiktoken.get_encoding("cl100k_base")
                user_tokens = len(tokenizer.encode(message.content))
        elif "claude" in agent.model.lower():
            tokenizer = tiktoken.get_encoding("cl100k_base")
            user_tokens = len(tokenizer.encode(message.content))
        elif "gemini" in agent.model.lower():
            # Gemini token counting (approximate)
            user_tokens = len(message.content.split()) * 1.3
        else:
            # Default tokenizer
            tokenizer = tiktoken.get_encoding("cl100k_base")
            user_tokens = len(tokenizer.encode(message.content))
    except Exception as e:
        logger.warning(f"Failed to count user tokens for {agent.model}: {e}")
        user_tokens = len(message.content.split()) * 1.3  # Fallback estimate
    
    # Save user message with token tracking
    user_message = Message(
        conversation_id=conversation_id,
        sender="user",
        content=message.content,
        content_type=message.content_type,
        role="user",
        tokens_used=int(user_tokens),
        model_used=agent.model,
        provider_used=agent.provider,
        message_metadata={
            **(message.metadata or {}),
            'user_id': user.id,
            'user_name': user.username,
            'user_display_name': f"{user.first_name} {user.last_name}".strip() if user.first_name or user.last_name else user.username
        }
    )
    db.add(user_message)
    db.commit()
    db.refresh(user_message)
    
    # Generate agent response
    start_time = time.time()
    agent_response = await _generate_agent_response(conversation, agent, user_message, db)
    
    # Calculate performance metrics
    end_time = time.time()
    duration_ms = (end_time - start_time) * 1000
    
    # Log detailed conversation event
    logger.set_user_context(str(user.id), str(ecosystem_id))
    logger.set_agent_context(str(agent.id), str(conversation.id))
    
    # Extract message content for logging (truncate for privacy)
    user_message_content = user_message.content[:200] + "..." if len(user_message.content) > 200 else user_message.content
    agent_response_content = agent_response.content[:200] + "..." if len(agent_response.content) > 200 else agent_response.content
    
    logger.log_conversation_event(
        "message_processed",
        f"Processed message in conversation {conversation.id}",
        {
            "duration_ms": duration_ms,
            "user_message": user_message_content,
            "agent_response": agent_response_content,
            "message_length": len(user_message.content),
            "response_length": len(agent_response.content),
            "tokens_used": getattr(agent_response, 'tokens_used', 0),
            "confidence": agent.confidence,
            "agent_name": agent.name,
            "agent_persona": agent.persona,
            "agent_capabilities": agent.capabilities,
            "agent_tools": agent.tools,
            "agent_confidence": agent.confidence,
            "memory_cleared": True,  # We clear memory for new conversations
            "memory_window_size": 20,  # From config
            "loaded_message_count": 0,  # Will be updated by memory system
            "memory_message_count": 2,  # +2 for current exchange
            "success": True
        }
    )
    
    # Update agent response with timing info
    agent_response.response_time_ms = duration_ms
    db.commit()
    db.refresh(agent_response)
    
    # Update conversation stats
    conversation.message_count += 2  # user + agent messages
    conversation.total_tokens += (user_message.tokens_used or 0) + (agent_response.tokens_used or 0)
    conversation.updated_at = datetime.utcnow()
    db.commit()
    
    logger.info(f"Added message to conversation {conversation_id}, response time: {duration_ms}ms")
    return agent_response

@router.post("/{conversation_id}/messages/save", response_model=MessageResponseDTO)
@performance_logger("save_message")
async def save_message(
    conversation_id: int,
    message: MessageCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    require_ecosystem_membership(user, ecosystem_id)
    logger.info(f"Saving message to conversation {conversation_id}")
    
    # Get conversation and verify it exists
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.ecosystem_id == ecosystem_id).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")
    
    if conversation.status != "active":
        raise HTTPException(status_code=400, detail="Conversation is not active")
    
    # Save message
    saved_message = Message(
        conversation_id=conversation_id,
        sender="user",
        content=message.content,
        content_type=message.content_type,
        role="user",
        message_metadata=message.metadata or {}
    )
    db.add(saved_message)
    db.commit()
    db.refresh(saved_message)
    
    # Update conversation stats
    conversation.message_count += 1
    conversation.updated_at = datetime.utcnow()
    db.commit()
    
    logger.info(f"Saved message to conversation {conversation_id}")
    return saved_message

@router.get("/{conversation_id}/can-continue")
@performance_logger("check_can_continue_conversation")
def check_can_continue_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Check if the current user can continue a conversation."""
    logger.info(f"check_can_continue_conversation called for conversation {conversation_id} by user {user.id} (superuser: {user.is_superuser})")
    
    # Check if user is superuser - they can access conversations from any ecosystem
    if user.is_superuser:
        # Superusers can access any conversation
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
    else:
        # Regular users need ecosystem membership and conversation must be in their ecosystem
        require_ecosystem_membership(user, ecosystem_id)
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.ecosystem_id == ecosystem_id).first()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")
    
    can_continue = can_user_continue_conversation(user, conversation)
    logger.info(f"can_user_continue_conversation returned: {can_continue}")
    
    result = {
        "can_continue": can_continue,
        "conversation_id": conversation_id,
        "user_id": user.id,
        "is_superuser": user.is_superuser,
        "created_by_user_id": conversation.created_by_user_id,
        "can_continue_user_ids": conversation.can_continue_user_ids or []
    }
    
    logger.info(f"Returning result: {result}")
    return result

@router.get("/{conversation_id}/stats")
@performance_logger("get_conversation_stats")
def get_conversation_stats(
    conversation_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get conversation statistics including token usage, file count, and tools."""
    try:
        # Verify conversation exists and user has access
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id,
            Conversation.ecosystem_id == ecosystem_id
        ).first()
        
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        
        # Get agent and tools count
        agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
        tools_count = 0
        if agent and agent.tools:
            tools_count = len(agent.tools) if isinstance(agent.tools, list) else 0
        
        # Get file count for this conversation
        from modules.models import Content
        file_count = db.query(Content).filter(
            Content.conversation_id == conversation_id,
            Content.ecosystem_id == ecosystem_id
        ).count()
        
        # Get model context capabilities if available
        model_context_limit = 128000  # Default
        if agent and agent.model and agent.provider:
            try:
                from modules.providers.capability_detector import CapabilityDetector
                context_caps = CapabilityDetector.detect_context_caps(
                    agent.provider, 
                    agent.model, 
                    {}
                )
                if context_caps:
                    model_context_limit = context_caps.max_context
            except Exception as e:
                logger.warning(f"Could not detect context caps for {agent.provider}/{agent.model}: {e}")
        
        # Calculate current token usage
        current_tokens = conversation.total_tokens or 0
        
        return {
            "conversation_id": conversation_id,
            "current_tokens": current_tokens,
            "model_context_limit": model_context_limit,
            "tools_count": tools_count,
            "file_count": file_count,
            "context_usage_percentage": min(100, (current_tokens / model_context_limit) * 100) if model_context_limit > 0 else 0
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting conversation stats: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/{conversation_id}/messages", response_model=List[MessageResponseDTO])
@performance_logger("get_messages")
def get_messages(
    conversation_id: int,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can access conversations from any ecosystem
    if user.is_superuser:
        # Superusers can access any conversation
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
    else:
        # Regular users need ecosystem membership and conversation must be in their ecosystem
        require_ecosystem_membership(user, ecosystem_id)
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.ecosystem_id == ecosystem_id).first()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")
    
    messages = db.query(Message).filter(
        Message.conversation_id == conversation_id
    ).order_by(Message.created_at).offset(offset).limit(limit).all()
    
    # Enhance messages with sender information
    result = []
    for msg in messages:
        sender_info = None
        
        if msg.sender == 'user':
            # Get user information
            user_info = db.query(User).filter(User.id == msg.message_metadata.get('user_id') if msg.message_metadata else None).first()
            sender_info = {
                'type': 'user',
                'id': user_info.id if user_info else None,
                'name': user_info.username if user_info else 'Unknown User',
                'display_name': f"{user_info.first_name} {user_info.last_name}".strip() if user_info and (user_info.first_name or user_info.last_name) else user_info.username if user_info else 'Unknown User'
            }
        elif msg.sender == 'agent':
            # Get agent information
            agent_info = db.query(Agent).filter(Agent.id == msg.message_metadata.get('agent_id') if msg.message_metadata else conversation.agent_id).first()
            sender_info = {
                'type': 'agent',
                'id': agent_info.id if agent_info else None,
                'agent_id': agent_info.id if agent_info else None,
                'name': agent_info.name if agent_info else 'Unknown Agent',
                'display_name': agent_info.name if agent_info else 'Unknown Agent'
            }
        elif msg.sender == 'system':
            sender_info = {
                'type': 'system',
                'name': 'System',
                'display_name': 'System'
            }
        
        # Create MessageResponseDTO with sender_info
        message_dto = MessageResponseDTO(
            id=msg.id,
            conversation_id=msg.conversation_id,
            sender=msg.sender,
            content=msg.content,
            content_type=msg.content_type,
            role=msg.role,
            tokens_used=msg.tokens_used,
            model_used=msg.model_used,
            provider_used=msg.provider_used,
            response_time_ms=msg.response_time_ms,
            reasoning=msg.reasoning,
            confidence=msg.confidence,
            tools_used=msg.tools_used,
            created_at=msg.created_at,
            sender_info=sender_info
        )
        result.append(message_dto)
    
    return result

@router.get("/{conversation_id}/analytics", response_model=ConversationAnalyticsDTO)
@performance_logger("get_conversation_analytics")
def get_conversation_analytics(
    conversation_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    require_ecosystem_membership(user, ecosystem_id)
    analytics = db.query(ConversationAnalytics).filter(
        ConversationAnalytics.conversation_id == conversation_id
    ).first()
    
    if not analytics:
        raise HTTPException(status_code=404, detail="Analytics not found")
    
    return analytics

#  Helper Functions 

def can_user_continue_conversation(user: User, conversation: Conversation) -> bool:
    """Check if a user can continue a conversation."""
    # Only the creator can continue their own conversation
    if conversation.created_by_user_id == user.id:
        return True
    
    # Check if user is in the can_continue_user_ids list (for future flexibility)
    if conversation.can_continue_user_ids and user.id in conversation.can_continue_user_ids:
        return True
    
    return False

async def _generate_agent_response(
    conversation: Conversation,
    agent: Agent,
    user_message: Message,
    db: Session
) -> Message:
    """Generate an agent response using LangChain with memory."""
    try:
        # Debug: Log the agent object at the very beginning
        logger.info(f"DEBUG: Agent object - id: {agent.id}, name: {agent.name}, provider: {agent.provider}, model: {agent.model}")
        logger.info(f"DEBUG: Agent provider type: {type(agent.provider)}")
        logger.info(f"DEBUG: Agent provider is None: {agent.provider is None}")
        logger.info(f"DEBUG: Agent provider is empty string: {agent.provider == ''}")
        
        # Get configuration from database
        config_manager = CascadingConfigManager()
        ecosystem_id = conversation.ecosystem_id
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        
        if "error" in ecosystem_settings:
            logger.error(f"Failed to load ecosystem settings: {ecosystem_settings['error']}")
            raise RuntimeError(f"Configuration error: {ecosystem_settings['error']}")
        
        # Check if local_dev is enabled
        local_dev = ecosystem_settings.get("local_dev", {})
        use_local_defaults = local_dev.get("enabled", False)
        
        logger.info(f"Local dev config: {local_dev}")
        logger.info(f"use_local_defaults: {use_local_defaults}")
        
        # Refactored logic: always use agent's provider/model if present
        if agent.provider and agent.provider != "none":
            provider = agent.provider
            model = agent.model
            endpoint = None
            if use_local_defaults and provider == local_dev.get("provider"):
                endpoint = local_dev.get("endpoint")
            logger.info(f"[REFAC] Using agent's provider/model: provider={provider}, model={model}, endpoint={endpoint}")
        else:
            if use_local_defaults:
                provider = local_dev.get("provider")
                model = local_dev.get("model")
                endpoint = local_dev.get("endpoint")
                if not provider or not model:
                    raise ValueError("Local dev mode requires both provider and model to be configured")
                logger.info(f"[REFAC] Using local_dev defaults: provider={provider}, model={model}, endpoint={endpoint}")
            else:
                # Get default model from ecosystem settings
                default_models = ecosystem_settings.get("default_models", {})
                provider = ecosystem_settings.get("llm_provider")
                model = default_models.get("text_generation")
                endpoint = None
                if not provider or not model:
                    raise ValueError("Ecosystem settings require both llm_provider and default_models.text_generation to be configured")
                logger.info(f"[REFAC] Using ecosystem defaults: provider={provider}, model={model}, endpoint={endpoint}")
        
        # Create LangChain agent with tools
        # When building agent_config, use 'instructions' instead of 'system_prompt'
        agent_config = {
            "provider": provider,
            "model": model,
            "instructions": agent.instructions or agent.persona,
            "temperature": agent.confidence or 0.7,
            "tools": agent.tools or [],  # Add tools from agent configuration
            "ecosystem_id": conversation.ecosystem_id,  # Add ecosystem_id for API key lookup
            "is_platform_agent": agent.is_platform_agent,  # Add system agent flag for API key selection
            "agent_id": agent.id,  # Add agent_id for debug context
            "conversation_id": conversation.id,  # Pass conversation for prompt assembly (debates)
            "use_hardcoded_prompt": conversation.conversation_metadata.get("use_hardcoded_prompt", False)  # Add hardcoded prompt flag
        }
        if endpoint:
            agent_config["endpoint"] = endpoint

        logger.info(f"Creating LangGraph agent for {agent.name} with provider {provider}, model {model}, tools {agent.tools}")
        
        # Debug database session
        logger.info(f"Database session type: {type(db).__name__}")
        logger.info(f"Database session value: {db}")
        
        # Create a fresh database session for agent creation since the dependency-injected one gets closed
        from modules.database import SessionLocal
        agent_db_session = SessionLocal()
        try:
            logger.info(f"Created fresh database session for agent: {type(agent_db_session).__name__}")
            
            # Use new agent factory with fresh database session
            from modules.agents.factory import UnifiedAgentFactory
            agent_instance = UnifiedAgentFactory.create_agent(agent_config, db_session=agent_db_session)
            
        except Exception as e:
            logger.error(f"Failed to create agent: {e}")
            agent_db_session.close()
            raise
        
        # Load previous conversation messages into memory (user/assistant only)
        # Limit to recent messages to prevent memory overflow and session confusion
        memory_window = ecosystem_settings.get("agents", {}).get("memory_window", 20)
        previous_messages = db.query(Message).filter(
            Message.conversation_id == conversation.id
        ).order_by(Message.created_at.desc()).limit(memory_window).all()  # Get recent messages based on config
        
        # Reverse to chronological order for proper context
        previous_messages.reverse()
        
        logger.info(f"Loading {len(previous_messages)} recent messages into LangGraph memory for conversation {conversation.id}")
        
        # Handle memory loading for both tool-enabled agents and conversation managers
        if hasattr(agent_instance, 'memory'):
            # Clear existing memory to prevent accumulation
            agent_instance.memory.clear()
            
            # Conversation manager with memory
            for i, msg in enumerate(previous_messages):
                if msg.role == "user":
                    agent_instance.memory.chat_memory.add_user_message(msg.content)
                    logger.info(f"[Memory Load] #{i+1} USER: {msg.content[:100]}")
                elif msg.role == "assistant":
                    agent_instance.memory.chat_memory.add_ai_message(msg.content)
                    logger.info(f"[Memory Load] #{i+1} ASSISTANT: {msg.content[:100]}")
                else:
                    logger.info(f"[Memory Skip] #{i+1} ROLE={msg.role}: {msg.content[:100]}")
        else:
            # Tool-enabled agent - memory is handled internally by LangChain
            logger.info("Using tool-enabled agent - memory handled internally")
        
        logger.info(f"Finished loading memory. Total user/assistant messages: {sum(1 for m in previous_messages if m.role in ['user','assistant'])}")
        
        # In test mode, bypass external LLM calls with a stubbed response
        import os
        if os.getenv("TEST_MODE") == "true":
            cleaned_response_content = f"[stub] {user_message.content}"
            tokens_used = len(cleaned_response_content.split())
            agent_message = Message(
                conversation_id=conversation.id,
                sender="agent",
                content=cleaned_response_content,
                content_type="text",
                role="assistant",
                model_used=model,
                provider_used=provider,
                tokens_used=int(tokens_used),
                confidence=agent.confidence,
                message_metadata={
                    "agent_id": agent.id,
                    "agent_name": agent.name,
                    "agent_persona": agent.persona,
                    "agent_display_name": agent.name,
                    "langchain_memory": False,
                    "memory_summary": "Test mode stub",
                    "cost": 0.0,
                    "input_tokens": 0,
                    "output_tokens": int(tokens_used),
                },
            )
            db.add(agent_message)
            db.commit()
            db.refresh(agent_message)
            return agent_message
        
        # Get response with memory
        logger.info(f"Processing message with LangGraph: {user_message.content[:100]}...")
        response_content = agent_instance.invoke(user_message.content)
        
        # Process through unified message processor
        from modules.message_processor import process_agent_response
        
        # Get intermediate steps if available
        intermediate_steps = []
        if hasattr(agent_instance, 'agent_executor') and hasattr(agent_instance.agent_executor, 'last_intermediate_steps'):
            intermediate_steps = agent_instance.agent_executor.last_intermediate_steps
        
        processed_message = process_agent_response(
            raw_response=response_content,
            intermediate_steps=intermediate_steps,
            agent_config={
                'agent_id': agent.id,
                'name': agent.name,
                'provider': agent.provider,
                'model': agent.model
            }
        )
        
        # Use processed content
        cleaned_response_content = processed_message['content']
        
        # Calculate tokens and cost
        try:
            from modules.cost_tracker import cost_tracker
        except ImportError:
            logger.warning("Cost tracker not available")
            cost_tracker = None
        
        # Count tokens for the response
        try:
            # Use appropriate tokenizer based on model
            if "gpt" in model.lower():
                try:
                    tokenizer = tiktoken.encoding_for_model(model)
                    tokens_used = len(tokenizer.encode(cleaned_response_content))
                except Exception:
                    # Fallback for unknown GPT models
                    tokenizer = tiktoken.get_encoding("cl100k_base")
                    tokens_used = len(tokenizer.encode(cleaned_response_content))
            elif "claude" in model.lower():
                tokenizer = tiktoken.get_encoding("cl100k_base")  # Claude uses cl100k
                tokens_used = len(tokenizer.encode(cleaned_response_content))
            elif "gemini" in model.lower():
                # Gemini token counting (approximate)
                tokens_used = len(cleaned_response_content.split()) * 1.3  # Rough estimate
            else:
                # Default tokenizer
                tokenizer = tiktoken.get_encoding("cl100k_base")
                tokens_used = len(tokenizer.encode(cleaned_response_content))
        except Exception as e:
            logger.warning(f"Failed to count tokens for {model}: {e}")
            tokens_used = len(cleaned_response_content.split()) * 1.3  # Fallback estimate
        
        # Calculate cost using dynamic pricing
        if cost_tracker:
            cost = cost_tracker.calculate_message_cost_from_tokens(int(tokens_used), model)
        else:
            cost = 0.0
        
        # Create agent message with token and cost tracking
        agent_message = Message(
            conversation_id=conversation.id,
            sender="agent",
            content=cleaned_response_content,
            content_type="text",
            role="assistant",
            model_used=model,
            provider_used=provider,
            tokens_used=int(tokens_used),
            confidence=agent.confidence,
            message_metadata={
                "agent_id": agent.id,
                "agent_name": agent.name,
                "agent_persona": agent.persona,
                "agent_display_name": agent.name,
                "langchain_memory": True,
                "memory_summary": (agent_instance.memory.get_memory_summary() if hasattr(agent_instance, 'memory') and hasattr(agent_instance.memory, 'get_memory_summary') else "Memory not available"),
                "cost": cost,
                "input_tokens": int(tokens_used * 0.7),  # Estimate
                "output_tokens": int(tokens_used * 0.3)   # Estimate
            }
        )
        
        db.add(agent_message)
        db.commit()
        db.refresh(agent_message)
        
        # Clean up the agent database session
        try:
            agent_db_session.close()
            logger.info("Closed agent database session")
        except Exception as e:
            logger.warning(f"Error closing agent database session: {e}")
        
        logger.info(f"Generated LangChain response for conversation {conversation.id}")
        return agent_message
        
    except Exception as e:
        # Clean up the agent database session in case of error
        try:
            if 'agent_db_session' in locals():
                agent_db_session.close()
                logger.info("Closed agent database session due to error")
        except Exception as cleanup_error:
            logger.warning(f"Error closing agent database session during cleanup: {cleanup_error}")
        
        # Use enhanced error handler to distinguish system vs agent errors
        if "agent" in str(e).lower() or "model" in str(e).lower() or "llm" in str(e).lower():
            error_response = error_handler.handle_agent_error(e, agent.provider, agent.model)
        else:
            error_response = error_handler.handle_system_error(e)
        
        # Return appropriate error response
        raise HTTPException(
            status_code=error_response.status_code,
            detail=error_handler.format_error_for_api(error_response)
        )

@router.post("/{conversation_id}/messages/stream")
@performance_logger("add_message_stream")
async def add_message_stream(
    conversation_id: int,
    message: MessageCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Add a message to a conversation and stream the agent response with memory."""
    try:
        # Check ecosystem membership
        require_ecosystem_membership(user, ecosystem_id)
        
        # Get conversation
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id,
            Conversation.ecosystem_id == ecosystem_id
        ).first()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        
        # Get agent
        agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        
        logger.info(f"Agent from database: id={agent.id}, name={agent.name}, tools={agent.tools}")
        
        # Create user message
        user_message = Message(
            conversation_id=conversation_id,
            sender="user",
            content=message.content,
            content_type=message.content_type,
            role="user",
            message_metadata=message.metadata
        )
        db.add(user_message)
        db.commit()
        db.refresh(user_message)
        
        # Get configuration
        config_manager = CascadingConfigManager()
        local_dev = config_manager.get_all_settings_for_ecosystem(ecosystem_id).get("local_dev", {})
        use_local_defaults = local_dev.get("enabled", False)
        
        logger.info(f"Local dev config: {local_dev}")
        logger.info(f"use_local_defaults: {use_local_defaults}")
        
        # Refactored logic: always use agent's provider/model if present
        if agent.provider and agent.provider != "none":
            provider = agent.provider
            model = agent.model
            endpoint = None
            if use_local_defaults and provider == local_dev.get("provider"):
                endpoint = local_dev.get("endpoint")
            logger.info(f"[REFAC] Using agent's provider/model: provider={provider}, model={model}, endpoint={endpoint}")
        else:
            if use_local_defaults:
                provider = local_dev.get("provider")
                model = local_dev.get("model")
                endpoint = local_dev.get("endpoint")
                if not provider or not model:
                    raise ValueError("Local dev mode requires both provider and model to be configured")
                logger.info(f"[REFAC] Using local_dev defaults: provider={provider}, model={model}, endpoint={endpoint}")
            else:
                # Get default model from ecosystem settings
                default_models = config_manager.get_all_settings_for_ecosystem(ecosystem_id).get("default_models", {})
                provider = config_manager.get_all_settings_for_ecosystem(ecosystem_id).get("llm_provider")
                model = default_models.get("text_generation")
                endpoint = None
                if not provider or not model:
                    raise ValueError("Ecosystem settings require both llm_provider and default_models.text_generation to be configured")
                logger.info(f"[REFAC] Using ecosystem defaults: provider={provider}, model={model}, endpoint={endpoint}")
        
        # Create LangChain agent with tools for streaming
        agent_config = {
            "provider": provider,
            "model": model,
            "instructions": agent.instructions or agent.persona,
            "temperature": agent.confidence or 0.7,
            "ecosystem_id": conversation.ecosystem_id,  # Add ecosystem_id for API key lookup
            "agent_id": agent.id,  # Add agent_id for model resolution
            "is_platform_agent": agent.is_platform_agent,  # Add system agent flag for API key selection
            "response_format": agent.response_format or "auto",  # Add response format configuration
            "conversation_id": conversation.id,  # Pass conversation for prompt assembly (debates)
            "use_hardcoded_prompt": conversation.conversation_metadata.get("use_hardcoded_prompt", False)  # Add hardcoded prompt flag
        }
        
        # Get ecosystem tool configurations
        ecosystem_tools = db.query(EcosystemToolConfig).filter(
            EcosystemToolConfig.ecosystem_id == ecosystem_id,
            EcosystemToolConfig.is_enabled == True
        ).all()
        
        # Get agent tool configurations
        agent_tools = db.query(AgentToolConfig).filter(
            AgentToolConfig.agent_id == agent.id,
            AgentToolConfig.is_enabled == True
        ).all()
        
        # Combine ecosystem and agent tool configurations
        enabled_tools = []
        for ecosystem_tool in ecosystem_tools:
            # Check if agent has this tool enabled
            agent_tool = next((at for at in agent_tools if at.tool_name == ecosystem_tool.tool_name), None)
            if agent_tool:
                # Keep the full tool name as expected by get_tools_by_names
                enabled_tools.append(ecosystem_tool.tool_name)
        
        # Fallback: If no tool configs found, use agent's tools directly
        if not enabled_tools and agent.tools:
            enabled_tools = agent.tools
            logger.info(f"Fallback: Using agent's direct tools: {enabled_tools}")
        
        agent_config["tools"] = enabled_tools
        logger.info(f"Agent {agent.name} has {len(enabled_tools)} tools enabled: {enabled_tools}")
        logger.info(f"Production mode: Using agent's configured tools: {agent_config['tools']}")
        
        if endpoint:
            agent_config["endpoint"] = endpoint

        logger.info(f"Creating LangGraph agent for streaming with tools: {agent_config['tools']}")
        logger.info(f"Agent config: {agent_config}")
        
        # Use new agent factory
        from modules.agents.factory import UnifiedAgentFactory
        agent_instance = UnifiedAgentFactory.create_agent(agent_config, db_session=db)
        
        # Debug logging to see what type of agent was created
        logger.info(f"Agent instance type: {type(agent_instance)}")
        logger.info(f"Agent has agent_executor: {hasattr(agent_instance, 'agent_executor')}")
        if hasattr(agent_instance, 'agent_executor'):
            logger.info(f"Agent executor is None: {agent_instance.agent_executor is None}")
        logger.info(f"Agent has conversation_manager: {hasattr(agent_instance, 'conversation_manager')}")
        
        # Log agent identity and configuration
        logger.info(f"Agent identity: name='{agent.name}', instructions='{agent.instructions[:200]}{'...' if len(agent.instructions) > 200 else ''}'")
        logger.info(f"Agent configuration: provider={agent_config.get('provider')}, model={agent_config.get('model')}, temperature={agent_config.get('temperature')}")
        
        # Log system prompt if available
        if hasattr(agent_instance, 'agent_executor') and agent_instance.agent_executor:
            if hasattr(agent_instance.agent_executor, 'agent'):
                if hasattr(agent_instance.agent_executor.agent, 'prompt'):
                    prompt_text = str(agent_instance.agent_executor.agent.prompt)
                    logger.info(f"Agent system prompt preview: '{prompt_text[:300]}{'...' if len(prompt_text) > 300 else ''}'")
        
        # Initialize enhanced conversation logging
        enhanced_logger = get_conversation_logger()
        session_id = enhanced_logger.start_session(
            conversation_id=conversation_id,
            agent_id=agent.id,
            user_id=user.id,
            ecosystem_id=ecosystem_id,
            provider=provider,
            model=model
        )
        
        # Set up comprehensive logging context
        logger.set_request_id(str(uuid.uuid4()))
        logger.set_user_context(str(user.id), str(ecosystem_id))
        logger.set_agent_context(str(agent.id), str(conversation_id), session_id)
        logger.set_llm_context(provider, model)
        
        # Log agent creation with comprehensive context
        logger.log_agent_event(
            "agent_created",
            f"Agent {agent.name} created for conversation",
            {
                "agent_id": agent.id,
                "agent_name": agent.name,
                "provider": provider,
                "model": model,
                "tools": enabled_tools,
                "instructions_preview": agent.instructions[:200] + "..." if agent.instructions and len(agent.instructions) > 200 else agent.instructions,
                "full_instructions": agent.instructions,
                "temperature": agent.confidence or 0.7,
                "persona": agent.persona,
                "endpoint": endpoint,
                "agent_config": agent_config
            }
        )
        
        # Add user message to enhanced logging
        enhanced_logger.add_message(session_id, "user", message.content)
        
        # Load previous conversation messages into memory
        previous_messages = db.query(Message).filter(
            Message.conversation_id == conversation.id
        ).order_by(Message.created_at.asc()).all()
        
        logger.log_conversation_event(
            "memory_loading_started",
            f"Found {len(previous_messages)} previous messages in conversation",
            {
                "conversation_id": conversation_id,
                "message_count": len(previous_messages),
                "conversation_title": conversation.title,
                "conversation_status": conversation.status,
                "all_messages": [
                    {
                        "id": msg.id,
                        "role": msg.role,
                        "content": msg.content,
                        "created_at": msg.created_at.isoformat(),
                        "sender": msg.sender
                    } for msg in previous_messages
                ]
            }
        )
        
        # Log conversation context for debugging
        logger.log_conversation_event(
            "conversation_context",
            "Conversation context established",
            {
                "conversation_id": conversation_id,
                "agent_id": agent.id,
                "agent_name": agent.name,
                "provider": provider,
                "model": model,
                "ecosystem_id": ecosystem_id,
                "user_id": user.id,
                "conversation_title": conversation.title,
                "conversation_status": conversation.status,
                "user_message_content": message.content,
                "user_message_metadata": message.metadata
            }
        )
        
        # Log previous messages for debugging (concatenated)
        if previous_messages:
            message_summaries = []
            for i, msg in enumerate(previous_messages):
                message_summaries.append({
                    "index": i + 1,
                    "role": msg.role,
                    "content_preview": msg.content[:100] + "..." if len(msg.content) > 100 else msg.content,
                    "content_length": len(msg.content),
                    "full_content": msg.content,
                    "created_at": msg.created_at.isoformat(),
                    "sender": msg.sender
                })
            
            logger.log_conversation_event(
                "previous_messages_loaded",
                f"Loaded {len(previous_messages)} previous messages",
                {
                    "message_count": len(previous_messages),
                    "message_summaries": message_summaries,
                    "total_content_length": sum(len(msg.content) for msg in previous_messages)
                }
            )
        
        # Handle conversation history loading for LangGraph agents
        # Note: Memory is now managed through LangGraph state, not external memory objects
        if hasattr(agent_instance, 'memory'):
            # Clear existing memory to prevent accumulation
            agent_instance.memory.clear()
            
            # Log that we're loading conversation history
            logger.info(f"Loading {len(previous_messages)} previous messages into conversation context")
            
            # For LangGraph agents, the conversation history will be loaded when the agent is invoked
            # The state management handles this internally
            for i, msg in enumerate(previous_messages):
                if msg.role in ["user", "assistant"]:
                    logger.info(f"[History Load] #{i+1} {msg.role.upper()}: {msg.content[:100]}")
                else:
                    logger.info(f"[History Skip] #{i+1} ROLE={msg.role}: {msg.content[:100]}")
        else:
            # No memory attribute - this is expected for modern LangGraph agents
            logger.info("Using modern LangGraph agent - conversation history handled through state management")
        
        logger.info(f"Finished loading conversation history. Total user/assistant messages: {sum(1 for m in previous_messages if m.role in ['user','assistant'])}")
        
        # Tool-enabled agent - memory is handled internally by LangChain
        logger.log_conversation_event(
            "agent_ready",
            "Using tool-enabled agent - memory handled internally",
            {
                "agent_type": type(agent_instance).__name__,
                "has_agent_executor": hasattr(agent_instance, 'agent_executor'),
                "has_memory": hasattr(agent_instance, 'memory'),
                "tool_count": len(enabled_tools)
            }
        )
        
        def generate_stream():
            # Initialize variables at the top level
            full_response = ""
            chunk_count = 0
            session_id = None
            
            try:
                # Create unified streaming session
                session_id = unified_streaming_manager.create_streaming_session(
                    provider=provider,
                    model=model,
                    agent_id=agent.id,
                    ecosystem_id=ecosystem_id,
                    tool_configs=[tool.__dict__ for tool in ecosystem_tools]
                )
                
                logger.info(f"Created unified streaming session: {session_id}")
                
                # Check if we have a modern LangGraph agent or legacy agent_executor
                has_langgraph_agent = hasattr(agent_instance, 'invoke') and hasattr(agent_instance, 'stream')
                has_legacy_executor = hasattr(agent_instance, 'agent_executor') and agent_instance.agent_executor is not None
                
                if not has_langgraph_agent and not has_legacy_executor:
                    raise Exception("No compatible agent interface available")
                
                # Use agent's stream method if available, otherwise fallback to invoke
                logger.info("Using LangGraph Agent for streaming with tools and memory")
                
                # Try to use streaming first
                if hasattr(agent_instance, 'stream'):
                    logger.log_conversation_event(
                        "streaming_started",
                        "Using agent stream method",
                        {
                            "agent_type": type(agent_instance).__name__,
                            "has_stream": hasattr(agent_instance, 'stream')
                        }
                    )
                    
                    # Log the user's input for debugging
                    logger.log_conversation_event(
                        "user_input",
                        "User input received",
                        {
                            "user_input": message.content,
                            "input_length": len(message.content)
                        }
                    )
                    
                    # Build conversation context manually
                    # Fix: Avoid duplicate user messages by excluding the last user message from previous_messages
                    # since it's the same as the current message we're processing
                    conversation_context = ""
                    if previous_messages:
                        # Filter out the last user message to avoid duplication
                        filtered_previous_messages = []
                        for i, msg in enumerate(previous_messages):
                            # Skip the last message if it's a user message with the same content as current message
                            if i == len(previous_messages) - 1 and msg.role == "user" and msg.content == message.content:
                                logger.info(f"🔧 DUPLICATE PREVENTION: Skipping duplicate user message: '{msg.content}'")
                                continue
                            filtered_previous_messages.append(msg)
                        
                        if filtered_previous_messages:
                            conversation_context = "Previous conversation:\n"
                            for msg in filtered_previous_messages:
                                role = "User" if msg.role == "user" else "Assistant"
                                conversation_context += f"{role}: {msg.content}\n"
                            conversation_context += f"\nCurrent question: {message.content}"
                        else:
                            # No previous messages after filtering, just use current message
                            conversation_context = message.content
                        
                        logger.log_conversation_event(
                            "conversation_context_built",
                            "Conversation context built for agent",
                            {
                                "context_length": len(conversation_context),
                                "previous_message_count": len(previous_messages),
                                "filtered_message_count": len(filtered_previous_messages),
                                "context_preview": conversation_context[:200] + "..." if len(conversation_context) > 200 else conversation_context
                            }
                        )
                    else:
                        conversation_context = message.content
                    
                    # Debug tool availability before streaming
                    logger.info("=== PRE-STREAM TOOL DEBUG ===")
                    logger.info(f"Agent type: {type(agent_instance).__name__}")
                    logger.info(f"Agent has tools attribute: {hasattr(agent_instance, 'tools')}")
                    if hasattr(agent_instance, 'tools'):
                        logger.info(f"Agent tools count: {len(agent_instance.tools) if agent_instance.tools else 0}")
                        if agent_instance.tools:
                            for i, tool in enumerate(agent_instance.tools):
                                logger.info(f"  Tool {i+1}: {getattr(tool, 'name', 'Unknown')}")
                                logger.info(f"    Type: {type(tool).__name__}")
                                logger.info(f"    Has __name__: {hasattr(tool, '__name__')}")
                                logger.info(f"    Has run: {hasattr(tool, 'run')}")
                                logger.info(f"    Has description: {hasattr(tool, 'description')}")
                                if hasattr(tool, 'description'):
                                    logger.info(f"    Description: {tool.description[:100]}...")
                        else:
                            logger.warning(" Agent tools list is empty!")
                    else:
                        logger.warning(" Agent has no tools attribute!")
                    
                    # Debug agent capabilities
                    logger.info("=== AGENT CAPABILITIES DEBUG ===")
                    logger.info(f"Agent has invoke: {hasattr(agent_instance, 'invoke')}")
                    logger.info(f"Agent has stream: {hasattr(agent_instance, 'stream')}")
                    logger.info(f"Agent has tools: {hasattr(agent_instance, 'tools')}")
                    logger.info(f"Agent has graph: {hasattr(agent_instance, 'graph')}")
                    if hasattr(agent_instance, 'graph'):
                        logger.info(f"Graph type: {type(agent_instance.graph).__name__}")
                        if hasattr(agent_instance.graph, 'nodes'):
                            logger.info(f"Graph nodes: {list(agent_instance.graph.nodes.keys())}")
                    
                    # Debug agent executor
                    logger.info("=== AGENT EXECUTOR DEBUG ===")
                    if hasattr(agent_instance, 'agent_executor'):
                        logger.info(f"Agent executor type: {type(agent_instance.agent_executor).__name__}")
                        logger.info(f"Agent executor has tools: {hasattr(agent_instance.agent_executor, 'tools')}")
                        if hasattr(agent_instance.agent_executor, 'tools'):
                            logger.info(f"Executor tools count: {len(agent_instance.agent_executor.tools) if agent_instance.agent_executor.tools else 0}")
                    else:
                        logger.warning(" Agent has no agent_executor attribute!")
                    
                    # Debug compiled graph if available
                    logger.info("=== COMPILED GRAPH DEBUG ===")
                    if hasattr(agent_instance, 'compiled_graph'):
                        logger.info(f"Compiled graph type: {type(agent_instance.compiled_graph).__name__}")
                        if hasattr(agent_instance.compiled_graph, 'nodes'):
                            logger.info(f"Graph nodes: {list(agent_instance.compiled_graph.nodes.keys())}")
                    else:
                        logger.warning(" Agent has no compiled_graph attribute!")
                    
                    # Process LangGraph streaming response
                    logger.info("Starting LangGraph agent streaming...")
                    
                    # For LangGraph agents, we need to initialize the state with conversation history
                    # before streaming
                    if hasattr(agent_instance, 'invoke') and hasattr(agent_instance, 'stream'):
                        # Initialize agent state with conversation history
                        # UnifiedAgent handles state internally - no need for external state manager
                        
                        # Create initial state with user input
                        initial_state = {
                            "messages": [{"role": "user", "content": message.content}],
                            "ecosystem_id": agent_instance.ecosystem_id,
                            "iteration_count": 0,
                            "max_iterations": agent_instance.agent_config.get("max_iterations", 3),
                            "user_id": user.id,
                            "conversation_id": conversation_id
                        }
                        
                        # Enhance the system prompt with specific tool information if available
                        if hasattr(agent_instance, '_tool_info') and agent_instance._tool_info:
                            tool_info = agent_instance._tool_info
                            logger.info(f"Enhancing system prompt with tool information: {tool_info['count']} tools available")
                            
                            # Add tool-specific information to the system prompt
                            if hasattr(agent_instance, 'tools') and agent_instance.tools:
                                tool_details = []
                                for i, tool in enumerate(agent_instance.tools):
                                    tool_name = getattr(tool, 'name', f'Tool_{i}')
                                    tool_desc = getattr(tool, 'description', 'No description')
                                    tool_details.append(f"- {tool_name}: {tool_desc}")
                                
                                if tool_details:
                                    tool_system_msg = f"""
Available Tools:
{chr(10).join(tool_details)}

Use these tools when appropriate to provide accurate, up-to-date information. Do not say you cannot provide information - use your tools to find it.
"""
                                    # Add the tool-specific system message
                                    from langchain_core.messages import SystemMessage
                                    tool_system = SystemMessage(content=tool_system_msg)
                                    initial_state["messages"].append({"role": "system", "content": tool_system.content})
                                    logger.info(f"Added tool-specific system message with {len(tool_details)} tools")
                        
                        # Load conversation history into the state
                        if previous_messages:
                            # Convert database messages to the format expected by UnifiedAgent
                            db_messages = []
                            for msg in previous_messages:
                                if msg.role in ["user", "assistant"]:
                                    db_messages.append({
                                        "role": msg.role,
                                        "content": msg.content
                                    })
                            
                            if db_messages:
                                # Add previous messages to initial state
                                initial_state["messages"].extend(db_messages)
                                logger.info(f"Loaded {len(db_messages)} previous messages into UnifiedAgent state")
                        
                        # Debug: Log the first few chunks to understand the format
                        chunk_count = 0
                        full_response = ""
                        
                        for chunk in agent_instance.stream(initial_state):
                            chunk_count += 1
                            
                            # Debug logging for first few chunks
                            if chunk_count <= 3:
                                logger.info(f"=== CHUNK {chunk_count} DEBUG ===")
                                logger.info(f"Chunk type: {type(chunk)}")
                                if isinstance(chunk, dict):
                                    logger.info(f"Chunk keys: {list(chunk.keys())}")
                                    if 'output' in chunk:
                                        logger.info(f"Chunk output: {chunk['output']}")
                                    if 'messages' in chunk:
                                        logger.info(f"Chunk messages count: {len(chunk['messages'])}")
                                elif hasattr(chunk, 'content'):
                                    logger.info(f"Chunk content: {chunk.content}")
                                else:
                                    logger.info(f"Chunk value: {chunk}")
                            
                            # Transform LangGraph chunks to frontend-expected format
                            if isinstance(chunk, dict):
                                # Handle tool call events first
                                if 'tools' in chunk and isinstance(chunk['tools'], dict):
                                    # This is a tool execution chunk - emit tool_usage_details event
                                    tool_chunk = chunk['tools']
                                    logger.info(f"Processing tool chunk: {tool_chunk}")
                                    
                                    # Extract tool call information
                                    if 'messages' in tool_chunk:
                                        # Find the AIMessage with tool calls and the corresponding ToolMessage
                                        tool_calls = []
                                        tool_results = {}
                                        
                                        for msg in tool_chunk['messages']:
                                            if hasattr(msg, '__class__'):
                                                if 'AIMessage' in str(msg.__class__) and hasattr(msg, 'tool_calls'):
                                                    # Extract tool calls from AIMessage
                                                    for tool_call in msg.tool_calls:
                                                        tool_calls.append({
                                                            'name': tool_call.get('name', 'unknown_tool'),
                                                            'id': tool_call.get('id', 'unknown_id'),
                                                            'args': tool_call.get('args', {})
                                                        })
                                                elif 'ToolMessage' in str(msg.__class__):
                                                    # Extract tool results from ToolMessage
                                                    tool_call_id = getattr(msg, 'tool_call_id', 'unknown_id')
                                                    tool_results[tool_call_id] = getattr(msg, 'content', '')
                                        
                                        # Process each tool call
                                        for tool_call in tool_calls:
                                            tool_name = tool_call['name']
                                            tool_call_id = tool_call['id']
                                            tool_content = tool_results.get(tool_call_id, '')
                                            
                                            # Validate tool call before tracking
                                            validator = get_tool_validator()
                                            validation_result = validator.validate_tool_call(
                                                tool_id=tool_name,
                                                tool_input=tool_call['args'],
                                                context={"agent_id": agent.id, "ecosystem_id": ecosystem_id}
                                            )
                                            
                                            # Track validation outcome
                                            validator.track_validation_outcome(
                                                tool_id=tool_name,
                                                validation_result=validation_result,
                                                context={"agent_id": agent.id, "ecosystem_id": ecosystem_id}
                                            )
                                            
                                            # Log validation issues
                                            if validation_result.warnings:
                                                for warning in validation_result.warnings:
                                                    logger.warning(f"Tool validation warning for {tool_name}: {warning.message}")
                                            
                                            if validation_result.errors:
                                                for error in validation_result.errors:
                                                    logger.error(f"Tool validation error for {tool_name}: {error.message}")
                                            
                                            # Track tool call in analytics
                                            try:
                                                analytics_service = get_tool_analytics_service(db)
                                                analytics_service.track_tool_call(
                                                    tool_id=tool_name,
                                                    agent_id=agent.id,
                                                    ecosystem_id=ecosystem_id,
                                                    success=True,  # ToolMessage indicates success
                                                    response_time_ms=0,  # We don't have timing info here
                                                    tool_output={"content": tool_content}
                                                )
                                            except Exception as e:
                                                logger.warning(f"Failed to track tool call analytics: {e}")
                                            
                                            tool_usage_event = {
                                                "type": "tool_usage_details",
                                                "tool_name": tool_name,
                                                "tool_input": tool_call['args'],
                                                "tool_output": tool_content,
                                                "status": "completed",
                                                "result": tool_content,
                                                "meta": {
                                                    "tool_name": tool_name,
                                                    "tool_output": tool_content,
                                                    "timestamp": time.time()
                                                }
                                            }
                                            
                                            # Update streaming state with tool usage information
                                            if session_id:
                                                streaming_state = unified_streaming_manager.active_sessions.get(session_id)
                                                if streaming_state:
                                                    from modules.streaming.unified_state import ToolUsage
                                                    tool_usage = ToolUsage(
                                                        tool_name=tool_name,
                                                        tool_input=str(tool_call['args']),
                                                        tool_output=tool_content,
                                                        status="completed",
                                                        meta=tool_usage_event["meta"]
                                                    )
                                                    streaming_state.tool_usage.append(tool_usage)
                                                    streaming_state.tool_calls.append({
                                                        'name': tool_name,
                                                        'args': tool_call['args'],
                                                        'result': tool_content,
                                                        'status': 'completed'
                                                    })
                                                    logger.info(f"Updated streaming state with tool usage: {tool_name}")
                                            
                                            yield f"data: {json.dumps(tool_usage_event)}\n\n"
                                            logger.info(f"Emitted tool usage event for {tool_name}")
                                    
                                    # Also emit the raw tool chunk for debugging
                                    serializable_chunk = _make_chunk_serializable(chunk)
                                    yield f"data: {json.dumps(serializable_chunk)}\n\n"
                                    continue
                                
                                # Handle nested LangGraph response structure
                                output_content = None
                                
                                # Check for direct output field (LangGraph state format)
                                if 'output' in chunk:
                                    output_content = chunk['output']
                                    logger.info(f"Found direct output: {output_content}")
                                # Check for nested agent output field
                                elif 'agent' in chunk and isinstance(chunk['agent'], dict) and 'output' in chunk['agent']:
                                    output_content = chunk['agent']['output']
                                    logger.info(f"Found nested agent output: {output_content}")
                                # Check for other possible output locations
                                elif 'result' in chunk:
                                    output_content = chunk['result']
                                    logger.info(f"Found result field: {output_content}")
                                # Check for LangGraph state format (complete state object)
                                elif 'messages' in chunk and isinstance(chunk['messages'], list):
                                    # This is a complete LangGraph state - extract the last AI message
                                    messages = chunk['messages']
                                    for msg in reversed(messages):
                                        if hasattr(msg, 'content') and hasattr(msg, '__class__'):
                                            if 'AIMessage' in str(msg.__class__):
                                                output_content = msg.content
                                                logger.info(f"Found AI message content from LangGraph state: {output_content}")
                                                break
                                    # If no AI message found, check for output in state
                                    if not output_content and 'output' in chunk:
                                        output_content = chunk['output']
                                        logger.info(f"Found output in LangGraph state: {output_content}")
                                # Check for agent state format (agent node output)
                                elif 'agent' in chunk and isinstance(chunk['agent'], dict) and 'messages' in chunk['agent']:
                                    # This is an agent node output - extract the last AI message
                                    messages = chunk['agent']['messages']
                                    for msg in reversed(messages):
                                        if hasattr(msg, 'content') and hasattr(msg, '__class__'):
                                            if 'AIMessage' in str(msg.__class__):
                                                output_content = msg.content
                                                logger.info(f"Found AI message content from agent state: {output_content}")
                                                break
                                    # If no AI message found, check for output in agent state
                                    if not output_content and 'output' in chunk['agent']:
                                        output_content = chunk['agent']['output']
                                        logger.info(f"Found output in agent state: {output_content}")
                                
                                if output_content:
                                    # Update streaming state with content
                                    if session_id:
                                        streaming_state = unified_streaming_manager.active_sessions.get(session_id)
                                        if streaming_state:
                                            streaming_state.content += output_content
                                            logger.debug(f"Updated streaming state content: {len(streaming_state.content)} chars")
                                    
                                    # Stream the output content as individual characters for frontend compatibility
                                    for char in output_content:
                                        frontend_chunk = {
                                            "type": "content",
                                            "content": char,
                                            "timestamp": time.time()
                                        }
                                        yield f"data: {json.dumps(frontend_chunk)}\n\n"
                                    
                                    full_response = output_content
                                    logger.info(f"Transformed LangGraph output to {len(output_content)} character chunks")
                                else:
                                    logger.warning(f"LangGraph chunk missing output field. Available keys: {list(chunk.keys())}")
                                    if 'agent' in chunk and isinstance(chunk['agent'], dict):
                                        logger.warning(f"Agent subkeys: {list(chunk['agent'].keys())}")
                                    if 'messages' in chunk and isinstance(chunk['messages'], list):
                                        logger.info(f"Messages in chunk: {[type(msg).__name__ for msg in chunk['messages']]}")
                                    # Stream chunk directly if no output found
                                    # Convert LangChain messages to serializable format
                                    serializable_chunk = _make_chunk_serializable(chunk)
                                    yield f"data: {json.dumps(serializable_chunk)}\n\n"
                            elif isinstance(chunk, str):
                                # Handle string chunks (usually error messages)
                                logger.info(f"Processing string chunk: {chunk}")
                                # Stream the string content as individual characters
                                for char in chunk:
                                    frontend_chunk = {
                                        "type": "content",
                                        "content": char,
                                        "timestamp": time.time()
                                    }
                                    yield f"data: {json.dumps(frontend_chunk)}\n\n"
                                
                                full_response = chunk
                                logger.info(f"Transformed string chunk to {len(chunk)} character chunks")
                            else:
                                # Stream chunk directly if it's not a dict or string
                                logger.info(f"Processing unknown chunk type: {type(chunk)}")
                                yield f"data: {json.dumps(chunk)}\n\n"
                    
                    # Log the complete response
                    logger.log_conversation_event(
                        "streaming_completed",
                        f"Complete agent response ({len(full_response)} chars)",
                        {
                            "response_length": len(full_response),
                            "chunk_count": chunk_count,
                            "response_preview": full_response[:200] + "..." if len(full_response) > 200 else full_response
                        }
                    )
                    
                    # Log state information after response (LangGraph state management)
                    # Note: Memory is now managed through LangGraph state, not external memory objects
                    if hasattr(agent_instance, 'memory') and agent_instance.memory:
                        logger.log_conversation_event(
                            "state_after_response",
                            "Agent state updated after response",
                            {
                                "agent_type": type(agent_instance).__name__,
                                "has_memory": hasattr(agent_instance, 'memory'),
                                "memory_type": type(agent_instance.memory).__name__
                            }
                        )
                    else:
                        logger.log_conversation_event(
                            "state_after_response",
                            "Agent state updated after response (LangGraph state management)",
                            {
                                "agent_type": type(agent_instance).__name__,
                                "state_management": "LangGraph internal state"
                            }
                        )
                    
                    # Log the complete response
                    if full_response:
                        enhanced_logger.log_model_response(session_id, full_response, is_streaming=False)
                    else:
                        # Ensure full_response is defined even if empty
                        enhanced_logger.log_model_response(session_id, "", is_streaming=False)
                
                # End session successfully
                enhanced_logger.end_session(session_id, success=True)
                
                # CRITICAL FIX: Save streaming response to database
                if session_id and full_response:
                    try:
                        # Set up database session factory for streaming manager
                        if hasattr(unified_streaming_manager, 'set_db_session_factory'):
                            unified_streaming_manager.set_db_session_factory(lambda: SessionLocal())
                        else:
                            logger.warning("Streaming manager does not have set_db_session_factory method")
                        
                        # Set database context for the streaming session
                        if hasattr(unified_streaming_manager, 'set_session_database_context'):
                            unified_streaming_manager.set_session_database_context(
                                session_id=session_id,
                                conversation_id=conversation_id,
                                user_id=user.id,
                                source_agent_id=agent.id,
                                conversation_type="user-agent"
                            )
                        else:
                            logger.warning("Streaming manager does not have set_session_database_context method")
                        
                        # Finalize session and save to database
                        if hasattr(unified_streaming_manager, 'finalize_session'):
                            final_result = unified_streaming_manager.finalize_session(session_id)
                        else:
                            logger.warning("Streaming manager does not have finalize_session method")
                            final_result = None
                        
                        if final_result and final_result.get("success"):
                            logger.info(f"Successfully saved streaming response to database: message_id={final_result.get('message_id')}")
                            # Yield completion event with database message ID
                            completion_event = {
                                "type": "streaming_complete",
                                "message_id": final_result.get("message_id"),
                                "success": True
                            }
                            yield f"data: {json.dumps(completion_event)}\n\n"
                        else:
                            logger.warning(f"Failed to save streaming response to database: {final_result}")
                            # Still yield completion event but with error info
                            completion_event = {
                                "type": "streaming_complete",
                                "success": False,
                                "error": final_result.get("error", "Unknown error") if final_result else "No result"
                            }
                            yield f"data: {json.dumps(completion_event)}\n\n"
                            
                    except Exception as db_error:
                        logger.error(f"Error saving streaming response to database: {db_error}")
                        # Yield completion event with error info
                        completion_event = {
                            "type": "streaming_complete",
                            "success": False,
                            "error": str(db_error)
                        }
                        yield f"data: {json.dumps(completion_event)}\n\n"
                
                # Generate auto-TTS if enabled and response is complete
                if full_response and full_response.strip():
                    try:
                        from modules.services.voice_service import get_voice_service
                        voice_service = get_voice_service(ecosystem_id)
                        
                        # Generate TTS asynchronously (don't block the response)
                        try:
                            import asyncio
                            loop = asyncio.get_event_loop()
                            if loop.is_running():
                                # Schedule the coroutine to run in the background
                                asyncio.ensure_future(voice_service.generate_auto_tts(
                                    text=full_response,
                                    message_id=user_message.id,
                                    conversation_id=conversation.id
                                ))
                            else:
                                # Run in a new thread if no event loop is running
                                import threading
                                def run_tts():
                                    try:
                                        loop = asyncio.new_event_loop()
                                        asyncio.set_event_loop(loop)
                                        loop.run_until_complete(voice_service.generate_auto_tts(
                                            text=full_response,
                                            message_id=user_message.id,
                                            conversation_id=conversation.id
                                        ))
                                        loop.close()
                                    except Exception as e:
                                        logger.warning(f"Auto-TTS generation failed in thread: {e}")
                                
                                thread = threading.Thread(target=run_tts)
                                thread.daemon = True
                                thread.start()
                            
                            logger.info(f"Auto-TTS generation initiated for message {user_message.id}")
                        except Exception as tts_error:
                            logger.warning(f"Auto-TTS generation failed: {tts_error}")
                    except Exception as tts_error:
                        logger.warning(f"Auto-TTS generation failed: {tts_error}")
                
                end_chunk = {'type': 'end'}
                yield f"data: {json.dumps(end_chunk)}\n\n"
                
            except Exception as e:
                # Ensure full_response is defined for logging before any logging calls
                if 'full_response' not in locals():
                    full_response = ""
                
                # Log error and end session - with safe error handling
                try:
                    if session_id:
                        enhanced_logger.log_error(session_id, e, {
                            "context": "streaming_conversation",
                            "provider": provider,
                            "model": model,
                            "agent_id": agent.id
                        })
                        enhanced_logger.end_session(session_id, success=False)
                except Exception as logging_error:
                    # If error logging fails, just log a simple message
                    print(f"Error logging failed: {logging_error}")
                
                # Safe error logging
                try:
                    logger.error(f"Error in streaming conversation: {str(e)}")
                except Exception as log_error:
                    print(f"Logger error: {log_error}")
                
                error_chunk = {'error': str(e), 'type': 'error'}
                yield f"data: {json.dumps(error_chunk)}\n\n"
                
            # Alternative path - fallback to invoke method
            if not has_langgraph_agent or not hasattr(agent_instance, 'stream'):
                logger.info("Using agent invoke method with character streaming")
                if has_langgraph_agent:
                    response = agent_instance.invoke({"input": message.content})
                else:
                    response = agent_instance.agent_executor.invoke({"input": message.content})
                    result = response.get("output", "No response generated")
                    intermediate_steps = response.get("intermediate_steps", [])
                    
                    # Initialize full_response for the fallback path
                    full_response = result
                    
                    # Handle tool usage information first
                    for step in intermediate_steps:
                        if isinstance(step, tuple) and len(step) == 2:
                            action, observation = step
                            if hasattr(action, 'tool'):
                                # Log tool call to enhanced logging
                                enhanced_logger.log_tool_call(
                                    session_id=session_id,
                                    tool_name=action.tool,
                                    tool_id=f"{action.tool}_{int(time.time())}",
                                    arguments=action.tool_input if isinstance(action.tool_input, dict) else {"input": action.tool_input},
                                    status=ToolStatus.SUCCESS,
                                    result=observation,
                                    execution_time_ms=0.0  # We don't have timing info here
                                )
                                
                                # Log the thinking process
                                logger.info(f"LLM thinking process (invoke)", extra={
                                    "session_id": session_id,
                                    "conversation_id": conversation_id,
                                    "action": action.tool,
                                    "action_input": action.tool_input,
                                    "observation": observation,
                                    "event_type": "llm_thinking",
                                    "logger": "conversations"
                                })
                                
                                tool_usage = {
                                    'type': 'tool_usage',
                                    'tool': action.tool,
                                    'status': 'completed',
                                    'result': observation,
                                    'meta': {
                                        'tool_name': action.tool,
                                        'tool_input': action.tool_input,
                                        'tool_output': observation,
                                        'log': getattr(action, 'log', '')
                                    }
                                }
                                yield f"data: {json.dumps(tool_usage)}\n\n"
                    
                    # Process through unified message processor
                    from modules.message_processor import process_agent_response
                    
                    processed_message = process_agent_response(
                        raw_response=result,
                        intermediate_steps=[],  # No intermediate steps in this legacy path
                        agent_config={
                            'agent_id': agent.id,
                            'name': agent.name,
                            'provider': agent.provider,
                            'model': agent.model
                        }
                    )
                    
                    # Log the complete response
                    enhanced_logger.add_message(session_id, "assistant", processed_message['content'])
                    enhanced_logger.log_model_response(session_id, processed_message['content'])
                    
                    # Stream the final response character by character
                    for char in processed_message['content']:
                        content_chunk = {'content': char, 'type': 'content'}
                        yield f"data: {json.dumps(content_chunk)}\n\n"
                # Ensure full_response is defined for logging before any logging calls
                if 'full_response' not in locals():
                    full_response = ""
                
                # Log error and end session - with safe error handling
                try:
                    if session_id:
                        enhanced_logger.log_error(session_id, e, {
                            "context": "streaming_conversation",
                            "provider": provider,
                            "model": model,
                            "agent_id": agent.id
                        })
                        enhanced_logger.end_session(session_id, success=False)
                except Exception as logging_error:
                    # If error logging fails, just log a simple message
                    print(f"Error logging failed: {logging_error}")
                
                # Safe error logging
                try:
                    logger.error(f"Error in streaming conversation: {str(e)}")
                except Exception as log_error:
                    print(f"Logger error: {log_error}")
                
                error_chunk = {'error': str(e), 'type': 'error'}
                yield f"data: {json.dumps(error_chunk)}\n\n"
        
        return StreamingResponse(
            generate_stream(),
            media_type="text/plain",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "Content-Type": "text/event-stream"
            }
        )
        
    except Exception as e:
        # Use enhanced error handler to distinguish system vs agent errors
        if "agent" in str(e).lower() or "model" in str(e).lower() or "llm" in str(e).lower():
            error_response = error_handler.handle_agent_error(e, agent.provider, agent.model)
        else:
            error_response = error_handler.handle_system_error(e)
        
        # Return appropriate error response
        raise HTTPException(
            status_code=error_response.status_code,
            detail=error_handler.format_error_for_api(error_response)
        )

# @router.get("/{conversation_id}/memory")  # COMMENTED OUT - Phase 3 architecture
# @performance_logger("get_conversation_memory")
# async def get_conversation_memory(
#     conversation_id: int,
#     db: Session = Depends(get_db),
#     ecosystem_id: int = Depends(get_current_ecosystem_id),
#     user: User = Depends(current_active_user),
# ):
#     require_ecosystem_membership(user, ecosystem_id)
#     """Get LangChain memory summary for a conversation."""
#     conversation = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.ecosystem_id == ecosystem_id).first()
#     if not conversation:
#         raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")
#     
#     agent = db.query(Agent).filter(Agent.id == conversation.agent_id, Agent.ecosystem_id == ecosystem_id).first()
#     if not agent:
#         raise HTTPException(status_code=404, detail="Agent not found in this ecosystem")
#     
#     # Create LangChain manager to get memory summary
#     config_manager = CascadingConfigManager()
#     ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
#     provider = agent.provider or ecosystem_settings.get("llm_provider", "gemini")
#     model = agent.model or ecosystem_settings.get("default_models", {}).get("text_generation")
#     
#     # When building agent_config, use 'instructions' instead of 'system_prompt'
#     agent_config = {
#         "provider": provider,
#         "model": model,
#         "instructions": agent.instructions or agent.persona,
#         "temperature": agent.confidence or 0.7
#     }
#     
#     conversation_manager = LangChainProvider.create_manager(agent_config)
#     
#     # Load previous conversation messages into memory
#     previous_messages = db.query(Message).filter(
#         Message.conversation_id == conversation_id
#     ).order_by(Message.created_at.asc()).all()
#     
#     # Note: For modern LangGraph agents, memory is managed through state, not external memory objects
#     The conversation history will be loaded when the agent is invoked
#     logger.info(f"Loaded {len(previous_messages)} previous messages for conversation {conversation_id}")
#     
#     # Get memory summary from the conversation manager
#     memory_summary = conversation_manager.get_memory_summary()
#     
#     return {
#         "conversation_id": conversation_id,
#         "agent_name": agent.name,
#         "memory_summary": memory_summary,
#         "memory_enabled": True,
#         "message_count": len(previous_messages)
#     }

# @router.delete("/{conversation_id}/memory")  # COMMENTED OUT - Phase 3 architecture
# @performance_logger("clear_conversation_memory")
# async def clear_conversation_memory(
#     conversation_id: int,
#     db: Session = Depends(get_db),
#     ecosystem_id: int = Depends(get_current_ecosystem_id),
#     user: User = Depends(current_active_user),
# ):
#     require_ecosystem_membership(user, ecosystem_id)
#     """Clear LangChain memory for a conversation."""
#     conversation = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.ecosystem_id == ecosystem_id).first()
#     if not conversation:
#         raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")
#     
#     agent = db.query(Agent).filter(Agent.id == conversation.agent_id, Agent.ecosystem_id == ecosystem_id).first()
#     if not agent:
#         raise HTTPException(status_code=404, detail="Agent not found in this ecosystem")
#     
#     # Create LangChain manager to clear memory
#     config_manager = CascadingConfigManager()
#     ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
#     provider = agent.provider or ecosystem_settings.get("llm_provider", "gemini")
#     model = agent.model or ecosystem_settings.get("default_models", {}).get("text_generation")
#     
#     # When building agent_config, use 'instructions' instead of 'system_prompt'
#     agent_config = {
#         "provider": provider,
#         "model": model,
#         "instructions": agent.instructions or agent.persona,
#         "temperature": agent.confidence or 0.7
#     }
#     
#     conversation_manager = LangChainProvider.create_manager(agent_config)
#     conversation_manager.clear_memory()
#     
#     # Note: This clears the in-memory LangChain memory, but the database messages remain
#     # The memory will be rebuilt from database messages on next interaction
#     
#     return {
#         "conversation_id": conversation_id,
#         "message": "Memory cleared successfully"
#     }

@router.post("/{conversation_id}/analyze")
@performance_logger("analyze_conversation")
async def analyze_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    require_ecosystem_membership(user, ecosystem_id)
    """Trigger analysis of a conversation (for future meta-agent work)."""
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.ecosystem_id == ecosystem_id).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")
    
    # Get all messages
    messages = db.query(Message).filter(
        Message.conversation_id == conversation_id
    ).order_by(Message.created_at.asc()).all()
    
    # Debug logging
    user_messages = [m for m in messages if m.role == 'user']
    agent_messages = [m for m in messages if m.role == 'assistant']
    logger.info(f"Conversation {conversation_id}: {len(user_messages)} user messages, {len(agent_messages)} agent messages")
    
    # Get agent info
    agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
    
    # Calculate basic analytics
    user_messages = [m for m in messages if m.sender == "user"]
    agent_messages = [m for m in messages if m.sender == "agent"]
    
    total_tokens = sum(m.tokens_used or 0 for m in messages)
    avg_response_time = None
    if agent_messages:
        response_times = [m.response_time_ms for m in agent_messages if m.response_time_ms]
        if response_times:
            avg_response_time = sum(response_times) / len(response_times)
    
    # Create or update analytics
    analytics = db.query(ConversationAnalytics).filter(
        ConversationAnalytics.conversation_id == conversation_id
    ).first()
    
    if not analytics:
        analytics = ConversationAnalytics(conversation_id=conversation_id)
        db.add(analytics)
    
    analytics.user_message_count = len(user_messages)
    analytics.agent_message_count = len(agent_messages)
    analytics.avg_response_time = avg_response_time
    analytics.total_tokens = total_tokens
    analytics.updated_at = datetime.utcnow()
    
    db.commit()
    
    logger.info(f"Analyzed conversation {conversation_id}")
    return {"status": "success", "message": "Conversation analyzed"}

@router.get("/by-agent/{agent_id}", response_model=List[ConversationResponse])
async def get_conversations_by_agent(
    agent_id: int,
    skip: int = 0,
    limit: int = 20,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get conversations for a specific agent"""
    return await get_conversations(
        skip=skip, 
        limit=limit, 
        agent_id=agent_id, 
        ecosystem_id=current_ecosystem_id,
        db=db, 
        user=user,
        current_ecosystem_id=current_ecosystem_id
    )

@router.get("/{conversation_id}/details", response_model=ConversationDetailResponse)
async def get_conversation_details(
    conversation_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get detailed conversation information with all messages"""
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    
    # Check permissions - verify conversation belongs to current ecosystem OR user is superuser
    if conversation.ecosystem_id != current_ecosystem_id and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Get all messages
    messages = db.query(Message).filter(
        Message.conversation_id == conversation_id
    ).order_by(Message.created_at.asc()).all()
    
    # Debug logging
    logger.info(f"Found {len(messages)} messages for conversation {conversation_id}")
    for i, msg in enumerate(messages):
        logger.info(f"Message {i+1}: id={msg.id}, sender={msg.sender}, role={msg.role}, content={msg.content[:50]}...")
    
    # Get agent info
    agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
    
    # Get creator info
    creator = db.query(User).filter(User.id == conversation.created_by_user_id).first()
    
    return ConversationDetailResponse(
        id=conversation.id,
        agent_id=conversation.agent_id,
        ecosystem_id=conversation.ecosystem_id,
        title=conversation.title,
        status=conversation.status,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        message_count=len(messages),
        agent_name=agent.name if agent else None,
        agent_persona=agent.persona if agent else None,
        created_by_user_id=conversation.created_by_user_id,
        created_by_username=creator.username if creator else None,
        messages=[MessageResponse(
            id=msg.id,
            conversation_id=msg.conversation_id,
            role=msg.role,
            content=msg.content,
            created_at=msg.created_at,
            metadata=msg.message_metadata
        ) for msg in messages]
    )

@router.post("/{conversation_id}/clone")
@performance_logger("clone_conversation")
async def clone_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Clone a conversation - create a new conversation with all messages from the original."""
    require_ecosystem_membership(user, ecosystem_id)
    
    # Get the original conversation
    original_conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id,
        Conversation.ecosystem_id == ecosystem_id
    ).first()
    
    if not original_conversation:
        raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")
    
    # Create new conversation
    new_conversation = Conversation(
        agent_id=original_conversation.agent_id,
        ecosystem_id=ecosystem_id,
        title=f"Copy of {original_conversation.title or f'Conversation {conversation_id}'}",
        status="active",
        created_by_user_id=user.id,
        can_continue_user_ids=[user.id],
        original_conversation_id=original_conversation.original_conversation_id or original_conversation.id,
        cloned_from_conversation_id=conversation_id,
        conversation_lineage=original_conversation.conversation_lineage + [conversation_id] if original_conversation.conversation_lineage else [conversation_id]
    )
    
    db.add(new_conversation)
    db.flush()  # Get the new conversation ID
    
    # Copy all messages from the original conversation
    original_messages = db.query(Message).filter(
        Message.conversation_id == conversation_id
    ).order_by(Message.created_at).all()
    
    for msg in original_messages:
        new_message = Message(
            conversation_id=new_conversation.id,
            sender=msg.sender,
            content=msg.content,
            content_type=msg.content_type,
            role=msg.role,
            tokens_used=msg.tokens_used,
            model_used=msg.model_used,
            provider_used=msg.provider_used,
            response_time_ms=msg.response_time_ms,
            message_metadata=msg.message_metadata,
            reasoning=msg.reasoning,
            confidence=msg.confidence,
            tools_used=msg.tools_used,
            created_at=msg.created_at
        )
        db.add(new_message)
    
    # Update message count and total tokens
    new_conversation.message_count = len(original_messages)
    new_conversation.total_tokens = sum(msg.tokens_used or 0 for msg in original_messages)
    
    db.commit()
    db.refresh(new_conversation)
    
    return {
        "message": "Conversation cloned successfully",
        "new_conversation_id": new_conversation.id,
        "original_conversation_id": conversation_id,
        "message_count": new_conversation.message_count,
        "total_tokens": new_conversation.total_tokens
    }


@router.post("/{conversation_id}/file-content")
async def add_file_content_to_conversation(
    conversation_id: int,
    file_content: FileContentDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Add extracted file content to conversation context for immediate agent discussion."""
    
    logger.info(f"Adding file content to conversation {conversation_id}: {file_content.filename}")
    
    # Check if user is superuser - they can add content to any conversation
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    # Get conversation and verify it exists
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id,
        Conversation.ecosystem_id == ecosystem_id
    ).first()
    
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")
    
    # Check if user can continue this conversation
    if not can_user_continue_conversation(user, conversation):
        raise HTTPException(status_code=403, detail="You cannot add content to this conversation. Only the creator or authorized users can continue it.")
    
    if conversation.status != "active":
        raise HTTPException(status_code=400, detail="Conversation is not active")
    
    try:
        # Create context message with file content
        context_message = Message(
            conversation_id=conversation_id,
            sender="system",
            content=f"File content from {file_content.filename}:\n\n{file_content.extracted_content}",
            content_type="file_context",
            role="system",
            message_metadata={
                "file_id": file_content.file_id,
                "filename": file_content.filename,
                "content_type": "file_context",
                "source": "file_upload"
            }
        )
        
        db.add(context_message)
        db.commit()
        db.refresh(context_message)
        
        # Update conversation stats
        conversation.message_count += 1
        conversation.updated_at = datetime.utcnow()
        db.commit()
        
        logger.info(f"File content added to conversation {conversation_id} as message {context_message.id}")
        
        return {
            "success": True,
            "message": "File content added to conversation context",
            "message_id": context_message.id,
            "filename": file_content.filename
        }
        
    except Exception as e:
        logger.error(f"Failed to add file content to conversation {conversation_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to add file content: {str(e)}")


def _save_streaming_response_to_db(
    conversation_id: int,
    agent_id: int,
    final_data: Dict[str, Any],
    db_session: Session
) -> Message:
    """Save streaming response to database using existing Message model."""
    
    try:
        # Calculate tokens using existing logic
        tokens_used = _calculate_tokens(final_data["content"])
        
        # Create agent message with tool usage
        agent_message = Message(
            conversation_id=conversation_id,
            sender="agent",
            content=final_data["content"],
            content_type="text",
            role="assistant",
            
            # Tool usage fields (using existing Message model fields)
            has_tool_calls=final_data["has_tool_calls"],
            tool_calls=final_data["tool_calls"],
            tool_usage_details=final_data["tool_usage_details"],
            
            # Performance metrics
            tokens_used=tokens_used,
            response_time_ms=final_data["duration_ms"],
            
            # Reasoning and debugging
            reasoning=final_data["reasoning"],
            raw_response=final_data["raw_response"],
            debug_context=final_data["debug_context"],
            
            # Agent-to-agent conversation support
            conversation_type=final_data["conversation_type"],
            source_agent_id=final_data["source_agent_id"],
            target_agent_id=final_data["target_agent_id"],
            
            # Agent metadata
            message_metadata={
                "agent_id": agent_id,
                "streaming_response": True,
                "tool_count": len(final_data["tool_usage_details"]),
                "session_metadata": final_data.get("debug_context", {}).get("session_metadata", {})
            }
        )
        
        db_session.add(agent_message)
        db_session.commit()
        db_session.refresh(agent_message)
        
        # Update conversation stats (reuse existing logic)
        conversation = db_session.query(Conversation).filter(Conversation.id == conversation_id).first()
        if conversation:
            conversation.message_count += 1
            conversation.total_tokens += tokens_used
            conversation.updated_at = datetime.utcnow()
            db_session.commit()
        
        logger.info(f"Successfully saved streaming response to database: message_id={agent_message.id}, conversation_id={conversation_id}")
        return agent_message
        
    except Exception as e:
        logger.error(f"Error saving streaming response to database: {e}")
        db_session.rollback()
        raise


def _calculate_tokens(content: str) -> int:
    """Calculate token count for content using tiktoken."""
    try:
        # Use GPT-4 encoding for token counting
        encoding = tiktoken.get_encoding("cl100k_base")
        return len(encoding.encode(content))
    except Exception as e:
        logger.warning(f"Error calculating tokens: {e}, using character-based estimation")
        # Fallback to character-based estimation (~4 chars per token)
        return len(content) // 4


@router.post("/{conversation_id}/agent-messages/stream")
async def add_agent_message_stream(
    conversation_id: int,
    source_agent_id: int,
    target_agent_id: int,
    message: MessageCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Stream agent-to-agent communication with full persistence."""
    
    try:
        # Check ecosystem membership
        require_ecosystem_membership(user, ecosystem_id)
        
        # Verify both agents exist and are in the same ecosystem
        source_agent = db.query(Agent).filter(
            Agent.id == source_agent_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()
        target_agent = db.query(Agent).filter(
            Agent.id == target_agent_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()
        
        if not source_agent:
            raise HTTPException(status_code=404, detail="Source agent not found in this ecosystem")
        if not target_agent:
            raise HTTPException(status_code=404, detail="Target agent not found in this ecosystem")
        
        # Get conversation
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id,
            Conversation.ecosystem_id == ecosystem_id
        ).first()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        
        logger.info(f"Agent-to-agent communication: {source_agent.name} -> {target_agent.name}")
        
        # Create source agent message
        source_message = Message(
            conversation_id=conversation_id,
            sender="agent",
            content=message.content,
            content_type=message.content_type,
            role="user",  # From target agent's perspective
            source_agent_id=source_agent_id,
            target_agent_id=target_agent_id,
            conversation_type="agent-agent",
            message_metadata={
                "source_agent_id": source_agent_id,
                "target_agent_id": target_agent_id,
                "conversation_type": "agent-agent",
                "source_agent_name": source_agent.name,
                "target_agent_name": target_agent.name
            }
        )
        
        db.add(source_message)
        db.commit()
        db.refresh(source_message)
        
        # Update conversation stats
        conversation.message_count += 1
        conversation.updated_at = datetime.utcnow()
        db.commit()
        
        logger.info(f"Created source agent message: {source_message.id}")
        
        # Generate response using target agent with streaming
        # Reuse the existing streaming logic but with target_agent
        agent_config = {
            "provider": target_agent.provider or "openai",
            "model": target_agent.model or "gpt-4",
            "instructions": target_agent.instructions or target_agent.persona,
            "temperature": target_agent.confidence or 0.7,
            "ecosystem_id": ecosystem_id,
            "agent_id": target_agent.id,
            "is_platform_agent": target_agent.is_platform_agent,
            "tools": target_agent.tools or []
        }
        
        # Create target agent instance
        from modules.agents.factory import UnifiedAgentFactory
        target_agent_instance = UnifiedAgentFactory.create_agent(agent_config, db_session=db)
        
        # Initialize enhanced conversation logging for agent-to-agent
        enhanced_logger = get_conversation_logger()
        session_id = enhanced_logger.start_session(
            conversation_id=conversation_id,
            agent_id=target_agent.id,
            user_id=user.id,
            ecosystem_id=ecosystem_id,
            provider=target_agent.provider or "openai",
            model=target_agent.model or "gpt-4"
        )
        
        def generate_agent_stream():
            full_response = ""
            try:
                # Create unified streaming session for agent-to-agent
                streaming_session_id = unified_streaming_manager.create_streaming_session(
                    provider=target_agent.provider or "openai",
                    model=target_agent.model or "gpt-4",
                    agent_id=target_agent.id,
                    ecosystem_id=ecosystem_id,
                    tool_configs=[]
                )
                
                # Set database context for agent-to-agent streaming
                unified_streaming_manager.set_session_database_context(
                    session_id=streaming_session_id,
                    conversation_id=conversation_id,
                    user_id=user.id,
                    source_agent_id=source_agent_id,
                    target_agent_id=target_agent_id,
                    conversation_type="agent-agent"
                )
                
                # Create initial state for agent-to-agent conversation
                initial_state = {
                    "messages": [{"role": "user", "content": message.content}],
                    "ecosystem_id": ecosystem_id,
                    "iteration_count": 0,
                    "max_iterations": 3,
                    "user_id": user.id,
                    "conversation_id": conversation_id,
                    "agent_to_agent": True,
                    "source_agent_id": source_agent_id,
                    "target_agent_id": target_agent_id
                }
                
                # Stream response from target agent
                for chunk in target_agent_instance.stream(initial_state):
                    # Process chunk similar to regular streaming but with agent-to-agent context
                    if isinstance(chunk, dict) and 'output' in chunk:
                        output_content = chunk['output']
                        
                        # Update streaming state
                        streaming_state = unified_streaming_manager.active_sessions.get(streaming_session_id)
                        if streaming_state:
                            streaming_state.content += output_content
                        
                        # Stream content
                        for char in output_content:
                            frontend_chunk = {
                                "type": "content",
                                "content": char,
                                "timestamp": time.time(),
                                "agent_to_agent": True,
                                "source_agent_id": source_agent_id,
                                "target_agent_id": target_agent_id
                            }
                            yield f"data: {json.dumps(frontend_chunk)}\n\n"
                        
                        full_response = output_content
                
                # Save agent response to database
                if streaming_session_id and full_response:
                    try:
                        unified_streaming_manager.set_db_session_factory(lambda: SessionLocal())
                        final_result = unified_streaming_manager.finalize_session(streaming_session_id)
                        
                        if final_result and final_result.get("success"):
                            logger.info(f"Successfully saved agent-to-agent response: message_id={final_result.get('message_id')}")
                            completion_event = {
                                "type": "agent_response_complete",
                                "message_id": final_result.get("message_id"),
                                "source_agent_id": source_agent_id,
                                "target_agent_id": target_agent_id,
                                "success": True
                            }
                            yield f"data: {json.dumps(completion_event)}\n\n"
                        else:
                            logger.warning(f"Failed to save agent-to-agent response: {final_result}")
                            
                    except Exception as db_error:
                        logger.error(f"Error saving agent-to-agent response: {db_error}")
                
                # End session
                enhanced_logger.end_session(session_id, success=True)
                end_chunk = {'type': 'end', 'agent_to_agent': True}
                yield f"data: {json.dumps(end_chunk)}\n\n"
                
            except Exception as e:
                logger.error(f"Error in agent-to-agent streaming: {e}")
                enhanced_logger.end_session(session_id, success=False)
                error_chunk = {'error': str(e), 'type': 'error', 'agent_to_agent': True}
                yield f"data: {json.dumps(error_chunk)}\n\n"
        
        return StreamingResponse(
            generate_agent_stream(),
            media_type="text/plain",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Content-Type-Options": "nosniff"
            }
        )
        
    except HTTPException as e:
        raise e
    except Exception as e:
        logger.error(f"Error in agent-to-agent streaming endpoint: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")

```

### ❌ modules/langchain_agents.py (FILE NOT FOUND)

### modules\message_processor.py
**Size:** 10087 bytes | **Lines:** 233 | **Modified:** 2025-09-08T09:52:39.173597

```
"""
Centralized Message Processing System
Handles all agent responses through a unified pipeline for consistent metadata and cleanup.
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime

logger = logging.getLogger(__name__)

class MessageProcessor:
    """Centralized message processor for all agent responses."""
    
    def __init__(self):
        self.processors = []
        self._register_default_processors()
    
    def _register_default_processors(self):
        """Register default message processors."""
        self.processors = [
            self._extract_tool_usage,
            self._extract_reasoning,
            self._extract_raw_response,
            self._clean_response_content,
            self._add_metadata_flags
        ]
    
    def process_agent_response(self, 
                             raw_response: str, 
                             intermediate_steps: Optional[List] = None,
                             agent_config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Process an agent response through the unified pipeline.
        
        Args:
            raw_response: The raw response from the agent
            intermediate_steps: Any intermediate steps from the agent execution
            agent_config: Agent configuration for context
            
        Returns:
            Processed message with enhanced metadata
        """
        logger.info("Processing agent response through unified pipeline")
        
        # Initialize processed message
        processed_message = {
            'content': raw_response,
            'raw_response': raw_response,
            'timestamp': datetime.now(),
            'tool_usage_details': [],
            'reasoning_details': '',
            'has_tool_usage': False,
            'has_reasoning': False,
            'metadata': {}
        }
        
        # Process through all processors
        for processor in self.processors:
            try:
                processed_message = processor(processed_message, intermediate_steps, agent_config)
            except Exception as e:
                logger.error(f"Error in processor {processor.__name__}: {e}")
        
        logger.info(f"Message processing complete. Tool usage: {processed_message['has_tool_usage']}, Reasoning: {processed_message['has_reasoning']}")
        return processed_message
    
    def _extract_tool_usage(self, message: Dict[str, Any], intermediate_steps: Optional[List], agent_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Extract tool usage information from intermediate steps."""
        if not intermediate_steps:
            return message
        
        tool_usage_details = []
        
        for step in intermediate_steps:
            if isinstance(step, tuple) and len(step) == 2:
                action, observation = step
                
                if hasattr(action, 'tool'):
                    tool_detail = {
                        'tool_name': action.tool,
                        'tool_input': getattr(action, 'tool_input', ''),
                        'tool_output': observation,
                        'status': 'completed',
                        'meta': {
                            'tool_name': action.tool,
                            'tool_input': getattr(action, 'tool_input', ''),
                            'tool_output': observation,
                            'raw_results': observation
                        }
                    }
                    tool_usage_details.append(tool_detail)
                    logger.info(f"Extracted tool usage: {action.tool}")
        
        message['tool_usage_details'] = tool_usage_details
        message['has_tool_usage'] = len(tool_usage_details) > 0
        
        return message
    
    def _extract_reasoning(self, message: Dict[str, Any], intermediate_steps: Optional[List], agent_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Extract reasoning/chain-of-thought information."""
        reasoning_parts = []
        
        # Extract reasoning from intermediate steps (for tool usage)
        if intermediate_steps:
            for step in intermediate_steps:
                if isinstance(step, tuple) and len(step) == 2:
                    action, observation = step
                    
                    # Extract reasoning from action log
                    if hasattr(action, 'log') and action.log:
                        reasoning_parts.append(f"Thought: {action.log}")
                    
                    # Extract action information
                    if hasattr(action, 'tool'):
                        reasoning_parts.append(f"Action: {action.tool}")
                        if hasattr(action, 'tool_input'):
                            reasoning_parts.append(f"Input: {action.tool_input}")
                    
                    # Add observation
                    reasoning_parts.append(f"Observation: {observation}")
        
        # Also extract reasoning from raw response (for simple responses)
        raw_response = message.get('raw_response', message.get('content', ''))
        if raw_response and not intermediate_steps:
            # Look for "Thought:" patterns in the raw response
            import re
            # Improved pattern to capture multi-line thoughts and handle various formats
            thought_patterns = re.findall(r'Thought:\s*(.*?)(?=\n(?:AI:|Action:|Final Answer:|$)|$)', raw_response, re.IGNORECASE | re.DOTALL)
            if thought_patterns:
                for thought in thought_patterns:
                    reasoning_parts.append(f"Thought: {thought.strip()}")
                logger.info(f"Extracted {len(thought_patterns)} reasoning patterns from raw response")
            else:
                # Also try to extract any reasoning-like content
                reasoning_sections = re.findall(r'(?:Thought|Reasoning|Analysis):\s*(.*?)(?=\n(?:AI:|Action:|Final Answer:|$)|$)', raw_response, re.IGNORECASE | re.DOTALL)
                if reasoning_sections:
                    for section in reasoning_sections:
                        reasoning_parts.append(f"Reasoning: {section.strip()}")
                    logger.info(f"Extracted {len(reasoning_sections)} reasoning sections from raw response")
        
        if reasoning_parts:
            reasoning_text = "\n".join(reasoning_parts)
            message['reasoning_details'] = reasoning_text
            message['has_reasoning'] = True
            logger.info("Extracted reasoning from intermediate steps")
        
        return message
    
    def _extract_raw_response(self, message: Dict[str, Any], intermediate_steps: Optional[List], agent_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Extract raw response for debugging."""
        # The raw response is already captured in the initial message
        # This processor ensures it's properly formatted
        message['raw_response'] = message.get('raw_response', message.get('content', ''))
        return message
    
    def _clean_response_content(self, message: Dict[str, Any], intermediate_steps: Optional[List], agent_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Clean and format the response content."""
        content = message.get('content', '')
        
        # Remove common LLM artifacts
        content = self._remove_llm_artifacts(content)
        
        # Ensure proper formatting
        content = content.strip()
        
        message['content'] = content
        return message
    
    def _remove_llm_artifacts(self, content: str) -> str:
        """Remove common LLM response artifacts."""
        # Remove common prefixes
        prefixes_to_remove = [
            "Final Answer:",
            "Answer:",
            "Response:",
            "Here's the answer:",
            "Based on my search:",
            "AI:"
        ]
        
        for prefix in prefixes_to_remove:
            if content.startswith(prefix):
                content = content[len(prefix):].strip()
        
        # Remove common suffixes
        suffixes_to_remove = [
            "I hope this helps!",
            "Let me know if you need anything else!",
            "Is there anything else you'd like to know?"
        ]
        
        for suffix in suffixes_to_remove:
            if content.endswith(suffix):
                content = content[:-len(suffix)].strip()
        
        return content
    
    def _add_metadata_flags(self, message: Dict[str, Any], intermediate_steps: Optional[List], agent_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Add metadata flags for frontend display."""
        # Add flags for easy frontend detection
        message['has_tool_usage'] = len(message.get('tool_usage_details', [])) > 0
        message['has_reasoning'] = bool(message.get('reasoning_details'))
        message['has_raw_response'] = bool(message.get('raw_response'))
        
        # Add metadata summary
        message['metadata'] = {
            'tool_count': len(message.get('tool_usage_details', [])),
            'has_reasoning': message['has_reasoning'],
            'has_raw_response': message['has_raw_response'],
            'processed_at': datetime.now().isoformat()
        }
        
        return message

# Global message processor instance
message_processor = MessageProcessor()

def process_agent_response(raw_response: str, 
                         intermediate_steps: Optional[List] = None,
                         agent_config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Convenience function to process agent responses.
    
    Args:
        raw_response: The raw response from the agent
        intermediate_steps: Any intermediate steps from the agent execution
        agent_config: Agent configuration for context
        
    Returns:
        Processed message with enhanced metadata
    """
    return message_processor.process_agent_response(raw_response, intermediate_steps, agent_config) 
```

### modules\streaming\unified_manager.py
**Size:** 15296 bytes | **Lines:** 349 | **Modified:** 2025-09-11T21:58:59.875193

```
"""
Unified Streaming Manager

Integrates streaming state management, provider adapters, and ecosystem context
for consistent streaming across all providers while preserving tool usage and LangChain scalability.
"""

import logging
import json
import uuid
from typing import Dict, Any, Optional, List, Iterator
from datetime import datetime

from modules.streaming.unified_state import UnifiedStreamingState, streaming_state_manager
from modules.streaming.provider_adapters import adapter_factory
# Removed EnhancedToolManager to avoid DB session requirement at import time
from modules.cascading_config import CascadingConfigManager

logger = logging.getLogger(__name__)

class UnifiedStreamingManager:
    """Unified streaming manager for all providers with ecosystem integration."""
    
    def __init__(self):
        # Do not instantiate components that require DB sessions at import time
        self.config_manager = CascadingConfigManager()
        self.active_sessions: Dict[str, UnifiedStreamingState] = {}
        self.db_session_factory = None  # Set by conversation API
    
    def create_streaming_session(self, 
                               provider: str, 
                               model: str,
                               agent_id: Optional[int] = None,
                               ecosystem_id: Optional[int] = None,
                               tool_configs: Optional[List[Dict[str, Any]]] = None) -> str:
        """Create new streaming session with ecosystem context."""
        session_id = str(uuid.uuid4())
        
        # Create streaming state
        state = streaming_state_manager.create_state(
            session_id=session_id,
            provider=provider,
            model=model,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id
        )
        
        # Set ecosystem context if available
        if ecosystem_id:
            self._set_ecosystem_context(state, ecosystem_id, tool_configs)
        
        self.active_sessions[session_id] = state
        logger.info(f"Created streaming session {session_id} for {provider}:{model}")
        
        return session_id
    
    def _set_ecosystem_context(self, state: UnifiedStreamingState, ecosystem_id: int, tool_configs: Optional[List[Dict[str, Any]]] = None):
        """Set ecosystem context for streaming state."""
        try:
            # Get ecosystem prompt via cascading config
            ecosystem_prompt = self.config_manager.get_ecosystem_prompt(ecosystem_id)
            
            # Agent instructions can be fetched by caller; default to empty here to avoid DB coupling
            agent_instructions = ""
            
            # Use provided tool configurations if available; otherwise leave empty
            safe_tool_configs: List[Dict[str, Any]] = tool_configs or []
            
            # Set context in streaming state
            state.set_ecosystem_context(
                ecosystem_prompt=ecosystem_prompt,
                agent_instructions=agent_instructions,
                tool_configs=safe_tool_configs
            )
            
            logger.debug(f"Set ecosystem context for session: {len(ecosystem_prompt)} chars, {len(safe_tool_configs)} tools")
            
        except Exception as e:
            logger.error(f"Error setting ecosystem context: {e}")
    
    def process_stream(self, 
                     session_id: str, 
                     raw_stream: Iterator[Any],
                     provider: str,
                     tool_configs: Optional[List[Dict[str, Any]]] = None) -> Iterator[Dict[str, Any]]:
        """Process raw stream with unified formatting."""
        state = self.active_sessions.get(session_id)
        if not state:
            raise ValueError(f"Session {session_id} not found")
        
        # Create adapter for provider
        adapter = adapter_factory.create_adapter(provider, tool_configs)
        
        # Process stream through adapter
        for standardized_chunk in adapter.process_stream(raw_stream):
            # Update streaming state
            state.update_from_chunk(standardized_chunk)
            
            # Add session metadata
            standardized_chunk['session_id'] = session_id
            standardized_chunk['ecosystem_id'] = state.ecosystem_id
            standardized_chunk['agent_id'] = state.agent_id
            
            yield standardized_chunk
        
        # Send end chunk
        end_chunk = {
            'type': 'end',
            'session_id': session_id,
            'final_message': state.get_final_message(),
            'timestamp': datetime.now().isoformat()
        }
        yield end_chunk
        
        # Clean up session
        self.end_session(session_id)
    
    def update_session_from_chunk(self, session_id: str, chunk: Dict[str, Any]) -> None:
        """Update session state from chunk."""
        state = self.active_sessions.get(session_id)
        if state:
            state.update_from_chunk(chunk)
        else:
            logger.warning(f"Session {session_id} not found for chunk update")
    
    def get_session_state(self, session_id: str) -> Optional[UnifiedStreamingState]:
        """Get session state."""
        return self.active_sessions.get(session_id)
    
    def end_session(self, session_id: str) -> None:
        """End streaming session."""
        if session_id in self.active_sessions:
            state = self.active_sessions[session_id]
            state.is_streaming = False
            
            # Remove from global manager
            streaming_state_manager.remove_state(session_id)
            
            # Remove from local sessions
            del self.active_sessions[session_id]
            
            logger.info(f"Ended streaming session: {session_id}")
    
    def get_session_summary(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Get session summary."""
        state = self.active_sessions.get(session_id)
        if state:
            return {
                'session_id': session_id,
                'provider': state.provider,
                'model': state.model,
                'agent_id': state.agent_id,
                'ecosystem_id': state.ecosystem_id,
                'is_streaming': state.is_streaming,
                'streaming_summary': state.get_streaming_summary(),
                'final_message': state.get_final_message() if not state.is_streaming else None
            }
        return None
    
    def get_active_sessions(self) -> List[str]:
        """Get list of active session IDs."""
        return list(self.active_sessions.keys())
    
    def get_global_summary(self) -> Dict[str, Any]:
        """Get global streaming summary."""
        return {
            'active_sessions': len(self.active_sessions),
            'session_ids': list(self.active_sessions.keys()),
            'session_summaries': {
                session_id: self.get_session_summary(session_id)
                for session_id in self.active_sessions.keys()
            },
            'global_summary': streaming_state_manager.get_global_summary()
        }

class LangChainStreamingIntegration:
    """Integration layer for LangChain streaming with tool usage."""
    
    def __init__(self, streaming_manager: UnifiedStreamingManager):
        self.streaming_manager = streaming_manager
    
    def create_langchain_stream(self, 
                               session_id: str,
                               agent_executor,
                               conversation_context: str,
                               tool_configs: List[Dict[str, Any]]) -> Iterator[Dict[str, Any]]:
        """Create LangChain stream with tool integration."""
        state = self.streaming_manager.get_session_state(session_id)
        if not state:
            raise ValueError(f"Session {session_id} not found")
        
        # Set LangChain session
        langchain_session_id = f"langchain_{session_id}"
        state.set_langchain_session(langchain_session_id, [])
        
        try:
            # Stream from LangChain agent
            if hasattr(agent_executor, 'stream'):
                for chunk in agent_executor.stream({"input": conversation_context}):
                    # Process LangChain chunk(s)
                    processed_chunks = self._process_langchain_chunk(chunk, state, tool_configs)
                    for processed_chunk in processed_chunks:
                        yield processed_chunk
            else:
                # Fallback to invoke
                result = agent_executor.invoke({"input": conversation_context})
                yield {
                    'type': 'content',
                    'content': str(result),
                    'session_id': session_id,
                    'provider': state.provider,
                    'timestamp': datetime.now().isoformat()
                }
        
        except Exception as e:
            logger.error(f"Error in LangChain streaming: {e}")
            yield {
                'type': 'error',
                'error': str(e),
                'session_id': session_id,
                'provider': state.provider,
                'timestamp': datetime.now().isoformat()
            }
    
    def _process_langchain_chunk(self, chunk: Any, state: UnifiedStreamingState, tool_configs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Process LangChain chunk with tool integration and return list of standardized chunks."""
        chunks: List[Dict[str, Any]] = []
        if isinstance(chunk, dict):
            chunk_type = chunk.get('type', 'content')
            
            if chunk_type == 'content':
                chunks.append({
                    'type': 'content',
                    'content': chunk.get('content', ''),
                    'session_id': state.langchain_session_id,
                    'provider': state.provider,
                    'timestamp': datetime.now().isoformat()
                })
            
            elif chunk_type == 'intermediate_steps':
                # Process tool usage from intermediate steps
                intermediate_steps = chunk.get('intermediate_steps', [])
                state.set_langchain_session(state.langchain_session_id, intermediate_steps)
                
                # Extract tool usage from steps
                for step in intermediate_steps:
                    if isinstance(step, tuple) and len(step) == 2:
                        action, observation = step
                        
                        if hasattr(action, 'tool'):
                            chunks.append({
                                'type': 'tool_usage',
                                'tool': action.tool,
                                'tool_input': getattr(action, 'tool_input', ''),
                                'result': observation,
                                'status': 'completed',
                                'meta': {
                                    'tool_name': action.tool,
                                    'tool_input': getattr(action, 'tool_input', ''),
                                    'tool_output': observation
                                },
                                'session_id': state.langchain_session_id,
                                'provider': state.provider,
                                'timestamp': datetime.now().isoformat()
                            })
                
                chunks.append({
                    'type': 'metadata',
                    'metadata': {
                        'intermediate_steps': intermediate_steps,
                        'tool_configs': tool_configs
                    },
                    'session_id': state.langchain_session_id,
                    'provider': state.provider,
                    'timestamp': datetime.now().isoformat()
                })
        
        elif isinstance(chunk, str):
            chunks.append({
                'type': 'content',
                'content': chunk,
                'session_id': state.langchain_session_id,
                'provider': state.provider,
                'timestamp': datetime.now().isoformat()
            })
        
        return chunks
    
    def set_db_session_factory(self, db_factory):
        """Set database session factory for persistence."""
        self.db_session_factory = db_factory
        logger.info("Database session factory set for streaming manager")
    
    def finalize_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Finalize streaming session and save to database."""
        state = self.active_sessions.get(session_id)
        if not state or not self.db_session_factory:
            logger.warning(f"Cannot finalize session {session_id}: missing state or db factory")
            return None
            
        try:
            # Get final state data
            final_data = state.finalize_for_database()
            
            # Save to database using existing Message model
            if state.conversation_id and state.agent_id:
                from modules.api.conversations import _save_streaming_response_to_db
                message = _save_streaming_response_to_db(
                    conversation_id=state.conversation_id,
                    agent_id=state.agent_id,
                    final_data=final_data,
                    db_session=self.db_session_factory()
                )
                
                # Clean up session
                del self.active_sessions[session_id]
                
                logger.info(f"Successfully saved streaming response to database: message_id={message.id}")
                return {"message_id": message.id, "success": True}
            else:
                logger.warning(f"Cannot save streaming response: missing conversation_id or agent_id")
                return {"success": False, "error": "Missing conversation_id or agent_id"}
                
        except Exception as e:
            logger.error(f"Error finalizing streaming session {session_id}: {e}")
            return {"success": False, "error": str(e)}
    
    def set_session_database_context(self, session_id: str, conversation_id: int, 
                                   user_id: int, source_agent_id: Optional[int] = None,
                                   target_agent_id: Optional[int] = None,
                                   conversation_type: str = "user-agent"):
        """Set database context for a streaming session."""
        state = self.active_sessions.get(session_id)
        if not state:
            logger.warning(f"Session {session_id} not found for database context")
            return False
            
        state.conversation_id = conversation_id
        state.user_id = user_id
        state.source_agent_id = source_agent_id
        state.target_agent_id = target_agent_id
        state.conversation_type = conversation_type
        
        logger.info(f"Set database context for session {session_id}: conversation={conversation_id}, type={conversation_type}")
        return True

# Global streaming manager
unified_streaming_manager = UnifiedStreamingManager()
langchain_integration = LangChainStreamingIntegration(unified_streaming_manager) 
```

### modules\cascading_config.py
**Size:** 44884 bytes | **Lines:** 866 | **Modified:** 2025-09-10T10:45:38.514211

```
"""
Cascading Configuration Manager for LaborForge

This module provides a hierarchical configuration system that works with existing tables:
- ecosystems.settings (JSON field for general settings)
- ecosystems.system_prompt (global system prompt)
- ecosystems.ecosystem_prompt (ecosystem-specific prompt)
- ecosystem_tool_configs (tool-specific configurations)
- ecosystem_api_keys (API key management)
"""

import logging
from typing import Dict, Any, Optional, List, Tuple
from sqlalchemy.orm import Session
from modules.database import SessionLocal
from modules.models import Ecosystem, EcosystemToolConfig, EcosystemAPIKey, EcosystemVectorProvider

logger = logging.getLogger(__name__)


class CascadingConfigManager:
    """
    Manages cascading configuration using existing database structure.
    
    Hierarchy:
    1. Ecosystem-specific overrides (ecosystem_tool_configs, ecosystem_api_keys)
    2. Ecosystem defaults (ecosystems.system_prompt, ecosystems.ecosystem_prompt, ecosystems.settings)
    3. System defaults (ecosystem_id=1)
    4. Hardcoded defaults
    """
    
    def __init__(self):
        self.db: Session = SessionLocal()
    
    def __del__(self):
        if hasattr(self, 'db'):
            self.db.close()
    
    def get_system_prompt(self, ecosystem_id: int) -> str:
        """Get the system prompt for an ecosystem with cascading fallback."""
        # 1. Check ecosystem-specific system prompt
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and ecosystem.system_prompt:
            return ecosystem.system_prompt
        
        # 2. Check system ecosystem (id=1) for default
        system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if system_ecosystem and system_ecosystem.system_prompt:
            return system_ecosystem.system_prompt
        
        # 3. Hardcoded default
        return "You are part of an autonomous AI ecosystem."
    
    def get_ecosystem_prompt(self, ecosystem_id: int) -> str:
        """Get the ecosystem prompt with cascading fallback."""
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and ecosystem.ecosystem_prompt:
            return ecosystem.ecosystem_prompt
        
        # Check system ecosystem
        system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if system_ecosystem and system_ecosystem.ecosystem_prompt:
            return system_ecosystem.ecosystem_prompt
        
        return ""
    
    def get_tool_config(self, ecosystem_id: int, tool_name: str) -> Dict[str, Any]:
        """Get tool configuration with cascading fallback."""
        # 1. Check ecosystem-specific tool config
        tool_config = self.db.query(EcosystemToolConfig).filter(
            EcosystemToolConfig.ecosystem_id == ecosystem_id,
            EcosystemToolConfig.tool_name == tool_name
        ).first()
        
        if tool_config:
            return {
                'is_enabled': tool_config.is_enabled,
                'api_key': tool_config.api_key,
                'api_keys': tool_config.api_keys,
                'config_data': tool_config.config_data or {},
                'usage_limits': tool_config.usage_limits or {},
                'when_to_use_prompt': tool_config.when_to_use_prompt,
                'how_to_use_prompt': tool_config.how_to_use_prompt,
                'system_prompt_addition': tool_config.system_prompt_addition
            }
        
        # 2. Check system ecosystem (id=1) for default
        system_tool_config = self.db.query(EcosystemToolConfig).filter(
            EcosystemToolConfig.ecosystem_id == 1,
            EcosystemToolConfig.tool_name == tool_name
        ).first()
        
        if system_tool_config:
            return {
                'is_enabled': system_tool_config.is_enabled,
                'api_key': system_tool_config.api_key,
                'api_keys': system_tool_config.api_keys,
                'config_data': system_tool_config.config_data or {},
                'usage_limits': system_tool_config.usage_limits or {},
                'when_to_use_prompt': system_tool_config.when_to_use_prompt,
                'how_to_use_prompt': system_tool_config.how_to_use_prompt,
                'system_prompt_addition': system_tool_config.system_prompt_addition
            }
        
        # 3. Hardcoded defaults
        return {
            'is_enabled': True,
            'api_key': None,
            'api_keys': {},
            'config_data': {},
            'usage_limits': {},
            'when_to_use_prompt': None,
            'how_to_use_prompt': None,
            'system_prompt_addition': None
        }
    
    def get_api_key(self, ecosystem_id: int, provider: str) -> Optional[str]:
        """Get API key for a provider with cascading fallback."""
        try:
            from modules.ecosystem_api_keys import EcosystemAPIKeyManager
            return EcosystemAPIKeyManager.get_api_key(self.db, ecosystem_id, provider)
        except Exception as e:
            logger.error(f"Error getting API key for provider {provider} in ecosystem {ecosystem_id}: {e}")
            return None
    
    def get_setting(self, ecosystem_id: int, setting_name: str, default: Any = None) -> Any:
        """Get a general setting from ecosystems.settings JSON field with cascading fallback."""
        # 1. Check ecosystem-specific setting
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and ecosystem.settings and setting_name in ecosystem.settings:
            return ecosystem.settings[setting_name]
        
        # 2. Check system ecosystem (id=1) for default
        system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if system_ecosystem and system_ecosystem.settings and setting_name in system_ecosystem.settings:
            return system_ecosystem.settings[setting_name]
        
        # 3. Return hardcoded default
        return default
    
    def _get_embedding_model_from_model_config(self, ecosystem_id: int) -> str:
        """Get embedding model from model_config structure with fallback to legacy field."""
        try:
            # Check ecosystem-specific model_config first
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings:
                model_config = ecosystem.settings.get('model_config', {})
                embedding_config = model_config.get('embedding', {})
                if embedding_config.get('provider') and embedding_config.get('model'):
                    return f"{embedding_config['provider']}:{embedding_config['model']}"
            
            # Fallback to system ecosystem (id=1)
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
            if system_ecosystem and system_ecosystem.settings:
                model_config = system_ecosystem.settings.get('model_config', {})
                embedding_config = model_config.get('embedding', {})
                if embedding_config.get('provider') and embedding_config.get('model'):
                    return f"{embedding_config['provider']}:{embedding_config['model']}"
            
            return None
        except Exception as e:
            logger.warning(f"Error getting embedding model from model_config: {e}")
            return None

    def get_vector_setting(self, ecosystem_id: int, setting_name: str, default: Any = None) -> Any:
        """Get vector processing setting with cascading fallback from ecosystem defaults."""
        try:
            # Special handling for embedding model - check model_config first
            if setting_name == 'default_embedding_model':
                # Try model_config first
                model_config_embedding = self._get_embedding_model_from_model_config(ecosystem_id)
                if model_config_embedding:
                    return model_config_embedding
                
                # Fallback to legacy default_embedding_model field
                ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                if ecosystem and ecosystem.default_embedding_model:
                    return ecosystem.default_embedding_model
                
                # Check system ecosystem (id=1) for legacy field
                system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
                if system_ecosystem and system_ecosystem.default_embedding_model:
                    return system_ecosystem.default_embedding_model
                
                return default
            
            # 1. Check ecosystem-specific vector setting
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem:
                if setting_name == 'default_chunk_size' and ecosystem.default_chunk_size:
                    return ecosystem.default_chunk_size
                elif setting_name == 'default_chunk_overlap' and ecosystem.default_chunk_overlap:
                    return ecosystem.default_chunk_overlap
                elif setting_name == 'default_vector_collection' and ecosystem.default_vector_collection:
                    return ecosystem.default_vector_collection
            
            # 2. Check system ecosystem (id=1) for vector defaults
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
            if system_ecosystem:
                if setting_name == 'default_chunk_size' and system_ecosystem.default_chunk_size:
                    return system_ecosystem.default_chunk_size
                elif setting_name == 'default_chunk_overlap' and system_ecosystem.default_chunk_overlap:
                    return system_ecosystem.default_chunk_overlap
                elif setting_name == 'default_vector_collection' and system_ecosystem.default_vector_collection:
                    return system_ecosystem.default_vector_collection
            
            # 3. Return provided default
            return default
            
        except Exception as e:
            logger.error(f"Error getting vector setting {setting_name} for ecosystem {ecosystem_id}: {e}")
            return default
    
    def get_chunking_strategy_config(self, ecosystem_id: int, strategy: str) -> Dict[str, Any]:
        """Get strategy-specific configuration from existing settings"""
        try:
            # Get ecosystem-specific chunking configuration
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings:
                chunking_config = ecosystem.settings.get('chunking_config', {})
                if chunking_config and 'strategies' in chunking_config:
                    strategy_config = chunking_config['strategies'].get(strategy, {})
                    if strategy_config:
                        return strategy_config
            
            # Check system ecosystem (id=1) for defaults
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
            if system_ecosystem and system_ecosystem.settings:
                chunking_config = system_ecosystem.settings.get('chunking_config', {})
                if chunking_config and 'strategies' in chunking_config:
                    strategy_config = chunking_config['strategies'].get(strategy, {})
                    if strategy_config:
                        return strategy_config
            
            # Return empty config if no strategy-specific settings found
            return {}
            
        except Exception as e:
            logger.error(f"Error getting chunking strategy config for ecosystem {ecosystem_id}, strategy {strategy}: {e}")
            return {}
    
    def get_chunking_config(self, ecosystem_id: int, provider_id: Optional[int] = None) -> Dict[str, Any]:
        """Get comprehensive chunking configuration using existing cascading system"""
        try:
            # Start with system defaults
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
            base_config = {}
            
            if system_ecosystem:
                # Get chunking strategy from system ecosystem
                if system_ecosystem.settings and 'chunking_strategy' in system_ecosystem.settings:
                    base_config['strategy'] = system_ecosystem.settings['chunking_strategy']
                
                # Get chunking configuration from system ecosystem
                if system_ecosystem.settings and 'chunking_config' in system_ecosystem.settings:
                    base_config.update(system_ecosystem.settings['chunking_config'])
                
                # Add vector processing defaults
                base_config['chunk_size'] = system_ecosystem.default_chunk_size or 1000
                base_config['chunk_overlap'] = system_ecosystem.default_chunk_overlap or 200
            
            # Override with ecosystem-specific settings
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem:
                # Override strategy if specified
                if ecosystem.settings and 'chunking_strategy' in ecosystem.settings:
                    base_config['strategy'] = ecosystem.settings['chunking_strategy']
                
                # Override chunking configuration if specified
                if ecosystem.settings and 'chunking_config' in ecosystem.settings:
                    base_config = self._merge_chunking_configs(base_config, ecosystem.settings['chunking_config'])
                
                # Override vector processing defaults
                if ecosystem.default_chunk_size:
                    base_config['chunk_size'] = ecosystem.default_chunk_size
                if ecosystem.default_chunk_overlap:
                    base_config['chunk_overlap'] = ecosystem.default_chunk_overlap
            
            # Override with provider-specific settings if provider_id is specified
            if provider_id:
                provider = self.db.query(EcosystemVectorProvider).filter(
                    EcosystemVectorProvider.id == provider_id
                ).first()
                if provider:
                    if provider.chunk_size:
                        base_config['chunk_size'] = provider.chunk_size
                    if provider.chunk_overlap:
                        base_config['chunk_overlap'] = provider.chunk_overlap
            
            return base_config
            
        except Exception as e:
            logger.error(f"Error getting chunking config for ecosystem {ecosystem_id}: {e}")
            # Return basic defaults on error
            return {
                'strategy': 'smart',
                'chunk_size': 1000,
                'chunk_overlap': 200
            }
    
    def _merge_chunking_configs(self, base_config: Dict[str, Any], override_config: Dict[str, Any]) -> Dict[str, Any]:
        """Merge chunking configurations with proper override logic"""
        merged = base_config.copy()
        
        # Merge top-level settings
        for key, value in override_config.items():
            if key == 'strategies' and isinstance(value, dict):
                # Recursively merge strategies sub-configs
                if 'strategies' not in merged:
                    merged['strategies'] = {}
                merged['strategies'].update(value)
            else:
                # Simple override for other settings
                merged[key] = value
        
        return merged
    
    def get_provider_config(self, ecosystem_id: int, provider_name: str) -> Dict[str, Any]:
        """Get provider configuration with cascading fallback."""
        logger.info(f" CascadingConfigManager.get_provider_config called with ecosystem_id={ecosystem_id}, provider_name='{provider_name}'")
        
        try:
            # 1. Check ecosystem-specific provider config
            logger.info(f" Step 1: Checking ecosystem {ecosystem_id} specific provider config for '{provider_name}'")
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            
            if ecosystem:
                logger.info(f" Found ecosystem: {ecosystem.name} (ID: {ecosystem.id})")
                
                if ecosystem.settings:
                    logger.info(f" Ecosystem settings keys: {list(ecosystem.settings.keys())}")
                    
                    if "provider_configs" in ecosystem.settings:
                        provider_configs = ecosystem.settings["provider_configs"]
                        logger.info(f" Found provider_configs in ecosystem {ecosystem_id} with {len(provider_configs)} providers")
                        logger.info(f" Available providers: {list(provider_configs.keys())}")
                        
                        if provider_name in provider_configs:
                            provider_config = provider_configs[provider_name].copy()
                            
                            # Add API key from database if not already present
                            if "api_key" not in provider_config or not provider_config["api_key"]:
                                api_key = self.get_api_key(ecosystem_id, provider_name)
                                if api_key:
                                    provider_config["api_key"] = api_key
                                    logger.info(f" Added API key from database for provider '{provider_name}'")
                            
                            logger.info(f" SUCCESS: Found provider '{provider_name}' config in ecosystem {ecosystem_id}")
                            logger.info(f" Provider config: {provider_config}")
                            return provider_config
                        else:
                            logger.warning(f" Provider '{provider_name}' not found in ecosystem {ecosystem_id} provider_configs")
                            logger.warning(f" Available providers in ecosystem: {list(provider_configs.keys())}")
                    else:
                        logger.warning(f" No 'provider_configs' key found in ecosystem {ecosystem_id} settings")
                        logger.warning(f" Available settings keys: {list(ecosystem.settings.keys())}")
                else:
                    logger.warning(f" Ecosystem {ecosystem_id} has no settings (None)")
            else:
                logger.warning(f" Ecosystem {ecosystem_id} not found")
            
            # 2. Check system ecosystem (id=1) for default
            logger.info(f" Step 2: Checking system ecosystem (ID: 1) for provider '{provider_name}'")
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
            
            if system_ecosystem:
                logger.info(f" Found system ecosystem: {system_ecosystem.name} (ID: {system_ecosystem.id})")
                
                if system_ecosystem.settings:
                    logger.info(f" System ecosystem settings keys: {list(system_ecosystem.settings.keys())}")
                    
                    if "provider_configs" in system_ecosystem.settings:
                        system_provider_configs = system_ecosystem.settings["provider_configs"]
                        logger.info(f" Found provider_configs in system ecosystem with {len(system_provider_configs)} providers")
                        logger.info(f" Available providers: {list(system_provider_configs.keys())}")
                        
                        if provider_name in system_provider_configs:
                            provider_config = system_provider_configs[provider_name].copy()
                            
                            # Add API key from database if not already present
                            if "api_key" not in provider_config or not provider_config["api_key"]:
                                api_key = self.get_api_key(ecosystem_id, provider_name)
                                if api_key:
                                    provider_config["api_key"] = api_key
                                    logger.info(f" Added API key from database for provider '{provider_name}'")
                            
                            logger.info(f" SUCCESS: Found provider '{provider_name}' config in system ecosystem")
                            logger.info(f" Provider config: {provider_config}")
                            return provider_config
                        else:
                            logger.warning(f" Provider '{provider_name}' not found in system ecosystem provider_configs")
                            logger.warning(f" Available providers in system ecosystem: {list(system_provider_configs.keys())}")
                    else:
                        logger.warning(f" No 'provider_configs' key found in system ecosystem settings")
                        logger.warning(f" Available settings keys: {list(system_ecosystem.settings.keys())}")
                else:
                    logger.warning(f" System ecosystem has no settings (None)")
            else:
                logger.warning(f" System ecosystem (ID: 1) not found")
            
            # 3. Final failure - no hardcoded fallbacks
            logger.error(f" FAILED: Provider '{provider_name}' not configured for ecosystem {ecosystem_id}")
            logger.error(f" Summary of what was checked:")
            logger.error(f"   - Ecosystem {ecosystem_id} settings: {'Found' if ecosystem and ecosystem.settings else 'Not found'}")
            logger.error(f"   - System ecosystem settings: {'Found' if system_ecosystem and system_ecosystem.settings else 'Not found'}")
            logger.error(f"   - Hardcoded defaults: {'Removed - use CSV imports instead'}")
            
            raise RuntimeError(f"Provider {provider_name} not configured for ecosystem {ecosystem_id}. Please configure providers using the CSV import system.")
            
        except Exception as e:
            logger.error(f" ERROR in get_provider_config: {e}")
            logger.error(f" Full traceback:")
            import traceback
            traceback.print_exc()
            raise
    
    def get_default_model(self, ecosystem_id: int, capability: str) -> Tuple[str, str]:
        """Get default model for capability with ecosystem override."""
        # 1. Check ecosystem override
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and ecosystem.settings and "default_models" in ecosystem.settings:
            default_models = ecosystem.settings["default_models"]
            if capability in default_models:
                model_value = default_models[capability]
                if ":" in model_value:
                    provider, model_name = model_value.split(":", 1)
                    return provider, model_name
                else:
                    # Handle case where model doesn't have provider prefix
                    # This should probably fail, but let's be explicit about it
                    raise RuntimeError(f"Default model for {capability} missing provider prefix: {model_value}")
        
        # 2. Check system default
        system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if system_ecosystem and system_ecosystem.settings and "default_models" in system_ecosystem.settings:
            default_models = system_ecosystem.settings["default_models"]
            if capability in default_models:
                model_value = default_models[capability]
                if ":" in model_value:
                    provider, model_name = model_value.split(":", 1)
                    return provider, model_name
                else:
                    raise RuntimeError(f"System default model for {capability} missing provider prefix: {model_value}")
        
        # 3. NO FALLBACK - FAIL FAST
        raise RuntimeError(f"No default model configured for capability: {capability}")
    
    def get_default_model_config(self, ecosystem_id: int, capability: str) -> Optional[Dict[str, Any]]:
        """Get default model configuration for a specific capability with cascading fallback.
        
        Supports both the new enhanced model_config structure and existing default fields.
        """
        try:
            # 1. Check ecosystem-specific model_config
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings and 'model_config' in ecosystem.settings:
                model_config = ecosystem.settings['model_config']
                if capability in model_config:
                    capability_config = model_config[capability]
                    if isinstance(capability_config, dict) and 'provider' in capability_config and 'model' in capability_config:
                        return capability_config
                    elif isinstance(capability_config, str):
                        # Handle legacy string format like "provider:model"
                        if ':' in capability_config:
                            provider, model = capability_config.split(':', 1)
                            return {"provider": provider, "model": model}
                        return {"provider": "default", "model": capability_config}
            
            # 2. Check system ecosystem (id=1) for default model_config
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
            if system_ecosystem and system_ecosystem.settings and 'model_config' in system_ecosystem.settings:
                model_config = system_ecosystem.settings['model_config']
                if capability in model_config:
                    capability_config = model_config[capability]
                    if isinstance(capability_config, dict) and 'provider' in capability_config and 'model' in capability_config:
                        return capability_config
                    elif isinstance(capability_config, str):
                        # Handle legacy string format like "provider:model"
                        if ':' in capability_config:
                            provider, model = capability_config.split(':', 1)
                            return {"provider": provider, "model": model}
                        return {"provider": "default", "model": capability_config}
            
            # 3. Fallback to existing default fields for specific capabilities
            if capability == 'embedding':
                # Check existing default_embedding_model field
                if ecosystem and ecosystem.default_embedding_model:
                    if ':' in ecosystem.default_embedding_model:
                        provider, model = ecosystem.default_embedding_model.split(':', 1)
                        return {"provider": provider, "model": model}
                    return {"provider": "default", "model": ecosystem.default_embedding_model}
                
                # Check system ecosystem default
                if system_ecosystem and system_ecosystem.default_embedding_model:
                    if ':' in system_ecosystem.default_embedding_model:
                        provider, model = system_ecosystem.default_embedding_model.split(':', 1)
                        return {"provider": provider, "model": model}
                    return {"provider": "default", "model": system_ecosystem.default_embedding_model}
            
            elif capability == 'text_generation':
                # Check for default_chat_model or default_llm_provider
                if ecosystem and ecosystem.settings:
                    if 'default_chat_model' in ecosystem.settings:
                        return {"provider": "default", "model": ecosystem.settings['default_chat_model']}
                    elif 'default_llm_provider' in ecosystem.settings:
                        return {"provider": ecosystem.settings['default_llm_provider'], "model": "default"}
                
                # Check system ecosystem
                if system_ecosystem and system_ecosystem.settings:
                    if 'default_chat_model' in system_ecosystem.settings:
                        return {"provider": "default", "model": system_ecosystem.settings['default_chat_model']}
                    elif 'default_llm_provider' in system_ecosystem.settings:
                        return {"provider": system_ecosystem.settings['default_llm_provider'], "model": "default"}
            
            elif capability == 'reasoning':
                # Check for default_reasoning_model
                if ecosystem and ecosystem.settings:
                    if 'default_reasoning_model' in ecosystem.settings:
                        return {"provider": "default", "model": ecosystem.settings['default_reasoning_model']}
                
                # Check system ecosystem
                if system_ecosystem and system_ecosystem.settings:
                    if 'default_reasoning_model' in system_ecosystem.settings:
                        return {"provider": "default", "model": system_ecosystem.settings['default_reasoning_model']}
            
            # 4. No configuration found
            return None
            
        except Exception as e:
            logger.error(f"Error getting default model config for ecosystem {ecosystem_id}, capability {capability}: {e}")
            return None
    
    def set_system_prompt(self, ecosystem_id: int, prompt: str) -> bool:
        """Set the system prompt for an ecosystem."""
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem:
            ecosystem.system_prompt = prompt
            self.db.commit()
            return True
        return False
    
    def set_ecosystem_prompt(self, ecosystem_id: int, prompt: str) -> bool:
        """Set the ecosystem prompt for an ecosystem."""
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem:
            ecosystem.ecosystem_prompt = prompt
            self.db.commit()
            return True
        return False
    
    def set_tool_config(self, ecosystem_id: int, tool_name: str, config: Dict[str, Any]) -> bool:
        """Set tool configuration for an ecosystem."""
        tool_config = self.db.query(EcosystemToolConfig).filter(
            EcosystemToolConfig.ecosystem_id == ecosystem_id,
            EcosystemToolConfig.tool_name == tool_name
        ).first()
        
        if not tool_config:
            tool_config = EcosystemToolConfig(
                ecosystem_id=ecosystem_id,
                tool_name=tool_name
            )
            self.db.add(tool_config)
        
        # Update fields
        for key, value in config.items():
            if hasattr(tool_config, key):
                setattr(tool_config, key, value)
        
        self.db.commit()
        return True
    
    def set_api_key(self, ecosystem_id: int, provider: str, api_key: str) -> bool:
        """Set API key for a provider in an ecosystem."""
        existing_key = self.db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id,
            EcosystemAPIKey.provider == provider
        ).first()
        
        if existing_key:
            existing_key.api_key = api_key
        else:
            new_key = EcosystemAPIKey(
                ecosystem_id=ecosystem_id,
                provider=provider,
                api_key=api_key,
                is_active=True
            )
            self.db.add(new_key)
        
        self.db.commit()
        return True
    
    def set_setting(self, ecosystem_id: int, setting_name: str, value: Any) -> bool:
        """Set a general setting in ecosystems.settings JSON field."""
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem:
            if not ecosystem.settings:
                ecosystem.settings = {}
            ecosystem.settings[setting_name] = value
            self.db.commit()
            return True
        return False
    
    def get_inheritance_chain(self, ecosystem_id: int, setting_type: str, setting_name: str) -> List[Dict[str, Any]]:
        """Get the inheritance chain for a setting."""
        chain = []
        
        # Check ecosystem-specific override
        if setting_type == "system_prompt":
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.system_prompt:
                chain.append({
                    'level': 'ecosystem',
                    'ecosystem_id': ecosystem_id,
                    'value': ecosystem.system_prompt,
                    'source': 'ecosystem_override'
                })
        
        elif setting_type == "tool_config":
            tool_config = self.db.query(EcosystemToolConfig).filter(
                EcosystemToolConfig.ecosystem_id == ecosystem_id,
                EcosystemToolConfig.tool_name == setting_name
            ).first()
            if tool_config:
                chain.append({
                    'level': 'ecosystem',
                    'ecosystem_id': ecosystem_id,
                    'value': tool_config,
                    'source': 'ecosystem_override'
                })
        
        # Check system ecosystem (id=1) for defaults
        system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if system_ecosystem:
            if setting_type == "system_prompt" and system_ecosystem.system_prompt:
                chain.append({
                    'level': 'system',
                    'ecosystem_id': 1,
                    'value': system_ecosystem.system_prompt,
                    'source': 'system_default'
                })
            elif setting_type == "tool_config":
                system_tool_config = self.db.query(EcosystemToolConfig).filter(
                    EcosystemToolConfig.ecosystem_id == 1,
                    EcosystemToolConfig.tool_name == setting_name
                ).first()
                if system_tool_config:
                    chain.append({
                        'level': 'system',
                        'ecosystem_id': 1,
                        'value': system_tool_config,
                        'source': 'system_default'
                    })
        
        # Add hardcoded default
        if setting_type == "system_prompt":
            chain.append({
                'level': 'hardcoded',
                'ecosystem_id': None,
                'value': "You are part of an autonomous AI ecosystem.",
                'source': 'hardcoded_default'
            })
        
        return chain
    
    def reset_to_system_default(self, ecosystem_id: int, setting_type: str, setting_name: str) -> bool:
        """Reset a setting to inherit from system defaults."""
        if setting_type == "system_prompt":
            return self.set_system_prompt(ecosystem_id, None)
        elif setting_type == "ecosystem_prompt":
            return self.set_ecosystem_prompt(ecosystem_id, None)
        elif setting_type == "tool_config":
            # Delete the ecosystem-specific tool config to inherit from system
            tool_config = self.db.query(EcosystemToolConfig).filter(
                EcosystemToolConfig.ecosystem_id == ecosystem_id,
                EcosystemToolConfig.tool_name == setting_name
            ).first()
            if tool_config:
                self.db.delete(tool_config)
                self.db.commit()
                return True
        elif setting_type == "api_key":
            # Delete the ecosystem-specific API key to inherit from system
            api_key = self.db.query(EcosystemAPIKey).filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id,
                EcosystemAPIKey.provider == setting_name
            ).first()
            if api_key:
                self.db.delete(api_key)
                self.db.commit()
                return True
        
        return False 
    
    def get_all_settings_for_ecosystem(self, ecosystem_id: int) -> Dict[str, Any]:
        """Get all settings for an ecosystem with cascading fallback."""
        logger.info(f"🔍 get_all_settings_for_ecosystem called with ecosystem_id: {ecosystem_id} (type: {type(ecosystem_id)})")
        try:
            # Get ecosystem-specific settings
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                return {"error": f"Ecosystem {ecosystem_id} not found"}
            
            # Get system ecosystem (id=1) for defaults
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
            if not system_ecosystem:
                return {"error": "System ecosystem (ID 1) not found"}
            
            # Debug: Show what's in system ecosystem settings
            logger.info(f"DEBUG: System ecosystem settings keys: {list(system_ecosystem.settings.keys()) if system_ecosystem.settings else 'None'}")
            if system_ecosystem.settings and "provider_configs" in system_ecosystem.settings:
                logger.info(f"DEBUG: System provider_configs found with {len(system_ecosystem.settings['provider_configs'])} items")
            else:
                logger.warning("DEBUG: No provider_configs in system ecosystem settings")
            
            # Start with system defaults
            all_settings = system_ecosystem.settings or {}
            
            # Override with ecosystem-specific settings
            if ecosystem.settings:
                all_settings.update(ecosystem.settings)
            
            # Add ecosystem-specific fields
            all_settings.update({
                "id": ecosystem.id,
                "name": ecosystem.name,
                "slug": ecosystem.slug,
                "description": ecosystem.description,
                "system_prompt": ecosystem.system_prompt,
                "ecosystem_prompt": ecosystem.ecosystem_prompt,
                "logo_url": ecosystem.logo_url,
                "website_url": ecosystem.website_url,
                "contact_email": ecosystem.contact_email,
                "is_active": ecosystem.is_active,
                "primary_agent_id": ecosystem.primary_agent_id,
                "default_embedding_model": ecosystem.default_embedding_model,
                "default_chunk_size": ecosystem.default_chunk_size,
                "default_chunk_overlap": ecosystem.default_chunk_overlap,
                "default_vector_collection": ecosystem.default_vector_collection,
                "created_at": ecosystem.created_at.isoformat() if ecosystem.created_at else None,
                "updated_at": ecosystem.updated_at.isoformat() if ecosystem.updated_at else None
            })
            
            # Debug: Show final merged settings
            logger.info(f"DEBUG: Final all_settings keys: {list(all_settings.keys())}")
            if "provider_configs" in all_settings:
                logger.info(f"DEBUG: Final provider_configs: {len(all_settings['provider_configs'])} items")
            else:
                logger.warning("DEBUG: No provider_configs in final all_settings")
            
            return all_settings
            
        except Exception as e:
            logger.error(f"Error getting all settings for ecosystem {ecosystem_id}: {e}")
            return {"error": str(e)}
    
    def __enter__(self):
        """Context manager entry."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        if hasattr(self, 'db'):
            self.db.close()
    
    def reset_to_inherited(self, ecosystem_id: int, setting_name: str) -> bool:
        """Reset a setting to its inherited value."""
        try:
            # Get the inherited value from the parent ecosystem
            parent_value = self.get_setting(ecosystem_id, setting_name)
            return self.set_setting(ecosystem_id, setting_name, parent_value)
        except Exception as e:
            logger.error(f"Failed to reset setting {setting_name} to inherited value: {e}")
            return False
    
    def set_ecosystem_override(self, ecosystem_id: int, setting_type: str, setting_name: str, value: Any) -> Dict[str, Any]:
        """Set an ecosystem-specific override for a setting."""
        try:
            success = self.set_setting(ecosystem_id, setting_name, value)
            if success:
                return {"success": True, "message": f"Setting {setting_name} updated successfully"}
            else:
                return {"success": False, "error": "Failed to update setting"}
        except Exception as e:
            logger.error(f"Failed to set ecosystem override: {e}")
            return {"success": False, "error": str(e)}
    
    def get_tool_prompts(self, ecosystem_id: int) -> Dict[str, Dict[str, str]]:
        """Get tool prompts for an ecosystem with cascading fallback."""
        try:
            # Get tool configs for the ecosystem
            tool_configs = self.db.query(EcosystemToolConfig).filter(
                EcosystemToolConfig.ecosystem_id == ecosystem_id
            ).all()
            
            tool_prompts = {}
            for tool_config in tool_configs:
                if tool_config.when_to_use_prompt or tool_config.how_to_use_prompt:
                    tool_prompts[tool_config.tool_name] = {
                        "when_to_use": tool_config.when_to_use_prompt or "",
                        "how_to_use": tool_config.how_to_use_prompt or "",
                        "system_prompt_addition": tool_config.system_prompt_addition or ""
                    }
            
            return tool_prompts
        except Exception as e:
            logger.error(f"Failed to get tool prompts: {e}")
            return {}
    
    def get_tool_prompt(self, ecosystem_id: int, tool_name: str) -> Dict[str, str]:
        """Get tool prompt for a specific tool with cascading fallback."""
        try:
            # 1. Check ecosystem-specific tool config
            tool_config = self.db.query(EcosystemToolConfig).filter(
                EcosystemToolConfig.ecosystem_id == ecosystem_id,
                EcosystemToolConfig.tool_name == tool_name
            ).first()
            
            if tool_config:
                return {
                    'when_to_use': tool_config.when_to_use_prompt or "",
                    'how_to_use': tool_config.how_to_use_prompt or "",
                    'system_prompt_addition': tool_config.system_prompt_addition or ""
                }
            
            # 2. Check system ecosystem (id=1) for default
            system_tool_config = self.db.query(EcosystemToolConfig).filter(
                EcosystemToolConfig.ecosystem_id == 1,
                EcosystemToolConfig.tool_name == tool_name
            ).first()
            
            if system_tool_config:
                return {
                    'when_to_use': system_tool_config.when_to_use_prompt or "",
                    'how_to_use': system_tool_config.how_to_use_prompt or "",
                    'system_prompt_addition': system_tool_config.system_prompt_addition or ""
                }
            
            # 3. Check ToolRegistry for hardcoded defaults
            from modules.models import ToolRegistry
            system_tool = self.db.query(ToolRegistry).filter(
                ToolRegistry.tool_id == tool_name
            ).first()
            
            if system_tool:
                return {
                    'when_to_use': system_tool.default_when_to_use_prompt or "",
                    'how_to_use': system_tool.default_how_to_use_prompt or "",
                    'system_prompt_addition': system_tool.default_system_prompt_addition or ""
                }
            
            # 4. Ultimate fallback - empty prompts
            return {
                'when_to_use': "",
                'how_to_use': "",
                'system_prompt_addition': ""
            }
            
        except Exception as e:
            logger.error(f"Failed to get tool prompt for {tool_name}: {e}")
            return {
                'when_to_use': "",
                'how_to_use': "",
                'system_prompt_addition': ""
            } 
```

### modules\ecosystem_api_keys.py
**Size:** 18135 bytes | **Lines:** 357 | **Modified:** 2025-09-08T09:52:39.153589

```
"""
Ecosystem API Key Management
Handles storing and retrieving API keys per ecosystem with provider-specific configurations.
"""

import logging
from typing import Optional, Dict, Any, List
from sqlalchemy.orm import Session
from modules.models import EcosystemAPIKey, Ecosystem
from modules.encryption import encrypt_api_key, decrypt_api_key
from modules.providers.registry import provider_registry

logger = logging.getLogger(__name__)

class EcosystemAPIKeyManager:
    """Manages API keys stored per ecosystem with provider-specific configurations."""
    
    @staticmethod
    def get_api_key(db: Session, ecosystem_id: int, provider: str) -> Optional[str]:
        """Get decrypted API key for a specific ecosystem and provider."""
        try:
            # Validate provider is supported
            if not provider_registry.is_provider_available(provider):
                logger.warning(f"Provider {provider} is not supported")
                return None
            
            # Get the API key from the database
            api_key_record = db.query(EcosystemAPIKey).filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id,
                EcosystemAPIKey.provider == provider,
                EcosystemAPIKey.is_active == True
            ).first()
            
            if not api_key_record:
                logger.warning(f"No API key found for ecosystem {ecosystem_id} and provider {provider}")
                return None
            
            # Decrypt the API key
            try:
                decrypted_key = decrypt_api_key(api_key_record.api_key)
                logger.info(f"Successfully retrieved API key for ecosystem {ecosystem_id} and provider {provider}")
                return decrypted_key
            except Exception as e:
                logger.error(f"Failed to decrypt API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
                return None
                
        except Exception as e:
            logger.error(f"Error retrieving API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
            return None

    @staticmethod
    def get_api_key_record(db: Session, ecosystem_id: int, provider: str) -> Optional[EcosystemAPIKey]:
        """Get the full API key record for a specific ecosystem and provider."""
        try:
            # Validate provider is supported
            if not provider_registry.is_provider_available(provider):
                logger.warning(f"Provider {provider} is not supported")
                return None
            
            # Get the API key record from the database
            api_key_record = db.query(EcosystemAPIKey).filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id,
                EcosystemAPIKey.provider == provider,
                EcosystemAPIKey.is_active == True
            ).first()
            
            if not api_key_record:
                logger.warning(f"No API key record found for ecosystem {ecosystem_id} and provider {provider}")
                return None
            
            logger.info(f"Successfully retrieved API key record for ecosystem {ecosystem_id} and provider {provider}")
            return api_key_record
                
        except Exception as e:
            logger.error(f"Error retrieving API key record for ecosystem {ecosystem_id} and provider {provider}: {e}")
            return None
    
    @staticmethod
    def set_api_key(db: Session, ecosystem_id: int, provider: str, api_key: str, 
                   custom_endpoint: Optional[str] = None, custom_config: Optional[Dict[str, Any]] = None) -> bool:
        """Set encrypted API key for a specific ecosystem and provider with optional custom configuration."""
        try:
            # Validate provider is supported
            if not provider_registry.is_provider_available(provider):
                logger.error(f"Provider {provider} is not supported")
                return False
            
            # Validate API key format if provider requires it
            provider_config = provider_registry.get_provider_config(provider, ecosystem_id)
            if provider_config and provider_config.get("api_key_required", True) and not api_key:
                logger.error(f"API key is required for provider {provider}")
                return False
            
            # Encrypt the API key
            encrypted_key = encrypt_api_key(api_key) if api_key else ""
            
            # Check if an API key already exists for this ecosystem/provider
            existing_record = db.query(EcosystemAPIKey).filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id,
                EcosystemAPIKey.provider == provider
            ).first()
            
            if existing_record:
                # Update existing record
                existing_record.api_key = encrypted_key
                existing_record.is_active = True
                existing_record.custom_endpoint = custom_endpoint
                existing_record.custom_config = custom_config or {}
                logger.info(f"Updated API key for ecosystem {ecosystem_id} and provider {provider}")
            else:
                # Create new record
                new_record = EcosystemAPIKey(
                    ecosystem_id=ecosystem_id,
                    provider=provider,
                    api_key=encrypted_key,
                    is_active=True,
                    custom_endpoint=custom_endpoint,
                    custom_config=custom_config or {}
                )
                db.add(new_record)
                logger.info(f"Created new API key for ecosystem {ecosystem_id} and provider {provider}")
            
            db.commit()
            return True
            
        except Exception as e:
            logger.error(f"Error setting API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
            db.rollback()
            return False
    
    @staticmethod
    def delete_api_key(db: Session, ecosystem_id: int, provider: str) -> bool:
        """Delete API key for a specific ecosystem and provider."""
        try:
            api_key_record = db.query(EcosystemAPIKey).filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id,
                EcosystemAPIKey.provider == provider
            ).first()
            
            if api_key_record:
                db.delete(api_key_record)
                db.commit()
                logger.info(f"Deleted API key for ecosystem {ecosystem_id} and provider {provider}")
                return True
            else:
                logger.warning(f"No API key found to delete for ecosystem {ecosystem_id} and provider {provider}")
                return False
                
        except Exception as e:
            logger.error(f"Error deleting API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
            db.rollback()
            return False
    
    @staticmethod
    def get_ecosystem_api_keys(db: Session, ecosystem_id: int) -> Dict[str, Dict[str, Any]]:
        """Get all API keys for an ecosystem with provider information."""
        logger.info(f"🔍 get_ecosystem_api_keys called with ecosystem_id: {ecosystem_id} (type: {type(ecosystem_id)})")
        try:
            api_keys = db.query(EcosystemAPIKey).filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id,
                EcosystemAPIKey.is_active == True
            ).all()
            
            logger.info(f"🔍 Found {len(api_keys)} API keys for ecosystem {ecosystem_id}")
            for api_key in api_keys:
                logger.info(f"🔍 API Key: provider={api_key.provider}, ecosystem_id={api_key.ecosystem_id}, active={api_key.is_active}")
            
            result = {}
            for api_key in api_keys:
                logger.info(f"🔍 Processing API key for provider: {api_key.provider}")
                provider_config = provider_registry.get_provider_config(api_key.provider)
                logger.info(f"🔍 Provider config for {api_key.provider}: {provider_config}")
                logger.info(f"🔍 About to call get_provider_capabilities with ecosystem_id: {ecosystem_id}, provider: {api_key.provider}")
                capabilities = provider_registry.get_provider_capabilities(ecosystem_id, api_key.provider)
                logger.info(f"🔍 Capabilities for {api_key.provider}: {capabilities}")
                
                result[api_key.provider] = {
                    "has_api_key": True,
                    "is_active": api_key.is_active,
                    "custom_endpoint": api_key.custom_endpoint,
                    "custom_config": api_key.custom_config or {},
                    "provider_info": {
                        "display_name": provider_config.get("display_name", api_key.provider.title()) if provider_config else api_key.provider.title(),
                        "provider_type": provider_config.get("provider_type", "unknown") if provider_config else "unknown",
                        "capabilities": capabilities
                    }
                }
            
            # Add supported providers that don't have API keys
            logger.info(f"🔍 Adding supported providers without API keys...")
            registered_providers = provider_registry.get_registered_providers()
            logger.info(f"🔍 Registered providers: {registered_providers}")
            
            for provider_name in registered_providers:
                if provider_name not in result:
                    logger.info(f"🔍 Adding provider without API key: {provider_name}")
                    provider_config = provider_registry.get_provider_config(provider_name)
                    logger.info(f"🔍 Provider config for {provider_name}: {provider_config}")
                    capabilities = provider_registry.get_provider_capabilities(ecosystem_id, provider_name)
                    logger.info(f"🔍 Capabilities for {provider_name}: {capabilities}")
                    
                    result[provider_name] = {
                        "has_api_key": False,
                        "is_active": False,
                        "custom_endpoint": None,
                        "custom_config": {},
                        "provider_info": {
                            "display_name": provider_config.get("display_name", provider_name.title()) if provider_config else provider_name.title(),
                            "provider_type": provider_config.get("provider_type", "unknown") if provider_config else "unknown",
                            "capabilities": capabilities
                        }
                    }
            
            # Add model counts from settings
            try:
                # Skip model count loading for now - function signature has changed
                # from modules.api.settings import get_settings
                # from modules.models import User
                # user = db.query(User).first()
                # if user:
                #     settings = get_settings(user)
                #     for provider_name in result:
                #         model_count = len(settings.available_models.get(provider_name, []))
                #         result[provider_name]["model_count"] = model_count
                pass
            except Exception as e:
                logger.warning(f"Could not load model counts: {e}")
                # Set default model count of 0 if we can't load them
                for provider_name in result:
                    result[provider_name]["model_count"] = 0
            
            logger.info(f"🔍 Final result: {result}")
            return result
            
        except Exception as e:
            logger.error(f"Error getting ecosystem API keys for ecosystem {ecosystem_id}: {e}")
            return {}
    
    @staticmethod
    def has_api_key(db: Session, ecosystem_id: int, provider: str) -> bool:
        """Check if ecosystem has an API key for a specific provider."""
        try:
            api_key_record = db.query(EcosystemAPIKey).filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id,
                EcosystemAPIKey.provider == provider,
                EcosystemAPIKey.is_active == True
            ).first()
            
            return api_key_record is not None
            
        except Exception as e:
            logger.error(f"Error checking API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
            return False
    
    @staticmethod
    def validate_api_key(provider: str, api_key: str) -> Dict[str, Any]:
        """Validate an API key for a specific provider."""
        try:
            # Basic validation
            if not api_key or not api_key.strip():
                return {"valid": False, "error": "API key is empty"}
            
            # Provider-specific validation - use ecosystem 1 as default
            provider_config = provider_registry.get_provider_config(provider, 1)
            if not provider_config:
                return {"valid": False, "error": f"Provider {provider} is not supported"}
            
            # Add provider-specific validation logic here
            # For now, just check if it's not empty
            return {"valid": True, "provider": provider, "capabilities": provider_registry.get_provider_capabilities(1, provider)}
            
        except Exception as e:
            logger.error(f"Error validating API key for provider {provider}: {e}")
            return {"valid": False, "error": str(e)}
    
    @staticmethod
    def get_provider_configuration(provider: str) -> Dict[str, Any]:
        """Get provider configuration and requirements."""
        # Use ecosystem 1 as default for provider configuration
        provider_config = provider_registry.get_provider_config(provider, 1)
        if not provider_config:
            return {}
        
        return {
            "name": provider_config.get("name", provider),
            "display_name": provider_config.get("display_name", provider),
            "provider_type": provider_config.get("provider_type", "unknown"),
            "base_url": provider_config.get("config_data", {}).get("base_url", ""),
            "api_key_required": provider_config.get("api_key_required", True),
            "capabilities": provider_registry.get_provider_capabilities(1, provider),
            "pricing": provider_config.get("pricing", {}),
            "rate_limits": provider_config.get("rate_limits", {})
        }

    @staticmethod
    def get_provider_full_configuration(db: Session, ecosystem_id: int, provider: str) -> Dict[str, Any]:
        """Get full provider configuration including API key (masked) and custom settings."""
        logger.info(f"🔍 ECOSYSTEM: get_provider_full_configuration called with ecosystem_id: {ecosystem_id}, provider: {provider}")
        
        try:
            # Get provider config from registry
            logger.info(f"🔍 ECOSYSTEM: About to call provider_registry.get_provider_config({provider}, {ecosystem_id})")
            provider_config = provider_registry.get_provider_config(provider, ecosystem_id)
            logger.info(f"🔍 ECOSYSTEM: provider_config result: {provider_config}")
            
            if not provider_config:
                logger.warning(f"🔍 ECOSYSTEM: Provider {provider} not found in registry for ecosystem {ecosystem_id}")
                return {}
            
            # Get current API key record
            logger.info(f"🔍 ECOSYSTEM: About to query database for API key record")
            api_key_record = db.query(EcosystemAPIKey).filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id,
                EcosystemAPIKey.provider == provider,
                EcosystemAPIKey.is_active == True
            ).first()
            logger.info(f"🔍 ECOSYSTEM: API key record found: {api_key_record is not None}")
            
            # Get capabilities
            logger.info(f"🔍 ECOSYSTEM: About to call provider_registry.get_provider_capabilities({ecosystem_id}, {provider})")
            capabilities = provider_registry.get_provider_capabilities(ecosystem_id, provider)
            logger.info(f"🔍 ECOSYSTEM: capabilities result: {capabilities}")
            
            # Safely handle API key masking
            api_key_masked = None
            if api_key_record and api_key_record.api_key:
                try:
                    api_key_masked = "••••••••" + api_key_record.api_key[-4:]
                except (AttributeError, IndexError):
                    api_key_masked = "••••••••••••"
            
            result = {
                "name": provider,
                "display_name": provider_config.get("display_name", provider.title()),
                "provider_type": provider_config.get("provider_type", "unknown"),
                "base_url": provider_config.get("config_data", {}).get("base_url", ""),
                "api_key_required": provider_config.get("api_key_required", True),
                "capabilities": capabilities,
                "pricing": provider_config.get("pricing", {}),
                "rate_limits": provider_config.get("rate_limits", {}),
                "has_api_key": api_key_record is not None,
                "api_key_masked": api_key_masked,
                "custom_endpoint": api_key_record.custom_endpoint if api_key_record else None,
                "custom_config": api_key_record.custom_config if api_key_record else {}
            }
            
            logger.info(f"🔍 ECOSYSTEM: Successfully built full config for {provider}: {result}")
            return result
            
        except Exception as e:
            logger.error(f"🔍 ECOSYSTEM: Error getting full provider configuration for {provider}: {e}")
            import traceback
            logger.error(f"🔍 ECOSYSTEM: Full traceback: {traceback.format_exc()}")
            return {}

# Global instance
ecosystem_api_key_manager = EcosystemAPIKeyManager() 
```

### modules\providers\factory.py
**Size:** 14455 bytes | **Lines:** 368 | **Modified:** 2025-09-10T09:58:07.301353

```
# modules/providers/factory.py
from typing import Dict, Any, Optional
from modules.providers.base import BaseLLMClient
from modules.ecosystem_api_keys import ecosystem_api_key_manager
from modules.providers.registry import provider_registry

def get_llm_client(provider: str, cfg: Dict[str, Any], ecosystem_id: int = 1, agent_id: Optional[int] = None, use_litellm: bool = True) -> BaseLLMClient:
    """
    Dynamically create LLM client using ecosystem API keys and provider registry.
    Defaults to ecosystem 1 (admin ecosystem) for system operations.
    """
    # Check if provider should use LiteLLM (unless explicitly disabled)
    if use_litellm and _should_use_litellm(provider):
        return _create_litellm_client(provider, cfg, ecosystem_id, agent_id)
    
    # Get provider configuration from registry
    provider_config = provider_registry.get_provider_config(provider)
    if not provider_config:
        raise ValueError(f"Provider {provider} is not supported")
    
    # Normalize cfg structure to handle both formats
    if 'providers_config' not in cfg and 'provider_configs' in cfg:
        # Convert from get_all_settings_for_ecosystem format to expected format
        cfg = {
            'providers_config': {
                pname: {
                    'enabled': pconf.get('is_enabled', True),
                    'endpoint': pconf.get('config_data', {}).get('base_url')
                }
                for pname, pconf in cfg.get('provider_configs', {}).items()
            },
            'providers': cfg.get('provider_configs', {})
        }
    
    # Get provider-specific configuration from settings
    pconf = cfg.get("providers_config", {}).get(provider, {})
    
    # Debug logging for endpoint resolution
    import logging
    logger = logging.getLogger(__name__)
    logger.info("=== FACTORY ENDPOINT RESOLUTION DEBUG ===")
    logger.info("Provider: %s", provider)
    logger.info("Full cfg: %s", cfg)
    logger.info("providers_config: %s", cfg.get("providers_config", {}))
    logger.info("pconf: %s", pconf)
    
    # Check if provider is disabled
    if pconf and not pconf.get("enabled", True):
        raise RuntimeError(f"Provider {provider} is disabled in settings.")

    # Get API key from ecosystem
    from modules.database import SessionLocal, EcosystemAPIKey
    db = SessionLocal()
    try:
        api_key = ecosystem_api_key_manager.get_api_key(db, ecosystem_id, provider)
        
        # Get custom configuration if available
        api_key_record = db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id,
            EcosystemAPIKey.provider == provider,
            EcosystemAPIKey.is_active == True
        ).first()
        
        custom_endpoint = api_key_record.custom_endpoint if api_key_record else None
        custom_config = api_key_record.custom_config if api_key_record else {}
        
    finally:
        db.close()

    # Use custom endpoint if provided, otherwise use provider config
    # Handle both old and new provider config structures
    if hasattr(provider_config, 'base_url'):
        # Old structure with direct base_url attribute
        default_endpoint = provider_config.base_url
    elif isinstance(provider_config, dict) and 'config_data' in provider_config:
        # New structure with config_data dict
        default_endpoint = provider_config.get('config_data', {}).get('base_url')
    else:
        # Fallback to None
        default_endpoint = None
    
    endpoint = custom_endpoint or pconf.get("endpoint") or default_endpoint
    
    logger.info("custom_endpoint: %s", custom_endpoint)
    logger.info("pconf.get('endpoint'): %s", pconf.get("endpoint"))
    logger.info("default_endpoint: %s", default_endpoint)
    logger.info("Final resolved endpoint: %s", endpoint)
    logger.info("=== FACTORY ENDPOINT RESOLUTION COMPLETE ===")
    
    # Get model configuration
    pc = cfg["providers"].get(provider, {})
    chat_model = pc.get("chat_model")
    embedding_model = pc.get("embedding_model")
    reasoning_model = pc.get("reasoning_model")
    
    # Create client based on provider
    if provider == "openai":
        from modules.providers.openai import Client as OpenAIClient
        return OpenAIClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "anthropic":
        from modules.providers.anthropic import Client as AnthropicClient
        return AnthropicClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "gemini":
        from modules.providers.gemini_direct import Client as GeminiClient
        return GeminiClient(
            api_key=api_key
        )

    elif provider == "huggingface":
        from modules.providers.huggingface import Client as HuggingFaceClient
        return HuggingFaceClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "openrouter":
        from modules.providers.openrouter import Client as OpenRouterClient
        return OpenRouterClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "mistral":
        from modules.providers.mistral import Client as MistralClient
        return MistralClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "ollama":
        from modules.providers.ollama import Client as OllamaClient
        models_path = cfg.get("local_dev", {}).get("models_path")
        return OllamaClient(
            endpoint=endpoint, 
            models_path=models_path
        )

    elif provider == "huggingface":
        from modules.providers.huggingface import Client as HuggingFaceClient
        return HuggingFaceClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "openrouter":
        from modules.providers.openrouter import Client as OpenRouterClient
        return OpenRouterClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "deepseek":
        from modules.providers.deepseek import Client as DeepSeekClient
        return DeepSeekClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "mistral":
        from modules.providers.mistral import Client as MistralClient
        return MistralClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "cohere":
        from modules.providers.cohere import Client as CohereClient
        return CohereClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "together":
        from modules.providers.together import Client as TogetherClient
        return TogetherClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "perplexity":
        from modules.providers.perplexity import Client as PerplexityClient
        return PerplexityClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "groq":
        from modules.providers.groq import Client as GroqClient
        return GroqClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    else:
        raise ValueError(f"Unknown LLM provider: {provider}")

def get_available_providers(ecosystem_id: int = 1) -> Dict[str, Dict[str, Any]]:
    """Get all available providers with their configuration and API key status."""
    import logging
    logger = logging.getLogger(__name__)
    logger.info(f"🔍 get_available_providers called with ecosystem_id: {ecosystem_id} (type: {type(ecosystem_id)})")
    
    from modules.database import SessionLocal
    db = SessionLocal()
    try:
        result = ecosystem_api_key_manager.get_ecosystem_api_keys(db, ecosystem_id)
        logger.info(f"🔍 get_available_providers result: {result}")
        return result
    finally:
        db.close()

def validate_provider_setup(provider: str, ecosystem_id: int = 1) -> Dict[str, Any]:
    """Validate if a provider is properly configured for an ecosystem."""
    from modules.database import SessionLocal, EcosystemAPIKey
    import requests
    
    db = SessionLocal()
    try:
        has_key = ecosystem_api_key_manager.has_api_key(db, ecosystem_id, provider)
        provider_config = provider_registry.get_provider_config(provider)
        
        # Special handling for Ollama - check if local server is accessible
        if provider == "ollama":
            # Get the configured endpoint from provider config
            if hasattr(provider_config, 'base_url'):
                # Old structure with direct base_url attribute
                endpoint = provider_config.base_url
            elif isinstance(provider_config, dict) and 'config_data' in provider_config:
                # New structure with config_data dict
                endpoint = provider_config.get('config_data', {}).get('base_url')
            else:
                # No endpoint configured - this should fail
                return {
                    "provider": provider,
                    "has_api_key": True,  # Ollama doesn't need API key
                    "is_supported": provider_config is not None,
                    "is_accessible": False,
                    "endpoint": None,
                    "models_count": 0,
                    "config": provider_config.__dict__ if provider_config else None,
                    "capabilities": provider_registry.get_provider_capabilities(ecosystem_id, provider) if provider_config else {},
                    "error": "No endpoint configured for Ollama provider"
                }
            
            # Test if Ollama server is accessible
            try:
                response = requests.get(f"{endpoint}/api/tags", timeout=5)
                is_accessible = response.status_code == 200
                models_count = len(response.json().get("models", [])) if is_accessible else 0
            except:
                is_accessible = False
                models_count = 0
            
            return {
                "provider": provider,
                "has_api_key": True,  # Ollama doesn't need API key
                "is_supported": provider_config is not None,
                "is_accessible": is_accessible,
                "endpoint": endpoint,
                "models_count": models_count,
                "config": provider_config.__dict__ if provider_config else None,
                "capabilities": provider_registry.get_provider_capabilities(ecosystem_id, provider) if provider_config else {}
            }
        else:
            return {
                "provider": provider,
                "has_api_key": has_key,
                "is_supported": provider_config is not None,
                "config": provider_config.__dict__ if provider_config else None,
                "capabilities": provider_registry.get_provider_capabilities(ecosystem_id, provider) if provider_config else {}
            }
    finally:
        db.close()


def _should_use_litellm(provider: str) -> bool:
    """Determine if provider should use LiteLLM."""
    # Use LiteLLM for these providers
    litellm_providers = {
        "openai", "anthropic", "gemini", "ollama", 
        "openrouter", "huggingface", "mistral", "cohere",
        "together", "perplexity", "groq", "deepseek"
    }
    return provider in litellm_providers


def _create_litellm_client(provider: str, cfg: Dict[str, Any], ecosystem_id: int, agent_id: Optional[int] = None) -> BaseLLMClient:
    """Create LiteLLM-based client using the new unified architecture."""
    try:
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider
        
        # Create LiteLLM unified provider
        return LiteLLMUnifiedProvider(
            provider=provider,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            **cfg
        )
    except ImportError as e:
        raise ImportError(f"LiteLLM is required for {provider} provider: {e}")
    except Exception as e:
        raise RuntimeError(f"Failed to create LiteLLM client for {provider}: {e}")


def _extract_model_from_config(provider: str, cfg: Dict[str, Any]) -> str:
    """Extract model name from configuration - now handled by ModelResolver."""
    # This method is no longer needed as ModelResolver handles model resolution
    # But we keep it for backward compatibility
    providers = cfg.get("providers", {})
    provider_config = providers.get(provider, {})
    
    # Try different model keys
    model = (provider_config.get("chat_model") or 
             provider_config.get("embedding_model") or 
             provider_config.get("reasoning_model"))
    
    if not model:
        # Let the ModelResolver handle this
        return None
    
    return model

```

### modules\providers\registry.py
**Size:** 11778 bytes | **Lines:** 243 | **Modified:** 2025-09-11T21:58:55.858211

```
"""
Provider Registry
Manages dynamic loading and registration of LLM providers.
"""

import logging
import importlib
from typing import Dict, Any, Optional, List
from modules.providers.capabilities import CapabilityCatalog

logger = logging.getLogger(__name__)

# Global registry of provider entrypoints
_ENTRYPOINTS: Dict[str, str] = {}

# Provider capabilities catalog
_CATALOG = CapabilityCatalog()

def register_provider(provider_name: str, entrypoint: str):
    """Register a provider with its entrypoint."""
    _ENTRYPOINTS[provider_name] = entrypoint
    logger.info(f"Registered provider {provider_name} with entrypoint {entrypoint}")

def get_provider_client(provider: str, **kwargs):
    """Get a provider client instance."""
    if provider not in _ENTRYPOINTS:
        raise ValueError(f"Provider {provider} not found in registry")
    
    entrypoint = _ENTRYPOINTS[provider]
    
    try:
        # Dynamic import of the provider module
        module_name, class_name = entrypoint.rsplit(":", 1)
        module = importlib.import_module(module_name, fromlist=[class_name])
        client_class = getattr(module, class_name)
        
        # Create client instance
        client = client_class(**kwargs)
        return client
        
    except Exception as e:
        logger.error(f"Failed to create client for provider {provider}: {e}")
        raise

def get_capabilities(provider: str, model: str) -> Optional[Dict[str, Any]]:
    """Get capabilities for a provider/model combination."""
    return _CATALOG.find(provider, model)

def get_provider_capabilities(ecosystem_id: int, provider: str) -> Dict[str, Any]:
    """Get provider capabilities for specific ecosystem using cascading config."""
    logger.info(f"🔍 get_provider_capabilities called with ecosystem_id: {ecosystem_id} (type: {type(ecosystem_id)}), provider: {provider} (type: {type(provider)})")
    try:
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        logger.info(f"🔍 About to call get_all_settings_for_ecosystem with ecosystem_id: {ecosystem_id}")
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        provider_configs = ecosystem_settings.get("provider_configs", {})
        
        if provider in provider_configs:
            provider_config = provider_configs[provider]
            # Extract capabilities from provider config (dynamic, not hardcoded)
            capabilities = provider_config.get("capabilities", {})
            return {
                "supports_streaming": capabilities.get("supports_streaming", True),
                "supports_embeddings": capabilities.get("supports_embeddings", True),
                "supports_vision": capabilities.get("supports_vision", False),
                "supports_function_calling": capabilities.get("supports_function_calling", False),
                "supports_tool_calling": capabilities.get("supports_tool_calling", False),
                "supports_audio": capabilities.get("supports_audio", False),
                "supports_tts": capabilities.get("supports_tts", False),
                "supports_stt": capabilities.get("supports_stt", False),
                "text_to_speech": capabilities.get("text_to_speech", False),
                "speech_to_text": capabilities.get("speech_to_text", False),
                "audio_generation": capabilities.get("audio_generation", False),
                "audio_transcription": capabilities.get("audio_transcription", False),
            }
        return {}
    except Exception as e:
        logger.warning(f"Failed to get provider capabilities for {provider} in ecosystem {ecosystem_id}: {e}")
        return {}

def get_ecosystem_capabilities(ecosystem_id: int, provider: str, model: str) -> Optional[Dict[str, Any]]:
    """Get capabilities for specific ecosystem/provider/model."""
    from modules.providers.capabilities import get_ecosystem_capabilities as get_eco_caps
    return get_eco_caps(ecosystem_id, provider, model)

def list_available_providers(ecosystem_id: int = 1) -> List[str]:
    """List available providers for specific ecosystem using cascading config."""
    try:
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        provider_configs = ecosystem_settings.get("provider_configs", {})
        
        # Return only enabled providers for this ecosystem
        return [
            provider_name for provider_name, config in provider_configs.items()
            if config.get("is_enabled", True)
        ]
    except Exception as e:
        logger.warning(f"Failed to list available providers for ecosystem {ecosystem_id}: {e}")
        return []

def validate_provider_config(provider: str, model: str, **kwargs) -> bool:
    """Validate provider configuration."""
    capabilities = get_capabilities(provider, model)
    if not capabilities:
        return False
    
    # Validate required parameters
    required_params = capabilities.get("required_params", [])
    for param in required_params:
        if param not in kwargs:
            return False
    
    return True

def get_provider_config(provider: str, ecosystem_id: int = 1) -> Optional[Dict[str, Any]]:
    """Get provider configuration for specific ecosystem using cascading config."""
    logger.info(f"🔍 get_provider_config called with provider: {provider} (type: {type(provider)}), ecosystem_id: {ecosystem_id} (type: {type(ecosystem_id)})")
    try:
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        logger.info(f"🔍 About to call get_all_settings_for_ecosystem with ecosystem_id: {ecosystem_id}")
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        provider_configs = ecosystem_settings.get("provider_configs", {})
        return provider_configs.get(provider)
    except Exception as e:
        logger.warning(f"Failed to get provider config for {provider} in ecosystem {ecosystem_id}: {e}")
        return None

def get_provider_entrypoint(provider: str) -> Optional[str]:
    """Get the entrypoint for a provider."""
    return _ENTRYPOINTS.get(provider)

def is_provider_available(provider: str) -> bool:
    """Check if a provider is available from cascading config instead of empty _ENTRYPOINTS."""
    logger.info(f"🔍 is_provider_available called with provider: {provider} (type: {type(provider)})")
    try:
        # Check if provider is available in cascading config
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        logger.info(f"🔍 About to call get_all_settings_for_ecosystem with ecosystem_id: 1")
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(1)  # Use ecosystem 1 as default
        provider_configs = ecosystem_settings.get("provider_configs", {})
        
        is_available = provider in provider_configs
        logger.info(f"🔍 is_provider_available({provider}) returning: {is_available}")
        return is_available
    except Exception as e:
        logger.warning(f"Failed to check provider availability from cascading config: {e}")
        # Fallback to _ENTRYPOINTS (which is empty)
    return provider in _ENTRYPOINTS

def get_registered_providers() -> List[str]:
    """Get list of registered provider names from cascading config instead of empty _ENTRYPOINTS."""
    logger.info(f"🔍 get_registered_providers called")
    
    try:
        # Get providers from cascading config instead of empty _ENTRYPOINTS
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        logger.info(f"🔍 About to call get_all_settings_for_ecosystem with ecosystem_id: 1")
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(1)  # Use ecosystem 1 as default
        provider_configs = ecosystem_settings.get("provider_configs", {})
        
        result = list(provider_configs.keys())
        logger.info(f"🔍 get_registered_providers returning from cascading config: {result}")
        return result
    except Exception as e:
        logger.warning(f"Failed to get providers from cascading config: {e}")
        # Fallback to _ENTRYPOINTS (which is empty)
        result = list(_ENTRYPOINTS.keys())
        logger.info(f"🔍 get_registered_providers fallback to _ENTRYPOINTS: {result}")
        return result

def get_entrypoints() -> Dict[str, str]:
    """Get the current entrypoints dictionary."""
    return _ENTRYPOINTS.copy()

# Create a provider registry instance for compatibility
import logging
logger = logging.getLogger(__name__)
logger.info(f"🔍 Creating provider_registry with _ENTRYPOINTS: {_ENTRYPOINTS}")

# Create a simple object with the functions bound as static methods
class ProviderRegistry:
    @staticmethod
    def get_provider_client(provider: str, **kwargs):
        from modules.providers.factory import get_provider_client as factory_get_provider_client
        return factory_get_provider_client(provider, **kwargs)
    
    @staticmethod
    def get_capabilities(provider: str, model: str):
        from modules.providers.registry import get_capabilities as registry_get_capabilities
        return registry_get_capabilities(provider, model)
    
    @staticmethod
    def get_provider_capabilities(ecosystem_id: int, provider: str):
        from modules.providers.registry import get_provider_capabilities as registry_get_provider_capabilities
        return registry_get_provider_capabilities(ecosystem_id, provider)
    
    @staticmethod
    def get_ecosystem_capabilities(ecosystem_id: int, provider: str, model: str):
        from modules.providers.registry import get_ecosystem_capabilities as registry_get_ecosystem_capabilities
        return registry_get_ecosystem_capabilities(ecosystem_id, provider, model)
    
    @staticmethod
    def list_available_providers(ecosystem_id: int = 1):
        from modules.providers.registry import list_available_providers as registry_list_available_providers
        return registry_list_available_providers(ecosystem_id)
    
    @staticmethod
    def validate_provider_config(provider: str, model: str, **kwargs):
        from modules.providers.registry import validate_provider_config as registry_validate_provider_config
        return registry_validate_provider_config(provider, model, **kwargs)
    
    @staticmethod
    def get_provider_config(provider: str, ecosystem_id: int = 1):
        from modules.providers.registry import get_provider_config as registry_get_provider_config
        return registry_get_provider_config(provider, ecosystem_id)
    
    @staticmethod
    def get_provider_entrypoint(provider: str):
        from modules.providers.registry import get_provider_entrypoint as registry_get_provider_entrypoint
        return registry_get_provider_entrypoint(provider)
    
    @staticmethod
    def is_provider_available(provider: str):
        from modules.providers.registry import is_provider_available as registry_is_provider_available
        return registry_is_provider_available(provider)
    
    @staticmethod
    def get_registered_providers():
        from modules.providers.registry import get_registered_providers as registry_get_registered_providers
        return registry_get_registered_providers()
    
    @staticmethod
    def get_entrypoints():
        from modules.providers.registry import get_entrypoints as registry_get_entrypoints
        return registry_get_entrypoints()

provider_registry = ProviderRegistry() 
```

## Database Models

### modules\models.py
**Size:** 75771 bytes | **Lines:** 1590 | **Modified:** 2025-09-11T21:58:59.453706

```
# modules/models.py

from slugify import slugify
from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    Boolean,
    JSON,
    Text,
    
    ForeignKey,
    TIMESTAMP,
    func,
    select,
    event,
    inspect,
    UniqueConstraint,
    DateTime,
    Date,
    BigInteger,
    DECIMAL,
)
from sqlalchemy.orm import synonym, relationship

from modules.base import Base
from datetime import datetime

# OAuth2 models for external integrations

#  User, Ecosystem, and Membership Models 
class Ecosystem(Base):
    __tablename__ = "ecosystems"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, unique=True, nullable=False)
    slug = Column(String, unique=True, nullable=False, index=True)  # Add slug for URL routing
    description = Column(Text, nullable=True)  # Ecosystem description
    system_prompt = Column(Text, nullable=True)  # Global system prompt for all agents
    ecosystem_prompt = Column(Text, nullable=True)  # Default prompt fed to agents in this ecosystem
    logo_url = Column(String, nullable=True)  # URL to ecosystem logo
    website_url = Column(String, nullable=True)  # Ecosystem's website
    contact_email = Column(String, nullable=True)  # Contact email for ecosystem
    settings = Column(JSON, default={}, nullable=True)  # Ecosystem-specific settings
    is_active = Column(Boolean, default=True, nullable=False)  # Whether ecosystem is active
    primary_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    
    # Vector processing defaults (cascades from ecosystem 1)
    default_embedding_model = Column(String(100), nullable=True)
    default_chunk_size = Column(Integer, default=1000)
    default_chunk_overlap = Column(Integer, default=200)
    default_vector_collection = Column(String(100), default='default')
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    users = relationship("UserEcosystemMembership", back_populates="ecosystem")
    agents = relationship("Agent", back_populates="ecosystem", foreign_keys="Agent.ecosystem_id")
    tool_configs = relationship("EcosystemToolConfig", back_populates="ecosystem")
    
    # OAuth2 relationships
    oauth2_clients = relationship("OAuth2Client", back_populates="ecosystem")

class User(Base):
    __tablename__ = "users"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String, unique=True, nullable=False, index=True)
    username = Column(String, unique=True, nullable=False, index=True)  # Unique across all ecosystems
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    hashed_password = Column(String, nullable=True)  # nullable for OAuth/magic link
    is_active = Column(Boolean, default=True, nullable=False)
    is_superuser = Column(Boolean, default=False, nullable=False)
    avatar_url = Column(String, nullable=True)
    bio = Column(Text, nullable=True)
    timezone = Column(String, nullable=True)
    language_preference = Column(String, nullable=True)
    ui_theme = Column(String, nullable=True)
    notification_preferences = Column(JSON, nullable=True)
    privacy_settings = Column(JSON, nullable=True)
    api_key = Column(String, nullable=True)
    last_login_at = Column(TIMESTAMP(timezone=True), nullable=True)
    login_count = Column(Integer, default=0, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    memberships = relationship("UserEcosystemMembership", back_populates="user")
    
    # OAuth2 relationships
    oauth2_authorizations = relationship("OAuth2Authorization", back_populates="user")

class UserEcosystemMembership(Base):
    __tablename__ = "user_ecosystem_memberships"
    __table_args__ = (UniqueConstraint('user_id', 'ecosystem_id', name='uq_user_ecosystem'), {"extend_existing": True})

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    role = Column(String, default="user", nullable=False)  # user, admin, etc.
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    user = relationship("User", back_populates="memberships")
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="users")

#  Agents 
class Agent(Base):
    __tablename__  = "agents"
    __table_args__ = {"extend_existing": True}

    id            = Column(Integer, primary_key=True, autoincrement=True)
    slug          = Column(String, unique=True, index=True, nullable=False)
    name          = Column(String, nullable=False)
    persona       = Column(String, nullable=True)
    instructions  = Column(Text,    nullable=True)  # Renamed from system_prompt
    model         = Column(String,  nullable=True)
    capabilities  = Column(JSON,    default=[])
    provider      = Column(String,  nullable=True)
    tools         = Column(JSON,    default=[])      # note default=[]
    confidence    = Column(Float,   default=0.85)
    memory_scope  = Column(String,  default="all")
    enabled       = Column(Boolean, default=True)
    is_platform_agent = Column(Boolean, default=False, nullable=False)
    ecosystem_id     = Column(Integer, ForeignKey("ecosystems.id"), nullable=True, index=True)  # nullable for system agents
    response_format  = Column(String, nullable=True)  # 'react', 'natural', 'function_calling', 'auto'
    created_at    = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at    = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationship to conversations
    conversations = relationship("Conversation", back_populates="agent")
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="agents")
    tool_configs = relationship("AgentToolConfig", back_populates="agent")
    
    # Vector collection relationship
    vector_collections = relationship("EcosystemVectorCollection", foreign_keys=[], back_populates="agent")
    
    # Tool-related fields
    tool_prompt_template = Column(Text, nullable=True)
    tool_usage_analytics = Column(JSON, nullable=True)


#  Conversations 
class Conversation(Base):
    __tablename__  = "conversations"
    __table_args__ = {"extend_existing": True}

    id            = Column(Integer, primary_key=True, autoincrement=True)
    agent_id      = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    ecosystem_id     = Column(Integer, ForeignKey("ecosystems.id"), nullable=True, index=True)  # nullable for global/system
    title         = Column(String, nullable=True)  # Auto-generated or user-provided
    status        = Column(String, default="active", nullable=False)  # active, archived, deleted
    conversation_metadata = Column(JSON, default={}, nullable=True)  # For extensibility
    message_count = Column(Integer, default=0, nullable=False)  # Denormalized for performance
    total_tokens  = Column(Integer, default=0, nullable=False)  # Track token usage
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    can_continue_user_ids = Column(JSON, default=[], nullable=True)  # List of user IDs who can continue
    original_conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    cloned_from_conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    conversation_lineage = Column(JSON, default=[], nullable=True)  # Array of conversation IDs showing the lineage
    created_at    = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at    = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    agent = relationship("Agent", back_populates="conversations")
    messages = relationship("Message", back_populates="conversation", order_by="Message.created_at")
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User")
    original_conversation = relationship("Conversation", foreign_keys=[original_conversation_id], remote_side=[id])
    cloned_from_conversation = relationship("Conversation", foreign_keys=[cloned_from_conversation_id], remote_side=[id])
    vector_collections = relationship("EcosystemVectorCollection", foreign_keys=[], back_populates="conversation")


#  Messages 
class Message(Base):
    __tablename__  = "messages"
    __table_args__ = {"extend_existing": True}

    id              = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False, index=True)
    sender          = Column(String, nullable=False)  # "user", "agent", "system"
    content         = Column(Text, nullable=False)
    content_type    = Column(String, default="text", nullable=False)  # text, image, audio, etc.
    role            = Column(String, nullable=False)  # "user", "assistant", "system" (for LLM context)
    
    # Analytics fields
    tokens_used     = Column(Integer, default=0, nullable=True)
    model_used      = Column(String, nullable=True)
    provider_used   = Column(String, nullable=True)
    response_time_ms = Column(Integer, nullable=True)
    
    # Metadata for extensibility
    message_metadata = Column(JSON, default={}, nullable=True)
    
    # Reasoning and analysis fields (for future meta-analysis)
    reasoning       = Column(Text, nullable=True)  # Agent's internal reasoning
    confidence      = Column(Float, nullable=True)  # Agent's confidence in response
    tools_used      = Column(JSON, default=[], nullable=True)  # Tools invoked
    
    # Enhanced tool calling fields (Phase 1)
    tool_calls      = Column(JSON, nullable=True)  # Enhanced tool call states
    has_tool_calls  = Column(Boolean, nullable=True)  # Flag for tool calls
    reasoning_state = Column(JSON, nullable=True)  # Enhanced reasoning state
    has_reasoning   = Column(Boolean, nullable=True)  # Flag for reasoning (legacy compatibility)
    tool_usage_details = Column(JSON, nullable=True)  # Detailed tool usage info
    raw_response    = Column(Text, nullable=True)  # Raw LLM response
    reasoning_details = Column(Text, nullable=True)  # Chain of thought reasoning
    debug_context   = Column(JSON, nullable=True)  # Debug context
    
    # Agent-to-agent conversation fields
    source_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    target_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    conversation_type = Column(String, default="user-agent", nullable=False)  # "user-agent" or "agent-agent"
    agent_conversation_metadata = Column(JSON, default={}, nullable=True)
    
    created_at      = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    # Relationships
    conversation = relationship("Conversation", back_populates="messages")


#  Conversation Analytics 
class ConversationAnalytics(Base):
    __tablename__  = "conversation_analytics"
    __table_args__ = {"extend_existing": True}

    id              = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False, index=True)
    
    # Engagement metrics
    avg_response_time = Column(Float, nullable=True)
    user_message_count = Column(Integer, default=0, nullable=False)
    agent_message_count = Column(Integer, default=0, nullable=False)
    
    # Content analysis
    sentiment_score = Column(Float, nullable=True)
    topic_keywords = Column(JSON, default=[], nullable=True)
    complexity_score = Column(Float, nullable=True)
    
    # Performance metrics
    total_tokens = Column(Integer, default=0, nullable=False)
    total_cost = Column(Float, default=0.0, nullable=False)
    
    # Meta-analysis fields
    summary = Column(Text, nullable=True)
    key_insights = Column(JSON, default=[], nullable=True)
    action_items = Column(JSON, default=[], nullable=True)
    
    created_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    conversation = relationship("Conversation")


#  Content 
class Content(Base):
    __tablename__  = "content"
    __table_args__ = {"extend_existing": True}

    id          = Column(Integer, primary_key=True, autoincrement=True)
    agent_id    = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Allow ecosystem-level uploads
    # Multi-ecosystem support
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)  # For chat file uploads
    filename    = Column(String, nullable=False)
    path        = Column(String, nullable=False)
    uploaded_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    # Vector processing fields for RAG integration
    vector_processing_status = Column(String(20), default='not_started', nullable=False)
    vector_document_id = Column(Integer, ForeignKey("ecosystem_documents.id"), nullable=True)
    vector_collection_id = Column(Integer, ForeignKey("ecosystem_vector_collections.id"), nullable=True)
    vector_processed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    vector_processing_error = Column(Text, nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    vector_document = relationship("EcosystemDocument", foreign_keys=[vector_document_id])
    vector_collection = relationship("EcosystemVectorCollection", foreign_keys=[vector_collection_id])


#  Tasks 
class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = {"extend_existing": True}

    # Core fields (preserved from existing model)
    id                = Column(Integer, primary_key=True, autoincrement=True)
    task_id           = Column(String, unique=True, nullable=False, index=True)
    ecosystem_id      = Column(Integer, ForeignKey("ecosystems.id"), nullable=True, index=True)
    created_by        = Column(String, nullable=False)
    provider          = Column(String, nullable=False)
    action_type       = Column(String, nullable=False)
    description       = Column(Text,   nullable=False)
    input_data        = Column(JSON,   default={}, nullable=True)
    scheduled_for     = Column(TIMESTAMP(timezone=True), nullable=False)
    status            = Column(String, default="scheduled", nullable=False)
    requires_approval = Column(Boolean, default=False, nullable=False)
    approval_status   = Column(String, default="", nullable=True)
    dependencies      = Column(String, default="", nullable=True)
    confidence        = Column(Float,  default=0.5, nullable=False)
    result            = Column(Text,   default="", nullable=True)

    # NEW: Enhanced scheduling fields for APScheduler integration
    schedule          = Column(String, nullable=True)  # Cron expression for recurring tasks
    priority          = Column(String, default="normal", nullable=False)  # low, normal, high, critical
    task_type         = Column(String, default="business", nullable=False)  # system, agent, ecosystem, business
    task_category     = Column(String, default="workflow", nullable=False)  # maintenance, analytics, communication, workflow
    
    # NEW: Execution tracking fields
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    target_agent_id    = Column(Integer, ForeignKey("agents.id"), nullable=True)
    function_name      = Column(String, nullable=True)  # For system/agent task execution
    function_params    = Column(JSON, default={}, nullable=True)  # Parameters for function execution
    
    # NEW: APScheduler integration fields
    last_run          = Column(TIMESTAMP(timezone=True), nullable=True)
    next_run          = Column(TIMESTAMP(timezone=True), nullable=True)
    error             = Column(Text, nullable=True)  # Error message if task failed

    # NEW: Enhanced fields for unified scheduler
    retry_count       = Column(Integer, default=0, nullable=True)
    max_retries       = Column(Integer, default=3, nullable=True)
    retry_delay       = Column(Integer, default=300, nullable=True)  # seconds
    execution_timeout = Column(Integer, default=3600, nullable=True)  # seconds
    last_error        = Column(Text, nullable=True)
    execution_history = Column(JSON, default=[], nullable=True)
    cron_expression   = Column(String, nullable=True)
    timezone          = Column(String, default='UTC', nullable=True)
    # Note: dependencies field exists as string, dependencies_json as JSON for new functionality
    dependencies_json = Column(JSON, default=[], nullable=True)  # For structured dependencies
    priority_score    = Column(Float, default=0.0, nullable=True)

    # NEW: RAG-specific fields for background document processing
    rag_metadata      = Column(JSON, default={}, nullable=True)  # RAG processing metadata
    rag_progress      = Column(Integer, default=0, nullable=True)  # 0-100 progress percentage
    rag_result_summary = Column(Text, nullable=True)  # Processing results summary
    rag_retry_count   = Column(Integer, default=0, nullable=True)  # Current retry attempt
    rag_max_retries   = Column(Integer, default=3, nullable=True)  # Maximum retry attempts

    # Timestamps
    created_at        = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at        = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])
    target_agent = relationship("Agent", foreign_keys=[target_agent_id])
    
    # Tool-related fields
    tools_used = Column(JSON, nullable=True)
    tool_results = Column(JSON, nullable=True)

    # RAG task type constants (ONLY for background operations)
    RAG_TASK_TYPES = {
        "document_processing": "rag_document_processing",      #  Background only
        "collection_maintenance": "rag_collection_maintenance", #  Background only
        "index_rebuild": "rag_index_rebuild",                  #  Background only
        "embedding_update": "rag_embedding_update",            #  Background only
        # NO search/query tasks - these must remain real-time
    }
    
    # RAG task status constants
    RAG_STATUSES = {
        "pending": "pending",
        "processing": "processing", 
        "completed": "completed",
        "failed": "failed",
        "retrying": "retrying"
    }


#  Memory Entries 
class MemoryEntry(Base):
    __tablename__  = "memory"
    __table_args__ = {"extend_existing": True}

    id        = Column(Integer, primary_key=True, autoincrement=True)
    task_id   = Column(String, nullable=False)
    # Multi-ecosystem support
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True, index=True)
    output    = Column(Text,   nullable=False)
    timestamp = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])


#  RLHF Signals 
class RLHFSignal(Base):
    __tablename__  = "rlhf_signals"
    __table_args__ = {"extend_existing": True}

    id         = Column(Integer, primary_key=True, autoincrement=True)
    agent_id   = Column(String,  nullable=False)
    # Multi-ecosystem support
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True, index=True)
    task_type  = Column(String,  nullable=False)
    approved   = Column(Boolean, nullable=False)
    timestamp  = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

class PendingInvite(Base):
    __tablename__ = "pending_invites"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    token = Column(String, unique=True, nullable=False, index=True)
    email = Column(String, nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    accepted = Column(Boolean, default=False, nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])



class EcosystemToolConfig(Base):
    """Ecosystem-level tool configuration and API keys."""
    __tablename__ = "ecosystem_tool_configs"
    
    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    tool_name = Column(String, nullable=False)  # e.g., "tavily_search_tool"
    is_enabled = Column(Boolean, default=True)
    api_key = Column(String, nullable=True)  # Encrypted API key (legacy field)
    api_keys = Column(JSON, nullable=True)  # Multiple API keys for different providers
    config_data = Column(JSON, nullable=True)  # Additional tool-specific config
    usage_limits = Column(JSON, nullable=True)  # Usage limits for the tool
    when_to_use_prompt = Column(Text, nullable=True)  # When to use this tool
    how_to_use_prompt = Column(Text, nullable=True)   # How to use this tool
    system_prompt_addition = Column(Text, nullable=True)  # Additional system prompt text
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="tool_configs")
    
    class Config:
        orm_mode = True

class EcosystemAPIKey(Base):
    """Ecosystem-level API keys for LLM providers."""
    __tablename__ = "ecosystem_api_keys"
    
    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    provider = Column(String, nullable=False)  # e.g., "openai", "anthropic", "gemini"
    api_key = Column(String, nullable=False)  # Encrypted API key
    is_active = Column(Boolean, default=True, nullable=False)
    custom_endpoint = Column(String, nullable=True)  # Custom endpoint URL
    custom_config = Column(JSON, default={}, nullable=True)  # Custom provider configuration
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    
    class Config:
        orm_mode = True

class ToolRegistry(Base):
    """Tool registry for all available tools in the system."""
    __tablename__ = "tool_registry"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    tool_id = Column(String, unique=True, nullable=False, index=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String(50), nullable=False)  # system, vector, custom, etc.
    provider = Column(String(50), nullable=False)  # custom, langchain_community, etc.
    permission_level = Column(String, nullable=False, default='ecosystem')
    ecosystem_restricted = Column(Boolean, default=False)
    requires_permissions = Column(JSON, nullable=True)
    implemented = Column(Boolean, default=False)
    config_schema = Column(JSON, nullable=True)
    prompt_template = Column(Text, nullable=True)
    system_level_enabled = Column(Boolean, default=False)
    ecosystem_level_enabled = Column(Boolean, default=False)
    agent_level_enabled = Column(Boolean, default=False)
    rate_limits = Column(JSON, nullable=True)
    caching_config = Column(JSON, nullable=True)
    async_support = Column(Boolean, default=False)
    streaming_support = Column(Boolean, default=False)
    validation_schema = Column(JSON, nullable=True)
    error_handling = Column(JSON, nullable=True)
    
    # Phase 3: Implementation details for dynamic execution
    implementation_module = Column(String(255), nullable=True)  # e.g., "tools.tavily_search"
    implementation_function = Column(String(255), nullable=True)  # e.g., "search_web"
    capabilities = Column(JSON, default={})  # e.g., {"freshness_enabled": True, "parallel_safe": True}
    
    # Prompt configurations (moved from SystemTool)
    default_when_to_use_prompt = Column(Text, nullable=True)
    default_how_to_use_prompt = Column(Text, nullable=True)
    default_system_prompt_addition = Column(Text, nullable=True)
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

class ToolUsageAnalytics(Base):
    """Tool usage analytics and performance tracking."""
    __tablename__ = "tool_usage_analytics"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    tool_id = Column(String, ForeignKey("tool_registry.tool_id"), nullable=False)
    usage_count = Column(Integer, nullable=False, default=0)
    success_count = Column(Integer, nullable=False, default=0)
    error_count = Column(Integer, nullable=False, default=0)
    avg_response_time_ms = Column(Integer, nullable=True)
    last_used_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Voice-specific fields
    voice_type = Column(String(10), nullable=True)  # 'tts' or 'stt'
    voice_id = Column(String(100), nullable=True)  # ElevenLabs voice ID
    audio_duration_ms = Column(Integer, nullable=True)  # Audio duration in milliseconds
    audio_size_bytes = Column(Integer, nullable=True)  # Audio file size in bytes
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    tool = relationship("ToolRegistry")


class VoiceConfiguration(Base):
    """Voice configuration for ecosystems."""
    __tablename__ = "voice_configurations"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    voice_id = Column(String(100), nullable=False)
    voice_name = Column(String(200), nullable=True)
    provider = Column(String(50), default="elevenlabs", nullable=False)
    model_id = Column(String(100), nullable=True)
    voice_settings = Column(JSON, nullable=True)
    is_default = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])


class VoiceUsageAnalytics(Base):
    """Analytics for voice usage."""
    __tablename__ = "voice_usage_analytics"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    message_id = Column(Integer, ForeignKey("messages.id"), nullable=True)
    tool_call_id = Column(String(100), nullable=True)
    voice_type = Column(String(10), nullable=False)  # 'tts' or 'stt'
    provider = Column(String(50), nullable=True)
    model_id = Column(String(100), nullable=True)
    voice_id = Column(String(100), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    audio_size_bytes = Column(Integer, nullable=True)
    success = Column(Boolean, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    message = relationship("Message", foreign_keys=[message_id])


class ModelPricingData(Base):
    """Stores fetched pricing data for different models and providers."""
    __tablename__ = "model_pricing_data"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String, nullable=False, index=True)  # e.g., "gemini", "openai", "anthropic"
    model_name = Column(String, nullable=False, index=True)  # e.g., "gemini-1.5-pro"
    
    # Pricing data
    input_token_price = Column(Float, nullable=True)  # Price per input token
    output_token_price = Column(Float, nullable=True)  # Price per output token
    input_token_price_1k = Column(Float, nullable=True)  # Price per 1k input tokens
    output_token_price_1k = Column(Float, nullable=True)  # Price per 1k output tokens
    
    # Model metadata
    model_context_length = Column(Integer, nullable=True)  # Max context length
    model_supports_streaming = Column(Boolean, nullable=True)  # Whether model supports streaming
    model_supports_tools = Column(Boolean, nullable=True)  # Whether model supports tools
    
    # Fetch metadata
    fetch_source = Column(String, nullable=True)  # e.g., "billing_api", "model_api", "pricing_api", "fallback"
    fetch_status = Column(String, nullable=False, default="success")  # success, failed, partial
    fetch_error = Column(Text, nullable=True)  # Error message if fetch failed
    
    # Raw response data for debugging
    raw_response_data = Column(JSON, nullable=True)  # Store the raw API response
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    class Config:
        orm_mode = True

#  Analytics Data Models 
class PlatformAnalytics(Base):
    """Stores platform-wide analytics data collected by scheduled jobs."""
    __tablename__ = "platform_analytics"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Time period this data represents
    date = Column(Date, nullable=False, index=True)
    time_period = Column(String, nullable=False)  # "daily", "weekly", "monthly"
    
    # Core metrics
    total_conversations = Column(Integer, default=0, nullable=False)
    active_conversations = Column(Integer, default=0, nullable=False)
    total_messages = Column(Integer, default=0, nullable=False)
    messages_with_tokens = Column(Integer, default=0, nullable=False)
    total_agents = Column(Integer, default=0, nullable=False)
    active_agents = Column(Integer, default=0, nullable=False)
    system_agents = Column(Integer, default=0, nullable=False)
    total_users = Column(Integer, default=0, nullable=False)
    total_ecosystems = Column(Integer, default=0, nullable=False)
    active_ecosystems = Column(Integer, default=0, nullable=False)
    
    # Cost metrics
    total_cost = Column(Float, default=0.0, nullable=False)
    cost_by_provider = Column(JSON, default={}, nullable=True)
    cost_by_ecosystem = Column(JSON, default={}, nullable=True)
    
    # Performance metrics
    avg_response_time = Column(Float, nullable=True)
    error_rate = Column(Float, default=0.0, nullable=False)
    
    # Growth metrics
    new_conversations = Column(Integer, default=0, nullable=False)
    new_messages = Column(Integer, default=0, nullable=False)
    new_agents = Column(Integer, default=0, nullable=False)
    new_users = Column(Integer, default=0, nullable=False)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    class Config:
        orm_mode = True


class EcosystemAnalytics(Base):
    """Stores ecosystem-specific analytics data collected by scheduled jobs."""
    __tablename__ = "ecosystem_analytics"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    
    # Time period this data represents
    date = Column(Date, nullable=False, index=True)
    time_period = Column(String, nullable=False)  # "daily", "weekly", "monthly"
    
    # Core metrics
    total_conversations = Column(Integer, default=0, nullable=False)
    active_conversations = Column(Integer, default=0, nullable=False)
    total_messages = Column(Integer, default=0, nullable=False)
    messages_with_tokens = Column(Integer, default=0, nullable=False)
    total_agents = Column(Integer, default=0, nullable=False)
    active_agents = Column(Integer, default=0, nullable=False)
    system_agents = Column(Integer, default=0, nullable=False)
    total_users = Column(Integer, default=0, nullable=False)
    
    # Cost metrics
    total_cost = Column(Float, default=0.0, nullable=False)
    cost_by_provider = Column(JSON, default={}, nullable=True)
    
    # Performance metrics
    avg_response_time = Column(Float, nullable=True)
    error_rate = Column(Float, default=0.0, nullable=False)
    
    # Growth metrics
    new_conversations = Column(Integer, default=0, nullable=False)
    new_messages = Column(Integer, default=0, nullable=False)
    new_agents = Column(Integer, default=0, nullable=False)
    new_users = Column(Integer, default=0, nullable=False)
    
    # Popular agents (top 10)
    popular_agents = Column(JSON, default=[], nullable=True)
    
    # Expensive conversations (top 10)
    expensive_conversations = Column(JSON, default=[], nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        orm_mode = True


class AgentAnalytics(Base):
    """Stores agent-specific analytics data collected by scheduled jobs."""
    __tablename__ = "agent_analytics"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True, index=True)
    
    # Time period this data represents
    date = Column(Date, nullable=False, index=True)
    time_period = Column(String, nullable=False)  # "daily", "weekly", "monthly"
    
    # Core metrics
    conversation_count = Column(Integer, default=0, nullable=False)
    message_count = Column(Integer, default=0, nullable=False)
    total_tokens = Column(Integer, default=0, nullable=False)
    total_cost = Column(Float, default=0.0, nullable=False)
    
    # Performance metrics
    avg_response_time = Column(Float, nullable=True)
    error_rate = Column(Float, default=0.0, nullable=False)
    success_rate = Column(Float, default=100.0, nullable=False)
    
    # Usage metrics
    tools_used = Column(JSON, default=[], nullable=True)
    models_used = Column(JSON, default=[], nullable=True)
    
    # Growth metrics
    new_conversations = Column(Integer, default=0, nullable=False)
    new_messages = Column(Integer, default=0, nullable=False)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        orm_mode = True


class EcosystemTaskApprovalRule(Base):
    """Ecosystem-level task approval rules and configurations."""
    __tablename__ = "ecosystem_task_approval_rules"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    task_type = Column(String, nullable=False)  # "system", "agent", "ecosystem"
    action_type = Column(String, nullable=False)  # Specific action like "analytics", "cleanup", etc.
    approval_level = Column(String, nullable=False)  # "auto", "agent", "manual"
    approval_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Judge Agent, Ethicist Agent, etc.
    system_prompt = Column(Text, nullable=True)  # Custom prompt for approval agent
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    approval_agent = relationship("Agent", foreign_keys=[approval_agent_id])
    
    class Config:
        orm_mode = True


class TaskApproval(Base):
    """Task approval records and history."""
    __tablename__ = "task_approvals"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(String, nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True)
    approval_status = Column(String, nullable=False)  # "pending", "approved", "rejected", "auto_approved"
    approval_level = Column(String, nullable=False)  # "auto", "agent", "manual"
    approval_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Agent that approved/rejected
    approval_message = Column(Text, nullable=True)  # Agent's reasoning
    ethical_review_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Ethicist Agent for review
    ethical_review_message = Column(Text, nullable=True)  # Ethical analysis
    approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # Human approver
    approved_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    approval_agent = relationship("Agent", foreign_keys=[approval_agent_id])
    ethical_review_agent = relationship("Agent", foreign_keys=[ethical_review_agent_id])
    approved_by_user = relationship("User")
    
    class Config:
        orm_mode = True

class AgentToolConfig(Base):
    """Agent-level tool configuration and prompts."""
    __tablename__ = "agent_tool_configs"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    tool_name = Column(String, nullable=False)  # e.g., "tavily_search_tool"
    is_enabled = Column(Boolean, default=True)
    when_to_use_prompt = Column(Text, nullable=True)  # When to use this tool
    how_to_use_prompt = Column(Text, nullable=True)   # How to use this tool
    system_prompt_addition = Column(Text, nullable=True)  # Additional system prompt text
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    agent = relationship("Agent", back_populates="tool_configs")
    
    class Config:
        orm_mode = True


#  Vector DB Models 

class EcosystemVectorProvider(Base):
    """Ecosystem-level vector DB provider configuration."""
    __tablename__ = "ecosystem_vector_providers"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    provider_name = Column(String(50), nullable=False)
    is_active = Column(Boolean, default=True)
    is_default = Column(Boolean, default=False)
    connection_config = Column(JSON, nullable=False)
    embedding_model = Column(String(100), nullable=True)  # Remove hardcoded default, use ecosystem default
    chunk_size = Column(Integer, default=1000)
    chunk_overlap = Column(Integer, default=200)
    max_tokens_per_chunk = Column(Integer, default=4000)
    batch_size = Column(Integer, default=100)
    max_concurrent_requests = Column(Integer, default=10)
    encryption_enabled = Column(Boolean, default=True)
    access_control_enabled = Column(Boolean, default=True)
    
    # NEW FIELDS for public provider sharing
    is_public = Column(Boolean, default=False)  # Allow Ecosystem 1 to share providers
    shared_from_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True)  # Track inheritance source
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    shared_from_ecosystem = relationship("Ecosystem", foreign_keys=[shared_from_ecosystem_id])
    collections = relationship("EcosystemVectorCollection", back_populates="provider")

    class Config:
        orm_mode = True


class EcosystemVectorCollection(Base):
    """Vector collections per ecosystem."""
    __tablename__ = "ecosystem_vector_collections"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    provider_id = Column(Integer, ForeignKey("ecosystem_vector_providers.id"), nullable=False)
    collection_name = Column(String(100), nullable=False)
    description = Column(Text)
    embedding_dimension = Column(Integer, nullable=False)
    distance_metric = Column(String(20), default='cosine')
    index_type = Column(String(30), default='hnsw')
    metadata_schema = Column(JSON, default={})
    document_count = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    storage_size_bytes = Column(BigInteger, default=0)
    
    # NEW FIELDS for dynamic collection management
    collection_metadata = Column(JSON, default={})  # Store additional metadata
    auto_created = Column(Boolean, default=False)  # Track if system-created
    created_for_model = Column(String(100), nullable=True)  # Model that created this collection
    created_for_provider = Column(String(50), nullable=True)  # Provider that created this collection
    
    # Agent association fields
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Agent that owns this collection
    is_agent_specific = Column(Boolean, default=False, nullable=False)  # Whether this collection is agent-specific
    
    # Conversation association fields
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)  # Conversation that owns this collection
    is_conversation_specific = Column(Boolean, default=False, nullable=False)  # Whether this collection is conversation-specific
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    provider = relationship("EcosystemVectorProvider", foreign_keys=[provider_id], back_populates="collections")
    agent = relationship("Agent", foreign_keys=[agent_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    documents = relationship("EcosystemDocument", back_populates="collection")

    class Config:
        orm_mode = True


class EcosystemDocument(Base):
    """Document storage and metadata."""
    __tablename__ = "ecosystem_documents"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    collection_id = Column(Integer, ForeignKey("ecosystem_vector_collections.id"), nullable=False)
    filename = Column(String(255), nullable=False)
    file_path = Column(String(500), nullable=False)
    file_size_bytes = Column(BigInteger, nullable=False)
    mime_type = Column(String(100))
    processing_status = Column(String(20), default='pending')
    chunk_count = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    embedding_model_used = Column(String(100))
    title = Column(String(255))
    author = Column(String(255))
    source_url = Column(String(500))
    tags = Column(JSON, default=[])
    uploaded_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    processed_at = Column(TIMESTAMP(timezone=True))
    last_accessed_at = Column(TIMESTAMP(timezone=True))
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Vector processing status fields
    vector_processed = Column(Boolean, default=False)
    vector_processed_at = Column(TIMESTAMP(timezone=True))
    vector_processing_status = Column(String(50), default='pending')  # pending, queued, processing, completed, failed
    vector_collection_id = Column(Integer)
    vector_document_id = Column(String(255))
    
    # Additional RAG metadata
    content_hash = Column(String(64))  # Hash of original content for deduplication
    language = Column(String(10))  # Detected language (en, es, fr, etc.)
    reading_level = Column(String(20))  # Basic, intermediate, advanced
    content_type = Column(String(50))  # article, book, report, etc.
    processing_errors = Column(JSON, default=[])  # Track any processing failures
    retry_count = Column(Integer, default=0)  # Number of processing attempts

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    collection = relationship("EcosystemVectorCollection", foreign_keys=[collection_id], back_populates="documents")
    chunks = relationship("EcosystemDocumentChunk", back_populates="document")

    class Config:
        orm_mode = True


class EcosystemDocumentChunk(Base):
    """Document chunks for vector storage."""
    __tablename__ = "ecosystem_document_chunks"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("ecosystem_documents.id"), nullable=False)
    collection_id = Column(Integer, ForeignKey("ecosystem_vector_collections.id"), nullable=False)
    chunk_index = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    content_hash = Column(String(64), nullable=False)
    vector_id = Column(String(255))
    embedding_dimension = Column(Integer, nullable=False)
    start_token = Column(Integer)
    end_token = Column(Integer)
    chunk_type = Column(String(20), default='text')
    tokens_used = Column(Integer, default=0)
    embedding_cost = Column(DECIMAL(10,6), default=0)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Additional chunk metadata for RAG
    chunk_hash = Column(String(64))  # Hash of chunk content for deduplication
    semantic_hash = Column(String(64))  # Hash of chunk meaning (for semantic deduplication)
    chunk_quality_score = Column(Float)  # Quality score for chunk (relevance, completeness)
    chunk_metadata = Column(JSON, default={})  # Additional chunk-specific metadata

    # Relationships
    document = relationship("EcosystemDocument", back_populates="chunks")
    collection = relationship("EcosystemVectorCollection")

    class Config:
        orm_mode = True


class VectorDBAnalytics(Base):
    """Vector DB usage analytics and performance tracking."""
    __tablename__ = "vector_db_analytics"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    collection_id = Column(Integer, ForeignKey("ecosystem_vector_collections.id"))
    agent_id = Column(Integer, ForeignKey("agents.id"))
    query_count = Column(Integer, default=0)
    successful_queries = Column(Integer, default=0)
    failed_queries = Column(Integer, default=0)
    avg_response_time_ms = Column(Integer)
    total_tokens_processed = Column(Integer, default=0)
    embedding_cost = Column(DECIMAL(10,6), default=0)
    query_cost = Column(DECIMAL(10,6), default=0)
    cache_hit_rate = Column(DECIMAL(5,2))
    avg_similarity_score = Column(DECIMAL(5,4))
    date = Column(Date, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    collection = relationship("EcosystemVectorCollection", foreign_keys=[collection_id])
    agent = relationship("Agent", foreign_keys=[agent_id])

    class Config:
        orm_mode = True


class VectorAuditLog(Base):
    """Audit logging for vector DB operations."""
    __tablename__ = "vector_audit_logs"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    operation = Column(String(50), nullable=False)
    details = Column(JSON, nullable=True)
    ip_address = Column(String(45))
    user_agent = Column(String(500))
    timestamp = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    
    class Config:
        orm_mode = True


#  Test Suite Models 

class TestSuite(Base):
    """Configurable test suite definitions."""
    __tablename__ = "test_suites"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, unique=True)
    slug = Column(String(255), nullable=False, unique=True, index=True)
    description = Column(Text, nullable=True)
    
    # Test categorization
    category = Column(String(100), nullable=False, default="system")  # system, ecosystem, agent, integration
    test_type = Column(String(100), nullable=False, default="functional")  # functional, performance, security, integration
    
    # Execution configuration
    execution_mode = Column(String(50), nullable=False, default="manual")  # manual, system_start, system_restart, scheduled
    schedule_cron = Column(String(100), nullable=True)  # Cron expression for scheduled execution
    is_active = Column(Boolean, default=True, nullable=False)
    
    # Test orchestration
    requires_agents = Column(Boolean, default=False, nullable=False)
    agent_ids = Column(JSON, default=[], nullable=True)  # List of agent IDs to use
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True, index=True)
    
    # Test configuration
    test_config = Column(JSON, default={}, nullable=True)  # Test-specific configuration
    variables = Column(JSON, default={}, nullable=True)  # Test variables and parameters
    prompts = Column(JSON, default={}, nullable=True)  # Test prompts and instructions
    
    # Execution settings
    timeout_seconds = Column(Integer, default=300, nullable=False)  # 5 minutes default
    max_retries = Column(Integer, default=0, nullable=False)
    parallel_execution = Column(Boolean, default=False, nullable=False)
    
    # Metadata
    tags = Column(JSON, default=[], nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])
    test_executions = relationship("TestExecution", back_populates="test_suite")
    
    class Config:
        orm_mode = True


class TestExecution(Base):
    """Test execution records and results."""
    __tablename__ = "test_executions"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    test_suite_id = Column(Integer, ForeignKey("test_suites.id"), nullable=False)
    execution_id = Column(String(255), nullable=False, unique=True, index=True)
    
    # Execution context
    execution_mode = Column(String(50), nullable=False)  # manual, system_start, system_restart, scheduled
    triggered_by = Column(String(100), nullable=False)  # user, system, agent, scheduler
    triggered_by_id = Column(Integer, nullable=True)  # ID of user/agent that triggered
    
    # Execution status
    status = Column(String(50), nullable=False, default="pending")  # pending, running, completed, failed, cancelled
    start_time = Column(TIMESTAMP(timezone=True), nullable=True)
    end_time = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_seconds = Column(Float, nullable=True)
    
    # Results
    result_summary = Column(Text, nullable=True)
    success_count = Column(Integer, default=0, nullable=False)
    failure_count = Column(Integer, default=0, nullable=False)
    total_count = Column(Integer, default=0, nullable=False)
    
    # Detailed results
    test_results = Column(JSON, default=[], nullable=True)  # Detailed results for each test
    logs = Column(JSON, default=[], nullable=True)  # Execution logs
    errors = Column(JSON, default=[], nullable=True)  # Error details
    
    # Performance metrics
    memory_usage_mb = Column(Float, nullable=True)
    cpu_usage_percent = Column(Float, nullable=True)
    tokens_used = Column(Integer, nullable=True)
    cost = Column(DECIMAL(10,6), nullable=True)
    
    # Context
    system_state = Column(JSON, nullable=True)  # System state at execution time
    environment_vars = Column(JSON, nullable=True)  # Environment variables
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    test_suite = relationship("TestSuite", back_populates="test_executions")
    
    class Config:
        orm_mode = True


class TestPrompt(Base):
    """Configurable test prompts and instructions."""
    __tablename__ = "test_prompts"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, unique=True)
    description = Column(Text, nullable=True)
    
    # Prompt content
    prompt_type = Column(String(100), nullable=False)  # instruction, question, scenario, validation
    content = Column(Text, nullable=False)
    variables = Column(JSON, default={}, nullable=True)  # Template variables
    
    # Usage context
    test_suite_id = Column(Integer, ForeignKey("test_suites.id"), nullable=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True)
    
    # Prompt configuration
    is_system_prompt = Column(Boolean, default=False, nullable=False)
    priority = Column(Integer, default=0, nullable=False)  # Higher number = higher priority
    is_active = Column(Boolean, default=True, nullable=False)
    
    # Metadata
    tags = Column(JSON, default=[], nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    test_suite = relationship("TestSuite", foreign_keys=[test_suite_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    
    class Config:
        orm_mode = True


class TestVariable(Base):
    """Test variables and parameters."""
    __tablename__ = "test_variables"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    value = Column(Text, nullable=True)
    value_type = Column(String(50), nullable=False, default="string")  # string, number, boolean, json, file
    
    # Scope
    test_suite_id = Column(Integer, ForeignKey("test_suites.id"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True)
    is_global = Column(Boolean, default=False, nullable=False)
    
    # Configuration
    is_encrypted = Column(Boolean, default=False, nullable=False)
    is_required = Column(Boolean, default=False, nullable=False)
    default_value = Column(Text, nullable=True)
    validation_rules = Column(JSON, nullable=True)  # JSON schema validation
    
    # Metadata
    description = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    test_suite = relationship("TestSuite", foreign_keys=[test_suite_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    
    class Config:
        orm_mode = True


class PromptGraph(Base):
    """Stores visual prompt-builder graph configurations."""
    __tablename__ = "prompt_graphs"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    
    # Graph configuration
    graph_data = Column(JSON, nullable=False)  # ReactFlow nodes and edges
    graph_schema = Column(JSON, nullable=True)  # Graph validation schema
    version = Column(String(50), default="1.0", nullable=False)
    
    # Execution configuration
    execution_config = Column(JSON, nullable=True)  # LangGraph execution settings
    tool_mappings = Column(JSON, nullable=True)  # Tool ID to function mappings
    variable_definitions = Column(JSON, nullable=True)  # Graph variables and types
    
    # Context and scope
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    is_template = Column(Boolean, default=False, nullable=False)  # Can be reused by others
    is_public = Column(Boolean, default=False, nullable=False)  # Visible to all users in ecosystem
    
    # Metadata
    tags = Column(JSON, default=[], nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    
    class Config:
        orm_mode = True


class PromptGraphExecution(Base):
    """Tracks execution of prompt graphs for analytics and debugging."""
    __tablename__ = "prompt_graph_executions"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    graph_id = Column(Integer, ForeignKey("prompt_graphs.id"), nullable=False)
    
    # Execution details
    execution_id = Column(String(255), nullable=False, unique=True)  # UUID for tracking
    status = Column(String(50), nullable=False, default="running")  # running, completed, failed, cancelled
    input_data = Column(JSON, nullable=True)  # Input provided to the graph
    output_data = Column(JSON, nullable=True)  # Output from graph execution
    
    # Performance metrics
    start_time = Column(TIMESTAMP(timezone=True), nullable=False)
    end_time = Column(TIMESTAMP(timezone=True), nullable=True)
    execution_time_ms = Column(Integer, nullable=True)
    tokens_used = Column(Integer, nullable=True)
    cost = Column(DECIMAL(10,6), nullable=True)
    
    # Execution context
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True)
    
    # Error handling
    error_message = Column(Text, nullable=True)
    error_details = Column(JSON, nullable=True)
    stack_trace = Column(Text, nullable=True)
    
    # Execution logs
    execution_logs = Column(JSON, default=[], nullable=True)  # Step-by-step execution log
    node_executions = Column(JSON, default=[], nullable=True)  # Individual node execution results
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    graph = relationship("PromptGraph", foreign_keys=[graph_id])
    user = relationship("User", foreign_keys=[user_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    
    class Config:
        orm_mode = True


# File Storage Models
class FileStorageProvider(Base):
    """Configuration for storage providers in each ecosystem."""
    __tablename__ = "file_storage_providers"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    provider_name = Column(String, nullable=False)  # e.g., 'aws_s3', 'local', 'minio'
    provider_config = Column(JSON, nullable=False)  # Provider-specific configuration
    is_default = Column(Boolean, default=False, nullable=False)  # Whether this is the default provider
    is_public = Column(Boolean, default=False, nullable=False)  # Whether this provider is publicly accessible
    is_active = Column(Boolean, default=True, nullable=False)  # Whether this provider is active
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    files = relationship("FileRecord", back_populates="storage_provider")
    
    class Config:
        orm_mode = True


class FileRecord(Base):
    """Records of files stored in the system."""
    __tablename__ = "files"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    storage_provider_id = Column(Integer, ForeignKey("file_storage_providers.id"), nullable=False)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Optional agent association
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    
    # Canonical key for multi-tenant storage
    canonical_key = Column(String, nullable=False, index=True)  # e.g., "eco/1/agent/5/2024/01/15/uuid_filename.ext"
    original_filename = Column(String, nullable=False)
    content_type = Column(String, nullable=False)
    size_bytes = Column(BigInteger, nullable=False)
    sha256_hash = Column(String(64), nullable=False, index=True)
    
    # LaborForge-specific metadata (lf_ prefix for system fields)
    lf_ecosystem_id = Column(Integer, nullable=False)
    lf_agent_id = Column(Integer, nullable=True)
    lf_user_id = Column(Integer, nullable=False)
    lf_kind = Column(String, nullable=False)  # 'avatar', 'chat_attachment', 'newsletter', 'vector_source', 'generated'
    lf_source_url = Column(String, nullable=True)  # Original source URL if applicable
    lf_content_type_normalized = Column(String, nullable=False)  # Normalized content type
    lf_pii_tag = Column(Boolean, default=False, nullable=False)  # PII detection flag
    lf_legal_hold = Column(Boolean, default=False, nullable=False)  # Legal hold flag
    
    # Provider-specific metadata
    provider_object_key = Column(String, nullable=False)  # Provider's object key
    provider_version_id = Column(String, nullable=True)  # Provider's version ID
    provider_etag = Column(String, nullable=True)  # Provider's ETag
    
    # Processing status
    processing_status = Column(String, default="uploaded", nullable=False)  # uploaded, extracted, vector_processed, failed
    processing_error = Column(Text, nullable=True)  # Error message if processing failed
    processing_metadata = Column(JSON, nullable=True)  # Processing results and metadata
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    storage_provider = relationship("FileStorageProvider", back_populates="files")
    agent = relationship("Agent", foreign_keys=[agent_id])
    user = relationship("User", foreign_keys=[user_id])
    versions = relationship("FileVersion", back_populates="file")
    processing_jobs = relationship("FileProcessingJob", back_populates="file")
    
    class Config:
        orm_mode = True


class FileVersion(Base):
    """Version history for files."""
    __tablename__ = "file_versions"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    file_id = Column(Integer, ForeignKey("files.id"), nullable=False)
    version_number = Column(Integer, nullable=False)
    provider_version_id = Column(String, nullable=True)  # Provider's version ID
    canonical_key = Column(String, nullable=False)  # Canonical key for this version
    provider_object_key = Column(String, nullable=False)  # Provider's object key for this version
    size_bytes = Column(BigInteger, nullable=False)
    sha256_hash = Column(String(64), nullable=False)
    content_type = Column(String, nullable=False)
    version_metadata = Column(JSON, nullable=True)  # Version-specific metadata
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    file = relationship("FileRecord", back_populates="versions")
    
    class Config:
        orm_mode = True


class FileProcessingJob(Base):
    """Background processing jobs for files."""
    __tablename__ = "file_processing_jobs"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    file_id = Column(Integer, ForeignKey("files.id"), nullable=False)
    pipeline_name = Column(String, nullable=False)  # 'extract', 'vector_embed', 'compress', etc.
    status = Column(String, default="queued", nullable=False)  # queued, running, completed, failed, retrying, timeout, cancelled
    progress = Column(Integer, default=0, nullable=False)  # Progress percentage (0-100)
    error_message = Column(Text, nullable=True)  # Error message if job failed
    job_metadata = Column(JSON, nullable=True)  # Job-specific metadata
    
    # Job state management fields
    retry_count = Column(Integer, default=0, nullable=False)  # Number of retry attempts
    last_retry_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Last retry timestamp
    retry_after = Column(TIMESTAMP(timezone=True), nullable=True)  # When to retry next
    
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Idempotency key to prevent duplicate processing
    idempotency_key = Column(String, nullable=False, unique=True)  # e.g., "file_id_pipeline_name"
    
    # Relationships
    file = relationship("FileRecord", back_populates="processing_jobs")
    
    class Config:
        orm_mode = True


# OAuth2 Models for External Integrations
class OAuth2Client(Base):
    __tablename__ = "oauth2_clients"
    
    id = Column(Integer, primary_key=True)
    client_id = Column(String(255), unique=True, nullable=False)
    client_secret = Column(String(255), nullable=False)
    name = Column(String(255), nullable=False)
    redirect_uris = Column(JSON, nullable=False)
    scopes = Column(JSON, nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="oauth2_clients")
    authorizations = relationship("OAuth2Authorization", back_populates="client")


class OAuth2Authorization(Base):
    __tablename__ = "oauth2_authorizations"
    
    id = Column(Integer, primary_key=True)
    client_id = Column(String(255), ForeignKey("oauth2_clients.client_id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    scopes = Column(JSON, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    client = relationship("OAuth2Client", back_populates="authorizations")
    user = relationship("User", back_populates="oauth2_authorizations")
    access_token = relationship("OAuth2AccessToken", back_populates="authorization")


class OAuth2AuthorizationCode(Base):
    __tablename__ = "oauth2_authorization_codes"
    
    id = Column(Integer, primary_key=True)
    code = Column(String(255), unique=True, nullable=False)
    client_id = Column(String(255), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    redirect_uri = Column(String(500), nullable=False)
    scopes = Column(JSON, nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    used = Column(Boolean, default=False, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    user = relationship("User")


class OAuth2AccessToken(Base):
    __tablename__ = "oauth2_access_tokens"
    
    id = Column(Integer, primary_key=True)
    access_token = Column(String(500), unique=True, nullable=False)
    client_id = Column(String(255), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    authorization_id = Column(Integer, ForeignKey("oauth2_authorizations.id"), nullable=True)
    scopes = Column(JSON, nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    user = relationship("User")
    authorization = relationship("OAuth2Authorization", back_populates="access_token")


class OAuth2RefreshToken(Base):
    __tablename__ = "oauth2_refresh_tokens"
    
    id = Column(Integer, primary_key=True)
    refresh_token = Column(String(500), unique=True, nullable=False)
    access_token_id = Column(Integer, ForeignKey("oauth2_access_tokens.id"), nullable=False)
    client_id = Column(String(255), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    scopes = Column(JSON, nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    revoked = Column(Boolean, default=False, nullable=False)
    
    access_token = relationship("OAuth2AccessToken")
    user = relationship("User")



```

## Analytics

### modules\analytics\tool_analytics.py
**Size:** 14885 bytes | **Lines:** 399 | **Modified:** 2025-09-10T09:58:07.269358

```
"""
Tool Call Analytics Service

This module provides comprehensive analytics and tracking for tool usage across the platform.
It handles tool call metrics, performance tracking, and usage patterns.
"""

from sqlalchemy.orm import Session
from sqlalchemy import and_, func, desc
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
import time
import json

from modules.models import ToolUsageAnalytics, Message, Agent, Ecosystem
from modules.logging_utils import get_logger

logger = get_logger("tool_analytics")

class ToolAnalyticsService:
    """Service for tracking and analyzing tool usage patterns."""
    
    def __init__(self, db_session: Session):
        self.db = db_session
    
    def track_tool_call(
        self,
        tool_id: str,
        agent_id: int,
        ecosystem_id: int,
        success: bool,
        response_time_ms: int,
        error_message: Optional[str] = None,
        tool_input: Optional[Dict[str, Any]] = None,
        tool_output: Optional[Dict[str, Any]] = None
    ) -> ToolUsageAnalytics:
        """
        Track a tool call event and update analytics.
        
        Args:
            tool_id: Unique identifier for the tool
            agent_id: ID of the agent making the call
            ecosystem_id: ID of the ecosystem
            success: Whether the tool call was successful
            response_time_ms: Response time in milliseconds
            error_message: Error message if the call failed
            tool_input: Input parameters passed to the tool
            tool_output: Output returned by the tool
            
        Returns:
            Updated or created ToolUsageAnalytics record
        """
        try:
            # Find existing analytics record
            analytics = self.db.query(ToolUsageAnalytics).filter(
                and_(
                    ToolUsageAnalytics.tool_id == tool_id,
                    ToolUsageAnalytics.agent_id == agent_id,
                    ToolUsageAnalytics.ecosystem_id == ecosystem_id
                )
            ).first()
            
            if not analytics:
                # Create new analytics record
                analytics = ToolUsageAnalytics(
                    tool_id=tool_id,
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    usage_count=0,
                    success_count=0,
                    error_count=0,
                    avg_response_time_ms=0
                )
                self.db.add(analytics)
            
            # Update counters
            analytics.usage_count += 1
            analytics.last_used_at = datetime.utcnow()
            
            if success:
                analytics.success_count += 1
            else:
                analytics.error_count += 1
            
            # Update average response time
            if analytics.avg_response_time_ms is None:
                analytics.avg_response_time_ms = response_time_ms
            else:
                # Calculate rolling average
                total_calls = analytics.success_count + analytics.error_count
                analytics.avg_response_time_ms = int(
                    (analytics.avg_response_time_ms * (total_calls - 1) + response_time_ms) / total_calls
                )
            
            # Update timestamps
            analytics.updated_at = datetime.utcnow()
            
            self.db.commit()
            self.db.refresh(analytics)
            
            logger.info(f"Tracked tool call: {tool_id} by agent {agent_id} - {'success' if success else 'error'}")
            
            return analytics
            
        except Exception as e:
            logger.error(f"Failed to track tool call: {e}")
            self.db.rollback()
            raise
    
    def track_tool_retry(self, tool_id: str, agent_id: int, ecosystem_id: int, 
                        original_call_id: str, retry_count: int, success: bool, 
                        error_message: str = None) -> 'ToolCallAnalytics':
        """Track a tool call retry attempt."""
        try:
            # Find or create analytics record
            analytics = self.db.query(ToolCallAnalytics).filter(
                ToolCallAnalytics.tool_id == tool_id,
                ToolCallAnalytics.agent_id == agent_id,
                ToolCallAnalytics.ecosystem_id == ecosystem_id
            ).first()
            
            if not analytics:
                analytics = ToolCallAnalytics(
                    tool_id=tool_id,
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    usage_count=0,
                    success_count=0,
                    error_count=0,
                    avg_response_time_ms=None,
                    last_used_at=datetime.utcnow()
                )
                self.db.add(analytics)
                self.db.flush()
            
            # Update retry tracking (we'll add retry_count field later)
            # For now, we'll track it in the tool_output field
            retry_data = {
                "retry_count": retry_count,
                "original_call_id": original_call_id,
                "success": success,
                "error_message": error_message,
                "timestamp": datetime.utcnow().isoformat()
            }
            
            # Update the analytics record
            analytics.usage_count += 1
            if success:
                analytics.success_count += 1
            else:
                analytics.error_count += 1
            
            # Update last used timestamp
            analytics.last_used_at = datetime.utcnow()
            analytics.updated_at = datetime.utcnow()
            
            self.db.commit()
            self.db.refresh(analytics)
            
            logger.info(f"Tracked tool retry: {tool_id} by agent {agent_id} - retry {retry_count} - {'success' if success else 'error'}")
            
            return analytics
            
        except Exception as e:
            logger.error(f"Failed to track tool retry: {e}")
            self.db.rollback()
            raise
    
    def get_tool_analytics(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        tool_id: Optional[str] = None,
        limit: int = 100
    ) -> List[ToolUsageAnalytics]:
        """
        Get tool usage analytics with optional filters.
        
        Args:
            ecosystem_id: Filter by ecosystem
            agent_id: Filter by agent
            tool_id: Filter by specific tool
            limit: Maximum number of records to return
            
        Returns:
            List of ToolUsageAnalytics records
        """
        try:
            query = self.db.query(ToolUsageAnalytics)
            
            if ecosystem_id:
                query = query.filter(ToolUsageAnalytics.ecosystem_id == ecosystem_id)
            if agent_id:
                query = query.filter(ToolUsageAnalytics.agent_id == agent_id)
            if tool_id:
                query = query.filter(ToolUsageAnalytics.tool_id == tool_id)
            
            return query.order_by(desc(ToolUsageAnalytics.usage_count)).limit(limit).all()
            
        except Exception as e:
            logger.error(f"Failed to get tool analytics: {e}")
            raise
    
    def get_tool_performance_summary(
        self,
        ecosystem_id: Optional[int] = None,
        days: int = 30
    ) -> Dict[str, Any]:
        """
        Get a summary of tool performance across the platform.
        
        Args:
            ecosystem_id: Filter by ecosystem (None for all ecosystems)
            days: Number of days to look back
            
        Returns:
            Dictionary containing performance summary
        """
        try:
            since_date = datetime.utcnow() - timedelta(days=days)
            
            query = self.db.query(ToolUsageAnalytics)
            if ecosystem_id:
                query = query.filter(ToolUsageAnalytics.ecosystem_id == ecosystem_id)
            
            query = query.filter(ToolUsageAnalytics.last_used_at >= since_date)
            
            analytics = query.all()
            
            if not analytics:
                return {
                    "total_tools": 0,
                    "total_calls": 0,
                    "success_rate": 0.0,
                    "avg_response_time": 0,
                    "most_used_tools": [],
                    "error_prone_tools": []
                }
            
            # Calculate summary statistics
            total_tools = len(analytics)
            total_calls = sum(a.usage_count for a in analytics)
            total_successes = sum(a.success_count for a in analytics)
            success_rate = (total_successes / total_calls) if total_calls > 0 else 0.0
            
            # Calculate weighted average response time
            total_weighted_time = sum(a.avg_response_time_ms * a.usage_count for a in analytics if a.avg_response_time_ms)
            avg_response_time = int(total_weighted_time / total_calls) if total_calls > 0 else 0
            
            # Most used tools
            most_used = sorted(analytics, key=lambda x: x.usage_count, reverse=True)[:5]
            most_used_tools = [
                {
                    "tool_id": a.tool_id,
                    "usage_count": a.usage_count,
                    "success_rate": (a.success_count / a.usage_count) if a.usage_count > 0 else 0.0,
                    "avg_response_time": a.avg_response_time_ms or 0
                }
                for a in most_used
            ]
            
            # Error prone tools (tools with high error rate)
            error_prone = [
                a for a in analytics 
                if a.usage_count > 0 and (a.error_count / a.usage_count) > 0.1
            ]
            error_prone_tools = [
                {
                    "tool_id": a.tool_id,
                    "error_rate": (a.error_count / a.usage_count) if a.usage_count > 0 else 0.0,
                    "error_count": a.error_count,
                    "total_calls": a.usage_count
                }
                for a in sorted(error_prone, key=lambda x: x.error_count / x.usage_count, reverse=True)
            ]
            
            return {
                "total_tools": total_tools,
                "total_calls": total_calls,
                "success_rate": round(success_rate * 100, 2),
                "avg_response_time": avg_response_time,
                "most_used_tools": most_used_tools,
                "error_prone_tools": error_prone_tools[:5],
                "period_days": days
            }
            
        except Exception as e:
            logger.error(f"Failed to get tool performance summary: {e}")
            raise
    
    def get_agent_tool_usage(
        self,
        agent_id: int,
        days: int = 30
    ) -> Dict[str, Any]:
        """
        Get tool usage patterns for a specific agent.
        
        Args:
            agent_id: ID of the agent
            days: Number of days to look back
            
        Returns:
            Dictionary containing agent's tool usage patterns
        """
        try:
            since_date = datetime.utcnow() - timedelta(days=days)
            
            analytics = self.db.query(ToolUsageAnalytics).filter(
                and_(
                    ToolUsageAnalytics.agent_id == agent_id,
                    ToolUsageAnalytics.last_used_at >= since_date
                )
            ).all()
            
            if not analytics:
                return {
                    "agent_id": agent_id,
                    "tools_used": 0,
                    "total_calls": 0,
                    "success_rate": 0.0,
                    "tool_breakdown": [],
                    "period_days": days
                }
            
            total_calls = sum(a.usage_count for a in analytics)
            total_successes = sum(a.success_count for a in analytics)
            success_rate = (total_successes / total_calls) if total_calls > 0 else 0.0
            
            tool_breakdown = [
                {
                    "tool_id": a.tool_id,
                    "usage_count": a.usage_count,
                    "success_count": a.success_count,
                    "error_count": a.error_count,
                    "success_rate": (a.success_count / a.usage_count) if a.usage_count > 0 else 0.0,
                    "avg_response_time": a.avg_response_time_ms or 0,
                    "last_used": a.last_used_at.isoformat() if a.last_used_at else None
                }
                for a in sorted(analytics, key=lambda x: x.usage_count, reverse=True)
            ]
            
            return {
                "agent_id": agent_id,
                "tools_used": len(analytics),
                "total_calls": total_calls,
                "success_rate": round(success_rate * 100, 2),
                "tool_breakdown": tool_breakdown,
                "period_days": days
            }
            
        except Exception as e:
            logger.error(f"Failed to get agent tool usage: {e}")
            raise
    
    def get_ecosystem_tool_trends(
        self,
        ecosystem_id: int,
        days: int = 30
    ) -> Dict[str, Any]:
        """
        Get tool usage trends for an ecosystem over time.
        
        Args:
            ecosystem_id: ID of the ecosystem
            days: Number of days to look back
            
        Returns:
            Dictionary containing trend data
        """
        try:
            # This would require additional time-series data
            # For now, return basic analytics
            summary = self.get_tool_performance_summary(ecosystem_id, days)
            
            # Add trend indicators (simplified)
            trends = {
                "growing_tools": [],  # Tools with increasing usage
                "declining_tools": [],  # Tools with decreasing usage
                "stable_tools": []  # Tools with consistent usage
            }
            
            # This is a placeholder - in a real implementation, you'd analyze
            # historical data to determine trends
            for tool in summary["most_used_tools"]:
                trends["stable_tools"].append(tool["tool_id"])
            
            return {
                **summary,
                "trends": trends
            }
            
        except Exception as e:
            logger.error(f"Failed to get ecosystem tool trends: {e}")
            raise

def get_tool_analytics_service(db_session: Session) -> ToolAnalyticsService:
    """Factory function to create a ToolAnalyticsService instance."""
    return ToolAnalyticsService(db_session)

```

## Documentation

### docs\architecture\CONVERSATION_FLOW_ANALYSIS.md
**Size:** 13787 bytes | **Lines:** 493 | **Modified:** 2025-08-08T15:30:21.818602

```
# LaborForge Conversation Flow Analysis

## Overview

This document provides a comprehensive trace through the entire conversation flow in LaborForge, from user input to agent response. It covers all entry points, components, data flow, and potential outputs.

## Table of Contents

1. [Entry Points](#entry-points)
2. [Frontend Components](#frontend-components)
3. [API Layer](#api-layer)
4. [Agent System](#agent-system)
5. [Tool System](#tool-system)
6. [Prompt Assembly](#prompt-assembly)
7. [Response Processing](#response-processing)
8. [Data Flow Diagrams](#data-flow-diagrams)
9. [Potential Issues](#potential-issues)

---

## Entry Points

### 1. Primary Chat Interface (`/chat`)
- **Location**: `frontend/src/pages/ChatPage.tsx`
- **Purpose**: Main chat interface for user-agent conversations
- **Components**:
  - Agent selection dropdown
  - Model/provider display
  - Streaming mode toggle
  - Chat window
- **Data Sources**:
  - `getAgents()` - Fetches available agents
  - `getSettings()` - Fetches ecosystem settings
  - `getPrimaryAgent()` - Fetches default agent

### 2. Conversation Viewer (`/conversations/:id`)
- **Location**: `frontend/src/pages/ConversationViewerPage.tsx`
- **Purpose**: View existing conversations
- **Components**:
  - Message history display
  - Continue conversation functionality
- **Data Sources**:
  - `getConversationDetails()` - Fetches conversation data
  - `getMessages()` - Fetches message history

### 3. Settings Test Model Tab
- **Location**: `frontend/src/pages/SettingsPage.tsx`
- **Purpose**: Direct model testing without agent context
- **Components**:
  - Provider/model selection
  - Test prompt input
  - Response display
- **Data Sources**:
  - `testModel()` - Direct model testing
  - `testModelStream()` - Streaming model testing

### 4. Prompt Builder (`/prompt-builder`)
- **Location**: `frontend/src/pages/PromptBuilderPage.tsx`
- **Purpose**: Visual prompt assembly and testing
- **Components**:
  - System prompt editor
  - Ecosystem prompt editor
  - Agent instructions editor
  - Tool selection
  - Live preview
- **Data Sources**:
  - `getAgents()` - Agent selection
  - `getEcosystemTools()` - Tool selection

---

## Frontend Components

### 1. ChatWindow Component
- **Location**: `frontend/src/components/ChatWindow.tsx`
- **Purpose**: Main chat interface handler
- **Key Functions**:
  - `handleAgentChat()` - Agent-based conversations
  - `handleDirectModelChat()` - Direct model conversations
  - `handleSubmit()` - Message submission
- **State Management**:
  - Messages array
  - Loading states
  - Error handling
  - Tool usage display
  - Reasoning display
  - Raw response debugging

### 2. StreamingChatHandler Hook
- **Location**: `frontend/src/components/StreamingChatHandler.tsx`
- **Purpose**: Handles streaming response processing
- **Data Types Processed**:
  - `content` - Main response text
  - `reasoning` - Chain-of-thought reasoning
  - `tool_usage` - Tool usage events
  - `tool_usage_details` - Detailed tool information
  - `raw_response` - Raw LLM output
  - `debug_context` - Debug information
  - `end` - Stream completion

### 3. ConversationHandler Hook
- **Location**: `frontend/src/components/ConversationHandler.tsx`
- **Purpose**: Manages conversation state and persistence
- **Functions**:
  - Conversation creation
  - Message loading
  - Conversation switching
  - Memory management

### 4. MessageRenderer Component
- **Location**: `frontend/src/components/MessageRenderer.tsx`
- **Purpose**: Renders different message types
- **Features**:
  - User vs agent message styling
  - Tool usage display
  - Reasoning display
  - Debug information (superadmin only)

---

## API Layer

### 1. Conversation Endpoints
- **Location**: `modules/api/conversations.py`
- **Key Endpoints**:
  - `POST /api/conversations/{id}/messages` - Non-streaming messages
  - `POST /api/conversations/{id}/messages/stream` - Streaming messages
  - `GET /api/conversations/{id}/messages` - Message history
  - `GET /api/conversations/{id}/details` - Conversation details

### 2. Agent Endpoints
- **Location**: `modules/api/agents.py`
- **Key Endpoints**:
  - `GET /api/agents` - List agents
  - `POST /api/agents` - Create agent
  - `PUT /api/agents/{id}` - Update agent
  - `DELETE /api/agents/{id}` - Delete agent

### 3. Settings Endpoints
- **Location**: `modules/api/settings.py`
- **Key Endpoints**:
  - `GET /api/settings` - Get settings
  - `PUT /api/settings` - Update settings
  - `POST /api/settings/providers/{provider}/models/{model}/test` - Test model
  - `POST /api/settings/providers/{provider}/models/{model}/test-stream` - Test model streaming

### 4. Tool Endpoints
- **Location**: `modules/api/tools.py`
- **Key Endpoints**:
  - `GET /api/tools/registry` - Tool registry
  - `GET /api/ecosystems/{slug}/tools` - Ecosystem tools
  - `GET /api/tools/agent/{id}` - Agent tools
  - `POST /api/tools/agent/{id}/configure/{tool_id}` - Configure agent tool

---

## Agent System

### 1. LangChain Agent Creation
- **Location**: `modules/langchain_agents.py`
- **Key Classes**:
  - `LangChainAgentWithTools` - Main agent class
  - `AdaptiveAgentFactory` - Agent factory
  - `AgentCapabilityManager` - Capability detection
  - `AdaptiveResponseParser` - Response parsing

### 2. Agent Configuration Flow
```
1. Agent Config Creation (conversations.py:630-648)
   ├── Provider/Model Selection
   ├── Tool Configuration
   ├── Ecosystem ID
   ├── Agent Instructions
   └── Temperature/Confidence

2. Capability Detection (capability_detector.py)
   ├── Runtime Testing
   ├── Cached Results
   └── Fallback Capabilities

3. Agent Type Selection (langchain_agents.py:1425-1462)
   ├── function_calling (OpenAI Functions)
   ├── react (ReAct Agent)
   └── conversational (Simple Chat)

4. Agent Creation (langchain_agents.py:585-620)
   ├── Tool Loading
   ├── Memory Setup
   ├── System Prompt Assembly
   └── LLM Configuration
```

### 3. Tool Loading Process
```
1. Database Query (conversations.py:880-895)
   ├── Ecosystem Tool Configs
   ├── Agent Tool Configs
   └── Tool Name Processing

2. Tool Instantiation (langchain_tools.py:120-158)
   ├── get_tools_by_names()
   ├── Tool Class Creation
   └── Ecosystem ID Binding

3. Tool Integration (langchain_agents.py:254-270)
   ├── Tool List Creation
   ├── Tool Description Extraction
   └── System Prompt Integration
```

---

## Tool System

### 1. Available Tools
- **Location**: `modules/langchain_tools.py`
- **Tools**:
  - `TavilySearchTool` - Web search
  - `browser_tool` - Web browsing
  - `wikipedia_tool` - Wikipedia search

### 2. Tool Configuration Hierarchy
```
System Level (ToolRegistry)
├── Tool Definitions
├── Global Settings
└── Default Configurations

Ecosystem Level (EcosystemToolConfig)
├── Tool Enablement
├── API Key Configuration
└── Usage Limits

Agent Level (AgentToolConfig)
├── Tool Enablement
├── Usage Prompts
└── Custom Instructions
```

### 3. Tool Execution Flow
```
1. Tool Selection (Agent Decision)
   ├── Thought Process
   ├── Tool Name Selection
   └── Input Preparation

2. Tool Execution (langchain_tools.py)
   ├── Input Validation
   ├── API Call
   ├── Response Processing
   └── Error Handling

3. Result Integration
   ├── Response Parsing
   ├── Context Integration
   └── Final Answer Generation
```

---

## Prompt Assembly

### 1. System Prompt Assembly (langchain_agents.py:809-940)
```
1. System Context (Settings Manager)
   ├── Global System Prompt
   ├── Platform Capabilities
   └── Response Framework

2. Ecosystem Context (Settings Manager)
   ├── Ecosystem-Specific Prompts
   ├── Business Rules
   └── Domain Knowledge

3. Agent Context (Agent Configuration)
   ├── Agent Instructions
   ├── Persona Definition
   └── Behavioral Guidelines

4. Tool Context (Tool Registry)
   ├── Available Tools List
   ├── Tool Descriptions
   └── Usage Instructions

5. Tool-Specific Instructions (Database)
   ├── When to Use Prompts
   ├── How to Use Prompts
   └── Custom Instructions
```

### 2. Prompt Builder Integration
- **Location**: `frontend/src/components/prompt-builder/LaborForgeGraphBuilder.tsx`
- **Purpose**: Visual prompt assembly
- **Components**:
  - System prompt editor
  - Ecosystem prompt editor
  - Agent instructions editor
  - Tool selection interface
  - Live preview

---

## Response Processing

### 1. Message Processor (message_processor.py)
```
1. Raw Response Processing
   ├── Content Extraction
   ├── Reasoning Extraction
   └── Tool Usage Extraction

2. Metadata Generation
   ├── Response Metrics
   ├── Performance Analysis
   └── Debug Information

3. Content Cleaning
   ├── LLM Artifact Removal
   ├── Format Standardization
   └── Quality Validation
```

### 2. Streaming Response Processing
```
1. Chunk Processing (StreamingChatHandler.tsx)
   ├── Content Chunks
   ├── Reasoning Chunks
   ├── Tool Usage Events
   └── Debug Information

2. State Management
   ├── Streaming Message Buffer
   ├── Tool Usage Tracking
   ├── Reasoning Accumulation
   └── Debug Context Storage

3. UI Updates
   ├── Real-time Content Display
   ├── Tool Usage Indicators
   ├── Reasoning Display
   └── Debug Information
```

---

## Data Flow Diagrams

### 1. User Input Flow
```
User Input (ChatWindow)
    ↓
Message Validation
    ↓
API Request (sendConversationMessageStream)
    ↓
Backend Processing (conversations.py)
    ↓
Agent Creation (AdaptiveAgentFactory)
    ↓
Tool Loading (langchain_tools.py)
    ↓
Prompt Assembly (langchain_agents.py)
    ↓
LLM Call (Provider-specific)
    ↓
Response Processing (message_processor.py)
    ↓
Streaming Response (StreamingChatHandler)
    ↓
UI Update (MessageRenderer)
```

### 2. Tool Usage Flow
```
Agent Decision (Thought Process)
    ↓
Tool Selection (Available Tools)
    ↓
Tool Execution (langchain_tools.py)
    ↓
API Call (External Service)
    ↓
Result Processing
    ↓
Context Integration
    ↓
Final Answer Generation
    ↓
Response Streaming
```

### 3. Settings Integration Flow
```
Settings Page (SettingsPage.tsx)
    ↓
Provider Configuration
    ↓
Model Discovery (settings.py)
    ↓
Capability Detection (capability_detector.py)
    ↓
Agent Configuration (agents.py)
    ↓
Tool Configuration (tools.py)
    ↓
Ecosystem Settings (cascading_config.py)
    ↓
Runtime Application
```

---

## Potential Issues

### 1. Tool Loading Issues
- **Problem**: Tool names not matching between frontend and backend
- **Location**: `modules/api/conversations.py:890-895`
- **Fix**: Ensure consistent tool naming across all layers

### 2. Agent Type Selection Issues
- **Problem**: Incorrect agent type selection despite capabilities
- **Location**: `modules/langchain_agents.py:585-620`
- **Fix**: Proper capability detection and agent type selection

### 3. Prompt Assembly Issues
- **Problem**: Incomplete prompt assembly
- **Location**: `modules/langchain_agents.py:809-940`
- **Fix**: Ensure all prompt sections are properly assembled

### 4. Response Processing Issues
- **Problem**: Reasoning/tool usage not properly extracted
- **Location**: `modules/message_processor.py:100-150`
- **Fix**: Improved regex patterns and extraction logic

### 5. Streaming Issues
- **Problem**: Incomplete streaming response handling
- **Location**: `frontend/src/components/StreamingChatHandler.tsx`
- **Fix**: Proper chunk processing and state management

---

## Key Configuration Points

### 1. Agent Configuration
- **Provider/Model Selection**: Determines LLM capabilities
- **Tool Configuration**: Enables tool usage
- **Instructions**: Defines agent behavior
- **Temperature**: Controls response creativity

### 2. Tool Configuration
- **System Level**: Global tool definitions
- **Ecosystem Level**: Tool enablement and API keys
- **Agent Level**: Tool-specific instructions

### 3. Prompt Configuration
- **System Context**: Platform capabilities and rules
- **Ecosystem Context**: Business domain knowledge
- **Agent Context**: Behavioral guidelines
- **Tool Context**: Available tools and usage

### 4. Response Configuration
- **Streaming Mode**: Real-time response display
- **Debug Mode**: Detailed response information
- **Tool Usage Display**: Tool execution feedback
- **Reasoning Display**: Chain-of-thought visibility

---

## Debugging Points

### 1. Logging Locations
- **Agent Creation**: `modules/langchain_agents.py:585-620`
- **Tool Loading**: `modules/langchain_tools.py:120-158`
- **Prompt Assembly**: `modules/langchain_agents.py:809-940`
- **Response Processing**: `modules/message_processor.py:29-67`
- **Streaming**: `frontend/src/components/StreamingChatHandler.tsx:25-100`

### 2. Debug Information
- **Raw Response**: Complete LLM output
- **Debug Context**: Full prompt and configuration
- **Tool Usage Details**: Tool execution information
- **Reasoning Details**: Chain-of-thought process
- **Performance Metrics**: Response time and token usage

### 3. Error Handling
- **API Errors**: Network and authentication issues
- **Tool Errors**: External service failures
- **Agent Errors**: LLM and capability issues
- **UI Errors**: Frontend rendering problems

---

This analysis provides a comprehensive view of the conversation flow in LaborForge, identifying all components, data flows, and potential issues that could affect tool usage and agent behavior. 
```

## Critical Integration Points

### 1. Frontend → Backend WebSocket
- **File:** `frontend/src/services/realtimeVoiceChatService.ts`
- **Endpoint:** `wss://laborforge.local:8080/api/elevenlabs/realtime/{ecosystemId}/{conversationId}`
- **Status:** ✅ Working

### 2. Backend WebSocket → Voice Service
- **File:** `modules/api/elevenlabs_realtime.py`
- **Service:** `modules/services/realtime_voice_chat_service.py`
- **Status:** ✅ Working

### 3. Voice Service → ElevenLabs STT
- **File:** `tools/voice/transcribe_audio.py`
- **API:** `https://api.elevenlabs.io/v1/speech-to-text`
- **Status:** ❌ BROKEN (400 Bad Request)

### 4. Voice Service → Agent System
- **File:** `modules/services/realtime_voice_chat_service.py`
- **Integration:** Missing connection to `modules/api/conversations.py`
- **Status:** ❌ NOT INTEGRATED

### 5. Agent System → TTS
- **File:** `tools/voice/speak_text.py`
- **Status:** ❌ NOT INTEGRATED

## Error Analysis

### Current Errors

1. **ElevenLabs STT API 400 Bad Request**
   - **Location:** `tools/voice/transcribe_audio.py:_transcribe_audio()`
   - **Cause:** Incorrect audio format or request parameters
   - **Impact:** Blocks all voice transcription

2. **Agent Integration Missing**
   - **Location:** `modules/services/realtime_voice_chat_service.py`
   - **Cause:** Voice service doesn't integrate with existing agent system
   - **Impact:** No agent responses even if transcription worked

3. **Analytics Foreign Key Constraint**
   - **Location:** `tools/voice/base.py:_track_voice_analytics()`
   - **Cause:** Using invalid agent_id=0
   - **Impact:** Analytics tracking fails

## Recommended Fixes

### Priority 1: Fix ElevenLabs STT API
1. Debug audio format conversion (Browser → WAV → ElevenLabs)
2. Verify request parameters match ElevenLabs API spec
3. Add proper error handling and logging

### Priority 2: Integrate with Agent System
1. Connect voice service to existing conversation system
2. Use `_generate_agent_response()` for processing
3. Integrate voice messages with chat history

### Priority 3: Complete TTS Integration
1. Connect agent responses to TTS service
2. Stream audio responses back to frontend
3. Implement proper audio playback

## Alternative Approaches

### Option A: Fix Current Implementation
- **Effort:** High
- **Risk:** High
- **Result:** Complex, isolated voice system

### Option B: Integrate with Existing Chat
- **Effort:** Medium
- **Risk:** Low
- **Result:** Voice overlay on existing chat system

### Option C: Simplified Voice Chat
- **Effort:** Low
- **Risk:** Low
- **Result:** Basic voice input/output with existing agents

## Testing Strategy

### Unit Tests Needed
1. Audio format conversion
2. ElevenLabs API request format
3. WebSocket message handling
4. Agent integration

### Integration Tests Needed
1. End-to-end voice chat flow
2. Error handling and recovery
3. Performance under load

## Conclusion

The LaborForge voice chat system has a solid foundation but requires significant
integration work to be functional. The main issues are:

1. **ElevenLabs STT API integration is broken**
2. **Voice service is isolated from existing agent system**
3. **Audio format pipeline needs debugging**

**Recommendation:** Fix the STT API integration first, then integrate with
the existing agent system for a proper end-to-end voice chat experience.
