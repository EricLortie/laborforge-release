/**
 * /dev/avatar-workbench — interactive playground for the wireframe
 * avatar's audio→face math.
 *
 * Why this page exists:
 *   The wireframe canvas's math (`AudioToParams.ts`) was rewritten in
 *   PR #506 to use log-perceptual loudness, asymmetric attack/decay,
 *   and a JALI-style two-axis mouth. Unit tests pin the contract, but
 *   nothing beats seeing the face react to real audio.
 *
 *   This page lets anyone with a browser feed audio into the canvas
 *   and watch the math respond — no chat conversation needed, no LLM
 *   credits burned, no agent seeding required.
 *
 * Layout: three columns (responsive — wraps to stacked on narrow
 * screens). Left rail = audio source. Center = canvas + controls.
 * Right rail = live telemetry. Mirrors how a developer reads an
 * audio-reactive system: pick the input, see the output, watch the
 * intermediate signal.
 *
 * Not gated to dev environments at the router level because:
 *   - The route is unauthenticated by design (no chat = no
 *     ecosystem context required).
 *   - The audio is local-only — the workbench never sends a network
 *     request after the page bundle finishes loading.
 *   - The dev affordance is the URL itself — non-developers will
 *     never type it. If we later want to hide it from prod, gate at
 *     the router with `instance_config.environment_label`.
 */
import React, { useCallback, useRef } from 'react'
import { Box, Container, Typography } from '@mui/material'
import {
  AudioSourceCard,
  CanvasStageCard,
  TelemetryCard,
  type TelemetryHandle,
  useWorkbenchAudio,
} from '../../components/dev/avatar-workbench'
import type { AudioFeatures, FaceParams } from '../../types/avatar'

export default function AvatarWorkbenchPage() {
  const audio = useWorkbenchAudio()
  const telemetryRef = useRef<TelemetryHandle | null>(null)

  // The canvas fires this each frame; we push straight into the
  // telemetry handle. No React state involved — direct ref-to-ref so
  // we don't trigger re-renders at 60 Hz.
  const handleAudioFrame = useCallback(
    (features: AudioFeatures, params: FaceParams) => {
      telemetryRef.current?.push(features, params)
    },
    [],
  )

  return (
    <Container
      maxWidth={false}
      sx={{
        py: { xs: 2, md: 3 },
        px: { xs: 2, md: 3 },
        height: '100vh',
        display: 'flex',
        flexDirection: 'column',
        gap: 2,
        overflow: 'hidden',
      }}
      data-page="avatar-workbench"
    >
      {/* Page header — short, dense, sets context. */}
      <Box>
        <Typography
          component="h1"
          sx={{
            color: 'var(--game-text-primary)',
            fontFamily: 'var(--game-font-heading)',
            fontWeight: 700,
            fontSize: '1.4rem',
            letterSpacing: '0.02em',
            lineHeight: 1.2,
          }}
        >
          Avatar workbench
        </Typography>
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-muted)',
            fontSize: '0.8rem',
            mt: 0.5,
            maxWidth: 880,
          }}
        >
          Interactive bench for the wireframe avatar's audio → face math (
          <code style={{ fontFamily: 'var(--game-font-mono, monospace)' }}>AudioToParams.ts</code>
          ). Drop in any audio file, or use a generated test signal, and watch the analyser
          features turn into face parameters in real time. Self-contained — no agent context
          required, no network calls after the bundle loads.
        </Typography>
      </Box>

      {/* Three-column workbench. Auto-fit lets it wrap on tablets. */}
      <Box
        sx={{
          flex: 1,
          minHeight: 0,
          display: 'grid',
          gridTemplateColumns: {
            xs: '1fr',
            md: '320px 1fr 360px',
          },
          gap: 2,
        }}
      >
        <AudioSourceCard audio={audio} />
        <CanvasStageCard audioElement={audio.audioElement} onAudioFrame={handleAudioFrame} />
        <TelemetryCard ref={telemetryRef} />
      </Box>
    </Container>
  )
}
