import React, { useState } from 'react'
import CloudQueueIcon from '@mui/icons-material/CloudQueue'
import DownloadIcon from '@mui/icons-material/Download'
import ErrorIcon from '@mui/icons-material/Error'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import {
  Alert,
  Box,
  Card,
  CardContent,
  CardMedia,
  CircularProgress,
  IconButton,
  LinearProgress,
  Typography
} from '@mui/material'
import { GameChip, GameTooltip } from './game'
/**
 * Video Player Component
 * 
 * Displays generated videos inline in chat messages.
 * Supports various video states (processing, complete, error) and providers (MCP, traditional).
 */

export interface VideoPlayerProps {
  /** Video URL to display */
  videoUrl?: string;
  /** Video ID/Job ID */
  videoId: string;
  /** Thumbnail/poster image URL */
  thumbnail?: string;
  /** Provider that generated the video */
  provider: string;
  /** Video generation status */
  status?: 'processing' | 'complete' | 'error' | 'pending';
  /** Error message if status is error */
  errorMessage?: string;
  /** Video title */
  title?: string;
  /** Video duration in seconds */
  duration?: number;
  /** Processing progress (0-100) */
  progress?: number;
  /** Show download button */
  showDownload?: boolean;
  /** Show open in new tab button */
  showOpenInNew?: boolean;
  /** Maximum width */
  maxWidth?: string | number;
  /** Callback when video is clicked */
  onClick?: () => void;
}

export default function VideoPlayer({
  videoUrl,
  videoId,
  thumbnail,
  provider,
  status = 'complete',
  errorMessage,
  title,
  duration,
  progress,
  showDownload = true,
  showOpenInNew = true,
  maxWidth = '100%',
  onClick
}: VideoPlayerProps) {
  const [isPlaying, setIsPlaying] = useState(false);
  const [videoError, setVideoError] = useState(false);
  
  // Format duration from seconds to MM:SS
  const formatDuration = (seconds: number): string => {
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins}:${secs.toString().padStart(2, '0')}`;
  };
  
  // Handle download
  const handleDownload = () => {
    if (videoUrl) {
      window.open(videoUrl, '_blank');
    }
  };
  
  // Handle open in new tab
  const handleOpenInNew = () => {
    if (videoUrl) {
      window.open(videoUrl, '_blank', 'noopener,noreferrer');
    }
  };
  
  // Processing state
  if (status === 'processing' || status === 'pending') {
    return (
      <Card sx={{ maxWidth, borderRadius: 2, overflow: 'hidden' }}>
        <Box
          sx={{
            p: 3,
            textAlign: 'center',
            backgroundColor: 'grey.50',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: 2
          }}
        >
          <CloudQueueIcon sx={{ fontSize: 48, color: 'primary.main' }} />
          <Typography variant="body1" fontWeight={500}>
            Generating video...
          </Typography>
          <Typography variant="body2" color="text.secondary">
            This may take 2-5 minutes
          </Typography>
          
          {progress !== undefined && progress > 0 && (
            <Box sx={{ width: '100%', maxWidth: 300 }}>
              <LinearProgress variant="determinate" value={progress} />
              <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
                {Math.round(progress)}% complete
              </Typography>
            </Box>
          )}
          
          {!progress && <CircularProgress size={32} />}
          
          <Box sx={{ display: 'flex', gap: 1, mt: 1 }}>
            <GameChip label={provider} size="small" variant="outlined" />
            <GameChip label={videoId} size="small" variant="outlined" color="info" />
          </Box>
        </Box>
      </Card>
    );
  }
  
  // Error state
  if (status === 'error') {
    return (
      <Card sx={{ maxWidth, borderRadius: 2, overflow: 'hidden' }}>
        <Alert
          severity="error"
          icon={<ErrorIcon />}
          sx={{ borderRadius: 0 }}
        >
          <Typography variant="body2" fontWeight={500}>
            Video generation failed
          </Typography>
          {errorMessage && (
            <Typography variant="caption" display="block" sx={{ mt: 0.5 }}>
              {errorMessage}
            </Typography>
          )}
          <Box sx={{ display: 'flex', gap: 1, mt: 1 }}>
            <GameChip label={provider} size="small" variant="outlined" />
            <GameChip label={videoId} size="small" variant="outlined" />
          </Box>
        </Alert>
      </Card>
    );
  }
  
  // Video error during playback
  if (videoError) {
    return (
      <Card sx={{ maxWidth, borderRadius: 2, overflow: 'hidden' }}>
        <Alert severity="warning">
          <Typography variant="body2">
            Unable to load video. The video URL may be expired or invalid.
          </Typography>
          {videoUrl && (
            <Typography
              variant="caption"
              sx={{ mt: 1, display: 'block', cursor: 'pointer', textDecoration: 'underline' }}
              onClick={handleOpenInNew}
            >
              Try opening in new tab
            </Typography>
          )}
        </Alert>
      </Card>
    );
  }
  
  // Complete state - Display video
  return (
    <Card
      sx={{
        maxWidth,
        borderRadius: 2,
        overflow: 'hidden',
        cursor: onClick ? 'pointer' : 'default',
        transition: 'transform 0.2s, box-shadow 0.2s',
        '&:hover': onClick ? {
          transform: 'translateY(-2px)',
          boxShadow: 3
        } : {}
      }}
      onClick={onClick}
    >
      {/* Video Player */}
      {videoUrl && (
        <Box sx={{ position: 'relative', paddingTop: '56.25%', backgroundColor: 'black' }}>
          <video
            controls
            poster={thumbnail}
            style={{
              position: 'absolute',
              top: 0,
              left: 0,
              width: '100%',
              height: '100%',
              objectFit: 'contain'
            }}
            onPlay={() => setIsPlaying(true)}
            onPause={() => setIsPlaying(false)}
            onError={() => setVideoError(true)}
          >
            <source src={videoUrl} type="video/mp4" />
            <source src={videoUrl} type="video/webm" />
            Your browser does not support the video tag.
          </video>
        </Box>
      )}
      
      {/* Video Info Footer */}
      <CardContent sx={{ p: 1.5, backgroundColor: 'grey.50' }}>
        <Box display="flex" justifyContent="space-between" alignItems="center">
          {/* Left side: Info */}
          <Box flex={1} minWidth={0}>
            {title && (
              <Typography variant="body2" noWrap fontWeight={500}>
                {title}
              </Typography>
            )}
            <Box display="flex" gap={1} alignItems="center" flexWrap="wrap">
              <GameChip
                label={provider}
                size="small"
                variant="outlined"
                sx={{ fontSize: '0.7rem', height: 20 }}
              />
              {duration && (
                <Typography variant="caption" color="text.secondary">
                  {formatDuration(duration)}
                </Typography>
              )}
              <Typography variant="caption" color="text.secondary">
                ID: {videoId.slice(0, 8)}...
              </Typography>
            </Box>
          </Box>
          
          {/* Right side: Actions */}
          <Box display="flex" gap={0.5}>
            {showDownload && videoUrl && (
              <GameTooltip title="Download video">
                <IconButton
                  size="small"
                  onClick={(e) => {
                    e.stopPropagation();
                    handleDownload();
                  }}
                  sx={{ color: 'text.secondary' }}
                >
                  <DownloadIcon fontSize="small" />
                </IconButton>
              </GameTooltip>
            )}
            {showOpenInNew && videoUrl && (
              <GameTooltip title="Open in new tab">
                <IconButton
                  size="small"
                  onClick={(e) => {
                    e.stopPropagation();
                    handleOpenInNew();
                  }}
                  sx={{ color: 'text.secondary' }}
                >
                  <OpenInNewIcon fontSize="small" />
                </IconButton>
              </GameTooltip>
            )}
          </Box>
        </Box>
      </CardContent>
    </Card>
  );
}

