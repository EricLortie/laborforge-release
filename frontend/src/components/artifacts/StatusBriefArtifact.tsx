import React from 'react'
import CheckIcon from '@mui/icons-material/CheckCircleOutline'
import ErrorIcon from '@mui/icons-material/ErrorOutline'
import OpenIcon from '@mui/icons-material/OpenInNew'
import WarningIcon from '@mui/icons-material/WarningAmber'
import { Box, Button, Stack, Typography } from '@mui/material'
import type { CuratorArtifact } from '../../types/mcp'
import type { StatusBriefArtifact } from '../../types/artifacts'
import { GameBadge, GameCard, type GameBadgeSeverity } from '../game'

type RenderableStatusBriefArtifact = StatusBriefArtifact | CuratorArtifact

interface StatusBriefArtifactContentProps {
  artifact: RenderableStatusBriefArtifact
  variant?: 'panel' | 'card' | 'compact' | 'inline'
}

interface StatusBriefArtifactPanelProps {
  artifact: RenderableStatusBriefArtifact
  sx?: object
}

function getStatusConfig(status: string): {
  label: string
  severity: GameBadgeSeverity
  icon: React.ReactNode
} {
  switch (status) {
    case 'ok':
      return { label: 'Healthy', severity: 'success', icon: <CheckIcon /> }
    case 'fail':
      return { label: 'Attention required', severity: 'error', icon: <ErrorIcon /> }
    case 'warn':
    default:
      return { label: 'Watch state', severity: 'warning', icon: <WarningIcon /> }
  }
}

function metricToneToSeverity(tone: string | undefined): GameBadgeSeverity {
  if (tone === 'success') return 'success'
  if (tone === 'warning') return 'warning'
  if (tone === 'error') return 'error'
  return 'primary'
}

function openArtifactUrl(url: string, event?: React.MouseEvent) {
  event?.stopPropagation()
  if (url.startsWith('http://') || url.startsWith('https://')) {
    window.open(url, '_blank', 'noopener,noreferrer')
    return
  }
  window.location.href = url
}

export const StatusBriefArtifactContent: React.FC<StatusBriefArtifactContentProps> = ({
  artifact,
  variant = 'card',
}) => {
  const data = (artifact.data || {}) as StatusBriefArtifact['data']
  const summary =
    (typeof data.summary === 'string' && data.summary) ||
    ('content' in artifact ? artifact.content : artifact.description) ||
    ''
  const metrics = Array.isArray(data.key_metrics) ? data.key_metrics.slice(0, variant === 'compact' ? 2 : 4) : []
  const highlights = Array.isArray(data.highlights) ? data.highlights.slice(0, variant === 'compact' ? 2 : 4) : []
  const notices = Array.isArray(data.notices) ? data.notices.slice(0, variant === 'compact' ? 1 : 2) : []
  const actions = Array.isArray(data.actions) ? data.actions.slice(0, variant === 'compact' ? 1 : 3) : []
  const status = getStatusConfig(data.status || 'warn')

  if (variant === 'inline') {
    return (
      <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
        <GameBadge
          size="sm"
          variant="outlined"
          severity={status.severity}
          icon={status.icon}
          textCasing="none"
        >
          {data.scope_label || status.label}
        </GameBadge>
        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
          {summary}
        </Typography>
      </Stack>
    )
  }

  return (
    <Stack spacing={variant === 'panel' ? 1.5 : 1}>
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        alignItems={{ xs: 'flex-start', sm: 'center' }}
        justifyContent="space-between"
      >
        <Box>
          <Typography
            component="h2"
            variant={variant === 'compact' ? 'subtitle2' : 'h6'}
            sx={{
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-text-primary)',
              fontWeight: 700,
            }}
          >
            {artifact.title}
          </Typography>
          <Typography
            variant="body2"
            sx={{ mt: 0.5, color: 'var(--game-text-secondary)' }}
          >
            {summary}
          </Typography>
        </Box>
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
          <GameBadge size="sm" variant="outlined" severity={status.severity} icon={status.icon} textCasing="none">
            {status.label}
          </GameBadge>
          <GameBadge size="sm" variant="outlined" severity="neutral" textCasing="none">
            {data.scope_label || 'Operational scope'}
          </GameBadge>
          {data.awareness_label ? (
            <GameBadge size="sm" variant="soft" severity="primary" textCasing="none">
              {data.awareness_label}
            </GameBadge>
          ) : null}
        </Stack>
      </Stack>

      {metrics.length ? (
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
          {metrics.map((metric) => (
            <GameBadge
              key={`${artifact.artifact_id}-${metric.label}`}
              size="xs"
              variant="outlined"
              severity={metricToneToSeverity(metric.tone)}
              textCasing="none"
            >
              {`${metric.label}: ${metric.value}`}
            </GameBadge>
          ))}
        </Stack>
      ) : null}

      {highlights.length ? (
        <Stack spacing={0.5}>
          {highlights.map((highlight) => (
            <Typography
              key={`${artifact.artifact_id}-${highlight}`}
              variant="body2"
              sx={{ color: 'var(--game-text-secondary)' }}
            >
              {`- ${highlight}`}
            </Typography>
          ))}
        </Stack>
      ) : null}

      {notices.length ? (
        <Stack spacing={0.75}>
          {notices.map((notice) => (
            <Box
              key={`${artifact.artifact_id}-${notice.id ?? notice.title}`}
              sx={{
                borderLeft: '3px solid',
                borderColor:
                  notice.severity === 'critical' || notice.severity === 'error'
                    ? 'var(--game-error)'
                    : notice.severity === 'warning'
                      ? 'var(--game-warning)'
                      : 'var(--game-primary)',
                pl: 1.25,
              }}
            >
              <Typography variant="body2" sx={{ color: 'var(--game-text-primary)', fontWeight: 600 }}>
                {notice.title}
              </Typography>
              {notice.message ? (
                <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                  {notice.message}
                </Typography>
              ) : null}
            </Box>
          ))}
        </Stack>
      ) : null}

      {actions.length ? (
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
          {actions.map((action) => (
            <Button
              key={`${artifact.artifact_id}-${action.label}`}
              size="small"
              variant={action.variant === 'primary' ? 'contained' : action.variant === 'text' ? 'text' : 'outlined'}
              endIcon={<OpenIcon fontSize="small" />}
              onClick={(event) => openArtifactUrl(action.url, event)}
              sx={
                action.variant === 'primary'
                  ? {}
                  : {
                      borderColor: 'var(--game-primary)',
                      color: 'var(--game-primary)',
                    }
              }
            >
              {action.label}
            </Button>
          ))}
        </Stack>
      ) : null}
    </Stack>
  )
}

export const StatusBriefArtifactPanel: React.FC<StatusBriefArtifactPanelProps> = ({ artifact, sx }) => {
  return (
    <GameCard
      variant="default"
      size="lg"
      sx={{ p: { xs: 2, sm: 2.5 }, ...sx }}
      data-agent-section="status-brief-artifact"
    >
      <StatusBriefArtifactContent artifact={artifact} variant="panel" />
    </GameCard>
  )
}

export default StatusBriefArtifactPanel
