import React, { useEffect, useState } from 'react'
import CheckIcon from '@mui/icons-material/Check'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import StorageIcon from '@mui/icons-material/Storage'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  Grid,
  Paper,
  Typography
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import {
  formatDatabaseSize,
  formatUptime,
  getEcosystemDatabaseConfig,
  getEcosystemDatabaseHealth,
  getHealthStatusBadgeColor,
  getProviderTypeBadgeColor,
  type DatabaseHealthResponse,
  type EcosystemDatabaseConfig
} from '../../api/databaseProviders'
import { useEcosystem } from '../EcosystemProvider'
import { GameChip } from '../game'
/**
 * Database Configuration Tab
 * 
 * Provides a quick link to the full Database Providers page with
 * current configuration status.
 */

export const DatabaseTab: React.FC = () => {
  const navigate = useNavigate();
  const { id: ecosystemId, loading: ecosystemLoading } = useEcosystem();
  
  const [config, setConfig] = useState<EcosystemDatabaseConfig | null>(null);
  const [health, setHealth] = useState<DatabaseHealthResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (ecosystemLoading) {
      // Wait for ecosystem to load
      return;
    }
    
    if (ecosystemId) {
      loadData();
    } else {
      // No ecosystem ID available, stop loading
      setLoading(false);
    }
  }, [ecosystemId, ecosystemLoading]);

  const loadData = async () => {
    if (!ecosystemId) {
      setLoading(false);
      return;
    }
    
    try {
      setLoading(true);
      
      // Try to load config
      try {
        const configData = await getEcosystemDatabaseConfig(ecosystemId);
        setConfig(configData);
        
        // If config exists, load health
        try {
          const healthData = await getEcosystemDatabaseHealth(ecosystemId);
          setHealth(healthData);
        } catch (err) {
          console.error('[DatabaseTab] Failed to load health:', err);
          setHealth(null);
        }
      } catch (err: any) {
        // 404 is expected if no config exists
        if (err.response?.status !== 404) {
          console.error('[DatabaseTab] Unexpected error (not 404):', err);
        }
        setConfig(null);
        setHealth(null);
      }
    } finally {
      setLoading(false);
    }
  };

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', p: 3 }}>
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
        <Box>
          <Typography variant="h5" gutterBottom>
            Database Configuration
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Configure ecosystem-specific database providers for multi-database architecture
          </Typography>
        </Box>
        <Button
          variant="contained"
          startIcon={<OpenInNewIcon />}
          onClick={() => navigate('/database-providers')}
        >
          Manage Databases
        </Button>
      </Box>

      {config ? (
        <Grid container spacing={3}>
          {/* Configuration Card */}
          <Grid item xs={12} md={6}>
            <Card>
              <CardContent>
                <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
                  <StorageIcon sx={{ mr: 1, color: 'primary.main' }} />
                  <Typography component="h3" variant="h6">Current Configuration</Typography>
                </Box>
                
                <Box sx={{ mb: 2 }}>
                  <Typography variant="caption" color="text.secondary">
                    Provider
                  </Typography>
                  <Typography variant="body1">
                    {config.provider.display_name}
                  </Typography>
                </Box>
                
                <Box sx={{ mb: 2 }}>
                  <Typography variant="caption" color="text.secondary">
                    Type
                  </Typography>
                  <Box sx={{ mt: 0.5 }}>
                    <GameChip
                      label={config.provider.provider_type}
                      color={getProviderTypeBadgeColor(config.provider.provider_type)}
                      size="small"
                    />
                  </Box>
                </Box>
                
                <Box sx={{ mb: 2 }}>
                  <Typography variant="caption" color="text.secondary">
                    Status
                  </Typography>
                  <Box sx={{ mt: 0.5 }}>
                    <GameChip
                      label={config.is_active ? 'Active' : 'Inactive'}
                      color={config.is_active ? 'success' : 'default'}
                      size="small"
                      icon={config.is_active ? <CheckIcon /> : <WarningIcon />}
                    />
                  </Box>
                </Box>
                
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                  {config.provider.supports_migrations && (
                    <GameChip label="Migrations" size="small" variant="outlined" />
                  )}
                  {config.provider.supports_transactions && (
                    <GameChip label="Transactions" size="small" variant="outlined" />
                  )}
                  {config.provider.supports_json && (
                    <GameChip label="JSON" size="small" variant="outlined" />
                  )}
                </Box>
              </CardContent>
            </Card>
          </Grid>

          {/* Health Card */}
          <Grid item xs={12} md={6}>
            <Card>
              <CardContent>
                <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
                  <Typography component="h3" variant="h6">Health Status</Typography>
                  {health && (
                    <GameChip
                      label={health.status.toUpperCase()}
                      color={getHealthStatusBadgeColor(health.status)}
                      size="small"
                    />
                  )}
                </Box>
                
                {health ? (
                  health.error ? (
                    <Alert severity="error">{health.error}</Alert>
                  ) : (
                    <Grid container spacing={2}>
                      {health.response_time_ms !== undefined && (
                        <Grid item xs={6}>
                          <Paper sx={{ p: 1.5, bgcolor: 'background.default' }}>
                            <Typography variant="caption" color="text.secondary">
                              Response Time
                            </Typography>
                            <Typography variant="body1">
                              {health.response_time_ms.toFixed(2)} ms
                            </Typography>
                          </Paper>
                        </Grid>
                      )}
                      
                      {health.active_connections !== undefined && (
                        <Grid item xs={6}>
                          <Paper sx={{ p: 1.5, bgcolor: 'background.default' }}>
                            <Typography variant="caption" color="text.secondary">
                              Connections
                            </Typography>
                            <Typography variant="body1">
                              {health.active_connections} / {health.max_connections}
                            </Typography>
                          </Paper>
                        </Grid>
                      )}
                      
                      {health.size_mb !== undefined && (
                        <Grid item xs={6}>
                          <Paper sx={{ p: 1.5, bgcolor: 'background.default' }}>
                            <Typography variant="caption" color="text.secondary">
                              Size
                            </Typography>
                            <Typography variant="body1">
                              {formatDatabaseSize(health.size_mb)}
                            </Typography>
                          </Paper>
                        </Grid>
                      )}
                      
                      {health.uptime_seconds !== undefined && (
                        <Grid item xs={6}>
                          <Paper sx={{ p: 1.5, bgcolor: 'background.default' }}>
                            <Typography variant="caption" color="text.secondary">
                              Uptime
                            </Typography>
                            <Typography variant="body1">
                              {formatUptime(health.uptime_seconds)}
                            </Typography>
                          </Paper>
                        </Grid>
                      )}
                    </Grid>
                  )
                ) : (
                  <Alert severity="info">
                    Health data unavailable. Check database configuration.
                  </Alert>
                )}
              </CardContent>
            </Card>
          </Grid>
        </Grid>
      ) : (
        <Alert
          severity="info"
          action={
            <Button
              color="inherit"
              size="small"
              onClick={() => navigate('/database-providers')}
            >
              Configure Now
            </Button>
          }
        >
          No database configuration found for this ecosystem. Configure a database provider to enable ecosystem-specific data storage.
        </Alert>
      )}
    </Box>
  );
};

