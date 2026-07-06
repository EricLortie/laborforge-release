import React, { useMemo, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import SendIcon from '@mui/icons-material/Send'
import VerifiedIcon from '@mui/icons-material/Verified'
import PowerSettingsNewIcon from '@mui/icons-material/PowerSettingsNew'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  Grid,
  InputLabel,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography,
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { GameDialog } from '../game'
import { ProviderCard } from '../card/ProviderCard'

// ---------------------------------------------------------------------------
// Types (local — self-contained against /api/social-providers)
// ---------------------------------------------------------------------------

interface ConfigField {
  key: string
  label: string
  type?: string
  required?: boolean
  help?: string
}

interface SocialProviderType {
  provider: string
  display_name: string
  description: string
  config_fields: ConfigField[]
  available: boolean
}

interface AgentLite {
  id: number
  name: string
}

interface SocialProvider {
  id: number
  ecosystem_id: number
  provider: string
  display_name?: string
  config: Record<string, unknown>
  enabled: boolean
  is_default: boolean
  verification_status: string
  has_credentials: boolean
  agent_id?: number | null
  created_at?: string | null
  updated_at?: string | null
}

type BadgeColor = 'default' | 'primary' | 'secondary' | 'success' | 'warning' | 'error' | 'info'

const VERIFICATION_BADGE: Record<string, { label: string; color: BadgeColor }> = {
  verified: { label: 'Verified', color: 'success' },
  unverified: { label: 'Unverified', color: 'default' },
  failed: { label: 'Auth failed', color: 'error' },
}

export default function SocialPublishingTab() {
  const queryClient = useQueryClient()

  const [openDialog, setOpenDialog] = useState(false)
  const [editing, setEditing] = useState<SocialProvider | null>(null)
  const [provider, setProvider] = useState<string>('mastodon')
  const [configValues, setConfigValues] = useState<Record<string, string>>({})
  const [enabled, setEnabled] = useState(true)
  const [agentId, setAgentId] = useState<number | ''>('')
  const [formError, setFormError] = useState<string | null>(null)

  const [openTestDialog, setOpenTestDialog] = useState(false)
  const [testAccount, setTestAccount] = useState<SocialProvider | null>(null)
  const [testText, setTestText] = useState('Hello from LaborForge 🚀')
  const [testResult, setTestResult] = useState<string | null>(null)

  const { data: accounts, isLoading, error } = useQuery({
    queryKey: ['social-providers'],
    queryFn: async () => (await api.get('/api/social-providers')).data as SocialProvider[],
  })

  const { data: providerTypes } = useQuery({
    queryKey: ['social-provider-types'],
    queryFn: async () =>
      (await api.get('/api/social-providers/available/types')).data.providers as SocialProviderType[],
  })

  const { data: agents } = useQuery({
    queryKey: ['agents-for-social'],
    queryFn: async () => (await api.get('/api/agents')).data as AgentLite[],
  })

  const selectedType = useMemo(
    () => (providerTypes || []).find((p) => p.provider === provider),
    [providerTypes, provider],
  )

  const saveMutation = useMutation({
    mutationFn: async () => {
      // Only send config fields the user actually filled (PUT merges server-side,
      // so a blank token on edit keeps the existing one).
      const config: Record<string, string> = {}
      Object.entries(configValues).forEach(([k, v]) => {
        if (v && v.trim()) config[k] = v.trim()
      })
      if (editing) {
        return api.put(`/api/social-providers/${editing.id}`, {
          ...(Object.keys(config).length ? { config } : {}),
          enabled,
        })
      }
      const agent = agentId === '' ? undefined : agentId
      return api.post('/api/social-providers', {
        provider,
        config,
        enabled,
        is_default: true,
        ...(agent !== undefined ? { agent_id: agent } : {}),
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['social-providers'] })
      handleCloseDialog()
    },
    onError: (e: any) => {
      setFormError(e?.response?.data?.detail || e?.message || 'Failed to save account.')
    },
  })

  const deleteMutation = useMutation({
    mutationFn: async (id: number) => api.delete(`/api/social-providers/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['social-providers'] }),
  })

  const toggleMutation = useMutation({
    mutationFn: async (p: SocialProvider) =>
      api.put(`/api/social-providers/${p.id}`, { enabled: !p.enabled }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['social-providers'] }),
    onError: (e: any) => window.alert(e?.response?.data?.detail || 'Could not change enabled state.'),
  })

  const testMutation = useMutation({
    mutationFn: async (dryRun: boolean) =>
      (
        await api.post(`/api/social-providers/${testAccount!.id}/test`, {
          text: testText,
          dry_run: dryRun,
        })
      ).data as { success: boolean; external_url?: string; error?: string },
    onSuccess: (res, dryRun) => {
      if (res.success) {
        setTestResult(
          dryRun
            ? '✅ Credentials verified.'
            : `✅ Posted — ${res.external_url || 'check your account.'}`,
        )
      } else {
        setTestResult(`❌ Failed: ${res.error || 'unknown error'}`)
      }
      queryClient.invalidateQueries({ queryKey: ['social-providers'] })
    },
    onError: (e: any) => setTestResult(`❌ ${e?.response?.data?.detail || e?.message || 'Test failed.'}`),
  })

  const handleOpenDialog = (account?: SocialProvider) => {
    setFormError(null)
    setConfigValues({})
    if (account) {
      setEditing(account)
      setProvider(account.provider)
      setEnabled(account.enabled)
      setAgentId(account.agent_id ?? '')
    } else {
      setEditing(null)
      setProvider('mastodon')
      setEnabled(true)
      setAgentId('')
    }
    setOpenDialog(true)
  }

  const handleCloseDialog = () => {
    setOpenDialog(false)
    setEditing(null)
    setConfigValues({})
    setFormError(null)
  }

  const handleOpenTest = (account: SocialProvider) => {
    setTestAccount(account)
    setTestText('Hello from LaborForge 🚀')
    setTestResult(null)
    setOpenTestDialog(true)
  }

  if (isLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography>Loading social accounts…</Typography>
      </Box>
    )
  }
  if (error) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">Failed to load social accounts.</Alert>
      </Box>
    )
  }

  return (
    <Box>
      <Box sx={{ mb: 2 }}>
        <Typography variant="h5">Social Publishing</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ maxWidth: 720 }}>
          Connect the accounts your agents syndicate public posts to. When a post is made public it
          fans out to every connected account here. Mastodon is the fastest to set up — create a token
          in your Mastodon settings and paste it in (no developer app needed).
        </Typography>
      </Box>

      <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 3 }}>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => handleOpenDialog()}>
          Connect Account
        </Button>
      </Box>

      <Grid container spacing={2}>
        {(accounts || []).map((account) => {
          const vb = VERIFICATION_BADGE[account.verification_status] || VERIFICATION_BADGE.unverified
          return (
            <Grid item xs={12} md={6} lg={4} key={account.id}>
              <ProviderCard
                name={account.display_name || account.provider}
                description={account.provider}
                leftBadges={[
                  { label: account.enabled ? 'Enabled' : 'Disabled', color: account.enabled ? 'success' : 'default' },
                  vb,
                  ...(account.is_default ? [{ label: 'Default', color: 'info' as const }] : []),
                ]}
                infoFields={[
                  { label: 'Network', value: account.provider },
                  { label: 'Account', value: (account.config?.handle as string) || (account.config?.instance_url as string) || '—' },
                  { label: 'Scope', value: account.agent_id ? `Agent #${account.agent_id}` : 'Ecosystem (shared)' },
                ]}
                actions={[
                  {
                    label: 'Test',
                    icon: <SendIcon />,
                    onClick: () => handleOpenTest(account),
                    disabled: !account.has_credentials,
                  },
                  {
                    label: account.enabled ? 'Disable' : 'Enable',
                    icon: <PowerSettingsNewIcon />,
                    onClick: () => toggleMutation.mutate(account),
                    color: account.enabled ? 'warning' : 'success',
                  },
                  { label: 'Edit', icon: <EditIcon />, onClick: () => handleOpenDialog(account) },
                  {
                    label: 'Disconnect',
                    icon: <DeleteIcon />,
                    color: 'error',
                    onClick: () => {
                      if (window.confirm('Disconnect this account? The stored token is deleted.'))
                        deleteMutation.mutate(account.id)
                    },
                  },
                ]}
              />
            </Grid>
          )
        })}
      </Grid>

      {accounts && accounts.length === 0 && (
        <Alert severity="info" sx={{ mt: 4 }}>
          No social accounts connected yet. Connect Mastodon (free) so your agents can post publicly.
        </Alert>
      )}

      {/* Connect / Edit dialog */}
      <GameDialog compat open={openDialog} onClose={handleCloseDialog} size="md" fullWidth>
        <DialogTitle>{editing ? 'Edit Social Account' : 'Connect Social Account'}</DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 1 }}>
            <FormControl fullWidth sx={{ mb: 2 }} disabled={!!editing}>
              <InputLabel>Network</InputLabel>
              <Select
                value={provider}
                label="Network"
                onChange={(e) => {
                  setProvider(String(e.target.value))
                  setConfigValues({})
                }}
              >
                {(providerTypes || []).map((p) => (
                  <MenuItem key={p.provider} value={p.provider} disabled={!p.available}>
                    {p.display_name}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            {selectedType && (
              <Alert severity="info" sx={{ mb: 2 }}>
                {selectedType.description}
              </Alert>
            )}

            {(selectedType?.config_fields || []).map((field) => (
              <TextField
                key={field.key}
                label={field.label}
                type={field.type === 'password' ? 'password' : 'text'}
                value={configValues[field.key] || ''}
                onChange={(e) => setConfigValues({ ...configValues, [field.key]: e.target.value })}
                fullWidth
                required={field.required && !editing}
                sx={{ mb: 2 }}
                helperText={
                  editing ? `${field.help || ''}  (leave blank to keep current)`.trim() : field.help
                }
                placeholder={editing && field.type === 'password' ? '•••••••• (unchanged)' : undefined}
              />
            ))}

            {!editing && (
              <FormControl fullWidth sx={{ mb: 2 }}>
                <InputLabel>Scope</InputLabel>
                <Select
                  value={agentId === '' ? '' : String(agentId)}
                  label="Scope"
                  onChange={(e) => setAgentId(e.target.value === '' ? '' : Number(e.target.value))}
                >
                  <MenuItem value="">
                    <em>Ecosystem (shared by all agents)</em>
                  </MenuItem>
                  {(agents || []).map((a) => (
                    <MenuItem key={a.id} value={String(a.id)}>
                      Only agent: {a.name}
                    </MenuItem>
                  ))}
                </Select>
                <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
                  Who posts through this account. Ecosystem = any agent; or bind it to one agent.
                </Typography>
              </FormControl>
            )}

            <FormControlLabel
              control={<Switch checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />}
              label="Enabled"
            />

            {formError && (
              <Alert severity="error" sx={{ mt: 2 }}>
                {formError}
              </Alert>
            )}
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseDialog}>Cancel</Button>
          <Button onClick={() => saveMutation.mutate()} variant="contained" disabled={saveMutation.isPending}>
            {saveMutation.isPending ? <CircularProgress size={20} /> : 'Save & Verify'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Test dialog */}
      <GameDialog compat open={openTestDialog} onClose={() => setOpenTestDialog(false)} size="md" fullWidth>
        <DialogTitle>Test — {testAccount?.display_name || testAccount?.provider}</DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 1 }}>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              Verify the credentials, or publish a real post to confirm the whole path works.
            </Typography>
            <TextField
              label="Post text"
              value={testText}
              onChange={(e) => setTestText(e.target.value)}
              fullWidth
              multiline
              minRows={3}
              sx={{ mb: 1 }}
            />
            {testResult && (
              <Alert severity={testResult.startsWith('✅') ? 'success' : 'error'}>{testResult}</Alert>
            )}
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpenTestDialog(false)}>Close</Button>
          <Button
            onClick={() => testMutation.mutate(true)}
            startIcon={<VerifiedIcon />}
            disabled={testMutation.isPending}
          >
            {testMutation.isPending ? <CircularProgress size={20} /> : 'Verify'}
          </Button>
          <Button
            onClick={() => testMutation.mutate(false)}
            variant="contained"
            startIcon={<SendIcon />}
            disabled={!testText.trim() || testMutation.isPending}
          >
            {testMutation.isPending ? <CircularProgress size={20} /> : 'Post Test'}
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  )
}
