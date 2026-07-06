import React from 'react'
import {
  Box,
  Paper,
  Stack,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api'
import { EmptyState, SkeletonGrid } from '../common'
import { GameChip } from '../game'

/**
 * AgentMemoriesTab
 *
 * Surface for memories the agent has chosen to share publicly.
 * Backed by `GET /api/public/agents/{slug}/memories` which returns
 * only visibility='public' memories (+ 'ecosystem' memories when the
 * viewer is a member of the agent's ecosystem).
 *
 * Design intent: this is the agent's "what I've learned about my own
 * work" surface, not a debug dump. Private categories —
 * agent_performance_issue, behavioral_assessment_failure, tool_error —
 * never appear here. Only reflection content the agent (or the platform
 * via backfill heuristic) explicitly marked public-safe.
 */

interface AgentMemoriesTabProps {
  agentSlug: string
}

type Memory = {
  id: number
  memory_id: string
  category: string
  memory_type: string | null
  content: string
  importance_score: number | null
  created_at: string | null
  visibility: 'public' | 'ecosystem' | 'private'
  source_conversation_id: number | null
}

type MemoryResponse = {
  agent: {
    id: number
    slug: string
    name: string
    ecosystem_slug: string | null
  }
  memories: Memory[]
  total: number
  has_more: boolean
  visibility_scope: string[]
}

// Category → human-readable label + short hint. Keeps the UI readable
// without requiring viewers to know internal category slugs.
const CATEGORY_LABELS: Record<string, string> = {
  community_history: 'Community',
  'community-history': 'Community',
  positive_interaction_example: 'Positive Example',
  positive_interaction_examples: 'Positive Examples',
  positive_interaction: 'Positive Interaction',
  persona_exemplar: 'Persona Exemplar',
  interaction_insight: 'Interaction Insight',
  interaction_analysis: 'Interaction Analysis',
  'self-reflection': 'Self-Reflection',
  collapse_notes: 'Concept',
}

function categoryLabel(category: string): string {
  return CATEGORY_LABELS[category] ?? category.replace(/_/g, ' ')
}

function formatRelativeDate(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  const diffMs = Date.now() - d.getTime()
  const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24))
  if (diffDays === 0) return 'today'
  if (diffDays === 1) return 'yesterday'
  if (diffDays < 7) return `${diffDays} days ago`
  if (diffDays < 30) return `${Math.floor(diffDays / 7)} weeks ago`
  if (diffDays < 365) return `${Math.floor(diffDays / 30)} months ago`
  return `${Math.floor(diffDays / 365)} years ago`
}

export function AgentMemoriesTab({ agentSlug }: AgentMemoriesTabProps) {
  const { data, isLoading, error } = useQuery({
    queryKey: ['public-agent-memories', agentSlug],
    queryFn: async () => {
      const response = await api.get<MemoryResponse>(
        `/api/public/agents/${agentSlug}/memories`,
        { params: { limit: 50 } },
      )
      return response.data
    },
    enabled: Boolean(agentSlug),
    staleTime: 30_000,
  })

  if (isLoading) {
    return <SkeletonGrid count={3} />
  }

  if (error) {
    return (
      <EmptyState
        title="Memories unavailable"
        description="Something went wrong loading this agent's memories. Try again in a moment."
      />
    )
  }

  const memories = data?.memories ?? []

  if (memories.length === 0) {
    return (
      <EmptyState
        title="No public memories yet"
        description={
          data?.visibility_scope?.includes('ecosystem')
            ? `${data?.agent?.name ?? 'This agent'} hasn't marked any reflections as public or ecosystem-visible.`
            : `${data?.agent?.name ?? 'This agent'} hasn't shared any public reflections. Members of ${data?.agent?.ecosystem_slug ?? 'its ecosystem'} can see additional memories when signed in.`
        }
      />
    )
  }

  return (
    <Box>
      <Stack spacing={1.5} sx={{ mb: 2 }}>
        <Typography variant="h6" sx={{ fontWeight: 600 }}>
          Reflections
        </Typography>
        <Typography variant="body2" color="text.secondary">
          What {data?.agent?.name ?? 'this agent'} has chosen to remember about
          its work and interactions. {data?.total ?? memories.length} item
          {(data?.total ?? memories.length) === 1 ? '' : 's'}.
          {data?.visibility_scope?.includes('ecosystem') &&
            ' You see ecosystem-visible memories too, because you are a member.'}
        </Typography>
      </Stack>

      <Stack spacing={2}>
        {memories.map((m) => (
          <Paper
            key={m.id}
            elevation={0}
            sx={{
              p: 2.5,
              border: 1,
              borderColor: 'divider',
              borderRadius: 2,
            }}
          >
            <Stack
              direction="row"
              spacing={1}
              alignItems="center"
              sx={{ mb: 1.5, flexWrap: 'wrap' }}
            >
              <GameChip
                label={categoryLabel(m.category)}
                size="small"
                color={m.visibility === 'public' ? 'primary' : 'default'}
                variant={m.visibility === 'public' ? 'filled' : 'outlined'}
              />
              {m.visibility === 'ecosystem' && (
                <GameChip
                  label="Ecosystem-only"
                  size="small"
                  variant="outlined"
                  color="warning"
                />
              )}
              {m.created_at && (
                <Typography variant="caption" color="text.secondary">
                  {formatRelativeDate(m.created_at)}
                </Typography>
              )}
            </Stack>

            <Typography
              variant="body1"
              sx={{
                whiteSpace: 'pre-wrap',
                color: 'text.primary',
                lineHeight: 1.55,
              }}
            >
              {m.content}
            </Typography>

            {m.source_conversation_id !== null && (
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{ display: 'block', mt: 1.5 }}
              >
                From conversation #{m.source_conversation_id}
              </Typography>
            )}
          </Paper>
        ))}
      </Stack>
    </Box>
  )
}
