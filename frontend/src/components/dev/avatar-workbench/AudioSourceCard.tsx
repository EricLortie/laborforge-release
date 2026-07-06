/**
 * AudioSourceCard — the workbench's left rail.
 *
 * One responsibility: let the user choose what's feeding the canvas.
 *
 * Three input modes the user can flip between freely:
 *   - **File** — drag-drop or click to pick any audio file from disk.
 *     The most production-realistic source (real speech, music, podcasts).
 *   - **Generated signal** — built-in synth: silence, sine sweep, vowel
 *     formant test, beat test. Useful for verifying SPECIFIC math
 *     properties (e.g. vowel-axis discrimination only shows clearly on
 *     the formant test).
 *   - **Status / transport** — play/pause, scrub, volume. Common to all
 *     sources because they all funnel through the same `<audio>`.
 *
 * Visual language matches the platform's game theme: GameCard shell,
 * game CSS variables for color tokens, GameChip for status pills,
 * GameButton for actions. No raw MUI palette assumptions.
 */
import React, { useCallback, useRef } from 'react'
import { Box, Slider, Stack, Typography } from '@mui/material'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import PauseIcon from '@mui/icons-material/Pause'
import UploadFileIcon from '@mui/icons-material/UploadFile'
import {
  GameAlert,
  GameButton,
  GameCard,
  GameChip,
} from '../../game'
import type { SignalKind, WorkbenchAudioControls, WorkbenchAudioState } from './useWorkbenchAudio'

export interface AudioSourceCardProps {
  audio: WorkbenchAudioState & WorkbenchAudioControls
}

const SIGNAL_OPTIONS: Array<{
  kind: Exclude<SignalKind, 'file'>
  label: string
  detail: string
}> = [
  {
    kind: 'silence',
    label: 'Silence',
    detail: 'Zero input. Verify idle motion + silence decay.',
  },
  {
    kind: 'sine-sweep',
    label: 'Sine sweep',
    detail: '100 Hz → 2 kHz over 4 s. Loudness consistency.',
  },
  {
    kind: 'vowel-test',
    label: 'Vowel formants',
    detail: '/a/ /e/ /i/ /o/ /u/ × 1 s. Vowel-axis check.',
  },
  {
    kind: 'beat-test',
    label: 'Beat test',
    detail: '4× 200 ms noise bursts. Attack vs release.',
  },
]

function formatTime(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0:00'
  const m = Math.floor(seconds / 60)
  const s = Math.floor(seconds % 60)
  return `${m}:${s.toString().padStart(2, '0')}`
}

export function AudioSourceCard({ audio }: AudioSourceCardProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const onFileButtonClick = useCallback(() => {
    fileInputRef.current?.click()
  }, [])

  const onFilePicked = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0]
      if (file) void audio.loadFile(file)
      // Reset so the same file can be re-picked (browsers cache the last value).
      e.target.value = ''
    },
    [audio],
  )

  const onDrop = useCallback(
    (e: React.DragEvent<HTMLDivElement>) => {
      e.preventDefault()
      const file = e.dataTransfer.files?.[0]
      if (file && file.type.startsWith('audio/')) {
        void audio.loadFile(file)
      }
    },
    [audio],
  )

  const onDragOver = useCallback((e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault()
  }, [])

  return (
    <GameCard
      cornerAccents
      sx={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        minHeight: 0,
      }}
    >
      <Box sx={{ p: 2, display: 'flex', flexDirection: 'column', gap: 2.5, height: '100%', overflow: 'auto' }}>
        <Box>
          <Typography
            variant="subtitle2"
            sx={{
              color: 'var(--game-text-primary)',
              fontFamily: 'var(--game-font-heading)',
              letterSpacing: '0.05em',
              textTransform: 'uppercase',
              mb: 0.5,
            }}
          >
            Audio source
          </Typography>
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.7rem' }}>
            Whatever's loaded here feeds the canvas's analyser. The math reacts the same way regardless of origin.
          </Typography>
        </Box>

        {audio.error && (
          <GameAlert severity="error" sx={{ fontSize: '0.75rem' }}>
            {audio.error}
          </GameAlert>
        )}

        {/* --- File upload zone --- */}
        <Box
          onDrop={onDrop}
          onDragOver={onDragOver}
          sx={{
            border: '1px dashed var(--game-border-subtle, rgba(255,255,255,0.2))',
            borderRadius: 1,
            p: 2,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: 1.25,
            backgroundColor: 'var(--game-surface-light, rgba(255,255,255,0.03))',
            transition: 'border-color 150ms, background-color 150ms',
            '&:hover': {
              borderColor: 'var(--game-primary-dim, rgba(0,240,255,0.4))',
            },
          }}
        >
          <UploadFileIcon sx={{ color: 'var(--game-text-muted)', fontSize: 28 }} />
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.7rem', textAlign: 'center' }}>
            Drop an audio file here, or
          </Typography>
          <GameButton size="sm" variant="primary" onClick={onFileButtonClick}>
            Choose file
          </GameButton>
          <input
            ref={fileInputRef}
            type="file"
            accept="audio/*"
            style={{ display: 'none' }}
            onChange={onFilePicked}
          />
          <Typography
            variant="caption"
            sx={{
              color: 'var(--game-text-muted)',
              fontSize: '0.65rem',
              textAlign: 'center',
              fontFamily: 'var(--game-font-mono, monospace)',
            }}
          >
            mp3 · wav · ogg · m4a
          </Typography>
        </Box>

        {/* --- Generated signals --- */}
        <Box>
          <Typography
            variant="overline"
            sx={{ color: 'var(--game-text-muted)', fontSize: '0.65rem', display: 'block', mb: 1 }}
          >
            Generated signals
          </Typography>
          <Stack spacing={1}>
            {SIGNAL_OPTIONS.map((opt) => {
              const selected = audio.kind === opt.kind
              return (
                <Box
                  key={opt.kind}
                  onClick={() => void audio.loadSignal(opt.kind)}
                  sx={{
                    cursor: 'pointer',
                    border: '1px solid',
                    borderColor: selected
                      ? 'var(--game-primary, #00f0ff)'
                      : 'var(--game-border-subtle, rgba(255,255,255,0.1))',
                    backgroundColor: selected
                      ? 'var(--game-primary-dim, rgba(0,240,255,0.08))'
                      : 'transparent',
                    borderRadius: 1,
                    p: 1.25,
                    transition: 'border-color 120ms, background-color 120ms',
                    '&:hover': {
                      borderColor: 'var(--game-primary-dim, rgba(0,240,255,0.4))',
                    },
                  }}
                  data-signal-kind={opt.kind}
                  data-selected={selected ? 'true' : 'false'}
                >
                  <Typography
                    variant="body2"
                    sx={{
                      color: selected ? 'var(--game-primary, #00f0ff)' : 'var(--game-text-primary)',
                      fontFamily: 'var(--game-font-heading)',
                      fontWeight: 600,
                      fontSize: '0.8rem',
                      mb: 0.3,
                    }}
                  >
                    {opt.label}
                  </Typography>
                  <Typography
                    variant="caption"
                    sx={{
                      color: 'var(--game-text-muted)',
                      fontSize: '0.7rem',
                      lineHeight: 1.4,
                    }}
                  >
                    {opt.detail}
                  </Typography>
                </Box>
              )
            })}
          </Stack>
          {audio.isRendering && (
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.7rem', mt: 1, display: 'block' }}>
              Rendering signal…
            </Typography>
          )}
        </Box>

        {/* --- Transport --- */}
        <Box
          sx={{
            mt: 'auto',
            pt: 2,
            borderTop: '1px solid var(--game-border-subtle, rgba(255,255,255,0.1))',
          }}
        >
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 1 }}>
            <Typography variant="overline" sx={{ color: 'var(--game-text-muted)', fontSize: '0.65rem' }}>
              Now loaded
            </Typography>
            <GameChip
              size="small"
              label={audio.kind.replace('-', ' ')}
              sx={{ textTransform: 'lowercase', fontSize: '0.65rem' }}
            />
          </Box>
          <Typography
            variant="body2"
            sx={{
              color: 'var(--game-text-primary)',
              fontSize: '0.75rem',
              fontFamily: 'var(--game-font-mono, monospace)',
              mb: 1.5,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
            title={audio.label}
          >
            {audio.label}
          </Typography>

          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 1.5 }}>
            <GameButton
              size="sm"
              variant={audio.isPlaying ? 'secondary' : 'primary'}
              onClick={() => (audio.isPlaying ? audio.pause() : void audio.play())}
              disabled={audio.kind === 'silence'}
              startIcon={audio.isPlaying ? <PauseIcon sx={{ fontSize: 16 }} /> : <PlayArrowIcon sx={{ fontSize: 16 }} />}
            >
              {audio.isPlaying ? 'Pause' : 'Play'}
            </GameButton>
            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-text-muted)',
                fontSize: '0.7rem',
                fontFamily: 'var(--game-font-mono, monospace)',
                fontVariantNumeric: 'tabular-nums',
                ml: 'auto',
              }}
            >
              {formatTime(audio.currentTime)} / {formatTime(audio.duration)}
            </Typography>
          </Box>

          {audio.duration > 0 && (
            <Slider
              size="small"
              value={audio.currentTime}
              min={0}
              max={audio.duration}
              step={0.05}
              onChange={(_, v) => audio.seek(typeof v === 'number' ? v : v[0])}
              sx={{
                color: 'var(--game-primary, #00f0ff)',
                mb: 1.5,
                '& .MuiSlider-thumb': { width: 12, height: 12 },
              }}
            />
          )}

          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.65rem', minWidth: 36 }}>
              vol
            </Typography>
            <Slider
              size="small"
              value={audio.volume}
              min={0}
              max={1}
              step={0.01}
              onChange={(_, v) => audio.setVolume(typeof v === 'number' ? v : v[0])}
              sx={{
                color: 'var(--game-text-muted)',
                '& .MuiSlider-thumb': { width: 10, height: 10 },
              }}
            />
            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-text-muted)',
                fontSize: '0.65rem',
                minWidth: 28,
                textAlign: 'right',
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {Math.round(audio.volume * 100)}
            </Typography>
          </Box>
        </Box>
      </Box>
    </GameCard>
  )
}

export default AudioSourceCard
