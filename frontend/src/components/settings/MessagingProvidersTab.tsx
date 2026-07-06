import React, { useMemo, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import SendIcon from '@mui/icons-material/Send'
import SearchIcon from '@mui/icons-material/Search'
import PowerSettingsNewIcon from '@mui/icons-material/PowerSettingsNew'
import {
  Alert,
  Box,
  Button,
  Chip,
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
import MyMessagingChannels from './MyMessagingChannels'

// ---------------------------------------------------------------------------
// Types (local — this surface is self-contained against /api/messaging-providers)
// ---------------------------------------------------------------------------

interface ConfigField {
  key: string
  label: string
  type?: string
  required?: boolean
  help?: string
}

interface MessagingChannelType {
  channel: string
  provider_name: string
  display_name: string
  description: string
  config_fields: ConfigField[]
  recipient_label: string
  supports_detect_recipient: boolean
  available: boolean
}

interface AgentLite {
  id: number
  name: string
}

interface MessagingProvider {
  id: number
  ecosystem_id: number
  channel: string
  provider_name: string
  display_name?: string
  config: Record<string, unknown>
  state: string
  enabled: boolean
  responder_agent_id?: number | null
  responder_agent_name?: string | null
  available_capabilities: string[]
  declared_capabilities: string[]
  last_error?: string | null
  last_health_check?: string | null
  created_at?: string | null
  updated_at?: string | null
}

interface DetectRecipientResponse {
  candidates: Array<{ chat_id: string; name?: string; type?: string }>
  hint?: string | null
}

type BadgeColor = 'default' | 'primary' | 'secondary' | 'success' | 'warning' | 'error' | 'info'

const STATE_BADGE: Record<string, { label: string; color: BadgeColor }> = {
  healthy: { label: 'Healthy', color: 'success' },
  degraded: { label: 'Degraded', color: 'warning' },
  misconfigured: { label: 'Misconfigured', color: 'error' },
  unreachable: { label: 'Unreachable', color: 'error' },
  pending: { label: 'Pending', color: 'default' },
}

export default function MessagingProvidersTab() {
  const queryClient = useQueryClient()

  const [openDialog, setOpenDialog] = useState(false)
  const [editingProvider, setEditingProvider] = useState<MessagingProvider | null>(null)
  const [channel, setChannel] = useState<string>('telegram')
  const [configValues, setConfigValues] = useState<Record<string, string>>({})
  const [enabled, setEnabled] = useState(true)
  const [responderAgentId, setResponderAgentId] = useState<number | ''>('')
  const [formError, setFormError] = useState<string | null>(null)

  const [openTestDialog, setOpenTestDialog] = useState(false)
  const [testProvider, setTestProvider] = useState<MessagingProvider | null>(null)
  const [testTo, setTestTo] = useState('')
  const [testBody, setTestBody] = useState('✅ Test message from LaborForge.')
  const [testResult, setTestResult] = useState<string | null>(null)
  const [detectHint, setDetectHint] = useState<string | null>(null)
  const [detected, setDetected] = useState<DetectRecipientResponse['candidates']>([])

  const { data: providers, isLoading, error } = useQuery({
    queryKey: ['messaging-providers'],
    queryFn: async () => (await api.get('/api/messaging-providers')).data as MessagingProvider[],
  })

  const { data: channelTypes } = useQuery({
    queryKey: ['messaging-channel-types'],
    queryFn: async () =>
      (await api.get('/api/messaging-providers/available/types')).data.channels as MessagingChannelType[],
  })

  const { data: agents } = useQuery({
    queryKey: ['agents-for-messaging'],
    queryFn: async () => (await api.get('/api/agents')).data as AgentLite[],
  })

  const selectedType = useMemo(
    () => (channelTypes || []).find((c) => c.channel === channel),
    [channelTypes, channel],
  )

  const saveMutation = useMutation({
    mutationFn: async () => {
      // Only send config fields the user actually filled (PUT merges server-side,
      // so a blank field on edit keeps the existing secret).
      const config: Record<string, string> = {}
      Object.entries(configValues).forEach(([k, v]) => {
        if (v && v.trim()) config[k] = v.trim()
      })
      const responder = responderAgentId === '' ? undefined : responderAgentId
      if (editingProvider) {
        return api.put(`/api/messaging-providers/${editingProvider.id}`, {
          ...(Object.keys(config).length ? { config } : {}),
          enabled,
          ...(responder !== undefined ? { responder_agent_id: responder } : {}),
        })
      }
      return api.post('/api/messaging-providers', {
        channel,
        config,
        enabled,
        ...(responder !== undefined ? { responder_agent_id: responder } : {}),
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['messaging-providers'] })
      handleCloseDialog()
    },
    onError: (e: any) => {
      setFormError(e?.response?.data?.detail || e?.message || 'Failed to save provider.')
    },
  })

  const deleteMutation = useMutation({
    mutationFn: async (id: number) => api.delete(`/api/messaging-providers/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['messaging-providers'] }),
  })

  const toggleMutation = useMutation({
    mutationFn: async (p: MessagingProvider) =>
      api.put(`/api/messaging-providers/${p.id}`, { enabled: !p.enabled }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['messaging-providers'] }),
    onError: (e: any) => window.alert(e?.response?.data?.detail || 'Could not change enabled state.'),
  })

  const testMutation = useMutation({
    mutationFn: async () =>
      (await api.post(`/api/messaging-providers/${testProvider!.id}/test`, { to: testTo.trim(), body: testBody }))
        .data as { success: boolean; error?: string },
    onSuccess: (res) => {
      setTestResult(res.success ? '✅ Sent — check your messaging app.' : `❌ Failed: ${res.error || 'unknown error'}`)
      queryClient.invalidateQueries({ queryKey: ['messaging-providers'] })
    },
    onError: (e: any) => setTestResult(`❌ ${e?.response?.data?.detail || e?.message || 'Send failed.'}`),
  })

  const detectMutation = useMutation({
    mutationFn: async () =>
      (await api.post(`/api/messaging-providers/${testProvider!.id}/detect-recipient`)).data as DetectRecipientResponse,
    onSuccess: (res) => {
      setDetected(res.candidates || [])
      setDetectHint(res.hint || null)
      if (res.candidates?.length === 1) setTestTo(res.candidates[0].chat_id)
    },
    onError: (e: any) => setDetectHint(e?.response?.data?.detail || 'Detection failed.'),
  })

  const handleOpenDialog = (provider?: MessagingProvider) => {
    setFormError(null)
    setConfigValues({})
    if (provider) {
      setEditingProvider(provider)
      setChannel(provider.channel)
      setEnabled(provider.enabled)
      setResponderAgentId(provider.responder_agent_id ?? '')
    } else {
      setEditingProvider(null)
      setChannel('telegram')
      setEnabled(true)
      setResponderAgentId('')
    }
    setOpenDialog(true)
  }

  const handleCloseDialog = () => {
    setOpenDialog(false)
    setEditingProvider(null)
    setConfigValues({})
    setFormError(null)
  }

  const handleOpenTest = (provider: MessagingProvider) => {
    setTestProvider(provider)
    setTestTo('')
    setTestResult(null)
    setDetectHint(null)
    setDetected([])
    setOpenTestDialog(true)
  }

  const testType = useMemo(
    () => (channelTypes || []).find((c) => c.channel === testProvider?.channel),
    [channelTypes, testProvider],
  )

  if (isLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography>Loading messaging channels…</Typography>
      </Box>
    )
  }
  if (error) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">Failed to load messaging channels.</Alert>
      </Box>
    )
  }

  return (
    <Box>
      {/* Per-user: link your own Telegram so agents can reach you + inbound is trusted. */}
      <MyMessagingChannels />

      <Box sx={{ mb: 2 }}>
        <Typography variant="h5">Messaging Channels</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ maxWidth: 720 }}>
          Outbound channels your agents can reach you on — SMS and chat apps. Configure a provider here
          and an agent can ping you via the <code>send_message</code> tool. Telegram is the fastest to set up
          (free, no carrier).
        </Typography>
      </Box>

      <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 3 }}>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => handleOpenDialog()}>
          Add Channel
        </Button>
      </Box>

      <Grid container spacing={2}>
        {(providers || []).map((provider) => {
          const sb = STATE_BADGE[provider.state] || STATE_BADGE.pending
          return (
            <Grid item xs={12} md={6} lg={4} key={provider.id}>
              <ProviderCard
                name={provider.display_name || provider.channel}
                description={provider.provider_name}
                leftBadges={[
                  { label: provider.enabled ? 'Enabled' : 'Disabled', color: provider.enabled ? 'success' : 'default' },
                  sb,
                ]}
                infoFields={[
                  { label: 'Channel', value: provider.channel },
                  { label: 'Answered by', value: provider.responder_agent_name || '—' },
                  ...(provider.last_error ? [{ label: 'Last error', value: provider.last_error }] : []),
                ]}
                capabilities={(provider.available_capabilities || []).map((c) => ({
                  label: c.replace('messaging.', ''),
                  color: 'primary' as const,
                }))}
                actions={[
                  {
                    label: 'Test',
                    icon: <SendIcon />,
                    onClick: () => handleOpenTest(provider),
                    disabled: !provider.enabled,
                  },
                  {
                    label: provider.enabled ? 'Disable' : 'Enable',
                    icon: <PowerSettingsNewIcon />,
                    onClick: () => toggleMutation.mutate(provider),
                    color: provider.enabled ? 'warning' : 'success',
                  },
                  { label: 'Edit', icon: <EditIcon />, onClick: () => handleOpenDialog(provider) },
                  {
                    label: 'Delete',
                    icon: <DeleteIcon />,
                    color: 'error',
                    onClick: () => {
                      if (window.confirm('Delete this messaging channel?')) deleteMutation.mutate(provider.id)
                    },
                  },
                ]}
              />
            </Grid>
          )
        })}
      </Grid>

      {providers && providers.length === 0 && (
        <Alert severity="info" sx={{ mt: 4 }}>
          No messaging channels yet. Add Telegram (free) so an agent can message you.
        </Alert>
      )}

      {/* Add / Edit dialog */}
      <GameDialog compat open={openDialog} onClose={handleCloseDialog} size="md" fullWidth>
        <DialogTitle>{editingProvider ? 'Edit Messaging Channel' : 'Add Messaging Channel'}</DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 1 }}>
            <FormControl fullWidth sx={{ mb: 2 }} disabled={!!editingProvider}>
              <InputLabel>Channel</InputLabel>
              <Select
                value={channel}
                label="Channel"
                onChange={(e) => {
                  setChannel(String(e.target.value))
                  setConfigValues({})
                }}
              >
                {(channelTypes || []).map((c) => (
                  <MenuItem key={c.channel} value={c.channel} disabled={!c.available}>
                    {c.display_name}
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
                sx={{ mb: 2 }}
                helperText={
                  editingProvider ? `${field.help || ''}  (leave blank to keep current)`.trim() : field.help
                }
                placeholder={editingProvider ? '•••••••• (unchanged)' : undefined}
              />
            ))}

            <FormControl fullWidth sx={{ mb: 2 }}>
              <InputLabel>Answering agent</InputLabel>
              <Select
                value={responderAgentId === '' ? '' : String(responderAgentId)}
                label="Answering agent"
                onChange={(e) =>
                  setResponderAgentId(e.target.value === '' ? '' : Number(e.target.value))
                }
              >
                <MenuItem value="">
                  <em>Ecosystem default (first agent)</em>
                </MenuItem>
                {(agents || []).map((a) => (
                  <MenuItem key={a.id} value={String(a.id)}>
                    {a.name}
                  </MenuItem>
                ))}
              </Select>
              <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
                Replies to messages you send the bot. (Outbound from any agent still works.)
              </Typography>
            </FormControl>

            <FormControlLabel
              control={<Switch checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />}
              label="Enable once validated"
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
            {saveMutation.isPending ? <CircularProgress size={20} /> : 'Save & Validate'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Test dialog */}
      <GameDialog compat open={openTestDialog} onClose={() => setOpenTestDialog(false)} size="md" fullWidth>
        <DialogTitle>Send a test — {testProvider?.display_name || testProvider?.channel}</DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 1 }}>
            <Box sx={{ display: 'flex', gap: 1, alignItems: 'flex-start' }}>
              <TextField
                label={testType?.recipient_label || 'Recipient'}
                value={testTo}
                onChange={(e) => setTestTo(e.target.value)}
                fullWidth
                sx={{ mb: 1 }}
              />
              {testType?.supports_detect_recipient && (
                <Button
                  onClick={() => detectMutation.mutate()}
                  startIcon={<SearchIcon />}
                  sx={{ mt: 1, whiteSpace: 'nowrap' }}
                  disabled={detectMutation.isPending}
                >
                  Detect
                </Button>
              )}
            </Box>

            {detected.length > 0 && (
              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mb: 1 }}>
                {detected.map((c) => (
                  <Chip
                    key={c.chat_id}
                    label={`${c.name || c.chat_id} (${c.chat_id})`}
                    onClick={() => setTestTo(c.chat_id)}
                    variant="outlined"
                    size="small"
                  />
                ))}
              </Box>
            )}
            {detectHint && (
              <Alert severity="info" sx={{ mb: 1 }}>
                {detectHint}
              </Alert>
            )}

            <TextField
              label="Message"
              value={testBody}
              onChange={(e) => setTestBody(e.target.value)}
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
            onClick={() => testMutation.mutate()}
            variant="contained"
            startIcon={<SendIcon />}
            disabled={!testTo.trim() || testMutation.isPending}
          >
            {testMutation.isPending ? <CircularProgress size={20} /> : 'Send Test'}
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  )
}
