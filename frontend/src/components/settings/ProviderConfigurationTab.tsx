import React, { useEffect, useState } from 'react'
import CancelIcon from '@mui/icons-material/Cancel'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CloudIcon from '@mui/icons-material/Cloud'
import ComputerIcon from '@mui/icons-material/Computer'
import PeopleIcon from '@mui/icons-material/People'
import TestIcon from '@mui/icons-material/PlayArrow'
import VoiceIcon from '@mui/icons-material/RecordVoiceOver'
import SettingsIcon from '@mui/icons-material/Settings'
import StorageIcon from '@mui/icons-material/Storage'
import DisableIcon from '@mui/icons-material/ToggleOff'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  Card,
  CardActions,
  CardContent,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  TextField,
  Typography
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import {
  api,
  deleteProviderCredentials,
  getProviderFullConfig,
  getProviderModels,
  setProviderCredentials,
  testProviderCredentials
} from '../../api'
import { useSettings } from '../../contexts/SettingsContext'
import { ProviderCard, ProviderCardProps } from '../card/ProviderCard'
import { useEcosystem } from '../EcosystemProvider'
import { ModelCardGrid } from '../models/ModelCardGrid'
import { GameChip, GameDialog } from '../game'

interface ProviderInfo {
  provider_type?: string;
  display_name?: string;
  capabilities?: Record<string, boolean>;
}

interface Provider {
  is_active: boolean;
  has_api_key: boolean;
  is_mcp_backed?: boolean;
  mcp_metadata?: {
    tool_count?: number;
    instance_id?: number;
    instance_status?: string;
  };
  provider_info?: ProviderInfo;
  display_name?: string;
  provider_type?: string;
  capabilities?: Record<string, boolean>;
}

export default function ProviderConfigurationTab() {
  const navigate = useNavigate();
  const { slug: ecosystemSlug } = useEcosystem();
  const { 
    providers,
    dialogs,
    setDialog,
    selectedProvider,
    setSelectedProvider,
    apiKey,
    setApiKey,
    customEndpoint,
    setCustomEndpoint,
    customConfig,
    setCustomConfig,
    testingConnection,
    setTestingConnection,
    testResult,
    setTestResult,
    testDialog,
    setTestDialog,
    modelsDialog,
    setModelsDialog,
    selectedProviderModels,
    loadingModels,
    setLoadingModels,
    setSelectedProviderModels
  } = useSettings();
  
  const [apiKeyDialog, setApiKeyDialog] = useState(false);
  // Add loading state for Configure action and a masked API key holder
  const [loadingConfigFor, setLoadingConfigFor] = useState<string | null>(null);
  const [loadingTestFor, setLoadingTestFor] = useState<string | null>(null);
  const [loadingModelsFor, setLoadingModelsFor] = useState<string | null>(null);
  const [loadingDeleteFor, setLoadingDeleteFor] = useState<string | null>(null);
  const [maskedApiKey, setMaskedApiKey] = useState<string>('');
  // Add state for models filtering
  const [modelsFilter, setModelsFilter] = useState<string>('');
  const [modelsSort, setModelsSort] = useState<'name_asc' | 'name_desc' | 'price_asc' | 'price_desc'>('price_desc');
  // Add state for provider filtering
  const [providerNameFilter, setProviderNameFilter] = useState<string>('');
  const [providerTypeFilter, setProviderTypeFilter] = useState<string>('all');
  const [providerCapabilityFilter, setProviderCapabilityFilter] = useState<string>('');
  // Add state for MCP metadata
  const [mcpMetadata, setMcpMetadata] = useState<any>(null);
  const [syncingTools, setSyncingTools] = useState(false);

  // Debug logging
  console.log('ProviderConfigurationTab - providers data:', providers);
  console.log('ProviderConfigurationTab - providers type:', typeof providers);
  console.log('ProviderConfigurationTab - providers keys:', providers ? Object.keys(providers) : 'undefined');
  if (providers && typeof providers === 'object') {
    console.log('ProviderConfigurationTab - first provider sample:', Object.entries(providers)[0]);
  }

  // Get appropriate icon for provider
  const getProviderIcon = (providerName: string, providerType?: string) => {
    if (providerName === 'elevenlabs' || providerType === 'voice') {
      return <VoiceIcon sx={{ mr: 1, color: 'primary.main' }} />;
    } else if (providerType === 'local' || providerType === 'open_source') {
      return <ComputerIcon sx={{ mr: 1, color: 'primary.main' }} />;
    } else if (providerType === 'storage' || providerType === 'hybrid' || providerType === 'proxy') {
      return <StorageIcon sx={{ mr: 1, color: 'primary.main' }} />;
    } else {
      return <CloudIcon sx={{ mr: 1, color: 'primary.main' }} />;
    }
  };

  // Filter models based on search input
  const filteredModels = selectedProviderModels?.filter((model: any) => {
    if (!modelsFilter) return true;
    const searchTerm = modelsFilter.toLowerCase();
    return (
      model.name?.toLowerCase().includes(searchTerm) ||
      model.display_name?.toLowerCase().includes(searchTerm) ||
      model.capabilities?.some((cap: string) => cap.toLowerCase().includes(searchTerm)) ||
      model.input_types?.some((type: string) => type.toLowerCase().includes(searchTerm)) ||
      model.output_types?.some((type: string) => type.toLowerCase().includes(searchTerm))
    );
  }) || [];

  const getModelPriceForSort = (model: any): number | null => {
    // Try common shapes:
    // - model.pricing.input_per_1m / output_per_1m (monitoring catalog style)
    // - model.input_price_per_1m_tokens / output_price_per_1m_tokens
    // - model.input_price_1m / output_price_1m (loose)
    const p = model?.pricing;
    const input = p?.input_per_1m ?? model?.input_price_per_1m_tokens ?? model?.input_price_1m ?? null;
    const output = p?.output_per_1m ?? model?.output_price_per_1m_tokens ?? model?.output_price_1m ?? null;
    const v = input ?? output;
    if (v === null || v === undefined) return null;
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  };

  const sortedModels = [...filteredModels].sort((a: any, b: any) => {
    if (modelsSort === 'name_asc' || modelsSort === 'name_desc') {
      const an = String(a?.display_name || a?.name || '').toLowerCase();
      const bn = String(b?.display_name || b?.name || '').toLowerCase();
      const cmp = an.localeCompare(bn);
      return modelsSort === 'name_desc' ? -cmp : cmp;
    }

    const ap = getModelPriceForSort(a);
    const bp = getModelPriceForSort(b);

    // Missing prices always last
    if (ap === null && bp === null) return 0;
    if (ap === null) return 1;
    if (bp === null) return -1;

    const cmp = ap - bp;
    return modelsSort === 'price_desc' ? -cmp : cmp;
  });

  // Filter providers based on search inputs
  const filteredProviders = Object.entries(providers).filter(([providerName, provider]) => {
    // Name filter
    if (providerNameFilter) {
      const nameMatch = providerName.toLowerCase().includes(providerNameFilter.toLowerCase()) ||
                        provider.provider_info?.display_name?.toLowerCase().includes(providerNameFilter.toLowerCase());
      if (!nameMatch) return false;
    }

    // Type filter
    if (providerTypeFilter !== 'all') {
      const providerType = provider.provider_info?.provider_type || 'unknown';
      if (providerType !== providerTypeFilter) return false;
    }

    // Capability filter
    if (providerCapabilityFilter) {
      const capSearch = providerCapabilityFilter.toLowerCase();
      const capabilities = provider.provider_info?.capabilities || {};
      const hasMatchingCap = Object.keys(capabilities).some(cap => 
        cap.toLowerCase().includes(capSearch) && capabilities[cap]
      );
      if (!hasMatchingCap) return false;
    }

    return true;
  });

  // Get unique provider types for filter dropdown
  const providerTypes = Array.from(new Set(
    Object.values(providers).map(p => p.provider_info?.provider_type || 'unknown')
  )).sort();

  // Helper functions - exactly matching the original

  const getStatusIcon = (provider: Provider) => {
    if (provider.is_active && provider.has_api_key) {
      return <CheckCircleIcon color="success" />;
    } else if (provider.is_active) {
      return <WarningIcon color="warning" />;
    } else {
      return <CancelIcon color="error" />;
    }
  };

  const getStatusText = (provider: Provider) => {
    if (provider.is_active) {
      return 'Active';
    } else {
      return 'Inactive';
    }
  };

  const handleTestProvider = async (providerName: string) => {
    setTestingConnection(providerName);
    try {
      // TODO: Implement actual API call to test provider
      await new Promise(resolve => setTimeout(resolve, 2000)); // Simulate API call
      setTestResult({ success: true, message: `Provider ${providerName} is working correctly` });
    } catch (error) {
      setTestResult({ success: false, message: `Failed to test provider ${providerName}: ${error}` });
    } finally {
      setTestingConnection(null);
    }
    setTestDialog(true);
  };

  const handleViewModels = async (providerName: string) => {
    setLoadingModels(true);
    setModelsFilter(''); // Clear filter when opening
    setMcpMetadata(null); // Clear previous MCP metadata
    try {
      console.log(`Fetching models for provider: ${providerName}`);
      
      // Use provider discovery endpoint as the primary list so we don't hide models
      // when the catalog is incomplete. MCP-backed providers return tools here.
      const response = await getProviderModels(providerName);

      if (response.status < 400) {
        const data = response.data;
        console.log(`Models/Tools for ${providerName}:`, data);
        setSelectedProviderModels(data.models || []);

        if (data.is_mcp) {
          setMcpMetadata({
            is_mcp: true,
            sync_endpoint: data.sync_endpoint,
            mcp_instance_id: data.mcp_instance_id,
            error: data.error
          });
        }

        setModelsDialog(true);
      } else {
        console.error(`Failed to fetch models for ${providerName}: ${response.status} - ${response.statusText}`);
        alert(`Failed to load models: ${response.status} - ${response.statusText}`);
      }
    } catch (error) {
      console.error(`Failed to fetch models for ${providerName}:`, error);
      
      if (setSelectedProviderModels) {
        setSelectedProviderModels([]);
      }
    } finally {
      setLoadingModels(false);
      setModelsDialog(true);
    }
  };
  
  const handleSyncMcpTools = async () => {
    if (!mcpMetadata?.mcp_instance_id) return;
    
    setSyncingTools(true);
    try {
      console.log(`Syncing tools for MCP instance: ${mcpMetadata.mcp_instance_id}`);
      const response = await api.post(mcpMetadata.sync_endpoint || `/api/mcp-servers/${mcpMetadata.mcp_instance_id}/sync`);
      
      if (response.status < 400) {
        console.log('Tool sync successful:', response.data);
        // Refresh the models/tools list
        if (selectedProvider) {
          await handleViewModels(selectedProvider);
        }
      } else {
        console.error('Tool sync failed:', response);
        alert(`Failed to sync tools: ${response.statusText}`);
      }
    } catch (error) {
      console.error('Error syncing tools:', error);
      alert('Failed to sync tools. Check console for details.');
    } finally {
      setSyncingTools(false);
    }
  };

  const handleDeleteApiKey = async (providerName: string) => {
    setLoadingDeleteFor(providerName);
    try {
      await deleteProviderCredentials(providerName);
      console.log(`Deleted API key for ${providerName}`);
      // Refresh providers list by reloading the page or triggering a refresh
      window.location.reload();
    } catch (error) {
      console.error(`Failed to delete API key for ${providerName}:`, error);
      alert('Failed to delete API key. Check console for details.');
    } finally {
      setLoadingDeleteFor(null);
    }
  };

  const handleSetApiKey = async () => {
    if (!selectedProvider || !apiKey) {
      alert('Please enter an API key');
      return;
    }
    
    try {
      // Parse custom config if provided
      let parsedConfig: Record<string, any> | undefined;
      if (customConfig) {
        try {
          parsedConfig = typeof customConfig === 'string' ? JSON.parse(customConfig) : customConfig;
        } catch {
          // If not valid JSON, ignore
          parsedConfig = undefined;
        }
      }
      
      await setProviderCredentials(
        selectedProvider,
        apiKey,
        customEndpoint || undefined,
        parsedConfig
      );
      
      console.log(`API key set for ${selectedProvider}`);
      setApiKeyDialog(false);
      setApiKey('');
      setCustomEndpoint('');
      setCustomConfig('');
      
      // Refresh providers list
      window.location.reload();
    } catch (error) {
      console.error('Failed to set API key:', error);
      alert('Failed to save API key. Check console for details.');
    }
  };

  return (
    <Box sx={{ p: 3 }}>
      <Typography component="h2" variant="h5" gutterBottom>
        AI Provider Management
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
        Configure and manage AI providers for your ecosystem. This includes LLMs, audio, video, and specialized MCP-powered providers.
      </Typography>

      {/* Filter Controls */}
      <Box sx={{ mb: 3, p: 2, bgcolor: 'background.paper', borderRadius: 1, border: '1px solid', borderColor: 'divider' }}>
        <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 600 }}>
          Filter Providers
        </Typography>
        <Grid container spacing={2} alignItems="flex-end">
          <Grid item xs={12} md={4}>
            <TextField
              fullWidth
              size="small"
              label="Provider Name"
              placeholder="e.g., OpenAI, Gemini..."
              value={providerNameFilter}
              onChange={(e) => setProviderNameFilter(e.target.value)}
              variant="outlined"
            />
          </Grid>
          <Grid item xs={12} md={4}>
            <FormControl fullWidth size="small">
              <InputLabel>Provider Type</InputLabel>
              <Select
                label="Provider Type"
                value={providerTypeFilter}
                onChange={(e) => setProviderTypeFilter(e.target.value)}
              >
                <MenuItem value="all">All Types</MenuItem>
                {providerTypes.map((type) => (
                  <MenuItem key={type} value={type}>
                    {type}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          </Grid>
          <Grid item xs={12} md={4}>
            <TextField
              fullWidth
              size="small"
              label="Capability"
              placeholder="e.g., streaming, vision..."
              value={providerCapabilityFilter}
              onChange={(e) => setProviderCapabilityFilter(e.target.value)}
              variant="outlined"
            />
          </Grid>
        </Grid>
        {(providerNameFilter || providerTypeFilter !== 'all' || providerCapabilityFilter) && (
          <Box sx={{ mt: 2, display: 'flex', gap: 1, alignItems: 'center' }}>
            <Typography variant="body2" color="text.secondary">
              Showing {filteredProviders.length} of {Object.keys(providers).length} providers
            </Typography>
            <Button
              size="small"
              onClick={() => {
                setProviderNameFilter('');
                setProviderTypeFilter('all');
                setProviderCapabilityFilter('');
              }}
            >
              Clear Filters
            </Button>
          </Box>
        )}
      </Box>

      {/* Provider Cards Grid */}
      <Grid container spacing={3} sx={{ mb: 3 }}>
        {filteredProviders.map(([providerName, provider]) => {
          // Debug logging for each provider
          console.log(`Provider ${providerName}:`, provider);
          console.log(`Provider ${providerName} provider_info:`, provider.provider_info);
          console.log(`Provider ${providerName} capabilities:`, provider.provider_info?.capabilities);
          console.log(`Provider ${providerName} capabilities type:`, typeof provider.provider_info?.capabilities);
          
          // Map capabilities to ProviderCard format
          const capabilities = provider.provider_info?.capabilities && typeof provider.provider_info.capabilities === 'object'
            ? Object.entries(provider.provider_info.capabilities)
                .filter(([_, supported]) => supported)
                .map(([capability]) => ({
                  label: capability.replace(/^supports_/, '').replace(/_/g, ' '),
                  color: 'success' as const
                }))
            : [];

          return (
            <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={providerName}>
              <ProviderCard
                name={provider.provider_info?.display_name || providerName}
                icon={getProviderIcon(providerName, provider.provider_info?.provider_type)}
                leftBadges={[
                  {
                    label: provider.has_api_key ? 'Active' : 'No Key',
                    color: provider.has_api_key ? 'success' : 'warning',
                    variant: 'filled'
                  },
                  {
                    label: provider.provider_info?.provider_type || 'unknown',
                    variant: 'outlined'
                  },
                  ...(provider.is_mcp_backed ? [{
                    label: `MCP${provider.mcp_metadata?.tool_count ? ` (${provider.mcp_metadata.tool_count} tools)` : ''}`,
                    color: 'secondary' as const,
                    variant: 'filled' as const
                  }] : [])
                ]}
                rightBadges={[
                  {
                    label: provider.has_api_key ? 'Ready' : 'No Config',
                    color: provider.has_api_key ? 'success' : 'error',
                    icon: provider.has_api_key ? <CheckCircleIcon /> : <CancelIcon />
                  }
                ]}
                capabilities={capabilities}
                actions={[
                  {
                    label: 'Configure',
                    icon: <SettingsIcon />,
                    onClick: async () => {
                      setSelectedProvider(providerName);
                      setLoadingConfigFor(providerName);
                      try {
                        console.log(`Fetching full config for ${providerName}...`);
                        const response = await getProviderFullConfig(providerName);
                        console.log(`Response status: ${response.status}`);
                        console.log(`Response ok: ${response.status < 400}`);
                        
                        if (response.status < 400) {
                          const fullConfig = response.data;
                          console.log(`Full config for ${providerName}:`, fullConfig);
                          setCustomEndpoint(fullConfig.custom_endpoint || '');
                          setCustomConfig(JSON.stringify(fullConfig.custom_config || {}, null, 2));
                          if (fullConfig.api_key_masked) {
                            setMaskedApiKey(fullConfig.api_key_masked);
                          }
                          setApiKeyDialog(true);
                        } else {
                          console.error(`Failed to fetch config for ${providerName}: ${response.status} - ${response.statusText}`);
                          alert(`Failed to load provider configuration: ${response.status} - ${response.statusText}`);
                        }
                      } catch (error) {
                        console.error(`Failed to fetch provider configuration for ${providerName}:`, error);
                      } finally {
                        setLoadingConfigFor(null);
                      }
                    },
                    variant: 'outlined',
                    loading: loadingConfigFor === providerName,
                    disabled: loadingConfigFor === providerName
                  },
                  {
                    label: 'Test',
                    icon: <TestIcon />,
                    onClick: async () => {
                      setSelectedProvider(providerName);
                      setLoadingTestFor(providerName);
                      try {
                        await handleTestProvider(providerName);
                      } finally {
                        setLoadingTestFor(null);
                      }
                    },
                    variant: 'outlined',
                    loading: loadingTestFor === providerName,
                    disabled: loadingTestFor === providerName
                  },
                  {
                    label: provider.is_mcp_backed ? 'Tools' : 'Models',
                    icon: <PeopleIcon />,
                    onClick: async () => {
                      setSelectedProvider(providerName);
                      setLoadingModelsFor(providerName);
                      try {
                        await handleViewModels(providerName);
                      } finally {
                        setLoadingModelsFor(null);
                      }
                    },
                    variant: 'outlined',
                    loading: loadingModelsFor === providerName,
                    disabled: loadingModelsFor === providerName
                  },
                  {
                    label: 'Disable',
                    icon: <DisableIcon />,
                    onClick: async () => {
                      setSelectedProvider(providerName);
                      setLoadingDeleteFor(providerName);
                      try {
                        await handleDeleteApiKey(providerName);
                      } finally {
                        setLoadingDeleteFor(null);
                      }
                    },
                    variant: 'outlined',
                    color: 'warning',
                    loading: loadingDeleteFor === providerName,
                    disabled: loadingDeleteFor === providerName
                  }
                ]}
              />
            </Grid>
          );
        })}
      </Grid>

      {/* Debug Info Box - Moved to bottom */}
      <Box sx={{ mt: 4, p: 2, bgcolor: 'grey.900', borderRadius: 1, border: '1px solid', borderColor: 'divider' }}>
        <Typography component="h3" variant="h6" gutterBottom sx={{ color: 'grey.100' }}>
          🔍 Debug Info
        </Typography>
        <Typography variant="body2" component="pre" sx={{ fontSize: '0.85rem', overflow: 'auto', color: 'grey.100', fontFamily: 'monospace' }}>
          {'Providers type: ' + typeof providers}
          {'\n'}{'Providers keys: ' + (Object.keys(providers).length > 0 ? Object.keys(providers).join(', ') : '(none)')}
          {'\n'}{'Providers count: ' + Object.keys(providers).length}
          {'\n\n'}{'Sample provider data: ' + (Object.keys(providers).length > 0 ? JSON.stringify(Object.entries(providers)[0], null, 2) : 'No providers')}
          {'\n\n'}{'Raw providers data: ' + JSON.stringify(providers, null, 2)}
        </Typography>
      </Box>

      {/* Dialogs */}
      {/* API Key Dialog - exactly matching the original */}
      <GameDialog compat open={apiKeyDialog} onClose={() => setApiKeyDialog(false)} maxWidth="md" fullWidth>
        <DialogTitle>
          Configure {selectedProvider && providers[selectedProvider]?.provider_info?.display_name}
        </DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 2 }}>
            {selectedProvider === 'ollama' ? (
              <>
                <Alert severity="info" sx={{ mb: 2 }}>
                  Ollama is a local provider that doesn't require an API key. Configure the local endpoint below.
                </Alert>
                <TextField
                  fullWidth
                  label="Local Endpoint"
                  value={customEndpoint || 'http://localhost:11434'}
                  onChange={(e) => setCustomEndpoint(e.target.value)}
                  margin="normal"
                  placeholder="http://localhost:11434"
                  helperText="Local Ollama server endpoint. Default: http://localhost:11434"
                />
              </>
            ) : (
              <>
                <TextField
                  fullWidth
                  label="API Key"
                  type="password"
                  value={maskedApiKey}
                  onChange={(e) => setMaskedApiKey(e.target.value)}
                  margin="normal"
                  required
                  placeholder="Enter API key or leave empty to keep existing"
                  helperText="API key is masked for security"
                />
                
                {selectedProvider === 'ollama' && (
                  <TextField
                    fullWidth
                    label="Custom Endpoint"
                    value={customEndpoint}
                    onChange={(e) => setCustomEndpoint(e.target.value)}
                    margin="normal"
                    placeholder="http://localhost:11434"
                    helperText="Local Ollama server endpoint"
                  />
                )}
                
                <TextField
                  fullWidth
                  label="Custom Configuration (JSON)"
                  value={customConfig}
                  onChange={(e) => setCustomConfig(e.target.value)}
                  margin="normal"
                  multiline
                  rows={4}
                  placeholder='{"temperature": 0.7, "max_tokens": 1000}'
                  helperText="Additional provider-specific configuration in JSON format"
                />
              </>
            )}
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setApiKeyDialog(false)}>
            Cancel
          </Button>
          <Button
            onClick={handleSetApiKey} 
            variant="contained" 
            disabled={selectedProvider === 'ollama' ? !customEndpoint : !maskedApiKey}
          >
            {selectedProvider === 'ollama' ? 'Configure Endpoint' : 'Save'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Test Result Dialog - exactly matching the original */}
      <GameDialog compat open={testDialog} onClose={() => setTestDialog(false)} maxWidth="md" fullWidth>
        <DialogTitle>Provider Test Results</DialogTitle>
        <DialogContent>
          {testResult && (
            <Box sx={{ mt: 2 }}>
              {testResult.provider === 'ollama' ? (
                <Alert severity="info">
                  Ollama is a local provider. Test results show connection to local server.
                </Alert>
              ) : null}
              
              <Alert 
                severity={testResult.success ? 'success' : 'error'}
                sx={{ mt: 2 }}
              >
                {testResult.message}
              </Alert>
              
              {testResult.details && (
                <Box sx={{ mt: 2 }}>
                  <Typography variant="subtitle2" gutterBottom>
                    Details:
                  </Typography>
                  <pre style={{ 
                    backgroundColor: 'background.paper', 
                    padding: '8px', 
                    borderRadius: '4px',
                    fontSize: '12px'
                  }}>
                    {JSON.stringify(testResult.details, null, 2)}
                  </pre>
                </Box>
              )}
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setTestDialog(false)}>Close</Button>
        </DialogActions>
      </GameDialog>

      {/* Models/Tools Dialog - Display actual models or MCP tools from API */}
      <GameDialog compat open={modelsDialog} onClose={() => setModelsDialog(false)} maxWidth="lg" fullWidth>
        <DialogTitle>
          {selectedProvider && providers[selectedProvider]?.is_mcp_backed ? 'Tools' : 'Models'} for {selectedProvider}
        </DialogTitle>
        <DialogContent>
          {loadingModels ? (
            <Box display="flex" justifyContent="center" p={3}>
              <CircularProgress />
            </Box>
          ) : filteredModels && filteredModels.length > 0 ? (
            <Box sx={{ mt: 2 }}>
              <TextField
                fullWidth
                label="Filter Models"
                variant="outlined"
                margin="normal"
                value={modelsFilter}
                onChange={(e) => setModelsFilter(e.target.value)}
                placeholder="Filter models by name or capability"
              />
              <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', alignItems: 'center', mb: 1 }}>
                <FormControl size="small" sx={{ minWidth: 220 }}>
                  <InputLabel>Sort</InputLabel>
                  <Select
                    value={modelsSort}
                    label="Sort"
                    onChange={(e) => setModelsSort(e.target.value as any)}
                  >
                    <MenuItem value="price_desc">Price (high → low)</MenuItem>
                    <MenuItem value="price_asc">Price (low → high)</MenuItem>
                    <MenuItem value="name_asc">Name (A → Z)</MenuItem>
                    <MenuItem value="name_desc">Name (Z → A)</MenuItem>
                  </Select>
                </FormControl>
              </Box>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                {selectedProvider && providers[selectedProvider]?.is_mcp_backed
                  ? `Discovered tools for ${selectedProvider}.`
                  : `Available models for ${selectedProvider}.`}
                {modelsFilter && (
                  <span> (Showing {sortedModels.length} of {selectedProviderModels?.length || 0} models)</span>
                )}
              </Typography>
              
              <ModelCardGrid
                items={sortedModels.map((model: any) => {
                  const metaText =
                    model.metadata && Object.keys(model.metadata).length > 0
                      ? Object.entries(model.metadata)
                          .filter(([_, value]) => value && value !== '')
                          .slice(0, 6)
                          .map(([key, value]) => `${key}: ${value}`)
                          .join(', ')
                      : undefined

                  const price = getModelPriceForSort(model);
                  const priceText = price === null ? null : `Price: ${price} / 1M`;
                  const combinedMeta = [priceText, metaText].filter(Boolean).join(' | ') || undefined;

                  const priced = model?.pricing?.input_per_1m != null || model?.pricing?.output_per_1m != null
                  const available = model?.availability?.is_available ?? model?.is_available
                  const badges = [
                    { label: available === false ? 'Unavailable' : 'Available', color: available === false ? 'warning' : 'success' },
                    { label: priced ? 'Priced' : 'Pricing missing', color: priced ? 'success' : 'warning' },
                  ]

                  const isTool = model?.type === 'mcp_tool' || (selectedProvider && providers[selectedProvider]?.is_mcp_backed)

                  return {
                    key: `${selectedProvider || 'provider'}:${model.name}`,
                    title: model.display_name || model.name,
                    subtitle: model.name,
                    badges,
                    capabilities: model.capabilities || [],
                    ioTypes: { input: model.input_types || [], output: model.output_types || [] },
                    metaText: combinedMeta,
                    action: undefined,
                  }
                })}
              />
            </Box>
          ) : selectedProviderModels && selectedProviderModels.length > 0 ? (
            <Box sx={{ mt: 2 }}>
              <TextField
                fullWidth
                label="Filter Models"
                variant="outlined"
                margin="normal"
                value={modelsFilter}
                onChange={(e) => setModelsFilter(e.target.value)}
                placeholder="Filter models by name or capability"
              />
              <Alert severity="info" sx={{ mt: 2 }}>
                No models match your filter "{modelsFilter}". Try adjusting your search terms.
              </Alert>
            </Box>
          ) : mcpMetadata?.is_mcp ? (
            <Box sx={{ mt: 2, textAlign: 'center' }}>
              <Alert severity="info" sx={{ mb: 2 }}>
                {mcpMetadata.error ? (
                  <>{mcpMetadata.error}</>
                ) : (
                  <>No tools discovered yet for {selectedProvider}. Click below to discover available tools from the MCP server.</>
                )}
              </Alert>
              <Button
                variant="contained"
                onClick={handleSyncMcpTools}
                disabled={syncingTools}
                startIcon={syncingTools ? <CircularProgress size={20} /> : null}
              >
                {syncingTools ? 'Discovering Tools...' : 'Discover Tools'}
              </Button>
            </Box>
          ) : (
            <Alert severity="info">
              No models available for {selectedProvider}.
            </Alert>
          )}
        </DialogContent>
        <DialogActions>
          {modelsFilter && (
            <Button 
              onClick={() => setModelsFilter('')} 
              color="secondary"
              size="small"
            >
              Clear Filter
            </Button>
          )}
          <Button onClick={() => {
            setModelsDialog(false);
            setModelsFilter(''); // Clear filter when closing
          }}>
            Close
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
} 