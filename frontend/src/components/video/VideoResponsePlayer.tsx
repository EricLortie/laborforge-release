import React, { useEffect, useState } from 'react'
import FullscreenIcon from '@mui/icons-material/Fullscreen'
import PauseIcon from '@mui/icons-material/Pause'
import PlayIcon from '@mui/icons-material/PlayArrow'
import VolumeOffIcon from '@mui/icons-material/VolumeOff'
import VolumeUpIcon from '@mui/icons-material/VolumeUp'
import {
  Alert,
  Box,
  CircularProgress,
  IconButton,
  LinearProgress,
  Paper,
  Typography
} from '@mui/material'
/**
 * Video Response Player
 * 
 * Displays agent video responses inline in chat messages.
 * Handles video loading, playback, and status polling for videos still processing.
 */


interface VideoResponsePlayerProps {
  videoId: string;
  videoUrl?: string | null;
  thumbnailUrl?: string | null;
  status?: 'queued' | 'processing' | 'completed' | 'failed' | null;
  autoPlay?: boolean;
  width?: string | number;
  height?: string | number;
}

export default function VideoResponsePlayer({
  videoId,
  videoUrl: initialVideoUrl,
  thumbnailUrl,
  status: initialStatus,
  autoPlay = false,
  width = '100%',
  height = 'auto'
}: VideoResponsePlayerProps) {
  const [videoUrl, setVideoUrl] = useState<string | null>(initialVideoUrl || null);
  const [status, setStatus] = useState<string>(initialStatus || 'processing');
  const [error, setError] = useState<string | null>(null);
  const [polling, setPolling] = useState(false);
  const [muted, setMuted] = useState(false);

  // Poll for video status if not completed
  useEffect(() => {
    if (videoUrl || status === 'completed' || status === 'failed') {
      // Video already available or finished
      return;
    }

    // Start polling for video status
    setPolling(true);
    const pollInterval = setInterval(async () => {
      try {
        const response = await fetch(`/api/video/status`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            video_id: videoId
          }),
          credentials: 'include',
        });

        if (!response.ok) {
          throw new Error('Failed to check video status');
        }

        const data = await response.json();
        
        setStatus(data.status);
        
        if (data.status === 'completed' && data.video_url) {
          setVideoUrl(data.video_url);
          setPolling(false);
          clearInterval(pollInterval);
        } else if (data.status === 'failed') {
          setError(data.error_message || 'Video generation failed');
          setPolling(false);
          clearInterval(pollInterval);
        }
      } catch (err) {
        console.error('[VIDEO PLAYER] Failed to poll status:', err);
        setError('Failed to check video status');
        setPolling(false);
        clearInterval(pollInterval);
      }
    }, 10000); // Poll every 10 seconds

    return () => {
      clearInterval(pollInterval);
    };
  }, [videoId, videoUrl, status]);

  const handleToggleMute = () => {
    setMuted(!muted);
  };

  const handleFullscreen = (videoElement: HTMLVideoElement) => {
    if (videoElement.requestFullscreen) {
      videoElement.requestFullscreen();
    }
  };

  // Show loading state while processing
  if (!videoUrl && (status === 'queued' || status === 'processing')) {
    return (
      <Paper sx={{ p: 2, bgcolor: 'info.light', width, maxWidth: 600 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          <CircularProgress size={24} />
          <Box sx={{ flex: 1 }}>
            <Typography variant="body2" color="text.primary" gutterBottom>
              Generating avatar video...
            </Typography>
            <Typography variant="caption" color="text.secondary">
              This may take 2-5 minutes. The video will appear here when ready.
            </Typography>
            <LinearProgress sx={{ mt: 1 }} />
          </Box>
        </Box>
      </Paper>
    );
  }

  // Show error state
  if (status === 'failed' || error) {
    return (
      <Alert severity="error" sx={{ width, maxWidth: 600 }}>
        {error || 'Video generation failed'}
      </Alert>
    );
  }

  // Show video player
  if (videoUrl) {
    return (
      <Paper sx={{ p: 0, overflow: 'hidden', width, maxWidth: 600 }}>
        <Box sx={{ position: 'relative' }}>
          <video
            src={videoUrl}
            controls
            autoPlay={autoPlay}
            muted={muted}
            poster={thumbnailUrl || undefined}
            style={{
              width: '100%',
              height,
              display: 'block',
              backgroundColor: '#000'
            }}
            onError={() => setError('Failed to load video')}
          />
          
          {/* Custom Controls Overlay (optional) */}
          <Box
            sx={{
              position: 'absolute',
              bottom: 0,
              left: 0,
              right: 0,
              bgcolor: 'rgba(0,0,0,0.5)',
              display: 'flex',
              gap: 1,
              p: 1,
              opacity: 0,
              transition: 'opacity 0.2s',
              '&:hover': {
                opacity: 1
              }
            }}
          >
            <IconButton
              size="small"
              onClick={handleToggleMute}
              sx={{ color: 'white' }}
            >
              {muted ? <VolumeOffIcon /> : <VolumeUpIcon />}
            </IconButton>
            <IconButton
              size="small"
              onClick={(e) => {
                const video = e.currentTarget.closest('div')?.querySelector('video');
                if (video) handleFullscreen(video);
              }}
              sx={{ color: 'white', ml: 'auto' }}
            >
              <FullscreenIcon />
            </IconButton>
          </Box>
        </Box>
      </Paper>
    );
  }

  // Fallback: shouldn't reach here
  return (
    <Alert severity="info" sx={{ width, maxWidth: 600 }}>
      Video not available
    </Alert>
  );
}


