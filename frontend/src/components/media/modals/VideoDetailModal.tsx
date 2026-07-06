import React, { useEffect, useRef, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import DownloadIcon from '@mui/icons-material/Download'
import Forward10Icon from '@mui/icons-material/Forward10'
import FullscreenIcon from '@mui/icons-material/Fullscreen'
import PauseIcon from '@mui/icons-material/Pause'
import PlayIcon from '@mui/icons-material/PlayArrow'
import Replay10Icon from '@mui/icons-material/Replay10'
import MuteIcon from '@mui/icons-material/VolumeOff'
import VolumeIcon from '@mui/icons-material/VolumeUp'
import {
  Box,
  DialogContent,
  IconButton,
  Slider,
  Stack,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { Link } from 'react-router-dom'
import { formatDuration, formatFileSize } from '../../../api/media'
import type { MediaItem } from '../../../types/media'
import { GameChip, GameDialog } from '../../game'
/**
 * VideoDetailModal Component
 *
 * Full-screen video player modal with controls and metadata display.
 */

export interface VideoDetailModalProps {
  open: boolean
  onClose: () => void
  item: MediaItem | null
}

export function VideoDetailModal({ open, onClose, item }: VideoDetailModalProps) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'))
  const videoRef = useRef<HTMLVideoElement>(null)

  const [playing, setPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [volume, setVolume] = useState(1)
  const [muted, setMuted] = useState(false)
  const [showControls, setShowControls] = useState(true)
  const controlsTimeoutRef = useRef<NodeJS.Timeout>()

  // Reset state when modal opens
  useEffect(() => {
    if (open && videoRef.current) {
      videoRef.current.currentTime = 0
      setCurrentTime(0)
      setPlaying(false)
    }
  }, [open, item?.id])

  // Auto-hide controls
  useEffect(() => {
    if (playing) {
      controlsTimeoutRef.current = setTimeout(() => {
        setShowControls(false)
      }, 3000)
    }
    return () => {
      if (controlsTimeoutRef.current) {
        clearTimeout(controlsTimeoutRef.current)
      }
    }
  }, [playing, showControls])

  const handleMouseMove = () => {
    setShowControls(true)
    if (controlsTimeoutRef.current) {
      clearTimeout(controlsTimeoutRef.current)
    }
    if (playing) {
      controlsTimeoutRef.current = setTimeout(() => {
        setShowControls(false)
      }, 3000)
    }
  }

  const togglePlay = () => {
    if (!videoRef.current) return

    if (playing) {
      videoRef.current.pause()
    } else {
      videoRef.current.play()
    }
    setPlaying(!playing)
  }

  const handleTimeUpdate = () => {
    if (videoRef.current) {
      setCurrentTime(videoRef.current.currentTime)
    }
  }

  const handleLoadedMetadata = () => {
    if (videoRef.current) {
      setDuration(videoRef.current.duration)
    }
  }

  const handleSeek = (_: Event, value: number | number[]) => {
    if (videoRef.current && typeof value === 'number') {
      videoRef.current.currentTime = value
      setCurrentTime(value)
    }
  }

  const handleVolumeChange = (_: Event, value: number | number[]) => {
    if (videoRef.current && typeof value === 'number') {
      videoRef.current.volume = value
      setVolume(value)
      setMuted(value === 0)
    }
  }

  const toggleMute = () => {
    if (videoRef.current) {
      videoRef.current.muted = !muted
      setMuted(!muted)
    }
  }

  const skip = (seconds: number) => {
    if (videoRef.current) {
      videoRef.current.currentTime = Math.max(
        0,
        Math.min(duration, videoRef.current.currentTime + seconds)
      )
    }
  }

  const handleFullscreen = () => {
    if (videoRef.current) {
      if (document.fullscreenElement) {
        document.exitFullscreen()
      } else {
        videoRef.current.requestFullscreen()
      }
    }
  }

  const handleDownload = () => {
    if (!item) return
    const link = document.createElement('a')
    link.href = `/api/images/${item.canonical_key}`
    link.download = item.filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
  }

  const handleEnded = () => {
    setPlaying(false)
    setShowControls(true)
  }

  // Keyboard shortcuts
  useEffect(() => {
    if (!open) return

    const handleKeyDown = (e: KeyboardEvent) => {
      switch (e.key) {
        case ' ':
        case 'k':
          e.preventDefault()
          togglePlay()
          break
        case 'ArrowLeft':
          skip(-10)
          break
        case 'ArrowRight':
          skip(10)
          break
        case 'ArrowUp':
          e.preventDefault()
          handleVolumeChange(null as any, Math.min(1, volume + 0.1))
          break
        case 'ArrowDown':
          e.preventDefault()
          handleVolumeChange(null as any, Math.max(0, volume - 0.1))
          break
        case 'm':
          toggleMute()
          break
        case 'f':
          handleFullscreen()
          break
        case 'Escape':
          onClose()
          break
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [open, playing, volume, duration])

  if (!item) return null

  const videoUrl = `/api/images/${item.canonical_key}`
  const displayTitle = item.summary?.title || item.filename

  return (
    <GameDialog compat
      open={open}
      onClose={onClose}
      maxWidth={false}
      fullScreen={isMobile}
      PaperProps={{
        sx: {
          bgcolor: 'black',
          backgroundImage: 'none',
          maxWidth: '95vw',
          maxHeight: '95vh',
          m: isMobile ? 0 : 2,
        },
      }}
    >
      <DialogContent
        sx={{
          p: 0,
          display: 'flex',
          flexDirection: 'column',
          height: isMobile ? '100vh' : '90vh',
          minWidth: isMobile ? '100vw' : '80vw',
          overflow: 'hidden',
          position: 'relative',
        }}
        onMouseMove={handleMouseMove}
        onClick={togglePlay}
      >
        {/* Video element */}
        <Box
          component="video"
          ref={videoRef}
          src={videoUrl}
          onTimeUpdate={handleTimeUpdate}
          onLoadedMetadata={handleLoadedMetadata}
          onEnded={handleEnded}
          sx={{
            width: '100%',
            height: '100%',
            objectFit: 'contain',
            bgcolor: 'black',
          }}
        />

        {/* Controls overlay */}
        <Box
          sx={{
            position: 'absolute',
            bottom: 0,
            left: 0,
            right: 0,
            background: 'linear-gradient(to top, rgba(0,0,0,0.9), transparent)',
            p: 2,
            opacity: showControls ? 1 : 0,
            transition: 'opacity 0.3s',
            pointerEvents: showControls ? 'auto' : 'none',
          }}
          onClick={(e) => e.stopPropagation()}
        >
          {/* Progress bar */}
          <Slider
            value={currentTime}
            max={duration || 100}
            onChange={handleSeek}
            sx={{
              color: 'var(--game-primary)',
              height: 4,
              '& .MuiSlider-thumb': {
                width: 12,
                height: 12,
              },
              '& .MuiSlider-rail': {
                bgcolor: 'rgba(255,255,255,0.3)',
              },
            }}
          />

          {/* Controls row */}
          <Stack direction="row" alignItems="center" spacing={1} sx={{ mt: 1 }}>
            <IconButton onClick={() => skip(-10)} sx={{ color: 'white' }} size="small">
              <Replay10Icon />
            </IconButton>

            <IconButton onClick={togglePlay} sx={{ color: 'white' }}>
              {playing ? <PauseIcon fontSize="large" /> : <PlayIcon fontSize="large" />}
            </IconButton>

            <IconButton onClick={() => skip(10)} sx={{ color: 'white' }} size="small">
              <Forward10Icon />
            </IconButton>

            <Typography variant="caption" sx={{ color: 'white', minWidth: 80 }}>
              {formatDuration(currentTime)} / {formatDuration(duration)}
            </Typography>

            <Box sx={{ flex: 1 }} />

            {/* Volume */}
            <Stack direction="row" alignItems="center" spacing={1} sx={{ width: 120 }}>
              <IconButton onClick={toggleMute} sx={{ color: 'white' }} size="small">
                {muted || volume === 0 ? <MuteIcon /> : <VolumeIcon />}
              </IconButton>
              <Slider
                value={muted ? 0 : volume}
                max={1}
                step={0.1}
                onChange={handleVolumeChange}
                sx={{
                  color: 'white',
                  width: 60,
                  '& .MuiSlider-thumb': { width: 10, height: 10 },
                }}
              />
            </Stack>

            <IconButton onClick={handleDownload} sx={{ color: 'white' }} size="small">
              <DownloadIcon />
            </IconButton>

            <IconButton onClick={handleFullscreen} sx={{ color: 'white' }} size="small">
              <FullscreenIcon />
            </IconButton>

            <IconButton onClick={onClose} sx={{ color: 'white' }} size="small">
              <CloseIcon />
            </IconButton>
          </Stack>

          {/* Title and metadata */}
          <Stack direction="row" alignItems="center" spacing={2} sx={{ mt: 1 }}>
            <Typography
              variant="body2"
              sx={{
                color: 'white',
                fontWeight: 500,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
            >
              {displayTitle}
            </Typography>

            <Typography variant="caption" sx={{ color: 'rgba(255,255,255,0.6)' }}>
              {formatFileSize(item.size_bytes)}
            </Typography>

            {item.ecosystem_name && (
              <GameChip
                label={item.ecosystem_name}
                size="small"
                component={Link}
                to={`/discover/ecosystem/${item.ecosystem_slug}`}
                clickable
                sx={{
                  bgcolor: 'rgba(0,188,212,0.2)',
                  color: 'var(--game-primary)',
                  '&:hover': { bgcolor: 'rgba(0,188,212,0.3)' },
                }}
                onClick={(e) => e.stopPropagation()}
              />
            )}
          </Stack>
        </Box>

        {/* Close button (always visible) */}
        <IconButton
          onClick={(e) => {
            e.stopPropagation()
            onClose()
          }}
          sx={{
            position: 'absolute',
            top: 8,
            right: 8,
            color: 'white',
            bgcolor: 'rgba(0,0,0,0.5)',
            '&:hover': { bgcolor: 'rgba(0,0,0,0.7)' },
          }}
        >
          <CloseIcon />
        </IconButton>

        {/* Center play button (when paused) */}
        {!playing && (
          <Box
            sx={{
              position: 'absolute',
              top: '50%',
              left: '50%',
              transform: 'translate(-50%, -50%)',
              width: 80,
              height: 80,
              borderRadius: '50%',
              bgcolor: 'rgba(0,0,0,0.6)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              pointerEvents: 'none',
            }}
          >
            <PlayIcon sx={{ fontSize: 48, color: 'white' }} />
          </Box>
        )}
      </DialogContent>
    </GameDialog>
  )
}

export default VideoDetailModal
