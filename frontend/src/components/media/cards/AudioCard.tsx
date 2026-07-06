import React, { useRef, useState } from 'react'
import AudioIcon from '@mui/icons-material/Audiotrack'
import PauseIcon from '@mui/icons-material/Pause'
import PlayIcon from '@mui/icons-material/PlayArrow'
import {
  Box,
  IconButton,
  LinearProgress,
  Stack,
  Typography,
  alpha
} from '@mui/material'
import { Link } from 'react-router-dom'
import { formatDuration, formatFileSize } from '../../../api/media'
import type { MediaItem } from '../../../types/media'
import { keyboardClickable } from '../../../utils/a11y'
/**
 * AudioCard Component
 *
 * SoundCloud-style audio card with inline play/pause button,
 * title, duration, and waveform placeholder.
 */



export interface AudioCardProps {
  item: MediaItem
  /** Whether to show the ecosystem/agent source info */
  showSource?: boolean
  /** onClick handler for the card (if not using as link) */
  onClick?: () => void
}

export function AudioCard({ item, showSource = true, onClick }: AudioCardProps) {
  const [isPlaying, setIsPlaying] = useState(false)
  const [progress, setProgress] = useState(0)
  const [currentTime, setCurrentTime] = useState(0)
  const audioRef = useRef<HTMLAudioElement | null>(null)

  const displayTitle = item.summary?.title || item.filename
  const duration = item.duration_seconds || 0

  const handlePlayPause = (e: React.MouseEvent) => {
    e.preventDefault()
    e.stopPropagation()

    if (!audioRef.current) {
      // Create audio element on first play
      audioRef.current = new Audio(`/api/images/${item.canonical_key}`)
      audioRef.current.addEventListener('timeupdate', () => {
        if (audioRef.current) {
          const time = audioRef.current.currentTime
          setCurrentTime(time)
          if (duration > 0) {
            setProgress((time / duration) * 100)
          }
        }
      })
      audioRef.current.addEventListener('ended', () => {
        setIsPlaying(false)
        setProgress(0)
        setCurrentTime(0)
      })
    }

    if (isPlaying) {
      audioRef.current.pause()
      setIsPlaying(false)
    } else {
      audioRef.current.play()
      setIsPlaying(true)
    }
  }

  const handleProgressClick = (e: React.MouseEvent<HTMLDivElement>) => {
    e.preventDefault()
    e.stopPropagation()

    if (audioRef.current && duration > 0) {
      const rect = e.currentTarget.getBoundingClientRect()
      const clickX = e.clientX - rect.left
      const percent = clickX / rect.width
      const newTime = percent * duration
      audioRef.current.currentTime = newTime
      setCurrentTime(newTime)
      setProgress(percent * 100)
    }
  }

  return (
    <Box
      component={onClick ? 'div' : Link}
      to={onClick ? undefined : `/discover/audio/${item.id}`}
      onClick={onClick}
      {...(onClick ? keyboardClickable(onClick) : {})}
      aria-label={onClick ? `Open ${displayTitle}` : undefined}
      sx={{
        display: 'block',
        borderRadius: 2,
        bgcolor: 'var(--game-surface-dark)',
        border: '1px solid var(--game-border-subtle)',
        cursor: 'pointer',
        textDecoration: 'none',
        transition: 'transform 0.2s, box-shadow 0.2s, border-color 0.2s',
        '&:hover': {
          transform: 'translateY(-2px)',
          boxShadow: `0 4px 16px ${alpha('#000', 0.2)}`,
          borderColor: 'var(--game-primary)',
        },
      }}
    >
      <Stack direction="row" spacing={2} sx={{ p: 2 }} alignItems="center">
        {/* Play/Pause Button */}
        <IconButton
          onClick={handlePlayPause}
          sx={{
            width: 48,
            height: 48,
            bgcolor: isPlaying ? 'var(--game-primary)' : 'var(--game-surface-medium)',
            color: isPlaying ? 'black' : 'var(--game-primary)',
            border: '2px solid var(--game-primary)',
            transition: 'all 0.2s',
            '&:hover': {
              bgcolor: 'var(--game-primary)',
              color: 'black',
            },
          }}
        >
          {isPlaying ? <PauseIcon /> : <PlayIcon />}
        </IconButton>

        {/* Info and Progress */}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          {/* Title */}
          <Typography
            variant="body2"
            sx={{
              color: 'var(--game-text-primary)',
              fontWeight: 500,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
              mb: 0.5,
            }}
          >
            {displayTitle}
          </Typography>

          {/* Progress bar (waveform placeholder) */}
          <Box
            onClick={handleProgressClick}
            sx={{
              position: 'relative',
              height: 24,
              bgcolor: 'var(--game-surface-medium)',
              borderRadius: 1,
              overflow: 'hidden',
              cursor: 'pointer',
              mb: 0.5,
            }}
          >
            {/* Waveform visualization placeholder */}
            <Box
              sx={{
                position: 'absolute',
                top: 0,
                left: 0,
                right: 0,
                bottom: 0,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-evenly',
                px: 0.5,
              }}
            >
              {/* Generate pseudo-random waveform bars */}
              {Array.from({ length: 40 }, (_, i) => {
                const height = 20 + Math.sin(i * 0.5 + item.id) * 30 + Math.random() * 20
                return (
                  <Box
                    key={i}
                    sx={{
                      width: 2,
                      height: `${Math.min(90, Math.max(20, height))}%`,
                      bgcolor: i / 40 * 100 < progress
                        ? 'var(--game-primary)'
                        : 'var(--game-text-muted)',
                      borderRadius: 0.5,
                      transition: 'background-color 0.1s',
                    }}
                  />
                )
              })}
            </Box>
          </Box>

          {/* Time and Source */}
          <Stack direction="row" justifyContent="space-between" alignItems="center">
            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-text-secondary)',
                fontFamily: 'monospace',
              }}
            >
              {formatDuration(currentTime)} / {formatDuration(duration)}
            </Typography>

            {showSource && (item.agent_name || item.ecosystem_name) && (
              <Stack direction="row" spacing={0.5} alignItems="center">
                {item.agent_name && (
                  <Typography variant="caption" sx={{ color: 'var(--game-primary)' }}>
                    {item.agent_name}
                  </Typography>
                )}
                {item.ecosystem_name && !item.agent_name && (
                  <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                    {item.ecosystem_name}
                  </Typography>
                )}
              </Stack>
            )}
          </Stack>
        </Box>

        {/* Audio icon placeholder */}
        <Box
          sx={{
            width: 40,
            height: 40,
            borderRadius: 1,
            bgcolor: 'var(--game-surface-medium)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <AudioIcon sx={{ color: 'var(--game-text-muted)' }} />
        </Box>
      </Stack>
    </Box>
  )
}

export default AudioCard
