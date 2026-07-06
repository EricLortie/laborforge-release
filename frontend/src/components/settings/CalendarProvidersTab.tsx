import React, { useMemo, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import LinkIcon from '@mui/icons-material/Link'
import DisconnectIcon from '@mui/icons-material/Logout'
import TestIcon from '@mui/icons-material/PlayArrow'
import RefreshIcon from '@mui/icons-material/Refresh'
import DefaultIcon from '@mui/icons-material/Star'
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
  List,
  ListItem,
  ListItemText,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { GameDialog } from '../game'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import type { CalendarProvider } from '../../types'
import { ProviderCard } from '../card/ProviderCard'
import { useEcosystem } from '../EcosystemProvider'
import {
  coerceAvailableProviderTypes,
  getIntegrationReadiness,
  type IntegrationProviderType,
  IntegrationSurfaceHeader,
} from './IntegrationContract'


interface AvailableProviderTypesResponse {
  providers: IntegrationProviderType[];
}

interface CalendarRead {
  id: string;
  name: string;
  provider: string;
}

export default function CalendarProvidersTab() {
  const queryClient = useQueryClient();
  const { slug } = useEcosystem();

  const [openDialog, setOpenDialog] = useState(false);
  const [openTestDialog, setOpenTestDialog] = useState(false);
  const [selectedProvider, setSelectedProvider] = useState<CalendarProvider | null>(null);
  const [editingProvider, setEditingProvider] = useState<CalendarProvider | null>(null);
  const [configJson, setConfigJson] = useState('{}');
  const [configError, setConfigError] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<CalendarRead[] | null>(null);
  const [testError, setTestError] = useState<string | null>(null);

  const [formData, setFormData] = useState({
    provider_name: 'google_calendar',
    provider_config: {},
    is_default: false,
    is_active: true,
  });

  const { data: providers, isLoading, error } = useQuery({
    queryKey: ['calendar-providers'],
    queryFn: async () => (await api.get('/api/calendar-providers')).data as CalendarProvider[],
  });

  const { data: availableTypesResponse } = useQuery({
    queryKey: ['calendar-provider-types'],
    queryFn: async () =>
      (await api.get('/api/calendar-providers/available/types')).data as AvailableProviderTypesResponse,
  });

  const availableTypes = coerceAvailableProviderTypes(availableTypesResponse);

  const providerOptions = useMemo(() => {
    if (availableTypes.length > 0) {
      return availableTypes.map((provider) => ({
        provider_name: provider.type || provider.provider_name || 'unknown',
        display_name: provider.display_name || provider.name || provider.type || provider.provider_name || 'Unknown',
        description: provider.description || '',
        available: provider.available ?? true,
      }));
    }
    return [
      { provider_name: 'google_calendar', display_name: 'Google Calendar', description: '', available: true },
    ];
  }, [availableTypes]);

  const readiness = getIntegrationReadiness({
    catalogCount: providerOptions.length,
    configuredCount: providers?.length ?? 0,
    connectedCount: (providers || []).filter((provider) => provider.oauth_status === 'authenticated').length,
    degradedCount: (providers || []).filter((provider) => provider.watch_status === 'degraded').length,
  });
  const runtimeOutlookAvailable = providerOptions.some((provider) => provider.provider_name === 'microsoft_outlook');
  const watchSummary = {
    total: (providers || []).filter((provider) => Boolean(provider.watch_id)).length,
    watching: (providers || []).filter((provider) => provider.watch_status === 'watching').length,
    degraded: (providers || []).filter((provider) => provider.watch_status === 'degraded').length,
    paused: (providers || []).filter((provider) => provider.watch_status === 'paused').length,
    push: (providers || []).filter((provider) => provider.watch_mode === 'push').length,
    poll: (providers || []).filter((provider) => provider.watch_mode === 'poll').length,
    hybrid: (providers || []).filter((provider) => provider.watch_mode === 'hybrid').length,
  };

  const saveProviderMutation = useMutation({
    mutationFn: async (data: any) => {
      if (editingProvider) {
        return api.put(`/api/calendar-providers/${editingProvider.id}`, data);
      }
      return api.post('/api/calendar-providers', data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['calendar-providers'] });
      handleCloseDialog();
    },
  });

  const deleteProviderMutation = useMutation({
    mutationFn: async (id: number) => api.delete(`/api/calendar-providers/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['calendar-providers'] }),
  });

  const setDefaultMutation = useMutation({
    mutationFn: async (id: number) => api.put(`/api/calendar-providers/${id}`, { is_default: true }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['calendar-providers'] }),
  });

  const connectMutation = useMutation({
    mutationFn: async (provider: CalendarProvider) => {
      const redirectUri = `${window.location.origin}/oauth/integration/callback?provider_type=calendar&provider_id=${provider.id}&ecosystem_slug=${slug}`;
      const response = await api.get(`/api/calendar-providers/${provider.id}/oauth/url`, {
        params: { redirect_uri: redirectUri },
      });
      return response.data as { authorization_url: string };
    },
    onSuccess: (data) => {
      window.location.href = data.authorization_url;
    },
  });

  const refreshMutation = useMutation({
    mutationFn: async (id: number) => api.post(`/api/calendar-providers/${id}/oauth/refresh`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['calendar-providers'] }),
  });

  const disconnectMutation = useMutation({
    mutationFn: async (id: number) => api.delete(`/api/calendar-providers/${id}/oauth`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['calendar-providers'] }),
  });

  const testMutation = useMutation({
    mutationFn: async (id: number) => api.get(`/api/calendar-providers/${id}/calendars`),
    onSuccess: (response) => {
      setTestResults(response.data as CalendarRead[]);
      setTestError(null);
    },
    onError: (err: any) => {
      setTestResults(null);
      setTestError(err?.response?.data?.detail || 'Calendar test failed');
    },
  });

  const handleOpenDialog = (provider?: CalendarProvider) => {
    setConfigError(null);
    if (provider) {
      setEditingProvider(provider);
      setFormData({
        provider_name: provider.provider_name,
        provider_config: provider.provider_config || {},
        is_default: provider.is_default,
        is_active: provider.is_active,
      });
      setConfigJson(JSON.stringify(provider.provider_config || {}, null, 2));
    } else {
      setEditingProvider(null);
      setFormData({
        provider_name: providerOptions[0]?.provider_name || 'google_calendar',
        provider_config: {},
        is_default: false,
        is_active: true,
      });
      setConfigJson('{}');
    }
    setOpenDialog(true);
  };

  const handleCloseDialog = () => {
    setOpenDialog(false);
    setEditingProvider(null);
    setConfigError(null);
  };

  const handleSubmit = () => {
    try {
      const parsedConfig = configJson ? JSON.parse(configJson) : {};
      setConfigError(null);
      saveProviderMutation.mutate({
        ...formData,
        provider_config: parsedConfig,
      });
    } catch (e) {
      setConfigError('Provider config must be valid JSON.');
    }
  };

  const handleOpenTestDialog = (provider: CalendarProvider) => {
    setSelectedProvider(provider);
    setOpenTestDialog(true);
    setTestResults(null);
    setTestError(null);
    testMutation.mutate(provider.id);
  };

  if (isLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography>Loading calendar providers...</Typography>
      </Box>
    );
  }

  if (error) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">Failed to load calendar providers.</Alert>
      </Box>
    );
  }

  return (
    <Box>
      <IntegrationSurfaceHeader
        title="Calendar Providers"
        description="OAuth-backed calendar integrations for schedules, event creation, and availability checks."
        readiness={readiness}
        lifecycle={{
          catalogCount: providerOptions.length,
          configuredCount: providers?.length ?? 0,
          connectedCount: (providers || []).filter((provider) => provider.oauth_status === 'authenticated').length,
          degradedCount: (providers || []).filter((provider) => provider.watch_status === 'degraded').length,
        }}
        connectionModel="Create a provider record, complete OAuth, then keep the connected account healthy through a calendar watch and periodic sync checks."
        verificationModel="Treat a provider as verified only after calendar listing succeeds and the watch enters a healthy monitored state."
        agentHandoff="After connection, bind specific calendars to agents in the agent editor."
        watchSummary={watchSummary}
        warning={
          watchSummary.degraded > 0
            ? 'One or more calendar watches are degraded. Re-test the provider connection before relying on agent scheduling.'
            : runtimeOutlookAvailable
            ? undefined
            : 'Only Google Calendar is runtime-available here. Outlook should remain treated as provisioned until its runtime client is fully implemented.'
        }
        hubPath={`/ecosystem/${slug}/settings/integrations`}
        agentsPath={`/ecosystem/${slug}/agents`}
      />
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
        <Typography variant="h5">Calendar Providers</Typography>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => handleOpenDialog()}>
          Add Provider
        </Button>
      </Box>

      <Grid container spacing={2}>
        {(providers || []).map(provider => {
          const statusColor =
            provider.oauth_status === 'authenticated' ? 'success' : provider.oauth_status === 'needs_auth' ? 'warning' : 'default';
          const watchColor =
            provider.watch_status === 'watching' ? 'success' : provider.watch_status === 'degraded' ? 'warning' : 'default';
          const scopes = (provider.oauth_scopes || []).length;

          return (
            <Grid item xs={12} md={6} lg={4} key={provider.id}>
              <ProviderCard
                name={provider.provider_name.toUpperCase()}
                description="Calendar integration"
                leftBadges={[
                  {
                    label: provider.is_active ? 'Active' : 'Inactive',
                    color: provider.is_active ? 'success' : 'default',
                  },
                  ...(provider.watch_id ? [{
                    label: provider.watch_status || 'configured',
                    color: watchColor as 'success' | 'warning' | 'default',
                  }] : []),
                  ...(provider.is_default ? [{ label: 'Default', color: 'warning' as const }] : []),
                ]}
                rightBadges={[
                  {
                    label: provider.oauth_status || 'needs_auth',
                    color: statusColor,
                  },
                  ...(provider.watch_mode ? [{
                    label: provider.watch_mode.toUpperCase(),
                    variant: 'outlined' as const,
                  }] : []),
                ]}
                infoFields={[
                  { label: 'Scopes', value: scopes },
                  ...(provider.connected_account_id ? [{ label: 'Connected Account', value: String(provider.connected_account_id), monospace: true }] : []),
                  ...(provider.default_calendar_id ? [{ label: 'Default Calendar', value: provider.default_calendar_id, monospace: true }] : []),
                  ...(provider.last_sync_at ? [{ label: 'Last Sync', value: new Date(provider.last_sync_at).toLocaleString() }] : []),
                  ...(provider.watch_next_sync_at ? [{ label: 'Next Sync', value: new Date(provider.watch_next_sync_at).toLocaleString() }] : []),
                  ...(provider.sync_error ? [{ label: 'Sync Error', value: provider.sync_error }] : []),
                  { label: 'Provider ID', value: provider.id, monospace: true },
                ]}
                actions={[
                  {
                    label: 'Connect',
                    icon: <LinkIcon />,
                    onClick: () => connectMutation.mutate(provider),
                    disabled: provider.oauth_status === 'authenticated',
                  },
                  {
                    label: 'Refresh',
                    icon: <RefreshIcon />,
                    onClick: () => refreshMutation.mutate(provider.id),
                    disabled: provider.oauth_status !== 'authenticated',
                  },
                  {
                    label: 'Disconnect',
                    icon: <DisconnectIcon />,
                    onClick: () => disconnectMutation.mutate(provider.id),
                    disabled: provider.oauth_status !== 'authenticated',
                  },
                  {
                    label: 'Test',
                    icon: <TestIcon />,
                    onClick: () => handleOpenTestDialog(provider),
                    disabled: provider.oauth_status !== 'authenticated',
                  },
                  {
                    label: 'Edit',
                    icon: <EditIcon />,
                    onClick: () => handleOpenDialog(provider),
                  },
                  {
                    label: 'Delete',
                    icon: <DeleteIcon />,
                    color: 'error',
                    onClick: () => deleteProviderMutation.mutate(provider.id),
                  },
                  {
                    label: 'Set Default',
                    icon: <DefaultIcon />,
                    onClick: () => setDefaultMutation.mutate(provider.id),
                    disabled: provider.is_default,
                  },
                ]}
              />
            </Grid>
          );
        })}
      </Grid>

      {/* Provider Dialog */}
      <GameDialog compat open={openDialog} onClose={handleCloseDialog} maxWidth="sm" fullWidth>
        <DialogTitle>{editingProvider ? 'Edit Calendar Provider' : 'Add Calendar Provider'}</DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 1 }}>
            <FormControl fullWidth sx={{ mb: 2 }}>
              <InputLabel>Provider</InputLabel>
              <Select
                value={formData.provider_name}
                label="Provider"
                onChange={(e) => setFormData({ ...formData, provider_name: String(e.target.value) })}
              >
                {providerOptions.filter((option) => option.available).map(option => (
                  <MenuItem key={option.provider_name} value={option.provider_name}>
                    {option.display_name || option.provider_name}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            <TextField
              label="Provider Config (JSON)"
              value={configJson}
              onChange={(e) => setConfigJson(e.target.value)}
              fullWidth
              multiline
              minRows={6}
              sx={{ mb: 2 }}
            />

            {configError && <Alert severity="error" sx={{ mb: 2 }}>{configError}</Alert>}

            <FormControlLabel
              control={
                <Switch
                  checked={formData.is_active ?? true}
                  onChange={(e) => setFormData({ ...formData, is_active: e.target.checked })}
                />
              }
              label="Active"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={formData.is_default ?? false}
                  onChange={(e) => setFormData({ ...formData, is_default: e.target.checked })}
                />
              }
              label="Default Provider"
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseDialog}>Cancel</Button>
          <Button onClick={handleSubmit} variant="contained">Save</Button>
        </DialogActions>
      </GameDialog>

      {/* Test Dialog */}
      <GameDialog compat open={openTestDialog} onClose={() => setOpenTestDialog(false)} maxWidth="sm" fullWidth>
        <DialogTitle>Calendar Provider Test</DialogTitle>
        <DialogContent>
          {testError && <Alert severity="error" sx={{ mb: 2 }}>{testError}</Alert>}
          {testResults && (
            <>
              <Typography variant="body2" sx={{ mb: 2 }}>
                Found {testResults.length} calendars.
              </Typography>
              <List dense>
                {testResults.map(item => (
                  <ListItem key={item.id}>
                    <ListItemText primary={item.name} secondary={item.id} />
                  </ListItem>
                ))}
              </List>
            </>
          )}
          {!testResults && !testError && (
            <Typography variant="body2">Running test...</Typography>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpenTestDialog(false)}>Close</Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}

