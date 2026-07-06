import React, { useEffect, useMemo, useRef, useState } from 'react'
import AudioIcon from '@mui/icons-material/Audiotrack'
import CloseIcon from '@mui/icons-material/Close'
import DownloadIcon from '@mui/icons-material/Download'
import Forward10Icon from '@mui/icons-material/Forward10'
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
import { GameCard, GameChip, GameDialog } from '../../game'
/**
 * AudioDetailModal Component
 *
 * Modal for audio playback with waveform visualization and metadata.
 */

export interface AudioDetailModalProps {
  open: boolean
  onClose: () => void
  item: MediaItem | null
}

export function AudioDetailModal({ open, onClose, item }: AudioDetailModalProps) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'))
  const audioRef = useRef<HTMLAudioElement>(null)

  const [playing, setPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [volume, setVolume] = useState(1)
  const [muted, setMuted] = useState(false)

  // Generate pseudo-random waveform based on item id
  const waveformBars = useMemo(() => {
    if (!item) return []
    return Array.from({ length: 100 }, (_, i) => {
      const seed = item.id + i
      return 20 + Math.sin(seed * 0.3) * 30 + (Math.sin(seed * 0.7) * 20)
    })
  }, [item?.id])

  // Reset state when modal opens
  useEffect(() => {
    if (open && audioRef.current) {
      audioRef.current.currentTime = 0
      setCurrentTime(0)
      setPlaying(false)
    }
  }, [open, item?.id])

  const togglePlay = () => {
    if (!audioRef.current) return

    if (playing) {
      audioRef.current.pause()
    } else {
      audioRef.current.play()
    }
    setPlaying(!playing)
  }

  const handleTimeUpdate = () => {
    if (audioRef.current) {
      setCurrentTime(audioRef.current.currentTime)
    }
  }

  const handleLoadedMetadata = () => {
    if (audioRef.current) {
      setDuration(audioRef.current.duration)
    }
  }

  const handleSeek = (_: Event, value: number | number[]) => {
    if (audioRef.current && typeof value === 'number') {
      audioRef.current.currentTime = value
      setCurrentTime(value)
    }
  }

  const handleVolumeChange = (_: Event, value: number | number[]) => {
    if (audioRef.current && typeof value === 'number') {
      audioRef.current.volume = value
      setVolume(value)
      setMuted(value === 0)
    }
  }

  const toggleMute = () => {
    if (audioRef.current) {
      audioRef.current.muted = !muted
      setMuted(!muted)
    }
  }

  const skip = (seconds: number) => {
    if (audioRef.current) {
      audioRef.current.currentTime = Math.max(
        0,
        Math.min(duration, audioRef.current.currentTime + seconds)
      )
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
  }

  const handleWaveformClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!audioRef.current || !duration) return
    const rect = e.currentTarget.getBoundingClientRect()
    const clickX = e.clientX - rect.left
    const percent = clickX / rect.width
    const newTime = percent * duration
    audioRef.current.currentTime = newTime
    setCurrentTime(newTime)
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
        case 'Escape':
          onClose()
          break
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [open, playing, volume, duration])

  if (!item) return null

  const audioUrl = `/api/images/${item.canonical_key}`
  const displayTitle = item.summary?.title || item.filename
  const progress = duration > 0 ? (currentTime / duration) * 100 : 0

  return (
    <GameDialog compat
      open={open}
      onClose={onClose}
      maxWidth="sm"
      fullWidth
      PaperProps={{
        sx: {
          bgcolor: 'var(--game-surface-dark)',
          backgroundImage: 'none',
          border: '1px solid var(--game-border-medium)',
        },
      }}
    >
      <DialogContent sx={{ p: 0 }}>
        {/* Hidden audio element */}
        <audio
          ref={audioRef}
          src={audioUrl}
          onTimeUpdate={handleTimeUpdate}
          onLoadedMetadata={handleLoadedMetadata}
          onEnded={handleEnded}
        />

        {/* Header */}
        <Box
          sx={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            p: 2,
            borderBottom: '1px solid var(--game-border-subtle)',
          }}
        >
          <Stack direction="row" spacing={2} alignItems="center">
            <Box
              sx={{
                width: 48,
                height: 48,
                borderRadius: 2,
                bgcolor: 'var(--game-surface-medium)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <AudioIcon sx={{ color: 'var(--game-primary)', fontSize: 28 }} />
            </Box>
            <Box>
              <Typography
                variant="subtitle1"
                sx={{
                  color: 'var(--game-text-primary)',
                  fontWeight: 600,
                  fontFamily: 'var(--game-font-heading)',
                }}
              >
                {displayTitle}
              </Typography>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                {formatFileSize(item.size_bytes)} • {item.content_type}
              </Typography>
            </Box>
          </Stack>

          <IconButton onClick={onClose} sx={{ color: 'var(--game-text-muted)' }}>
            <CloseIcon />
          </IconButton>
        </Box>

        {/* Waveform visualization */}
        <Box
          sx={{
            p: 3,
            bgcolor: 'var(--game-surface-medium)',
          }}
        >
          <Box
            onClick={handleWaveformClick}
            sx={{
              height: 80,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-evenly',
              cursor: 'pointer',
              borderRadius: 1,
              px: 1,
            }}
          >
            {waveformBars.map((height, i) => {
              const isPlayed = (i / waveformBars.length) * 100 < progress
              return (
                <Box
                  key={i}
                  sx={{
                    width: 3,
                    height: `${Math.min(90, Math.max(20, height))}%`,
                    bgcolor: isPlayed ? 'var(--game-primary)' : 'var(--game-text-muted)',
                    borderRadius: 1,
                    transition: 'background-color 0.1s',
                    opacity: isPlayed ? 1 : 0.5,
                  }}
                />
              )
            })}
          </Box>

          {/* Time display */}
          <Stack
            direction="row"
            justifyContent="space-between"
            sx={{ mt: 1, px: 1 }}
          >
            <Typography
              variant="caption"
              sx={{ color: 'var(--game-text-secondary)', fontFamily: 'monospace' }}
            >
              {formatDuration(currentTime)}
            </Typography>
            <Typography
              variant="caption"
              sx={{ color: 'var(--game-text-muted)', fontFamily: 'monospace' }}
            >
              {formatDuration(duration)}
            </Typography>
          </Stack>
        </Box>

        {/* Controls */}
        <Box sx={{ p: 2 }}>
          <Stack direction="row" alignItems="center" justifyContent="center" spacing={2}>
            <IconButton
              onClick={() => skip(-10)}
              sx={{ color: 'var(--game-text-secondary)' }}
            >
              <Replay10Icon />
            </IconButton>

            <IconButton
              onClick={togglePlay}
              sx={{
                width: 64,
                height: 64,
                bgcolor: 'var(--game-primary)',
                color: 'black',
                '&:hover': { bgcolor: 'var(--game-primary)', opacity: 0.9 },
              }}
            >
              {playing ? <PauseIcon fontSize="large" /> : <PlayIcon fontSize="large" />}
            </IconButton>

            <IconButton
              onClick={() => skip(10)}
              sx={{ color: 'var(--game-text-secondary)' }}
            >
              <Forward10Icon />
            </IconButton>
          </Stack>

          {/* Volume control */}
          <Stack
            direction="row"
            alignItems="center"
            justifyContent="center"
            spacing={2}
            sx={{ mt: 2 }}
          >
            <IconButton
              onClick={toggleMute}
              sx={{ color: 'var(--game-text-secondary)' }}
              size="small"
            >
              {muted || volume === 0 ? <MuteIcon /> : <VolumeIcon />}
            </IconButton>
            <Slider
              value={muted ? 0 : volume}
              max={1}
              step={0.1}
              onChange={handleVolumeChange}
              sx={{
                width: 120,
                color: 'var(--game-primary)',
                '& .MuiSlider-thumb': { width: 12, height: 12 },
              }}
            />
            <IconButton
              onClick={handleDownload}
              sx={{ color: 'var(--game-text-secondary)' }}
              size="small"
            >
              <DownloadIcon />
            </IconButton>
          </Stack>
        </Box>

        {/* Metadata */}
        {(item.summary?.description || item.ecosystem_name || item.agent_name) && (
          <Box
            sx={{
              p: 2,
              borderTop: '1px solid var(--game-border-subtle)',
            }}
          >
            {item.summary?.description && (
              <Typography
                variant="body2"
                sx={{
                  color: 'var(--game-text-secondary)',
                  mb: 2,
                }}
              >
                {item.summary.description}
              </Typography>
            )}

            <Stack direction="row" spacing={1} flexWrap="wrap">
              {item.ecosystem_name && (
                <GameChip
                  label={item.ecosystem_name}
                  size="small"
                  component={Link}
                  to={`/discover/ecosystem/${item.ecosystem_slug}`}
                  clickable
                  sx={{
                    bgcolor: 'rgba(0,188,212,0.15)',
                    color: 'var(--game-primary)',
                    border: '1px solid var(--game-primary)',
                  }}
                />
              )}
              {item.agent_name && (
                <GameChip
                  label={item.agent_name}
                  size="small"
                  component={Link}
                  to={`/discover/agent/${item.agent_slug}`}
                  clickable
                  sx={{
                    bgcolor: 'rgba(156,39,176,0.15)',
                    color: '#ce93d8',
                    border: '1px solid #ce93d8',
                  }}
                />
              )}
              {item.summary?.tags?.map((tag) => (
                <GameChip
                  key={tag}
                  label={tag}
                  size="small"
                  variant="outlined"
                  sx={{
                    borderColor: 'var(--game-border-medium)',
                    color: 'var(--game-text-secondary)',
                  }}
                />
              ))}
            </Stack>
          </Box>
        )}
      </DialogContent>
    </GameDialog>
  )
}

export default AudioDetailModal
