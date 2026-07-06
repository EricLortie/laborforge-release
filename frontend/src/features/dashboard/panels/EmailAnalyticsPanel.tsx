import React from 'react'
import CheckCircle from '@mui/icons-material/CheckCircle'
import ConfiguredIcon from '@mui/icons-material/CheckCircle'
import EmailIcon from '@mui/icons-material/Email'
import InfoIcon from '@mui/icons-material/Info'
import AgentIcon from '@mui/icons-material/Person'
import WarningIcon from '@mui/icons-material/Warning'
import { Box, Stack, Typography } from '@mui/material'
import LoadingSpinner from '../../../components/LoadingSpinner'
import { EmptyState } from '../components/InsightPrimitives'
import { useEmailStats } from '../hooks/useAnalyticsHooks'
import { formatNumber, formatPercentage } from '../utils/formatters'
import {
  GameAlert,
  GameChip,
  GameDataTable,
  GameMetricCard,
  GamePanel,
  GameProgressBar,
  GameStatsGrid,
} from '../../../components/game'
import type { GameTableColumn } from '../../../components/game'

/**
 * Email Analytics Panel
 *
 * Email providers, agents, conversations, configuration. Migrated to game
 * primitives — see docs/architecture/STATS_AND_REPORTING_AUDIT.md.
 */

interface EmailAnalyticsPanelProps {
  data?: any
  scope?: {
    scopeType?: 'platform' | 'ecosystem'
    ecosystemId?: number
    timeRange?: '1d' | '7d' | '30d' | '90d'
  }
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
  density?: 'summary' | 'expanded'
}

interface EmailProviderRow extends Record<string, unknown> {
  provider_name: string
  provider_type: string
  supports_inbound: boolean
  supports_outbound: boolean
  configuration_complete: boolean
  is_active: boolean
}

interface EmailAgentRow extends Record<string, unknown> {
  agent_name: string
  email?: string
  conversation_count: number
  message_count: number
}

const coverageGlow = (pct: number): string => {
  if (pct >= 75) return 'var(--game-success)'
  if (pct >= 50) return 'var(--game-warning)'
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

export const EmailAnalyticsPanel: React.FC<EmailAnalyticsPanelProps> = ({
  data: _dashboardData,
  scope,
  ecosystemId: propEcosystemId,
  timeRange: propTimeRange = '7d',
  density = 'expanded',
}) => {
  const ecosystemId = scope?.ecosystemId ?? propEcosystemId
  const timeRange = scope?.timeRange ?? propTimeRange

  const { data, isLoading, error } = useEmailStats({
    ecosystemId,
    timeRange,
    includeProviders: density === 'expanded',
    includeAgents: density === 'expanded',
    includeConfiguration: true,
  })

  if (isLoading) {
    return (
      <GamePanel title="Email Analytics" icon={<EmailIcon />} agentId="email-analytics-panel">
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <LoadingSpinner message="Loading email analytics..." />
        </Box>
      </GamePanel>
    )
  }

  if (error) {
    return (
      <GamePanel title="Email Analytics" icon={<EmailIcon />} agentId="email-analytics-panel">
        <GameAlert severity="error">
          Failed to load email analytics: {error.message}
        </GameAlert>
      </GamePanel>
    )
  }

  if (!data?.success || !data.data) {
    return (
      <GamePanel title="Email Analytics" icon={<EmailIcon />} agentId="email-analytics-panel">
        <EmptyState
          title="No Email Data"
          description="No email system analytics available for the selected time range."
        />
      </GamePanel>
    )
  }

  const {
    provider_overview,
    agent_mapping,
    conversation_stats,
    activity_logs,
    providers,
    email_agents,
    configuration,
  } = data.data

  const totalProviders = provider_overview?.total_providers ?? 0
  const activeProviders = provider_overview?.active_providers ?? 0
  const inboundCapable = provider_overview?.inbound_capable ?? 0
  const outboundCapable = provider_overview?.outbound_capable ?? 0
  const providersByType = provider_overview?.providers_by_type ?? {}
  const hasProvidersByType = Object.keys(providersByType).length > 0

  const agentsWithEmail = agent_mapping?.agents_with_email ?? 0
  const totalAgents = agent_mapping?.total_agents ?? 0
  const agentsWithoutEmail = agent_mapping?.agents_without_email ?? 0
  const emailCoveragePct = agent_mapping?.email_coverage_percentage ?? 0

  const emailConversations = conversation_stats?.email_conversations ?? 0
  const emailMessages = conversation_stats?.email_messages ?? 0
  const avgMessagesPerConv = conversation_stats?.average_messages_per_conversation ?? 0

  const estimatedSent = activity_logs?.estimated_sent_count ?? 0
  const estimatedReceived = activity_logs?.estimated_received_count ?? 0
  const hasActivityEstimates = estimatedSent > 0 || estimatedReceived > 0

  const configurationIncomplete =
    configuration && !configuration?.integration_ready && (configuration?.missing_requirements?.length ?? 0) > 0

  const providerRows = ((providers ?? []) as unknown) as EmailProviderRow[]
  const agentRows = (((email_agents ?? []).slice(0, 10)) as unknown) as EmailAgentRow[]

  const providerColumns: GameTableColumn<EmailProviderRow>[] = [
    {
      key: 'provider_name',
      label: 'Provider Name',
      render: (_v, row) => (
        <Typography sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}>
          {row.provider_name}
        </Typography>
      ),
    },
    {
      key: 'provider_type',
      label: 'Type',
      render: (_v, row) => (
        <Typography sx={{ textTransform: 'capitalize', color: 'var(--game-text-muted)' }}>
          {row.provider_type}
        </Typography>
      ),
    },
    {
      key: 'supports_inbound',
      label: 'Inbound',
      align: 'center',
      render: (_v, row) =>
        row.supports_inbound ? (
          <CheckCircle fontSize="small" sx={{ color: 'var(--game-success)' }} />
        ) : (
          <Typography sx={{ color: 'var(--game-text-muted)' }}>—</Typography>
        ),
    },
    {
      key: 'supports_outbound',
      label: 'Outbound',
      align: 'center',
      render: (_v, row) =>
        row.supports_outbound ? (
          <CheckCircle fontSize="small" sx={{ color: 'var(--game-success)' }} />
        ) : (
          <Typography sx={{ color: 'var(--game-text-muted)' }}>—</Typography>
        ),
    },
    {
      key: 'configuration_complete',
      label: 'Configured',
      align: 'center',
      render: (_v, row) =>
        row.configuration_complete ? (
          <ConfiguredIcon fontSize="small" sx={{ color: 'var(--game-success)' }} />
        ) : (
          <WarningIcon fontSize="small" sx={{ color: 'var(--game-warning)' }} />
        ),
    },
    {
      key: 'is_active',
      label: 'Status',
      render: (_v, row) => (
        <GameChip
          label={row.is_active ? 'Active' : 'Inactive'}
          size="sm"
          color={row.is_active ? 'success' : 'default'}
          variant="outlined"
        />
      ),
    },
  ]

  const agentColumns: GameTableColumn<EmailAgentRow>[] = [
    {
      key: 'agent_name',
      label: 'Agent Name',
      render: (_v, row) => (
        <Typography sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}>
          {row.agent_name}
        </Typography>
      ),
    },
    {
      key: 'email',
      label: 'Email Address',
      render: (_v, row) => (
        <Typography sx={{ color: 'var(--game-text-muted)' }}>{row.email || 'N/A'}</Typography>
      ),
    },
    {
      key: 'conversation_count',
      label: 'Conversations',
      align: 'right',
      render: (_v, row) => formatNumber(row.conversation_count),
    },
    {
      key: 'message_count',
      label: 'Messages',
      align: 'right',
      render: (_v, row) => formatNumber(row.message_count),
    },
  ]

  return (
    <GamePanel
      title="Email Analytics"
      subtitle={`Last ${timeRange} • ${formatNumber(totalProviders)} providers`}
      icon={<EmailIcon />}
      glowColor="var(--game-primary)"
      agentId="email-analytics-panel"
      agentSection="email-analytics"
    >
      <Stack spacing={3}>
        {/* Configuration Warning */}
        {configurationIncomplete && (
          <GameAlert severity="warning">
            <Typography sx={{ fontWeight: 600, mb: 0.5 }}>
              Email integration not fully configured
            </Typography>
            <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.85rem' }}>
              Missing: {configuration?.missing_requirements?.join(', ') ?? 'Unknown'}
            </Typography>
          </GameAlert>
        )}

        {/* KPI overview */}
        <GameStatsGrid density="comfortable" agentSection="email-kpis">
          <GameMetricCard
            value={totalProviders}
            label="Email Providers"
            icon={<EmailIcon />}
            glowColor="var(--game-primary)"
            tooltip={`${activeProviders} active`}
          />
          <GameMetricCard
            value={agentsWithEmail}
            label="Agents with Email"
            icon={<AgentIcon />}
            glowColor="var(--game-success)"
            tooltip={`${formatPercentage(emailCoveragePct)} coverage`}
          />
          <GameMetricCard
            value={emailConversations}
            label="Conversations"
            glowColor="var(--game-info)"
            tooltip={`${formatNumber(emailMessages)} messages`}
          />
          <GameMetricCard
            value={avgMessagesPerConv > 0 ? avgMessagesPerConv.toFixed(1) : '0'}
            label="Avg Messages/Conv"
            glowColor="var(--game-primary)"
          />
        </GameStatsGrid>

        {/* Coverage + Capabilities side-by-side */}
        <Box
          sx={{
            display: 'grid',
            gap: 2,
            gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
          }}
        >
          <Box>
            <Typography sx={sectionLabelSx}>Agent Email Coverage</Typography>
            <Stack spacing={1.5}>
              <GameProgressBar
                value={emailCoveragePct}
                label={`${agentsWithEmail} of ${totalAgents} agents — ${formatPercentage(
                  emailCoveragePct,
                )}`}
                labelPosition="top"
                glowColor={coverageGlow(emailCoveragePct)}
                size="md"
              />
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <InfoIcon fontSize="small" sx={{ color: 'var(--game-info)' }} />
                <Typography
                  sx={{ color: 'var(--game-text-muted)', fontSize: '0.8rem' }}
                >
                  {agentsWithoutEmail} agents don't have email addresses configured
                </Typography>
              </Box>
            </Stack>
          </Box>

          <Box>
            <Typography sx={sectionLabelSx}>Provider Capabilities</Typography>
            <Stack spacing={1}>
              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                }}
              >
                <Typography sx={{ color: 'var(--game-text-primary)', fontSize: '0.9rem' }}>
                  Inbound Capable
                </Typography>
                <GameChip
                  label={formatNumber(inboundCapable)}
                  size="sm"
                  color="success"
                  variant="outlined"
                />
              </Box>
              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                }}
              >
                <Typography sx={{ color: 'var(--game-text-primary)', fontSize: '0.9rem' }}>
                  Outbound Capable
                </Typography>
                <GameChip
                  label={formatNumber(outboundCapable)}
                  size="sm"
                  color="info"
                  variant="outlined"
                />
              </Box>
            </Stack>
          </Box>
        </Box>

        {/* Provider Types */}
        {hasProvidersByType && (
          <Box>
            <Typography sx={sectionLabelSx}>Email Provider Types</Typography>
            <GameStatsGrid density="compact" agentSection="email-provider-types">
              {Object.entries(providersByType).map(([type, count]) => (
                <GameMetricCard
                  key={type}
                  value={count as number}
                  label={type}
                  size="sm"
                  glowColor="var(--game-primary)"
                />
              ))}
            </GameStatsGrid>
          </Box>
        )}

        {/* Activity Estimates */}
        {hasActivityEstimates && (
          <Box>
            <Typography sx={sectionLabelSx}>
              Email Activity (Estimated from Logs)
            </Typography>
            <Box
              sx={{
                display: 'grid',
                gap: 2,
                gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
              }}
            >
              <GameStatsGrid density="comfortable" agentSection="email-activity">
                <GameMetricCard
                  value={estimatedSent}
                  label="Sent"
                  size="sm"
                  glowColor="var(--game-success)"
                />
                <GameMetricCard
                  value={estimatedReceived}
                  label="Received"
                  size="sm"
                  glowColor="var(--game-info)"
                />
              </GameStatsGrid>
              <GameAlert severity="info" variant="standard">
                Counts are estimated from log entries. For precise tracking,
                consider adding a dedicated email analytics table.
              </GameAlert>
            </Box>
          </Box>
        )}

        {/* Providers Table */}
        {density === 'expanded' && providerRows.length > 0 && (
          <Box>
            <Typography sx={sectionLabelSx}>Email Providers</Typography>
            <GameDataTable<EmailProviderRow>
              columns={providerColumns}
              data={providerRows}
              getRowKey={(row, index) => `${row.provider_name}-${row.provider_type}-${index}`}
              size="sm"
              hoverable
              agentId="email-providers-table"
            />
          </Box>
        )}

        {/* Email Agents Table */}
        {density === 'expanded' && agentRows.length > 0 && (
          <Box>
            <Typography sx={sectionLabelSx}>Email-Enabled Agents</Typography>
            <GameDataTable<EmailAgentRow>
              columns={agentColumns}
              data={agentRows}
              getRowKey={(row, index) => `${row.agent_name}-${row.email ?? 'no-email'}-${index}`}
              size="sm"
              hoverable
              agentId="email-agents-table"
            />
          </Box>
        )}
      </Stack>
    </GamePanel>
  )
}

export default EmailAnalyticsPanel
