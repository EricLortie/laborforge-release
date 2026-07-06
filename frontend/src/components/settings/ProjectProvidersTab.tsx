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
import type { ProjectProvider } from '../../types'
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

interface ProjectRead {
  id: string;
  name: string;
  key?: string;
}

export default function ProjectProvidersTab() {
  const queryClient = useQueryClient();
  const { slug } = useEcosystem();

  const [openDialog, setOpenDialog] = useState(false);
  const [openTestDialog, setOpenTestDialog] = useState(false);
  const [selectedProvider, setSelectedProvider] = useState<ProjectProvider | null>(null);
  const [editingProvider, setEditingProvider] = useState<ProjectProvider | null>(null);
  const [configJson, setConfigJson] = useState('{}');
  const [configError, setConfigError] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<ProjectRead[] | null>(null);
  const [testError, setTestError] = useState<string | null>(null);

  const [formData, setFormData] = useState({
    provider_name: 'linear',
    provider_config: {},
    is_default: false,
    is_active: true,
  });

  const { data: providers, isLoading, error } = useQuery({
    queryKey: ['project-providers'],
    queryFn: async () => (await api.get('/api/project-providers')).data as ProjectProvider[],
  });

  const { data: availableTypesResponse } = useQuery({
    queryKey: ['project-provider-types'],
    queryFn: async () =>
      (await api.get('/api/project-providers/available/types')).data as AvailableProviderTypesResponse,
  });

  const availableTypes = coerceAvailableProviderTypes(availableTypesResponse);

  const providerOptions = useMemo(() => {
    if (availableTypes.length > 0) {
      return availableTypes.map((provider) => ({
        provider_name: provider.type || provider.provider_name || 'unknown',
        display_name: provider.display_name || provider.name || provider.type || provider.provider_name || 'Unknown',
        description: provider.description || '',
        available: provider.available ?? true,
        oauth_required: provider.oauth_required ?? true,
      }));
    }
    return [
      { provider_name: 'internal', display_name: 'Internal Projects', description: '', available: true, oauth_required: false },
      { provider_name: 'linear', display_name: 'Linear', description: '', available: true, oauth_required: true },
      { provider_name: 'jira', display_name: 'Jira', description: '', available: true, oauth_required: true },
      { provider_name: 'github_issues', display_name: 'GitHub Issues', description: '', available: true, oauth_required: true },
    ];
  }, [availableTypes]);

  const providerMetadata = useMemo(
    () =>
      new Map(
        providerOptions.map((provider) => [provider.provider_name, provider])
      ),
    [providerOptions]
  );

  const readiness = getIntegrationReadiness({
    catalogCount: providerOptions.length,
    configuredCount: providers?.length ?? 0,
    connectedCount: (providers || []).filter((provider) => {
      const status = provider.oauth_status ?? '';
      return status === 'authenticated' || status === 'not_required';
    }).length,
  });

  const saveProviderMutation = useMutation({
    mutationFn: async (data: any) => {
      if (editingProvider) {
        return api.put(`/api/project-providers/${editingProvider.id}`, data);
      }
      return api.post('/api/project-providers', data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['project-providers'] });
      handleCloseDialog();
    },
  });

  const deleteProviderMutation = useMutation({
    mutationFn: async (id: number) => api.delete(`/api/project-providers/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['project-providers'] }),
  });

  const setDefaultMutation = useMutation({
    mutationFn: async (id: number) => api.put(`/api/project-providers/${id}`, { is_default: true }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['project-providers'] }),
  });

  const connectMutation = useMutation({
    mutationFn: async (provider: ProjectProvider) => {
      const redirectUri = `${window.location.origin}/oauth/integration/callback?provider_type=project&provider_id=${provider.id}&ecosystem_slug=${slug}`;
      const response = await api.get(`/api/project-providers/${provider.id}/oauth/url`, {
        params: { redirect_uri: redirectUri },
      });
      return response.data as { authorization_url: string };
    },
    onSuccess: (data) => {
      window.location.href = data.authorization_url;
    },
  });

  const refreshMutation = useMutation({
    mutationFn: async (id: number) => api.post(`/api/project-providers/${id}/oauth/refresh`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['project-providers'] }),
  });

  const disconnectMutation = useMutation({
    mutationFn: async (id: number) => api.delete(`/api/project-providers/${id}/oauth`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['project-providers'] }),
  });

  const testMutation = useMutation({
    mutationFn: async (id: number) => api.get(`/api/project-providers/${id}/projects`),
    onSuccess: (response) => {
      setTestResults(response.data as ProjectRead[]);
      setTestError(null);
    },
    onError: (err: any) => {
      setTestResults(null);
      setTestError(err?.response?.data?.detail || 'Project test failed');
    },
  });

  const handleOpenDialog = (provider?: ProjectProvider) => {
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
        provider_name: providerOptions[0]?.provider_name || 'linear',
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

  const handleOpenTestDialog = (provider: ProjectProvider) => {
    setSelectedProvider(provider);
    setOpenTestDialog(true);
    setTestResults(null);
    setTestError(null);
    testMutation.mutate(provider.id);
  };

  if (isLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography>Loading project providers...</Typography>
      </Box>
    );
  }

  if (error) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">Failed to load project providers.</Alert>
      </Box>
    );
  }

  return (
    <Box>
      <IntegrationSurfaceHeader
        title="Project Providers"
        description="Internal and external project systems for issues, workflow state, and team coordination."
        readiness={readiness}
        lifecycle={{
          catalogCount: providerOptions.length,
          configuredCount: providers?.length ?? 0,
          connectedCount: (providers || []).filter((provider) => {
            const status = provider.oauth_status ?? '';
            return status === 'authenticated' || status === 'not_required';
          }).length,
        }}
        connectionModel="Use the internal provider immediately or create an external provider and complete OAuth before testing."
        verificationModel="Treat the stream as verified only after listing projects succeeds for the target workspace."
        agentHandoff="Bind specific teams or projects to the agents that should act against them."
        note="Internal Projects is the strongest baseline. External providers should still be treated as stream-specific until tested."
        hubPath={`/ecosystem/${slug}/settings/integrations`}
        agentsPath={`/ecosystem/${slug}/agents`}
      />
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
        <Typography variant="h5">Project Providers</Typography>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => handleOpenDialog()}>
          Add Provider
        </Button>
      </Box>

      <Grid container spacing={2}>
        {(providers || []).map(provider => {
          const providerInfo = providerMetadata.get(provider.provider_name);
          const oauthRequired = providerInfo?.oauth_required ?? provider.provider_name !== 'internal';
          const statusColor =
            provider.oauth_status === 'authenticated' || provider.oauth_status === 'not_required'
              ? 'success'
              : provider.oauth_status === 'needs_auth'
                ? 'warning'
                : 'default';
          const scopes = (provider.oauth_scopes || []).length;

          return (
            <Grid item xs={12} md={6} lg={4} key={provider.id}>
              <ProviderCard
                name={provider.provider_name.toUpperCase()}
                description="Project management integration"
                leftBadges={[
                  {
                    label: provider.is_active ? 'Active' : 'Inactive',
                    color: provider.is_active ? 'success' : 'default',
                  },
                  ...(provider.is_default ? [{ label: 'Default', color: 'warning' as const }] : []),
                ]}
                rightBadges={[
                  {
                    label: provider.oauth_status || 'needs_auth',
                    color: statusColor,
                  },
                ]}
                infoFields={[
                  { label: 'Scopes', value: scopes },
                  { label: 'Bindings', value: provider.binding_count ?? 0 },
                  { label: 'Blocked Agents', value: provider.blocked_agent_count ?? 0 },
                  { label: 'Provider ID', value: provider.id, monospace: true },
                ]}
                actions={[
                  {
                    label: 'Connect',
                    icon: <LinkIcon />,
                    onClick: () => connectMutation.mutate(provider),
                    disabled: !oauthRequired || provider.oauth_status === 'authenticated' || provider.oauth_status === 'not_required',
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
                    disabled: !['authenticated', 'not_required'].includes(provider.oauth_status || ''),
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
        <DialogTitle>{editingProvider ? 'Edit Project Provider' : 'Add Project Provider'}</DialogTitle>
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
        <DialogTitle>Project Provider Test</DialogTitle>
        <DialogContent>
          {testError && <Alert severity="error" sx={{ mb: 2 }}>{testError}</Alert>}
          {testResults && (
            <>
              <Typography variant="body2" sx={{ mb: 2 }}>
                Found {testResults.length} projects.
              </Typography>
              <List dense>
                {testResults.map(item => (
                  <ListItem key={item.id}>
                    <ListItemText primary={item.name} secondary={item.key || item.id} />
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

