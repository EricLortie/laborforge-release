import React, { useCallback, useEffect, useRef, useState } from 'react'
import AutoModeIcon from '@mui/icons-material/AutoMode'
import CloseIcon from '@mui/icons-material/Close'
import HearingIcon from '@mui/icons-material/Hearing'
import InsightsIcon from '@mui/icons-material/Insights'
import Mic from '@mui/icons-material/Mic'
import MicOff from '@mui/icons-material/MicOff'
import SettingsIcon from '@mui/icons-material/Settings'
import {
  Avatar,
  Box,
  Button,
  Collapse,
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
  Typography
} from '@mui/material'
import { GameChip, GameTooltip } from '../game'
import {
  MicrophoneDevice,
  VoiceConfig,
  VoiceService,
  VoiceSettings,
  VoiceState
} from '../../services/voiceService'

interface VoiceInlineProps {
  conversationId: number;
  ecosystemId: number;
  agentId: number;
  agentName: string;
  /** When true, connect to voice WS in public mode (no token required; `public=true`). */
  isPublicAgent?: boolean;
  variant?: 'inline' | 'footer';
  onExitVoice?: () => void;
  // Optional callbacks to bubble transcript/assistant into outer chat list
  onTranscriptMessage?: (text: string) => void;
  onAgentMessage?: (text: string) => void;
  // Callback when agent starts/stops processing (for thinking indicator)
  onProcessingChange?: (isProcessing: boolean) => void;
  // Whether to render the small local preview cards under the footer
  showPreview?: boolean;
  // Callback to expose audio element for wireframe animation
  onAudioElementChange?: (element: HTMLAudioElement | null) => void;
}

type VoiceMode = 'push_to_talk' | 'auto_turn';

export default function VoiceInline({
  conversationId,
  ecosystemId,
  agentId,
  agentName,
  isPublicAgent = false,
  variant = 'inline',
  onExitVoice,
  onTranscriptMessage,
  onAgentMessage,
  onProcessingChange,
  showPreview = true,
  onAudioElementChange,
}: VoiceInlineProps) {
  const voiceServiceRef = useRef<VoiceService | null>(null);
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
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [isTtsPlaying, setIsTtsPlaying] = useState<boolean>(false);

  useEffect(() => {
    const savedAnalysis = localStorage.getItem('lf_voice_analysis_enabled');
    const savedMode = localStorage.getItem('lf_voice_mode') as VoiceMode | null;
    if (savedAnalysis != null) setAnalysisEnabled(savedAnalysis === 'true');
    if (savedMode === 'push_to_talk' || savedMode === 'auto_turn') setVoiceMode(savedMode);
  }, []);

  // Notify parent when processing state changes (for thinking indicator)
  // Also add a timeout to auto-clear processing state if stuck
  useEffect(() => {
    if (onProcessingChange) {
      onProcessingChange(state.isProcessing);
    }
    
    // Safety timeout: if processing for more than 60 seconds, assume failure
    let timeoutId: NodeJS.Timeout | null = null;
    if (state.isProcessing) {
      timeoutId = setTimeout(() => {
        console.warn('[VOICE] Processing timeout - forcing processing state to false');
        if (voiceServiceRef.current) {
          // Force reset the voice service state
          voiceServiceRef.current.interruptAudio();
        }
        setState(prev => ({ ...prev, isProcessing: false, error: 'Request timed out' }));
      }, 60000); // 60 second timeout
    }
    
    return () => {
      if (timeoutId) clearTimeout(timeoutId);
    };
  }, [state.isProcessing, onProcessingChange]);

  useEffect(() => {
    if (!voiceServiceRef.current) voiceServiceRef.current = new VoiceService();

    voiceServiceRef.current.setOnStateChange(setState);
    const startAt = { t: 0 } as { t: number };
    voiceServiceRef.current.setOnTranscript((txt: string) => {
      if (txt && !state.isProcessing) startAt.t = performance.now();
      setTranscript(txt);
      if (txt && onTranscriptMessage) {
        console.log('[VOICE][UI] VoiceInline onTranscript -> bubbling to ChatWindow');
        onTranscriptMessage(txt);
      }
    });
    voiceServiceRef.current.setOnAgentResponse((resp: string) => {
      setAgentResponse(resp);
      if (startAt.t) setLatencyMs(Math.round(performance.now() - startAt.t));
      if (resp && onAgentMessage) {
        console.log('[VOICE][UI] VoiceInline onAgentResponse -> bubbling to ChatWindow');
        onAgentMessage(resp);
      }
    });
    voiceServiceRef.current.setOnError((error) => console.error('Voice service error:', error));
    // Bubble TTS lifecycle so ChatWindow can toggle audio placeholders
    voiceServiceRef.current.setOnTtsStart(() => {
      setIsTtsPlaying(true);
      if (onAgentMessage) {
        // Emit empty string to signal start; ChatWindow will flip flags on latest agent message
        onAgentMessage('');
      }
    })
    voiceServiceRef.current.setOnTtsEnd(() => {
      setIsTtsPlaying(false);
      if (onAgentMessage) onAgentMessage('\u0000');
    })
    voiceServiceRef.current.setOnAudioLevel(() => {});

    const config: VoiceConfig = { conversationId, ecosystemId, agentId, agentName, isPublicAgent };
    voiceServiceRef.current.initialize(config).then(async () => {
      const settings = await voiceServiceRef.current?.getSettings();
      if (settings) setVoiceSettings(settings);
      const mics = await voiceServiceRef.current?.getMicrophones();
      if (mics) {
        setMicrophones(mics);
        const saved = localStorage.getItem('lf_preferred_mic') || '';
        const validSaved = mics.find(m => m.deviceId === saved) ? saved : (mics[0]?.deviceId || '');
        setSelectedMic(validSaved);
        if (validSaved && validSaved !== saved) localStorage.setItem('lf_preferred_mic', validSaved);
      }
      // Set up audio element callback for wireframe animation
      if (voiceServiceRef.current && onAudioElementChange) {
        voiceServiceRef.current.setAudioElementCallback(onAudioElementChange);
      }
    }).catch((error) => console.error('Failed to initialize voice service:', error));

    return () => {
      if (voiceServiceRef.current) {
        voiceServiceRef.current.disconnect();
        voiceServiceRef.current = null;
      }
    };
  }, [conversationId, ecosystemId, agentId, agentName]);

  const handleStartRecording = useCallback(async () => {
    if (voiceServiceRef.current) await voiceServiceRef.current.startRecording();
  }, []);

  const handleStopRecording = useCallback(async () => {
    if (voiceServiceRef.current) await voiceServiceRef.current.stopRecording();
  }, []);

  // Push-to-talk: hold Space key (can interrupt TTS)
  useEffect(() => {
    const handleKeyDown = async (e: KeyboardEvent) => {
      // Don't block if TTS is playing - allow interruption
      // Only block if already recording
      if (state.isRecording) return;
      
      if (e.code === 'Space' && !pressedRef.current) {
        pressedRef.current = true;
        e.preventDefault();
        await handleStartRecording();
      }
    };
    const handleKeyUp = async (e: KeyboardEvent) => {
      if (e.code === 'Space') {
        e.preventDefault();
        pressedRef.current = false;
        if (state.isRecording) await handleStopRecording();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('keyup', handleKeyUp);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('keyup', handleKeyUp);
    };
  }, [state.isRecording, handleStartRecording, handleStopRecording]);

  const getConnectionStatusColor = () => {
    if (state.isConnected) return "success" as const;
    if (state.error) return "error" as const;
    return "warning" as const;
  };

  // Footer variant: compact bar used at the bottom of Chat
  if (variant === 'footer') {
    const micLabel = microphones.find(m => m.deviceId === selectedMic)?.label || (selectedMic ? 'Microphone' : 'System Default');
    
    // Determine if controls should be disabled (only settings, not the speak button)
    // The speak button should always be enabled to allow interrupting TTS
    const settingsDisabled = state.isProcessing || state.isRecording;
    const speakDisabled = !state.isConnected || state.isRecording;
    
    return (
      <Box>
        <Collapse in={settingsOpen} unmountOnExit>
          <Paper sx={{ p: 2, mb: 1 }}>
            <Grid container spacing={2} alignItems="flex-start">
              <Grid item xs={12} md={6}>
                <Typography variant="subtitle2" gutterBottom>Voice Settings</Typography>
                <Stack spacing={0.5}>
                  <Typography variant="body2">Voice: {voiceSettings?.defaultVoiceId || '—'}</Typography>
                  <Typography variant="body2">TTS: {voiceSettings?.defaultTtsModel || '—'}</Typography>
                  <Typography variant="body2">STT: {voiceSettings?.defaultSttModel || '—'}</Typography>
                  <Typography variant="body2">Sample Rate: {voiceSettings?.sampleRate || 16000} Hz</Typography>
                </Stack>
              </Grid>
              <Grid item xs={12} md={6}>
                <Stack direction="row" spacing={2} alignItems="center" justifyContent={{ xs: 'flex-start', md: 'flex-end' }}>
                  <FormControl size="small" sx={{ minWidth: 240 }} disabled={settingsDisabled}>
                    <InputLabel id="mic-select-footer-label">Microphone</InputLabel>
                    <Select
                      labelId="mic-select-footer-label"
                      label="Microphone"
                      value={selectedMic}
                      onChange={async (e) => {
                        const id = e.target.value as string;
                        setSelectedMic(id);
                        await voiceServiceRef.current?.setMicrophone(id);
                      }}
                      disabled={settingsDisabled}
                    >
                      <MenuItem value="">
                        <em>System Default</em>
                      </MenuItem>
                      {microphones.map(m => (
                        <MenuItem key={m.deviceId} value={m.deviceId}>{m.label || 'Microphone'}</MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                  <FormControlLabel
                    control={
                      <Switch 
                        checked={analysisEnabled} 
                        onChange={(e) => { 
                          setAnalysisEnabled(e.target.checked); 
                          localStorage.setItem('lf_voice_analysis_enabled', String(e.target.checked)); 
                        }}
                        disabled={settingsDisabled}
                      />
                    }
                    label={<Stack direction="row" spacing={1} alignItems="center"><InsightsIcon fontSize="small" /> <span>Realtime analysis (preview)</span></Stack>}
                  />
                  <GameTooltip title={settingsDisabled ? "Settings unavailable while processing" : "Close settings"}>
                    <span>
                      <IconButton 
                        size="small" 
                        onClick={() => setSettingsOpen(false)}
                        disabled={settingsDisabled}
                      >
                        <CloseIcon />
                      </IconButton>
                    </span>
                  </GameTooltip>
                </Stack>
              </Grid>
            </Grid>
          </Paper>
        </Collapse>

        <Paper sx={{ p: 1.5 }}>
          <Grid container spacing={2}>
            {/* Left Column: Microphone and Input Level */}
            <Grid item xs={12} md={6}>
              <Stack spacing={1}>
                {/* Microphone row */}
                <Stack spacing={0.25}>
                  <Typography variant="caption" color="text.secondary">Microphone</Typography>
                  <Typography variant="body2">{micLabel}</Typography>
                </Stack>
                {/* Input level row */}
                <Stack spacing={0.5}>
                  <Typography variant="caption" color="text.secondary">Input level</Typography>
                  <LinearProgress variant="determinate" value={Math.min(100, Math.round(state.audioLevel * 100))} sx={{ height: 8, borderRadius: 4 }} />
                </Stack>
              </Stack>
            </Grid>
            
            {/* Right Column: Hold Space button and Text chat with gear */}
            <Grid item xs={12} md={6}>
              <Stack spacing={1}>
                {/* Hold Space button row */}
                <Button
                  variant="contained"
                  color={state.isRecording ? 'error' : (isTtsPlaying ? 'warning' : 'primary')}
                  startIcon={state.isRecording ? <MicOff /> : <Mic />}
                  onClick={state.isRecording ? handleStopRecording : handleStartRecording}
                  disabled={speakDisabled}
                  fullWidth
                  sx={{ alignSelf: { xs: 'stretch', md: 'flex-start' } }}
                >
                  {state.isRecording ? 'Stop Speaking' : (isTtsPlaying ? 'Interrupt & Speak' : 'Hold Space / Click to Speak')}
                </Button>
                {/* Text chat and gear row */}
                <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <Button 
                    variant="text" 
                    onClick={() => { if (onExitVoice) onExitVoice(); }}
                    sx={{ alignSelf: 'flex-start' }}
                    disabled={settingsDisabled}
                  >
                    Text chat
                  </Button>
                  <GameTooltip title={settingsDisabled ? "Settings unavailable while processing" : "Voice settings"}>
                    <span>
                      <IconButton 
                        size="small" 
                        onClick={() => setSettingsOpen(true)}
                        disabled={settingsDisabled}
                      >
                        <SettingsIcon />
                      </IconButton>
                    </span>
                  </GameTooltip>
                </Box>
              </Stack>
            </Grid>
          </Grid>
        </Paper>

        {/* Lightweight transcript/assistant preview for footer variant */}
        {/* Optional debug-only preview as a flyout, disabled by default */}
        {false && showPreview && (transcript || agentResponse) && (
          <Box sx={{ position: 'fixed', right: 16, bottom: 96, zIndex: 1300 }}>
            <Paper sx={{ p: 1.5, width: 360 }}>
              <Typography variant="caption" color="text.secondary">Debug preview</Typography>
              {transcript && (
                <Typography variant="body2" sx={{ mt: 1 }}>You: “{transcript}”</Typography>
              )}
              {agentResponse && (
                <Typography variant="body2" sx={{ mt: 1 }}>{agentResponse}</Typography>
              )}
            </Paper>
          </Box>
        )}
      </Box>
    );
  }

  // Determine if controls should be disabled (processing, recording, or TTS playing)
  const controlsDisabled = state.isProcessing || state.isRecording || isTtsPlaying;
  
  return (
    <Box sx={{ width: '100%' }}>
      {/* Full-width Controls panel (includes status chips) */}
      <Paper sx={{ p: 2, mb: 2 }}>
        <Grid container spacing={2} alignItems="center">
          <Grid item xs={12} md={8}>
            <Stack direction="row" spacing={2} alignItems="center">
              <Avatar sx={{ width: 28, height: 28 }}>{(agentName || 'A').substring(0,1)}</Avatar>
              <GameChip label={state.isRecording ? 'Speaking…' : 'Idle'} color={state.isRecording ? 'error' : 'default'} icon={state.isRecording ? <Mic /> : <MicOff />} />
              <GameChip label={state.isProcessing ? 'Processing' : 'Ready'} color={state.isProcessing ? 'warning' : 'default'} />
              {isTtsPlaying && <GameChip label="Playing Audio" color="info" />}
              <GameChip label={state.isConnected ? 'Connected' : 'Connecting…'} color={getConnectionStatusColor()} />
              {latencyMs !== null && <GameChip label={`~${latencyMs} ms`} size="small" variant="outlined" />}
            </Stack>
          </Grid>
          <Grid item xs={12} md={4}>
            <Stack direction="row" spacing={1} alignItems="center" justifyContent={{ xs: 'flex-start', md: 'flex-end' }}>
              <GameTooltip title={controlsDisabled ? "Settings unavailable while processing" : "Realtime Analysis (Preview)"}>
                <span>
                  <FormControlLabel
                    control={
                      <Switch 
                        checked={analysisEnabled} 
                        onChange={(e) => { 
                          setAnalysisEnabled(e.target.checked); 
                          localStorage.setItem('lf_voice_analysis_enabled', String(e.target.checked)); 
                        }}
                        disabled={controlsDisabled}
                      />
                    }
                    label={<Stack direction="row" spacing={1} alignItems="center"><InsightsIcon fontSize="small" /> <span>Realtime analysis</span></Stack>}
                  />
                </span>
              </GameTooltip>
              <GameTooltip title={controlsDisabled ? "Settings unavailable while processing" : "Voice Settings"}>
                <span>
                  <IconButton 
                    size="small" 
                    onClick={() => setShowSettings(v => !v)}
                    disabled={controlsDisabled}
                  >
                    <SettingsIcon />
                  </IconButton>
                </span>
              </GameTooltip>
            </Stack>
          </Grid>
        </Grid>
      </Paper>

      <Grid container spacing={2}>
        <Grid item xs={12} md={8}>
          <Stack spacing={2}>
            {state.isRecording && (
              <Box>
                <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>Input level</Typography>
                <LinearProgress variant="determinate" value={state.audioLevel * 100} sx={{ height: 8, borderRadius: 4 }} />
              </Box>
            )}

            {transcript && (
              <Paper sx={{ p: 2 }}>
                <Typography variant="subtitle2" color="primary" gutterBottom>Transcript</Typography>
                <Typography variant="body1" sx={{ fontStyle: 'italic' }}>“{transcript}”</Typography>
              </Paper>
            )}

            {agentResponse && (
              <Paper sx={{ p: 2 }}>
                <Typography variant="subtitle2" color="primary" gutterBottom>Assistant</Typography>
                <Typography variant="body1">{agentResponse}</Typography>
              </Paper>
            )}

            {state.isProcessing && (
              <Typography variant="body2" color="text.secondary">Processing…</Typography>
            )}
          </Stack>
        </Grid>
        <Grid item xs={12} md={4}>
          <Stack spacing={2}>
            {showSettings && voiceSettings && (
              <Paper sx={{ p: 2 }}>
                <Typography variant="subtitle2" gutterBottom>Voice Settings</Typography>
                <Stack spacing={0.5}>
                  <Typography variant="body2">Voice: {voiceSettings.defaultVoiceId || '—'}</Typography>
                  <Typography variant="body2">TTS: {voiceSettings.defaultTtsModel || '—'}</Typography>
                  <Typography variant="body2">STT: {voiceSettings.defaultSttModel || '—'}</Typography>
                  <Typography variant="body2">Sample Rate: {voiceSettings.sampleRate} Hz</Typography>
                  <Divider sx={{ my: 1 }} />
                  <FormControl size="small" fullWidth disabled={controlsDisabled}>
                    <InputLabel id="mic-select-label">Microphone</InputLabel>
                    <Select
                      labelId="mic-select-label"
                      label="Microphone"
                      value={selectedMic}
                      onChange={async (e) => {
                        const id = e.target.value as string;
                        setSelectedMic(id);
                        await voiceServiceRef.current?.setMicrophone(id);
                      }}
                      disabled={controlsDisabled}
                    >
                      <MenuItem value="">
                        <em>System Default</em>
                      </MenuItem>
                      {microphones.map(m => (
                        <MenuItem key={m.deviceId} value={m.deviceId}>{m.label || 'Microphone'}</MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                </Stack>
              </Paper>
            )}

            <Paper sx={{ p: 2 }}>
              <Typography variant="subtitle2" gutterBottom>Controls</Typography>
              <Stack direction="row" spacing={2}>
                <Button
                  variant="contained"
                  color={state.isRecording ? 'error' : 'primary'}
                  startIcon={state.isRecording ? <MicOff /> : <Mic />}
                  onClick={state.isRecording ? handleStopRecording : handleStartRecording}
                  disabled={!state.isConnected || state.isProcessing}
                >
                  {voiceMode === 'push_to_talk' ? (state.isRecording ? 'Stop Speaking' : 'Hold Space / Click to Speak') : 'Auto Mode (Preview)'}
                </Button>
              </Stack>
            </Paper>
          </Stack>
        </Grid>
      </Grid>
    </Box>
  );
}

