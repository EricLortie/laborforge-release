import React, { useState } from 'react'
import CheckCircle from '@mui/icons-material/CheckCircle'
import Cloud from '@mui/icons-material/Cloud'
import EditIcon from '@mui/icons-material/Edit'
import Error from '@mui/icons-material/Error'
import Folder from '@mui/icons-material/Folder'
import Info from '@mui/icons-material/Info'
import Settings from '@mui/icons-material/Settings'
import SpeedIcon from '@mui/icons-material/Speed'
import Star from '@mui/icons-material/Star'
import Storage from '@mui/icons-material/Storage'
import StorageIcon from '@mui/icons-material/Storage'
import MigrateIcon from '@mui/icons-material/SwapHoriz'
import TimelineIcon from '@mui/icons-material/Timeline'
import VisibilityIcon from '@mui/icons-material/Visibility'
import Warning from '@mui/icons-material/Warning'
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
  Divider,
  FormControl,
  FormControlLabel,
  FormHelperText,
  Grid,
  IconButton,
  InputLabel,
  LinearProgress,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { GameChip, GameDialog, GameTooltip } from '../game'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import {
  CardButtonLayout,
  CardHeader,
  CardMetricRow,
  CardSection,
  CardTextField
} from '../card'

interface FileStorageProvider {
  id: number;
  provider_name: string;
  provider_config: Record<string, any>;
  is_default: boolean;
  is_public: boolean;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

interface ProviderStatistics {
  provider_id: number;
  file_count: number;
  total_size_bytes: number;
  directory_count: number;
  last_file_upload: string | null;
  storage_used_percentage: number;
  available_space: number | null;
  error_rate: number;
  avg_response_time_ms: number;
}

interface ProviderHealth {
  provider_id: number;
  is_healthy: boolean;
  last_check: string;
  connectivity_status: string;
  storage_status: string;
  performance_status: string;
  error_count: number;
  warning_count: number;
  recommendations: string[];
}

interface MigrationRequest {
  source_provider_id: number;
  target_provider_id: number;
  file_ids?: number[];
  preserve_metadata: boolean;
  validate_after_migration: boolean;
}

interface MigrationStatus {
  migration_id: string;
  status: string;
  progress: number;
  files_total: number;
  files_migrated: number;
  files_failed: number;
  total_size_bytes: number;
  migrated_size_bytes: number;
  started_at: string;
  estimated_completion: string | null;
  error_message: string | null;
  details: Record<string, any>;
}

interface FileStorageProviderCreate {
  provider_name: string;
  provider_config: Record<string, any>;
  is_default: boolean;
  is_public: boolean;
}

interface StorageProvidersTabPanelProps {
  setSnackbar: (snackbar: {
    open: boolean;
    message: string;
    severity: 'success' | 'error' | 'info';
  }) => void;
}

const formatBytes = (bytes: number): string => {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
};

export default function StorageProvidersTabPanel({ setSnackbar }: StorageProvidersTabPanelProps) {
  const [openDialog, setOpenDialog] = useState(false);
  const [editingProvider, setEditingProvider] = useState<FileStorageProvider | null>(null);
  const [formData, setFormData] = useState<FileStorageProviderCreate>({
    provider_name: 'local',
    provider_config: {},
    is_default: false,
    is_public: false
  });
  
  // New state for enhanced features
  const [healthDialogOpen, setHealthDialogOpen] = useState(false);
  const [selectedProviderForHealth, setSelectedProviderForHealth] = useState<FileStorageProvider | null>(null);
  const [migrationDialogOpen, setMigrationDialogOpen] = useState(false);
  const [selectedProviderForMigration, setSelectedProviderForMigration] = useState<FileStorageProvider | null>(null);
  const [migrationTargetProvider, setMigrationTargetProvider] = useState<number | ''>('');

  const queryClient = useQueryClient();

  // Fetch file storage providers
  const { data: providers, isLoading, error } = useQuery({
    queryKey: ['file-storage-providers'],
    queryFn: async () => {
      const response = await api.get('/api/file-storage/providers');
      return response.data;
    }
  });

  // Fetch provider availability status
  const { data: providerAvailability } = useQuery({
    queryKey: ['provider-availability'],
    queryFn: async () => {
      try {
        const response = await api.get('/api/file-storage/providers/availability');
        return response.data;
      } catch (error) {
        console.warn('Failed to fetch provider availability:', error);
        return null;
      }
    },
    retry: false,
    retryOnMount: false
  });

  // Fetch provider statistics for all providers
  const { data: allProviderStats } = useQuery({
    queryKey: ['all-provider-stats', providers?.map((p: FileStorageProvider) => p.id)],
    queryFn: async () => {
      if (!providers || providers.length === 0) {
        return {};
      }
      
      const stats: Record<number, any> = {};
      for (const provider of providers) {
        try {
          const response = await api.get(`/api/file-storage/providers/${provider.id}/stats`);
          stats[provider.id] = response.data;
        } catch (error) {
          console.warn(`Failed to fetch stats for provider ${provider.id}:`, error);
          stats[provider.id] = null;
        }
      }
      return stats;
    },
    enabled: !!providers && providers.length > 0,
    retry: false,
    retryOnMount: false
  });

  // Sort providers: active first, then by name
  const sortedProviders = React.useMemo(() => {
    if (!providers) return [];
    return [...providers].sort((a, b) => {
      // Active providers first
      if (a.is_active && !b.is_active) return -1;
      if (!a.is_active && b.is_active) return 1;
      // Then sort by name
      return a.provider_name.localeCompare(b.provider_name);
    });
  }, [providers]);

  // Helper function to get human-readable provider names
  const getHumanReadableName = (providerName: string) => {
    const nameMap: Record<string, string> = {
      'local': 'Local Storage',
      'minio': 'MinIO Storage',
      'aws_s3': 'Amazon S3',
      'azure_blob': 'Azure Blob Storage',
      'google_cloud': 'Google Cloud Storage',
      'cloudflare_r2': 'Cloudflare R2'
    };
    return nameMap[providerName] || providerName.charAt(0).toUpperCase() + providerName.slice(1);
  };

  // Helper function to get provider icon with proper theming
  const getProviderIcon = (providerName: string) => {
    const iconProps = { sx: { fontSize: 24, color: 'primary.main' } };
    
    switch (providerName) {
      case 'local':
        return <StorageIcon {...iconProps} />;
      case 'minio':
        return <Cloud {...iconProps} />;
      case 'aws_s3':
        return <Cloud {...iconProps} />;
      case 'azure_blob':
        return <Cloud {...iconProps} />;
      case 'google_cloud':
        return <Cloud {...iconProps} />;
      case 'cloudflare_r2':
        return <Cloud {...iconProps} />;
      default:
        return <StorageIcon {...iconProps} />;
    }
  };

  // Helper function to check provider availability
  const getProviderAvailability = (providerName: string) => {
    if (!providerAvailability?.providers) {
      return { available: true, reason: null }; // Assume available if we can't check
    }
    
    const provider = providerAvailability.providers[providerName];
    if (!provider) {
      return { available: true, reason: null }; // Assume available if not in list
    }
    
    return {
      available: provider.available,
      reason: provider.reason
    };
  };

  // Create/Update provider mutation
  const createProviderMutation = useMutation({
    mutationFn: async (data: FileStorageProviderCreate) => {
      if (editingProvider) {
        const response = await api.put(`/api/file-storage/providers/${editingProvider.id}`, data);
        return response.data;
      } else {
        const response = await api.post('/api/file-storage/providers', data);
        return response.data;
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['file-storage-providers'] });
      handleCloseDialog();
      setSnackbar({
        open: true,
        message: `Storage provider ${editingProvider ? 'updated' : 'created'} successfully`,
        severity: 'success'
      });
    },
    onError: (error: any) => {
      setSnackbar({
        open: true,
        message: `Failed to ${editingProvider ? 'update' : 'create'} storage provider: ${error.response?.data?.detail || error.message}`,
        severity: 'error'
      });
    }
  });

  // Deactivate provider mutation (changed from delete)
  const deactivateProviderMutation = useMutation({
    mutationFn: async (providerId: number) => {
      const response = await api.put(`/api/file-storage/providers/${providerId}`, { is_active: false });
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['file-storage-providers'] });
      setSnackbar({
        open: true,
        message: 'Storage provider deactivated successfully',
        severity: 'success'
      });
    },
    onError: (error: any) => {
      setSnackbar({
        open: true,
        message: `Failed to deactivate storage provider: ${error.response?.data?.detail || error.message}`,
        severity: 'error'
      });
    }
  });

  // Migration mutation
  const migrationMutation = useMutation({
    mutationFn: async (migrationRequest: MigrationRequest): Promise<MigrationStatus> => {
      const response = await api.post('/api/file-storage/migrate', migrationRequest);
      return response.data;
    },
    onSuccess: (data: MigrationStatus) => {
      setMigrationDialogOpen(false);
      setSnackbar({
        open: true,
        message: `Migration started successfully. ${data.files_migrated} files migrated.`,
        severity: 'success'
      });
      // Refresh provider stats after migration
      queryClient.invalidateQueries({ queryKey: ['all-provider-stats'] });
    },
    onError: (error: any) => {
      setSnackbar({
        open: true,
        message: `Failed to start migration: ${error.response?.data?.detail || error.message}`,
        severity: 'error'
      });
    }
  });

  // Get available target providers (excluding source and inactive ones)
  const availableTargetProviders = React.useMemo(() => {
    if (!providers) return [];
    return providers.filter((p: FileStorageProvider) => 
      p.id !== selectedProviderForMigration?.id && 
      p.is_active && 
      p.provider_name !== selectedProviderForMigration?.provider_name
    );
  }, [providers, selectedProviderForMigration]);

  const handleOpenDialog = (provider?: FileStorageProvider) => {
    if (provider) {
      setEditingProvider(provider);
      setFormData({
        provider_name: provider.provider_name,
        provider_config: provider.provider_config,
        is_default: provider.is_default,
        is_public: provider.is_public
      });
    } else {
      setEditingProvider(null);
      setFormData({
        provider_name: 'local',
        provider_config: {},
        is_default: false,
        is_public: false
      });
    }
    setOpenDialog(true);
  };

  const handleCloseDialog = () => {
    setOpenDialog(false);
    setEditingProvider(null);
    setFormData({
      provider_name: 'local',
      provider_config: {},
      is_default: false,
      is_public: false
    });
  };

  const handleSubmit = () => {
    createProviderMutation.mutate(formData);
  };

  const handleDeactivate = (providerId: number) => {
    const provider = providers?.find((p: FileStorageProvider) => p.id === providerId);
    if (!provider) return;
    
    if (provider.is_default) {
      setSnackbar({
        open: true,
        message: 'Cannot deactivate the default provider. Please change the default provider first.',
        severity: 'info'
      });
      return;
    }
    
    if (window.confirm(
      `Are you sure you want to deactivate the "${provider.provider_name}" storage provider?\n\n` +
      `⚠️  WARNING: Files will remain stored but become inaccessible to users.\n` +
      `⚠️  To restore access, you must reactivate this provider.\n\n` +
      `This action can be undone by reactivating the provider.`
    )) {
      deactivateProviderMutation.mutate(providerId);
    }
  };

  const handleViewHealth = (provider: FileStorageProvider) => {
    setSelectedProviderForHealth(provider);
    setHealthDialogOpen(true);
  };

  const handleMigrate = (provider: FileStorageProvider) => {
    setSelectedProviderForMigration(provider);
    setMigrationDialogOpen(true);
  };

  const handleMigrationSubmit = () => {
    if (!migrationTargetProvider || !selectedProviderForMigration) return;
    
    const migrationRequest: MigrationRequest = {
      source_provider_id: selectedProviderForMigration.id,
      target_provider_id: Number(migrationTargetProvider),
      preserve_metadata: true,
      validate_after_migration: true
    };
    
    migrationMutation.mutate(migrationRequest);
  };

  const getProviderConfigFields = (providerName: string) => {
    switch (providerName) {
      case 'minio':
        return (
          <>
            <TextField
              fullWidth
              label="Endpoint"
              value={formData.provider_config.endpoint || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, endpoint: e.target.value }
              })}
              margin="normal"
              placeholder="http://localhost:9000"
            />
            <TextField
              fullWidth
              label="Access Key"
              value={formData.provider_config.access_key || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, access_key: e.target.value }
              })}
              margin="normal"
            />
            <TextField
              fullWidth
              label="Secret Key"
              type="password"
              value={formData.provider_config.secret_key || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, secret_key: e.target.value }
              })}
              margin="normal"
            />
            <TextField
              fullWidth
              label="Bucket"
              value={formData.provider_config.bucket || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, bucket: e.target.value }
              })}
              margin="normal"
              placeholder="laborforge"
            />
          </>
        );
      case 'aws_s3':
        return (
          <>
            <TextField
              fullWidth
              label="Region"
              value={formData.provider_config.region || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, region: e.target.value }
              })}
              margin="normal"
              placeholder="us-east-1"
            />
            <TextField
              fullWidth
              label="Bucket"
              value={formData.provider_config.bucket || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, bucket: e.target.value }
              })}
              margin="normal"
            />
          </>
        );
      default:
        return null;
    }
  };

  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '50vh' }}>
        <CircularProgress />
      </Box>
    );
  }

  if (error) {
    return (
      <Alert severity="error">
        Failed to load file storage providers: {(error as any).message || 'Unknown error'}
      </Alert>
    );
  }

  return (
    <Box>
      {/* Header */}
      <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
        <Typography variant="h6">Storage Providers</Typography>
        <Typography variant="body2" color="text.secondary">
          Providers configured in ecosystem 1 (admin)
        </Typography>
      </Box>

      {/* Info Alert */}
      <Alert severity="info" sx={{ mb: 3 }}>
        <Typography variant="body2">
          <strong>File Storage Configuration:</strong> Configure where uploaded documents are stored.
          <br />
          <Typography variant="caption" component="span">
            Storage providers are configured in ecosystem 1 (admin) for testing and configuration. 
            Use "Available to other ecosystems" to make providers visible to other ecosystems.
            Each ecosystem can customize provider settings while using the shared infrastructure.
          </Typography>
        </Typography>
      </Alert>

      {/* Providers List */}
      <Typography variant="h6" gutterBottom>
        Configured Providers
      </Typography>

      {isLoading ? (
        <Box display="flex" justifyContent="center" py={4}>
          <CircularProgress />
        </Box>
      ) : error ? (
        <Alert severity="error" sx={{ mb: 3 }}>
          <Typography variant="body2">
            Failed to load storage providers: {(error as any).message || 'Unknown error'}
          </Typography>
        </Alert>
      ) : !providers || providers.length === 0 ? (
        <Card>
          <CardContent sx={{ textAlign: 'center', py: 4 }}>
            <Storage sx={{ fontSize: 64, color: 'text.secondary', mb: 2 }} />
            <Typography variant="h6" color="textSecondary" gutterBottom>
              No storage providers configured
            </Typography>
            <Typography variant="body2" color="textSecondary" sx={{ mb: 2 }}>
              Add your first storage provider to start uploading and managing documents.
            </Typography>
            <Button
              variant="contained"
              startIcon={<EditIcon />}
              onClick={() => handleOpenDialog()}
            >
              Add Storage Provider
            </Button>
          </CardContent>
        </Card>
      ) : (
        <Grid container spacing={3}>
          {sortedProviders?.map((provider: FileStorageProvider, index: number) => {
            const providerStats = allProviderStats?.[provider.id];
            const availability = getProviderAvailability(provider.provider_name);
            const isAvailable = availability.available;
            const availabilityReason = availability.reason || 'Unknown';

            return (
              <Grid item xs={12} md={3} key={provider.id}>
                <Card sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
                  <CardContent sx={{ flexGrow: 1, pb: 1 }}>
                    {/* Header with badges */}
                    <CardHeader
                      leadingIcon={getProviderIcon(provider.provider_name)}
                      leftBadges={[
                        ...(provider.is_default ? [{
                          label: 'Default',
                          color: 'primary' as const,
                          variant: 'filled' as const,
                          icon: <Star />
                        }] : []),
                        ...(provider.is_public ? [{
                          label: 'Public',
                          color: 'secondary' as const,
                          variant: 'outlined' as const
                        }] : []),
                        ...((() => {
                          const availability = getProviderAvailability(provider.provider_name);
                          if (!availability.available) {
                            return [{
                              label: 'Deps Missing',
                              color: 'warning' as const,
                              variant: 'outlined' as const,
                              tooltip: availability.reason || 'Dependencies missing'
                            }];
                          }
                          return [];
                        })())
                      ]}
                      rightBadges={[
                        {
                          label: provider.is_active ? 'Active' : 'Inactive',
                          color: (provider.is_active ? 'success' : 'default') as const,
                          variant: 'filled' as const
                        }
                      ]}
                    />
                    
                    {/* Title */}
                    <Typography variant="h6" component="h3" gutterBottom>
                      {getHumanReadableName(provider.provider_name)}
                    </Typography>
                    
                    {/* File Statistics */}
                    {providerStats && (
                      <CardSection mb={2}>
                        <CardMetricRow
                          metrics={[
                            { label: 'Files', value: providerStats.file_count },
                            { label: 'Size', value: formatBytes(providerStats.total_size_bytes) },
                            { label: 'Dirs', value: providerStats.directory_count }
                          ]}
                        />
                        <Box sx={{ mt: 1 }}>
                          <LinearProgress 
                            variant="determinate" 
                            value={providerStats.storage_used_percentage} 
                            sx={{ height: 8, borderRadius: 4, mb: 0.5 }}
                          />
                          <Typography variant="caption" color="text.secondary">
                            {providerStats.storage_used_percentage.toFixed(1)}% used
                          </Typography>
                        </Box>
                      </CardSection>
                    )}
                    
                    {/* Created/Updated Dates */}
                    <CardSection>
                      <CardMetricRow
                        metrics={[
                          { label: 'Created', value: new Date(provider.created_at).toLocaleDateString() },
                          { label: 'Updated', value: new Date(provider.updated_at).toLocaleDateString() }
                        ]}
                      />
                    </CardSection>
                  </CardContent>
                  
                  {/* Actions */}
                  <CardActions sx={{ p: 2, pt: 0 }}>
                    <CardButtonLayout
                      squareButtons={true}
                      spacing={1}
                      buttons={[
                        {
                          label: 'Edit',
                          icon: <EditIcon />,
                          onClick: () => handleOpenDialog(provider),
                          variant: 'outlined' as const
                        },
                        {
                          label: 'Health',
                          icon: <VisibilityIcon />,
                          onClick: () => {
                            setSelectedProviderForHealth(provider);
                            setHealthDialogOpen(true);
                          },
                          variant: 'outlined' as const
                        },
                        {
                          label: 'Migrate',
                          icon: <MigrateIcon />,
                          onClick: () => {
                            setSelectedProviderForMigration(provider);
                            setMigrationDialogOpen(true);
                          },
                          variant: 'outlined' as const
                        }
                      ]}
                    />
                  </CardActions>
                </Card>
              </Grid>
            );
          })}
        </Grid>
      )}

      {/* Add/Edit Provider Dialog */}
      <GameDialog compat open={openDialog} onClose={handleCloseDialog} maxWidth="sm" fullWidth>
        <DialogTitle>
          {editingProvider ? 'Edit Storage Provider' : 'Add Storage Provider'}
        </DialogTitle>
        <DialogContent>
          <FormControl fullWidth margin="normal">
            <InputLabel>Provider Type</InputLabel>
            <Select
              value={formData.provider_name}
              onChange={(e) => setFormData({
                ...formData,
                provider_name: e.target.value,
                provider_config: {} // Reset config when provider changes
              })}
            >
              <MenuItem value="local">Local Storage</MenuItem>
              <MenuItem value="minio">MinIO (S3 Compatible)</MenuItem>
              <MenuItem value="aws_s3">AWS S3</MenuItem>
              <MenuItem value="azure_blob">Azure Blob Storage</MenuItem>
              <MenuItem value="google_cloud">Google Cloud Storage</MenuItem>
            </Select>
          </FormControl>

          {getProviderConfigFields(formData.provider_name)}

          <Box sx={{ mt: 2 }}>
            <FormControlLabel
              control={
                <Switch
                  checked={formData.is_default}
                  onChange={(e) => setFormData({
                    ...formData,
                    is_default: e.target.checked
                  })}
                />
              }
              label="Set as default provider"
            />
          </Box>

          <Box sx={{ mt: 1 }}>
            <FormControlLabel
              control={
                <Switch
                  checked={formData.is_public}
                  onChange={(e) => setFormData({
                    ...formData,
                    is_public: e.target.checked
                  })}
                />
              }
              label="Available to other ecosystems (this provider can be used by other ecosystems)"
            />
            <FormHelperText>
              This controls whether other ecosystems can see and use this storage provider.
              When enabled, other ecosystems can configure and use this provider.
            </FormHelperText>
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseDialog}>Cancel</Button>
          <Button 
            onClick={handleSubmit} 
            variant="contained"
            disabled={createProviderMutation.isPending}
          >
            {createProviderMutation.isPending ? <CircularProgress size={20} /> : 'Save'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Provider Health Dialog */}
      <GameDialog compat open={healthDialogOpen} onClose={() => setHealthDialogOpen(false)} maxWidth="md" fullWidth>
        <DialogTitle>
          Provider Health & Metrics - {selectedProviderForHealth?.provider_name}
        </DialogTitle>
        <DialogContent>
          {selectedProviderForHealth && (
            <ProviderHealthDialog 
              provider={selectedProviderForHealth} 
              onClose={() => setHealthDialogOpen(false)}
            />
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setHealthDialogOpen(false)}>Close</Button>
        </DialogActions>
      </GameDialog>

      {/* Migration Dialog */}
      <GameDialog compat open={migrationDialogOpen} onClose={() => setMigrationDialogOpen(false)} maxWidth="md" fullWidth>
        <DialogTitle>
          Migrate Files - {selectedProviderForMigration?.provider_name}
        </DialogTitle>
        <DialogContent>
          {selectedProviderForMigration && (
            <MigrationDialog 
              sourceProvider={selectedProviderForMigration}
              targetProviders={availableTargetProviders}
              onClose={() => setMigrationDialogOpen(false)}
              onSubmit={handleMigrationSubmit}
              migrationTarget={migrationTargetProvider}
              onTargetChange={setMigrationTargetProvider}
              isSubmitting={migrationMutation.isPending}
            />
          )}
        </DialogContent>
      </GameDialog>
    </Box>
  );
}

// Provider Health Dialog Component
function ProviderHealthDialog({ provider, onClose }: { provider: FileStorageProvider; onClose: () => void }) {
  const { data: health, isLoading } = useQuery({
    queryKey: ['provider-health', provider.id],
    queryFn: async () => {
      const response = await api.get(`/api/file-storage/providers/${provider.id}/health`);
      return response.data;
    }
  });

  const { data: stats } = useQuery({
    queryKey: ['provider-stats', provider.id],
    queryFn: async () => {
      try {
        const response = await api.get(`/api/file-storage/providers/${provider.id}/stats`);
        return response.data;
      } catch (error) {
        return null;
      }
    }
  });

  if (isLoading) {
    return <CircularProgress />;
  }

  if (!health) {
    return <Alert severity="error">Failed to load provider health data</Alert>;
  }

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'connected':
      case 'normal':
        return 'success';
      case 'degraded':
      case 'warning':
        return 'warning';
      case 'disconnected':
      case 'critical':
      case 'poor':
        return 'error';
      default:
        return 'default';
    }
  };

  const getStatusIcon = (status: string) => {
    switch (status) {
      case 'connected':
      case 'normal':
        return <CheckCircle color="success" />;
      case 'degraded':
      case 'warning':
        return <Warning color="warning" />;
      case 'disconnected':
      case 'critical':
      case 'poor':
        return <Error color="error" />;
      default:
        return <Info color="info" />;
    }
  };

  return (
    <Box>
      <Grid container spacing={3}>
        {/* Health Status */}
        <Grid item xs={12} md={6}>
          <Typography variant="h6" gutterBottom>Health Status</Typography>
          <List>
            <ListItem>
              <ListItemIcon>
                {getStatusIcon(health.is_healthy ? 'connected' : 'disconnected')}
              </ListItemIcon>
              <ListItemText 
                primary="Overall Health" 
                secondary={health.is_healthy ? 'Healthy' : 'Unhealthy'}
              />
            </ListItem>
            <ListItem>
              <ListItemIcon>
                {getStatusIcon(health.connectivity_status)}
              </ListItemIcon>
              <ListItemText 
                primary="Connectivity" 
                secondary={health.connectivity_status}
              />
            </ListItem>
            <ListItem>
              <ListItemIcon>
                {getStatusIcon(health.storage_status)}
              </ListItemIcon>
              <ListItemText 
                primary="Storage Status" 
                secondary={health.storage_status}
              />
            </ListItem>
            <ListItem>
              <ListItemIcon>
                {getStatusIcon(health.performance_status)}
              </ListItemIcon>
              <ListItemText 
                primary="Performance" 
                secondary={health.performance_status}
              />
            </ListItem>
          </List>
        </Grid>

        {/* Metrics */}
        <Grid item xs={12} md={6}>
          <Typography variant="h6" gutterBottom>Metrics</Typography>
          <List>
            <ListItem>
              <ListItemIcon><Error /></ListItemIcon>
              <ListItemText 
                primary="Errors" 
                secondary={health.error_count}
              />
            </ListItem>
            <ListItem>
              <ListItemIcon><Warning /></ListItemIcon>
              <ListItemText 
                primary="Warnings" 
                secondary={health.warning_count}
              />
            </ListItem>
            <ListItem>
              <ListItemIcon><TimelineIcon /></ListItemIcon>
              <ListItemText 
                primary="Last Check" 
                secondary={new Date(health.last_check).toLocaleString()}
              />
            </ListItem>
          </List>
        </Grid>

        {/* File Statistics */}
        {stats && (
          <Grid item xs={12}>
            <Divider sx={{ my: 2 }} />
            <Typography variant="h6" gutterBottom>File Statistics</Typography>
            <Grid container spacing={2}>
              <Grid item xs={12} sm={4}>
                <Box 
                  textAlign="center" 
                  p={2} 
                  bgcolor="background.paper" 
                  border={1}
                  borderColor="divider"
                  borderRadius={1}
                  sx={{ 
                    '&:hover': { 
                      bgcolor: 'action.hover',
                      borderColor: 'primary.main'
                    }
                  }}
                >
                  <Typography variant="h4" color="primary.main">{stats.file_count}</Typography>
                  <Typography variant="body2" color="text.secondary">Files</Typography>
                </Box>
              </Grid>
              <Grid item xs={12} sm={4}>
                <Box 
                  textAlign="center" 
                  p={2} 
                  bgcolor="background.paper" 
                  border={1}
                  borderColor="divider"
                  borderRadius={1}
                  sx={{ 
                    '&:hover': { 
                      bgcolor: 'action.hover',
                      borderColor: 'secondary.main'
                    }
                  }}
                >
                  <Typography variant="h4" color="secondary.main">
                    {stats.total_size_bytes > 1024 * 1024 * 1024 
                      ? (stats.total_size_bytes / (1024 * 1024 * 1024)).toFixed(1) + ' GB'
                      : (stats.total_size_bytes / (1024 * 1024)).toFixed(1) + ' MB'
                    }
                  </Typography>
                  <Typography variant="body2" color="text.secondary">Total Size</Typography>
                </Box>
              </Grid>
              <Grid item xs={12} sm={4}>
                <Box 
                  textAlign="center" 
                  p={2} 
                  bgcolor="background.paper" 
                  border={1}
                  borderColor="divider"
                  borderRadius={1}
                  sx={{ 
                    '&:hover': { 
                      bgcolor: 'action.hover',
                      borderColor: 'info.main'
                    }
                  }}
                >
                  <Typography variant="h4" color="info.main">{stats.directory_count}</Typography>
                  <Typography variant="body2" color="text.secondary">Directories</Typography>
                </Box>
              </Grid>
            </Grid>
          </Grid>
        )}

        {/* Recommendations */}
        {health.recommendations.length > 0 && (
          <Grid item xs={12}>
            <Divider sx={{ my: 2 }} />
            <Typography variant="h6" gutterBottom>Recommendations</Typography>
            <List>
              {health.recommendations.map((rec: string, index: number) => (
                <ListItem key={index}>
                  <ListItemIcon><Info color="info" /></ListItemIcon>
                  <ListItemText primary={rec} />
                </ListItem>
              ))}
            </List>
          </Grid>
        )}
      </Grid>
    </Box>
  );
}

// Migration Dialog Component
function MigrationDialog({ 
  sourceProvider, 
  targetProviders, 
  onClose, 
  onSubmit, 
  migrationTarget, 
  onTargetChange,
  isSubmitting 
}: { 
  sourceProvider: FileStorageProvider; 
  targetProviders: FileStorageProvider[]; 
  onClose: () => void; 
  onSubmit: () => void;
  migrationTarget: number | '';
  onTargetChange: (value: number | '') => void;
  isSubmitting: boolean;
}) {
  // Helper function to get human-readable provider names
  const getHumanReadableName = (providerName: string) => {
    const nameMap: Record<string, string> = {
      'local': 'Local Storage',
      'minio': 'MinIO Storage',
      'aws_s3': 'Amazon S3',
      'azure_blob': 'Azure Blob Storage',
      'google_cloud': 'Google Cloud Storage',
      'cloudflare_r2': 'Cloudflare R2'
    };
    return nameMap[providerName] || providerName.charAt(0).toUpperCase() + providerName.slice(1);
  };

  const { data: sourceStats } = useQuery({
    queryKey: ['provider-stats', sourceProvider.id],
    queryFn: async () => {
      try {
        const response = await api.get(`/api/file-storage/providers/${sourceProvider.id}/stats`);
        return response.data;
      } catch (error) {
        return null;
      }
    }
  });

  const estimatedDuration = sourceStats ?
    `${Math.ceil(sourceStats.file_count / 100)} minutes` : 
    'Unknown';

  const warnings = [];
  if (sourceStats?.file_count === 0) {
    warnings.push('No files to migrate');
  }
  if (!migrationTarget) {
    warnings.push('Please select a target provider');
  }
  if (sourceProvider.is_default) {
    warnings.push('This is the default provider - consider changing default before migration');
  }
  
  // Check if target provider is available (simplified to avoid hooks violations)
  if (migrationTarget) {
    const targetProvider = targetProviders.find((p: FileStorageProvider) => p.id === migrationTarget);
    if (targetProvider && !targetProvider.is_active) {
      warnings.push(`Target provider '${targetProvider.provider_name}' is inactive`);
    }
  }

  return (
    <Box>
      <Alert severity="info" sx={{ mb: 2 }}>
        <Typography variant="body2">
          <strong>Migration Warning:</strong> This operation will move files from one storage provider to another.
          Files will remain accessible during and after migration. The original files will be preserved until
          migration is complete and verified.
        </Typography>
      </Alert>

      <Grid container spacing={3}>
        <Grid item xs={12} md={6}>
          <Typography variant="h6" gutterBottom>Source Provider</Typography>
          <Box 
            p={2} 
            bgcolor="background.paper" 
            border={1}
            borderColor="divider"
            borderRadius={1}
            sx={{ 
              '&:hover': { 
                bgcolor: 'action.hover',
                borderColor: 'primary.main'
              }
            }}
          >
            <Typography variant="body1" fontWeight="bold" color="text.primary">
              {getHumanReadableName(sourceProvider.provider_name)}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Files: {sourceStats?.file_count || 0}<br />
              Size: {sourceStats ? formatBytes(sourceStats.total_size_bytes) : 'Unknown'}<br />
              Status: {sourceProvider.is_active ? 'Active' : 'Inactive'}
            </Typography>
          </Box>
        </Grid>

        <Grid item xs={12} md={6}>
          <Typography variant="h6" gutterBottom>Target Provider</Typography>
          <FormControl fullWidth>
            <InputLabel>Select Target Provider</InputLabel>
            <Select
              value={migrationTarget}
              onChange={(e) => onTargetChange(e.target.value as number)}
              label="Select Target Provider"
            >
              {targetProviders.map(provider => (
                <MenuItem key={provider.id} value={provider.id}>
                  {getHumanReadableName(provider.provider_name)} ({provider.is_active ? 'Active' : 'Inactive'})
                </MenuItem>
              ))}
            </Select>
          </FormControl>
        </Grid>

        <Grid item xs={12}>
          <Typography variant="h6" gutterBottom>Migration Details</Typography>
          <Box 
            p={2} 
            bgcolor="background.paper" 
            border={1}
            borderColor="divider"
            borderRadius={1}
            sx={{ 
              '&:hover': { 
                bgcolor: 'action.hover',
                borderColor: 'secondary.main'
              }
            }}
          >
            <Typography variant="body2" color="text.secondary">
              <strong>Estimated Duration:</strong> {estimatedDuration}<br />
              <strong>Files to Migrate:</strong> {sourceStats?.file_count || 0}<br />
              <strong>Total Size:</strong> {sourceStats ? formatBytes(sourceStats.total_size_bytes) : 'Unknown'}<br />
              <strong>Metadata Preservation:</strong> Enabled<br />
              <strong>Post-Migration Validation:</strong> Enabled
            </Typography>
          </Box>
        </Grid>

        {warnings.length > 0 && (
          <Grid item xs={12}>
            <Alert severity="warning">
              <Typography variant="body2">
                <strong>Warnings:</strong>
              </Typography>
              <List dense>
                {warnings.map((warning, index) => (
                  <ListItem key={index} sx={{ py: 0 }}>
                    <ListItemText primary={warning} />
                  </ListItem>
                ))}
              </List>
            </Alert>
          </Grid>
        )}
      </Grid>

      <Box sx={{ mt: 3, display: 'flex', gap: 2, justifyContent: 'flex-end' }}>
        <Button onClick={onClose}>Cancel</Button>
        <Button 
          variant="contained" 
          onClick={onSubmit}
          disabled={isSubmitting || warnings.length > 0 || !migrationTarget}
          startIcon={isSubmitting ? <CircularProgress size={20} /> : <MigrateIcon />}
        >
          {isSubmitting ? 'Starting Migration...' : 'Start Migration'}
        </Button>
      </Box>
    </Box>
  );
} 