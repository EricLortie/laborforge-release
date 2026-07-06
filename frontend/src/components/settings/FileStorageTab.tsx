import React, { useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import StorageIcon from '@mui/icons-material/Folder'
import PublicIcon from '@mui/icons-material/Public'
import DefaultIcon from '@mui/icons-material/Star'
import NetworkCheckIcon from '@mui/icons-material/NetworkCheck'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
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
import { ProviderCard } from '../card'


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

interface FileStorageProviderCreate {
  provider_name: string;
  provider_config: Record<string, any>;
  is_default: boolean;
  is_public: boolean;
}

export default function FileStorageTab() {
  const [openDialog, setOpenDialog] = useState(false);
  const [editingProvider, setEditingProvider] = useState<FileStorageProvider | null>(null);
  const [formData, setFormData] = useState<FileStorageProviderCreate>({
    provider_name: 'local',
    provider_config: {},
    is_default: false,
    is_public: false
  });

  const queryClient = useQueryClient();

  // Fetch file storage providers
  const { data: providers, isLoading, error } = useQuery({
    queryKey: ['file-storage-providers'],
    queryFn: async () => {
      const response = await api.get('/api/file-storage/providers');
      return response.data;
    }
  });

  // Create/Update provider mutation
  const createProviderMutation = useMutation({
    mutationFn: async (data: FileStorageProviderCreate) => {
      if (editingProvider) {
        return api.put(`/api/file-storage/providers/${editingProvider.id}`, data);
      } else {
        return api.post('/api/file-storage/providers', data);
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['file-storage-providers'] });
      handleCloseDialog();
    }
  });

  // Delete provider mutation
  const testProviderMutation = useMutation({
    mutationFn: async (id: number) =>
      (await api.post(`/api/file-storage/providers/${id}/test`)).data as { success: boolean; error?: string },
    onSuccess: (res) =>
      window.alert(res.success ? '✅ Storage round-trip passed (upload → read back → delete).' : `❌ ${res.error || 'Round-trip failed.'}`),
    onError: (e: any) => window.alert(`❌ ${e?.response?.data?.detail || e?.message || 'Test failed.'}`),
  });

  const deleteProviderMutation = useMutation({
    mutationFn: async (id: number) => {
      return api.delete(`/api/file-storage/providers/${id}`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['file-storage-providers'] });
    }
  });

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

  const handleDelete = (id: number) => {
    if (window.confirm('Are you sure you want to delete this storage provider?')) {
      deleteProviderMutation.mutate(id);
    }
  };

  const getProviderConfigFields = (providerName: string) => {
    switch (providerName) {
      case 'local':
        return (
          <TextField
            fullWidth
            label="Storage Path"
            value={formData.provider_config.path || ''}
            onChange={(e) => setFormData({
              ...formData,
              provider_config: { ...formData.provider_config, path: e.target.value }
            })}
            margin="normal"
            placeholder="/path/to/storage"
          />
        );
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
        Failed to load file storage providers: {error.message}
      </Alert>
    );
  }

  return (
    <Box>
      <Typography variant="h5" gutterBottom>
        File Storage Configuration
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
        Configure file storage providers for document uploads and management.
      </Typography>

      {/* Add Provider Button */}
      <Box sx={{ mb: 3 }}>
        <Button
          variant="contained"
          startIcon={<AddIcon />}
          onClick={() => handleOpenDialog()}
        >
          Add Storage Provider
        </Button>
      </Box>

      {/* Providers List */}
      <Grid container spacing={3}>
        {providers?.map((provider: FileStorageProvider) => (
          <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={provider.id}>
            <ProviderCard
              name={`${provider.provider_name.charAt(0).toUpperCase()}${provider.provider_name.slice(1).replace(/_/g, ' ')} Storage`}
              icon={<StorageIcon />}
              leftBadges={[
                ...(provider.is_default ? [{
                  label: 'Default',
                  color: 'primary' as const,
                  variant: 'filled' as const,
                  icon: <DefaultIcon />
                }] : []),
                ...(provider.is_public ? [{
                  label: 'Public',
                  color: 'secondary' as const,
                  variant: 'filled' as const,
                  icon: <PublicIcon />
                }] : []),
                {
                  label: provider.is_active ? 'Active' : 'Inactive',
                  color: provider.is_active ? ('success' as const) : ('default' as const),
                  variant: 'filled' as const
                }
              ]}
              rightBadges={[
                {
                  label: provider.provider_name.replace(/_/g, ' ').toUpperCase(),
                  variant: 'outlined' as const
                }
              ]}
              infoFields={[
                { label: 'Bucket', value: provider.provider_config?.bucket, monospace: true },
                { label: 'Path', value: provider.provider_config?.path, monospace: true },
                { label: 'Region', value: provider.provider_config?.region, monospace: true },
                { label: 'Endpoint', value: provider.provider_config?.endpoint, monospace: true }
              ]}
              timestamps={[
                { label: 'Created', value: provider.created_at },
                { label: 'Updated', value: provider.updated_at }
              ]}
              actions={[
                {
                  label: 'Test',
                  icon: <NetworkCheckIcon />,
                  onClick: () => testProviderMutation.mutate(provider.id),
                  variant: 'outlined',
                  loading: testProviderMutation.isPending,
                },
                {
                  label: 'Edit',
                  icon: <EditIcon />,
                  onClick: () => handleOpenDialog(provider),
                  variant: 'outlined'
                },
                {
                  label: 'Delete',
                  icon: <DeleteIcon />,
                  onClick: () => handleDelete(provider.id),
                  variant: 'outlined',
                  color: 'error'
                }
              ]}
            />
          </Grid>
        ))}
      </Grid>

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
              label="Public access (files stored here are publicly accessible)"
            />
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
    </Box>
  );
} 