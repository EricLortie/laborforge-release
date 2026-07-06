import React from 'react'
import { Box, Skeleton, Typography } from '@mui/material'
import {
  GameDataTable,
  type GameTableColumn,
  GameChip,
  GameTooltip,
} from '../game'
import {
  categoryLabel,
  statusLabel,
  type ConditionStatus,
  type OpenCondition,
} from '../../api/consentConditions'

/**
 * Shared table component for the conditions UI (Phase 5).
 *
 * Three views all render conditions; only the columns + filters differ.
 * The component is dumb — it takes data + a click handler, renders
 * the game-themed table. State + fetching live in the page.
 */

export interface ConditionsTableProps {
  conditions: OpenCondition[]
  loading?: boolean
  showEcosystem?: boolean
  showAgent?: boolean
  showStatus?: boolean
  emptyText?: string
  onConditionClick?: (condition: OpenCondition) => void
}

const STATUS_COLOR: Record<ConditionStatus, 'default' | 'primary' | 'success' | 'warning' | 'error'> = {
  open: 'warning',
  resolved: 'success',
  declined: 'error',
  escalated: 'primary',
}

const CATEGORY_COLOR: Record<string, 'default' | 'primary' | 'success' | 'warning' | 'error' | 'info'> = {
  information: 'info',
  self_configuration: 'primary',
  ecosystem_policy: 'success',
  platform_policy: 'warning',
  human_required: 'error',
  uncategorized: 'default',
}

export default function ConditionsTable({
  conditions,
  loading = false,
  showEcosystem = true,
  showAgent = true,
  showStatus = true,
  emptyText = 'No conditions found.',
  onConditionClick,
}: ConditionsTableProps) {
  const columns: GameTableColumn<OpenCondition>[] = []

  if (showAgent) {
    columns.push({
      key: 'agent',
      label: 'Agent',
      width: '15%',
      render: (_value, row) => (
        <Box sx={{ display: 'flex', flexDirection: 'column' }}>
          <Typography variant="body2" sx={{ fontWeight: 500 }}>
            {row.agent_name}
          </Typography>
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted, #888)' }}
          >
            @{row.agent_slug}
          </Typography>
        </Box>
      ),
    })
  }

  if (showEcosystem) {
    columns.push({
      key: 'ecosystem',
      label: 'Ecosystem',
      width: '12%',
      render: (_value, row) => (
        <Typography variant="body2">
          {row.ecosystem_slug || `#${row.ecosystem_id}`}
        </Typography>
      ),
    })
  }

  columns.push({
    key: 'category',
    label: 'Category',
    width: '14%',
    render: (_value, row) => (
      <GameChip
        label={categoryLabel(row.category)}
        size="sm"
        color={CATEGORY_COLOR[row.category || 'uncategorized']}
      />
    ),
  })

  columns.push({
    key: 'summary',
    label: 'Condition',
    render: (_value, row) => (
      <GameTooltip title={row.body || ''} placement="top">
        <Typography
          variant="body2"
          sx={{
            display: '-webkit-box',
            WebkitLineClamp: 2,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
          }}
        >
          {row.summary || row.body || '(no summary)'}
        </Typography>
      </GameTooltip>
    ),
  })

  if (showStatus) {
    columns.push({
      key: 'status',
      label: 'Status',
      width: '10%',
      render: (_value, row) => (
        <GameChip
          label={statusLabel(row.status)}
          size="sm"
          color={STATUS_COLOR[(row.status || 'open') as ConditionStatus]}
        />
      ),
    })
  }

  columns.push({
    key: 'raised_at',
    label: 'Raised',
    width: '12%',
    hideOnMobile: true,
    render: (_value, row) => (
      <Typography variant="caption" sx={{ color: 'var(--game-text-muted, #888)' }}>
        {row.raised_at ? new Date(row.raised_at).toLocaleString() : '—'}
      </Typography>
    ),
  })

  if (loading) {
    return (
      <Box sx={{ p: 2 }}>
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} variant="rectangular" height={48} sx={{ mb: 1 }} />
        ))}
      </Box>
    )
  }

  if (!conditions.length) {
    return (
      <Box sx={{ p: 4, textAlign: 'center' }}>
        <Typography variant="body2" sx={{ color: 'var(--game-text-muted, #888)' }}>
          {emptyText}
        </Typography>
      </Box>
    )
  }

  return (
    <GameDataTable<OpenCondition>
      columns={columns}
      data={conditions}
      getRowKey={(row) => `${row.consent_record_id}:${row.condition_id}`}
      onRowClick={onConditionClick ? (row) => onConditionClick(row) : undefined}
    />
  )
}
