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
  InputLabel,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { GameDialog } from '../game'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import type { CommunicationBinding, CommunicationBindingCreate, CommunicationBindingUpdate, CommunicationProvider } from '../../types'
import { ProviderCard } from '../card/ProviderCard'
import { useEcosystem } from '../EcosystemProvider'


interface CommunicationBindingsSectionProps {
  agentId: number;
}

export default function CommunicationBindingsSection({ agentId }: CommunicationBindingsSectionProps) {
  const queryClient = useQueryClient();
  const { slug } = useEcosystem();

  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingBinding, setEditingBinding] = useState<CommunicationBinding | null>(null);
  const [bindingConfigJson, setBindingConfigJson] = useState('{}');
  const [configError, setConfigError] = useState<string | null>(null);

  const [bindingForm, setBindingForm] = useState<CommunicationBindingCreate>({
    communication_provider_id: 0,
    channel_id: '',
    channel_name: '',
    channel_type: '',
    workspace_id: '',
    can_read: true,
    can_post: true,
    can_reply: true,
    can_react: false,
    can_mention: false,
    can_upload: false,
    can_manage_threads: false,
    is_primary: false,
    binding_config: {},
  });

  const { data: providers, isLoading: providersLoading } = useQuery({
    queryKey: ['communication-providers'],
    queryFn: async () => (await api.get('/api/communication-providers')).data as CommunicationProvider[],
  });

  const { data: bindings, isLoading: bindingsLoading, error: bindingsError } = useQuery({
    queryKey: ['communication-bindings', agentId],
    queryFn: async () =>
      (await api.get(`/api/agent-integrations/agents/${agentId}/communications`)).data as CommunicationBinding[],
  });

  const providersById = useMemo(() => {
    const map = new Map<number, CommunicationProvider>();
    (providers || []).forEach(p => map.set(p.id, p));
    return map;
  }, [providers]);

  const saveBinding = useMutation({
    mutationFn: async (data: CommunicationBindingCreate | CommunicationBindingUpdate) => {
      if (editingBinding) {
        return api.put(
          `/api/agent-integrations/agents/${agentId}/communications/${editingBinding.id}`,
          data
        );
      }
      return api.post(`/api/agent-integrations/agents/${agentId}/communications`, data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['communication-bindings', agentId] });
      setDialogOpen(false);
      setEditingBinding(null);
    },
  });

  const deleteBinding = useMutation({
    mutationFn: async (id: number) =>
      api.delete(`/api/agent-integrations/agents/${agentId}/communications/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['communication-bindings', agentId] }),
  });

  const openDialog = (binding?: CommunicationBinding) => {
    setConfigError(null);
    if (binding) {
      setEditingBinding(binding);
      setBindingForm({
        communication_provider_id: binding.communication_provider_id,
        provider_override_id: binding.provider_override_id ?? null,
        channel_id: binding.channel_id,
        channel_name: binding.channel_name || '',
        channel_type: binding.channel_type || '',
        workspace_id: binding.workspace_id || '',
        can_read: binding.can_read,
        can_post: binding.can_post,
        can_reply: binding.can_reply,
        can_react: binding.can_react,
        can_mention: binding.can_mention,
        can_upload: binding.can_upload,
        can_manage_threads: binding.can_manage_threads,
        is_primary: binding.is_primary,
        binding_config: binding.binding_config || {},
      });
      setBindingConfigJson(JSON.stringify(binding.binding_config || {}, null, 2));
    } else {
      setEditingBinding(null);
      setBindingForm({
        communication_provider_id: providers?.[0]?.id || 0,
        channel_id: '',
        channel_name: '',
        channel_type: '',
        workspace_id: '',
        can_read: true,
        can_post: true,
        can_reply: true,
        can_react: false,
        can_mention: false,
        can_upload: false,
        can_manage_threads: false,
        is_primary: false,
        binding_config: {},
      });
      setBindingConfigJson('{}');
    }
    setDialogOpen(true);
  };

  const handleSubmit = () => {
    try {
      const parsedConfig = bindingConfigJson ? JSON.parse(bindingConfigJson) : {};
      setConfigError(null);
      saveBinding.mutate({
        ...bindingForm,
        binding_config: parsedConfig,
      });
    } catch (e) {
      setConfigError('Binding config must be valid JSON.');
    }
  };

  if (providersLoading || bindingsLoading) {
    return (
      <Box sx={{ p: 2 }}>
        <Typography>Loading communication bindings...</Typography>
      </Box>
    );
  }

  return (
    <Box sx={{ mt: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
        <Typography variant="h6">Communication Channels</Typography>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => openDialog()}>
          Add Channel
        </Button>
      </Box>

      {!providers || providers.length === 0 ? (
        <Alert severity="warning" sx={{ mb: 2 }}>
          No communication providers are configured. Set them up in Settings → Providers → Communication.
        </Alert>
      ) : null}

      {bindingsError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to load communication bindings.
        </Alert>
      )}

      <Grid container spacing={2}>
        {(bindings || []).map(binding => {
          const provider = providersById.get(binding.communication_provider_id);
          const infoFields = [
            { label: 'Provider', value: provider?.provider_name || binding.provider_name },
            { label: 'Channel ID', value: binding.channel_id, monospace: true },
            { label: 'Workspace', value: binding.workspace_id || '—', monospace: true },
          ];

          return (
            <Grid key={binding.id} item xs={12} md={6}>
              <ProviderCard
                name={binding.channel_name || binding.channel_id}
                description={binding.channel_type || 'Channel'}
                leftBadges={[
                  {
                    label: binding.is_primary ? 'Primary' : 'Linked',
                    color: binding.is_primary ? 'warning' : 'default',
                  },
                ]}
                rightBadges={[
                  {
                    label: provider?.oauth_status || binding.oauth_status || 'unknown',
                    color: provider?.oauth_status === 'connected' || provider?.oauth_status === 'authenticated' || provider?.oauth_status === 'not_required'
                      ? 'success'
                      : 'warning',
                  },
                ]}
                infoFields={infoFields}
                actions={[
                  {
                    label: 'Edit',
                    icon: <EditIcon />,
                    onClick: () => openDialog(binding),
                  },
                  {
                    label: 'Delete',
                    icon: <DeleteIcon />,
                    color: 'error',
                    onClick: () => deleteBinding.mutate(binding.id),
                  },
                ]}
              />
            </Grid>
          );
        })}
      </Grid>

      <GameDialog compat open={dialogOpen} onClose={() => setDialogOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>{editingBinding ? 'Edit Communication Binding' : 'Add Communication Binding'}</DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 1 }}>
            <FormControl fullWidth sx={{ mb: 2 }}>
              <InputLabel>Provider</InputLabel>
              <Select
                value={bindingForm.communication_provider_id}
                label="Provider"
                onChange={(e) =>
                  setBindingForm({ ...bindingForm, communication_provider_id: Number(e.target.value) })
                }
              >
                {(providers || []).map(provider => (
                  <MenuItem key={provider.id} value={provider.id}>
                    {provider.provider_name.toUpperCase()}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            <TextField
              label="Channel ID"
              value={bindingForm.channel_id}
              onChange={(e) => setBindingForm({ ...bindingForm, channel_id: e.target.value })}
              fullWidth
              sx={{ mb: 2 }}
            />

            <TextField
              label="Channel Name"
              value={bindingForm.channel_name || ''}
              onChange={(e) => setBindingForm({ ...bindingForm, channel_name: e.target.value })}
              fullWidth
              sx={{ mb: 2 }}
            />

            <TextField
              label="Workspace ID"
              value={bindingForm.workspace_id || ''}
              onChange={(e) => setBindingForm({ ...bindingForm, workspace_id: e.target.value })}
              fullWidth
              sx={{ mb: 2 }}
            />

            <TextField
              label="Channel Type"
              value={bindingForm.channel_type || ''}
              onChange={(e) => setBindingForm({ ...bindingForm, channel_type: e.target.value })}
              fullWidth
              sx={{ mb: 2 }}
            />

            <TextField
              label="Binding Config (JSON)"
              value={bindingConfigJson}
              onChange={(e) => setBindingConfigJson(e.target.value)}
              fullWidth
              multiline
              minRows={4}
              sx={{ mb: 2 }}
              helperText="Policy fields: dm_policy, dm_allowlist, require_mentions, reply_in_thread."
            />

            {configError && <Alert severity="error" sx={{ mb: 2 }}>{configError}</Alert>}

            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.is_primary ?? false}
                  onChange={(e) => setBindingForm({ ...bindingForm, is_primary: e.target.checked })}
                />
              }
              label="Primary Channel"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.can_read ?? true}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_read: e.target.checked })}
                />
              }
              label="Read"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.can_post ?? true}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_post: e.target.checked })}
                />
              }
              label="Post"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.can_reply ?? true}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_reply: e.target.checked })}
                />
              }
              label="Reply"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.can_react ?? false}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_react: e.target.checked })}
                />
              }
              label="Reactions"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.can_mention ?? false}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_mention: e.target.checked })}
                />
              }
              label="Mentions"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.can_upload ?? false}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_upload: e.target.checked })}
                />
              }
              label="File Upload"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.can_manage_threads ?? false}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_manage_threads: e.target.checked })}
                />
              }
              label="Manage Threads"
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDialogOpen(false)}>Cancel</Button>
          <Button variant="contained" onClick={handleSubmit}>Save</Button>
        </DialogActions>
      </GameDialog>

      <Box sx={{ mt: 2 }}>
        <Button
          size="small"
          href={`/ecosystem/${slug}/settings/communication`}
        >
          Manage Communication Providers
        </Button>
      </Box>
    </Box>
  );
}

