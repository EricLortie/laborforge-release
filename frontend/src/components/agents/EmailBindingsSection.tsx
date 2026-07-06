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
import type { EmailBinding, EmailBindingCreate, EmailBindingUpdate, EmailProvider } from '../../types'
import { ProviderCard } from '../card/ProviderCard'
import { useEcosystem } from '../EcosystemProvider'


interface EmailBindingsSectionProps {
  agentId: number;
}

export default function EmailBindingsSection({ agentId }: EmailBindingsSectionProps) {
  const queryClient = useQueryClient();
  const { slug } = useEcosystem();

  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingBinding, setEditingBinding] = useState<EmailBinding | null>(null);
  const [bindingConfigJson, setBindingConfigJson] = useState('{}');
  const [configError, setConfigError] = useState<string | null>(null);

  const [bindingForm, setBindingForm] = useState<EmailBindingCreate>({
    email_provider_id: 0,
    mailbox_id: 'inbox',
    mailbox_name: '',
    email_address: '',
    can_read: true,
    can_send: true,
    can_reply: true,
    can_forward: false,
    can_delete: false,
    can_manage_labels: true,
    can_manage_drafts: true,
    is_primary: false,
    binding_config: {},
  });

  const { data: providers, isLoading: providersLoading } = useQuery({
    queryKey: ['email-providers'],
    queryFn: async () => (await api.get('/api/email-providers')).data as EmailProvider[],
  });

  const { data: bindings, isLoading: bindingsLoading, error: bindingsError } = useQuery({
    queryKey: ['email-bindings', agentId],
    queryFn: async () =>
      (await api.get(`/api/agent-integrations/agents/${agentId}/emails`)).data as EmailBinding[],
  });

  const providersById = useMemo(() => {
    const map = new Map<number, EmailProvider>();
    (providers || []).forEach(p => map.set(p.id, p));
    return map;
  }, [providers]);

  const selectedProvider = providersById.get(bindingForm.email_provider_id);

  const saveBinding = useMutation({
    mutationFn: async (data: EmailBindingCreate | EmailBindingUpdate) => {
      if (editingBinding) {
        return api.put(`/api/agent-integrations/agents/${agentId}/emails/${editingBinding.id}`, data);
      }
      return api.post(`/api/agent-integrations/agents/${agentId}/emails`, data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['email-bindings', agentId] });
      setDialogOpen(false);
      setEditingBinding(null);
    },
  });

  const deleteBinding = useMutation({
    mutationFn: async (id: number) =>
      api.delete(`/api/agent-integrations/agents/${agentId}/emails/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['email-bindings', agentId] }),
  });

  const openDialog = (binding?: EmailBinding) => {
    setConfigError(null);
    if (binding) {
      setEditingBinding(binding);
      setBindingForm({
        email_provider_id: binding.email_provider_id,
        provider_override_id: binding.provider_override_id ?? null,
        mailbox_id: binding.mailbox_id,
        mailbox_name: binding.mailbox_name || '',
        email_address: binding.email_address || '',
        can_read: binding.can_read,
        can_send: binding.can_send,
        can_reply: binding.can_reply,
        can_forward: binding.can_forward,
        can_delete: binding.can_delete,
        can_manage_labels: binding.can_manage_labels,
        can_manage_drafts: binding.can_manage_drafts,
        is_primary: binding.is_primary,
        binding_config: binding.binding_config || {},
      });
      setBindingConfigJson(JSON.stringify(binding.binding_config || {}, null, 2));
    } else {
      setEditingBinding(null);
      setBindingForm({
        email_provider_id: providers?.[0]?.id || 0,
        mailbox_id: 'inbox',
        mailbox_name: '',
        email_address: '',
        can_read: true,
        can_send: true,
        can_reply: true,
        can_forward: false,
        can_delete: false,
        can_manage_labels: true,
        can_manage_drafts: true,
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
        <Typography>Loading email bindings...</Typography>
      </Box>
    );
  }

  return (
    <Box sx={{ mt: 3 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
        <Typography variant="h6">Email Bindings</Typography>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => openDialog()}>
          Add Email
        </Button>
      </Box>

      {!providers || providers.length === 0 ? (
        <Alert severity="warning" sx={{ mb: 2 }}>
          No email providers configured. Set them up in Settings → Providers → Email Providers.
        </Alert>
      ) : null}

      {bindingsError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to load email bindings.
        </Alert>
      )}

      {(bindings || []).some((binding) => ['google_mail', 'microsoft_mail'].includes(binding.provider_name || '')) && (
        <Alert severity="info" sx={{ mb: 2 }}>
          OAuth-backed mailboxes should show `authenticated` before you rely on them for autonomous send or inbox processing.
        </Alert>
      )}

      <Grid container spacing={2}>
        {(bindings || []).map(binding => {
          const provider = providersById.get(binding.email_provider_id);
          const oauthStatus = binding.oauth_status || provider?.oauth_status || 'unknown';
          const watchStatus = provider?.watch_status || 'unconfigured';
          const isOAuthProvider = ['google_mail', 'microsoft_mail'].includes(binding.provider_name || provider?.provider_name || '');
          const infoFields = [
            { label: 'Provider', value: binding.provider_display_name || provider?.display_name || provider?.provider_name || binding.provider_name },
            { label: 'Mailbox', value: binding.mailbox_id },
            { label: 'Email', value: binding.email_address || '—' },
          ];

          if (isOAuthProvider) {
            infoFields.push({ label: 'OAuth', value: oauthStatus });
          }

          if (binding.connected_account_id) {
            infoFields.push({ label: 'Connected Account', value: String(binding.connected_account_id), monospace: true });
          }

          if (provider?.watch_id) {
            infoFields.push({ label: 'Watch', value: watchStatus });
          }

          return (
            <Grid key={binding.id} item xs={12} md={6}>
              <ProviderCard
                name={binding.mailbox_name || binding.mailbox_id}
                description="Email mailbox"
                leftBadges={[
                  {
                    label: binding.is_primary ? 'Primary' : 'Linked',
                    color: binding.is_primary ? 'warning' : 'default',
                  },
                  ...(binding.supports_inbound ? [{
                    label: 'Inbound',
                    color: 'info' as const,
                  }] : []),
                ]}
                rightBadges={[
                  ...(provider?.watch_id ? [{
                    label: watchStatus,
                    color: watchStatus === 'watching' ? 'success' as const : watchStatus === 'degraded' ? 'warning' as const : 'default' as const,
                  }] : []),
                  ...(isOAuthProvider ? [{
                    label: oauthStatus,
                    color: oauthStatus === 'authenticated' ? 'success' as const : 'warning' as const,
                  }] : []),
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
        <DialogTitle>{editingBinding ? 'Edit Email Binding' : 'Add Email Binding'}</DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 1 }}>
            <FormControl fullWidth sx={{ mb: 2 }}>
              <InputLabel>Provider</InputLabel>
              <Select
                value={bindingForm.email_provider_id}
                label="Provider"
                onChange={(e) => setBindingForm({ ...bindingForm, email_provider_id: Number(e.target.value) })}
              >
                {(providers || []).map(provider => (
                  <MenuItem key={provider.id} value={provider.id}>
                    {provider.display_name || provider.provider_name.toUpperCase()}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            {selectedProvider && ['google_mail', 'microsoft_mail'].includes(selectedProvider.provider_name) && selectedProvider.oauth_status !== 'authenticated' && (
              <Alert severity="warning" sx={{ mb: 2 }}>
                This provider is not authenticated yet. Complete the provider OAuth connection in Settings before relying on this mailbox binding.
              </Alert>
            )}

            <TextField
              label="Mailbox ID"
              value={bindingForm.mailbox_id}
              onChange={(e) => setBindingForm({ ...bindingForm, mailbox_id: e.target.value })}
              fullWidth
              sx={{ mb: 2 }}
            />

            <TextField
              label="Mailbox Name"
              value={bindingForm.mailbox_name || ''}
              onChange={(e) => setBindingForm({ ...bindingForm, mailbox_name: e.target.value })}
              fullWidth
              sx={{ mb: 2 }}
            />

            <TextField
              label="Email Address"
              value={bindingForm.email_address || ''}
              onChange={(e) => setBindingForm({ ...bindingForm, email_address: e.target.value })}
              fullWidth
              sx={{ mb: 2 }}
            />

            <TextField
              label="Binding Config (JSON)"
              value={bindingConfigJson}
              onChange={(e) => setBindingConfigJson(e.target.value)}
              fullWidth
              multiline
              minRows={3}
              sx={{ mb: 2 }}
            />

            {configError && <Alert severity="error" sx={{ mb: 2 }}>{configError}</Alert>}

            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.is_primary ?? false}
                  onChange={(e) => setBindingForm({ ...bindingForm, is_primary: e.target.checked })}
                />
              }
              label="Primary Mailbox"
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
                  checked={bindingForm.can_send ?? true}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_send: e.target.checked })}
                />
              }
              label="Send"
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
                  checked={bindingForm.can_forward ?? false}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_forward: e.target.checked })}
                />
              }
              label="Forward"
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDialogOpen(false)}>Cancel</Button>
          <Button variant="contained" onClick={handleSubmit}>Save</Button>
        </DialogActions>
      </GameDialog>

      <Box sx={{ mt: 2 }}>
        <Button size="small" href={`/ecosystem/${slug}/settings/email`}>
          Manage Email Providers
        </Button>
      </Box>
    </Box>
  );
}

