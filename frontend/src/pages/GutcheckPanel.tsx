/**
 * Gutcheck Panel — run a curated panel of Instincts against one target and see
 * a panel of verdicts.
 *
 * Authenticated, ecosystem-scoped tool. Discovers the instincts + profiles the
 * ecosystem can use (GET /api/instincts) and runs a gutcheck
 * (POST /api/instincts/gutcheck). Selection precedence mirrors the backend:
 * explicitly-picked instincts win over a profile; with neither, the ecosystem's
 * default profile is used.
 *
 * See docs/architecture/INSTINCT_GUTCHECK.md.
 */
import React, { useMemo, useState } from 'react'
import { Box, Stack } from '@mui/material'
import { useQuery, useMutation } from '@tanstack/react-query'

import {
  GameButton,
  GameCard,
  GameChip,
  GamePanel,
  GameSelect,
  GameStatusDot,
  GameBadge,
  GameTextArea,
} from '../components/game'
import { useEcosystem } from '../components/EcosystemProvider'
import {
  getAvailableInstincts,
  runGutcheck,
  type AvailableInstincts,
  type GutcheckResult,
  type GutcheckVerdict,
} from '../api/instincts'

const labelStyle: React.CSSProperties = {
  color: 'var(--game-text-muted)',
  fontSize: '0.75rem',
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  fontWeight: 600,
}

function VerdictCard({ verdict }: { verdict: GutcheckVerdict }) {
  const tone = verdict.ok ? 'success' : 'error'
  return (
    <GameCard variant="outlined" size="sm" glowIntensity="subtle">
      <Stack spacing={1}>
        <Stack direction="row" alignItems="center" spacing={1}>
          <GameStatusDot tone={tone} label={verdict.ok ? 'ok' : 'failed'} />
          <Box sx={{ fontWeight: 700, color: 'var(--game-text-primary)' }}>
            {verdict.slug}
          </Box>
          {verdict.kind ? (
            <GameChip variant="soft" color="info" size="sm" label={verdict.kind} />
          ) : null}
          <Box sx={{ flex: 1 }} />
          {verdict.cached ? (
            <GameChip variant="outlined" color="secondary" size="sm" label="cached" />
          ) : null}
          {typeof verdict.latency_ms === 'number' ? (
            <Box sx={{ color: 'var(--game-text-muted)', fontSize: '0.75rem' }}>
              {verdict.latency_ms}ms
            </Box>
          ) : null}
        </Stack>

        {verdict.ok ? (
          <Box
            component="pre"
            sx={{
              margin: 0,
              padding: '8px 10px',
              borderRadius: '6px',
              background: 'var(--game-surface-darker, rgba(0,0,0,0.25))',
              color: 'var(--game-text-primary)',
              fontSize: '0.8rem',
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-word',
              overflowX: 'auto',
            }}
          >
            {JSON.stringify(verdict.output ?? {}, null, 2)}
          </Box>
        ) : (
          <Box sx={{ color: 'var(--game-danger)', fontSize: '0.85rem' }}>
            {verdict.error || 'failed'}
          </Box>
        )}
      </Stack>
    </GameCard>
  )
}

export default function GutcheckPanel() {
  const ecosystem = useEcosystem()
  const ecosystemId = ecosystem.id

  const [target, setTarget] = useState('')
  const [profile, setProfile] = useState('') // '' = use ecosystem default
  const [selected, setSelected] = useState<string[]>([])

  const availableQuery = useQuery<AvailableInstincts>({
    queryKey: ['instincts', ecosystemId],
    queryFn: getAvailableInstincts,
    enabled: !!ecosystemId,
    staleTime: 60000,
  })

  const mutation = useMutation<GutcheckResult, any>({
    mutationFn: () =>
      runGutcheck({
        target,
        // Explicit instincts win over a profile (matches the backend).
        instincts: selected.length > 0 ? selected : undefined,
        profile: selected.length === 0 && profile ? profile : undefined,
      }),
  })

  const available = availableQuery.data
  const profileOptions = useMemo(() => {
    const opts = [
      {
        value: '',
        label: available?.default_profile
          ? `Default (${available.default_profile})`
          : 'Default profile',
      },
    ]
    for (const p of available?.profiles ?? []) {
      opts.push({ value: p, label: p })
    }
    return opts
  }, [available])

  const toggleInstinct = (slug: string) => {
    setSelected((prev) =>
      prev.includes(slug) ? prev.filter((s) => s !== slug) : [...prev, slug],
    )
  }

  const canRun = !!ecosystemId && target.trim().length > 0 && !mutation.isPending
  const result = mutation.data
  const mutationError =
    mutation.error?.response?.data?.detail || (mutation.error ? 'Gutcheck failed' : null)

  return (
    <Box sx={{ maxWidth: 900, margin: '0 auto', padding: '16px' }}>
      <GamePanel
        variant="default"
        title="Gutcheck"
        subtitle={`Run a curated panel of instincts against one target — ${ecosystem.name}`}
      >
        <Stack spacing={2}>
          {/* Target */}
          <Box>
            <Box sx={labelStyle}>Target</Box>
            <GameTextArea
              placeholder="The draft, decision, output, or policy to gut-check…"
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              minRows={4}
              maxRows={12}
              fullWidth
            />
          </Box>

          {/* Profile */}
          <Box sx={{ maxWidth: 320 }}>
            <Box sx={labelStyle}>Profile</Box>
            <GameSelect
              value={profile}
              options={profileOptions}
              onChange={setProfile}
              disabled={selected.length > 0}
              fullWidth
              ariaLabel="Gutcheck profile"
              helperText={
                selected.length > 0 ? 'Ignored while instincts are picked below' : undefined
              }
            />
          </Box>

          {/* Explicit instinct selection */}
          <Box>
            <Box sx={labelStyle}>
              Or pick instincts {selected.length > 0 ? `(${selected.length})` : ''}
            </Box>
            {availableQuery.isLoading ? (
              <Box sx={{ color: 'var(--game-text-muted)' }}>Loading instincts…</Box>
            ) : availableQuery.isError ? (
              <Box sx={{ color: 'var(--game-danger)' }}>Could not load instincts.</Box>
            ) : (available?.instincts.length ?? 0) === 0 ? (
              <Box sx={{ color: 'var(--game-text-muted)' }}>
                No instincts available to this ecosystem.
              </Box>
            ) : (
              <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
                {available!.instincts.map((inst) => {
                  const on = selected.includes(inst.slug)
                  return (
                    <GameChip
                      key={inst.slug}
                      variant={on ? 'filled' : 'outlined'}
                      color={on ? 'primary' : 'default'}
                      size="md"
                      onClick={() => toggleInstinct(inst.slug)}
                      title={inst.description || inst.kind || inst.slug}
                      label={inst.slug}
                    />
                  )
                })}
              </Stack>
            )}
          </Box>

          {/* Run */}
          <Box>
            <GameButton
              variant="primary"
              onClick={() => mutation.mutate()}
              disabled={!canRun}
              loading={mutation.isPending}
              data-testid="gutcheck-run"
            >
              Run gutcheck
            </GameButton>
          </Box>

          {mutationError ? (
            <Box sx={{ color: 'var(--game-danger)' }}>{mutationError}</Box>
          ) : null}
        </Stack>
      </GamePanel>

      {/* Results */}
      {result ? (
        <Box sx={{ marginTop: 2 }}>
          <GamePanel variant="elevated" title="Verdicts">
            <Stack spacing={1.5}>
              {/* Summary */}
              <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
                <GameBadge variant="soft" severity="info">
                  ran {result.ran}
                </GameBadge>
                {result.cached > 0 ? (
                  <GameBadge variant="soft" severity="neutral">
                    cached {result.cached}
                  </GameBadge>
                ) : null}
                {result.profile ? (
                  <GameBadge variant="soft" severity="primary">
                    profile: {result.profile}
                  </GameBadge>
                ) : null}
                <Box sx={{ color: 'var(--game-text-muted)', fontSize: '0.8rem' }}>
                  {result.available_count} available
                </Box>
              </Stack>

              {result.error ? (
                <Box sx={{ color: 'var(--game-danger)' }}>{result.error}</Box>
              ) : null}

              {/* Verdict cards */}
              {result.verdicts.map((v) => (
                <VerdictCard key={v.slug} verdict={v} />
              ))}

              {/* Skipped */}
              {result.skipped.length > 0 ? (
                <Box>
                  <Box sx={labelStyle}>Skipped</Box>
                  <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
                    {result.skipped.map((s) => (
                      <GameChip
                        key={s.slug}
                        variant="outlined"
                        color="warning"
                        size="sm"
                        label={`${s.slug}: ${s.reason}`}
                      />
                    ))}
                  </Stack>
                </Box>
              ) : null}
            </Stack>
          </GamePanel>
        </Box>
      ) : null}
    </Box>
  )
}
