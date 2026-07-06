import React, { useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CopyIcon from '@mui/icons-material/ContentCopy'
import DownloadIcon from '@mui/icons-material/Download'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import HistoryIcon from '@mui/icons-material/History'
import MicIcon from '@mui/icons-material/Mic'
import PauseIcon from '@mui/icons-material/Pause'
import PlayIcon from '@mui/icons-material/PlayArrow'
import RetryIcon from '@mui/icons-material/Refresh'
import PendingIcon from '@mui/icons-material/Schedule'
import VolumeUpIcon from '@mui/icons-material/VolumeUp'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Card,
  CardActions,
  CardContent,
  CardHeader as MuiCardHeader,
  IconButton,
  LinearProgress,
  Snackbar,
  Typography
} from '@mui/material'
import { ToolCallState } from '../types/streaming'
import { CardButtonLayout, CardHeader, CardSection, CardTextField } from './card'
import { GameAccordion, GameChip, GameTooltip } from './game'
// frontend/src/components/ToolCallCard.tsx
// Material-UI component for displaying inline tool calls with real-time status

interface ToolCallCardProps {
  call: ToolCallState;
  onRetry?: (call: ToolCallState) => void;
  onCopy?: (text: string) => void;
  onShowHistory?: (call: ToolCallState) => void;
  retryCount?: number;
  maxRetries?: number;
}

export const ToolCallCard: React.FC<ToolCallCardProps> = ({ 
  call, 
  onRetry, 
  onCopy,
  onShowHistory,
  retryCount = 0,
  maxRetries = 3
}) => {
  const [inputExpanded, setInputExpanded] = useState(call.status !== 'completed');
  const [outputExpanded, setOutputExpanded] = useState(call.status !== 'running');
  const [snackbar, setSnackbar] = useState<{ open: boolean; message: string }>({
    open: false,
    message: ''
  });
  const [audioPlaying, setAudioPlaying] = useState<{ [key: string]: boolean }>({});
  const [audioRefs, setAudioRefs] = useState<{ [key: string]: HTMLAudioElement | null }>({});

  const getStatusIcon = () => {
    switch (call.status) {
      case 'pending':
        return <PendingIcon color="disabled" />;
      case 'running':
        return <PlayIcon color="primary" />;
      case 'completed':
        return <CheckCircleIcon color="success" />;
      case 'error':
        return <ErrorIcon color="error" />;
      default:
        return null;
    }
  };

  const getStatusColor = () => {
    switch (call.status) {
      case 'pending': return 'default';
      case 'running': return 'primary';
      case 'completed': return 'success';
      case 'error': return 'error';
      default: return 'default';
    }
  };

  const safePreview = (obj: unknown, maxLength = 200) => {
    try {
      const str = typeof obj === 'string' ? obj : JSON.stringify(obj, null, 2);
      return str.length > maxLength ? str.substring(0, maxLength) + '...' : str;
    } catch {
      return String(obj);
    }
  };

  const handleCopy = (text: string) => {
    navigator.clipboard.writeText(text);
    setSnackbar({ open: true, message: 'Copied to clipboard!' });
    onCopy?.(text);
  };

  const handleRetry = () => {
    onRetry?.(call);
  };

  // Voice-specific helper functions
  const isVoiceTool = (toolName: string) => {
    return toolName === 'speak_text' || toolName === 'transcribe_audio';
  };

  const getVoiceIcon = (toolName: string) => {
    switch (toolName) {
      case 'speak_text':
        return <VolumeUpIcon />;
      case 'transcribe_audio':
        return <MicIcon />;
      default:
        return null;
    }
  };

  const handleAudioPlay = (audioUrl: string, audioKey: string) => {
    const audio = audioRefs[audioKey];
    if (audio) {
      if (audioPlaying[audioKey]) {
        audio.pause();
        setAudioPlaying(prev => ({ ...prev, [audioKey]: false }));
      } else {
        audio.play();
        setAudioPlaying(prev => ({ ...prev, [audioKey]: true }));
      }
    } else {
      // Create new audio element
      const newAudio = new Audio(audioUrl);
      newAudio.addEventListener('ended', () => {
        setAudioPlaying(prev => ({ ...prev, [audioKey]: false }));
      });
      newAudio.addEventListener('error', () => {
        setSnackbar({ open: true, message: 'Error playing audio' });
        setAudioPlaying(prev => ({ ...prev, [audioKey]: false }));
      });
      
      setAudioRefs(prev => ({ ...prev, [audioKey]: newAudio }));
      newAudio.play();
      setAudioPlaying(prev => ({ ...prev, [audioKey]: true }));
    }
  };

  const handleDownload = (audioUrl: string, filename: string) => {
    const link = document.createElement('a');
    link.href = audioUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setSnackbar({ open: true, message: 'Download started' });
  };

  const renderVoiceOutput = (output: any) => {
    if (call.name === 'speak_text' && output?.audio_url) {
      const audioKey = `tts_${call.id}`;
      const isPlaying = audioPlaying[audioKey];
      
      return (
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <Box sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 2,
            p: 2,
            bgcolor: 'var(--game-primary-glow)',
            borderRadius: 'var(--game-radius-sm)',
            border: '1px solid var(--game-primary)',
          }}>
            <IconButton
              onClick={() => handleAudioPlay(output.audio_url, audioKey)}
              color="primary"
              size="large"
            >
              {isPlaying ? <PauseIcon /> : <PlayIcon />}
            </IconButton>
            <Box sx={{ flex: 1 }}>
              <Typography variant="body2" color="text.secondary">
                Audio generated ({output.format?.toUpperCase() || 'MP3'})
              </Typography>
              <Typography variant="caption" color="text.secondary">
                Voice: {output.voice_id || 'Default'} • Model: {output.model_id || 'Default'}
              </Typography>
            </Box>
            <IconButton
              onClick={() => handleDownload(output.audio_url, `speech_${call.id}.${output.format || 'mp3'}`)}
              size="small"
            >
              <DownloadIcon />
            </IconButton>
          </Box>
          
          {output.text_length && (
            <Typography variant="caption" color="text.secondary">
              Text length: {output.text_length} characters • 
              Audio size: {Math.round((output.audio_size_bytes || 0) / 1024)} KB • 
              Latency: {output.latency_ms}ms
            </Typography>
          )}
        </Box>
      );
    }
    
    if (call.name === 'transcribe_audio' && output?.text) {
      return (
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <Box sx={{
            p: 2,
            bgcolor: 'var(--game-success-glow)',
            borderRadius: 'var(--game-radius-sm)',
            border: '1px solid var(--game-success)',
          }}>
            <Typography variant="body1" sx={{ mb: 1, fontWeight: 'medium' }}>
              Transcription:
            </Typography>
            <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>
              {output.text}
            </Typography>
          </Box>
          
          {output.segments && output.segments.length > 0 && (
            <Box>
              <Typography variant="subtitle2" sx={{ mb: 1 }}>
                Segments:
              </Typography>
              {output.segments.map((segment: any, index: number) => (
                <Box key={index} sx={{ 
                  p: 1, 
                  mb: 1, 
                  bgcolor: 'var(--game-surface-dark)',
                  borderRadius: 1,
                  border: 1,
                  borderColor: 'var(--game-border-subtle)'
                }}>
                  <Typography variant="caption" color="text.secondary">
                    {segment.start ? `${segment.start}s - ${segment.end}s` : `Segment ${index + 1}`}
                  </Typography>
                  <Typography variant="body2" sx={{ mt: 0.5 }}>
                    {segment.text}
                  </Typography>
                </Box>
              ))}
            </Box>
          )}
          
          <Typography variant="caption" color="text.secondary">
            Language: {output.language || 'Auto-detected'} • 
            Audio size: {Math.round((output.audio_size_bytes || 0) / 1024)} KB • 
            Latency: {output.latency_ms}ms
          </Typography>
        </Box>
      );
    }
    
    return null;
  };

  return (
    <>
      <Card
        sx={{
          mt: 1,
          border: '1px solid var(--game-border-subtle)',
          bgcolor: 'var(--game-surface-medium)',
          color: 'var(--game-text-primary)',
          backgroundImage: 'none',
          borderRadius: 'var(--game-radius-md)',
          '&:hover': {
            boxShadow: '0 4px 16px rgba(0, 0, 0, 0.3), 0 0 8px var(--game-primary-glow)',
            borderColor: 'var(--game-border-medium)',
          },
          display: 'flex',
          flexDirection: 'column'
        }}
      >
        <CardContent sx={{ flexGrow: 1, pb: 1 }}>
          {/* Header with status badge */}
          <CardHeader
            leadingIcon={isVoiceTool(call.name) ? getVoiceIcon(call.name) : getStatusIcon()}
            leftBadges={[
              {
                label: call.name,
                color: getStatusColor() as any,
                variant: 'filled' as const
              },
              ...(retryCount > 0 ? [{
                label: `${retryCount}/${maxRetries} retries`,
                color: (retryCount >= maxRetries ? 'error' : 'warning') as const,
                variant: 'outlined' as const
              }] : [])
            ]}
            rightBadges={[
              ...(call.duration ? [{
                label: `${call.duration}ms`,
                variant: 'outlined' as const
              }] : [])
            ]}
          />

          {/* Running progress bar */}
          {call.status === 'running' && (
            <Box sx={{ mt: 1, mb: 2 }}>
              <LinearProgress 
                sx={{ 
                  height: 4,
                  borderRadius: 2
                }} 
              />
            </Box>
          )}
        </CardContent>
        
        <CardContent sx={{ pt: 0 }}>
          {/* Input Section */}
          <GameAccordion compat 
            expanded={inputExpanded} 
            onChange={() => setInputExpanded(!inputExpanded)}
            sx={{ mb: 1 }}
          >
            <AccordionSummary 
              expandIcon={<ExpandMoreIcon />}
              sx={{ minHeight: 40 }}
            >
              <Typography variant="subtitle2" sx={{ fontWeight: 'medium' }}>
                Input
              </Typography>
            </AccordionSummary>
            <AccordionDetails>
              <Box sx={{ 
                bgcolor: 'var(--game-surface-dark)',
                p: 1.5, 
                borderRadius: 1,
                position: 'relative',
                border: 1,
                borderColor: 'var(--game-border-subtle)'
              }}>
                <Typography 
                  component="pre" 
                  variant="body2" 
                  sx={{ 
                    fontFamily: 'monospace',
                    whiteSpace: 'pre-wrap',
                    wordBreak: 'break-word',
                    maxHeight: 200,
                    overflow: 'auto',
                    margin: 0
                  }}
                >
                  {safePreview(call.input)}
                </Typography>
                <IconButton
                  size="small"
                  onClick={() => handleCopy(safePreview(call.input, 10000))}
                  sx={{ 
                    position: 'absolute', 
                    top: 4, 
                    right: 4,
                    bgcolor: 'var(--game-surface-medium)',
                    color: 'var(--game-text-secondary)',
                    '&:hover': {
                      bgcolor: 'var(--game-surface-light)',
                      color: 'var(--game-primary)',
                    }
                  }}
                >
                  <CopyIcon fontSize="small" />
                </IconButton>
              </Box>
            </AccordionDetails>
          </GameAccordion>

          {/* Output Section */}
          <GameAccordion compat 
            expanded={outputExpanded} 
            onChange={() => setOutputExpanded(!outputExpanded)}
          >
            <AccordionSummary 
              expandIcon={<ExpandMoreIcon />}
              sx={{ minHeight: 40 }}
            >
              <Typography variant="subtitle2" sx={{ fontWeight: 'medium' }}>
                Output
              </Typography>
            </AccordionSummary>
            <AccordionDetails>
              {call.status === 'error' ? (
                <Alert severity="error" sx={{ mb: 1 }}>
                  <Typography variant="body2">{call.error}</Typography>
                </Alert>
              ) : call.output ? (
                isVoiceTool(call.name) ? (
                  <Box sx={{ position: 'relative' }}>
                    {renderVoiceOutput(call.output)}
                    <IconButton
                      size="small"
                      onClick={() => handleCopy(JSON.stringify(call.output, null, 2))}
                      sx={{ 
                        position: 'absolute', 
                        top: 4, 
                        right: 4,
                        bgcolor: 'background.paper',
                        '&:hover': {
                          bgcolor: 'var(--game-surface-light)',
                          color: 'var(--game-primary)',
                        }
                      }}
                    >
                      <CopyIcon fontSize="small" />
                    </IconButton>
                  </Box>
                ) : (
                  <Box sx={{ 
                    bgcolor: 'var(--game-surface-dark)',
                    p: 1.5, 
                    borderRadius: 1,
                    position: 'relative',
                    border: 1,
                    borderColor: 'var(--game-border-subtle)'
                  }}>
                    <Typography 
                      component="pre" 
                      variant="body2" 
                      sx={{ 
                        fontFamily: 'monospace',
                        whiteSpace: 'pre-wrap',
                        wordBreak: 'break-word',
                        maxHeight: 200,
                        overflow: 'auto',
                        margin: 0
                      }}
                    >
                      {safePreview(call.output)}
                    </Typography>
                    <IconButton
                      size="small"
                      onClick={() => handleCopy(safePreview(call.output, 10000))}
                      sx={{ 
                        position: 'absolute', 
                        top: 4, 
                        right: 4,
                        bgcolor: 'background.paper',
                        '&:hover': {
                          bgcolor: 'var(--game-surface-light)',
                          color: 'var(--game-primary)',
                        }
                      }}
                    >
                      <CopyIcon fontSize="small" />
                    </IconButton>
                  </Box>
                )
              ) : (
                <Typography variant="body2" color="text.secondary">
                  {call.status === 'running' ? 'Executing...' : 'No output yet'}
                </Typography>
              )}
            </AccordionDetails>
          </GameAccordion>
        </CardContent>

        {/* Actions */}
        {(( call.status === 'error' && onRetry && retryCount < maxRetries) || onShowHistory) && (
          <CardActions sx={{ p: 2, pt: 0 }}>
            <CardButtonLayout
              squareButtons={true}
              spacing={1}
              buttons={[
                ...(call.status === 'error' && onRetry && retryCount < maxRetries ? [{
                  label: 'Retry',
                  icon: <RetryIcon />,
                  onClick: handleRetry,
                  variant: 'outlined' as const,
                  color: 'error' as const
                }] : []),
                ...(onShowHistory ? [{
                  label: 'History',
                  icon: <HistoryIcon />,
                  onClick: () => onShowHistory(call),
                  variant: 'outlined' as const,
                  color: 'primary' as const
                }] : [])
              ]}
            />
          </CardActions>
        )}
      </Card>

      {/* Snackbar for copy feedback */}
      <Snackbar
        open={snackbar.open}
        autoHideDuration={2000}
        onClose={() => setSnackbar({ open: false, message: '' })}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        <Alert 
          severity="success" 
          onClose={() => setSnackbar({ open: false, message: '' })}
          sx={{ width: '100%' }}
        >
          {snackbar.message}
        </Alert>
      </Snackbar>
    </>
  );
};
