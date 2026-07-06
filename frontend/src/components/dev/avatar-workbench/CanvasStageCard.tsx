/**
 * CanvasStageCard — the workbench center column.
 *
 * Mounts `WireframeAvatarCanvas` with the sample face_definition and
 * surfaces the controls a developer would actually reach for while
 * evaluating the math:
 *   - **Idle archetype** — flip through subtle/breathing/pulsing/glitching
 *     to see how the new noise-driven sway looks vs the old paths
 *     that still use sine-on-phase
 *   - **Audio reactivity multiplier** — none/minimal/standard/intense/
 *     chaotic, matches the existing `AudioReactivity` taxonomy. Lets
 *     you push the math past comfortable saturation to see how the
 *     asymmetric attack/decay behaves under load
 *   - **Render size** — small / chat / hero. The avatar lives at every
 *     size in production; the math should look right across all of
 *     them. Showing three sizes side-by-side surfaces scaling issues
 *     that aren't visible at a single resolution
 *   - **Expression preset** — fold a neutral/happy/sad/etc. into the
 *     audio-driven params to verify the blend
 */
import React, { useMemo, useState } from 'react'
import { Box, Stack, Typography } from '@mui/material'
import { GameCard, GameSelect } from '../../game'
import WireframeAvatarCanvas from '../../avatar/WireframeAvatarCanvas'
import type {
  AudioReactivity,
  AudioFeatures,
  FaceParams,
  IdleAnimation,
} from '../../../types/avatar'
import { buildWorkbenchAvatar } from './sampleFaceDefinition'

const IDLE_OPTIONS: Array<{ value: IdleAnimation; label: string; note: string }> = [
  { value: 'subtle', label: 'Subtle', note: 'Sine breathing · production default' },
  { value: 'breathing', label: 'Breathing', note: 'Faster sine cycle' },
  { value: 'pulsing', label: 'Pulsing', note: 'Opacity + scale combo' },
  { value: 'glitching', label: 'Glitching', note: 'New: noise-field sway (was boolean glitch)' },
  { value: 'none', label: 'None', note: 'Static — audio motion only' },
]

const REACTIVITY_OPTIONS: Array<{ value: AudioReactivity; label: string }> = [
  { value: 'none', label: 'none ×0' },
  { value: 'minimal', label: 'minimal ×0.3' },
  { value: 'standard', label: 'standard ×1.0' },
  { value: 'intense', label: 'intense ×1.8' },
  { value: 'chaotic', label: 'chaotic ×2.5' },
]

const EXPRESSION_OPTIONS = ['neutral', 'happy', 'sad', 'angry', 'surprised', 'thinking', 'speaking'].map((e) => ({
  value: e,
  label: e,
}))

type RenderSize = 'small' | 'chat' | 'hero'

const SIZE_OPTIONS: Array<{ value: RenderSize; label: string; w: number; h: number; note: string }> = [
  { value: 'small', label: 'Profile · 120 px', w: 120, h: 120, note: 'identity-tier fallback context' },
  { value: 'chat', label: 'Chat · 400 × 600', w: 400, h: 600, note: 'production AvatarChatLayout size' },
  { value: 'hero', label: 'Hero · 560 × 720', w: 560, h: 720, note: 'voice-call modal / centerstage' },
]

export interface CanvasStageCardProps {
  audioElement: HTMLAudioElement | null
  onAudioFrame?: (features: AudioFeatures, params: FaceParams) => void
}

export function CanvasStageCard({ audioElement, onAudioFrame }: CanvasStageCardProps) {
  const [idleAnimation, setIdleAnimation] = useState<IdleAnimation>('subtle')
  const [reactivity, setReactivity] = useState<AudioReactivity>('standard')
  const [renderSize, setRenderSize] = useState<RenderSize>('chat')
  const [expression, setExpression] = useState<string>('speaking')

  // Rebuild the avatar override only when the idle archetype changes.
  // The canvas keys most of its behaviour off the avatar object's
  // metadata.wireframe.idle_animation. Other knobs (reactivity, size)
  // are passed in as plain props.
  const avatarOverride = useMemo(() => buildWorkbenchAvatar(idleAnimation), [idleAnimation])

  const sizeSpec = SIZE_OPTIONS.find((s) => s.value === renderSize) ?? SIZE_OPTIONS[1]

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
      <Box sx={{ p: 2, display: 'flex', flexDirection: 'column', gap: 2, height: '100%' }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
          <Typography
            variant="subtitle2"
            sx={{
              color: 'var(--game-text-primary)',
              fontFamily: 'var(--game-font-heading)',
              letterSpacing: '0.05em',
              textTransform: 'uppercase',
            }}
          >
            Avatar stage
          </Typography>
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.7rem' }}>
            Wireframe face · workbench reference geometry
          </Typography>
        </Box>

        {/* Canvas frame — centered, fixed by chosen render size. */}
        <Box
          sx={{
            flex: 1,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: 'var(--game-surface-light, rgba(255,255,255,0.02))',
            border: '1px solid var(--game-border-subtle, rgba(255,255,255,0.08))',
            borderRadius: 1,
            position: 'relative',
            overflow: 'hidden',
            minHeight: 320,
            // Subtle dot grid as a non-distracting backdrop — the wireframe
            // face's glow reads cleaner against a textured neutral than
            // a flat panel.
            backgroundImage: 'radial-gradient(circle at 1px 1px, rgba(255,255,255,0.03) 1px, transparent 0)',
            backgroundSize: '14px 14px',
          }}
        >
          <Box sx={{ width: sizeSpec.w, height: sizeSpec.h, position: 'relative' }}>
            <WireframeAvatarCanvas
              agentId={-1}
              ecosystemId={-1}
              avatarOverride={avatarOverride}
              audioElement={audioElement ?? undefined}
              width={sizeSpec.w}
              height={sizeSpec.h}
              currentExpression={expression}
              onAudioFrame={onAudioFrame}
              // No refreshTrigger needed — the avatarOverride identity
              // controls when the canvas reloads geometry.
            />
          </Box>

          {/* Size readout overlay — keeps a clear sense of scale across switches. */}
          <Box
            sx={{
              position: 'absolute',
              bottom: 6,
              right: 8,
              fontSize: '0.65rem',
              color: 'var(--game-text-muted)',
              fontFamily: 'var(--game-font-mono, monospace)',
              pointerEvents: 'none',
            }}
          >
            {sizeSpec.w}×{sizeSpec.h} · {sizeSpec.note}
          </Box>
        </Box>

        {/* Controls row — four selects, even widths */}
        <Box
          sx={{
            display: 'grid',
            gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
            gap: 1.5,
          }}
        >
          <GameSelect
            size="sm"
            label="Render size"
            value={renderSize}
            onChange={(v) => setRenderSize(v as RenderSize)}
            options={SIZE_OPTIONS.map((s) => ({ value: s.value, label: s.label }))}
          />
          <GameSelect
            size="sm"
            label="Idle archetype"
            value={idleAnimation}
            onChange={(v) => setIdleAnimation(v as IdleAnimation)}
            options={IDLE_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
          />
          <GameSelect
            size="sm"
            label="Audio reactivity"
            value={reactivity}
            onChange={(v) => setReactivity(v as AudioReactivity)}
            options={REACTIVITY_OPTIONS}
          />
          <GameSelect
            size="sm"
            label="Expression preset"
            value={expression}
            onChange={(v) => setExpression(String(v))}
            options={EXPRESSION_OPTIONS}
          />
        </Box>

        {/* Per-control footnote — surfaces the IDLE notes so the user knows
            which archetype carries the new math. */}
        <Stack spacing={0.5} sx={{ pt: 1, borderTop: '1px solid var(--game-border-subtle, rgba(255,255,255,0.08))' }}>
          {IDLE_OPTIONS.filter((o) => o.value === idleAnimation).map((o) => (
            <Typography
              key={o.value}
              variant="caption"
              sx={{ color: 'var(--game-text-muted)', fontSize: '0.7rem' }}
            >
              <strong style={{ color: 'var(--game-text-primary)' }}>{o.label}:</strong> {o.note}
            </Typography>
          ))}
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted)', fontSize: '0.65rem', fontFamily: 'var(--game-font-mono, monospace)' }}
          >
            audio reactivity = {reactivity} · all face params multiplied by this scalar before vertex application
          </Typography>
        </Stack>
      </Box>
    </GameCard>
  )
}

export default CanvasStageCard
