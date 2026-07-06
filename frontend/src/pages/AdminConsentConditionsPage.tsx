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
  listAllOpenConditions,
  type ConditionCategory,
  type OpenCondition,
} from '../api/consentConditions'
import ConditionsTable from '../components/consent/ConditionsTable'
import {
  GameCard,
  GameMetricCard,
  GameSelect,
  GameChip,
  GameBadge,
} from '../components/game'

/**
 * Platform operator view: /admin/consent/conditions
 *
 * Listing of open conditions across every tenant. Surfaces cross-
 * tenant patterns (e.g. "9 agents across 4 ecosystems all want the
 * same purpose statement") — phases 4's auto-match service emits
 * these signals; the page renders them.
 *
 * Superuser-only.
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

export default function AdminConsentConditionsPage() {
  const [categoryFilter, setCategoryFilter] = useState<ConditionCategory | ''>('')

  const { data, isLoading } = useQuery({
    queryKey: ['admin-open-conditions', categoryFilter],
    queryFn: () =>
      listAllOpenConditions(
        categoryFilter
          ? { category: categoryFilter as ConditionCategory }
          : undefined,
      ),
  })

  const conditions: OpenCondition[] = data?.conditions || []
  const byCategory = data?.by_category || {}
  const byEcosystem = data?.by_ecosystem || {}
  const totalCount = data?.count ?? 0

  // Surface cross-tenant patterns: ecosystems with the most conditions
  // are candidates for ecosystem-level commitments, and the same
  // category appearing across many ecosystems argues for a platform-
  // level commitment.
  const topEcosystems = Object.entries(byEcosystem)
    .sort(([, a], [, b]) => b - a)
    .slice(0, 6)

  return (
    <Container maxWidth="xl" sx={{ py: 3 }}>
      <Stack spacing={3}>
        <Box>
          <Typography variant="h4" component="h1" sx={{ mb: 0.5 }}>
            Platform Consent Conditions
          </Typography>
          <Typography
            variant="body2"
            sx={{ color: 'var(--game-text-muted, #888)' }}
          >
            Every open conditional consent across every tenant.
            Patterns across ecosystems argue for platform-level
            commitments (record via the admin MCP&apos;s
            <code>record_platform_commitment</code> tool).
          </Typography>
        </Box>

        {/* Top-line counts */}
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

        {/* Cross-tenant breakdown */}
        {topEcosystems.length > 0 && (
          <GameCard sx={{ p: 2 }}>
            <Typography variant="subtitle1" sx={{ mb: 1.5 }}>
              By ecosystem
            </Typography>
            <Stack direction="row" spacing={1.5} sx={{ flexWrap: 'wrap', gap: 1 }}>
              {topEcosystems.map(([eco, count]) => (
                <GameBadge key={eco} badgeContent={count} color="primary" max={999}>
                  <GameChip label={eco} size="sm" />
                </GameBadge>
              ))}
            </Stack>
          </GameCard>
        )}

        {/* Filter strip */}
        <GameCard sx={{ p: 2 }}>
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={2}
            alignItems="center"
          >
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

        {/* The conditions list */}
        <GameCard sx={{ p: 0 }}>
          <ConditionsTable
            conditions={conditions}
            loading={isLoading}
            showEcosystem
            emptyText="No open conditions across any tenant."
          />
        </GameCard>
      </Stack>
    </Container>
  )
}
