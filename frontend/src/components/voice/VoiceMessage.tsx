import React, { useMemo, useRef, useState } from 'react'
import AudioIcon from '@mui/icons-material/Audiotrack'
import PauseIcon from '@mui/icons-material/Pause'
import PlayIcon from '@mui/icons-material/PlayArrow'
import StopIcon from '@mui/icons-material/Stop'
import { Box, IconButton, Typography } from '@mui/material'
import { Message } from '../../types/chat'


interface VoiceMessageProps {
  message: Message
  isUser: boolean
  onPlay?: () => void
  onPause?: () => void
  onStop?: () => void
}

export default function VoiceMessage({ message, isUser, onPlay, onPause, onStop }: VoiceMessageProps) {
  const audioUrl: string | undefined = useMemo(() => {
    // Prefer explicit metadata.audio_url; fallback to message.text if it looks like a URL
    const url = message.metadata?.audio_url || message.metadata?.voice_url
    if (typeof url === 'string') return url
    if (typeof message.text === 'string' && /^https?:\/\//.test(message.text)) return message.text
    return undefined
  }, [message])

  const audioRef = useRef<HTMLAudioElement | null>(null)
  const [isPlaying, setIsPlaying] = useState(false)

  const handlePlay = async () => {
    if (!audioRef.current) return
    try {
      await audioRef.current.play()
      setIsPlaying(true)
      onPlay?.()
    } catch (e) {
      // Swallow; UI shows no special error for now
      setIsPlaying(false)
    }
  }

  const handlePause = () => {
    if (!audioRef.current) return
    audioRef.current.pause()
    setIsPlaying(false)
    onPause?.()
  }

  const handleStop = () => {
    if (!audioRef.current) return
    audioRef.current.pause()
    audioRef.current.currentTime = 0
    setIsPlaying(false)
    onStop?.()
  }

  if (!audioUrl) {
    return (
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <AudioIcon fontSize="small" />
        <Typography variant="body2">No audio available</Typography>
      </Box>
    )
  }

  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
      <audio ref={audioRef} src={audioUrl} preload="metadata" />
      <IconButton size="small" color={isUser ? 'inherit' : 'primary'} onClick={isPlaying ? handlePause : handlePlay}>
        {isPlaying ? <PauseIcon /> : <PlayIcon />}
      </IconButton>
      <IconButton size="small" onClick={handleStop}>
        <StopIcon />
      </IconButton>
      <Typography variant="body2" sx={{ opacity: 0.8 }}>
        {message.metadata?.audio_filename || 'Voice message'}
      </Typography>
    </Box>
  )
}




