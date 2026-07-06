/**
 * Donated Key Pool settings tab — per-ecosystem toggle (cascading config) +
 * pool management.
 *
 * Toggle resolves ecosystem → admin (platform) → default-enabled; toggling sets
 * an explicit override, reset clears it back to inherited. Governs BOTH whether
 * the donate page accepts keys and whether this ecosystem's inference falls back
 * to the pool. The table below manages the donated keys themselves (re-test,
 * revoke, reactivate) — never showing the plaintext key.
 */
import React, { useEffect, useState } from 'react'
import BlockIcon from '@mui/icons-material/Block'
import RefreshIcon from '@mui/icons-material/Refresh'
import ReplayIcon from '@mui/icons-material/Replay'
import RestoreIcon from '@mui/icons-material/Restore'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  FormControlLabel,
  IconButton,
  Paper,
  Stack,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  Tooltip,
  Typography,
} from '@mui/material'

import {
  getDonatedKeysConfig,
  listDonatedPoolKeys,
  reactivateDonatedPoolKey,
  resetDonatedKeysConfig,
  retestDonatedPoolKey,
  revokeDonatedPoolKey,
  updateDonatedKeysConfig,
  type DonatedKeysConfig,
  type DonatedPoolKey,
} from '../../api'
import { DiscoveryPageHeader } from '../common'
import { useEcosystem } from '../EcosystemProvider'
import { GameChip } from '../game'

export default function DonatedKeysSettingsTab() {
  const { slug } = useEcosystem()
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [config, setConfig] = useState<DonatedKeysConfig | null>(null)
  const [keys, setKeys] = useState<DonatedPoolKey[]>([])
  const [keysLoading, setKeysLoading] = useState(false)
  const [actingId, setActingId] = useState<number | null>(null)

  const load = async () => {
    try {
      setLoading(true)
      setError(null)
      setConfig(await getDonatedKeysConfig())
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to load donated-key settings')
    } finally {
      setLoading(false)
    }
  }

  const loadKeys = async () => {
    try {
      setKeysLoading(true)
      setKeys(await listDonatedPoolKeys())
    } catch {
      // Non-fatal — the table just stays empty.
    } finally {
      setKeysLoading(false)
    }
  }

  useEffect(() => {
    load()
    loadKeys()
  }, [slug])

  const handleToggle = async (enabled: boolean) => {
    try {
      setSaving(true)
      setError(null)
      setSuccess(null)
      setConfig(await updateDonatedKeysConfig(enabled))
      setSuccess(
        enabled
          ? 'Donated keys enabled for this ecosystem.'
          : 'Donated keys disabled for this ecosystem.',
      )
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to update donated-key settings')
    } finally {
      setSaving(false)
    }
  }

  const handleReset = async () => {
    try {
      setSaving(true)
      setError(null)
      setSuccess(null)
      setConfig(await resetDonatedKeysConfig())
      setSuccess('Reset to the platform default.')
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to reset donated-key settings')
    } finally {
      setSaving(false)
    }
  }

  const runAction = async (
    poolId: number,
    action: (id: number) => Promise<DonatedPoolKey>,
    label: string,
  ) => {
    try {
      setActingId(poolId)
      setError(null)
      setSuccess(null)
      const updated = await action(poolId)
      setKeys((prev) => prev.map((k) => (k.id === poolId ? updated : k)))
      setSuccess(label)
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Action failed')
    } finally {
      setActingId(null)
    }
  }

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', py: 8 }}>
        <CircularProgress />
      </Box>
    )
  }

  const enabled = Boolean(config?.enabled)
  const inherited = Boolean(config?.inherited)
  const defaultEnabled = Boolean(config?.default_enabled)

  return (
    <Box sx={{ p: 3, maxWidth: 980, mx: 'auto' }}>
      <DiscoveryPageHeader
        title="Donated Key Pool"
        description="Let supporters donate spare LLM provider API keys (e.g. OpenRouter) into a shared fallback pool. When this ecosystem's primary key fails, agents keep running on donated credits — deterministic failover, no LLM in the recovery loop."
        size="sm"
        marginBottom={2}
      />

      {error && (
        <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      {success && (
        <Alert severity="success" sx={{ mb: 2 }} onClose={() => setSuccess(null)}>
          {success}
        </Alert>
      )}
      {inherited && (
        <Alert severity="info" sx={{ mb: 2 }}>
          Inheriting the platform default ({defaultEnabled ? 'enabled' : 'disabled'}). Toggle below to
          set an explicit override for this ecosystem.
        </Alert>
      )}

      <Paper sx={{ p: 3 }}>
        <Stack spacing={2}>
          <FormControlLabel
            control={
              <Switch
                checked={enabled}
                disabled={saving}
                onChange={(e) => handleToggle(e.target.checked)}
              />
            }
            label={
              <Box>
                <Typography variant="subtitle1">Accept &amp; use donated keys</Typography>
                <Typography variant="body2" color="text.secondary">
                  When on, this ecosystem&apos;s donate page accepts API keys and its inference falls
                  back to the pool if the primary key runs out or fails.
                </Typography>
              </Box>
            }
          />

          <Box>
            <Button
              variant="outlined"
              size="small"
              startIcon={<RestoreIcon />}
              onClick={handleReset}
              disabled={saving || inherited}
            >
              Reset to platform default
            </Button>
          </Box>
        </Stack>
      </Paper>

      <Paper sx={{ p: 3, mt: 3 }}>
        <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 1 }}>
          <Typography variant="subtitle1">Keys in the pool ({keys.length})</Typography>
          <Button size="small" startIcon={<RefreshIcon />} onClick={loadKeys} disabled={keysLoading}>
            Refresh
          </Button>
        </Stack>

        {keys.length === 0 ? (
          <Typography variant="body2" color="text.secondary">
            No donated keys yet — they appear here once supporters donate via the donate page.
          </Typography>
        ) : (
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Key</TableCell>
                <TableCell>Provider</TableCell>
                <TableCell>Status</TableCell>
                <TableCell align="right">Balance</TableCell>
                <TableCell>Donor</TableCell>
                <TableCell>Last checked</TableCell>
                <TableCell align="right">Actions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {keys.map((k) => {
                const busy = actingId === k.id
                const revoked = k.status === 'revoked'
                return (
                  <TableRow key={k.id}>
                    <TableCell sx={{ fontFamily: 'monospace' }}>{k.ref || `#${k.id}`}</TableCell>
                    <TableCell>{k.provider}</TableCell>
                    <TableCell>
                      <GameChip
                        label={k.status}
                        size="small"
                        color={k.status === 'active' ? 'success' : revoked ? 'default' : 'warning'}
                      />
                    </TableCell>
                    <TableCell align="right">
                      {k.balance_usd != null ? `$${k.balance_usd.toFixed(2)}` : '—'}
                    </TableCell>
                    <TableCell>{k.donor_label || '—'}</TableCell>
                    <TableCell>
                      {k.last_checked_at ? new Date(k.last_checked_at).toLocaleString() : '—'}
                    </TableCell>
                    <TableCell align="right">
                      <Tooltip title="Re-test against the provider">
                        <span>
                          <IconButton
                            size="small"
                            disabled={busy}
                            onClick={() => runAction(k.id, retestDonatedPoolKey, 'Key re-tested.')}
                          >
                            <ReplayIcon fontSize="small" />
                          </IconButton>
                        </span>
                      </Tooltip>
                      {revoked ? (
                        <Tooltip title="Reactivate">
                          <span>
                            <IconButton
                              size="small"
                              color="success"
                              disabled={busy}
                              onClick={() => runAction(k.id, reactivateDonatedPoolKey, 'Key reactivated.')}
                            >
                              <ReplayIcon fontSize="small" />
                            </IconButton>
                          </span>
                        </Tooltip>
                      ) : (
                        <Tooltip title="Revoke">
                          <span>
                            <IconButton
                              size="small"
                              color="error"
                              disabled={busy}
                              onClick={() => runAction(k.id, revokeDonatedPoolKey, 'Key revoked.')}
                            >
                              <BlockIcon fontSize="small" />
                            </IconButton>
                          </span>
                        </Tooltip>
                      )}
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        )}
      </Paper>
    </Box>
  )
}
