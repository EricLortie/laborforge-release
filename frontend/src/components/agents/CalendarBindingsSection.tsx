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
import type { CalendarBinding, CalendarBindingCreate, CalendarBindingUpdate, CalendarProvider } from '../../types'
import { ProviderCard } from '../card/ProviderCard'


interface CalendarBindingsSectionProps {
  agentId: number;
}

export default function CalendarBindingsSection({ agentId }: CalendarBindingsSectionProps) {
  const queryClient = useQueryClient();

  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingBinding, setEditingBinding] = useState<CalendarBinding | null>(null);
  const [bindingConfigJson, setBindingConfigJson] = useState('{}');
  const [configError, setConfigError] = useState<string | null>(null);

  const [bindingForm, setBindingForm] = useState<CalendarBindingCreate>({
    calendar_provider_id: 0,
    calendar_id: 'primary',
    calendar_name: '',
    can_read: true,
    can_write: true,
    can_delete: false,
    can_manage_attendees: true,
    is_primary: false,
    binding_config: {},
  });

  const { data: providers, isLoading: providersLoading } = useQuery({
    queryKey: ['calendar-providers'],
    queryFn: async () => (await api.get('/api/calendar-providers')).data as CalendarProvider[],
  });

  const { data: bindings, isLoading: bindingsLoading, error: bindingsError } = useQuery({
    queryKey: ['calendar-bindings', agentId],
    queryFn: async () =>
      (await api.get(`/api/agent-integrations/agents/${agentId}/calendars`)).data as CalendarBinding[],
  });

  const providersById = useMemo(() => {
    const map = new Map<number, CalendarProvider>();
    (providers || []).forEach(p => map.set(p.id, p));
    return map;
  }, [providers]);

  const saveBinding = useMutation({
    mutationFn: async (data: CalendarBindingCreate | CalendarBindingUpdate) => {
      if (editingBinding) {
        return api.put(`/api/agent-integrations/agents/${agentId}/calendars/${editingBinding.id}`, data);
      }
      return api.post(`/api/agent-integrations/agents/${agentId}/calendars`, data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['calendar-bindings', agentId] });
      setDialogOpen(false);
      setEditingBinding(null);
    },
  });

  const deleteBinding = useMutation({
    mutationFn: async (id: number) =>
      api.delete(`/api/agent-integrations/agents/${agentId}/calendars/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['calendar-bindings', agentId] }),
  });

  const openDialog = (binding?: CalendarBinding) => {
    setConfigError(null);
    if (binding) {
      setEditingBinding(binding);
      setBindingForm({
        calendar_provider_id: binding.calendar_provider_id,
        provider_override_id: binding.provider_override_id ?? null,
        calendar_id: binding.calendar_id,
        calendar_name: binding.calendar_name || '',
        can_read: binding.can_read,
        can_write: binding.can_write,
        can_delete: binding.can_delete,
        can_manage_attendees: binding.can_manage_attendees,
        is_primary: binding.is_primary,
        binding_config: binding.binding_config || {},
      });
      setBindingConfigJson(JSON.stringify(binding.binding_config || {}, null, 2));
    } else {
      setEditingBinding(null);
      setBindingForm({
        calendar_provider_id: providers?.[0]?.id || 0,
        calendar_id: 'primary',
        calendar_name: '',
        can_read: true,
        can_write: true,
        can_delete: false,
        can_manage_attendees: true,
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
        <Typography>Loading calendar bindings...</Typography>
      </Box>
    );
  }

  return (
    <Box sx={{ mt: 3 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
        <Typography variant="h6">Calendar Bindings</Typography>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => openDialog()}>
          Add Calendar
        </Button>
      </Box>

      {!providers || providers.length === 0 ? (
        <Alert severity="warning" sx={{ mb: 2 }}>
          No calendar providers configured. Connect a calendar provider before binding.
        </Alert>
      ) : null}

      {bindingsError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to load calendar bindings.
        </Alert>
      )}

      {(bindings || []).some((binding) => ['google_calendar', 'microsoft_outlook'].includes(binding.provider_name || '')) && (
        <Alert severity="info" sx={{ mb: 2 }}>
          OAuth-backed calendars should show `authenticated` and a healthy watch before you rely on them for autonomous scheduling.
        </Alert>
      )}

      <Grid container spacing={2}>
        {(bindings || []).map(binding => {
          const provider = providersById.get(binding.calendar_provider_id);
          const oauthStatus = binding.oauth_status || provider?.oauth_status || 'unknown';
          const watchStatus = provider?.watch_status || 'unconfigured';
          const infoFields = [
            { label: 'Provider', value: provider?.display_name || provider?.provider_name || binding.provider_name },
            { label: 'Calendar ID', value: binding.calendar_id },
          ];

          if (oauthStatus !== 'unknown') {
            infoFields.push({ label: 'OAuth', value: oauthStatus });
          }

          if (binding.connected_account_id || provider?.connected_account_id) {
            infoFields.push({
              label: 'Connected Account',
              value: String(binding.connected_account_id || provider?.connected_account_id),
              monospace: true,
            });
          }

          if (provider?.watch_id) {
            infoFields.push({ label: 'Watch', value: watchStatus });
          }

          return (
            <Grid key={binding.id} item xs={12} md={6}>
              <ProviderCard
                name={binding.calendar_name || binding.calendar_id}
                description="Calendar"
                leftBadges={[
                  {
                    label: binding.is_primary ? 'Primary' : 'Linked',
                    color: binding.is_primary ? 'warning' : 'default',
                  },
                ]}
                rightBadges={[
                  ...(provider?.watch_id ? [{
                    label: watchStatus,
                    color: watchStatus === 'watching' ? 'success' as const : watchStatus === 'degraded' ? 'warning' as const : 'default' as const,
                  }] : []),
                  ...(oauthStatus !== 'unknown' ? [{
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
        <DialogTitle>{editingBinding ? 'Edit Calendar Binding' : 'Add Calendar Binding'}</DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 1 }}>
            <FormControl fullWidth sx={{ mb: 2 }}>
              <InputLabel>Provider</InputLabel>
              <Select
                value={bindingForm.calendar_provider_id}
                label="Provider"
                onChange={(e) =>
                  setBindingForm({ ...bindingForm, calendar_provider_id: Number(e.target.value) })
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
              label="Calendar ID"
              value={bindingForm.calendar_id}
              onChange={(e) => setBindingForm({ ...bindingForm, calendar_id: e.target.value })}
              fullWidth
              sx={{ mb: 2 }}
            />

            <TextField
              label="Calendar Name"
              value={bindingForm.calendar_name || ''}
              onChange={(e) => setBindingForm({ ...bindingForm, calendar_name: e.target.value })}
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
              label="Primary Calendar"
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
                  checked={bindingForm.can_write ?? true}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_write: e.target.checked })}
                />
              }
              label="Write"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.can_manage_attendees ?? true}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_manage_attendees: e.target.checked })}
                />
              }
              label="Manage Attendees"
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDialogOpen(false)}>Cancel</Button>
          <Button variant="contained" onClick={handleSubmit}>Save</Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}

