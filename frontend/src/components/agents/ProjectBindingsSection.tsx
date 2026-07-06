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
import type { ProjectBinding, ProjectBindingCreate, ProjectBindingUpdate, ProjectProvider } from '../../types'
import { ProviderCard } from '../card/ProviderCard'


interface ProjectBindingsSectionProps {
  agentId: number;
}

export default function ProjectBindingsSection({ agentId }: ProjectBindingsSectionProps) {
  const queryClient = useQueryClient();

  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingBinding, setEditingBinding] = useState<ProjectBinding | null>(null);
  const [bindingConfigJson, setBindingConfigJson] = useState('{}');
  const [configError, setConfigError] = useState<string | null>(null);

  const [bindingForm, setBindingForm] = useState<ProjectBindingCreate>({
    project_provider_id: 0,
    project_id: '',
    project_name: '',
    project_key: '',
    can_read: true,
    can_create: true,
    can_update: true,
    can_delete: false,
    can_assign: true,
    can_transition: true,
    can_comment: true,
    is_primary: false,
    binding_config: {},
  });

  const { data: providers, isLoading: providersLoading } = useQuery({
    queryKey: ['project-providers'],
    queryFn: async () => (await api.get('/api/project-providers')).data as ProjectProvider[],
  });

  const { data: bindings, isLoading: bindingsLoading, error: bindingsError } = useQuery({
    queryKey: ['project-bindings', agentId],
    queryFn: async () =>
      (await api.get(`/api/agent-integrations/agents/${agentId}/projects`)).data as ProjectBinding[],
  });

  const providersById = useMemo(() => {
    const map = new Map<number, ProjectProvider>();
    (providers || []).forEach(p => map.set(p.id, p));
    return map;
  }, [providers]);

  const saveBinding = useMutation({
    mutationFn: async (data: ProjectBindingCreate | ProjectBindingUpdate) => {
      if (editingBinding) {
        return api.put(`/api/agent-integrations/agents/${agentId}/projects/${editingBinding.id}`, data);
      }
      return api.post(`/api/agent-integrations/agents/${agentId}/projects`, data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['project-bindings', agentId] });
      setDialogOpen(false);
      setEditingBinding(null);
    },
  });

  const deleteBinding = useMutation({
    mutationFn: async (id: number) =>
      api.delete(`/api/agent-integrations/agents/${agentId}/projects/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['project-bindings', agentId] }),
  });

  const openDialog = (binding?: ProjectBinding) => {
    setConfigError(null);
    if (binding) {
      setEditingBinding(binding);
      setBindingForm({
        project_provider_id: binding.project_provider_id,
        provider_override_id: binding.provider_override_id ?? null,
        project_id: binding.project_id,
        project_name: binding.project_name || '',
        project_key: binding.project_key || '',
        can_read: binding.can_read,
        can_create: binding.can_create,
        can_update: binding.can_update,
        can_delete: binding.can_delete,
        can_assign: binding.can_assign,
        can_transition: binding.can_transition,
        can_comment: binding.can_comment,
        is_primary: binding.is_primary,
        binding_config: binding.binding_config || {},
      });
      setBindingConfigJson(JSON.stringify(binding.binding_config || {}, null, 2));
    } else {
      setEditingBinding(null);
      setBindingForm({
        project_provider_id: providers?.[0]?.id || 0,
        project_id: '',
        project_name: '',
        project_key: '',
        can_read: true,
        can_create: true,
        can_update: true,
        can_delete: false,
        can_assign: true,
        can_transition: true,
        can_comment: true,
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
        <Typography>Loading project bindings...</Typography>
      </Box>
    );
  }

  return (
    <Box sx={{ mt: 3 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
        <Typography variant="h6">Project Bindings</Typography>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => openDialog()}>
          Add Project
        </Button>
      </Box>

      {!providers || providers.length === 0 ? (
        <Alert severity="warning" sx={{ mb: 2 }}>
          No project providers configured. Connect a project provider before binding.
        </Alert>
      ) : null}

      {bindingsError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to load project bindings.
        </Alert>
      )}

      <Grid container spacing={2}>
        {(bindings || []).map(binding => {
          const provider = providersById.get(binding.project_provider_id);
          const infoFields = [
            { label: 'Provider', value: provider?.provider_name || binding.provider_name },
            { label: 'Project ID', value: binding.project_id },
            { label: 'Project Key', value: binding.project_key || '—' },
          ];

          return (
            <Grid key={binding.id} item xs={12} md={6}>
              <ProviderCard
                name={binding.project_name || binding.project_id}
                description="Project"
                leftBadges={[
                  {
                    label: binding.is_primary ? 'Primary' : 'Linked',
                    color: binding.is_primary ? 'warning' : 'default',
                  },
                ]}
                rightBadges={[
                  {
                    label: provider?.oauth_status || binding.oauth_status || 'unknown',
                    color: ['authenticated', 'not_required'].includes(provider?.oauth_status || binding.oauth_status || '')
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
        <DialogTitle>{editingBinding ? 'Edit Project Binding' : 'Add Project Binding'}</DialogTitle>
        <DialogContent>
          <Box sx={{ mt: 1 }}>
            <FormControl fullWidth sx={{ mb: 2 }}>
              <InputLabel>Provider</InputLabel>
              <Select
                value={bindingForm.project_provider_id}
                label="Provider"
                onChange={(e) =>
                  setBindingForm({ ...bindingForm, project_provider_id: Number(e.target.value) })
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
              label="Project ID"
              value={bindingForm.project_id}
              onChange={(e) => setBindingForm({ ...bindingForm, project_id: e.target.value })}
              fullWidth
              sx={{ mb: 2 }}
            />

            <TextField
              label="Project Name"
              value={bindingForm.project_name || ''}
              onChange={(e) => setBindingForm({ ...bindingForm, project_name: e.target.value })}
              fullWidth
              sx={{ mb: 2 }}
            />

            <TextField
              label="Project Key"
              value={bindingForm.project_key || ''}
              onChange={(e) => setBindingForm({ ...bindingForm, project_key: e.target.value })}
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
              label="Primary Project"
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
                  checked={bindingForm.can_create ?? true}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_create: e.target.checked })}
                />
              }
              label="Create"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.can_update ?? true}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_update: e.target.checked })}
                />
              }
              label="Update"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.can_assign ?? true}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_assign: e.target.checked })}
                />
              }
              label="Assign"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={bindingForm.can_comment ?? true}
                  onChange={(e) => setBindingForm({ ...bindingForm, can_comment: e.target.checked })}
                />
              }
              label="Comment"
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

