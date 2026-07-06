import React, { useState } from 'react'
import AdminIcon from '@mui/icons-material/AdminPanelSettings'
import AssessmentIcon from '@mui/icons-material/Assessment'
import ChatIcon from '@mui/icons-material/Chat'
import PsychologyIcon from '@mui/icons-material/Psychology'
import RefreshIcon from '@mui/icons-material/Refresh'
import ScheduleIcon from '@mui/icons-material/Schedule'
import AgentIcon from '@mui/icons-material/SmartToy'
import SummarizeIcon from '@mui/icons-material/Summarize'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import ViewIcon from '@mui/icons-material/Visibility'
import { Box, IconButton, Paper, Stack, Tab, Tabs, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api, getEcosystemQuotas } from '../api'
import type { AgentQuotaResponse } from '../api'
import { useEcosystem } from '../components/EcosystemProvider'
import { formatRelativeTime } from '../utils/dateUtils'
import {
  GameAlert,
  GameButton,
  GameChip,
  GameDataTable,
  GameMetricCard,
  GamePanel,
  GameProgressBar,
  GameStatsGrid,
  GameTooltip,
} from '../components/game'

/**
 * Agential Workflows Dashboard
 *
 * Monitors and displays the autonomous workflow system:
 * - Conversation analysis tasks
 * - Escalations to Admin Agent
 * - Coaching sessions with Robopsychologist
 * - System agent quota usage (REAL data — see /api/resource-management/quotas)
 * - Recent agential activity
 *
 * Migrated from the original page in two ways:
 * 1. The hardcoded `quotaData` mock + 3-agent name list is gone — the page
 *    now reads real quota state from `/api/resource-management/quotas` for
 *    every system agent the API returns.
 * 2. MUI Card / MetricCard / LinearProgress swapped for game primitives so
 *    it matches the rest of the migrated dashboards.
 */

interface TabPanelProps {
  children?: React.ReactNode
  index: number
  value: number
}

function TabPanel(props: TabPanelProps) {
  const { children, value, index, ...other } = props
  return (
    <div
      role="tabpanel"
      hidden={value !== index}
      id={`agential-tabpanel-${index}`}
      aria-labelledby={`agential-tab-${index}`}
      {...other}
    >
      {value === index && <Box sx={{ pt: 3 }}>{children}</Box>}
    </div>
  )
}

interface SystemAgent {
  id: number
  name: string
  enabled: boolean
  persona?: string
  model?: string
}

const utilizationGlow = (pct: number): string => {
  if (pct >= 90) return 'var(--game-danger)'
  if (pct >= 70) return 'var(--game-warning)'
  return 'var(--game-success)'
}

const taskStatusColor = (
  status: string,
): 'success' | 'danger' | 'info' | 'warning' | 'default' => {
  switch (status) {
    case 'completed':
      return 'success'
    case 'failed':
      return 'danger'
    case 'running':
      return 'info'
    case 'pending':
      return 'warning'
    default:
      return 'default'
  }
}

const sectionLabelSx = {
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.85rem',
  color: 'var(--game-text-muted)',
  textTransform: 'uppercase' as const,
  letterSpacing: '0.05em',
  mb: 1,
}

export default function AgentialWorkflowsDashboard() {
  const [tabValue, setTabValue] = useState(0)
  const navigate = useNavigate()
  const { slug: ecosystemSlug } = useEcosystem()

  const { data: systemAgents, isLoading: agentsLoading, refetch: refetchAgents } = useQuery<SystemAgent[]>({
    queryKey: ['system-agents'],
    queryFn: async () => {
      const response = await api.get('/api/agents', {
        params: { is_platform_agent: true },
      })
      return response.data
    },
  })

  const { data: agentialTasks, isLoading: tasksLoading, refetch: refetchTasks } = useQuery<any[]>({
    queryKey: ['agential-tasks'],
    queryFn: async () => {
      const response = await api.get('/api/tasks', {
        params: { task_type: 'conversation_analysis,escalation,coaching' },
      })
      return response.data
    },
  })

  const { data: agentConversations, isLoading: conversationsLoading, refetch: refetchConversations } = useQuery<any[]>({
    queryKey: ['agent-conversations'],
    queryFn: async () => {
      const response = await api.get('/api/conversations', {
        params: { conversation_type: 'agent-agent' },
      })
      return response.data
    },
  })

  // REAL quota data — replaces the hardcoded `quotaData` mock.
  // Auto-refreshes every 30s so the dashboard tracks regeneration.
  const { data: quotas, isLoading: quotasLoading, refetch: refetchQuotas } = useQuery<AgentQuotaResponse[]>({
    queryKey: ['ecosystem-quotas'],
    queryFn: async () => {
      const response = await getEcosystemQuotas()
      return response.data
    },
    refetchInterval: 30_000,
    staleTime: 15_000,
  })

  const quotasByAgentId = React.useMemo(() => {
    const map = new Map<number, AgentQuotaResponse>()
    for (const q of quotas ?? []) {
      map.set(q.agent_id, q)
    }
    return map
  }, [quotas])

  const handleTabChange = (_event: React.SyntheticEvent, newValue: number) => {
    setTabValue(newValue)
  }

  const handleRefreshAll = () => {
    refetchAgents()
    refetchTasks()
    refetchConversations()
    refetchQuotas()
  }

  const handleViewConversation = (conversationId: number) => {
    navigate(`/ecosystem/${ecosystemSlug}/conversation/${conversationId}`)
  }

  const handleViewTask = () => {
    navigate(`/ecosystem/${ecosystemSlug}/tasks`)
  }

  const analysisTasks = (agentialTasks ?? []).filter((t: any) => t.task_type === 'conversation_analysis')
  const escalationTasks = (agentialTasks ?? []).filter((t: any) => t.task_type === 'escalation')
  const coachingTasks = (agentialTasks ?? []).filter((t: any) => t.task_type === 'coaching')

  const pendingAnalysis = analysisTasks.filter((t: any) => t.status === 'pending').length
  const completedAnalysis = analysisTasks.filter((t: any) => t.status === 'completed').length
  const failedAnalysis = analysisTasks.filter((t: any) => t.status === 'failed').length
  const criticalEscalations = escalationTasks.filter((t: any) => (t.priority ?? 0) >= 8).length
  const pendingEscalations = escalationTasks.filter((t: any) => t.status === 'pending').length

  // Quota health summary — count agents that are exhausted or close to it.
  const exhaustedAgents = (quotas ?? []).filter((q) => q.quota_exhausted).length
  const nearLimitAgents = (quotas ?? []).filter((q) => {
    if (!q.action_points_enabled || q.max_action_points <= 0) return false
    const usedPct = ((q.max_action_points - q.current_action_points) / q.max_action_points) * 100
    return usedPct >= 70 && !q.quota_exhausted
  }).length

  const isLoading = agentsLoading || tasksLoading || conversationsLoading || quotasLoading

  if (isLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <GamePanel title="System Monitor" icon={<AgentIcon />} loading agentId="agential-workflows-dashboard">
          <Box />
        </GamePanel>
      </Box>
    )
  }

  return (
    <Box sx={{ p: 3 }}>
      {/* Header */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
        <Box>
          <Typography
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontSize: '1.75rem',
              fontWeight: 700,
              color: 'var(--game-text-primary)',
              letterSpacing: '0.02em',
            }}
          >
            Agent Workflows
          </Typography>
          <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.9rem' }}>
            Autonomous agent activity, quotas, and inter-agent processes
          </Typography>
        </Box>
        <GameButton variant="ghost" startIcon={<RefreshIcon />} onClick={handleRefreshAll}>
          Refresh
        </GameButton>
      </Box>

      {/* Metrics Overview */}
      <GameStatsGrid density="comfortable" agentSection="agential-overview">
        <GameMetricCard
          value={analysisTasks.length}
          label="Analysis Tasks"
          icon={<SummarizeIcon />}
          glowColor="var(--game-primary)"
          tooltip={`${completedAnalysis} completed • ${pendingAnalysis} pending${failedAnalysis > 0 ? ` • ${failedAnalysis} failed` : ''}`}
        />
        <GameMetricCard
          value={escalationTasks.length}
          label="Escalations"
          icon={<AdminIcon />}
          glowColor={criticalEscalations > 0 ? 'var(--game-danger)' : 'var(--game-warning)'}
          tooltip={`${criticalEscalations} critical • ${pendingEscalations} pending`}
        />
        <GameMetricCard
          value={coachingTasks.length}
          label="Coaching Sessions"
          icon={<PsychologyIcon />}
          glowColor="var(--game-info)"
          tooltip={`${agentConversations?.length ?? 0} agent-to-agent conversations`}
        />
        <GameMetricCard
          value={exhaustedAgents > 0 ? `${exhaustedAgents}!` : failedAnalysis === 0 ? 'OK' : `${failedAnalysis}!`}
          label="System Health"
          icon={<TrendingUpIcon />}
          glowColor={
            exhaustedAgents > 0
              ? 'var(--game-danger)'
              : failedAnalysis > 0 || nearLimitAgents > 0
                ? 'var(--game-warning)'
                : 'var(--game-success)'
          }
          tooltip={
            exhaustedAgents > 0
              ? `${exhaustedAgents} agent(s) exhausted quota`
              : nearLimitAgents > 0
                ? `${nearLimitAgents} agent(s) near quota limit`
                : 'All systems operational'
          }
        />
      </GameStatsGrid>

      {/* Tabs */}
      <Paper sx={{ mt: 3, bgcolor: 'var(--game-surface-medium)', border: '1px solid var(--game-border-subtle)' }}>
        <Tabs value={tabValue} onChange={handleTabChange} aria-label="agential workflows tabs">
          <Tab label="Platform Agents" icon={<AssessmentIcon />} iconPosition="start" />
          <Tab label="Active Tasks" icon={<ScheduleIcon />} iconPosition="start" />
          <Tab label="Agent Conversations" icon={<ChatIcon />} iconPosition="start" />
        </Tabs>

        {/* Tab 1: Platform Agents — real quota data, no hardcoded names */}
        <TabPanel value={tabValue} index={0}>
          <Box sx={{ px: 3 }}>
            {(!systemAgents || systemAgents.length === 0) ? (
              <GameAlert severity="info">
                No system agents found. System agents are flagged with `is_platform_agent=true`.
              </GameAlert>
            ) : (
              <Box
                sx={{
                  display: 'grid',
                  gap: 2,
                  gridTemplateColumns: {
                    xs: '1fr',
                    md: 'repeat(2, 1fr)',
                    lg: 'repeat(3, 1fr)',
                  },
                }}
              >
                {systemAgents.map((agent) => {
                  const quota = quotasByAgentId.get(agent.id)
                  const apEnabled = quota?.action_points_enabled ?? false
                  const max = quota?.max_action_points ?? 0
                  const current = quota?.current_action_points ?? 0
                  const used = Math.max(0, max - current)
                  const usedPct = max > 0 ? (used / max) * 100 : 0
                  const taskCount = (agentialTasks ?? []).filter((t: any) => t.target_agent_id === agent.id).length

                  return (
                    <GamePanel
                      key={agent.id}
                      title={agent.name}
                      subtitle={agent.persona || 'Platform Agent'}
                      icon={<AgentIcon />}
                      glowColor={
                        quota?.quota_exhausted
                          ? 'var(--game-danger)'
                          : !agent.enabled
                            ? 'var(--game-text-muted)'
                            : 'var(--game-primary)'
                      }
                      actions={
                        <GameChip
                          label={agent.enabled ? 'Active' : 'Inactive'}
                          size="sm"
                          color={agent.enabled ? 'success' : 'default'}
                          variant="filled"
                        />
                      }
                      agentId={`system-agent-${agent.id}`}
                    >
                      <Stack spacing={2}>
                        {/* Action Points — real quota */}
                        {apEnabled ? (
                          <Box>
                            <Box
                              sx={{
                                display: 'flex',
                                justifyContent: 'space-between',
                                alignItems: 'baseline',
                                mb: 0.5,
                              }}
                            >
                              <Typography
                                sx={{ color: 'var(--game-text-muted)', fontSize: '0.8rem' }}
                              >
                                Action Points (used / max)
                              </Typography>
                              <Typography
                                sx={{
                                  fontFamily: 'var(--game-font-heading)',
                                  color: 'var(--game-text-primary)',
                                  fontSize: '0.95rem',
                                  fontWeight: 600,
                                }}
                              >
                                {used.toLocaleString()} / {max.toLocaleString()}
                              </Typography>
                            </Box>
                            <GameProgressBar
                              value={Math.min(usedPct, 100)}
                              glowColor={utilizationGlow(usedPct)}
                              size="md"
                            />
                            <Typography
                              sx={{
                                color: 'var(--game-text-muted)',
                                fontSize: '0.75rem',
                                mt: 0.5,
                                display: 'block',
                              }}
                            >
                              {current.toLocaleString()} remaining · regenerates {quota?.regeneration_rate ?? 0}/hour
                            </Typography>
                          </Box>
                        ) : (
                          <GameAlert severity="info" variant="standard">
                            Action-point quotas are not enabled for this agent.
                          </GameAlert>
                        )}

                        {/* Rate limits — surfaced from real data */}
                        {quota?.rate_limit_enabled && (
                          <Box>
                            <Typography sx={sectionLabelSx}>Rate Limit Usage</Typography>
                            <Stack spacing={0.5}>
                              <Box sx={{ display: 'flex', justifyContent: 'space-between' }}>
                                <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.75rem' }}>
                                  Last minute
                                </Typography>
                                <Typography sx={{ color: 'var(--game-text-primary)', fontSize: '0.75rem' }}>
                                  {quota.actions_last_minute} / {quota.actions_per_minute}
                                </Typography>
                              </Box>
                              <Box sx={{ display: 'flex', justifyContent: 'space-between' }}>
                                <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.75rem' }}>
                                  Last hour
                                </Typography>
                                <Typography sx={{ color: 'var(--game-text-primary)', fontSize: '0.75rem' }}>
                                  {quota.actions_last_hour} / {quota.actions_per_hour}
                                </Typography>
                              </Box>
                              <Box sx={{ display: 'flex', justifyContent: 'space-between' }}>
                                <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.75rem' }}>
                                  Today
                                </Typography>
                                <Typography sx={{ color: 'var(--game-text-primary)', fontSize: '0.75rem' }}>
                                  {quota.actions_today} / {quota.actions_per_day}
                                </Typography>
                              </Box>
                            </Stack>
                          </Box>
                        )}

                        {/* In-flight / exhaustion warnings */}
                        {quota?.quota_exhausted && (
                          <GameAlert severity="error" variant="standard">
                            Quota exhausted{quota.quota_exhausted_reason ? `: ${quota.quota_exhausted_reason}` : ''}
                          </GameAlert>
                        )}
                        {quota?.suspended && (
                          <GameAlert severity="warning" variant="standard">
                            Suspended{quota.suspension_reason ? `: ${quota.suspension_reason}` : ''}
                          </GameAlert>
                        )}

                        {/* Quick stats row */}
                        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                          <GameChip label={agent.model || 'No model'} size="sm" variant="outlined" />
                          <GameChip
                            label={`${taskCount} task${taskCount === 1 ? '' : 's'}`}
                            size="sm"
                            variant="outlined"
                          />
                          {quota && quota.actions_in_progress > 0 && (
                            <GameChip
                              label={`${quota.actions_in_progress} in flight`}
                              size="sm"
                              color="info"
                              variant="outlined"
                            />
                          )}
                        </Box>
                      </Stack>
                    </GamePanel>
                  )
                })}
              </Box>
            )}

            {/* Recent Activity table */}
            <Box sx={{ mt: 3 }}>
              <Typography sx={sectionLabelSx}>Recent Platform Agent Activity</Typography>
              <GameDataTable
                size="sm"
                data={(agentialTasks ?? []).slice(0, 10)}
                getRowKey={(task: any, index: number) => task.task_id ?? `task-${index}`}
                emptyMessage="No recent system agent activity."
                columns={[
                  {
                    key: 'agent',
                    label: 'Agent',
                    render: (_v, task: any) =>
                      systemAgents?.find((a) => a.id === task.target_agent_id)?.name || 'Unknown',
                  },
                  {
                    key: 'task_type',
                    label: 'Task Type',
                    render: (_v, task: any) => (
                      <GameChip label={task.task_type} size="sm" variant="outlined" />
                    ),
                  },
                  {
                    key: 'status',
                    label: 'Status',
                    render: (_v, task: any) => (
                      <GameChip label={task.status} size="sm" color={taskStatusColor(task.status)} />
                    ),
                  },
                  {
                    key: 'created_at',
                    label: 'Created',
                    render: (_v, task: any) => formatRelativeTime(task.created_at),
                  },
                  {
                    key: 'actions',
                    label: 'Actions',
                    render: () => (
                      <GameTooltip title="View task details">
                        <IconButton size="small" onClick={handleViewTask}>
                          <ViewIcon fontSize="small" />
                        </IconButton>
                      </GameTooltip>
                    ),
                  },
                ]}
              />
            </Box>
          </Box>
        </TabPanel>

        {/* Tab 2: Active Tasks */}
        <TabPanel value={tabValue} index={1}>
          <Box sx={{ px: 3 }}>
            <GameAlert severity="info" sx={{ mb: 2 }}>
              All active agential tasks — conversation analysis, escalations, and coaching sessions.
            </GameAlert>
            <GameDataTable
              data={agentialTasks ?? []}
              getRowKey={(task: any, index: number) => task.task_id ?? `task-${index}`}
              emptyMessage="No active agential tasks."
              columns={[
                {
                  key: 'task_id',
                  label: 'Task ID',
                  render: (_v, task: any) =>
                    task.task_id ? `${String(task.task_id).substring(0, 8)}…` : '—',
                },
                {
                  key: 'task_type',
                  label: 'Type',
                  render: (_v, task: any) => <GameChip label={task.task_type} size="sm" />,
                },
                {
                  key: 'target_agent_id',
                  label: 'Agent',
                  render: (_v, task: any) =>
                    systemAgents?.find((a) => a.id === task.target_agent_id)?.name || 'Unknown',
                },
                {
                  key: 'priority',
                  label: 'Priority',
                  render: (_v, task: any) => (
                    <GameChip
                      label={String(task.priority ?? 5)}
                      size="sm"
                      color={
                        (task.priority ?? 0) >= 8
                          ? 'danger'
                          : (task.priority ?? 0) >= 6
                            ? 'warning'
                            : 'default'
                      }
                    />
                  ),
                },
                {
                  key: 'status',
                  label: 'Status',
                  render: (_v, task: any) => (
                    <GameChip label={task.status} size="sm" color={taskStatusColor(task.status)} />
                  ),
                },
                {
                  key: 'created_at',
                  label: 'Created',
                  render: (_v, task: any) => formatRelativeTime(task.created_at),
                },
                {
                  key: 'actions',
                  label: 'Actions',
                  render: (_v, task: any) => (
                    <>
                      {task.source_conversation_id && (
                        <GameTooltip title="View source conversation">
                          <IconButton
                            size="small"
                            onClick={() => handleViewConversation(task.source_conversation_id)}
                          >
                            <ChatIcon fontSize="small" />
                          </IconButton>
                        </GameTooltip>
                      )}
                      <GameTooltip title="View task details">
                        <IconButton size="small" onClick={handleViewTask}>
                          <ViewIcon fontSize="small" />
                        </IconButton>
                      </GameTooltip>
                    </>
                  ),
                },
              ]}
            />
          </Box>
        </TabPanel>

        {/* Tab 3: Agent Conversations */}
        <TabPanel value={tabValue} index={2}>
          <Box sx={{ px: 3 }}>
            <GameAlert severity="info" sx={{ mb: 2 }}>
              Agent-to-agent conversations — coaching sessions and collaborative problem solving.
            </GameAlert>
            <GameDataTable
              data={agentConversations ?? []}
              getRowKey={(conversation: any, index: number) =>
                conversation.id != null ? `conv-${conversation.id}` : `conv-${index}`
              }
              emptyMessage="No agent-to-agent conversations yet. Coaching sessions will appear here when triggered by performance issues."
              columns={[
                {
                  key: 'id',
                  label: 'Conversation ID',
                  render: (_v, conversation: any) => `#${conversation.id}`,
                },
                {
                  key: 'participants',
                  label: 'Participants',
                  render: (_v, conversation: any) => (
                    <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                      {conversation.participants?.map((p: any) => (
                        <GameChip
                          key={p.id}
                          label={p.name || `Agent ${p.id}`}
                          size="sm"
                          icon={<PsychologyIcon />}
                        />
                      ))}
                    </Box>
                  ),
                },
                {
                  key: 'message_count',
                  label: 'Messages',
                  render: (_v, conversation: any) => conversation.message_count,
                },
                {
                  key: 'status',
                  label: 'Status',
                  render: (_v, conversation: any) => (
                    <GameChip
                      label={conversation.status}
                      size="sm"
                      color={conversation.status === 'active' ? 'success' : 'default'}
                    />
                  ),
                },
                {
                  key: 'updated_at',
                  label: 'Last Updated',
                  render: (_v, conversation: any) => formatRelativeTime(conversation.updated_at),
                },
                {
                  key: 'actions',
                  label: 'Actions',
                  render: (_v, conversation: any) => (
                    <GameButton
                      size="sm"
                      variant="ghost"
                      startIcon={<ViewIcon />}
                      onClick={() => handleViewConversation(conversation.id)}
                    >
                      View
                    </GameButton>
                  ),
                },
              ]}
            />
          </Box>
        </TabPanel>
      </Paper>
    </Box>
  )
}
