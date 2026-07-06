import React, { useCallback, useEffect, useRef, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import StopIcon from '@mui/icons-material/Stop'
import VideocamIcon from '@mui/icons-material/Videocam'
import VideocamOffIcon from '@mui/icons-material/VideocamOff'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  LinearProgress,
  Paper,
  Typography
} from '@mui/material'
import { VideoConversationConfig, VideoConversationService, VideoConversationState } from '../../services/videoConversationService'
import { GameChip, GameDialog, GameTooltip } from '../game'
/**
 * Video Conversation Modal
 * 
 * Real-time video conversation mode where user speaks and agent responds with avatar videos.
 * Similar to VoiceModal but returns videos instead of audio.
 */

interface VideoConversationModalProps {
  open: boolean;
  onClose: () => void;
  conversationId: number | null;
  ecosystemId: number;
  agentId: number;
  agentName: string;
}

export default function VideoConversationModal({
  open,
  onClose,
  conversationId,
  ecosystemId,
  agentId,
  agentName
}: VideoConversationModalProps) {
  const serviceRef = useRef<VideoConversationService | null>(null);
  const [state, setState] = useState<VideoConversationState>({
    isConnected: false,
    isRecording: false,
    isProcessing: false,
    isGeneratingVideo: false,
    transcript: '',
    agentText: '',
    videoId: null,
    videoUrl: null,
    videoStatus: null,
    thumbnailUrl: null,
    error: null,
    audioLevel: 0,
    estimatedWaitSeconds: null
  });

  const [transcript, setTranscript] = useState('');
  const [agentText, setAgentText] = useState('');
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [thumbnailUrl, setThumbnailUrl] = useState<string | null>(null);

  // Initialize service
  useEffect(() => {
    // IMPORTANT: Do not initialize video conversation without a real conversation.
    if (open && (!conversationId || conversationId <= 0)) {
      setState(prev => ({ ...prev, error: 'Start a chat first to begin video mode', isConnected: false }))
      return
    }

    if (open && !serviceRef.current) {
      serviceRef.current = new VideoConversationService();

      // Set up event handlers
      serviceRef.current.setOnStateChange(setState);
      serviceRef.current.setOnTranscript(setTranscript);
      serviceRef.current.setOnAgentText(setAgentText);
      serviceRef.current.setOnVideoReady((url, thumb) => {
        setVideoUrl(url);
        setThumbnailUrl(thumb);
      });
      serviceRef.current.setOnError((error) => {
        console.error('[VIDEO CONVERSATION] Error:', error);
      });

      // Initialize
      const config: VideoConversationConfig = {
        conversationId: conversationId as number,
        ecosystemId,
        agentId,
        agentName
      };

      serviceRef.current.initialize(config).catch((error) => {
        console.error('[VIDEO CONVERSATION] Failed to initialize:', error);
      });
    }

    return () => {
      if (serviceRef.current) {
        serviceRef.current.disconnect();
        serviceRef.current = null;
      }
    };
  }, [open, conversationId, ecosystemId, agentId, agentName]);

  const handleStartRecording = useCallback(async () => {
    if (serviceRef.current) {
      try {
        await serviceRef.current.startRecording();
      } catch (error) {
        console.error('[VIDEO CONVERSATION] Failed to start recording:', error);
      }
    }
  }, []);

  const handleStopRecording = useCallback(async () => {
    if (serviceRef.current) {
      await serviceRef.current.stopRecording();
    }
  }, []);

  const handleClose = useCallback(() => {
    if (serviceRef.current) {
      serviceRef.current.disconnect();
      serviceRef.current = null;
    }
    onClose();
  }, [onClose]);

  return (
    <GameDialog compat
      open={open}
      onClose={handleClose}
      maxWidth="md"
      fullWidth
      PaperProps={{
        sx: {
          minHeight: '600px',
          maxHeight: '90vh'
        }
      }}
    >
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <VideocamIcon />
        <Typography variant="h6" component="span" sx={{ flex: 1 }}>
          Video Conversation with {agentName}
        </Typography>
        <IconButton onClick={handleClose} size="small">
          <CloseIcon />
        </IconButton>
      </DialogTitle>

      <DialogContent>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          {/* Connection Status */}
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <GameChip
              label={state.isConnected ? 'Connected' : 'Disconnected'}
              color={state.isConnected ? 'success' : 'default'}
              size="small"
            />
            {state.isGeneratingVideo && (
              <GameChip
                label={`Video generating... (~${state.estimatedWaitSeconds}s)`}
                color="primary"
                size="small"
                icon={<CircularProgress size={16} />}
              />
            )}
          </Box>

          {/* Error Alert */}
          {state.error && (
            <Alert severity="error" onClose={() => setState({ ...state, error: null })}>
              {state.error}
            </Alert>
          )}

          {/* Recording Controls */}
          <Paper sx={{ p: 3, textAlign: 'center' }}>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              Press and hold to speak. Your voice will be transcribed and the agent will respond with a video.
            </Typography>

            {/* Push-to-talk Button */}
            <IconButton
              onMouseDown={handleStartRecording}
              onMouseUp={handleStopRecording}
              onTouchStart={handleStartRecording}
              onTouchEnd={handleStopRecording}
              disabled={!state.isConnected || state.isProcessing || state.isGeneratingVideo}
              sx={{
                width: 120,
                height: 120,
                bgcolor: state.isRecording ? 'error.main' : 'primary.main',
                color: 'white',
                '&:hover': {
                  bgcolor: state.isRecording ? 'error.dark' : 'primary.dark'
                },
                transition: 'all 0.2s ease'
              }}
            >
              {state.isRecording ? <StopIcon sx={{ fontSize: 48 }} /> : <PlayArrowIcon sx={{ fontSize: 48 }} />}
            </IconButton>

            {/* Audio Level Indicator */}
            {state.isRecording && (
              <Box sx={{ mt: 2 }}>
                <LinearProgress
                  variant="determinate"
                  value={state.audioLevel * 100}
                  sx={{
                    height: 8,
                    borderRadius: 4,
                    backgroundColor: 'rgba(0,0,0,0.1)',
                    '& .MuiLinearProgress-bar': {
                      backgroundColor: 'success.main'
                    }
                  }}
                />
              </Box>
            )}
          </Paper>

          {/* Transcript Section */}
          {transcript && (
            <Paper sx={{ p: 2, bgcolor: 'background.default' }}>
              <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                Your Message:
              </Typography>
              <Typography variant="body1">{transcript}</Typography>
            </Paper>
          )}

          {/* Agent Text Response */}
          {agentText && (
            <Paper sx={{ p: 2, bgcolor: 'primary.light', color: 'primary.contrastText' }}>
              <Typography variant="subtitle2" gutterBottom>
                {agentName}'s Response:
              </Typography>
              <Typography variant="body1">{agentText}</Typography>
            </Paper>
          )}

          {/* Video Status */}
          {state.isGeneratingVideo && (
            <Paper sx={{ p: 2, bgcolor: 'info.light' }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
                <CircularProgress size={24} />
                <Box sx={{ flex: 1 }}>
                  <Typography variant="body2">
                    Generating avatar video... This may take 2-5 minutes.
                  </Typography>
                  <LinearProgress sx={{ mt: 1 }} />
                </Box>
              </Box>
            </Paper>
          )}

          {/* Video Player */}
          {videoUrl && (
            <Paper sx={{ p: 0, overflow: 'hidden' }}>
              <video
                src={videoUrl}
                controls
                poster={thumbnailUrl || undefined}
                style={{
                  width: '100%',
                  maxHeight: '400px',
                  display: 'block'
                }}
              />
            </Paper>
          )}

          {/* Processing Status */}
          {state.isProcessing && !state.isGeneratingVideo && (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, justifyContent: 'center' }}>
              <CircularProgress size={20} />
              <Typography variant="body2" color="text.secondary">
                Processing your message...
              </Typography>
            </Box>
          )}
        </Box>
      </DialogContent>

      <DialogActions>
        <Button onClick={handleClose}>Close</Button>
      </DialogActions>
    </GameDialog>
  );
}

