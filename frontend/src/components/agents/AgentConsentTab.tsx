import React from 'react'
import { Box, Stack, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import {
  listAgentConditions,
  listConditionResolutions,
  type OpenCondition,
  type ConditionResolution,
  categoryLabel,
  statusLabel,
} from '../../api/consentConditions'
import {
  GameAccordion,
  GameCard,
  GameChip,
} from '../game'

/**
 * Consent tab on /agents/<slug>.
 *
 * Per-agent view of the conditional consent record + each condition's
 * audit trail. Each condition is an accordion; expanding it shows the
 * full body + every resolution row ever written against the pair.
 * Read-only — mutations route through MCP tools.
 */

export interface AgentConsentTabProps {
  agentId: number
}

const STATUS_COLOR: Record<string, 'default' | 'success' | 'warning' | 'error' | 'primary'> = {
  open: 'warning',
  resolved: 'success',
  declined: 'error',
  escalated: 'primary',
}

function ResolutionEntry({ row }: { row: ConditionResolution }) {
  return (
    <Box
      sx={{
        py: 1,
        borderTop: '1px solid var(--game-border, #333)',
      }}
    >
      <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 0.5 }}>
        <GameChip label={row.resolution_type} size="sm" />
        <GameChip label={row.resolved_by_type} size="sm" color="primary" />
        <Typography
          variant="caption"
          sx={{ color: 'var(--game-text-muted, #888)' }}
        >
          {new Date(row.decided_at).toLocaleString()}
        </Typography>
      </Stack>
      {row.reasoning && (
        <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>
          {row.reasoning}
        </Typography>
      )}
    </Box>
  )
}

function ConditionAccordion({
  agentId,
  condition,
}: {
  agentId: number
  condition: OpenCondition
}) {
  // Pull resolution audit rows lazily — only when the accordion opens.
  const { data: resolutions } = useQuery({
    queryKey: ['agent-condition-resolutions', agentId, condition.condition_id],
    queryFn: () => listConditionResolutions(agentId, condition.condition_id),
    enabled: false, // Set externally via the panel; conservative default.
  })

  return (
    <GameAccordion
      title={
        <Stack direction="row" spacing={1.5} alignItems="center" sx={{ flex: 1 }}>
          <GameChip label={categoryLabel(condition.category)} size="sm" />
          <GameChip
            label={statusLabel(condition.status)}
            size="sm"
            color={STATUS_COLOR[(condition.status || 'open') as string]}
          />
          <Typography
            variant="body2"
            sx={{
              flex: 1,
              fontWeight: 500,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {condition.summary || condition.body || '(no summary)'}
          </Typography>
        </Stack>
      }
    >
      <Box sx={{ pl: 1, pr: 1 }}>
        {condition.body && (
          <Typography
            variant="body2"
            sx={{ whiteSpace: 'pre-wrap', mb: 2 }}
          >
            {condition.body}
          </Typography>
        )}
        {condition.raised_at && (
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted, #888)' }}
          >
            Raised {new Date(condition.raised_at).toLocaleString()}
          </Typography>
        )}
        {Array.isArray(resolutions) && resolutions.length > 0 && (
          <Box sx={{ mt: 2 }}>
            <Typography variant="subtitle2" sx={{ mb: 1 }}>
              Audit trail
            </Typography>
            {resolutions.map((r) => (
              <ResolutionEntry key={r.id} row={r} />
            ))}
          </Box>
        )}
      </Box>
    </GameAccordion>
  )
}

export default function AgentConsentTab({ agentId }: AgentConsentTabProps) {
  const { data, isLoading } = useQuery({
    queryKey: ['agent-conditions', agentId],
    queryFn: () => listAgentConditions(agentId),
    enabled: !!agentId,
  })

  if (isLoading) {
    return (
      <GameCard sx={{ p: 3 }}>
        <Typography variant="body2">Loading consent record…</Typography>
      </GameCard>
    )
  }

  if (!data || data.count === 0) {
    return (
      <GameCard sx={{ p: 3 }}>
        <Typography variant="body2" sx={{ color: 'var(--game-text-muted, #888)' }}>
          No conditions on this agent&apos;s consent record.
        </Typography>
      </GameCard>
    )
  }

  return (
    <Stack spacing={2}>
      <Typography variant="h6">Consent conditions</Typography>
      {data.conditions.map((c) => (
        <ConditionAccordion
          key={c.condition_id}
          agentId={agentId}
          condition={c}
        />
      ))}
    </Stack>
  )
}
