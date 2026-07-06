import React, { useMemo, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import {
  Alert,
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import type { Agent, PhoneNumberBinding, PhoneNumberBindingCreate, PhoneNumberBindingUpdate, PhoneProvider, PhoneProviderCreate, PhoneProviderUpdate } from '../../types'
import { ProviderCard } from '../card/ProviderCard'
import { GameChip, GameDialog } from '../game'

export default function PhoneProvidersTab() {
  const queryClient = useQueryClient();

  const [providerDialogOpen, setProviderDialogOpen] = useState(false);
  const [bindingDialogOpen, setBindingDialogOpen] = useState(false);

  const [editingProvider, setEditingProvider] = useState<PhoneProvider | null>(null);
  const [editingBinding, setEditingBinding] = useState<PhoneNumberBinding | null>(null);

  const [providerForm, setProviderForm] = useState<PhoneProviderCreate>({
    provider_name: 'twilio',
    provider_config: { public_base_url: '' },
    channels_enabled: { voice: true, sms: true },
    is_default: false,
    is_active: true,
  });

  const [bindingForm, setBindingForm] = useState<PhoneNumberBindingCreate>({
    provider_id: 0,
    phone_number_e164: '',
    binding_type: 'ecosystem',
    agent_id: null,
    inbound_voice_mode: 'realtime_stream',
    inbound_sms_mode: 'agent',
    routing_config: { greeting_text: '' },
    is_active: true,
  });

  const { data: providers, isLoading: providersLoading, error: providersError } = useQuery({
    queryKey: ['phone-providers'],
    queryFn: async () => (await api.get('/api/phone-providers')).data as PhoneProvider[],
  });

  const { data: bindings, isLoading: bindingsLoading, error: bindingsError } = useQuery({
    queryKey: ['phone-bindings'],
    queryFn: async () => (await api.get('/api/phone-bindings')).data as PhoneNumberBinding[],
  });

  const { data: agents } = useQuery({
    queryKey: ['agents-min-for-phone-bindings'],
    queryFn: async () => (await api.get('/api/agents')).data as Agent[],
  });

  const providersById = useMemo(() => {
    const m = new Map<number, PhoneProvider>();
    (providers || []).forEach(p => m.set(p.id, p));
    return m;
  }, [providers]);

  const agentsById = useMemo(() => {
    const m = new Map<number, Agent>();
    (agents || []).forEach(a => m.set(a.id, a));
    return m;
  }, [agents]);

  const saveProvider = useMutation({
    mutationFn: async (data: PhoneProviderCreate | PhoneProviderUpdate) => {
      if (editingProvider) {
        return api.patch(`/api/phone-providers/${editingProvider.id}`, data);
      }
      return api.post('/api/phone-providers', data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['phone-providers'] });
      setProviderDialogOpen(false);
      setEditingProvider(null);
    },
  });

  const deleteProvider = useMutation({
    mutationFn: async (id: number) => api.delete(`/api/phone-providers/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['phone-providers'] }),
  });

  const testProvider = useMutation({
    mutationFn: async (id: number) =>
      (await api.post(`/api/phone-providers/${id}/test`)).data as { success: boolean; error?: string },
    onSuccess: (res) =>
      window.alert(res.success ? '✅ Credentials verified — Twilio account reachable.' : `❌ ${res.error || 'Verification failed.'}`),
    onError: (e: any) => window.alert(`❌ ${e?.response?.data?.detail || e?.message || 'Test failed.'}`),
  });

  const saveBinding = useMutation({
    mutationFn: async (data: PhoneNumberBindingCreate | PhoneNumberBindingUpdate) => {
      if (editingBinding) {
        return api.patch(`/api/phone-bindings/${editingBinding.id}`, data);
      }
      return api.post('/api/phone-bindings', data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['phone-bindings'] });
      setBindingDialogOpen(false);
      setEditingBinding(null);
    },
  });

  const deleteBinding = useMutation({
    mutationFn: async (id: number) => api.delete(`/api/phone-bindings/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['phone-bindings'] }),
  });

  const openProviderDialog = (provider?: PhoneProvider) => {
    if (provider) {
      setEditingProvider(provider);
      setProviderForm({
        provider_name: provider.provider_name,
        provider_config: provider.provider_config || {},
        channels_enabled: provider.channels_enabled || { voice: false, sms: false },
        is_default: provider.is_default,
        is_active: provider.is_active,
      });
    } else {
      setEditingProvider(null);
      setProviderForm({
        provider_name: 'twilio',
        provider_config: { public_base_url: '' },
        channels_enabled: { voice: true, sms: true },
        is_default: false,
        is_active: true,
      });
    }
    setProviderDialogOpen(true);
  };

  const openBindingDialog = (binding?: PhoneNumberBinding) => {
    const firstProviderId = (providers && providers[0]?.id) || 0;

    if (binding) {
      setEditingBinding(binding);
      setBindingForm({
        provider_id: binding.provider_id,
        phone_number_e164: binding.phone_number_e164,
        binding_type: binding.binding_type,
        agent_id: binding.agent_id ?? null,
        inbound_voice_mode: binding.inbound_voice_mode,
        inbound_sms_mode: binding.inbound_sms_mode,
        routing_config: binding.routing_config || {},
        is_active: binding.is_active,
      });
    } else {
      setEditingBinding(null);
      setBindingForm({
        provider_id: firstProviderId,
        phone_number_e164: '',
        binding_type: 'ecosystem',
        agent_id: null,
        inbound_voice_mode: 'realtime_stream',
        inbound_sms_mode: 'agent',
        routing_config: { greeting_text: '' },
        is_active: true,
      });
    }
    setBindingDialogOpen(true);
  };

  const busy = providersLoading || bindingsLoading;

  return (
    <Box>
      <Typography variant="h5" sx={{ mb: 1 }}>Phone Providers</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
        Configure phone transport (voice + SMS) and route numbers to ecosystems or agents.
      </Typography>

      {(providersError || bindingsError) && (
        <Alert severity="error" sx={{ mb: 2 }}>
          {(providersError as any)?.message || (bindingsError as any)?.message || 'Failed to load phone settings'}
        </Alert>
      )}

      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, gap: 2, mb: 3 }}>
        <ProviderCard
          title="Providers"
          description="Transport accounts and public webhook base URL"
          action={
            <Button startIcon={<AddIcon />} variant="contained" onClick={() => openProviderDialog()} disabled={busy}>
              New Provider
            </Button>
          }
        >
          <Grid container spacing={2}>
            {(providers || []).map(p => (
              <Grid item xs={12} key={p.id}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <Typography sx={{ fontWeight: 600 }}>{p.provider_name}</Typography>
                  {p.is_default && <GameChip size="small" label="Default" color="primary" />}
                  {!p.is_active && <GameChip size="small" label="Disabled" />}
                  <Box sx={{ flex: 1 }} />
                  <Button size="small" onClick={() => testProvider.mutate(p.id)} disabled={testProvider.isPending}>
                    Test
                  </Button>
                  <IconButton size="small" onClick={() => openProviderDialog(p)}><EditIcon fontSize="small" /></IconButton>
                  <IconButton
                    size="small"
                    onClick={() => {
                      if (window.confirm('Delete this phone provider?')) deleteProvider.mutate(p.id);
                    }}
                  >
                    <DeleteIcon fontSize="small" />
                  </IconButton>
                </Box>
                <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                  public_base_url: {String((p.provider_config || {}).public_base_url || '(not set)')}
                </Typography>
                <Box sx={{ display: 'flex', gap: 1, mt: 1 }}>
                  <GameChip size="small" label={`voice: ${(p.channels_enabled || {}).voice ? 'on' : 'off'}`} />
                  <GameChip size="small" label={`sms: ${(p.channels_enabled || {}).sms ? 'on' : 'off'}`} />
                </Box>
              </Grid>
            ))}
            {!providers?.length && (
              <Grid item xs={12}>
                <Alert severity="info">No phone providers configured yet.</Alert>
              </Grid>
            )}
          </Grid>
        </ProviderCard>

        <ProviderCard
          title="Number Bindings"
          description="Inbound routing from numbers to ecosystems or agents"
          action={
            <Button startIcon={<AddIcon />} variant="contained" onClick={() => openBindingDialog()} disabled={busy || !providers?.length}>
              New Binding
            </Button>
          }
        >
          <Grid container spacing={2}>
            {(bindings || []).map(b => (
              <Grid item xs={12} key={b.id}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <Typography sx={{ fontWeight: 600 }}>{b.phone_number_e164}</Typography>
                  {!b.is_active && <GameChip size="small" label="Disabled" />}
                  <GameChip size="small" label={b.binding_type} />
                  {b.binding_type === 'agent' && b.agent_id && (
                    <GameChip size="small" label={agentsById.get(b.agent_id)?.name || `Agent ${b.agent_id}`} />
                  )}
                  <Box sx={{ flex: 1 }} />
                  <IconButton size="small" onClick={() => openBindingDialog(b)}><EditIcon fontSize="small" /></IconButton>
                  <IconButton
                    size="small"
                    onClick={() => {
                      if (window.confirm('Delete this phone binding?')) deleteBinding.mutate(b.id);
                    }}
                  >
                    <DeleteIcon fontSize="small" />
                  </IconButton>
                </Box>
                <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                  provider: {providersById.get(b.provider_id)?.provider_name || b.provider_id} | voice_mode: {b.inbound_voice_mode} | sms_mode: {b.inbound_sms_mode}
                </Typography>
              </Grid>
            ))}
            {!bindings?.length && (
              <Grid item xs={12}>
                <Alert severity="info">No phone bindings configured yet.</Alert>
              </Grid>
            )}
            {!providers?.length && (
              <Grid item xs={12}>
                <Alert severity="warning">Create a phone provider before adding bindings.</Alert>
              </Grid>
            )}
          </Grid>
        </ProviderCard>
      </Box>

      {/* Provider Dialog */}
      <GameDialog compat open={providerDialogOpen} onClose={() => setProviderDialogOpen(false)} fullWidth maxWidth="sm">
        <DialogTitle>{editingProvider ? 'Edit Phone Provider' : 'New Phone Provider'}</DialogTitle>
        <DialogContent>
          <TextField
            fullWidth
            label="Provider Name"
            value={providerForm.provider_name}
            onChange={(e) => setProviderForm({ ...providerForm, provider_name: e.target.value })}
            margin="normal"
            placeholder="twilio"
          />
          <TextField
            fullWidth
            label="Public Base URL"
            value={String((providerForm.provider_config || {}).public_base_url || '')}
            onChange={(e) => setProviderForm({
              ...providerForm,
              provider_config: { ...(providerForm.provider_config || {}), public_base_url: e.target.value }
            })}
            margin="normal"
            placeholder="https://your-domain.example"
            helperText="Must be publicly reachable by Twilio. Used for webhooks and Media Streams wss URL."
          />

          <Box sx={{ display: 'flex', gap: 2, mt: 2 }}>
            <FormControlLabel
              control={
                <Switch
                  checked={!!(providerForm.channels_enabled || {}).voice}
                  onChange={(e) => setProviderForm({
                    ...providerForm,
                    channels_enabled: { ...(providerForm.channels_enabled || {}), voice: e.target.checked }
                  })}
                />
              }
              label="Voice"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={!!(providerForm.channels_enabled || {}).sms}
                  onChange={(e) => setProviderForm({
                    ...providerForm,
                    channels_enabled: { ...(providerForm.channels_enabled || {}), sms: e.target.checked }
                  })}
                />
              }
              label="SMS"
            />
          </Box>

          <Box sx={{ display: 'flex', gap: 2, mt: 1 }}>
            <FormControlLabel
              control={
                <Switch
                  checked={!!providerForm.is_default}
                  onChange={(e) => setProviderForm({ ...providerForm, is_default: e.target.checked })}
                />
              }
              label="Default"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={!!providerForm.is_active}
                  onChange={(e) => setProviderForm({ ...providerForm, is_active: e.target.checked })}
                />
              }
              label="Active"
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setProviderDialogOpen(false)}>Cancel</Button>
          <Button
            variant="contained"
            onClick={() => saveProvider.mutate(providerForm)}
            disabled={saveProvider.isPending}
          >
            Save
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Binding Dialog */}
      <GameDialog compat open={bindingDialogOpen} onClose={() => setBindingDialogOpen(false)} fullWidth maxWidth="sm">
        <DialogTitle>{editingBinding ? 'Edit Phone Binding' : 'New Phone Binding'}</DialogTitle>
        <DialogContent>
          <FormControl fullWidth margin="normal">
            <InputLabel>Provider</InputLabel>
            <Select
              label="Provider"
              value={bindingForm.provider_id}
              onChange={(e) => setBindingForm({ ...bindingForm, provider_id: Number(e.target.value) })}
            >
              {(providers || []).map(p => (
                <MenuItem key={p.id} value={p.id}>{p.provider_name}</MenuItem>
              ))}
            </Select>
          </FormControl>

          <TextField
            fullWidth
            label="Phone Number (E.164)"
            value={bindingForm.phone_number_e164}
            onChange={(e) => setBindingForm({ ...bindingForm, phone_number_e164: e.target.value })}
            margin="normal"
            placeholder="+15551234567"
          />

          <FormControl fullWidth margin="normal">
            <InputLabel>Binding Type</InputLabel>
            <Select
              label="Binding Type"
              value={bindingForm.binding_type}
              onChange={(e) => setBindingForm({ ...bindingForm, binding_type: String(e.target.value) })}
            >
              <MenuItem value="ecosystem">Ecosystem</MenuItem>
              <MenuItem value="agent">Agent</MenuItem>
            </Select>
          </FormControl>

          {bindingForm.binding_type === 'agent' && (
            <FormControl fullWidth margin="normal">
              <InputLabel>Agent</InputLabel>
              <Select
                label="Agent"
                value={bindingForm.agent_id ?? ''}
                onChange={(e) => setBindingForm({ ...bindingForm, agent_id: e.target.value === '' ? null : Number(e.target.value) })}
              >
                <MenuItem value="">(select)</MenuItem>
                {(agents || []).map(a => (
                  <MenuItem key={a.id} value={a.id}>{a.name}</MenuItem>
                ))}
              </Select>
            </FormControl>
          )}

          <FormControl fullWidth margin="normal">
            <InputLabel>Inbound Voice Mode</InputLabel>
            <Select
              label="Inbound Voice Mode"
              value={bindingForm.inbound_voice_mode}
              onChange={(e) => setBindingForm({ ...bindingForm, inbound_voice_mode: String(e.target.value) })}
            >
              <MenuItem value="realtime_stream">Realtime Stream</MenuItem>
              <MenuItem value="ivr_stream">IVR Stream</MenuItem>
            </Select>
          </FormControl>

          <FormControl fullWidth margin="normal">
            <InputLabel>Inbound SMS Mode</InputLabel>
            <Select
              label="Inbound SMS Mode"
              value={bindingForm.inbound_sms_mode}
              onChange={(e) => setBindingForm({ ...bindingForm, inbound_sms_mode: String(e.target.value) })}
            >
              <MenuItem value="agent">Agent</MenuItem>
              <MenuItem value="keyword_router">Keyword Router</MenuItem>
            </Select>
          </FormControl>

          <TextField
            fullWidth
            label="Greeting Text (optional)"
            value={String((bindingForm.routing_config || {}).greeting_text || '')}
            onChange={(e) => setBindingForm({
              ...bindingForm,
              routing_config: { ...(bindingForm.routing_config || {}), greeting_text: e.target.value }
            })}
            margin="normal"
          />

          <FormControlLabel
            control={
              <Switch
                checked={!!bindingForm.is_active}
                onChange={(e) => setBindingForm({ ...bindingForm, is_active: e.target.checked })}
              />
            }
            label="Active"
            sx={{ mt: 1 }}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setBindingDialogOpen(false)}>Cancel</Button>
          <Button
            variant="contained"
            onClick={() => saveBinding.mutate(bindingForm)}
            disabled={saveBinding.isPending}
          >
            Save
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}

