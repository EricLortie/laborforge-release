import React, { useMemo, useState } from 'react'
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Card,
  CardContent,
  Divider,
  FormControl,
  Grid,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  TextField,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api'
import { ModelCardGrid } from '../models/ModelCardGrid'
import ModelDetailDrawer from './ModelDetailDrawer'
import { GameChip } from '../game'

type ScopeType = 'platform' | 'ecosystem' | 'agent'

interface ModelCatalogPanelProps {
  scope: ScopeType
  ecosystemId: number
  isSuperuser: boolean
}

interface ModelCatalogSummary {
  scope: 'platform' | 'ecosystem'
  ecosystem_id: number | null
  total_models: number
  priced_models: number
  missing_pricing_models: number
  stale_verified_models: number
  last_verified_cutoff_days: number
}

interface ModelCatalogRow {
  provider: string
  model_name: string
  display_name: string | null
  is_available: boolean
  is_deprecated: boolean
  is_beta: boolean
  context_window: number | null
  max_output_tokens: number | null
  capabilities: string[]
  input_types: string[]
  output_types: string[]
  pricing: {
    input_per_1m: number | null
    output_per_1m: number | null
    currency: string
  }
  last_verified: string | null
  verified_by: string | null
  availability?: {
    is_available: boolean
    last_seen_at: string | null
    last_discovered_at: string | null
    source: string | null
    last_error: string | null
  }
}

interface ModelCatalogCapabilityOption {
  key: string
  label: string
  group?: string | null
  description?: string | null
  count?: number | null
}

interface ModelCatalogFiltersResponse {
  providers: string[]
  capabilities: ModelCatalogCapabilityOption[]
}

export default function ModelCatalogPanel(props: ModelCatalogPanelProps) {
  const { scope, ecosystemId, isSuperuser } = props

  // Monitoring currently supports platform/ecosystem scopes for most reporting.
  const effectiveScope: 'platform' | 'ecosystem' = useMemo(() => {
    if (scope === 'platform' && isSuperuser) return 'platform'
    return 'ecosystem'
  }, [scope, isSuperuser])

  const [providers, setProviders] = useState<string[]>([])
  const [q, setQ] = useState<string>('')
  const [capabilities, setCapabilities] = useState<ModelCatalogCapabilityOption[]>([])
  const [hasPricing, setHasPricing] = useState<'all' | 'yes' | 'no'>('all')
  const [includeUnavailable, setIncludeUnavailable] = useState<boolean>(false)
  const [sort, setSort] = useState<'name_asc' | 'name_desc' | 'price_asc' | 'price_desc'>('price_desc')
  const [selected, setSelected] = useState<{ provider: string; model_name: string } | null>(null)

  const summaryQuery = useQuery({
    queryKey: ['modelCatalogSummary', effectiveScope, ecosystemId],
    queryFn: async () => {
      const res = await api.get<ModelCatalogSummary>('/api/model-catalog/summary', {
        params: {
          scope: effectiveScope,
          ecosystem_id: effectiveScope === 'ecosystem' ? ecosystemId : undefined,
        },
      })
      return res.data
    },
    staleTime: 10_000,
  })

  const filtersQuery = useQuery({
    queryKey: ['modelCatalogFilters', effectiveScope, ecosystemId, includeUnavailable],
    queryFn: async () => {
      const res = await api.get<ModelCatalogFiltersResponse>('/api/model-catalog/filters', {
        params: {
          scope: effectiveScope,
          ecosystem_id: effectiveScope === 'ecosystem' ? ecosystemId : undefined,
          include_unavailable: includeUnavailable || undefined,
        },
      })
      return res.data
    },
    staleTime: 30_000,
  })

  const modelsQuery = useQuery({
    queryKey: [
      'modelCatalogModels',
      effectiveScope,
      ecosystemId,
      providers.join(','),
      q,
      capabilities.map((c) => c.key).join(','),
      hasPricing,
      includeUnavailable,
      sort,
    ],
    queryFn: async () => {
      const res = await api.get<{ items: ModelCatalogRow[]; total: number }>('/api/model-catalog/models', {
        params: {
          scope: effectiveScope,
          ecosystem_id: effectiveScope === 'ecosystem' ? ecosystemId : undefined,
          providers: providers.length ? providers.join(',') : undefined,
          q: q || undefined,
          capabilities: capabilities.length ? capabilities.map((c) => c.key).join(',') : undefined,
          has_pricing: hasPricing === 'all' ? undefined : hasPricing === 'yes',
          include_unavailable: includeUnavailable || undefined,
          sort,
          limit: 200,
          offset: 0,
        },
      })
      return res.data
    },
    staleTime: 10_000,
  })

  const summary = summaryQuery.data
  const rows = modelsQuery.data?.items ?? []
  const providerOptions = filtersQuery.data?.providers ?? []
  const capabilityOptions = filtersQuery.data?.capabilities ?? []

  return (
    <Box>
      <Card sx={{ mb: 2 }}>
        <CardContent>
          <Typography variant="h6">Model catalog</Typography>
          <Typography variant="body2" color="text.secondary">
            Canonical model metadata (catalog) with availability (snapshots) and pricing coverage.
          </Typography>
        </CardContent>
      </Card>

      {(summaryQuery.isError || modelsQuery.isError) && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to load model catalog. Check API logs for details.
        </Alert>
      )}

      <Grid container spacing={2} sx={{ mb: 2 }}>
        <Grid item xs={12} md={3}>
          <Card>
            <CardContent>
              <Typography variant="caption" color="text.secondary">
                Total models
              </Typography>
              <Typography variant="h5">{summary?.total_models ?? '—'}</Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={12} md={3}>
          <Card>
            <CardContent>
              <Typography variant="caption" color="text.secondary">
                Priced
              </Typography>
              <Typography variant="h5">{summary?.priced_models ?? '—'}</Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={12} md={3}>
          <Card>
            <CardContent>
              <Typography variant="caption" color="text.secondary">
                Missing pricing
              </Typography>
              <Typography variant="h5">{summary?.missing_pricing_models ?? '—'}</Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={12} md={3}>
          <Card>
            <CardContent>
              <Typography variant="caption" color="text.secondary">
                Stale verification
              </Typography>
              <Typography variant="h5">{summary?.stale_verified_models ?? '—'}</Typography>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      <Paper sx={{ p: 2, mb: 2 }}>
        <Grid container spacing={2}>
          <Grid item xs={12} md={3}>
            <TextField
              size="small"
              fullWidth
              label="Search"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Model name, display name, or capability (e.g. vision)"
            />
          </Grid>
          <Grid item xs={12} md={3}>
            <Autocomplete
              multiple
              size="small"
              options={providerOptions}
              value={providers}
              onChange={(_, value) => setProviders(value)}
              loading={filtersQuery.isLoading}
              renderInput={(params) => (
                <TextField
                  {...params}
                  label="Providers"
                  placeholder="All providers"
                />
              )}
            />
          </Grid>
          <Grid item xs={12} md={4}>
            <Autocomplete
              multiple
              size="small"
              options={capabilityOptions}
              value={capabilities}
              onChange={(_, value) => setCapabilities(value)}
              loading={filtersQuery.isLoading}
              groupBy={(o) => (o.group ? String(o.group) : 'Other')}
              isOptionEqualToValue={(o, v) => o.key === v.key}
              getOptionLabel={(o) => o.label}
              renderOption={(props, option) => (
                <Box component="li" {...props} sx={{ display: 'flex', justifyContent: 'space-between', gap: 2 }}>
                  <Box sx={{ minWidth: 0 }}>
                    <Typography variant="body2" noWrap>
                      {option.label}
                    </Typography>
                    {option.description && (
                      <Typography variant="caption" color="text.secondary" noWrap>
                        {option.description}
                      </Typography>
                    )}
                  </Box>
                  {typeof option.count === 'number' && (
                    <GameChip size="small" label={option.count} />
                  )}
                </Box>
              )}
              renderInput={(params) => (
                <TextField
                  {...params}
                  label="Capabilities"
                  placeholder="Any capability"
                  helperText="Matches any selected capability"
                />
              )}
            />
          </Grid>
          <Grid item xs={12} md={2}>
            <FormControl fullWidth size="small">
              <InputLabel>Pricing</InputLabel>
              <Select
                value={hasPricing}
                label="Pricing"
                onChange={(e) => setHasPricing(e.target.value as any)}
              >
                <MenuItem value="all">All</MenuItem>
                <MenuItem value="yes">Has pricing</MenuItem>
                <MenuItem value="no">Missing pricing</MenuItem>
              </Select>
            </FormControl>
          </Grid>
          <Grid item xs={12} md={2}>
            <FormControl fullWidth size="small">
              <InputLabel>Availability</InputLabel>
              <Select
                value={includeUnavailable ? 'all' : 'available'}
                label="Availability"
                onChange={(e) => setIncludeUnavailable(e.target.value === 'all')}
              >
                <MenuItem value="available">Available only</MenuItem>
                <MenuItem value="all">Include unavailable</MenuItem>
              </Select>
            </FormControl>
          </Grid>
          <Grid item xs={12} md={2}>
            <FormControl fullWidth size="small">
              <InputLabel>Sort</InputLabel>
              <Select
                value={sort}
                label="Sort"
                onChange={(e) => setSort(e.target.value as any)}
              >
                <MenuItem value="price_desc">Price (high → low)</MenuItem>
                <MenuItem value="price_asc">Price (low → high)</MenuItem>
                <MenuItem value="name_asc">Name (A → Z)</MenuItem>
                <MenuItem value="name_desc">Name (Z → A)</MenuItem>
              </Select>
            </FormControl>
          </Grid>
        </Grid>
      </Paper>

      <Paper sx={{ p: 2 }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 1.5 }}>
          <Typography variant="subtitle1">Models</Typography>
          <GameChip label={`${rows.length} shown`} size="small" />
        </Box>
        <Divider sx={{ mb: 2 }} />

        {summaryQuery.isLoading || modelsQuery.isLoading ? (
          <Typography variant="body2" color="text.secondary">
            Loading...
          </Typography>
        ) : rows.length === 0 ? (
          <Typography variant="body2" color="text.secondary">
            No models match the current filters.
          </Typography>
        ) : (
          <ModelCardGrid
            items={rows.map((m) => {
              const priced = m.pricing?.input_per_1m != null || m.pricing?.output_per_1m != null
              const badges = [
                { label: priced ? 'Priced' : 'Pricing missing', color: priced ? 'success' : 'warning' },
                ...(m.is_deprecated ? [{ label: 'Deprecated', color: 'warning' as const }] : []),
                ...(m.is_beta ? [{ label: 'Beta', color: 'default' as const, variant: 'outlined' as const }] : []),
              ]

              const metaParts: string[] = []
              if (m.context_window != null) metaParts.push(`Context: ${m.context_window}`)
              if (m.max_output_tokens != null) metaParts.push(`Max output: ${m.max_output_tokens}`)
              if (m.last_verified) metaParts.push(`Last verified: ${m.last_verified}`)

              return {
                key: `${m.provider}:${m.model_name}`,
                title: m.display_name || m.model_name,
                subtitle: `${m.provider}/${m.model_name}`,
                badges,
                capabilities: m.capabilities || [],
                ioTypes: { input: m.input_types || [], output: m.output_types || [] },
                metaText: metaParts.length ? metaParts.join(' | ') : undefined,
                onClick: () => setSelected({ provider: m.provider, model_name: m.model_name }),
              }
            })}
          />
        )}

        <Box sx={{ mt: 2, display: 'flex', justifyContent: 'flex-end' }}>
          <Button
            variant="outlined"
            size="small"
            onClick={() => {
              setProviders([])
              setQ('')
              setCapabilities([])
              setHasPricing('all')
              setIncludeUnavailable(false)
            }}
            disabled={modelsQuery.isLoading}
          >
            Clear filters
          </Button>
        </Box>
      </Paper>

      <ModelDetailDrawer
        open={!!selected}
        onClose={() => setSelected(null)}
        provider={selected?.provider || ''}
        modelName={selected?.model_name || ''}
        scope={effectiveScope}
        ecosystemId={ecosystemId}
      />
    </Box>
  )
}

