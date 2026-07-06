import React from 'react'
import { Alert, Box, CircularProgress, Link, Typography } from '@mui/material'
import type { CapabilityHintsSummary } from '../../api'

export interface PublicChatLauncherNoAgentsNoticeProps {
  /** Ecosystems query still in flight */
  loading?: boolean
  /** Platform capability / degradation summary (from capability hints) */
  capabilitySummary: CapabilityHintsSummary | null
}

/**
 * Shown when the public chat launcher has no selectable system agents
 * (e.g. all primaries have can_chat false during degradation).
 */
export function PublicChatLauncherNoAgentsNotice({
  loading,
  capabilitySummary,
}: PublicChatLauncherNoAgentsNoticeProps) {
  if (loading) {
    return (
      <Box
        sx={{
          px: 2,
          py: 3,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          gap: 1.5,
        }}
        role="status"
        aria-live="polite"
        aria-busy="true"
      >
        <CircularProgress
          size={32}
          thickness={4}
          sx={{ color: 'var(--game-primary)' }}
        />
        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
          Loading agents…
        </Typography>
      </Box>
    )
  }

  const degraded = Boolean(
    capabilitySummary?.active || capabilitySummary?.degradation?.active,
  )
  const chatExplicitlyBlocked = Boolean(
    capabilitySummary?.degradation?.blocked_capabilities?.includes('interactive_chat'),
  )

  const primaryMessage = degraded
    ? capabilitySummary?.degradation?.message ||
      capabilitySummary?.display?.message ||
      'Platform capacity is reduced and chat may be limited or paused.'
    : 'No system agents are listed for chat. Chat may be disabled for these agents, or their ecosystems may not allow public chat.'

  const secondaryHint = !degraded
    ? 'Try again later, or open an agent from Discover and use Chat there.'
    : chatExplicitlyBlocked
      ? 'Interactive chat is currently gated by platform activity controls.'
      : null

  return (
    <Box sx={{ px: 2, py: 1.5 }} role="status" aria-live="polite">
      <Alert
        severity={degraded ? 'warning' : 'info'}
        variant="outlined"
        sx={{
          alignItems: 'flex-start',
          borderColor: degraded ? 'var(--game-warning)' : 'var(--game-border-medium)',
          backgroundColor: degraded ? 'rgba(255, 170, 0, 0.06)' : 'rgba(0, 212, 255, 0.04)',
          '& .MuiAlert-message': { width: '100%' },
        }}
      >
        <Typography variant="subtitle2" fontWeight={700} sx={{ color: 'var(--game-text-primary)' }}>
          {degraded ? 'Chat may be unavailable' : 'No agents available for chat'}
        </Typography>
        <Typography variant="body2" sx={{ mt: 0.75, color: 'var(--game-text-secondary)' }}>
          {primaryMessage}
        </Typography>
        {degraded && capabilitySummary?.degradation?.title ? (
          <Typography variant="caption" sx={{ mt: 1, display: 'block', color: 'var(--game-text-muted)' }}>
            {capabilitySummary.degradation.title}
          </Typography>
        ) : null}
        {secondaryHint ? (
          <Typography variant="body2" sx={{ mt: 1, color: 'var(--game-text-muted)' }}>
            {secondaryHint}
          </Typography>
        ) : null}
        <Box component="p" sx={{ m: 0, mt: 1.5 }}>
          <Link href="/status" underline="hover" sx={{ color: 'var(--game-primary)', fontSize: '0.8125rem' }}>
            Status
          </Link>
          <Typography component="span" sx={{ color: 'var(--game-text-muted)', mx: 0.75, fontSize: '0.75rem' }}>
            ·
          </Typography>
          <Link
            href="/status/diagnostics"
            underline="hover"
            sx={{ color: 'var(--game-primary)', fontSize: '0.8125rem' }}
          >
            Diagnostics
          </Link>
        </Box>
      </Alert>
    </Box>
  )
}

export default PublicChatLauncherNoAgentsNotice
