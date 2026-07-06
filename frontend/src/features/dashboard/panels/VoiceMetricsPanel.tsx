import React from 'react'
import OutboundIcon from '@mui/icons-material/CallMade'
import InboundIcon from '@mui/icons-material/CallReceived'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import FailedIcon from '@mui/icons-material/Error'
import VoiceIcon from '@mui/icons-material/GraphicEq'
import PhoneIcon from '@mui/icons-material/Phone'
import DurationIcon from '@mui/icons-material/Timer'
import { Box, Stack, Typography } from '@mui/material'
import { EmptyState } from '../components/InsightPrimitives'
import type {
  EcosystemDashboardData,
  PlatformDashboardData,
  VoiceMetrics,
} from '../hooks/useDashboardData'
import { formatDuration, formatNumber } from '../utils/formatters'
import {
  GameAlert,
  GameChip,
  GameMetricCard,
  GamePanel,
  GameProgressBar,
  GameStatsGrid,
} from '../../../components/game'

/**
 * Voice Metrics Panel
 *
 * Displays voice session and phone messaging metrics from the dashboard
 * snapshot. Uses pre-computed data from extended metrics collectors.
 *
 * Migrated to game primitives — see docs/architecture/STATS_AND_REPORTING_AUDIT.md.
 */

interface VoiceMetricsPanelProps {
  data?: PlatformDashboardData | EcosystemDashboardData | null
  scope?: {
    scopeType?: 'platform' | 'ecosystem'
    ecosystemId?: number
    timeRange?: string
  }
  isLoading?: boolean
}

function isVoiceMetrics(obj: unknown): obj is VoiceMetrics {
  return (
    typeof obj === 'object' &&
    obj !== null &&
    !('error' in obj && Object.keys(obj).length === 1)
  )
}

const completionGlow = (rate: number): string => {
  if (rate >= 90) return 'var(--game-success)'
  if (rate >= 70) return 'var(--game-warning)'
  return 'var(--game-danger)'
}

const deliveryGlow = (rate: number): string => {
  if (rate >= 95) return 'var(--game-success)'
  if (rate >= 80) return 'var(--game-warning)'
  return 'var(--game-danger)'
}

const sectionLabelSx = {
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.85rem',
  color: 'var(--game-text-muted)',
  textTransform: 'uppercase' as const,
  letterSpacing: '0.05em',
  mb: 1,
}

export const VoiceMetricsPanel: React.FC<VoiceMetricsPanelProps> = ({
  data,
  isLoading,
}) => {
  const extended = data?.extended
  const voiceData = extended?.voice

  if (isLoading) {
    return (
      <GamePanel
        title="Voice & Phone"
        icon={<VoiceIcon />}
        agentId="voice-metrics-panel"
      >
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <Typography sx={{ color: 'var(--game-text-muted)' }}>
            Loading voice metrics...
          </Typography>
        </Box>
      </GamePanel>
    )
  }

  if (voiceData && 'error' in voiceData && typeof voiceData.error === 'string') {
    return (
      <GamePanel
        title="Voice & Phone"
        icon={<VoiceIcon />}
        agentId="voice-metrics-panel"
      >
        <GameAlert severity="warning">
          Voice metrics unavailable: {voiceData.error}
        </GameAlert>
      </GamePanel>
    )
  }

  if (!voiceData || !isVoiceMetrics(voiceData)) {
    return (
      <GamePanel
        title="Voice & Phone"
        icon={<VoiceIcon />}
        agentId="voice-metrics-panel"
      >
        <EmptyState
          title="No Voice Data"
          description="Voice and phone metrics are not available yet."
        />
      </GamePanel>
    )
  }

  const {
    voice_sessions_total,
    voice_sessions_active,
    voice_sessions_ended,
    voice_sessions_failed,
    voice_sessions_recent,
    avg_session_duration_sec,
    phone_messages_total,
    phone_messages_inbound,
    phone_messages_outbound,
    phone_messages_recent,
    phone_messages_delivered,
    phone_messages_failed,
    time_range,
  } = voiceData

  const voiceSuccessRate =
    voice_sessions_total > 0
      ? (voice_sessions_ended / voice_sessions_total) * 100
      : 0

  const phoneDeliveryRate =
    phone_messages_total > 0
      ? (phone_messages_delivered / phone_messages_total) * 100
      : 0

  return (
    <GamePanel
      title="Voice & Phone"
      subtitle={`Last ${time_range} • ${voice_sessions_recent} recent sessions`}
      icon={<VoiceIcon />}
      glowColor="var(--game-primary)"
      agentId="voice-metrics-panel"
      agentSection="voice-metrics"
    >
      <Stack spacing={3}>
        {/* Voice Sessions */}
        <Box>
          <Typography sx={sectionLabelSx}>Voice Sessions</Typography>
          <GameStatsGrid density="comfortable" agentSection="voice-sessions">
            <GameMetricCard
              value={voice_sessions_total}
              label="Total Sessions"
              icon={<PhoneIcon />}
              glowColor="var(--game-primary)"
            />
            <GameMetricCard
              value={voice_sessions_ended}
              label="Completed"
              icon={<SuccessIcon />}
              glowColor="var(--game-success)"
              tooltip={`${voiceSuccessRate.toFixed(1)}% success rate`}
            />
            <GameMetricCard
              value={voice_sessions_failed}
              label="Failed"
              icon={<FailedIcon />}
              glowColor="var(--game-danger)"
            />
            <GameMetricCard
              value={formatDuration(avg_session_duration_sec)}
              label="Avg Duration"
              icon={<DurationIcon />}
              glowColor="var(--game-info)"
            />
          </GameStatsGrid>

          {voice_sessions_active > 0 && (
            <Box sx={{ mt: 1.5 }}>
              <GameChip
                label={`${voice_sessions_active} active`}
                size="sm"
                color="success"
                variant="outlined"
              />
            </Box>
          )}
        </Box>

        {/* Voice Completion Rate */}
        <Box>
          <Typography sx={sectionLabelSx}>Session Completion Rate</Typography>
          <GameProgressBar
            value={voiceSuccessRate}
            label={`${voice_sessions_ended} of ${voice_sessions_total} completed — ${voiceSuccessRate.toFixed(
              1,
            )}%`}
            labelPosition="top"
            glowColor={completionGlow(voiceSuccessRate)}
            size="md"
          />
        </Box>

        {/* Phone Messages */}
        <Box>
          <Typography sx={sectionLabelSx}>Phone Messages (SMS/MMS)</Typography>
          <GameStatsGrid density="comfortable" agentSection="phone-messages">
            <GameMetricCard
              value={phone_messages_total}
              label="Total Messages"
              icon={<PhoneIcon />}
              glowColor="var(--game-primary)"
              tooltip={`${phone_messages_recent} recent`}
            />
            <GameMetricCard
              value={phone_messages_inbound}
              label="Inbound"
              icon={<InboundIcon />}
              glowColor="var(--game-success)"
            />
            <GameMetricCard
              value={phone_messages_outbound}
              label="Outbound"
              icon={<OutboundIcon />}
              glowColor="var(--game-info)"
            />
            <GameMetricCard
              value={phone_messages_delivered}
              label="Delivered"
              icon={<SuccessIcon />}
              glowColor="var(--game-success)"
              tooltip={
                phone_messages_failed > 0
                  ? `${phone_messages_failed} failed`
                  : undefined
              }
            />
          </GameStatsGrid>
        </Box>

        {/* Phone Delivery Rate */}
        <Box>
          <Typography sx={sectionLabelSx}>Message Delivery Rate</Typography>
          <GameProgressBar
            value={phoneDeliveryRate}
            label={`${phone_messages_delivered} of ${phone_messages_total} delivered — ${phoneDeliveryRate.toFixed(
              1,
            )}%`}
            labelPosition="top"
            glowColor={deliveryGlow(phoneDeliveryRate)}
            size="md"
          />
        </Box>
      </Stack>
    </GamePanel>
  )
}

export default VoiceMetricsPanel
