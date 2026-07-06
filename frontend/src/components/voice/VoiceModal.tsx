import React, { useCallback, useEffect, useRef, useState } from 'react'
import AutoModeIcon from '@mui/icons-material/AutoMode'
import CloseIcon from '@mui/icons-material/Close'
import HearingIcon from '@mui/icons-material/Hearing'
import InsightsIcon from '@mui/icons-material/Insights'
import Mic from '@mui/icons-material/Mic'
import MicOff from '@mui/icons-material/MicOff'
import SettingsIcon from '@mui/icons-material/Settings'
import VolumeOff from '@mui/icons-material/VolumeOff'
import VolumeUp from '@mui/icons-material/VolumeUp'
import {
  Alert,
  Avatar,
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  FormControlLabel,
  Grid,
  IconButton,
  InputLabel,
  LinearProgress,
  MenuItem,
  Paper,
  Select,
  Stack,
  Switch,
  ToggleButton,
  ToggleButtonGroup,
  Typography
} from '@mui/material'
import {
  MicrophoneDevice,
  VoiceConfig,
  VoiceService,
  VoiceSettings,
  VoiceState
} from '../../services/voiceService'
import { getConversationDetails } from '../../api'
import VoiceInline from './VoiceInline'
import { GameChip, GameDialog, GameTooltip } from '../game'
/**
 * Real-time voice chat modal using WebSocket and RealTimeTTS.
 * Integrates with existing UI components and styling.
 */

interface VoiceModalProps {
  open: boolean;
  onClose: () => void;
  conversationId?: number | null;
  conversationSlug?: string;
  ecosystemId: number;
  agentId: number;
  agentName: string;
}

type VoiceMode = 'push_to_talk' | 'auto_turn';

export default function VoiceModal({
  open,
  onClose,
  conversationId,
  conversationSlug,
  ecosystemId,
  agentId,
  agentName
}: VoiceModalProps) {
  const voiceServiceRef = useRef<VoiceService | null>(null);
  const [resolvedConversationId, setResolvedConversationId] = useState<number | null>(conversationId ?? null)
  const [state, setState] = useState<VoiceState>({
    isConnected: false,
    isRecording: false,
    isProcessing: false,
    transcript: "",
    agentResponse: "",
    error: null,
    audioLevel: 0
  });
  
  const [transcript, setTranscript] = useState("");
  const [agentResponse, setAgentResponse] = useState("");
  const [voiceSettings, setVoiceSettings] = useState<VoiceSettings | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [latencyMs, setLatencyMs] = useState<number | null>(null);
  const pressedRef = useRef<boolean>(false);
  const [microphones, setMicrophones] = useState<MicrophoneDevice[]>([]);
  const [selectedMic, setSelectedMic] = useState<string | ''>('');
  const [analysisEnabled, setAnalysisEnabled] = useState<boolean>(false);
  const [voiceMode, setVoiceMode] = useState<VoiceMode>('push_to_talk');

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
  
  useEffect(() => {
    // Load persisted UI prefs
    const savedAnalysis = localStorage.getItem('lf_voice_analysis_enabled');
    const savedMode = localStorage.getItem('lf_voice_mode') as VoiceMode | null;
    if (savedAnalysis != null) {
      setAnalysisEnabled(savedAnalysis === 'true');
    }
    if (savedMode === 'push_to_talk' || savedMode === 'auto_turn') {
      setVoiceMode(savedMode);
    }
  }, []);
  
  useEffect(() => {
    // IMPORTANT: Do not initialize voice without a real conversation.
    // Rendering a modal with conversationId=0 (or null) causes WS auth/404 churn.
    if (open && (!resolvedConversationId || resolvedConversationId <= 0)) {
      setState(prev => ({
        ...prev,
        error: 'Start a chat first to begin voice mode',
        isConnected: false,
      }))
      return
    }

    if (open && !voiceServiceRef.current) {
      voiceServiceRef.current = new VoiceService();
      
      // Set up event handlers
      voiceServiceRef.current.setOnStateChange(setState);
      voiceServiceRef.current.setOnTranscript(setTranscript);
      voiceServiceRef.current.setOnAgentResponse(setAgentResponse);
      voiceServiceRef.current.setOnError((error) => {
        console.error('Voice service error:', error);
      });
      voiceServiceRef.current.setOnAudioLevel((level) => {
        // Audio level is handled by the state update
      });
      // Simple perceived latency: mark processing start/end
      const startAt = { t: 0 } as { t: number };
      voiceServiceRef.current.setOnTranscript((txt: string) => {
        if (txt && !state.isProcessing) {
          startAt.t = performance.now();
        }
        setTranscript(txt);
      });
      voiceServiceRef.current.setOnAgentResponse((resp: string) => {
        setAgentResponse(resp);
        if (startAt.t) {
          setLatencyMs(Math.round(performance.now() - startAt.t));
        }
      });
      
      // Initialize
      const config: VoiceConfig = {
        conversationId: resolvedConversationId,
        ecosystemId,
        agentId,
        agentName
      };
      
      voiceServiceRef.current.initialize(config).then(async () => {
        // Load voice settings
        const settings = await voiceServiceRef.current?.getSettings();
        if (settings) {
          setVoiceSettings(settings);
        }
        // Load microphone list
        const mics = await voiceServiceRef.current?.getMicrophones();
        if (mics) {
          setMicrophones(mics);
          const saved = localStorage.getItem('lf_preferred_mic') || '';
          // If saved device is not found in list, choose first available
          const validSaved = mics.find(m => m.deviceId === saved) ? saved : (mics[0]?.deviceId || '');
          setSelectedMic(validSaved);
          if (validSaved && validSaved !== saved) {
            localStorage.setItem('lf_preferred_mic', validSaved);
          }
        }
      }).catch((error) => {
        console.error('Failed to initialize voice service:', error);
      });
    }
    
    return () => {
      if (voiceServiceRef.current) {
        voiceServiceRef.current.disconnect();
        voiceServiceRef.current = null;
      }
    };
  }, [open, resolvedConversationId, ecosystemId, agentId, agentName]);

  const handleStartRecording = useCallback(async () => {
    if (voiceServiceRef.current) {
      await voiceServiceRef.current.startRecording();
    }
  }, []);
  
  const handleStopRecording = useCallback(async () => {
    if (voiceServiceRef.current) {
      await voiceServiceRef.current.stopRecording();
    }
  }, []);

  // Push‑to‑talk: hold Space to speak (does not remove click controls)
  useEffect(() => {
    if (!open) return;
    const handleKeyDown = async (e: KeyboardEvent) => {
      if (e.code === 'Space' && !pressedRef.current) {
        pressedRef.current = true;
        e.preventDefault();
        if (!state.isRecording) {
          await handleStartRecording();
        }
      }
    };
    const handleKeyUp = async (e: KeyboardEvent) => {
      if (e.code === 'Space') {
        e.preventDefault();
        pressedRef.current = false;
        if (state.isRecording) {
          await handleStopRecording();
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('keyup', handleKeyUp);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('keyup', handleKeyUp);
    };
  }, [open, state.isRecording, handleStartRecording, handleStopRecording]);
  
  const handleClose = useCallback(() => {
    if (voiceServiceRef.current) {
      voiceServiceRef.current.disconnect();
      voiceServiceRef.current = null;
    }
    onClose();
  }, [onClose]);
  
  const handleToggleSettings = useCallback(() => {
    setShowSettings(!showSettings);
  }, [showSettings]);

  const handleToggleAnalysis = useCallback((checked: boolean) => {
    setAnalysisEnabled(checked);
    localStorage.setItem('lf_voice_analysis_enabled', String(checked));
  }, []);

  const handleChangeVoiceMode = useCallback((_: any, newMode: VoiceMode | null) => {
    if (!newMode) return;
    setVoiceMode(newMode);
    localStorage.setItem('lf_voice_mode', newMode);
  }, []);
  
  const getConnectionStatusColor = () => {
    if (state.isConnected) return "success";
    if (state.error) return "error";
    return "warning";
  };
  
  const getConnectionStatusText = () => {
    if (state.isConnected) return "Connected";
    if (state.error) return "Error";
    return "Connecting...";
  };
  
  return (
    <GameDialog compat 
      open={open} 
      onClose={handleClose} 
      maxWidth="md" 
      fullWidth
      PaperProps={{
        sx: {
          minHeight: '500px',
          bgcolor: 'var(--game-surface-medium)',
          backgroundImage: 'linear-gradient(135deg, color-mix(in srgb, var(--game-surface-medium) 92%, var(--game-primary)) 0%, var(--game-surface-dark) 100%)',
          color: 'var(--game-text-primary)',
          border: '1px solid var(--game-border-medium)',
        }
      }}
    >
      <DialogTitle sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', pb: 1 }}>
        <Stack direction="row" spacing={2} alignItems="center">
          <Avatar sx={{ width: 32, height: 32 }}>{(agentName || 'A').substring(0,1)}</Avatar>
          <Typography variant="h6" component="span">
            Voice Chat with {agentName}
          </Typography>
          <GameChip label={getConnectionStatusText()} color={getConnectionStatusColor()} size="small" />
          {latencyMs !== null && (
            <GameChip label={`~${latencyMs} ms`} size="small" variant="outlined" />
          )}
        </Stack>

        <Box sx={{ display: 'flex', gap: 2, alignItems: 'center' }}>
          <GameTooltip title="Realtime Analysis (Preview)">
            <span>
              <FormControlLabel
                control={
                  <Switch
                    checked={analysisEnabled}
                    onChange={(e) => handleToggleAnalysis(e.target.checked)}
                    color="primary"
                  />
                }
                label={<Stack direction="row" spacing={1} alignItems="center"><InsightsIcon fontSize="small" /> <span>Realtime analysis</span></Stack>}
              />
            </span>
          </GameTooltip>
          <GameTooltip title="Voice Settings">
            <span>
              <IconButton onClick={handleToggleSettings} size="small">
                <SettingsIcon />
              </IconButton>
            </span>
          </GameTooltip>
          <GameTooltip title="Close">
            <span>
              <IconButton onClick={handleClose} size="small">
                <CloseIcon />
              </IconButton>
            </span>
          </GameTooltip>
        </Box>
      </DialogTitle>
      
      <DialogContent sx={{ pt: 2 }}>
        {resolvedConversationId ? (
          <VoiceInline conversationId={resolvedConversationId} ecosystemId={ecosystemId} agentId={agentId} agentName={agentName} />
        ) : (
          <Typography variant="body2" color="text.secondary">
            Resolving conversation for voice mode...
          </Typography>
        )}
      </DialogContent>
      
      <DialogActions sx={{ px: 3, pb: 3, justifyContent: 'flex-end' }}>
        <Button onClick={handleClose} variant="outlined">Close</Button>
      </DialogActions>
    </GameDialog>
  );
}
