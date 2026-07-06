import React from 'react'
import BlockedIcon from '@mui/icons-material/Block'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import ReachableIcon from '@mui/icons-material/CloudDone'
import FailedIcon from '@mui/icons-material/Error'
import FederationIcon from '@mui/icons-material/Hub'
import FollowersIcon from '@mui/icons-material/People'
import FollowingIcon from '@mui/icons-material/PersonAdd'
import ActorIcon from '@mui/icons-material/Public'
import LatencyIcon from '@mui/icons-material/Speed'
import TrustIcon from '@mui/icons-material/Star'
import VerifiedIcon from '@mui/icons-material/Verified'
import { Box, Stack, Typography } from '@mui/material'
import { EmptyState } from '../components/InsightPrimitives'
import type {
  EcosystemDashboardData,
  FederationMetrics,
  PlatformDashboardData,
} from '../hooks/useDashboardData'
import { formatNumber } from '../utils/formatters'
import {
  GameAlert,
  GameChip,
  GameMetricCard,
  GamePanel,
  GameProgressBar,
  GameStatsGrid,
} from '../../../components/game'

/**
 * Federation Metrics Panel
 *
 * Peer network, invocations, ActivityPub actors. Migrated to game
 * primitives — see docs/architecture/STATS_AND_REPORTING_AUDIT.md.
 */

interface FederationMetricsPanelProps {
  data?: PlatformDashboardData | EcosystemDashboardData | null
  scope?: {
    scopeType?: 'platform' | 'ecosystem'
    ecosystemId?: number
    timeRange?: string
  }
  isLoading?: boolean
}

function isFederationMetrics(obj: unknown): obj is FederationMetrics {
  return (
    typeof obj === 'object' &&
    obj !== null &&
    !('error' in obj && Object.keys(obj).length === 1)
  )
}

const healthGlow = (pct: number): string => {
  if (pct >= 90) return 'var(--game-success)'
  if (pct >= 70) return 'var(--game-warning)'
  return 'var(--game-danger)'
}

const reputationGlow = (pct: number): string => {
  if (pct >= 80) return 'var(--game-success)'
  if (pct >= 50) return 'var(--game-warning)'
  return 'var(--game-danger)'
}

const successRateGlow = (rate: number): string => {
  if (rate >= 0.95) return 'var(--game-success)'
  if (rate >= 0.8) return 'var(--game-warning)'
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

export const FederationMetricsPanel: React.FC<FederationMetricsPanelProps> = ({
  data,
  isLoading,
}) => {
  const federationData = data?.extended?.federation

  if (isLoading) {
    return (
      <GamePanel
        title="Federation Network"
        icon={<FederationIcon />}
        agentId="federation-metrics-panel"
      >
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <Typography sx={{ color: 'var(--game-text-muted)' }}>
            Loading federation metrics...
          </Typography>
        </Box>
      </GamePanel>
    )
  }

  if (federationData && 'error' in federationData && typeof federationData.error === 'string') {
    return (
      <GamePanel
        title="Federation Network"
        icon={<FederationIcon />}
        agentId="federation-metrics-panel"
      >
        <GameAlert severity="warning">
          Federation metrics unavailable: {federationData.error}
        </GameAlert>
      </GamePanel>
    )
  }

  if (!federationData || !isFederationMetrics(federationData)) {
    return (
      <GamePanel
        title="Federation Network"
        icon={<FederationIcon />}
        agentId="federation-metrics-panel"
      >
        <EmptyState
          title="No Federation Data"
          description="Federation network metrics are not available yet."
        />
      </GamePanel>
    )
  }

  const {
    peers_total,
    peers_reachable,
    peers_blocked,
    peers_trusted,
    peers_verified,
    seed_servers,
    invocations_total,
    invocations_successful,
    invocations_failed,
    invocations_recent,
    invocations_success_rate,
    avg_response_time_ms,
    avg_reputation_score,
    activitypub_actors_total,
    activitypub_actors_local,
    activitypub_actors_remote,
    activitypub_followers,
    activitypub_following,
    time_range,
  } = federationData

  const peerHealthRate = peers_total > 0 ? (peers_reachable / peers_total) * 100 : 0
  const reputationPercent = avg_reputation_score * 100
  const localActorsPct =
    activitypub_actors_total > 0
      ? (activitypub_actors_local / activitypub_actors_total) * 100
      : 0

  return (
    <GamePanel
      title="Federation Network"
      subtitle={`Last ${time_range} • ${peers_total} peers connected`}
      icon={<FederationIcon />}
      glowColor="var(--game-primary)"
      agentId="federation-metrics-panel"
      agentSection="federation-metrics"
    >
      <Stack spacing={3}>
        {/* Peer Network */}
        <Box>
          <Typography sx={sectionLabelSx}>Peer Network</Typography>
          <GameStatsGrid density="comfortable" agentSection="federation-peers">
            <GameMetricCard
              value={peers_total}
              label="Total Peers"
              icon={<FederationIcon />}
              glowColor="var(--game-primary)"
              tooltip={`${seed_servers} seed servers`}
            />
            <GameMetricCard
              value={peers_reachable}
              label="Reachable"
              icon={<ReachableIcon />}
              glowColor="var(--game-success)"
              tooltip={`${peerHealthRate.toFixed(1)}% online`}
            />
            <GameMetricCard
              value={peers_verified}
              label="Verified"
              icon={<VerifiedIcon />}
              glowColor="var(--game-info)"
              tooltip={`${peers_trusted} trusted`}
            />
            <GameMetricCard
              value={peers_blocked}
              label="Blocked"
              icon={<BlockedIcon />}
              glowColor="var(--game-danger)"
            />
          </GameStatsGrid>
        </Box>

        {/* Health + Reputation */}
        <Box
          sx={{
            display: 'grid',
            gap: 2,
            gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
          }}
        >
          <Box>
            <Typography sx={sectionLabelSx}>Network Health</Typography>
            <GameProgressBar
              value={peerHealthRate}
              label={`${peers_reachable} of ${peers_total} reachable — ${peerHealthRate.toFixed(
                1,
              )}%`}
              labelPosition="top"
              glowColor={healthGlow(peerHealthRate)}
              size="md"
            />
          </Box>

          <Box>
            <Typography sx={sectionLabelSx}>Average Reputation Score</Typography>
            <Box>
              <Box
                sx={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  mb: 0.5,
                }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <TrustIcon
                    fontSize="small"
                    sx={{ color: 'var(--game-warning)' }}
                  />
                  <Typography
                    sx={{ color: 'var(--game-text-primary)', fontSize: '0.9rem' }}
                  >
                    Peer reputation
                  </Typography>
                </Box>
                <Typography sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}>
                  {avg_reputation_score.toFixed(2)} / 1.0
                </Typography>
              </Box>
              <GameProgressBar
                value={reputationPercent}
                glowColor={reputationGlow(reputationPercent)}
                size="md"
              />
            </Box>
          </Box>
        </Box>

        {/* Cross-Instance Invocations */}
        <Box>
          <Typography sx={sectionLabelSx}>Cross-Instance Invocations</Typography>
          <GameStatsGrid density="comfortable" agentSection="federation-invocations">
            <GameMetricCard
              value={invocations_total}
              label="Total Invocations"
              icon={<FederationIcon />}
              glowColor="var(--game-primary)"
              tooltip={`${invocations_recent} recent`}
            />
            <GameMetricCard
              value={invocations_successful}
              label="Successful"
              icon={<SuccessIcon />}
              glowColor="var(--game-success)"
              tooltip={`${(invocations_success_rate * 100).toFixed(1)}% success`}
            />
            <GameMetricCard
              value={invocations_failed}
              label="Failed"
              icon={<FailedIcon />}
              glowColor="var(--game-danger)"
            />
            <GameMetricCard
              value={Math.round(avg_response_time_ms)}
              suffix="ms"
              label="Avg Latency"
              icon={<LatencyIcon />}
              glowColor="var(--game-info)"
              tooltip="Average response time from federated peers"
            />
          </GameStatsGrid>
        </Box>

        {/* Invocation Success Rate */}
        <Box>
          <Typography sx={sectionLabelSx}>Invocation Success Rate</Typography>
          <GameProgressBar
            value={invocations_success_rate * 100}
            label={`${invocations_successful} of ${invocations_total} successful — ${(
              invocations_success_rate * 100
            ).toFixed(1)}%`}
            labelPosition="top"
            glowColor={successRateGlow(invocations_success_rate)}
            size="md"
          />
        </Box>

        {/* ActivityPub Network */}
        <Box>
          <Typography sx={sectionLabelSx}>ActivityPub Network</Typography>
          <GameStatsGrid density="comfortable" agentSection="federation-activitypub">
            <GameMetricCard
              value={activitypub_actors_total}
              label="Total Actors"
              icon={<ActorIcon />}
              glowColor="var(--game-primary)"
            />
            <GameMetricCard
              value={activitypub_followers}
              label="Followers"
              icon={<FollowersIcon />}
              glowColor="var(--game-success)"
            />
            <GameMetricCard
              value={activitypub_following}
              label="Following"
              icon={<FollowingIcon />}
              glowColor="var(--game-info)"
            />
            <GameMetricCard
              value={`${localActorsPct.toFixed(0)}%`}
              label="Local Actors"
              glowColor="var(--game-text-muted)"
            />
          </GameStatsGrid>
          <Box sx={{ display: 'flex', gap: 1, mt: 1.5, flexWrap: 'wrap' }}>
            <GameChip
              label={`${activitypub_actors_local} local`}
              size="sm"
              variant="outlined"
            />
            <GameChip
              label={`${activitypub_actors_remote} remote`}
              size="sm"
              variant="outlined"
            />
          </Box>
        </Box>
      </Stack>
    </GamePanel>
  )
}

export default FederationMetricsPanel
