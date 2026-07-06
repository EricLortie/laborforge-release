import { useState } from 'react'
import {
  Alert,
  Autocomplete,
  Avatar,
  Box,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  TextField,
  Typography
} from '@mui/material'
import CloseIcon from '@mui/icons-material/Close'
import GroupIcon from '@mui/icons-material/Groups'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { getAgents, type AgentRead } from '../../api'
import { GameButton, GameChip, GameDialog, GameSelect, GameTextArea, GameTextField } from '../game'
import { logger } from '../../utils/logger'
import { buildResourceUrl } from '../../utils/resourceUrls'
import {
  createMultiAgentConversation,
  type MultiAgentConversationType,
} from '../../utils/multiAgentRouting'

const log = logger.scope('CreateMultiAgentConversationModal')

export interface CreateMultiAgentConversationModalProps {
  open: boolean
  onClose: () => void
  /** Ecosystem ID the conversation will live in (required for the X-Ecosystem-ID header). */
  ecosystemId: number
  /** Ecosystem slug for the post-create navigation target. */
  ecosystemSlug: string
  /**
   * Optional callback fired after a successful create — host pages can refresh
   * their conversation list before the user navigates away.
   */
  onCreated?: (info: { conversationId: number; conversationSlug?: string }) => void
}

const CONVERSATION_TYPE_OPTIONS: ReadonlyArray<{
  value: MultiAgentConversationType
  label: string
  description: string
  minAgents: number
}> = [
  {
    value: 'supervised-group',
    label: 'Supervised group',
    description: 'Orchestrator routes turns between agents toward a goal.',
    minAgents: 2,
  },
  {
    value: 'network-group',
    label: 'Network (peer-to-peer)',
    description: 'Agents address each other directly via @mentions.',
    minAgents: 2,
  },
  {
    value: 'mixed-group',
    label: 'Mixed (humans + agents)',
    description: 'Humans and agents collaborate; orchestrator moderates.',
    minAgents: 2,
  },
  {
    value: 'agent-agent',
    label: 'Agent ↔ agent',
    description: 'Direct two-agent conversation. Exactly two agents.',
    minAgents: 2,
  },
]

export function CreateMultiAgentConversationModal({
  open,
  onClose,
  ecosystemId,
  ecosystemSlug,
  onCreated,
}: CreateMultiAgentConversationModalProps) {
  const navigate = useNavigate()
  const [title, setTitle] = useState('')
  const [conversationType, setConversationType] =
    useState<MultiAgentConversationType>('supervised-group')
  const [selectedAgents, setSelectedAgents] = useState<AgentRead[]>([])
  const [objective, setObjective] = useState('')
  const [maxTurns, setMaxTurns] = useState(20)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)

  // Pull live agent list — only enabled agents can participate.
  const { data: agentsResponse, isLoading: agentsLoading, error: agentsError } = useQuery({
    queryKey: ['agents', ecosystemId, 'multi-agent-modal'],
    queryFn: () => getAgents(),
    enabled: open && Boolean(ecosystemId),
    staleTime: 30_000,
  })

  const availableAgents = (agentsResponse?.data ?? []).filter((a) => a.enabled !== false)

  const typeMeta = CONVERSATION_TYPE_OPTIONS.find((t) => t.value === conversationType)
  const minAgents = typeMeta?.minAgents ?? 2
  const maxAgentsForType = conversationType === 'agent-agent' ? 2 : Infinity
  const agentCountInvalid =
    selectedAgents.length < minAgents || selectedAgents.length > maxAgentsForType

  const titleTrimmed = title.trim()
  const canSubmit =
    !submitting &&
    !agentsLoading &&
    titleTrimmed.length > 0 &&
    !agentCountInvalid

  const handleClose = () => {
    if (submitting) return
    setSubmitError(null)
    onClose()
  }

  const handleReset = () => {
    setTitle('')
    setConversationType('supervised-group')
    setSelectedAgents([])
    setObjective('')
    setMaxTurns(20)
    setSubmitError(null)
  }

  const handleSubmit = async () => {
    if (!canSubmit) return
    setSubmitting(true)
    setSubmitError(null)
    try {
      const result = await createMultiAgentConversation(
        ecosystemId,
        selectedAgents.map((a) => a.id),
        // Map conversation_type back to the orchestrationMode the util expects
        // for its derive-from-mode path. We override conversationType anyway,
        // but keep the mode coherent so the backend metadata reflects intent.
        conversationType === 'network-group'
          ? 'network'
          : conversationType === 'mixed-group'
            ? 'broadcast'
            : 'supervised',
        {
          title: titleTrimmed,
          objective: objective.trim() || undefined,
          maxTurns,
          conversationType,
          // Orchestrator agent is auto-selected by the backend (system Orchestrator
          // from the admin ecosystem) when not provided. Per product call we don't
          // expose an override on this surface yet.
        },
      )

      if (result.error || !result.conversationId) {
        setSubmitError(result.error || 'Failed to create conversation')
        log.error('Create multi-agent failed', result.error)
        return
      }

      onCreated?.({
        conversationId: result.conversationId,
        conversationSlug: result.conversationSlug,
      })

      // Reset internal state so a re-open is clean, then navigate.
      handleReset()
      onClose()

      if (result.conversationSlug) {
        navigate(buildResourceUrl('conversation', result.conversationSlug, ecosystemSlug))
      }
    } catch (err: any) {
      setSubmitError(err?.message || 'Unexpected error creating conversation')
      log.error('Create multi-agent threw', err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <GameDialog compat
      open={open}
      onClose={handleClose}
      maxWidth="sm"
      fullWidth
      PaperProps={{
        sx: {
          background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.98))',
          border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
          borderRadius: '12px',
        },
      }}
    >
      <DialogTitle
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1.5,
          borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
          color: 'var(--game-text-primary, #ffffff)',
          fontFamily: 'var(--game-font-heading)',
        }}
      >
        <GroupIcon sx={{ color: 'var(--game-primary, #00f0ff)' }} />
        <Box sx={{ flex: 1 }}>
          <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)' }}>
            New multi-agent conversation
          </Typography>
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted, #94a3b8)' }}>
            Two or more agents collaborate, optionally with humans, on a shared task.
          </Typography>
        </Box>
        <IconButton
          onClick={handleClose}
          disabled={submitting}
          aria-label="Close"
          sx={{ color: 'var(--game-text-muted)' }}
        >
          <CloseIcon />
        </IconButton>
      </DialogTitle>

      <DialogContent sx={{ display: 'flex', flexDirection: 'column', gap: 2.5, pt: 3 }}>
        {agentsError && (
          <Alert severity="error">Couldn&apos;t load agents. Try again or refresh the page.</Alert>
        )}
        {submitError && <Alert severity="error">{submitError}</Alert>}

        <GameTextField
          label="Title"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          required
          fullWidth
          placeholder="e.g. Plan the launch checklist"
          disabled={submitting}
        />

        <GameSelect
          label="Conversation type"
          value={conversationType}
          onChange={(value) => setConversationType(value as MultiAgentConversationType)}
          options={CONVERSATION_TYPE_OPTIONS.map((t) => ({ value: t.value, label: t.label }))}
          fullWidth
          required
          helperText={typeMeta?.description}
          disabled={submitting}
        />

        <Autocomplete<AgentRead, true>
          multiple
          options={availableAgents}
          value={selectedAgents}
          onChange={(_, value) => {
            const next =
              conversationType === 'agent-agent' && value.length > 2 ? value.slice(0, 2) : value
            setSelectedAgents(next)
          }}
          getOptionLabel={(option) => option.display_name || option.name}
          isOptionEqualToValue={(option, value) => option.id === value.id}
          loading={agentsLoading}
          disabled={submitting}
          renderTags={(value, getTagProps) =>
            value.map((option, index) => {
              const tagProps = getTagProps({ index })
              return (
                <GameChip
                  {...tagProps}
                  key={option.id}
                  avatar={<Avatar>{(option.display_name || option.name).charAt(0)}</Avatar>}
                  label={option.display_name || option.name}
                  size="small"
                />
              )
            })
          }
          renderInput={(params) => (
            <TextField
              {...params}
              label="Participating agents"
              required
              placeholder={
                selectedAgents.length === 0 ? 'Pick at least 2 agents…' : ''
              }
              error={selectedAgents.length > 0 && agentCountInvalid}
              helperText={
                conversationType === 'agent-agent'
                  ? 'Pick exactly 2 agents.'
                  : `Pick at least ${minAgents} agents. The system Orchestrator is auto-assigned as supervisor.`
              }
            />
          )}
        />

        <GameTextArea
          label="Objective (optional)"
          value={objective}
          onChange={(e) => setObjective(e.target.value)}
          rows={3}
          fullWidth
          placeholder="What should the agents work toward?"
          disabled={submitting}
        />

        <GameTextField
          label="Max turns"
          type="number"
          value={String(maxTurns)}
          onChange={(e) => {
            const n = parseInt(e.target.value, 10)
            if (!Number.isNaN(n) && n > 0) setMaxTurns(n)
          }}
          fullWidth
          helperText="Conversation auto-completes after this many turns. Default 20."
          disabled={submitting}
          inputProps={{ min: 1, max: 200 }}
        />
      </DialogContent>

      <DialogActions
        sx={{
          borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
          p: 2,
        }}
      >
        <GameButton variant="secondary" onClick={handleClose} disabled={submitting}>
          Cancel
        </GameButton>
        <GameButton
          variant="primary"
          onClick={handleSubmit}
          disabled={!canSubmit}
          loading={submitting}
        >
          Create conversation
        </GameButton>
      </DialogActions>
    </GameDialog>
  )
}

export default CreateMultiAgentConversationModal
