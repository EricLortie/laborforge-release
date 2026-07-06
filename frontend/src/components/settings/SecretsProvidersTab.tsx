import React, { useState } from 'react'
import ActiveIcon from '@mui/icons-material/CheckCircle'
import CloudIcon from '@mui/icons-material/Cloud'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import InfoIcon from '@mui/icons-material/Info'
import TestIcon from '@mui/icons-material/PlayArrow'
import RefreshIcon from '@mui/icons-material/Refresh'
import SecurityIcon from '@mui/icons-material/Security'
import StorageIcon from '@mui/icons-material/Storage'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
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
import { ProviderCard } from '../card/ProviderCard'
import { GameAccordion, GameChip, GameDialog, GameTooltip } from '../game'

interface SecretsProviderConfig {
  id: number;
  ecosystem_id: number;
  provider_name: string;
  provider_config: Record<string, any>;
  is_active: boolean;
  created_at?: string;
  updated_at?: string;
}

interface AvailableProvider {
  name: string;
  display_name: string;
  description: string;
  available: boolean;
  config_schema: {
    type: string;
    properties: Record<string, any>;
    required?: string[];
  };
}

interface HealthStatus {
  status: string;
  provider: string;
  latency_ms?: number;
  secrets_count?: number;
  error?: string;
}

const PROVIDER_ICONS: Record<string, React.ReactNode> = {
  database: <StorageIcon />,
  hashicorp: <SecurityIcon />,
  aws: <CloudIcon />,
  azure: <CloudIcon />,
};

export default function SecretsProvidersTab() {
  const [openDialog, setOpenDialog] = useState(false);
  const [formData, setFormData] = useState<{
    provider_name: string;
    provider_config: Record<string, any>;
    is_active: boolean;
  }>({
    provider_name: 'database',
    provider_config: {},
    is_active: true
  });
  const [testResult, setTestResult] = useState<any>(null);

  const queryClient = useQueryClient();

  // Fetch current config
  const { data: currentConfig, isLoading: configLoading } = useQuery({
    queryKey: ['secrets-provider-config'],
    queryFn: async () => {
      const response = await api.get('/api/secrets-providers');
      return response.data;
    }
  });

  // Fetch effective config (with cascade)
  const { data: effectiveConfig } = useQuery({
    queryKey: ['secrets-provider-effective'],
    queryFn: async () => {
      const response = await api.get('/api/secrets-providers/effective');
      return response.data;
    }
  });

  // Fetch available providers
  const { data: availableProviders } = useQuery({
    queryKey: ['secrets-providers-available'],
    queryFn: async () => {
      const response = await api.get('/api/secrets-providers/available');
      return response.data as AvailableProvider[];
    }
  });

  // Fetch health status
  const { data: healthStatus, refetch: refetchHealth } = useQuery({
    queryKey: ['secrets-provider-health'],
    queryFn: async () => {
      const response = await api.get('/api/secrets-providers/health');
      return response.data as HealthStatus;
    }
  });

  // Create/Update mutation
  const saveMutation = useMutation({
    mutationFn: async (data: typeof formData) => {
      return api.post('/api/secrets-providers', data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['secrets-provider-config'] });
      queryClient.invalidateQueries({ queryKey: ['secrets-provider-effective'] });
      queryClient.invalidateQueries({ queryKey: ['secrets-provider-health'] });
      handleCloseDialog();
    }
  });

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: async () => {
      return api.delete('/api/secrets-providers');
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['secrets-provider-config'] });
      queryClient.invalidateQueries({ queryKey: ['secrets-provider-effective'] });
      queryClient.invalidateQueries({ queryKey: ['secrets-provider-health'] });
    }
  });

  // Test mutation
  const testMutation = useMutation({
    mutationFn: async (data: typeof formData) => {
      return api.post('/api/secrets-providers/test', data);
    },
    onSuccess: (response) => {
      setTestResult(response.data);
    },
    onError: (error: any) => {
      setTestResult({ status: 'failed', error: error.response?.data?.detail || 'Test failed' });
    }
  });

  const handleOpenDialog = () => {
    if (currentConfig) {
      setFormData({
        provider_name: currentConfig.provider_name,
        provider_config: currentConfig.provider_config || {},
        is_active: currentConfig.is_active
      });
    } else if (effectiveConfig) {
      setFormData({
        provider_name: effectiveConfig.provider_name,
        provider_config: effectiveConfig.provider_config || {},
        is_active: true
      });
    }
    setTestResult(null);
    setOpenDialog(true);
  };

  const handleCloseDialog = () => {
    setOpenDialog(false);
    setTestResult(null);
  };

  const handleSubmit = () => {
    saveMutation.mutate(formData);
  };

  const handleTest = () => {
    setTestResult(null);
    testMutation.mutate(formData);
  };

  const handleDelete = () => {
    if (window.confirm('Delete custom configuration? The ecosystem will use cascaded defaults from the admin ecosystem.')) {
      deleteMutation.mutate();
    }
  };

  const selectedProvider = availableProviders?.find(p => p.name === formData.provider_name);

  const renderConfigFields = () => {
    if (!selectedProvider) return null;
    
    const schema = selectedProvider.config_schema;
    if (!schema?.properties) return null;

    return Object.entries(schema.properties).map(([key, prop]: [string, any]) => {
      const isRequired = schema.required?.includes(key);
      const value = formData.provider_config[key] ?? prop.default ?? '';
      
      if (prop.type === 'boolean') {
        return (
          <FormControlLabel
            key={key}
            control={
              <Switch
                checked={Boolean(value)}
                onChange={(e) => setFormData(prev => ({
                  ...prev,
                  provider_config: { ...prev.provider_config, [key]: e.target.checked }
                }))}
              />
            }
            label={
              <Box>
                <Typography variant="body2">{key}</Typography>
                <Typography variant="caption" color="text.secondary">
                  {prop.description}
                </Typography>
              </Box>
            }
            sx={{ my: 1, width: '100%' }}
          />
        );
      }
      
      return (
        <TextField
          key={key}
          label={key}
          helperText={prop.description}
          fullWidth
          margin="dense"
          type={key.toLowerCase().includes('secret') || key.toLowerCase().includes('key') || key.toLowerCase().includes('password') ? 'password' : 'text'}
          value={value}
          onChange={(e) => setFormData(prev => ({
            ...prev,
            provider_config: { ...prev.provider_config, [key]: prop.type === 'integer' ? parseInt(e.target.value) || 0 : e.target.value }
          }))}
          required={isRequired}
        />
      );
    });
  };

  if (configLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Box sx={{ p: 3 }}>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
        <Box>
          <Typography variant="h5" sx={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: 1 }}>
            <SecurityIcon />
            Secrets Provider
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Configure how MCP server credentials and API keys are securely stored
          </Typography>
        </Box>
        <Button
          variant="contained"
          startIcon={<EditIcon />}
          onClick={handleOpenDialog}
        >
          Configure
        </Button>
      </Box>

      {/* Current Configuration Card */}
      <Card sx={{ mb: 3 }}>
        <CardContent>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 2 }}>
            <Typography component="h3" variant="h6" sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              {PROVIDER_ICONS[effectiveConfig?.provider_name || 'database']}
              {availableProviders?.find(p => p.name === effectiveConfig?.provider_name)?.display_name || 'Database (Default)'}
            </Typography>
            <Box sx={{ display: 'flex', gap: 1 }}>
              {!currentConfig && (
                <GameChip 
                  label="Using Cascaded Config" 
                  size="small" 
                  color="info" 
                  variant="outlined"
                />
              )}
              {effectiveConfig?.is_active && (
                <GameChip 
                  icon={<ActiveIcon />} 
                  label="Active" 
                  size="small" 
                  color="success" 
                />
              )}
            </Box>
          </Box>
          
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            {availableProviders?.find(p => p.name === effectiveConfig?.provider_name)?.description || 
             'Secrets are stored in the PostgreSQL database with Fernet encryption.'}
          </Typography>
          
          {/* Health Status */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mt: 2, p: 2, bgcolor: 'action.hover', borderRadius: 1 }}>
            <Typography variant="body2" fontWeight={500}>Health Status:</Typography>
            {healthStatus ? (
              <>
                <GameChip 
                  label={healthStatus.status} 
                  size="small"
                  color={healthStatus.status === 'healthy' ? 'success' : healthStatus.status === 'degraded' ? 'warning' : 'error'}
                />
                {healthStatus.latency_ms !== undefined && (
                  <Typography variant="caption" color="text.secondary">
                    Latency: {healthStatus.latency_ms.toFixed(1)}ms
                  </Typography>
                )}
                {healthStatus.secrets_count !== undefined && (
                  <Typography variant="caption" color="text.secondary">
                    Secrets stored: {healthStatus.secrets_count}
                  </Typography>
                )}
              </>
            ) : (
              <Typography variant="caption" color="text.secondary">Loading...</Typography>
            )}
            <IconButton size="small" onClick={() => refetchHealth()}>
              <RefreshIcon fontSize="small" />
            </IconButton>
          </Box>
          
          {currentConfig && (
            <Box sx={{ mt: 2, pt: 2, borderTop: 1, borderColor: 'divider' }}>
              <Button 
                color="error" 
                size="small" 
                startIcon={<DeleteIcon />}
                onClick={handleDelete}
              >
                Remove Custom Configuration
              </Button>
            </Box>
          )}
        </CardContent>
      </Card>

      {/* Available Providers */}
      <Typography component="h3" variant="h6" sx={{ mb: 2 }}>Available Providers</Typography>
      <Grid container spacing={2}>
        {availableProviders?.map(provider => {
          const isActive = effectiveConfig?.provider_name === provider.name;
          
          return (
            <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={provider.name}>
              <ProviderCard
                name={provider.display_name}
                description={provider.description}
                icon={PROVIDER_ICONS[provider.name]}
                leftBadges={[
                  ...(!provider.available ? [{
                    label: 'Not Installed',
                    color: 'warning' as const,
                    variant: 'filled' as const
                  }] : []),
                  ...(isActive ? [{
                    label: 'Active',
                    color: 'success' as const,
                    variant: 'filled' as const
                  }] : [])
                ]}
                selected={isActive}
                unavailable={!provider.available}
              />
            </Grid>
          );
        })}
      </Grid>

      {/* Configure Dialog */}
      <GameDialog compat open={openDialog} onClose={handleCloseDialog} maxWidth="sm" fullWidth>
        <DialogTitle>Configure Secrets Provider</DialogTitle>
        <DialogContent>
          <FormControl fullWidth margin="normal">
            <InputLabel>Provider</InputLabel>
            <Select
              value={formData.provider_name}
              onChange={(e) => {
                setFormData({
                  provider_name: e.target.value,
                  provider_config: {},
                  is_active: true
                });
                setTestResult(null);
              }}
              label="Provider"
            >
              {availableProviders?.filter(p => p.available).map(provider => (
                <MenuItem key={provider.name} value={provider.name}>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    {PROVIDER_ICONS[provider.name]}
                    {provider.display_name}
                  </Box>
                </MenuItem>
              ))}
            </Select>
          </FormControl>

          {selectedProvider && (
            <Alert severity="info" sx={{ my: 2 }}>
              {selectedProvider.description}
            </Alert>
          )}

          {/* Provider-specific config fields */}
          <Box sx={{ mt: 2 }}>
            {renderConfigFields()}
          </Box>

          <FormControlLabel
            control={
              <Switch
                checked={formData.is_active}
                onChange={(e) => setFormData(prev => ({ ...prev, is_active: e.target.checked }))}
              />
            }
            label="Active"
            sx={{ mt: 2 }}
          />

          {/* Test Result */}
          {testResult && (
            <Alert 
              severity={testResult.status === 'success' ? 'success' : 'error'} 
              sx={{ mt: 2 }}
            >
              {testResult.status === 'success' ? (
                <>
                  Provider test successful!
                  {testResult.operations && (
                    <Box component="ul" sx={{ mt: 1, mb: 0 }}>
                      <li>Store: {testResult.operations.store ? 'OK' : 'Failed'}</li>
                      <li>Retrieve: {testResult.operations.retrieve ? 'OK' : 'Failed'}</li>
                      <li>Delete: {testResult.operations.delete ? 'OK' : 'Failed'}</li>
                    </Box>
                  )}
                </>
              ) : (
                <>Test failed: {testResult.error}</>
              )}
            </Alert>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseDialog}>Cancel</Button>
          <Button 
            onClick={handleTest} 
            disabled={testMutation.isPending}
            startIcon={testMutation.isPending ? <CircularProgress size={18} /> : <TestIcon />}
          >
            Test
          </Button>
          <Button 
            variant="contained" 
            onClick={handleSubmit}
            disabled={saveMutation.isPending}
          >
            {saveMutation.isPending ? 'Saving...' : 'Save'}
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}

