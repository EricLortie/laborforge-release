import React, { useCallback, useEffect, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import CategoryIcon from '@mui/icons-material/Category'
import InstalledIcon from '@mui/icons-material/CheckCircle'
import InstallIcon from '@mui/icons-material/CloudDownload'
import FilterIcon from '@mui/icons-material/FilterList'
import HubIcon from '@mui/icons-material/Hub'
import RefreshIcon from '@mui/icons-material/Refresh'
import SearchIcon from '@mui/icons-material/Search'
import OfficialIcon from '@mui/icons-material/Star'
import VerifiedIcon from '@mui/icons-material/Verified'
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  Grid,
  IconButton,
  InputAdornment,
  InputLabel,
  MenuItem,
  Select,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { api } from '../api'
import { ProviderCard } from '../components/card/ProviderCard'
import { GameChip, GameDialog, GameTooltip } from '../components/game'

interface MCPRegistryServer {
  id: number;
  registry_id: string;
  name: string;
  display_name: string;
  description?: string;
  source_type: string;
  source_url?: string;
  source_registry?: string;
  install_type: string;
  install_command?: string;
  docker_image?: string;
  transport_type?: string;
  required_secrets: { name: string; description: string; required: boolean }[];
  categories: string[];
  tags: string[];
  is_verified: boolean;
  is_official: boolean;
  popularity_score: number;
  is_active: boolean;
  is_deprecated: boolean;
  is_installed?: boolean;
}

interface RegistryStats {
  total: number;
  active: number;
  official: number;
  verified: number;
  by_source_type: Record<string, number>;
  by_install_type: Record<string, number>;
  categories: string[];
  tags_count: number;
}

const MCPRegistryPage: React.FC = () => {
  const [servers, setServers] = useState<MCPRegistryServer[]>([]);
  const [stats, setStats] = useState<RegistryStats | null>(null);
  const [categories, setCategories] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  
  // Filters
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCategory, setSelectedCategory] = useState<string>('');
  const [selectedTab, setSelectedTab] = useState(0);
  const [showInstalled, setShowInstalled] = useState(false);
  
  // Installation dialog
  const [installDialog, setInstallDialog] = useState<{
    open: boolean;
    server: MCPRegistryServer | null;
    secrets: Record<string, string>;
    loading: boolean;
    error: string | null;
  }>({
    open: false,
    server: null,
    secrets: {},
    loading: false,
    error: null,
  });
  
  // Discovery state
  const [discovering, setDiscovering] = useState(false);

  const fetchServers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (searchQuery) params.append('query', searchQuery);
      if (selectedCategory) params.append('categories', selectedCategory);
      
      // Filter by tab
      if (selectedTab === 1) params.append('is_official', 'true');
      if (selectedTab === 2) params.append('is_verified', 'true');
      
      const response = await api.get(`/api/mcp-registry?${params.toString()}`);
      setServers(response.data.servers);
      setCategories(response.data.categories);
    } catch (err: unknown) {
      console.error('Failed to fetch registry:', err);
      setError('Failed to load MCP server registry');
    } finally {
      setLoading(false);
    }
  }, [searchQuery, selectedCategory, selectedTab]);

  const fetchStats = useCallback(async () => {
    try {
      const response = await api.get('/api/mcp-registry/stats');
      setStats(response.data);
    } catch (err) {
      console.error('Failed to fetch stats:', err);
    }
  }, []);

  useEffect(() => {
    fetchServers();
    fetchStats();
  }, [fetchServers, fetchStats]);

  const handleInstallClick = (server: MCPRegistryServer) => {
    // Initialize secrets object with required fields
    const initialSecrets: Record<string, string> = {};
    server.required_secrets.forEach(secret => {
      initialSecrets[secret.name] = '';
    });
    
    setInstallDialog({
      open: true,
      server,
      secrets: initialSecrets,
      loading: false,
      error: null,
    });
  };

  const handleInstallConfirm = async () => {
    if (!installDialog.server) return;
    
    setInstallDialog(prev => ({ ...prev, loading: true, error: null }));
    
    try {
      // Only send secrets if there are required ones
      const secretsToSend = Object.keys(installDialog.secrets).length > 0 
        ? installDialog.secrets 
        : undefined;
      
      await api.post('/api/mcp-registry/install', {
        registry_id: installDialog.server.registry_id,
        secrets: secretsToSend,
      });
      
      // Close dialog and refresh
      setInstallDialog({ open: false, server: null, secrets: {}, loading: false, error: null });
      fetchServers();
    } catch (err: unknown) {
      const error = err as { response?: { data?: { detail?: string } } };
      setInstallDialog(prev => ({
        ...prev,
        loading: false,
        error: error.response?.data?.detail || 'Installation failed',
      }));
    }
  };

  const handleDiscoverClick = async () => {
    setDiscovering(true);
    try {
      await api.post('/api/mcp-registry/discover', {
        include_community: true,
        include_web_search: true,
      });
      // Show success message or wait for completion
      setTimeout(() => {
        fetchServers();
        fetchStats();
        setDiscovering(false);
      }, 5000);
    } catch (err) {
      console.error('Discovery failed:', err);
      setDiscovering(false);
    }
  };

  const filteredServers = showInstalled 
    ? servers.filter(s => s.is_installed)
    : servers;

  return (
    <Box sx={{ p: 3 }}>
      {/* Header */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
        <Box>
          <Typography variant="h4" sx={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: 1 }}>
            <HubIcon sx={{ fontSize: 32 }} />
            MCP Server Registry
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Browse and install MCP servers to extend agent capabilities
          </Typography>
        </Box>
        <Box sx={{ display: 'flex', gap: 1 }}>
          <Button
            variant="outlined"
            startIcon={discovering ? <CircularProgress size={18} /> : <RefreshIcon />}
            onClick={handleDiscoverClick}
            disabled={discovering}
          >
            {discovering ? 'Discovering...' : 'Discover New'}
          </Button>
          <IconButton onClick={fetchServers} disabled={loading}>
            <RefreshIcon />
          </IconButton>
        </Box>
      </Box>

      {/* Stats */}
      {stats && (
        <Grid container spacing={2} sx={{ mb: 3 }}>
          <Grid item xs={6} sm={3}>
            <Card sx={{ bgcolor: 'primary.main', color: 'white' }}>
              <CardContent sx={{ py: 1.5 }}>
                <Typography variant="h4">{stats.total}</Typography>
                <Typography variant="body2">Total Servers</Typography>
              </CardContent>
            </Card>
          </Grid>
          <Grid item xs={6} sm={3}>
            <Card>
              <CardContent sx={{ py: 1.5 }}>
                <Typography variant="h4">{stats.official}</Typography>
                <Typography variant="body2" color="text.secondary">Official</Typography>
              </CardContent>
            </Card>
          </Grid>
          <Grid item xs={6} sm={3}>
            <Card>
              <CardContent sx={{ py: 1.5 }}>
                <Typography variant="h4">{stats.verified}</Typography>
                <Typography variant="body2" color="text.secondary">Verified</Typography>
              </CardContent>
            </Card>
          </Grid>
          <Grid item xs={6} sm={3}>
            <Card>
              <CardContent sx={{ py: 1.5 }}>
                <Typography variant="h4">{stats.categories.length}</Typography>
                <Typography variant="body2" color="text.secondary">Categories</Typography>
              </CardContent>
            </Card>
          </Grid>
        </Grid>
      )}

      {/* Filters */}
      <Box sx={{ mb: 3, display: 'flex', gap: 2, flexWrap: 'wrap', alignItems: 'center' }}>
        <TextField
          placeholder="Search servers..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          size="small"
          sx={{ minWidth: 250 }}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon />
              </InputAdornment>
            ),
          }}
        />
        
        <FormControl size="small" sx={{ minWidth: 150 }}>
          <InputLabel>Category</InputLabel>
          <Select
            value={selectedCategory}
            onChange={(e) => setSelectedCategory(e.target.value)}
            label="Category"
          >
            <MenuItem value="">All Categories</MenuItem>
            {categories.map(cat => (
              <MenuItem key={cat} value={cat}>{cat}</MenuItem>
            ))}
          </Select>
        </FormControl>

        <Button
          variant={showInstalled ? 'contained' : 'outlined'}
          size="small"
          startIcon={<InstalledIcon />}
          onClick={() => setShowInstalled(!showInstalled)}
        >
          Installed Only
        </Button>
      </Box>

      {/* Tabs */}
      <Tabs value={selectedTab} onChange={(_, v) => setSelectedTab(v)} sx={{ mb: 2 }}>
        <Tab label="All Servers" />
        <Tab 
          label={
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              <OfficialIcon fontSize="small" color="warning" />
              Official
            </Box>
          } 
        />
        <Tab 
          label={
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              <VerifiedIcon fontSize="small" color="success" />
              Verified
            </Box>
          } 
        />
      </Tabs>

      {/* Error */}
      {error && (
        <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>
      )}

      {/* Server Grid */}
      {loading ? (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 8 }}>
          <CircularProgress />
        </Box>
      ) : filteredServers.length === 0 ? (
        <Box sx={{ textAlign: 'center', py: 8 }}>
          <Typography color="text.secondary">
            No servers found. Try adjusting your filters or discover new servers.
          </Typography>
        </Box>
      ) : (
        <Grid container spacing={2}>
          {filteredServers.map(server => {
            // Map categories to capabilities
            const capabilities = server.categories.slice(0, 5).map(cat => ({
              label: cat
            }));

            // Build info fields
            const infoFields = server.required_secrets.length > 0
              ? [{
                  label: 'Required Secrets',
                  value: server.required_secrets.map(s => s.name).join(', ')
                }]
              : [];

            // Build left badges
            const leftBadges = [
              ...(server.is_official ? [{
                label: 'Official',
                color: 'warning' as const,
                variant: 'filled' as const,
                tooltip: 'Official MCP Server'
              }] : []),
              ...(server.is_verified ? [{
                label: 'Verified',
                color: 'success' as const,
                variant: 'filled' as const,
                tooltip: 'Verified'
              }] : []),
              ...(server.is_installed ? [{
                label: 'Installed',
                color: 'success' as const,
                variant: 'filled' as const,
                tooltip: 'Installed'
              }] : [])
            ];

            // Build right badges
            const rightBadges = [
              {
                label: server.install_type.toUpperCase(),
                color: 'primary' as const,
                variant: 'filled' as const
              }
            ];

            return (
              <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={server.registry_id}>
                <ProviderCard
                  name={server.display_name}
                  description={server.description ? (server.description.length > 100 ? server.description.slice(0, 100) + '...' : server.description) : 'No description'}
                  leftBadges={leftBadges}
                  rightBadges={rightBadges}
                  capabilities={capabilities}
                  infoFields={infoFields}
                  actions={server.is_installed ? [] : [
                    {
                      label: 'Install',
                      icon: <InstallIcon />,
                      onClick: () => handleInstallClick(server),
                      variant: 'contained' as const
                    }
                  ]}
                  selected={server.is_installed}
                  borderColor={server.is_installed ? 'success.main' : undefined}
                />
              </Grid>
            );
          })}
        </Grid>
      )}

      {/* Install Dialog */}
      <GameDialog compat 
        open={installDialog.open} 
        onClose={() => setInstallDialog({ open: false, server: null, secrets: {}, loading: false, error: null })}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>
          Install {installDialog.server?.display_name}
        </DialogTitle>
        <DialogContent>
          {installDialog.server?.description && (
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              {installDialog.server.description}
            </Typography>
          )}
          
          {installDialog.server?.required_secrets && installDialog.server.required_secrets.length > 0 && (
            <Box sx={{ mt: 2 }}>
              <Typography variant="subtitle2" sx={{ mb: 1 }}>
                Required Credentials
              </Typography>
              {installDialog.server.required_secrets.map(secret => (
                <TextField
                  key={secret.name}
                  label={secret.name}
                  helperText={secret.description}
                  fullWidth
                  margin="dense"
                  type="password"
                  value={installDialog.secrets[secret.name] || ''}
                  onChange={(e) => setInstallDialog(prev => ({
                    ...prev,
                    secrets: { ...prev.secrets, [secret.name]: e.target.value }
                  }))}
                  required={secret.required}
                />
              ))}
            </Box>
          )}
          
          {installDialog.server?.required_secrets?.length === 0 && (
            <Alert severity="info" sx={{ mt: 2 }}>
              This server does not require any credentials.
            </Alert>
          )}
          
          {installDialog.error && (
            <Alert severity="error" sx={{ mt: 2 }}>
              {installDialog.error}
            </Alert>
          )}
        </DialogContent>
        <DialogActions>
          <Button 
            onClick={() => setInstallDialog({ open: false, server: null, secrets: {}, loading: false, error: null })}
            disabled={installDialog.loading}
          >
            Cancel
          </Button>
          <Button 
            variant="contained" 
            onClick={handleInstallConfirm}
            disabled={installDialog.loading}
            startIcon={installDialog.loading ? <CircularProgress size={18} /> : <InstallIcon />}
          >
            {installDialog.loading ? 'Installing...' : 'Install'}
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
};

export default MCPRegistryPage;

