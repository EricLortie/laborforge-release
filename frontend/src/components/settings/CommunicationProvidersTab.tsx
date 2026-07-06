import React, { useMemo, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import SendIcon from '@mui/icons-material/Send'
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
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { GameChip, GameDialog } from '../game'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import type {
  Agent,
  CommunicationProvider,
  CommunicationProviderCreate,
  CommunicationProviderUpdate,
  TestCommunicationRequest,
} from '../../types'
import { ProviderCard } from '../card/ProviderCard'
import { useEcosystem } from '../EcosystemProvider'
import {
  coerceAvailableProviderTypes,
  getIntegrationReadiness,
  IntegrationSurfaceHeader,
  type IntegrationProviderType,
} from './IntegrationContract'

interface AvailableProviderTypesResponse {
  providers: IntegrationProviderType[];
}

export default function CommunicationProvidersTab() {
  const queryClient = useQueryClient();
  const { id: ecosystemId, slug } = useEcosystem();

  const [openDialog, setOpenDialog] = useState(false);
  const [openTestDialog, setOpenTestDialog] = useState(false);
  const [selectedProvider, setSelectedProvider] = useState<CommunicationProvider | null>(null);
  const [editingProvider, setEditingProvider] = useState<CommunicationProvider | null>(null);
  const [configJson, setConfigJson] = useState('{}');
  const [configError, setConfigError] = useState<string | null>(null);

  const [formData, setFormData] = useState<CommunicationProviderCreate>({
    provider_name: 'slack',
    provider_config: {},
    is_default: false,
    is_active: true,
    agent_id: null,
    oauth_status: 'needs_auth',
    oauth_scopes: [],
    capabilities: {},
  });

  const [testPayload, setTestPayload] = useState<TestCommunicationRequest>({
    channel_id: '',
    message: 'LaborForge communication provider test.',
  });

  const { data: providers, isLoading, error } = useQuery({
    queryKey: ['communication-providers'],
    queryFn: async () => {
      const response = await api.get('/api/communication-providers');
      return response.data as CommunicationProvider[];
    },
  });

  const { data: agents } = useQuery({
    queryKey: ['agents-for-communication-providers'],
    queryFn: async () => {
      const response = await api.get('/api/agents');
      return response.data as Agent[];
    },
  });

  const { data: availableTypesResponse } = useQuery({
    queryKey: ['communication-provider-types'],
    queryFn: async () =>
      (await api.get('/api/communication-providers/available/types')).data as AvailableProviderTypesResponse,
  });

  const providerOptions = useMemo(() => {
    const availableTypes = coerceAvailableProviderTypes(availableTypesResponse);
    if (availableTypes.length > 0) {
      return availableTypes.map((provider) => ({
        value: provider.type || provider.provider_name || 'unknown',
        label: provider.display_name || provider.name || provider.type || provider.provider_name || 'Unknown',
        oauth_required: provider.oauth_required ?? true,
      }));
    }
    return [
      { value: 'slack', label: 'Slack', oauth_required: true },
      { value: 'node', label: 'Node (Edge/Federated)', oauth_required: false },
    ];
  }, [availableTypesResponse]);

  const agentsById = useMemo(() => {
    const map = new Map<number, Agent>();
    (agents || []).forEach(agent => map.set(agent.id, agent));
    return map;
  }, [agents]);

  const saveProviderMutation = useMutation({
    mutationFn: async (data: CommunicationProviderCreate | CommunicationProviderUpdate) => {
      if (editingProvider) {
        return api.put(`/api/communication-providers/${editingProvider.id}`, data);
      }
      return api.post('/api/communication-providers', data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['communication-providers'] });
      handleCloseDialog();
    },
  });

  const deleteProviderMutation = useMutation({
    mutationFn: async (id: number) => api.delete(`/api/communication-providers/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['communication-providers'] }),
  });

  const testProviderMutation = useMutation({
    mutationFn: async (data: { provider_id: number; test_request: TestCommunicationRequest }) => {
      return api.post(`/api/communication-providers/${data.provider_id}/test`, data.test_request);
    },
    onSuccess: () => {
      setOpenTestDialog(false);
      setTestPayload({ channel_id: '', message: 'LaborForge communication provider test.' });
    },
  });

  const setDefaultMutation = useMutation({
    mutationFn: async (id: number) => {
      return api.put(`/api/communication-providers/${id}`, { is_default: true });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['communication-providers'] });
    },
  });

  const handleOpenDialog = (provider?: CommunicationProvider) => {
    setConfigError(null);
    if (provider) {
      setEditingProvider(provider);
      setFormData({
        provider_name: provider.provider_name,
        provider_config: provider.provider_config || {},
        is_default: provider.is_default,
        is_active: provider.is_active,
        agent_id: provider.agent_id ?? null,
        oauth_status: provider.oauth_status || 'needs_auth',
        oauth_scopes: provider.oauth_scopes || [],
        capabilities: provider.capabilities || {},
      });
      setConfigJson(JSON.stringify(provider.provider_config || {}, null, 2));
    } else {
      setEditingProvider(null);
      setFormData({
        provider_name: 'slack',
        provider_config: {},
        is_default: false,
        is_active: true,
        agent_id: null,
        oauth_status: 'needs_auth',
        oauth_scopes: [],
        capabilities: {},
      });
      setConfigJson('{}');
    }
    setOpenDialog(true);
  };

  const handleCloseDialog = () => {
    setOpenDialog(false);
    setEditingProvider(null);
    setConfigError(null);
    setConfigJson('{}');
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

  const handleDelete = (id: number) => {
    if (window.confirm('Are you sure you want to delete this communication provider?')) {
      deleteProviderMutation.mutate(id);
    }
  };

  const handleOpenTestDialog = (provider: CommunicationProvider) => {
    setSelectedProvider(provider);
    setOpenTestDialog(true);
  };

  const handleTestProvider = () => {
    if (selectedProvider) {
      testProviderMutation.mutate({
        provider_id: selectedProvider.id,
        test_request: testPayload,
      });
    }
  };

  const buildWebhookUrl = (provider: CommunicationProvider) => {
    if (!ecosystemId) return '';
    const origin = window.location.origin;
    return `${origin}/api/webhooks/communication/${ecosystemId}/${provider.provider_name}?provider_id=${provider.id}`;
  };

  if (isLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography>Loading communication providers...</Typography>
      </Box>
    );
  }

  if (error) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">Failed to load communication providers.</Alert>
      </Box>
    );
  }

  return (
    <Box>
      <IntegrationSurfaceHeader
        title="Communication Providers"
        description="Messaging and chat connections for channel delivery, webhook routing, and agent-specific communication surfaces."
        readiness={getIntegrationReadiness({
          catalogCount: providerOptions.length,
          configuredCount: providers?.length ?? 0,
          connectedCount: (providers || []).filter((provider) =>
            ['authenticated', 'connected', 'not_required'].includes(provider.oauth_status || '')
          ).length,
        })}
        lifecycle={{
          catalogCount: providerOptions.length,
          configuredCount: providers?.length ?? 0,
          connectedCount: (providers || []).filter((provider) =>
            ['authenticated', 'connected', 'not_required'].includes(provider.oauth_status || '')
          ).length,
        }}
        connectionModel="Create a provider, supply its manual configuration, then validate delivery with the built-in test action."
        verificationModel="Do not call a communication provider verified until the target channel or webhook receives a successful test."
        agentHandoff="Bind channels and per-agent overrides after the ecosystem provider is configured."
        note="Communication integrations carry readiness metadata today, but their connect UX is still more manual than the calendar and project OAuth flows."
        hubPath={`/ecosystem/${slug}/settings/integrations`}
        agentsPath={`/ecosystem/${slug}/agents`}
      />
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
        <Typography variant="h5">Communication Providers</Typography>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => handleOpenDialog()}>
          Add Provider
        </Button>
      </Box>

      <Grid container spacing={2}>
        {(providers || []).map(provider => {
          const agent = provider.agent_id ? agentsById.get(provider.agent_id) : undefined;
          const infoFields = [
            { label: 'Provider', value: provider.provider_name },
            { label: 'Agent Scope', value: agent ? agent.name : 'Ecosystem' },
            { label: 'Bindings', value: provider.binding_count ?? 0 },
            { label: 'Blocked Agents', value: provider.blocked_agent_count ?? 0 },
            { label: 'Webhook', value: buildWebhookUrl(provider), monospace: true },
          ];

          const capabilities = Object.entries(provider.capabilities || {})
            .filter(([, enabled]) => Boolean(enabled))
            .map(([capability]) => ({ label: capability, color: 'primary' as const }));
          return (
            <Grid item xs={12} md={6} lg={4} key={provider.id}>
              <ProviderCard
                name={provider.provider_name.toUpperCase()}
                description={provider.agent_id ? 'Agent-specific connection' : 'Ecosystem connection'}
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
                    color: provider.oauth_status === 'connected' || provider.oauth_status === 'authenticated' || provider.oauth_status === 'not_required'
                      ? 'success'
                      : 'warning',
                  },
                ]}
                infoFields={infoFields}
                capabilities={capabilities}
                actions={[
                  {
                    label: 'Test',
                    icon: <SendIcon />,
                    onClick: () => handleOpenTestDialog(provider),
                    disabled: !['authenticated', 'connected', 'not_required'].includes(provider.oauth_status || ''),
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
                    onClick: () => handleDelete(provider.id),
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
        <DialogTitle>{editingProvider ? 'Edit Communication Provider' : 'Add Communication Provider'}</DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 1 }}>
            <FormControl fullWidth sx={{ mb: 2 }}>
              <InputLabel>Provider</InputLabel>
              <Select
                value={formData.provider_name}
                label="Provider"
                onChange={(e) => setFormData({ ...formData, provider_name: String(e.target.value) })}
              >
                {providerOptions.map(option => (
                  <MenuItem key={option.value} value={option.value}>{option.label}</MenuItem>
                ))}
              </Select>
            </FormControl>

            <FormControl fullWidth sx={{ mb: 2 }}>
              <InputLabel>Agent Scope</InputLabel>
              <Select
                value={formData.agent_id ?? ''}
                label="Agent Scope"
                onChange={(e) => {
                  const value = e.target.value;
                  setFormData({ ...formData, agent_id: value === '' ? null : Number(value) });
                }}
              >
                <MenuItem value="">Ecosystem (default)</MenuItem>
                {(agents || []).map(agent => (
                  <MenuItem key={agent.id} value={agent.id}>{agent.name}</MenuItem>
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
              helperText="Include bot_token/access_token, signing_secret, or node shared_secret/response endpoints."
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
        <DialogTitle>Test Communication Provider</DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 1 }}>
            <TextField
              label="Channel ID"
              value={testPayload.channel_id}
              onChange={(e) => setTestPayload({ ...testPayload, channel_id: e.target.value })}
              fullWidth
              sx={{ mb: 2 }}
            />
            <TextField
              label="Message"
              value={testPayload.message}
              onChange={(e) => setTestPayload({ ...testPayload, message: e.target.value })}
              fullWidth
              multiline
              minRows={3}
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpenTestDialog(false)}>Cancel</Button>
          <Button onClick={handleTestProvider} variant="contained" startIcon={<SendIcon />}>
            Send Test
          </Button>
        </DialogActions>
      </GameDialog>

      {providers && providers.length === 0 && (
        <Box sx={{ mt: 4 }}>
          <Alert severity="info">
            No communication providers configured yet. Add one to connect Slack or node-based channels.
          </Alert>
        </Box>
      )}
    </Box>
  );
}

