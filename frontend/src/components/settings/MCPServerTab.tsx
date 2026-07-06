import React, { useEffect, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CloudIcon from '@mui/icons-material/Cloud'
import CodeIcon from '@mui/icons-material/Code'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import ErrorIcon from '@mui/icons-material/Error'
import LinkIcon from '@mui/icons-material/Link'
import LinkOffIcon from '@mui/icons-material/LinkOff'
import RefreshIcon from '@mui/icons-material/Refresh'
import SettingsIcon from '@mui/icons-material/Settings'
import TableChartIcon from '@mui/icons-material/TableChart'
import ViewModuleIcon from '@mui/icons-material/ViewModule'
import VisibilityIcon from '@mui/icons-material/Visibility'
import VpnKeyIcon from '@mui/icons-material/VpnKey'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Alert as MuiAlert,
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
  Paper,
  Select,
  Snackbar,
  Switch,
  Tab,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { ProviderCard } from '../card/ProviderCard'
import { useEcosystem } from '../EcosystemProvider'
import MCPTableView from '../MCPTableView'
import MCPVisualization from '../MCPVisualization'
import SubscriptionMenu from '../social/SubscriptionMenu'
import { useSession } from '../SessionManager'
import { getIntegrationReadiness, IntegrationSurfaceHeader } from './IntegrationContract'
import { GameChip, GameDialog, GameTooltip } from '../game'

// ============================================================================
// Types
// ============================================================================

interface MCPServerDefinition {
  id: number;
  name: string;
  display_name: string;
  description: string;
  transport_type: string;
  scope: string;
  is_official: boolean;
  is_internal: boolean;
  config_schema?: any;
  auth_type?: string;  // 'none' | 'api_key' | 'oauth' | 'jwt'
  oauth_provider_id?: number;
  oauth_scopes?: string[];
}

interface MCPServerInstance {
  id: number;
  definition_id: number;
  ecosystem_id?: number;
  instance_name: string;
  container_name?: string;
  status: string;
  connection_config: any;
  region?: string;
  cpu_limit?: number;
  memory_limit_mb?: number;
  enabled: boolean;
  last_health_check?: string;
  last_error?: string;
  last_tool_sync?: string;
  created_at: string;
  updated_at: string;
  definition_name?: string;
  discovered_tool_count: number;
  // OAuth fields
  oauth_status?: string;  // 'not_required' | 'needs_auth' | 'authenticated' | 'expired' | 'error'
  oauth_user_id?: number;
  oauth_connected_at?: string;
  last_token_refresh?: string;
  oauth_error?: string;
  definition?: MCPServerDefinition;
}

interface OAuthStatus {
  instance_id: number;
  instance_name: string;
  oauth_required: boolean;
  oauth_status: string;
  oauth_provider?: string;
  connected_at?: string;
  connected_by_user_id?: number;
  last_refresh?: string;
  scopes?: string[];
  error?: string;
}

interface MCPServerFormData {
  definition_id: number;
  instance_name: string;
  connection_config: {
    url?: string;
    transport?: string;
    [key: string]: any;
  };
  secrets?: {
    api_key?: string;
    [key: string]: string;
  };
  region?: string;
  cpu_limit?: number;
  memory_limit_mb?: number;
  enabled: boolean;
}

interface MCPResource {
  id: number;
  uri: string;
  name: string;
  description?: string;
  mime_type?: string;
  size_bytes?: number;
  is_template: boolean;
  enabled: boolean;
  first_discovered?: string;
  last_discovered?: string;
  last_fetched?: string;
}

interface MCPPrompt {
  id: number;
  name: string;
  description?: string;
  arguments?: Array<{
    name: string;
    description?: string;
    required?: boolean;
  }>;
  enabled: boolean;
  first_discovered?: string;
  last_discovered?: string;
}

// ============================================================================
// API Functions
// ============================================================================

const fetchMCPDefinitions = async (): Promise<MCPServerDefinition[]> => {
  const response = await api.get('/api/mcp-servers/definitions');
  return response.data;
};

const fetchMCPServers = async (scope: 'ecosystem' | 'platform'): Promise<MCPServerInstance[]> => {
  const response = await api.get('/api/mcp-servers/', { params: { scope } });
  return response.data;
};

const createMCPServer = async (data: MCPServerFormData): Promise<MCPServerInstance> => {
  const response = await api.post('/api/mcp-servers/', data);
  return response.data;
};

const updateMCPServer = async ({ id, data }: { id: number; data: Partial<MCPServerFormData> }): Promise<MCPServerInstance> => {
  const response = await api.put(`/api/mcp-servers/${id}`, data);
  return response.data;
};

const deleteMCPServer = async (id: number): Promise<void> => {
  await api.delete(`/api/mcp-servers/${id}`);
};

const syncMCPServer = async (id: number): Promise<any> => {
  const response = await api.post(`/api/mcp-servers/${id}/sync`);
  return response.data;
};

const forceDiscoveryAllServers = async (): Promise<any> => {
  const response = await api.post('/api/mcp-servers/force-discovery');
  return response.data;
};

const fetchMCPServerTools = async (id: number): Promise<any[]> => {
  const response = await api.get(`/api/mcp-servers/${id}/tools`);
  return response.data;
};

const fetchMCPServerDiagnostics = async (id: number): Promise<any> => {
  const response = await api.get(`/api/mcp-servers/${id}/diagnostics`);
  return response.data;
};

// OAuth API functions
const fetchOAuthStatus = async (instanceId: number): Promise<OAuthStatus> => {
  const response = await api.get(`/api/mcp/oauth/${instanceId}/status`);
  return response.data;
};

const initiateOAuth = async (instanceId: number, providerName: string): Promise<void> => {
  // This will redirect to the OAuth provider
  const baseUrl = window.location.origin;
  const finalRedirect = `${baseUrl}/settings?oauth_success=true&mcp_instance_id=${instanceId}`;
  window.location.href = `/api/mcp/oauth/${providerName}/authorize?mcp_instance_id=${instanceId}&final_redirect=${encodeURIComponent(finalRedirect)}`;
};

const refreshOAuthTokens = async (instanceId: number): Promise<void> => {
  await api.post(`/api/mcp/oauth/${instanceId}/refresh`);
};

const revokeOAuth = async (instanceId: number): Promise<void> => {
  await api.delete(`/api/mcp/oauth/${instanceId}`);
};

// Resources and Prompts API functions
const fetchMCPServerResources = async (id: number): Promise<MCPResource[]> => {
  const response = await api.get(`/api/mcp-servers/${id}/resources`);
  return response.data;
};

const fetchMCPServerPrompts = async (id: number): Promise<MCPPrompt[]> => {
  const response = await api.get(`/api/mcp-servers/${id}/prompts`);
  return response.data;
};

const syncServerResources = async (id: number): Promise<any> => {
  const response = await api.post(`/api/mcp-servers/${id}/resources/sync`, null, { params: { force_refresh: true } });
  return response.data;
};

const syncServerPrompts = async (id: number): Promise<any> => {
  const response = await api.post(`/api/mcp-servers/${id}/prompts/sync`, null, { params: { force_refresh: true } });
  return response.data;
};

const fullSyncServer = async (id: number): Promise<any> => {
  const response = await api.post(`/api/mcp-servers/${id}/full-sync`, null, { params: { force_refresh: true } });
  return response.data;
};

// ============================================================================
// Main Component
// ============================================================================

export default function MCPServerTab() {
  const { id: ecosystemId, slug } = useEcosystem();
  const { user } = useSession();
  const queryClient = useQueryClient();

  const canUsePlatformScope = Boolean((user as any)?.is_superuser);
  const [serverScope, setServerScope] = useState<'ecosystem' | 'platform'>('ecosystem');
  
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingServer, setEditingServer] = useState<MCPServerInstance | null>(null);
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);
  const [serverToDelete, setServerToDelete] = useState<MCPServerInstance | null>(null);
  const [toolsDialogOpen, setToolsDialogOpen] = useState(false);
  const [viewingServer, setViewingServer] = useState<MCPServerInstance | null>(null);
  const [toolsDialogTab, setToolsDialogTab] = useState<'tools' | 'resources' | 'prompts' | 'calls' | 'logs'>('tools');
  const [callsFilter, setCallsFilter] = useState<'failed' | 'all'>('failed');
  const [viewMode, setViewMode] = useState<'cards' | 'table' | 'visualization'>('cards');
  const [allServerTools, setAllServerTools] = useState<Record<number, any[]>>({});
  const [loadingTools, setLoadingTools] = useState(false);
  const [toolsError, setToolsError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  
  // Form state
  const [formData, setFormData] = useState<MCPServerFormData>({
    definition_id: 0,
    instance_name: '',
    connection_config: {},
    enabled: true
  });

  // Queries
  const { data: definitions, isLoading: definitionsLoading } = useQuery({
    queryKey: ['mcp-definitions'],
    queryFn: fetchMCPDefinitions
  });

  const { data: servers, isLoading: serversLoading, refetch: refetchServers } = useQuery({
    queryKey: ['mcp-servers', ecosystemId, serverScope],
    queryFn: () => fetchMCPServers(serverScope)
  });

  const { data: serverTools, isLoading: toolsLoading } = useQuery({
    queryKey: ['mcp-server-tools', viewingServer?.id],
    queryFn: () => fetchMCPServerTools(viewingServer!.id),
    enabled: !!viewingServer
  });

  const { data: serverDiagnostics } = useQuery({
    queryKey: ['mcp-server-diagnostics', viewingServer?.id],
    queryFn: () => fetchMCPServerDiagnostics(viewingServer!.id),
    enabled: !!viewingServer
  });

  const { data: serverResources, isLoading: resourcesLoading } = useQuery({
    queryKey: ['mcp-server-resources', viewingServer?.id],
    queryFn: () => fetchMCPServerResources(viewingServer!.id),
    enabled: !!viewingServer
  });

  const { data: serverPrompts, isLoading: promptsLoading } = useQuery({
    queryKey: ['mcp-server-prompts', viewingServer?.id],
    queryFn: () => fetchMCPServerPrompts(viewingServer!.id),
    enabled: !!viewingServer
  });

  // Fetch tools for all servers when in visualization or table mode
  useEffect(() => {
    if ((viewMode === 'visualization' || viewMode === 'table') && servers && servers.length > 0) {
      // Performance check: warn if too many tools
      const totalTools = servers.reduce((sum, s) => sum + s.discovered_tool_count, 0);
      if (totalTools > 100) {
        setToolsError(`Warning: ${totalTools} tools detected. Visualization may be slow. Consider filtering servers or switching to table view.`);
      }

      // Fetch tools for all servers
      const fetchAllTools = async () => {
        setLoadingTools(true);
        setToolsError(null);
        const toolsMap: Record<number, any[]> = {};
        let failedServers: string[] = [];

        await Promise.all(
          servers.map(async (server) => {
            if (server.discovered_tool_count > 0) {
              try {
                const tools = await fetchMCPServerTools(server.id);
                toolsMap[server.id] = tools;
              } catch (error) {
                console.error(`Failed to fetch tools for server ${server.id}:`, error);
                toolsMap[server.id] = [];
                failedServers.push(server.instance_name);
              }
            } else {
              toolsMap[server.id] = [];
            }
          })
        );

        setAllServerTools(toolsMap);
        setLoadingTools(false);

        // Show error notification if any servers failed
        if (failedServers.length > 0) {
          setToolsError(`Failed to fetch tools from: ${failedServers.join(', ')}`);
        }
      };
      fetchAllTools();
    }
  }, [viewMode, servers]);

  // Mutations
  const createMutation = useMutation({
    mutationFn: createMCPServer,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['mcp-servers'] });
      setDialogOpen(false);
      resetForm();
    }
  });

  const updateMutation = useMutation({
    mutationFn: updateMCPServer,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['mcp-servers'] });
      setDialogOpen(false);
      setEditingServer(null);
      resetForm();
    }
  });

  const deleteMutation = useMutation({
    mutationFn: deleteMCPServer,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['mcp-servers'] });
      setDeleteConfirmOpen(false);
      setServerToDelete(null);
    }
  });

  const syncMutation = useMutation({
    mutationFn: syncMCPServer,
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ['mcp-servers'] });
      
      // Show success message with tool counts
      // Use nullish coalescing to handle 0 correctly (0 is valid, undefined/null is not)
      const toolCount = data?.tools_discovered ?? data?.tool_count ?? 'unknown';
      setSuccessMessage(`Tool sync completed! Discovered ${toolCount} tools.`);
      
      // If in visualization or table mode, refresh tool data
      if ((viewMode === 'visualization' || viewMode === 'table') && servers && servers.length > 0) {
        const fetchAllTools = async () => {
          setLoadingTools(true);
          const toolsMap: Record<number, any[]> = {};
          await Promise.all(
            servers.map(async (server) => {
              if (server.discovered_tool_count > 0) {
                try {
                  const tools = await fetchMCPServerTools(server.id);
                  toolsMap[server.id] = tools;
                } catch (error) {
                  console.error(`Failed to fetch tools for server ${server.id}:`, error);
                  toolsMap[server.id] = [];
                }
              } else {
                toolsMap[server.id] = [];
              }
            })
          );
          setAllServerTools(toolsMap);
          setLoadingTools(false);
        };
        fetchAllTools();
      }
    },
    onError: (error: any) => {
      setToolsError(`Sync failed: ${error.message || 'Unknown error'}`);
    }
  });

  const forceDiscoveryMutation = useMutation({
    mutationFn: forceDiscoveryAllServers,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['mcp-servers'] });
      setSuccessMessage('Force discovery triggered for all enabled servers. This may take a few minutes.');
      
      // Refresh servers after a short delay to show updated timestamps
      setTimeout(() => {
        refetchServers();
      }, 2000);
    },
    onError: (error: any) => {
      setToolsError(`Force discovery failed: ${error.message || 'Unknown error'}`);
    }
  });

  // Handlers
  const resetForm = () => {
    setFormData({
      definition_id: 0,
      instance_name: '',
      connection_config: {},
      enabled: true
    });
  };

  const handleOpenDialog = (server?: MCPServerInstance) => {
    if (server) {
      setEditingServer(server);
      setFormData({
        definition_id: server.definition_id,
        instance_name: server.instance_name,
        connection_config: server.connection_config || {},
        region: server.region,
        cpu_limit: server.cpu_limit,
        memory_limit_mb: server.memory_limit_mb,
        enabled: server.enabled
      });
    } else {
      setEditingServer(null);
      resetForm();
    }
    setDialogOpen(true);
  };

  const handleCloseDialog = () => {
    setDialogOpen(false);
    setEditingServer(null);
    resetForm();
  };

  const handleSubmit = () => {
    if (editingServer) {
      updateMutation.mutate({ id: editingServer.id, data: formData });
    } else {
      createMutation.mutate(formData);
    }
  };

  const handleDelete = (server: MCPServerInstance) => {
    setServerToDelete(server);
    setDeleteConfirmOpen(true);
  };

  const confirmDelete = () => {
    if (serverToDelete) {
      deleteMutation.mutate(serverToDelete.id);
    }
  };

  const handleSync = (server: MCPServerInstance) => {
    syncMutation.mutate(server.id);
  };

  const handleViewTools = (server: MCPServerInstance) => {
    setViewingServer(server);
    setToolsDialogOpen(true);
    setToolsDialogTab('tools');
    setCallsFilter('failed');
  };

  const handleCloseToolsDialog = () => {
    setToolsDialogOpen(false);
    setViewingServer(null);
    setToolsDialogTab('tools');
  };

  const getStatusIcon = (status: string) => {
    switch (status.toLowerCase()) {
      case 'running':
      case 'active':
        return <CheckCircleIcon color="success" />;
      case 'stopped':
      case 'inactive':
        return <ErrorIcon color="error" />;
      case 'pending':
        return <WarningIcon color="warning" />;
      default:
        return <WarningIcon color="disabled" />;
    }
  };

  const getStatusColor = (status: string): "success" | "error" | "warning" | "default" => {
    switch (status.toLowerCase()) {
      case 'running':
      case 'active':
        return 'success';
      case 'stopped':
      case 'inactive':
        return 'error';
      case 'pending':
        return 'warning';
      default:
        return 'default';
    }
  };

  if (definitionsLoading || serversLoading) {
    return (
      <Box display="flex" justifyContent="center" alignItems="center" minHeight="400px">
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Box>
      {/* Success/Error Snackbars */}
      <Snackbar
        open={!!successMessage}
        autoHideDuration={4000}
        onClose={() => setSuccessMessage(null)}
        anchorOrigin={{ vertical: 'top', horizontal: 'center' }}
      >
        <MuiAlert severity="success" onClose={() => setSuccessMessage(null)}>
          {successMessage}
        </MuiAlert>
      </Snackbar>

      <Snackbar
        open={!!toolsError}
        autoHideDuration={6000}
        onClose={() => setToolsError(null)}
        anchorOrigin={{ vertical: 'top', horizontal: 'center' }}
      >
        <MuiAlert 
          severity={toolsError?.startsWith('Warning:') ? 'warning' : 'error'} 
          onClose={() => setToolsError(null)}
        >
          {toolsError}
        </MuiAlert>
      </Snackbar>

      <IntegrationSurfaceHeader
        title="MCP Servers"
        description="Advanced tool and resource integrations surfaced through Model Context Protocol instances, discovery, and sync."
        readiness={getIntegrationReadiness({
          catalogCount: definitions?.length ?? 0,
          configuredCount: servers?.length ?? 0,
          connectedCount: (servers || []).filter((server) =>
            server.enabled && ['authenticated', 'connected', 'not_required'].includes(server.oauth_status || 'not_required')
          ).length,
          degradedCount: (servers || []).filter((server) => (server.status || '').toLowerCase() === 'error').length,
        })}
        lifecycle={{
          catalogCount: definitions?.length ?? 0,
          configuredCount: servers?.length ?? 0,
          connectedCount: (servers || []).filter((server) =>
            server.enabled && ['authenticated', 'connected', 'not_required'].includes(server.oauth_status || 'not_required')
          ).length,
        }}
        connectionModel="Create or install an MCP server instance, authorize it when required, then sync tools, resources, and prompts."
        verificationModel="An MCP server is only verified when the instance is healthy and the expected tools are actually discovered."
        agentHandoff="MCP integrations are consumed through tools, jobs, and runtime policy rather than simple mailbox-style bindings."
        note="This is the broadest integration plane in LaborForge, but it is still an advanced operator surface rather than a simplified account-connection flow."
        hubPath={`/ecosystem/${slug}/settings/integrations`}
        agentsPath={`/ecosystem/${slug}/agents`}
      />

      {/* Header */}
      <Box display="flex" justifyContent="space-between" alignItems="center" mb={3}>
        <Box>
          <Typography variant="h5" gutterBottom>
            MCP Servers
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Manage Model Context Protocol servers for external tool integration
          </Typography>
        </Box>
        <Box display="flex" gap={1}>
          {canUsePlatformScope && (
            <FormControl size="small" sx={{ minWidth: 160 }}>
              <InputLabel>Scope</InputLabel>
              <Select
                label="Scope"
                value={serverScope}
                onChange={(e) => setServerScope(e.target.value as any)}
              >
                <MenuItem value="ecosystem">Ecosystem</MenuItem>
                <MenuItem value="platform">Platform</MenuItem>
              </Select>
            </FormControl>
          )}
          <Button
            variant="outlined"
            startIcon={<RefreshIcon />}
            onClick={() => refetchServers()}
          >
            Refresh
          </Button>
          <Button
            variant="outlined"
            startIcon={<RefreshIcon />}
            onClick={() => forceDiscoveryMutation.mutate()}
            disabled={forceDiscoveryMutation.isPending}
            color="primary"
          >
            {forceDiscoveryMutation.isPending ? 'Discovering...' : 'Force Discovery'}
          </Button>
          <Button
            variant="contained"
            startIcon={<AddIcon />}
            onClick={() => handleOpenDialog()}
          >
            Add Server
          </Button>
        </Box>
      </Box>

      {/* Info Alert */}
      <Alert severity="info" sx={{ mb: 3 }}>
        MCP servers provide external tools that agents can use. Connect to official MCP servers
        or deploy your own to extend agent capabilities without code changes.
      </Alert>

      {/* View Mode Toggle Buttons */}
      <Box display="flex" gap={1} mb={3}>
        <Button
          variant={viewMode === 'cards' ? 'contained' : 'outlined'}
          startIcon={<ViewModuleIcon />}
          onClick={() => setViewMode('cards')}
        >
          Cards
        </Button>
        <Button
          variant={viewMode === 'table' ? 'contained' : 'outlined'}
          startIcon={<TableChartIcon />}
          onClick={() => setViewMode('table')}
        >
          Table View
        </Button>
        <Button
          variant={viewMode === 'visualization' ? 'contained' : 'outlined'}
          startIcon={<ViewModuleIcon />}
          onClick={() => setViewMode('visualization')}
        >
          Visualization
        </Button>
      </Box>

      {/* Server Cards, Table, or Visualization */}
      {!servers || servers.length === 0 ? (
        <Paper sx={{ p: 4, textAlign: 'center' }}>
          <CloudIcon sx={{ fontSize: 64, color: 'text.secondary', mb: 2 }} />
          <Typography component="h3" variant="h6" color="text.secondary" gutterBottom>
            No MCP Servers Configured
          </Typography>
          <Typography variant="body2" color="text.secondary" mb={2}>
            Add your first MCP server to start extending your agents with external tools
          </Typography>
          <Button
            variant="contained"
            startIcon={<AddIcon />}
            onClick={() => handleOpenDialog()}
          >
            Add MCP Server
          </Button>
        </Paper>
      ) : viewMode === 'visualization' ? (
        <Paper sx={{ p: 3 }}>
          {loadingTools ? (
            <Box display="flex" flexDirection="column" justifyContent="center" alignItems="center" minHeight="400px" gap={2}>
              <CircularProgress size={60} />
              <Typography variant="body1" color="text.secondary">
                Loading tool data for visualization...
              </Typography>
            </Box>
          ) : (
            <MCPVisualization
              servers={servers}
              serverTools={allServerTools}
              onServerClick={(server) => handleViewTools(server)}
              onToolClick={(server, tool) => {
                setViewingServer(server);
                setToolsDialogOpen(true);
              }}
              height={600}
            />
          )}
        </Paper>
      ) : viewMode === 'table' ? (
        <Box>
          {loadingTools ? (
            <Box display="flex" flexDirection="column" justifyContent="center" alignItems="center" minHeight="400px" gap={2}>
              <CircularProgress size={60} />
              <Typography variant="body1" color="text.secondary">
                Loading tool data for table view...
              </Typography>
            </Box>
          ) : (
            <MCPTableView
              servers={servers}
              serverTools={allServerTools}
              onServerClick={(server) => handleViewTools(server)}
              onToolClick={(server, tool) => {
                setViewingServer(server);
                setToolsDialogOpen(true);
              }}
            />
          )}
        </Box>
      ) : (
        <Grid container spacing={2}>
          {servers.map((server) => {
            // Build info fields
            const infoFields = [
              {
                label: 'Definition',
                value: server.definition_name || `Definition ${server.definition_id}`
              }
            ];

            if (server.connection_config?.url) {
              infoFields.push({
                label: 'URL',
                value: server.connection_config.url,
                monospace: true
              });
            }

            if (serverScope === 'platform') {
              infoFields.push({
                label: 'Ecosystem',
                value: server.ecosystem_id === null || server.ecosystem_id === undefined ? 'platform' : String(server.ecosystem_id),
                monospace: true
              });
            }

            infoFields.push({
              label: 'Tools Discovered',
              value: `${server.discovered_tool_count || 0}`
            });

            if (server.last_tool_sync) {
              infoFields.push({
                label: 'Last Synced',
                value: new Date(server.last_tool_sync).toLocaleString()
              });
            }

            // Check if server requires OAuth
            const requiresOAuth = server.definition?.auth_type === 'oauth';
            const oauthStatus = server.oauth_status || 'not_required';
            const needsOAuthConnection = requiresOAuth && (oauthStatus === 'needs_auth' || oauthStatus === 'expired');
            const isOAuthConnected = requiresOAuth && oauthStatus === 'authenticated';

            // Build actions
            const actions = [
              {
                label: (syncMutation.isPending && syncMutation.variables === server.id) ? 'Syncing...' : 'Sync',
                icon: <RefreshIcon />,
                onClick: () => handleSync(server),
                variant: 'outlined' as const,
                loading: syncMutation.isPending && syncMutation.variables === server.id,
                disabled: (syncMutation.isPending && syncMutation.variables === server.id) || !server.enabled || needsOAuthConnection
              },
              ...(server.discovered_tool_count > 0 ? [{
                label: `Tools (${server.discovered_tool_count})`,
                icon: <VisibilityIcon />,
                onClick: () => handleViewTools(server),
                variant: 'outlined' as const,
                color: 'primary' as const
              }] : []),
              // OAuth connect/disconnect actions
              ...(needsOAuthConnection && server.definition?.oauth_provider_id ? [{
                label: oauthStatus === 'expired' ? 'Reconnect' : 'Connect OAuth',
                icon: <VpnKeyIcon />,
                onClick: () => {
                  // Find the provider name from definitions
                  const def = definitions?.find(d => d.id === server.definition_id);
                  if (def) {
                    // Use definition name as provider hint, actual provider name comes from backend
                    initiateOAuth(server.id, def.name.toLowerCase());
                  }
                },
                variant: 'contained' as const,
                color: 'primary' as const
              }] : []),
              ...(isOAuthConnected ? [{
                label: 'Disconnect OAuth',
                icon: <LinkOffIcon />,
                onClick: () => {
                  if (confirm('Are you sure you want to disconnect OAuth? The server will stop working until reconnected.')) {
                    revokeOAuth(server.id).then(() => {
                      queryClient.invalidateQueries({ queryKey: ['mcp-servers'] });
                    });
                  }
                },
                variant: 'outlined' as const,
                color: 'warning' as const
              }] : []),
              {
                label: 'Edit',
                icon: <EditIcon />,
                onClick: () => handleOpenDialog(server),
                variant: 'outlined' as const
              },
              {
                label: 'Delete',
                icon: <DeleteIcon />,
                onClick: () => handleDelete(server),
                variant: 'outlined' as const,
                color: 'error' as const
              }
            ];

            return (
              <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={server.id}>
                <ProviderCard
                  name={server.instance_name}
                  icon={getStatusIcon(server.status)}
                  leftBadges={[
                    {
                      label: server.status,
                      color: getStatusColor(server.status),
                      variant: 'filled' as const
                    },
                    {
                      label: server.enabled ? 'Enabled' : 'Disabled',
                      color: server.enabled ? ('success' as const) : ('default' as const),
                      variant: 'outlined' as const
                    },
                    // OAuth status badge for servers that require OAuth
                    ...(requiresOAuth ? [{
                      label: oauthStatus === 'authenticated' ? 'OAuth Connected' :
                             oauthStatus === 'expired' ? 'OAuth Expired' :
                             oauthStatus === 'needs_auth' ? 'OAuth Required' :
                             oauthStatus === 'error' ? 'OAuth Error' : 'OAuth',
                      color: oauthStatus === 'authenticated' ? ('success' as const) :
                             oauthStatus === 'expired' ? ('warning' as const) :
                             oauthStatus === 'needs_auth' ? ('info' as const) :
                             oauthStatus === 'error' ? ('error' as const) : ('default' as const),
                      variant: 'outlined' as const
                    }] : [])
                  ]}
                  rightBadges={[
                    ...(server.region ? [{
                      label: server.region,
                      variant: 'outlined' as const
                    }] : [])
                  ]}
                  infoFields={infoFields}
                  actions={actions}
                  children={
                    <>
                      <Box sx={{ mt: 2, display: 'flex', justifyContent: 'flex-end' }}>
                        <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 0.75 }}>
                          <SubscriptionMenu
                            targetScopeType="mcp_server_instance"
                            targetScopeId={server.id}
                            label="Subscribe"
                          />
                          <Typography variant="caption" sx={{ maxWidth: 240, textAlign: 'right', color: 'text.secondary' }}>
                            Subscribe to health and discovery updates for this MCP server.
                          </Typography>
                        </Box>
                      </Box>
                      {needsOAuthConnection && (
                        <Alert severity="warning" sx={{ mt: 2 }}>
                          <Typography variant="caption">
                            This server requires OAuth authentication. Click "Connect OAuth" to enable.
                          </Typography>
                        </Alert>
                      )}
                      {server.oauth_error && (
                        <Alert severity="error" sx={{ mt: 2 }}>
                          <Typography variant="caption">
                            OAuth Error: {server.oauth_error.substring(0, 100)}
                            {server.oauth_error.length > 100 && '...'}
                          </Typography>
                        </Alert>
                      )}
                      {server.last_error && !server.oauth_error && (
                        <Alert severity="error" sx={{ mt: 2 }}>
                          <Typography variant="caption">
                            {server.last_error.substring(0, 100)}
                            {server.last_error.length > 100 && '...'}
                          </Typography>
                        </Alert>
                      )}
                    </>
                  }
                />
              </Grid>
            );
          })}
        </Grid>
      )}

      {/* Add/Edit Dialog */}
      <GameDialog compat open={dialogOpen} onClose={handleCloseDialog} maxWidth="md" fullWidth>
        <DialogTitle>
          {editingServer ? 'Edit MCP Server' : 'Add MCP Server'}
        </DialogTitle>
        <DialogContent>
          <Box sx={{ pt: 2, display: 'flex', flexDirection: 'column', gap: 2 }}>
            {/* Definition Selection */}
            <FormControl fullWidth>
              <InputLabel>Server Type</InputLabel>
              <Select
                value={formData.definition_id}
                onChange={(e) => setFormData({ ...formData, definition_id: Number(e.target.value) })}
                label="Server Type"
                disabled={!!editingServer}
              >
                {definitions?.map((def) => (
                  <MenuItem key={def.id} value={def.id}>
                    {def.display_name}
                    {def.is_official && (
                      <GameChip label="Official" size="small" color="primary" sx={{ ml: 1 }} />
                    )}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            {/* Instance Name */}
            <TextField
              fullWidth
              label="Instance Name"
              value={formData.instance_name}
              onChange={(e) => setFormData({ ...formData, instance_name: e.target.value })}
              helperText="Unique identifier for this server instance"
              required
            />

            {/* Connection URL */}
            <TextField
              fullWidth
              label="Connection URL"
              value={formData.connection_config?.url || ''}
              onChange={(e) => setFormData({
                ...formData,
                connection_config: { ...formData.connection_config, url: e.target.value }
              })}
              helperText="HTTP/HTTPS endpoint for the MCP server"
              placeholder="http://localhost:8080"
            />

            {/* Transport Type */}
            <FormControl fullWidth>
              <InputLabel>Transport</InputLabel>
              <Select
                value={formData.connection_config?.transport || 'http'}
                onChange={(e) => setFormData({
                  ...formData,
                  connection_config: { ...formData.connection_config, transport: e.target.value }
                })}
                label="Transport"
              >
                <MenuItem value="http">HTTP</MenuItem>
                <MenuItem value="sse">SSE (Server-Sent Events)</MenuItem>
                <MenuItem value="stdio">STDIO (Local Process)</MenuItem>
              </Select>
            </FormControl>

            {/* Region */}
            <TextField
              fullWidth
              label="Region (Optional)"
              value={formData.region || ''}
              onChange={(e) => setFormData({ ...formData, region: e.target.value })}
              placeholder="us-east-1, eu-west-1, etc."
            />

            {/* Resource Limits */}
            <Grid container spacing={2}>
              <Grid item xs={6}>
                <TextField
                  fullWidth
                  type="number"
                  label="CPU Limit (Optional)"
                  value={formData.cpu_limit || ''}
                  onChange={(e) => setFormData({ ...formData, cpu_limit: parseFloat(e.target.value) || undefined })}
                  inputProps={{ min: 0, step: 0.1 }}
                  helperText="CPU cores"
                />
              </Grid>
              <Grid item xs={6}>
                <TextField
                  fullWidth
                  type="number"
                  label="Memory Limit (Optional)"
                  value={formData.memory_limit_mb || ''}
                  onChange={(e) => setFormData({ ...formData, memory_limit_mb: parseInt(e.target.value) || undefined })}
                  inputProps={{ min: 0 }}
                  helperText="MB"
                />
              </Grid>
            </Grid>

            {/* Enabled Toggle */}
            <FormControlLabel
              control={
                <Switch
                  checked={formData.enabled}
                  onChange={(e) => setFormData({ ...formData, enabled: e.target.checked })}
                />
              }
              label="Enabled"
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseDialog}>Cancel</Button>
          <Button
            onClick={handleSubmit}
            variant="contained"
            disabled={!formData.instance_name || !formData.definition_id || createMutation.isPending || updateMutation.isPending}
          >
            {editingServer ? 'Update' : 'Create'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Delete Confirmation Dialog */}
      <GameDialog compat open={deleteConfirmOpen} onClose={() => setDeleteConfirmOpen(false)}>
        <DialogTitle>Confirm Delete</DialogTitle>
        <DialogContent>
          <Typography>
            Are you sure you want to delete <strong>{serverToDelete?.instance_name}</strong>?
            This will also remove all agent associations with this server.
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDeleteConfirmOpen(false)}>Cancel</Button>
          <Button
            onClick={confirmDelete}
            color="error"
            variant="contained"
            disabled={deleteMutation.isPending}
          >
            Delete
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Tools Dialog */}
      <GameDialog compat 
        open={toolsDialogOpen} 
        onClose={handleCloseToolsDialog}
        maxWidth="lg"
        fullWidth
      >
        <DialogTitle>
          <Box display="flex" alignItems="center" gap={1}>
            <CodeIcon />
            <Typography component="h3" variant="h6">
              Discovered Tools: {viewingServer?.instance_name}
            </Typography>
          </Box>
        </DialogTitle>
        <DialogContent>
          {serverDiagnostics?.instance ? (
            <Box sx={{ pt: 2, pb: 1 }}>
              <Alert
                severity={String(serverDiagnostics.instance?.status || '').toLowerCase() === 'error' ? 'error' : 'info'}
                sx={{ mb: 2 }}
              >
                <Box>
                  <Typography variant="body2">
                    <strong>Status:</strong> {serverDiagnostics.instance.status}
                    {serverDiagnostics.instance.last_tool_sync ? (
                      <>
                        {' '}— <strong>Last synced:</strong> {new Date(serverDiagnostics.instance.last_tool_sync).toLocaleString()}
                      </>
                    ) : null}
                  </Typography>
                  {serverDiagnostics.instance?.last_error ? (
                    <Typography variant="body2" sx={{ mt: 1, fontFamily: 'monospace' }}>
                      <strong>Last error:</strong> {serverDiagnostics.instance.last_error}
                    </Typography>
                  ) : null}
                </Box>
              </Alert>
            </Box>
          ) : null}

          <Tabs
            value={toolsDialogTab}
            onChange={(_, v) => setToolsDialogTab(v)}
            sx={{ mb: 2 }}
            variant="scrollable"
            scrollButtons="auto"
          >
            <Tab value="tools" label={`Tools (${serverTools?.length ?? 0})`} />
            <Tab value="resources" label={`Resources (${serverResources?.length ?? 0})`} />
            <Tab value="prompts" label={`Prompts (${serverPrompts?.length ?? 0})`} />
            <Tab
              value="calls"
              label={`Recent calls (${serverDiagnostics?.recent_tool_calls?.count ?? 0})`}
            />
            <Tab
              value="logs"
              label={`Recent logs (${serverDiagnostics?.recent_logs?.count ?? 0})`}
            />
          </Tabs>

          {toolsDialogTab === 'tools' ? (
            toolsLoading ? (
            <Box display="flex" justifyContent="center" alignItems="center" py={4}>
              <CircularProgress />
            </Box>
            ) : serverTools && serverTools.length > 0 ? (
            <Box sx={{ pt: 2 }}>
              <Alert severity="info" sx={{ mb: 2 }}>
                These tools are available from the MCP server and can be used by agents with appropriate permissions.
              </Alert>
              <Grid container spacing={2}>
                {serverTools.map((tool: any, index: number) => (
                  <Grid item xs={12} md={6} key={index}>
                    <Card sx={{ height: '100%' }}>
                      <CardContent>
                    <Box display="flex" justifyContent="space-between" alignItems="start" mb={1}>
                      <Box display="flex" alignItems="center" gap={1}>
                        <CodeIcon color="primary" />
                        <Typography component="h3" variant="h6" fontFamily="monospace">
                          {tool.tool_name}
                        </Typography>
                      </Box>
                      <GameChip
                        label={tool.enabled ? 'Enabled' : 'Disabled'}
                        size="small"
                        color={tool.enabled ? 'success' : 'default'}
                      />
                    </Box>
                    
                    {tool.description && (
                      <Typography variant="body2" color="text.secondary" sx={{ mb: 2, whiteSpace: 'pre-wrap' }}>
                        {tool.description}
                      </Typography>
                    )}

                    {tool.input_schema && (
                      <Box sx={{ mt: 2 }}>
                        <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                          Input Schema:
                        </Typography>
                        <Paper 
                          sx={{ 
                            p: 1.5, 
                            bgcolor: 'grey.900', 
                            overflowX: 'auto',
                            maxHeight: '200px',
                            overflowY: 'auto'
                          }}
                        >
                          <pre style={{ margin: 0, fontSize: '0.75rem', color: '#a0a0a0' }}>
                            {JSON.stringify(tool.input_schema, null, 2)}
                          </pre>
                        </Paper>
                      </Box>
                    )}

                    {tool.first_discovered && (
                      <Box sx={{ mt: 2, display: 'flex', gap: 2 }}>
                        <Typography variant="caption" color="text.secondary">
                          First discovered: {new Date(tool.first_discovered).toLocaleString()}
                        </Typography>
                        {tool.last_discovered && tool.last_discovered !== tool.first_discovered && (
                          <Typography variant="caption" color="text.secondary">
                            Last seen: {new Date(tool.last_discovered).toLocaleString()}
                          </Typography>
                        )}
                      </Box>
                    )}
                      </CardContent>
                    </Card>
                  </Grid>
                ))}
              </Grid>
            </Box>
            ) : (
            <Box textAlign="center" py={4}>
              <Typography variant="body1" color="text.secondary">
                No tools discovered yet. Click "Sync Tools" to discover available tools.
              </Typography>
            </Box>
            )
          ) : toolsDialogTab === 'resources' ? (
            resourcesLoading ? (
              <Box display="flex" justifyContent="center" alignItems="center" py={4}>
                <CircularProgress />
              </Box>
            ) : serverResources && serverResources.length > 0 ? (
              <Box sx={{ pt: 2 }}>
                <Alert severity="info" sx={{ mb: 2 }}>
                  Resources are data endpoints exposed by the MCP server for reading content like configuration files, documentation, or database schemas.
                </Alert>
                <Grid container spacing={2}>
                  {serverResources.map((resource: MCPResource) => (
                    <Grid item xs={12} md={6} key={resource.id}>
                      <Card sx={{ height: '100%' }}>
                        <CardContent>
                          <Box display="flex" justifyContent="space-between" alignItems="start" mb={1}>
                            <Box display="flex" alignItems="center" gap={1}>
                              <LinkIcon color="primary" />
                              <Typography component="h3" variant="h6" fontFamily="monospace" sx={{ wordBreak: 'break-all' }}>
                                {resource.name}
                              </Typography>
                            </Box>
                            <GameChip
                              label={resource.enabled ? 'Enabled' : 'Disabled'}
                              size="small"
                              color={resource.enabled ? 'success' : 'default'}
                            />
                          </Box>

                          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1, wordBreak: 'break-all' }}>
                            URI: {resource.uri}
                          </Typography>

                          {resource.description && (
                            <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                              {resource.description}
                            </Typography>
                          )}

                          <Box display="flex" gap={1} flexWrap="wrap">
                            {resource.mime_type && (
                              <GameChip label={resource.mime_type} size="small" variant="outlined" />
                            )}
                            {resource.is_template && (
                              <GameChip label="Template" size="small" color="info" variant="outlined" />
                            )}
                            {resource.size_bytes && (
                              <GameChip label={`${(resource.size_bytes / 1024).toFixed(1)} KB`} size="small" variant="outlined" />
                            )}
                          </Box>
                        </CardContent>
                      </Card>
                    </Grid>
                  ))}
                </Grid>
              </Box>
            ) : (
              <Box sx={{ py: 6, textAlign: 'center' }}>
                <Typography variant="body1" color="text.secondary">
                  No resources discovered yet. This MCP server may not expose any resources.
                </Typography>
              </Box>
            )
          ) : toolsDialogTab === 'prompts' ? (
            promptsLoading ? (
              <Box display="flex" justifyContent="center" alignItems="center" py={4}>
                <CircularProgress />
              </Box>
            ) : serverPrompts && serverPrompts.length > 0 ? (
              <Box sx={{ pt: 2 }}>
                <Alert severity="info" sx={{ mb: 2 }}>
                  Prompts are pre-defined message templates that can be used to generate structured requests to agents with optional arguments.
                </Alert>
                <Grid container spacing={2}>
                  {serverPrompts.map((prompt: MCPPrompt) => (
                    <Grid item xs={12} md={6} key={prompt.id}>
                      <Card sx={{ height: '100%' }}>
                        <CardContent>
                          <Box display="flex" justifyContent="space-between" alignItems="start" mb={1}>
                            <Box display="flex" alignItems="center" gap={1}>
                              <CodeIcon color="secondary" />
                              <Typography component="h3" variant="h6" fontFamily="monospace">
                                {prompt.name}
                              </Typography>
                            </Box>
                            <GameChip
                              label={prompt.enabled ? 'Enabled' : 'Disabled'}
                              size="small"
                              color={prompt.enabled ? 'success' : 'default'}
                            />
                          </Box>

                          {prompt.description && (
                            <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                              {prompt.description}
                            </Typography>
                          )}

                          {prompt.arguments && prompt.arguments.length > 0 && (
                            <Box sx={{ mt: 2 }}>
                              <Typography variant="subtitle2" gutterBottom>
                                Arguments:
                              </Typography>
                              <Box display="flex" flexDirection="column" gap={0.5}>
                                {prompt.arguments.map((arg, idx) => (
                                  <Box key={idx} display="flex" alignItems="center" gap={1}>
                                    <GameChip
                                      label={arg.name}
                                      size="small"
                                      color={arg.required ? 'primary' : 'default'}
                                      variant="outlined"
                                    />
                                    {arg.description && (
                                      <Typography variant="caption" color="text.secondary">
                                        {arg.description}
                                      </Typography>
                                    )}
                                  </Box>
                                ))}
                              </Box>
                            </Box>
                          )}
                        </CardContent>
                      </Card>
                    </Grid>
                  ))}
                </Grid>
              </Box>
            ) : (
              <Box sx={{ py: 6, textAlign: 'center' }}>
                <Typography variant="body1" color="text.secondary">
                  No prompts discovered yet. This MCP server may not expose any prompts.
                </Typography>
              </Box>
            )
          ) : toolsDialogTab === 'calls' ? (
            <Box sx={{ pt: 1 }}>
              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', alignItems: 'center', mb: 2 }}>
                <GameChip
                  size="small"
                  label={`Failed (${serverDiagnostics?.recent_tool_calls?.failed_count ?? 0})`}
                  color="error"
                  variant={callsFilter === 'failed' ? 'filled' : 'outlined'}
                  onClick={() => setCallsFilter('failed')}
                />
                <GameChip
                  size="small"
                  label={`All (${serverDiagnostics?.recent_tool_calls?.count ?? 0})`}
                  color="default"
                  variant={callsFilter === 'all' ? 'filled' : 'outlined'}
                  onClick={() => setCallsFilter('all')}
                />
              </Box>

              <Paper sx={{ overflow: 'auto' }}>
                <Table size="small" stickyHeader>
                  <TableHead>
                    <TableRow>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>Time</TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>Tool</TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>Status</TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>Duration</TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>Agent</TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>Conversation</TableCell>
                      <TableCell>Error</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {(() => {
                      const items: any[] = serverDiagnostics?.recent_tool_calls?.items || [];
                      const filtered = callsFilter === 'failed' ? items.filter((c) => c?.success === false) : items;
                      if (filtered.length === 0) {
                        return (
                          <TableRow>
                            <TableCell colSpan={7}>
                              <Typography variant="body2" color="text.secondary">
                                No matching tool calls.
                              </Typography>
                            </TableCell>
                          </TableRow>
                        );
                      }
                      return filtered.slice(0, 200).map((c: any) => (
                        <TableRow key={c.id} hover>
                          <TableCell sx={{ whiteSpace: 'nowrap' }}>
                            {c.timestamp ? new Date(c.timestamp).toLocaleString() : '-'}
                          </TableCell>
                          <TableCell sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>{c.tool_name}</TableCell>
                          <TableCell sx={{ whiteSpace: 'nowrap' }}>
                            <GameChip
                              size="small"
                              label={c.success ? 'OK' : 'FAILED'}
                              color={c.success ? 'success' : 'error'}
                              variant="outlined"
                            />
                          </TableCell>
                          <TableCell sx={{ whiteSpace: 'nowrap' }}>
                            {typeof c.duration_ms === 'number' ? `${c.duration_ms}ms` : '-'}
                          </TableCell>
                          <TableCell sx={{ whiteSpace: 'nowrap', fontFamily: 'monospace' }}>
                            {c.agent_id ?? '-'}
                          </TableCell>
                          <TableCell sx={{ whiteSpace: 'nowrap', fontFamily: 'monospace' }}>
                            {c.conversation_id ?? '-'}
                          </TableCell>
                          <TableCell sx={{ maxWidth: 520 }}>
                            <Typography
                              variant="body2"
                              sx={{
                                fontFamily: c.error_message ? 'monospace' : undefined,
                                whiteSpace: 'nowrap',
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                              }}
                              title={c.error_message || ''}
                            >
                              {c.error_message || '-'}
                            </Typography>
                          </TableCell>
                        </TableRow>
                      ));
                    })()}
                  </TableBody>
                </Table>
              </Paper>
            </Box>
          ) : (
            <Box sx={{ pt: 1 }}>
              <Paper sx={{ overflow: 'auto' }}>
                <Table size="small" stickyHeader>
                  <TableHead>
                    <TableRow>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>Time</TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>Level</TableCell>
                      <TableCell>Message</TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>Logger</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {(() => {
                      const items: any[] = serverDiagnostics?.recent_logs?.items || [];
                      if (items.length === 0) {
                        return (
                          <TableRow>
                            <TableCell colSpan={4}>
                              <Typography variant="body2" color="text.secondary">
                                No recent logs for this instance.
                              </Typography>
                            </TableCell>
                          </TableRow>
                        );
                      }
                      return items.slice(0, 50).map((l: any) => (
                        <TableRow key={l.log_id} hover>
                          <TableCell sx={{ whiteSpace: 'nowrap' }}>
                            {l.timestamp ? new Date(l.timestamp).toLocaleString() : '-'}
                          </TableCell>
                          <TableCell sx={{ whiteSpace: 'nowrap' }}>
                            <GameChip
                              size="small"
                              label={String(l.level)}
                              color={Number(l.level) >= 40 ? 'error' : Number(l.level) >= 30 ? 'warning' : 'default'}
                              variant="outlined"
                            />
                          </TableCell>
                          <TableCell sx={{ maxWidth: 650 }}>
                            <Typography
                              variant="body2"
                              sx={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}
                              title={l.message || ''}
                            >
                              {l.message || '-'}
                            </Typography>
                          </TableCell>
                          <TableCell sx={{ whiteSpace: 'nowrap', fontFamily: 'monospace' }}>
                            {l.logger || '-'}
                          </TableCell>
                        </TableRow>
                      ));
                    })()}
                  </TableBody>
                </Table>
              </Paper>
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseToolsDialog}>Close</Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}

