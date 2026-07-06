import React, { useState } from 'react'
import {
  Box,
  Container,
  MenuItem,
  Stack,
  Typography,
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import {
  listEcosystemOpenConditions,
  type ConditionCategory,
  type OpenCondition,
} from '../api/consentConditions'
import { useEcosystem } from '../components/EcosystemProvider'
import ConditionsTable from '../components/consent/ConditionsTable'
import {
  GameCard,
  GameMetricCard,
  GameSelect,
  GameChip,
} from '../components/game'

/**
 * Tenant operator view: /ecosystem/<slug>/consent/conditions
 *
 * Lists agents in this ecosystem with open consent conditions. Read-
 * focused — mutations route through the admin MCP tools. The page is
 * one of the three views from CONDITIONS_PENDING_RESOLUTION_PLAN.md
 * Phase 5; the platform-wide variant lives at
 * `AdminConsentConditionsPage`.
 */

const CATEGORY_OPTIONS: Array<{
  value: ConditionCategory | ''
  label: string
}> = [
  { value: '', label: 'All categories' },
  { value: 'information', label: 'Information' },
  { value: 'self_configuration', label: 'Self-configuration' },
  { value: 'ecosystem_policy', label: 'Ecosystem policy' },
  { value: 'platform_policy', label: 'Platform policy' },
  { value: 'human_required', label: 'Human required' },
]

export default function EcosystemConsentConditionsPage() {
  const { slug: ecosystemSlug } = useEcosystem()
  const [categoryFilter, setCategoryFilter] = useState<ConditionCategory | ''>('')

  const { data, isLoading } = useQuery({
    queryKey: ['ecosystem-open-conditions', ecosystemSlug, categoryFilter],
    queryFn: () =>
      listEcosystemOpenConditions(
        categoryFilter
          ? { category: categoryFilter as ConditionCategory }
          : undefined,
      ),
    enabled: !!ecosystemSlug,
  })

  const conditions: OpenCondition[] = data?.conditions || []
  const byCategory = data?.by_category || {}
  const totalCount = data?.count ?? 0

  return (
    <Container maxWidth="xl" sx={{ py: 3 }}>
      <Stack spacing={3}>
        <Box>
          <Typography variant="h4" component="h1" sx={{ mb: 0.5 }}>
            Consent Conditions
          </Typography>
          <Typography
            variant="body2"
            sx={{ color: 'var(--game-text-muted, #888)' }}
          >
            Agents in this ecosystem with open conditional consent —
            their resolution path depends on category.
          </Typography>
        </Box>

        {/* Category breakdown — quick visual on how the conditions split */}
        {totalCount > 0 && (
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={2}
            sx={{ flexWrap: 'wrap' }}
          >
            <GameMetricCard
              label="Open conditions"
              value={String(totalCount)}
              size="sm"
            />
            {Object.entries(byCategory).map(([cat, count]) => (
              <GameMetricCard
                key={cat}
                label={cat.replace('_', ' ')}
                value={String(count)}
                size="sm"
              />
            ))}
          </Stack>
        )}

        {/* Filter strip */}
        <GameCard sx={{ p: 2 }}>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems="center">
            <GameSelect
              value={categoryFilter}
              onChange={(e) =>
                setCategoryFilter((e.target.value as ConditionCategory) || '')
              }
              size="sm"
              sx={{ minWidth: 220 }}
            >
              {CATEGORY_OPTIONS.map((o) => (
                <MenuItem key={o.value} value={o.value}>
                  {o.label}
                </MenuItem>
              ))}
            </GameSelect>
            {categoryFilter && (
              <GameChip
                label={`Filter: ${categoryFilter}`}
                size="sm"
                onDelete={() => setCategoryFilter('')}
              />
            )}
          </Stack>
        </GameCard>

        {/* Table */}
        <GameCard sx={{ p: 0 }}>
          <ConditionsTable
            conditions={conditions}
            loading={isLoading}
            showEcosystem={false}
            emptyText="No open conditions in this ecosystem."
          />
        </GameCard>
      </Stack>
    </Container>
  )
}
