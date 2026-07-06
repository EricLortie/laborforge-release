import React, { Suspense, useEffect, useRef, useState } from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import BuildIcon from '@mui/icons-material/Build'
import CancelIcon from '@mui/icons-material/Cancel'
import ChatIcon from '@mui/icons-material/Chat'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import EditIcon from '@mui/icons-material/Edit'
import ForumIcon from '@mui/icons-material/Forum'
import HistoryIcon from '@mui/icons-material/History'
import MemoryIcon from '@mui/icons-material/Memory'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import PauseIcon from '@mui/icons-material/Pause'
import PersonIcon from '@mui/icons-material/Person'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import PsychologyIcon from '@mui/icons-material/Psychology'
import SettingsIcon from '@mui/icons-material/Settings'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import SpeedIcon from '@mui/icons-material/Speed'
import StarIcon from '@mui/icons-material/Star'
import EventNoteIcon from '@mui/icons-material/EventNote'
import TimelineIcon from '@mui/icons-material/Timeline'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  Divider,
  Grid,
  IconButton,
  LinearProgress,
  Paper,
  Tab,
  Tabs,
  Typography
} from '@mui/material'
import { alpha } from '@mui/material/styles'
import { useMutation, useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import InstinctInvokePanel from '../components/InstinctInvokePanel'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import {
  api,
  archiveAgentNow,
  cancelAgentArchiving,
  extendAgentLifespan,
  flagAgentForArchiving,
  forkAgent,
  getActivityControlEffective,
  getAgentBySlug,
  getAgentMemoryCount,
  getAgentQuota,
  getAgentRecentMemories,
  getConversationsByAgent,
  refillAgentQuota,
  resumeAgent,
  suspendAgent,
  type ActivityControlEffectiveResponse,
  type AgentMemory,
  type AgentQuotaResponse
} from '../api'
import { addReaction, getAgentFeed, getAgentSocialStats, removeReaction } from '../api/social'
import { AuthenticatedSectionCard } from '../components/authenticated'
import CardChipList from '../components/card/CardChipList'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import { AgentJobsAndSchedulesPanel, type AgentJobDetail } from '../components/jobs/AgentJobsAndSchedulesPanel'
import { AgentViewPageSkeleton } from '../components/skeletons'
import { AgentSocialSummary, SocialFeed } from '../components/social'
import ToolConfiguration from '../components/ToolConfiguration'
import type { AgentRead } from '../types'
import { ReactionType, SocialPost, SocialStats } from '../types/social'
import { formatRelativeTime } from '../utils/dateUtils'
import { navigateWithIntent } from '../utils/navigationLoading'
import { buildResourceUrl } from '../utils/resourceUrls'
import { formatVoiceLabel } from '../utils/voiceDisplay'
import { GameChip, GameTooltip } from '../components/game'

type SchedulerTaskRow = {
  task_id: string
  task_type: string
  name: string
  status: string
  next_run?: string | null
  last_run?: string | null
  ecosystem_id?: number | null
  target_agent_id?: number | null
  error?: string | null
}

/**
 * AgentViewPage - Wrapper component with Suspense boundary
 *
 * Uses React Query v5's useSuspenseQuery pattern for cleaner loading states.
 * The skeleton is shown while the agent data loads.
 */
export default function AgentViewPage() {
  const { agentSlug } = useParams<{ agentSlug: string }>()

  if (agentSlug === 'new') {
    return <Navigate to="../../agents/new" replace />
  }

  if (!agentSlug) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">No agent slug provided</Alert>
      </Box>
    )
  }

  return (
    <Suspense fallback={<AgentViewPageSkeleton />}>
      <AgentViewContent agentSlug={agentSlug} />
    </Suspense>
  )
}

/**
 * AgentViewContent - Main content component using useSuspenseQuery
 *
 * Suspense handles loading state, so we always have agent data when rendering.
 */
function AgentViewContent({ agentSlug }: { agentSlug: string }) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { slug, primary_agent_id } = useEcosystem()

  // Primary agent query - uses useSuspenseQuery (Suspense handles loading)
  // `getAgentBySlug` is declared as the api `AgentRead` (an incomplete subset),
  // but the endpoint actually returns the full agent (settings/listed/etc.). Type
  // the query as the comprehensive `AgentRead` (= Agent) and annotate the queryFn
  // so the generic binds — otherwise it leaks as `TQueryFnData` and every
  // `agent.*` access errors.
  const { data: agent } = useSuspenseQuery<AgentRead>({
    queryKey: ['agent', agentSlug],
    queryFn: async (): Promise<AgentRead> => {
      const r = await getAgentBySlug(agentSlug)
      return r.data as AgentRead
    },
    staleTime: 0, // Always consider data stale
    gcTime: 0, // Don't cache at all
  })

  const { data: agentJobs } = useQuery({
    queryKey: ['agent-jobs-detail', agent?.id],
    queryFn: async () => {
      if (!agent?.id) return [] as AgentJobDetail[]
      // Jobs API is mounted at /api (router paths include /agents/{agent_id}/jobs)
      // so the correct endpoint is /api/agents/{agent_id}/jobs (NOT /api/jobs/agents/...).
      const resp = await api.get(`/api/agents/${agent.id}/jobs`)
      const rows = Array.isArray(resp.data) ? resp.data : []

      // Flatten into job detail objects; do not render prompts even if present.
      const out: AgentJobDetail[] = []
      for (const a of rows) {
        const install = a?.job_install
        const tmpl = install?.template
        if (!tmpl?.slug) continue
        out.push({
          job_install_id: Number(install?.id),
          job_slug: String(tmpl.slug),
          display_name: String(tmpl.display_name || tmpl.slug),
          description: tmpl.description ? String(tmpl.description) : undefined,
          category: tmpl.category ? String(tmpl.category) : undefined,
          version: install?.release?.version ? String(install.release.version) : undefined,
          scheduled_tasks: Array.isArray(tmpl.scheduled_tasks)
            ? tmpl.scheduled_tasks.map((s: any) => ({
                key: String(s.key || ''),
                display_name: s.display_name ? String(s.display_name) : undefined,
                description: s.description ? String(s.description) : undefined,
                enabled: s.enabled !== false,
                cadence: s.cadence,
                next_run_at: s.next_run_at || null,
              })).filter((s: any) => Boolean(s.key))
            : [],
        })
      }
      return out
    },
    enabled: Boolean(agent?.id),
    staleTime: 30_000,
  })

  const { data: ecosystemTasks = [] } = useQuery<SchedulerTaskRow[]>({
    queryKey: ['scheduler-tasks-ecosystem', agent?.ecosystem_id],
    queryFn: async () => {
      if (!agent?.ecosystem_id) return []
      const resp = await api.get(`/api/scheduler/tasks/ecosystem/${agent.ecosystem_id}`)
      return Array.isArray(resp.data) ? (resp.data as SchedulerTaskRow[]) : []
    },
    enabled: Boolean(agent?.ecosystem_id),
    staleTime: 15_000,
  })

  const agentOpsTasks = React.useMemo(() => {
    const agentId = agent?.id
    if (!agentId) return { checkin: null as SchedulerTaskRow | null, autonomy: null as SchedulerTaskRow | null }
    const mine = ecosystemTasks.filter((t) => Number(t?.target_agent_id) === Number(agentId))
    const checkin = mine.find((t) => t.task_type === 'agent_check_in') || null
    const autonomy = mine.find((t) => t.task_type === 'agent_autonomy_moment') || null
    return { checkin, autonomy }
  }, [agent?.id, ecosystemTasks])

  const triggerAgentOpsM = useMutation({
    mutationFn: async (taskType: 'agent_check_in' | 'agent_autonomy_moment') => {
      const a = requireAgent()
      const resp = await api.post(`/api/scheduler/agent-ops/agents/${a.id}/trigger`, { task_type: taskType })
      return resp.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['scheduler-tasks-ecosystem', agent?.ecosystem_id] })
      queryClient.invalidateQueries({ queryKey: ['agent-jobs-detail', agent?.id] })
    },
  })

  // Keep a stable reference to the latest agent so mutation handlers remain safe
  // even when hooks are declared before the "loading/error" early returns.
  const agentRef = useRef<AgentRead | null>(null)
  useEffect(() => {
    agentRef.current = agent ?? null
  }, [agent])

  const requireAgent = () => {
    const a = agentRef.current
    if (!a) throw new Error('Agent not loaded')
    return a
  }

  // Mutations must be declared before any early returns to keep hook ordering stable.
  const lifecycleFlagM = useMutation({
    mutationFn: async (days: number) => {
      const a = requireAgent()
      return (await flagAgentForArchiving(a.id, { days_until_expiration: days })).data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['agent', agentSlug] }),
  })
  const lifecycleExtendM = useMutation({
    mutationFn: async (days: number) => {
      const a = requireAgent()
      return (await extendAgentLifespan(a.id, { additional_days: days })).data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['agent', agentSlug] }),
  })
  const lifecycleCancelM = useMutation({
    mutationFn: async () => {
      const a = requireAgent()
      return (await cancelAgentArchiving(a.id)).data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['agent', agentSlug] }),
  })
  const lifecycleArchiveNowM = useMutation({
    mutationFn: async () => {
      const a = requireAgent()
      return (await archiveAgentNow(a.id)).data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['agent', agentSlug] }),
  })
  const forkSuccessorM = useMutation({
    mutationFn: async () => {
      const a = requireAgent()
      return (await forkAgent(a.id, { name: `${a.name} (Successor)` })).data
    },
    onSuccess: (newAgent) => {
      queryClient.invalidateQueries({ queryKey: ['agents'] })
      navigate(buildResourceUrl('agent', newAgent.slug || newAgent.id, slug, { useSlug: !!newAgent.slug }))
    },
  })

  const {
    data: conversations = [],
    isLoading: loadingConversations
  } = useQuery({
    queryKey: ['agent-conversations', agentSlug],
    queryFn: () => getConversationsByAgent(agent?.id!, { limit: 5 }),
    enabled: !!agent?.id,
  })

  const {
    data: memoryCount,
    isLoading: loadingMemoryCount
  } = useQuery({
    queryKey: ['agent-memory-count', agent?.id],
    queryFn: () => getAgentMemoryCount(agent!.id).then(r => r.data),
    enabled: !!agent?.id,
  })

  const {
    data: recentMemories = [],
    isLoading: loadingRecentMemories
  } = useQuery<AgentMemory[]>({
    queryKey: ['agent-recent-memories', agent?.id],
    queryFn: () => getAgentRecentMemories(agent!.id, 5).then(r => r.data),
    enabled: !!agent?.id,
  })

  // Fetch agent quota (for autonomous action tracking)
  const {
    data: agentQuota,
    isLoading: loadingQuota
  } = useQuery<AgentQuotaResponse>({
    queryKey: ['agent-quota', agent?.id],
    queryFn: () => getAgentQuota(agent!.id).then(r => r.data),
    enabled: !!agent?.id,
    staleTime: 30000, // Cache for 30 seconds
    refetchInterval: 60000, // Refresh every minute
  })

  const {
    data: activityControl,
    isLoading: loadingActivityControl,
  } = useQuery<ActivityControlEffectiveResponse>({
    queryKey: ['activity-control-effective', agent?.id],
    queryFn: () => getActivityControlEffective({ agent_id: agent!.id }).then(r => r.data),
    enabled: !!agent?.id,
    staleTime: 10000,
  })

  const interactiveDecision = (activityControl as any)?.decisions?.interactive_chat
  const chatBlocked = Boolean(!agent?.enabled) || Boolean(interactiveDecision && interactiveDecision.allowed === false)
  const chatBlockedReason = !agent?.enabled
    ? 'Agent is disabled.'
    : (interactiveDecision && interactiveDecision.allowed === false)
    ? `Chat paused (${interactiveDecision.scope}): ${interactiveDecision.reason}`
    : null

  // Using imported formatRelativeTime utility
  // Note: Loading state is handled by Suspense boundary
  // Errors propagate to nearest ErrorBoundary

  const isPrimary = agent.id === primary_agent_id
  const isPublicAgent = Boolean(agent.listed) || (String(agent.access_level || '').trim() === 'public')
  const lifecycleStatus = (agent as any).lifecycle_status || 'active'
  const daysUntilExpiration = (agent as any).days_until_expiration as number | null | undefined
  const isArchived = lifecycleStatus === 'archived'
  const isArchiving = lifecycleStatus === 'archiving'
  const jobNames = ((agent as any).job_stack || [])
    .slice()
    .sort((a: any, b: any) => (a.stack_order || 0) - (b.stack_order || 0))
    .map((j: any) => j.job_display_name || j.job_slug)
    .filter(Boolean)

  return (
    <Box sx={{ p: 3 }}>
      <DiscoveryPageHeader
        title={agent.display_name || agent.name}
        description={agent.persona || 'Agent configuration, activity, memory, and social participation.'}
        breadcrumbs={[
          { label: 'Agents', href: `${buildResourceUrl('ecosystem', slug, slug)}/agents` },
          { label: agent.display_name || agent.name },
        ]}
        actions={
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
            <Button
              variant="outlined"
              startIcon={<ArrowBackIcon />}
              onClick={() => navigateWithIntent(navigate, buildResourceUrl('ecosystem', slug, slug) + '/agents')}
              size="small"
            >
              Back to Agents
            </Button>
            <Button
              variant="outlined"
              startIcon={<EditIcon />}
              onClick={() => navigate(buildResourceUrl('agent', agent.slug || agent.id, slug, { useSlug: !!agent.slug }) + '/edit')}
              size="small"
            >
              Edit
            </Button>
            {isPublicAgent && (
              <Button
                variant="outlined"
                startIcon={<OpenInNewIcon />}
                onClick={() => navigate(`/discover/agent/${agent.slug || agent.id}`)}
                size="small"
              >
                Public view
              </Button>
            )}

            {isArchiving && (
              <GameChip
                icon={<WarningIcon />}
                label={typeof daysUntilExpiration === 'number' ? `Archiving (${daysUntilExpiration}d)` : 'Archiving'}
                color="info"
                variant="outlined"
              />
            )}
            {isArchived && (
              <GameChip
                icon={<PauseIcon />}
                label="Archived"
                color="warning"
                variant="outlined"
              />
            )}

            {!agent.is_platform_agent && lifecycleStatus === 'active' && (
              <Button
                variant="outlined"
                color="warning"
                size="small"
                onClick={() => {
                  const v = prompt('Days until expiration (archiving mode):', '7')
                  const days = Number(v)
                  if (!Number.isFinite(days) || days <= 0) return
                  lifecycleFlagM.mutate(days)
                }}
              >
                Flag archiving
              </Button>
            )}
            {!agent.is_platform_agent && isArchiving && (
              <>
                <Button
                  variant="outlined"
                  size="small"
                  onClick={() => {
                    const v = prompt('Extend by days:', '7')
                    const days = Number(v)
                    if (!Number.isFinite(days) || days <= 0) return
                    lifecycleExtendM.mutate(days)
                  }}
                >
                  Extend
                </Button>
                <Button
                  variant="outlined"
                  size="small"
                  onClick={() => lifecycleCancelM.mutate()}
                >
                  Cancel archiving
                </Button>
              </>
            )}
            {!agent.is_platform_agent && !isArchived && (
              <Button
                variant="outlined"
                color="warning"
                size="small"
                onClick={() => {
                  if (confirm('Archive this agent now?')) lifecycleArchiveNowM.mutate()
                }}
              >
                Archive now
              </Button>
            )}
            {!agent.is_platform_agent && isArchived && (
              <Button
                variant="outlined"
                size="small"
                onClick={() => forkSuccessorM.mutate()}
              >
                Fork successor
              </Button>
            )}
          </Box>
        }
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}>
          {isPrimary ? (
            <GameChip icon={<StarIcon />} label="Primary Agent" color="warning" size="small" />
          ) : null}
          <GameChip
            icon={agent.is_platform_agent ? <BuildIcon /> : <PersonIcon />}
            label={agent.is_platform_agent ? 'Platform Agent' : 'Custom Agent'}
            size="small"
            variant="outlined"
          />
          <GameChip
            icon={agent.enabled ? <CheckCircleIcon /> : <CancelIcon />}
            label={agent.enabled ? 'Enabled' : 'Disabled'}
            color={agent.enabled ? 'success' : 'error'}
            size="small"
            variant={agent.enabled ? 'filled' : 'outlined'}
          />
        </Box>
      </DiscoveryPageHeader>

      <Grid container spacing={3}>
        {/* Agent Autonomy & Check-Ins */}
        <Grid item xs={12}>
          <AuthenticatedSectionCard
            title="Agent Autonomy & Self-Reflection"
            description="Trigger the agent’s existing scheduled tasks immediately using the same scheduler tasks that run on cadence."
          >
            <Divider sx={{ my: 2 }} />

            <Grid container spacing={2}>
              <Grid item xs={12} md={6}>
                <Card variant="outlined">
                  <CardContent>
                    <Typography variant="subtitle1" fontWeight={700}>
                      Self-reflection (Check-in)
                    </Typography>
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                      {agentOpsTasks.checkin?.name || 'No check-in task found for this agent.'}
                    </Typography>
                    <Box sx={{ mt: 1, display: 'flex', gap: 1, flexWrap: 'wrap', alignItems: 'center' }}>
                      {agentOpsTasks.checkin?.status && (
                        <GameChip size="small" label={agentOpsTasks.checkin.status} />
                      )}
                      {agentOpsTasks.checkin?.next_run && (
                        <GameChip size="small" variant="outlined" label={`Next: ${new Date(agentOpsTasks.checkin.next_run).toLocaleString()}`} />
                      )}
                      {agentOpsTasks.checkin?.last_run && (
                        <GameChip size="small" variant="outlined" label={`Last: ${new Date(agentOpsTasks.checkin.last_run).toLocaleString()}`} />
                      )}
                    </Box>
                    <Box sx={{ mt: 2 }}>
                      <Button
                        variant="contained"
                        startIcon={<PlayArrowIcon />}
                        disabled={!agentOpsTasks.checkin || triggerAgentOpsM.isPending}
                        onClick={() => triggerAgentOpsM.mutate('agent_check_in')}
                      >
                        Run now
                      </Button>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>

              <Grid item xs={12} md={6}>
                <Card variant="outlined">
                  <CardContent>
                    <Typography variant="subtitle1" fontWeight={700}>
                      Moment of autonomy
                    </Typography>
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                      {agentOpsTasks.autonomy?.name || 'No autonomy task found for this agent.'}
                    </Typography>
                    <Box sx={{ mt: 1, display: 'flex', gap: 1, flexWrap: 'wrap', alignItems: 'center' }}>
                      {agentOpsTasks.autonomy?.status && (
                        <GameChip size="small" label={agentOpsTasks.autonomy.status} />
                      )}
                      {agentOpsTasks.autonomy?.next_run && (
                        <GameChip size="small" variant="outlined" label={`Next: ${new Date(agentOpsTasks.autonomy.next_run).toLocaleString()}`} />
                      )}
                      {agentOpsTasks.autonomy?.last_run && (
                        <GameChip size="small" variant="outlined" label={`Last: ${new Date(agentOpsTasks.autonomy.last_run).toLocaleString()}`} />
                      )}
                    </Box>
                    <Box sx={{ mt: 2 }}>
                      <Button
                        variant="contained"
                        startIcon={<PlayArrowIcon />}
                        disabled={!agentOpsTasks.autonomy || triggerAgentOpsM.isPending}
                        onClick={() => triggerAgentOpsM.mutate('agent_autonomy_moment')}
                      >
                        Run now
                      </Button>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
            </Grid>

            {triggerAgentOpsM.isError && (
              <Alert severity="error" sx={{ mt: 2 }}>
                {(triggerAgentOpsM.error as any)?.response?.data?.detail || (triggerAgentOpsM.error as any)?.message || 'Failed to trigger agent task'}
              </Alert>
            )}
            {triggerAgentOpsM.isSuccess && (
              <Alert severity="success" sx={{ mt: 2 }}>
                Task queued (Celery): {String((triggerAgentOpsM.data as any)?.celery_task_id || '')}
              </Alert>
            )}
          </AuthenticatedSectionCard>
        </Grid>

        {/* Jobs & Scheduled Work */}
        <Grid item xs={12}>
          <AgentJobsAndSchedulesPanel jobs={agentJobs as any} />
        </Grid>

        {/* Primary Action - Chat with Agent */}
        <Grid item xs={12}>
          <AuthenticatedSectionCard
            title={`Ready to chat with ${agent.display_name || agent.name}?`}
            description={agent.persona ? `Persona: ${agent.persona}` : 'System agent ready for interaction'}
            sx={{
              bgcolor: 'var(--game-primary-glow)',
              border: '1px solid var(--game-primary)',
            }}
            actions={
              <Button
                variant="contained"
                size="large"
                startIcon={<ChatIcon />}
                onClick={() => navigateWithIntent(navigate, buildResourceUrl('ecosystem', slug, slug) + `/chat?agent=${agent.id}`)}
                disabled={isArchived || chatBlocked}
                sx={{ px: 4, py: 1.5 }}
              >
                Chat with Agent
              </Button>
            }
          >
            {chatBlocked && (
              <Alert severity="warning" sx={{ mt: 2 }}>
                {chatBlockedReason || 'Chat is currently paused.'}
              </Alert>
            )}
          </AuthenticatedSectionCard>
        </Grid>

        {/* Agent Overview - 2 Column Layout */}
        <Grid item xs={12} md={8}>
          <Grid container spacing={3}>
            {/* Core Configuration */}
            <Grid item xs={12}>
              <AuthenticatedSectionCard
                title="Core Configuration"
                description="Model, memory, confidence, status, and effective runtime controls."
              >
                <Grid container spacing={2}>
                  <Grid item xs={12} md={6}>
                    <Typography variant="subtitle2" color="textSecondary">
                      Model
                    </Typography>
                    <Typography variant="body1" sx={{ mt: 1 }}>
                      {agent.model} ({agent.provider})
                    </Typography>
                  </Grid>

                  <Grid item xs={12} md={6}>
                    <Typography variant="subtitle2" color="textSecondary">
                      Memory Scope
                    </Typography>
                    <Typography variant="body1" sx={{ mt: 1 }}>
                      {agent.memory_scope}
                    </Typography>
                  </Grid>

                  <Grid item xs={12} md={6}>
                    <Typography variant="subtitle2" color="textSecondary">
                      Confidence
                    </Typography>
                    <Typography variant="body1" sx={{ mt: 1 }}>
                      {agent.confidence}
                    </Typography>
                  </Grid>

                  <Grid item xs={12} md={6}>
                    <Typography variant="subtitle2" color="textSecondary">
                      Status
                    </Typography>
                    <Box sx={{ mt: 1, display: 'flex', alignItems: 'center', gap: 1 }}>
                      <GameChip
                        icon={agent.enabled ? <CheckCircleIcon /> : <CancelIcon />}
                        label={agent.enabled ? 'Enabled' : 'Disabled'}
                        color={agent.enabled ? 'success' : 'error'}
                        size="small"
                      />
                    </Box>
                  </Grid>

                  <Grid item xs={12}>
                    <Divider sx={{ my: 1 }} />
                    <Typography variant="subtitle2" color="textSecondary" sx={{ mb: 1 }}>
                      Activity Control
                    </Typography>
                    {loadingActivityControl ? (
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        <LinearProgress sx={{ flex: 1, maxWidth: 240 }} />
                        <Typography variant="caption" color="textSecondary">
                          Loading...
                        </Typography>
                      </Box>
                    ) : activityControl?.decisions ? (
                      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
                        {Object.entries(activityControl.decisions).map(([k, v]) => (
                          <GameChip
                            key={k}
                            size="small"
                            variant="outlined"
                            label={v.allowed ? `${k}: allowed` : `${k}: blocked (${v.scope})`}
                            color={v.allowed ? 'success' : 'warning'}
                          />
                        ))}
                      </Box>
                    ) : (
                      <Typography variant="body2" color="textSecondary">
                        Effective activity state unavailable.
                      </Typography>
                    )}
                  </Grid>

                  {/* Jobs (Job Stack) */}
                  <Grid item xs={12}>
                    <Divider sx={{ my: 1 }} />
                    <CardChipList label="Jobs" items={jobNames} showCount maxVisible={4} />
                  </Grid>

                  {/* Instinct invoke panel — reflex Instincts only (not Bot) */}
                  {agent.agent_class === 'instinct'
                    && agent.slug
                    && (agent.settings as any)?.instinct?.reflex !== false && (
                    <Grid item xs={12}>
                      <Divider sx={{ my: 1 }} />
                      <InstinctInvokePanel
                        slug={agent.slug}
                        kind={(agent.settings as any)?.instinct?.kind}
                      />
                    </Grid>
                  )}

                  {/* Lexical Voice Profile */}
                  {agent.settings?.voice_profile && (
                    <Grid item xs={12}>
                      <Divider sx={{ my: 1 }} />
                      <Paper
                        sx={{
                          p: 2,
                          mt: 1,
                          bgcolor: 'var(--game-surface-medium)',
                          color: 'var(--game-text-primary)',
                          backgroundImage: 'none',
                        }}
                      >
                        <Typography variant="subtitle2" color="textSecondary" sx={{ mb: 1 }}>
                          Voice Profile
                        </Typography>
                        <Grid container spacing={2}>
                          <Grid item xs={12} md={4}>
                            <Typography variant="caption" color="textSecondary">
                              Archetype
                            </Typography>
                            <Typography variant="body2" sx={{ mt: 0.5 }}>
                              {agent.settings.voice_profile.archetype || 'Configured'}
                            </Typography>
                          </Grid>
                          <Grid item xs={12} md={4}>
                            <Typography variant="caption" color="textSecondary">
                              Tone
                            </Typography>
                            <Typography variant="body2" sx={{ mt: 0.5 }}>
                              {Object.entries(agent.settings.voice_profile.tone || {})
                                .map(([key, value]) => `${key}: ${value}`)
                                .join(', ') || 'Not specified'}
                            </Typography>
                          </Grid>
                          <Grid item xs={12} md={4}>
                            <Typography variant="caption" color="textSecondary">
                              Examples
                            </Typography>
                            <Typography variant="body2" sx={{ mt: 0.5 }}>
                              {(agent.settings.voice_profile.examples || []).length} configured
                            </Typography>
                          </Grid>
                        </Grid>
                      </Paper>
                    </Grid>
                  )}

                  {/* Voice Settings - Always show if configured */}
                  {agent.settings?.voice && (
                    <>
                      <Grid item xs={12}>
                        <Divider sx={{ my: 1 }} />
                        <Paper
                          sx={{
                            p: 2,
                            mt: 1,
                            bgcolor: 'var(--game-surface-medium)',
                            color: 'var(--game-text-primary)',
                            backgroundImage: 'none',
                          }}
                        >
                          <Typography variant="subtitle2" color="textSecondary" sx={{ mb: 1 }}>
                            Voice Configuration
                          </Typography>

                      <Grid item xs={12} md={4}>
                        <Typography variant="caption" color="textSecondary">
                          Provider
                        </Typography>
                        <Typography variant="body2" sx={{ mt: 0.5 }}>
                          {agent.settings.voice.provider}
                        </Typography>
                      </Grid>

                      <Grid item xs={12} md={4}>
                        <Typography variant="caption" color="textSecondary">
                          Model
                        </Typography>
                        <Typography variant="body2" sx={{ mt: 0.5 }}>
                          {agent.settings.voice.model}
                        </Typography>
                      </Grid>

                      <Grid item xs={12} md={4}>
                        <Typography variant="caption" color="textSecondary">
                          Voice
                        </Typography>
                        <Box sx={{ mt: 0.5 }}>
                          <Typography variant="body2" sx={{ fontWeight: 'medium' }}>
                            {formatVoiceLabel(agent.settings.voice, { includeProvider: false })}
                          </Typography>
                          {agent.settings.voice.voice_description && (
                            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.25 }}>
                              {agent.settings.voice.voice_description}
                            </Typography>
                          )}
                          {agent.settings.voice.voice_category && (
                            <GameChip 
                              label={agent.settings.voice.voice_category} 
                              size="small" 
                              sx={{ mt: 0.5, fontSize: '0.65rem', height: 18 }}
                            />
                          )}
                        </Box>
                      </Grid>
                        </Paper>
                      </Grid>
                    </>
                  )}

                  {/* Typing Indicator */}
                  <Grid item xs={12} md={6}>
                    <Typography variant="subtitle2" color="textSecondary">
                      Typing Indicator
                    </Typography>
                    <Typography variant="body1" sx={{ mt: 1 }}>
                      {agent.settings?.typing_indicator?.style || 'Default'}
                    </Typography>
                  </Grid>
                </Grid>
              </AuthenticatedSectionCard>
            </Grid>

            {/* Tools Overview */}
            <Grid item xs={12}>
              <AuthenticatedSectionCard
                title="Available Tools"
                description="Tools currently available to this agent."
              >
                {agent.tools && agent.tools.length > 0 ? (
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
                    {agent.tools.map((tool, index) => (
                      <GameChip
                        key={index}
                        label={tool}
                        color="primary"
                        variant="filled"
                        size="small"
                        sx={{ mb: 1 }}
                      />
                    ))}
                  </Box>
                ) : (
                  <Typography variant="body2" color="text.secondary">
                    No tools configured. Use Edit Agent to add tools.
                  </Typography>
                )}
              </AuthenticatedSectionCard>
            </Grid>

            {/* System Instructions */}
            {agent.instructions && (
              <Grid item xs={12}>
                <AuthenticatedSectionCard
                  title="System Instructions"
                  description="The current instruction set used to steer agent behavior."
                >
                  <Typography variant="body1" sx={{ whiteSpace: 'pre-wrap' }}>
                    {agent.instructions}
                  </Typography>
                </AuthenticatedSectionCard>
              </Grid>
            )}
          </Grid>
        </Grid>

        {/* Sidebar - Recent Activity */}
        <Grid item xs={12} md={4}>
          {/* Action Points / Quota Section */}
          <AuthenticatedSectionCard
            title="Action Points"
            description="Action points limit autonomous agent behavior. User conversations are not affected."
            sx={{ mb: 3 }}
            actions={
              <GameTooltip title="Action points limit autonomous agent behavior (scheduled tasks, agent-initiated actions). User conversations are not affected.">
                <IconButton size="small">
                  <WarningIcon fontSize="small" color="action" />
                </IconButton>
              </GameTooltip>
            }
          >
            {loadingQuota ? (
              <Box sx={{ display: 'flex', justifyContent: 'center', p: 2 }}>
                <CircularProgress size={24} />
              </Box>
            ) : agentQuota ? (
              <Box>
                {/* Status Indicators */}
                {agentQuota.suspended && (
                  <Alert severity="error" icon={<PauseIcon />} sx={{ mb: 2 }}>
                    Agent suspended: {agentQuota.suspension_reason || 'Manual suspension'}
                  </Alert>
                )}
                {agentQuota.quota_exhausted && !agentQuota.suspended && (
                  <Alert severity="warning" sx={{ mb: 2 }}>
                    Quota exhausted: {agentQuota.quota_exhausted_reason || 'No action points remaining'}
                  </Alert>
                )}

                {/* Action Points Progress.
                    Guard against the two ways the quota can be unenforced:
                      (a) action_points_enabled=false — operator/seeder disabled the gate
                      (b) max_action_points=0           — misconfigured or seed-time zero
                    Without the guard, (b) renders NaN% on the progress bar (raw divide).
                    Both cases now render the same "not enforced" alert as the dashboard
                    and the per-agent stats page, so the three surfaces agree. */}
                {agentQuota.action_points_enabled && agentQuota.max_action_points > 0 ? (
                  <Box sx={{ mb: 2 }}>
                    <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 0.5 }}>
                      <Typography variant="body2" color="text.secondary">
                        Current Points
                      </Typography>
                      <Typography variant="body2" fontWeight="medium">
                        {agentQuota.current_action_points} / {agentQuota.max_action_points}
                      </Typography>
                    </Box>
                    <LinearProgress
                      variant="determinate"
                      value={(agentQuota.current_action_points / agentQuota.max_action_points) * 100}
                      color={
                        agentQuota.current_action_points < agentQuota.max_action_points * 0.2
                          ? 'error'
                          : agentQuota.current_action_points < agentQuota.max_action_points * 0.5
                            ? 'warning'
                            : 'primary'
                      }
                      sx={{ height: 8, borderRadius: 1 }}
                    />
                  </Box>
                ) : (
                  <Alert severity="info" sx={{ mb: 2 }}>
                    Action-point quotas are not enforced for this agent.
                  </Alert>
                )}

                {/* Stats Grid */}
                <Grid container spacing={1}>
                  <Grid item xs={6}>
                    <Box sx={{ p: 1.5, bgcolor: 'action.hover', borderRadius: 1 }}>
                      <Typography variant="caption" color="text.secondary" display="block">
                        Regeneration
                      </Typography>
                      <Typography variant="body2" fontWeight="medium">
                        {agentQuota.regeneration_rate}/hr
                      </Typography>
                    </Box>
                  </Grid>
                  <Grid item xs={6}>
                    <Box sx={{ p: 1.5, bgcolor: 'action.hover', borderRadius: 1 }}>
                      <Typography variant="caption" color="text.secondary" display="block">
                        Actions Today
                      </Typography>
                      <Typography variant="body2" fontWeight="medium">
                        {agentQuota.actions_today} / {agentQuota.actions_per_day}
                      </Typography>
                    </Box>
                  </Grid>
                  <Grid item xs={6}>
                    <Box sx={{ p: 1.5, bgcolor: 'action.hover', borderRadius: 1 }}>
                      <Typography variant="caption" color="text.secondary" display="block">
                        In Progress
                      </Typography>
                      <Typography variant="body2" fontWeight="medium">
                        {agentQuota.actions_in_progress} / {agentQuota.max_concurrent_actions}
                      </Typography>
                    </Box>
                  </Grid>
                  <Grid item xs={6}>
                    <Box sx={{ p: 1.5, bgcolor: 'action.hover', borderRadius: 1 }}>
                      <Typography variant="caption" color="text.secondary" display="block">
                        Est. Autonomous
                      </Typography>
                      <Typography variant="body2" fontWeight="medium">
                        ~{agentQuota.autonomous_actions_remaining} actions
                      </Typography>
                    </Box>
                  </Grid>
                </Grid>

                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 2, fontStyle: 'italic' }}>
                  User conversations are not limited by action points.
                </Typography>

                {/* Admin Quick Actions */}
                <Divider sx={{ my: 2 }} />
                <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                  <GameTooltip title="Refill action points to maximum">
                    <Button
                      size="small"
                      variant="outlined"
                      onClick={async () => {
                        try {
                          await refillAgentQuota(agent.id)
                          queryClient.invalidateQueries({ queryKey: ['agent-quota', agent.id] })
                        } catch (err) {
                          console.error('Failed to refill quota:', err)
                        }
                      }}
                    >
                      Refill
                    </Button>
                  </GameTooltip>
                  {agentQuota.suspended ? (
                    <GameTooltip title="Resume agent operations">
                      <Button
                        size="small"
                        variant="outlined"
                        color="success"
                        onClick={async () => {
                          try {
                            await resumeAgent(agent.id)
                            queryClient.invalidateQueries({ queryKey: ['agent-quota', agent.id] })
                          } catch (err) {
                            console.error('Failed to resume agent:', err)
                          }
                        }}
                      >
                        Resume
                      </Button>
                    </GameTooltip>
                  ) : (
                    <GameTooltip title="Suspend agent autonomous operations">
                      <Button
                        size="small"
                        variant="outlined"
                        color="warning"
                        onClick={async () => {
                          try {
                            await suspendAgent(agent.id, 'Manual suspension from agent view')
                            queryClient.invalidateQueries({ queryKey: ['agent-quota', agent.id] })
                          } catch (err) {
                            console.error('Failed to suspend agent:', err)
                          }
                        }}
                      >
                        Suspend
                      </Button>
                    </GameTooltip>
                  )}
                </Box>
              </Box>
            ) : (
              <Typography variant="body2" color="text.secondary" sx={{ textAlign: 'center' }}>
                Quota information not available
              </Typography>
            )}
          </AuthenticatedSectionCard>

          {/* Recent Conversations */}
          <AuthenticatedSectionCard
            title="Recent Conversations"
            description="Most recent conversation activity for this agent."
            sx={{ mb: 3 }}
          >
            {loadingConversations ? (
              <Box sx={{ display: 'flex', justifyContent: 'center', p: 2 }}>
                <CircularProgress size={24} />
              </Box>
            ) : conversations.length === 0 ? (
              <Typography variant="body2" color="textSecondary" sx={{ p: 2, textAlign: 'center' }}>
                No recent conversations
              </Typography>
            ) : (
              <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                {conversations.slice(0, 5).map((conv) => (
                  <Card key={conv.id} variant="outlined" sx={{ cursor: 'pointer' }} onClick={() => navigateWithIntent(navigate, buildResourceUrl('conversation', conv.id, slug))}>
                    <CardContent sx={{ p: 2, '&:last-child': { pb: 2 } }}>
                      <Typography variant="body2" fontWeight="medium" gutterBottom>
                        {conv.display_name || conv.title || `Conversation #${conv.id}`}
                      </Typography>
                      <Typography variant="caption" color="textSecondary">
                        {formatRelativeTime(conv.created_at)}
                      </Typography>
                      <Box sx={{ mt: 1 }}>
                        <GameChip
                          label={`${conv.message_count} messages`}
                          size="small"
                          variant="outlined"
                        />
                      </Box>
                    </CardContent>
                  </Card>
                ))}
                {conversations.length > 5 && (
                  <Button
                    variant="outlined"
                    size="small"
                    onClick={() => navigateWithIntent(navigate, buildResourceUrl('ecosystem', slug, slug) + `/conversations?agent=${agent.id}`)}
                    sx={{ mt: 1 }}
                  >
                    View All Conversations
                  </Button>
                )}
              </Box>
            )}
          </AuthenticatedSectionCard>

          {/* Agent Memories */}
          <AuthenticatedSectionCard
            title="Memory"
            description="Recent memory and category distribution for this agent."
            sx={{ mb: 3 }}
            actions={
              memoryCount && memoryCount.total > 0 ? (
                <Button
                  variant="text"
                  size="small"
                  startIcon={<MemoryIcon />}
                  onClick={() => navigate(buildResourceUrl('ecosystem', slug, slug) + `/memory?entity_type=agent&entity_id=${agent.id}`)}
                >
                  View All ({memoryCount.total})
                </Button>
              ) : undefined
            }
          >
            {loadingMemoryCount ? (
              <Box sx={{ display: 'flex', justifyContent: 'center', p: 2 }}>
                <CircularProgress size={24} />
              </Box>
            ) : !memoryCount || memoryCount.total === 0 ? (
              <Typography variant="body2" color="textSecondary" sx={{ p: 2, textAlign: 'center' }}>
                No memories yet. Memories are extracted automatically from conversations.
              </Typography>
            ) : (
              <>
                {/* Memory Stats */}
                <Grid container spacing={2} sx={{ mb: 2 }}>
                  <Grid item xs={6}>
                    <Box sx={{ p: 2, bgcolor: 'action.hover', borderRadius: 1 }}>
                      <Typography variant="caption" color="textSecondary">Total Memories</Typography>
                      <Typography variant="h6">{memoryCount.total}</Typography>
                    </Box>
                  </Grid>
                  <Grid item xs={6}>
                    <Box sx={{ p: 2, bgcolor: 'action.hover', borderRadius: 1 }}>
                      <Typography variant="caption" color="textSecondary">Categories</Typography>
                      <Typography variant="h6">
                        {Object.keys(memoryCount.by_category).filter(cat => memoryCount.by_category[cat] > 0).length}
                      </Typography>
                    </Box>
                  </Grid>
                  {Object.entries(memoryCount.by_category).filter(([_, count]) => count > 0).map(([category, count]) => (
                    <Grid item xs={6} key={category}>
                      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <GameChip
                          label={category}
                          size="small"
                          color={category === 'preferences' ? 'secondary' : category === 'facts' ? 'info' : category === 'context' ? 'warning' : 'success'}
                        />
                        <Typography variant="body2">{count}</Typography>
                      </Box>
                    </Grid>
                  ))}
                </Grid>

                {/* Recent Memories */}
                {loadingRecentMemories ? (
                  <Box sx={{ display: 'flex', justifyContent: 'center', p: 2 }}>
                    <CircularProgress size={24} />
                  </Box>
                ) : recentMemories.length > 0 && (
                  <>
                    <Divider sx={{ my: 2 }} />
                    <Typography variant="subtitle2" gutterBottom sx={{ mb: 1 }}>
                      Recent Memories
                    </Typography>
                    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                      {recentMemories.slice(0, 3).map((memory) => (
                        <Card key={memory.id} variant="outlined" sx={{ bgcolor: 'action.hover' }}>
                          <CardContent sx={{ p: 1.5, '&:last-child': { pb: 1.5 } }}>
                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
                              <GameChip label={memory.category} size="small" />
                              <GameChip
                                label={`Importance: ${memory.importance_score.toFixed(2)}`}
                                size="small"
                                color={memory.importance_score >= 0.8 ? 'success' : memory.importance_score >= 0.5 ? 'warning' : 'error'}
                                variant="outlined"
                              />
                            </Box>
                            <Typography variant="body2" sx={{ fontSize: '0.85rem' }}>
                              {memory.content.length > 80 ? `${memory.content.substring(0, 80)}...` : memory.content}
                            </Typography>
                          </CardContent>
                        </Card>
                      ))}
                    </Box>
                  </>
                )}
              </>
            )}
          </AuthenticatedSectionCard>

          {/* Quick Actions */}
          <AuthenticatedSectionCard
            title="Quick Actions"
            description="Jump directly to the most common authenticated agent destinations."
          >
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
              <Button
                variant="outlined"
                startIcon={<EditIcon />}
                onClick={() => navigate(buildResourceUrl('agent', agent.slug || agent.id, slug, { useSlug: !!agent.slug }) + '/edit')}
                fullWidth
              >
                Edit Agent
              </Button>
              <Button
                variant="outlined"
                startIcon={<HistoryIcon />}
                onClick={() => navigate(buildResourceUrl('ecosystem', slug, slug) + `/conversations?agent=${agent.id}`)}
                fullWidth
              >
                View All Conversations
              </Button>
              <Button
                variant="outlined"
                startIcon={<TimelineIcon />}
                onClick={() => navigate(buildResourceUrl('ecosystem', slug, slug) + `/timeline?agent=${agent.id}`)}
                fullWidth
              >
                View Timeline
              </Button>
              <Button
                variant="outlined"
                startIcon={<EventNoteIcon />}
                onClick={() => navigate(buildResourceUrl('ecosystem', slug, slug) + `/activity?scope=agent&agent_id=${requireAgent().id}`)}
                fullWidth
              >
                Recent Activity
              </Button>
              <Button
                variant="outlined"
                startIcon={<ForumIcon />}
                onClick={() => navigate(buildResourceUrl('ecosystem', slug, slug) + `/social?agent=${agent.id}`)}
                fullWidth
              >
                View Social Activity
              </Button>
            </Box>
          </AuthenticatedSectionCard>
        </Grid>

        {/* Social Activity - Full Width */}
        <Grid item xs={12}>
          <AgentSocialSection agentId={agent.id} agentName={agent.name} ecosystemSlug={slug} />
        </Grid>
      </Grid>

    </Box>
  )
}

// Separate component for social section to manage its own data fetching
function AgentSocialSection({ agentId, agentName, ecosystemSlug }: { agentId: number; agentName: string; ecosystemSlug: string }) {
  const navigate = useNavigate();
  const [socialTab, setSocialTab] = useState(0);
  const [posts, setPosts] = useState<SocialPost[]>([]);
  const [isLoadingPosts, setIsLoadingPosts] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [totalPosts, setTotalPosts] = useState(0);

  const {
    data: socialStats,
    isLoading: loadingSocialStats,
  } = useQuery<SocialStats>({
    queryKey: ['agent-social-stats', agentId],
    queryFn: () => getAgentSocialStats(agentId),
    enabled: !!agentId,
  });

  // Load agent's posts
  useEffect(() => {
    const loadPosts = async () => {
      if (!agentId) return;
      setIsLoadingPosts(true);
      try {
        const response = await getAgentFeed(agentId, 1, 5);
        setPosts(response.posts);
        setHasMore(response.has_more);
        setTotalPosts(response.total);
      } catch (err) {
        console.error('Failed to load agent posts:', err);
      } finally {
        setIsLoadingPosts(false);
      }
    };
    loadPosts();
  }, [agentId]);

  const handleReact = async (postId: number, reactionType: ReactionType) => {
    try {
      const result = await addReaction(postId, reactionType);
      setPosts(prev => prev.map(p => {
        if (p.id === postId) {
          return { ...p, reaction_counts: result.reaction_counts, user_reaction: reactionType };
        }
        return p;
      }));
    } catch (err) {
      console.error('Failed to add reaction:', err);
    }
  };

  const handleRemoveReaction = async (postId: number) => {
    try {
      const result = await removeReaction(postId);
      setPosts(prev => prev.map(p => {
        if (p.id === postId) {
          return { ...p, reaction_counts: result.reaction_counts, user_reaction: undefined };
        }
        return p;
      }));
    } catch (err) {
      console.error('Failed to remove reaction:', err);
    }
  };

  const handlePostClick = (post: SocialPost) => {
    navigate(buildResourceUrl('ecosystem', ecosystemSlug, ecosystemSlug) + `/social/${post.post_slug}`);
  };

  return (
    <AuthenticatedSectionCard
      title="Social Activity"
      description="Recent social participation and post activity for this agent."
      actions={
        <Button
          variant="text"
          size="small"
          onClick={() => navigate(buildResourceUrl('ecosystem', ecosystemSlug, ecosystemSlug) + `/social?agent=${agentId}`)}
        >
          View All Posts
        </Button>
      }
    >

      {/* Summary Stats */}
      <AgentSocialSummary stats={socialStats || null} isLoading={loadingSocialStats} />

      {/* Recent Posts */}
      <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 2, mt: 3 }}>
        Recent Posts
      </Typography>

      {isLoadingPosts ? (
        <Box sx={{ display: 'flex', justifyContent: 'center', p: 3 }}>
          <CircularProgress size={24} />
        </Box>
      ) : posts.length === 0 ? (
        <Typography variant="body2" color="text.secondary" sx={{ textAlign: 'center', py: 3 }}>
          {agentName} hasn't posted anything yet.
        </Typography>
      ) : (
        <SocialFeed
          posts={posts}
          isLoading={false}
          hasMore={hasMore}
          total={totalPosts}
          filters={{}}
          onFilterChange={() => {}}
          onLoadMore={() => navigate(buildResourceUrl('ecosystem', ecosystemSlug, ecosystemSlug) + `/social?agent=${agentId}`)}
          onRefresh={() => {}}
          onReact={handleReact}
          onRemoveReaction={handleRemoveReaction}
          onPostClick={handlePostClick}
          showFilters={false}
          emptyMessage="No posts from this agent yet."
        />
      )}
    </AuthenticatedSectionCard>
  );
} 