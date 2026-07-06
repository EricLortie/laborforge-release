import React from 'react'
import CloseIcon from '@mui/icons-material/Close'
import {
  Box,
  Divider,
  Drawer,
  IconButton,
  Link,
  Stack,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api'
import { GameChip } from '../game'

type CatalogScope = 'platform' | 'ecosystem'

interface ModelDetailDrawerProps {
  open: boolean
  onClose: () => void
  provider: string
  modelName: string
  scope: CatalogScope
  ecosystemId: number
}

interface ModelDetail {
  provider: string
  model_name: string
  model_id: string | null
  display_name: string | null
  description: string | null
  is_available: boolean
  is_deprecated: boolean
  is_beta: boolean
  is_preview: boolean
  context_window: number | null
  max_output_tokens: number | null
  pricing: Record<string, any>
  currency: string | null
  data_source: string | null
  verification_url: string | null
  verification_method: string | null
  last_verified: string | null
  verified_by: string | null
  confidence_score: number | null
  capabilities: string[]
  availability?: Record<string, any>
}

export default function ModelDetailDrawer(props: ModelDetailDrawerProps) {
  const { open, onClose, provider, modelName, scope, ecosystemId } = props

  const enabled = open && !!provider && !!modelName

  const detailQuery = useQuery({
    queryKey: ['modelCatalogDetail', scope, ecosystemId, provider, modelName],
    enabled,
    queryFn: async () => {
      const res = await api.get<ModelDetail>(`/api/model-catalog/models/${encodeURIComponent(provider)}/${encodeURIComponent(modelName)}`, {
        params: {
          scope,
          ecosystem_id: scope === 'ecosystem' ? ecosystemId : undefined,
        },
      })
      return res.data
    },
  })

  const historyQuery = useQuery({
    queryKey: ['modelCatalogHistory', provider, modelName],
    enabled,
    queryFn: async () => {
      const res = await api.get<{ items: any[] }>(
        `/api/model-catalog/models/${encodeURIComponent(provider)}/${encodeURIComponent(modelName)}/history`
      )
      return res.data
    },
  })

  const m = detailQuery.data
  const historyItems = historyQuery.data?.items ?? []

  const pricingSummary = (() => {
    if (!m) return '—'
    const input = m.pricing?.input_per_1m ?? null
    const output = m.pricing?.output_per_1m ?? null
    const currency = m.pricing?.currency ?? m.currency ?? 'USD'
    const hasAny = input != null || output != null
    if (!hasAny) return 'Pricing missing'
    return `Input: ${input ?? '—'} / 1M, Output: ${output ?? '—'} / 1M (${currency})`
  })()

  return (
    <Drawer
      anchor="right"
      open={open}
      onClose={onClose}
      PaperProps={{
        sx: {
          width: { xs: '100%', sm: 520 },
          p: 2,
        },
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 2 }}>
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="h6" noWrap>
            {m?.display_name || modelName}
          </Typography>
          <Typography variant="body2" color="text.secondary" noWrap>
            {provider}/{modelName}
          </Typography>
        </Box>
        <IconButton onClick={onClose} size="small">
          <CloseIcon />
        </IconButton>
      </Box>

      <Divider sx={{ my: 2 }} />

      {detailQuery.isLoading ? (
        <Typography variant="body2" color="text.secondary">
          Loading model details...
        </Typography>
      ) : !m ? (
        <Typography variant="body2" color="text.secondary">
          No model detail available.
        </Typography>
      ) : (
        <Stack spacing={2}>
          <Box>
            <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
              <GameChip label={m.is_available ? 'Available' : 'Unavailable'} size="small" color={m.is_available ? 'success' : 'default'} />
              {m.is_deprecated && <GameChip label="Deprecated" size="small" color="warning" />}
              {m.is_beta && <GameChip label="Beta" size="small" />}
              {m.is_preview && <GameChip label="Preview" size="small" />}
            </Stack>
          </Box>

          {m.description && (
            <Box>
              <Typography variant="subtitle2">Description</Typography>
              <Typography variant="body2" color="text.secondary">
                {m.description}
              </Typography>
            </Box>
          )}

          <Box>
            <Typography variant="subtitle2">Pricing</Typography>
            <Typography variant="body2" color="text.secondary" sx={{ fontFamily: 'monospace' }}>
              {pricingSummary}
            </Typography>
          </Box>

          <Box>
            <Typography variant="subtitle2">Limits</Typography>
            <Typography variant="body2" color="text.secondary">
              Context: {m.context_window ?? '—'} | Max output: {m.max_output_tokens ?? '—'}
            </Typography>
          </Box>

          <Box>
            <Typography variant="subtitle2">Capabilities</Typography>
            <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
              {(m.capabilities ?? []).slice(0, 24).map((c) => (
                <GameChip key={c} label={c} size="small" variant="outlined" />
              ))}
              {(m.capabilities ?? []).length === 0 && (
                <Typography variant="body2" color="text.secondary">
                  None recorded
                </Typography>
              )}
            </Stack>
          </Box>

          <Box>
            <Typography variant="subtitle2">Provenance</Typography>
            <Typography variant="body2" color="text.secondary">
              Source: {m.data_source ?? '—'} | Verified by: {m.verified_by ?? '—'} | Last verified: {m.last_verified ?? '—'}
            </Typography>
            {m.verification_url && (
              <Typography variant="body2" sx={{ mt: 0.5 }}>
                <Link href={m.verification_url} target="_blank" rel="noopener noreferrer">
                  Verification URL
                </Link>
              </Typography>
            )}
          </Box>

          <Box>
            <Typography variant="subtitle2">Change history</Typography>
            {historyQuery.isLoading ? (
              <Typography variant="body2" color="text.secondary">
                Loading history...
              </Typography>
            ) : historyItems.length === 0 ? (
              <Typography variant="body2" color="text.secondary">
                No recorded changes.
              </Typography>
            ) : (
              <Stack spacing={1}>
                {historyItems.slice(0, 20).map((h, idx) => (
                  <Box key={idx} sx={{ display: 'grid', gap: 0.25 }}>
                    <Typography variant="body2" sx={{ fontWeight: 600 }}>
                      {h.field_name}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      {h.changed_at} | {h.data_source || 'unknown'} | {h.changed_by || 'unknown'}
                    </Typography>
                  </Box>
                ))}
              </Stack>
            )}
          </Box>
        </Stack>
      )}
    </Drawer>
  )
}

