import React, { useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import ErrorIcon from '@mui/icons-material/Error'
import LinkIcon from '@mui/icons-material/Link'
import RefreshIcon from '@mui/icons-material/Refresh'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import {
  Alert,
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Skeleton,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { useEcosystem } from '../EcosystemProvider'
import { GameChip, GameDialog, GameTooltip } from '../game'

interface ExternalAgent {
  id: number;
  slug: string;
  name: string;
  provider: string;
  model: string;
  visibility: string;
  is_active: boolean;
  enabled: boolean;
  ecosystem_id: number;
  persona?: string;
  instructions?: string;
  metadata?: Record<string, unknown>;
}

interface ProviderStatus {
  name: string;
  type: string;
  enabled: boolean;
  healthy?: boolean;
  base_url?: string;
  error?: string;
}

async function getExternalAgents(): Promise<{ agents: ExternalAgent[]; total: number }> {
  const response = await api.get('/external-agents/agents?include_inactive=true');
  return response.data;
}

async function getProviders(): Promise<{ providers: ProviderStatus[] }> {
  const response = await api.get('/external-agents/providers');
  return response.data;
}

async function deleteAgent(agentId: number): Promise<void> {
  await api.delete(`/external-agents/agents/${agentId}`);
}

async function updateAgent(agentId: number, data: Partial<ExternalAgent>): Promise<ExternalAgent> {
  const response = await api.patch(`/external-agents/agents/${agentId}`, data);
  return response.data;
}

export default function ExternalAgentsTab() {
  const navigate = useNavigate();
  const { slug: ecosystemSlug } = useEcosystem();
  const queryClient = useQueryClient();
  const [selectedAgent, setSelectedAgent] = useState<ExternalAgent | null>(null);
  const [editDialogOpen, setEditDialogOpen] = useState(false);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);

  const {
    data: agentsData,
    isLoading: agentsLoading,
    error: agentsError,
    refetch: refetchAgents,
  } = useQuery({
    queryKey: ['external-agents'],
    queryFn: getExternalAgents,
  });

  const {
    data: providersData,
    isLoading: providersLoading,
    error: providersError,
  } = useQuery({
    queryKey: ['external-providers'],
    queryFn: getProviders,
  });

  const deleteMutation = useMutation({
    mutationFn: deleteAgent,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['external-agents'] });
      setDeleteDialogOpen(false);
      setSelectedAgent(null);
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({ agentId, data }: { agentId: number; data: Partial<ExternalAgent> }) =>
      updateAgent(agentId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['external-agents'] });
      setEditDialogOpen(false);
      setSelectedAgent(null);
    },
  });

  const getProviderChip = (provider: string) => {
    const providerStatus = providersData?.providers.find((p) => p.name === provider);
    const isEnabled = providerStatus?.enabled ?? false;

    return (
      <GameChip
        size="small"
        label={provider}
        color={isEnabled ? 'primary' : 'default'}
        variant={isEnabled ? 'filled' : 'outlined'}
      />
    );
  };

  const getStatusChip = (agent: ExternalAgent) => {
    if (!agent.is_active || !agent.enabled) {
      return <GameChip icon={<ErrorIcon />} label="Disabled" color="error" size="small" />;
    }
    return <GameChip icon={<CheckCircleIcon />} label="Active" color="success" size="small" />;
  };

  const handleEditClick = (agent: ExternalAgent) => {
    setSelectedAgent(agent);
    setEditDialogOpen(true);
  };

  const handleDeleteClick = (agent: ExternalAgent) => {
    setSelectedAgent(agent);
    setDeleteDialogOpen(true);
  };

  const handleToggleEnabled = async (agent: ExternalAgent) => {
    await updateMutation.mutateAsync({
      agentId: agent.id,
      data: { enabled: !agent.enabled },
    });
  };

  if (agentsLoading || providersLoading) {
    return (
      <Box>
        <Typography variant="h5" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <SmartToyIcon /> External Agents
        </Typography>
        <Paper sx={{ p: 3, mt: 2 }}>
          <Skeleton variant="text" width="60%" height={32} />
          <Skeleton variant="rectangular" height={200} sx={{ mt: 2 }} />
        </Paper>
      </Box>
    );
  }

  if (agentsError || providersError) {
    return (
      <Box>
        <Typography variant="h5" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <SmartToyIcon /> External Agents
        </Typography>
        <Alert severity="error" sx={{ mt: 2 }}>
          Failed to load external agents. The API may not be available.
        </Alert>
      </Box>
    );
  }

  const agents = agentsData?.agents || [];
  const providers = providersData?.providers || [];
  const enabledProviders = providers.filter((p) => p.enabled);

  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
        <Typography variant="h5" sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <SmartToyIcon /> External Agents
        </Typography>
        <Box sx={{ display: 'flex', gap: 1 }}>
          <GameTooltip title="Refresh">
            <IconButton onClick={() => refetchAgents()}>
              <RefreshIcon />
            </IconButton>
          </GameTooltip>
        </Box>
      </Box>

      <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
        External agents are AI assistants powered by external runtimes like OpenClaw. They integrate with
        LaborForge via the A2A (Agent-to-Agent) protocol and can access platform capabilities through MCP tools.
      </Typography>

      {/* Provider Status */}
      <Paper sx={{ p: 3, mb: 3 }}>
        <Typography component="h3" variant="h6" gutterBottom>
          Providers
        </Typography>
        <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap' }}>
          {providers.map((provider) => (
            <GameChip
              key={provider.name}
              label={`${provider.name} (${provider.type})`}
              color={provider.enabled ? 'success' : 'default'}
              variant={provider.enabled ? 'filled' : 'outlined'}
              onClick={
                provider.name === 'openclaw'
                  ? () => navigate(`/ecosystem/${ecosystemSlug}/settings/openclaw`)
                  : undefined
              }
              sx={{ cursor: provider.name === 'openclaw' ? 'pointer' : 'default' }}
            />
          ))}
        </Box>
        {enabledProviders.length === 0 && (
          <Alert severity="info" sx={{ mt: 2 }}>
            No external agent providers are currently enabled. Configure OpenClaw to get started.
          </Alert>
        )}
      </Paper>

      {/* Agents Table */}
      <Paper sx={{ p: 3 }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
          <Typography component="h3" variant="h6">Agents ({agents.length})</Typography>
        </Box>

        {agents.length === 0 ? (
          <Alert severity="info">
            No external agents configured. External agents are created when you install and configure
            a provider like OpenClaw.
          </Alert>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Name</TableCell>
                  <TableCell>Slug</TableCell>
                  <TableCell>Provider</TableCell>
                  <TableCell>Model</TableCell>
                  <TableCell>Status</TableCell>
                  <TableCell>Visibility</TableCell>
                  <TableCell align="right">Actions</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {agents.map((agent) => (
                  <TableRow key={agent.id} hover>
                    <TableCell>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        {agent.metadata?.openclaw_config?.identity?.emoji || '🤖'}
                        {agent.name}
                      </Box>
                    </TableCell>
                    <TableCell>
                      <Typography variant="body2" color="text.secondary" sx={{ fontFamily: 'monospace' }}>
                        {agent.slug}
                      </Typography>
                    </TableCell>
                    <TableCell>{getProviderChip(agent.provider)}</TableCell>
                    <TableCell>
                      <Typography variant="body2" sx={{ fontFamily: 'monospace', fontSize: '0.8rem' }}>
                        {agent.model}
                      </Typography>
                    </TableCell>
                    <TableCell>{getStatusChip(agent)}</TableCell>
                    <TableCell>
                      <GameChip size="small" label={agent.visibility} variant="outlined" />
                    </TableCell>
                    <TableCell align="right">
                      <GameTooltip title={agent.enabled ? 'Disable' : 'Enable'}>
                        <Switch
                          size="small"
                          checked={agent.enabled}
                          onChange={() => handleToggleEnabled(agent)}
                        />
                      </GameTooltip>
                      <GameTooltip title="Edit">
                        <IconButton size="small" onClick={() => handleEditClick(agent)}>
                          <EditIcon fontSize="small" />
                        </IconButton>
                      </GameTooltip>
                      <GameTooltip title="Delete">
                        <IconButton
                          size="small"
                          color="error"
                          onClick={() => handleDeleteClick(agent)}
                        >
                          <DeleteIcon fontSize="small" />
                        </IconButton>
                      </GameTooltip>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </Paper>

      {/* Integration Info */}
      <Paper sx={{ p: 3, mt: 3 }}>
        <Typography component="h3" variant="h6" gutterBottom>
          How External Agents Work
        </Typography>
        <Typography variant="body2" color="text.secondary" paragraph>
          When you chat with an external agent, LaborForge routes the conversation to the external runtime
          (e.g., OpenClaw) using the A2A protocol. The external agent processes your request with its own
          tools and capabilities, then returns the response.
        </Typography>
        <Typography variant="body2" color="text.secondary">
          External agents can access LaborForge capabilities through the <strong>laborforge</strong> MCP skill,
          which provides RAG search, memory operations, and platform information.
        </Typography>
      </Paper>

      {/* Edit Dialog */}
      <GameDialog compat open={editDialogOpen} onClose={() => setEditDialogOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>Edit External Agent</DialogTitle>
        <DialogContent>
          {selectedAgent && (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, mt: 1 }}>
              <TextField
                label="Name"
                value={selectedAgent.name}
                onChange={(e) => setSelectedAgent({ ...selectedAgent, name: e.target.value })}
                fullWidth
              />
              <TextField
                label="Model"
                value={selectedAgent.model}
                onChange={(e) => setSelectedAgent({ ...selectedAgent, model: e.target.value })}
                fullWidth
              />
              <FormControl fullWidth>
                <InputLabel>Visibility</InputLabel>
                <Select
                  value={selectedAgent.visibility}
                  label="Visibility"
                  onChange={(e) => setSelectedAgent({ ...selectedAgent, visibility: e.target.value })}
                >
                  <MenuItem value="private">Private</MenuItem>
                  <MenuItem value="ecosystem">Ecosystem</MenuItem>
                  <MenuItem value="public">Public</MenuItem>
                </Select>
              </FormControl>
              <TextField
                label="Persona"
                value={selectedAgent.persona || ''}
                onChange={(e) => setSelectedAgent({ ...selectedAgent, persona: e.target.value })}
                multiline
                rows={3}
                fullWidth
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={selectedAgent.is_active}
                    onChange={(e) => setSelectedAgent({ ...selectedAgent, is_active: e.target.checked })}
                  />
                }
                label="Active"
              />
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setEditDialogOpen(false)}>Cancel</Button>
          <Button
            variant="contained"
            onClick={() => {
              if (selectedAgent) {
                updateMutation.mutate({
                  agentId: selectedAgent.id,
                  data: {
                    name: selectedAgent.name,
                    model: selectedAgent.model,
                    visibility: selectedAgent.visibility,
                    persona: selectedAgent.persona,
                    is_active: selectedAgent.is_active,
                  },
                });
              }
            }}
            disabled={updateMutation.isPending}
          >
            Save
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Delete Confirmation Dialog */}
      <GameDialog compat open={deleteDialogOpen} onClose={() => setDeleteDialogOpen(false)}>
        <DialogTitle>Delete External Agent</DialogTitle>
        <DialogContent>
          <Typography>
            Are you sure you want to delete <strong>{selectedAgent?.name}</strong>? This action cannot be
            undone.
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDeleteDialogOpen(false)}>Cancel</Button>
          <Button
            variant="contained"
            color="error"
            onClick={() => selectedAgent && deleteMutation.mutate(selectedAgent.id)}
            disabled={deleteMutation.isPending}
          >
            Delete
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}
