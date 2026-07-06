import React, { useMemo, useState } from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import {
  Alert,
  Box,
  Button,
  CircularProgress
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import {
  createAgent,
  getActivityControlEffective,
  getAgentBySlug,
  getAgentJobStack,
  replaceAgentJobStack,
  type ActivityControlEffectiveResponse,
  updateAgentBySlug
} from '../api'
import { buildAgentEditorSchema } from '../components/agents/agentEditorSchema'
import {
  AuthenticatedEditorPage,
  AuthenticatedSectionCard,
  SchemaEditor,
} from '../components/authenticated'
import { useEcosystem } from '../components/EcosystemProvider'
import { SeoOverridesPanel } from '../components/seo/SeoOverridesPanel'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import type { AgentCreate, AgentRead, AgentUpdate } from '../types'
import type { AgentFormValues } from '../utils/agents'
import { GameChip } from '../components/game'

export default function AgentEditPage() {
  const { agentSlug } = useParams<{ agentSlug: string }>()
  const navigate = useNavigate()
  const { slug, id: ecosystemId } = useEcosystem()
  const queryClient = useQueryClient()
  const [submitError, setSubmitError] = useState<string | null>(null)

  // Check if we're creating a new agent or editing existing
  const isEditing = agentSlug !== 'new' && agentSlug !== undefined

  // Load agent data if editing
  const {
    data: agent,
    isLoading,
    isError,
    error
  } = useQuery({
    queryKey: ['agent', agentSlug],
    queryFn: () => getAgentBySlug(agentSlug!).then(r => r.data),
    enabled: isEditing && !!agentSlug,
  })

  useMarkRouteReady(isEditing && isLoading)

  // Load agent job stack (edit mode only)
  const { data: agentJobStack, isError: agentJobStackError } = useQuery({
    queryKey: ['agent-job-stack', ecosystemId, agent?.id],
    queryFn: () => getAgentJobStack(agent!.id).then(r => r.data),
    enabled: isEditing && !!ecosystemId && !!agent?.id,
  })

  const { data: activityControl } = useQuery<ActivityControlEffectiveResponse>({
    queryKey: ['activity-control-effective-edit', agent?.id],
    queryFn: () => getActivityControlEffective({ agent_id: agent!.id }).then(r => r.data),
    enabled: isEditing && !!agent?.id,
    staleTime: 10000,
  })

  // Create agent mutation
  const createMutation = useMutation({
    mutationFn: (data: AgentCreate) => createAgent(data),
    onError: (error: any) => {
      setSubmitError(error.response?.data?.detail || 'Failed to create agent')
    }
  })

  // Update agent mutation
  const updateMutation = useMutation({
    mutationFn: (data: AgentUpdate) => updateAgentBySlug(agentSlug!, data),
    onError: (error: any) => {
      setSubmitError(error.response?.data?.detail || 'Failed to update agent')
    }
  })

  // The agent editor as data — drives the schema-driven SchemaEditor.
  const agentSchema = useMemo(() => buildAgentEditorSchema(), [])

  const handleSubmit = async (formData: AgentFormValues) => {
    setSubmitError(null)

    try {
      const jobAssignments = formData.jobAssignments || []
      if (isEditing) {
        const { id, jobAssignments: _jobAssignments, ...updateData } = formData
        // Normalize provider:model → provider + model for safety. Only split on
        // colon when no provider is set, so Ollama model tags like
        // "gemma3:12b-it-qat:latest" are preserved when a provider already is.
        const normalized: AgentUpdate = { ...updateData } as AgentUpdate
        if (typeof normalized.model === 'string' && normalized.model.includes(':') && !normalized.provider) {
          const parts = normalized.model.split(':')
          const prov = parts[0]
          const modelPart = parts.slice(1).join(':')
          const cleanModel = (modelPart || '').replace(/^\/?models\//, '').replace(/^\//, '')
          normalized.provider = prov
          normalized.model = cleanModel
        }
        if (normalized.settings && typeof (normalized.settings as any).voice === 'object') {
          const voice = (normalized.settings as any).voice as Record<string, any>
          const vModel = voice?.model
          if (typeof vModel === 'string' && vModel.includes(':')) {
            const vParts = vModel.split(':')
            const vProv = vParts[0]
            const vModelPart = vParts.slice(1).join(':')
            const vClean = (vModelPart || '').replace(/^\/?models\//, '').replace(/^\//, '')
            voice.provider = voice.provider || vProv
            voice.model = vClean
          }
          if (voice && typeof voice.voice_settings === 'object') {
            const nested = voice.voice_settings || {}
            if (nested.provider && !voice.provider) voice.provider = nested.provider
            if (nested.model && !voice.model) voice.model = nested.model
            delete voice.voice_settings
          }
        }
        await updateMutation.mutateAsync(normalized)

        if (agent?.id) {
          await replaceAgentJobStack(agent.id, jobAssignments)
        }

        // Invalidate agent caches and navigate
        queryClient.invalidateQueries({ queryKey: ['agent', agentSlug] })
        queryClient.invalidateQueries({ queryKey: ['agents'] })
        queryClient.invalidateQueries({ queryKey: ['agents', 'ecosystem'] })
        queryClient.invalidateQueries({ queryKey: ['agentPerformance'] })
        queryClient.invalidateQueries({ queryKey: ['agent'] })
        queryClient.refetchQueries(['agent', agentSlug])

        navigate(`/ecosystem/${slug}/agent/${agentSlug}`)
      } else {
        const { id, jobAssignments: _jobAssignments, ...createData } = formData
        const created = await createMutation.mutateAsync(createData as AgentCreate)

        if (created?.data?.id) {
          await replaceAgentJobStack(created.data.id, jobAssignments)
        }

        queryClient.invalidateQueries({ queryKey: ['agents'] })
        navigate(`/ecosystem/${slug}/agents/${created.data.id}`)
      }
    } catch (error) {
      console.error('Agent form submission error:', error)
      // Error handling is done in mutation onError
    }
  }

  // Loading state
  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '50vh' }}>
        <CircularProgress />
      </Box>
    )
  }

  // Error state
  if (isError || (isEditing && !agent)) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error" sx={{ mb: 2 }}>
          {error instanceof Error ? error.message : 'Failed to load agent'}
        </Alert>
        <Button
          variant="outlined"
          startIcon={<ArrowBackIcon />}
          onClick={() => navigate(`/ecosystem/${slug}/agents`)}
        >
          Back to Agents
        </Button>
      </Box>
    )
  }

  // Prepare initial data
  const initialData: AgentFormValues = isEditing ? {
    id: agent!.id,
    name: agent!.name,
    email: agent!.email, // Agent's email for correspondence
    persona: agent!.persona,
    system_prompt: agent!.instructions,
    model: agent!.model,
    provider: agent!.provider,
    tools: agent!.tools as any,
    confidence: agent!.confidence,
    memory_scope: agent!.memory_scope,
    enabled: agent!.enabled,
    is_platform_agent: agent!.is_platform_agent,
    ecosystem_id: agent!.ecosystem_id,
    settings: agent!.settings, // Include settings for voice and other configurations
    jobAssignments: (agentJobStack || []).map((a) => ({
      job_install_id: a.job_install_id,
      stack_order: a.stack_order,
      assignment_overrides: a.assignment_overrides || {},
    })),
  } : {
    // Default values for new agent
    name: '',
    email: null,
    persona: '',
    system_prompt: '',
    model: '',
    provider: '',
    tools: [],
    confidence: 0.8,
    memory_scope: 'all',
    enabled: true,
    is_platform_agent: false,
    ecosystem_id: undefined,
    settings: {},
    jobAssignments: [],
  }

  return (
    <AuthenticatedEditorPage
      title={isEditing ? `Edit Agent: ${agent?.name}` : 'Create New Agent'}
      description={
        isEditing
          ? 'Modify the agent configuration, access, and presentation using the standardized authenticated editor shell.'
          : 'Configure a new agent with reusable editor sections for identity, models, tools, and public visibility.'
      }
      breadcrumbs={[
        { label: 'Agents', href: `/ecosystem/${slug}/agents` },
        ...(isEditing
          ? [
              { label: agent?.name || 'Agent', href: `/ecosystem/${slug}/agent/${agentSlug}` },
              { label: 'Edit' },
            ]
          : [{ label: 'New Agent' }]),
      ]}
      actions={
        <Button
          variant="outlined"
          startIcon={<ArrowBackIcon />}
          onClick={() => navigate(`/ecosystem/${slug}/agents`)}
        >
          Back to Agents
        </Button>
      }
    >
      {agentJobStackError ? (
        <Alert severity="warning">
          Failed to load the agent&apos;s job stack. This is usually caused by an ecosystem context mismatch
          (missing or stale <code>X-Ecosystem-ID</code>). Refresh the page and try again.
        </Alert>
      ) : null}

      {submitError ? (
        <Alert severity="error" onClose={() => setSubmitError(null)}>
          {submitError}
        </Alert>
      ) : null}

      {!isEditing ? (
        <Alert severity="info" sx={{ mb: 2 }}>
          New agents are <strong>listed</strong> by default but stay hidden from{' '}
          <code>/discover</code> until their ecosystem is <strong>public</strong> and{' '}
          <strong>listed</strong>. After saving, use the Access Policy tab to adjust
          visibility and chat settings.
        </Alert>
      ) : null}

      {isEditing && activityControl?.decisions ? (
        <AuthenticatedSectionCard
          title="Activity Control"
          description="Effective runtime interaction policy for this agent."
        >
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
            {Object.entries(activityControl.decisions).map(([k, v]: any) => (
              <GameChip
                key={k}
                size="small"
                variant="outlined"
                label={v.allowed ? `${k}: allowed` : `${k}: blocked (${v.scope})`}
                color={v.allowed ? 'success' : 'warning'}
              />
            ))}
          </Box>
        </AuthenticatedSectionCard>
      ) : null}

      <SchemaEditor<AgentFormValues, AgentRead>
        schema={agentSchema}
        context={{
          entity: agent ?? null,
          mode: isEditing ? 'edit' : 'create',
          variant: agent?.agent_class ?? 'standard',
          ecosystemSlug: slug,
        }}
        initialValues={initialData}
        onSubmit={handleSubmit}
        onCancel={() => navigate(`/ecosystem/${slug}/agents`)}
        submitLabel={isEditing ? 'Save Changes' : 'Create Agent'}
        loading={createMutation.isPending || updateMutation.isPending}
      />

      {isEditing && agent?.id ? (
        <AuthenticatedSectionCard
          title="SEO Overrides"
          description="Public discovery metadata shown on /discover routes."
        >
          <SeoOverridesPanel subjectType="agent" subjectId={agent.id} title="SEO Overrides (Public /discover)" />
        </AuthenticatedSectionCard>
      ) : null}
    </AuthenticatedEditorPage>
  )
}
