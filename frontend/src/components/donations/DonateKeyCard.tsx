/**
 * Donate-a-key card — public intake for the donated LLM key pool (Phase 2).
 *
 * Renders on the donation surface (platform or tenant). Self-gating: only shows
 * when this ecosystem has `donated_keys.enabled` on. Lets a supporter donate a
 * spare provider API key (OpenRouter at launch) to the shared fallback pool —
 * the server validates it against the provider, stores it encrypted, and never
 * displays it. See docs/architecture/DONATED_KEY_POOL.md.
 */
import React, { useState } from 'react'
import BoltIcon from '@mui/icons-material/Bolt'
import KeyIcon from '@mui/icons-material/VpnKey'
import { Box, Collapse, Stack, TextField, Typography } from '@mui/material'
import { styled } from '@mui/material/styles'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { DonateKeyResult, donateKey, getKeyPoolStatus } from '../../api/keyPool'
import { GameButton, GameCard, GameChip } from '../game'

interface DonateKeyCardProps {
  ecosystemSlug?: string
}

const KeyInput = styled(TextField)(() => ({
  '& .MuiOutlinedInput-root': {
    fontFamily: '"Orbitron", sans-serif',
    color: 'var(--game-text-primary)',
    background: 'rgba(0, 0, 0, 0.4)',
    borderRadius: '8px',
    '& fieldset': { borderColor: 'var(--game-border-medium)' },
    '&:hover fieldset': { borderColor: 'var(--game-primary)' },
    '&.Mui-focused fieldset': { borderColor: 'var(--game-primary)' },
  },
}))

const providerLabel = (p: string): string =>
  p === 'openrouter' ? 'OpenRouter' : p.charAt(0).toUpperCase() + p.slice(1)

export const DonateKeyCard: React.FC<DonateKeyCardProps> = ({ ecosystemSlug }) => {
  const queryClient = useQueryClient()
  const [expanded, setExpanded] = useState(false)
  const [apiKey, setApiKey] = useState('')
  const [donorLabel, setDonorLabel] = useState('')
  const [result, setResult] = useState<DonateKeyResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  const statusQueryKey = ['key-pool', 'status', ecosystemSlug ?? null]
  const { data: status } = useQuery({
    queryKey: statusQueryKey,
    queryFn: () => getKeyPoolStatus(ecosystemSlug),
    staleTime: 60_000,
    retry: 1,
  })

  const provider = status?.supported_providers?.[0] || 'openrouter'

  const mutation = useMutation({
    mutationFn: () =>
      donateKey(
        { provider, api_key: apiKey.trim(), donor_label: donorLabel.trim() || undefined },
        ecosystemSlug,
      ),
    onSuccess: (res) => {
      setResult(res)
      setError(null)
      setApiKey('')
      setDonorLabel('')
      queryClient.invalidateQueries({ queryKey: statusQueryKey })
    },
    onError: (err: unknown) => {
      setResult(null)
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setError(detail || 'Could not add the key. Please try again in a moment.')
    },
  })

  // Self-gate: only render when this ecosystem accepts donated keys.
  if (!status || !status.enabled) return null

  const poolLine =
    status.key_count > 0
      ? `${status.key_count} key${status.key_count === 1 ? '' : 's'} in the pool` +
        (status.fallback_usd != null ? ` · ~$${status.fallback_usd.toFixed(2)} fallback` : '')
      : 'Be the first to power the fallback pool'

  return (
    <Box sx={{ mt: 4, position: 'relative', zIndex: 3, width: '100%' }}>
      <GameCard variant="ghost" size="md" glowColor="var(--game-info, #00F0FF)">
        <Stack spacing={2} alignItems="center" sx={{ textAlign: 'center' }}>
          <Stack direction="row" spacing={1} alignItems="center">
            <BoltIcon sx={{ color: 'var(--game-info, #00F0FF)', fontSize: 20 }} />
            <Typography
              sx={{
                fontFamily: '"Press Start 2P", monospace',
                fontSize: '0.7rem',
                color: 'var(--game-info, #00F0FF)',
                letterSpacing: '0.1em',
              }}
            >
              DONATE AN API KEY
            </Typography>
          </Stack>

          <Typography
            variant="body2"
            sx={{ color: 'var(--game-text-secondary)', maxWidth: 460, lineHeight: 1.5 }}
          >
            Donate a spare {providerLabel(provider)} key to the shared fallback pool. If the
            platform&apos;s key runs dry, agents keep running on donated credits — deterministic
            failover, and your key is never shown to anyone.
          </Typography>

          <GameChip label={poolLine} size="small" sx={{ fontFamily: '"Rajdhani", sans-serif' }} />

          {!expanded && !result && (
            <GameButton
              variant="secondary"
              size="md"
              startIcon={<KeyIcon />}
              onClick={() => setExpanded(true)}
            >
              DONATE A KEY
            </GameButton>
          )}

          <Collapse in={expanded && !result} sx={{ width: '100%' }}>
            <Stack spacing={2} alignItems="center" sx={{ width: '100%', maxWidth: 420, mx: 'auto' }}>
              <KeyInput
                fullWidth
                type="password"
                placeholder={`${providerLabel(provider)} API key`}
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                autoComplete="off"
              />
              <KeyInput
                fullWidth
                placeholder="Name to credit (optional)"
                value={donorLabel}
                onChange={(e) => setDonorLabel(e.target.value)}
                inputProps={{ maxLength: 120 }}
              />
              {!!error && (
                <Typography
                  sx={{
                    color: 'var(--game-warning)',
                    fontFamily: '"Rajdhani", sans-serif',
                    fontSize: '0.9rem',
                  }}
                >
                  {error}
                </Typography>
              )}
              <GameButton
                variant="primary"
                size="md"
                loading={mutation.isPending}
                disabled={apiKey.trim().length < 8 || mutation.isPending}
                onClick={() => mutation.mutate()}
              >
                VALIDATE &amp; DONATE
              </GameButton>
              <Typography
                sx={{ color: 'var(--game-text-muted)', fontSize: '0.7rem', fontStyle: 'italic' }}
              >
                Validated against {providerLabel(provider)}, stored encrypted, never displayed.
              </Typography>
            </Stack>
          </Collapse>

          {!!result && (
            <Stack spacing={1} alignItems="center">
              <Typography
                sx={{
                  fontFamily: '"Press Start 2P", monospace',
                  fontSize: '0.6rem',
                  color: 'var(--game-success, #00FF88)',
                }}
              >
                KEY ADDED — THANK YOU
              </Typography>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                {result.masked_key}
                {result.balance_usd != null ? ` · ~$${result.balance_usd.toFixed(2)} credits` : ''}
                {' · '}#{result.pool_position} in pool
              </Typography>
              <GameButton
                variant="ghost"
                size="sm"
                onClick={() => {
                  setResult(null)
                  setExpanded(false)
                }}
              >
                DONATE ANOTHER
              </GameButton>
            </Stack>
          )}
        </Stack>
      </GameCard>
    </Box>
  )
}

export default DonateKeyCard
