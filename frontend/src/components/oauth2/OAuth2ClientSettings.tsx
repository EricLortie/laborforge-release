import React, { useEffect, useState } from 'react'
import HealthIcon from '@mui/icons-material/HealthAndSafety'
import SecurityIcon from '@mui/icons-material/Security'
import SettingsIcon from '@mui/icons-material/Settings'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CardHeader,
  CircularProgress,
  Divider,
  Tab,
  Tabs,
  Typography
} from '@mui/material'
import { getOAuth2Health } from '../../api'
import { OAuth2HealthCheck } from '../../types'
import { OAuth2ClientList } from './OAuth2ClientList'


interface OAuth2ClientSettingsProps {
  onClientSelect?: (client: any) => void;
}

interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
}

function TabPanel(props: TabPanelProps) {
  const { children, value, index, ...other } = props;

  return (
    <div
      role="tabpanel"
      hidden={value !== index}
      id={`oauth2-tabpanel-${index}`}
      aria-labelledby={`oauth2-tab-${index}`}
      {...other}
    >
      {value === index && (
        <Box sx={{ p: 3 }}>
          {children}
        </Box>
      )}
    </div>
  );
}

export const OAuth2ClientSettings: React.FC<OAuth2ClientSettingsProps> = ({
  onClientSelect
}) => {
  const [tabValue, setTabValue] = useState(0);
  const [healthStatus, setHealthStatus] = useState<OAuth2HealthCheck | null>(null);
  const [loadingHealth, setLoadingHealth] = useState(false);
  const [healthError, setHealthError] = useState<string | null>(null);

  useEffect(() => {
    checkOAuth2Health();
  }, []);

  const checkOAuth2Health = async () => {
    try {
      setLoadingHealth(true);
      setHealthError(null);
      const response = await getOAuth2Health();
      setHealthStatus(response.data);
    } catch (err: any) {
      setHealthError(err.response?.data?.detail || 'Failed to check OAuth2 health');
    } finally {
      setLoadingHealth(false);
    }
  };

  const handleTabChange = (event: React.SyntheticEvent, newValue: number) => {
    setTabValue(newValue);
  };

  const getHealthStatusColor = (status: string) => {
    switch (status) {
      case 'healthy':
        return 'success';
      case 'unhealthy':
        return 'error';
      default:
        return 'default';
    }
  };

  const getHealthStatusIcon = (status: string) => {
    switch (status) {
      case 'healthy':
        return '✅';
      case 'unhealthy':
        return '❌';
      default:
        return '⚠️';
    }
  };

  return (
    <Box>
      <Box mb={3}>
        <Typography variant="h4" gutterBottom>
          OAuth2 Settings
        </Typography>
        <Typography variant="body1" color="text.secondary">
          Manage OAuth2 clients and monitor OAuth2 system health.
        </Typography>
      </Box>

      <Card>
        <Box sx={{ borderBottom: 1, borderColor: 'divider' }}>
          <Tabs value={tabValue} onChange={handleTabChange}>
            <Tab
              icon={<SecurityIcon />}
              label="OAuth2 Clients"
              id="oauth2-tab-0"
              aria-controls="oauth2-tabpanel-0"
            />
            <Tab
              icon={<HealthIcon />}
              label="System Health"
              id="oauth2-tab-1"
              aria-controls="oauth2-tabpanel-1"
            />
          </Tabs>
        </Box>

        <TabPanel value={tabValue} index={0}>
          <OAuth2ClientList onClientSelect={onClientSelect} />
        </TabPanel>

        <TabPanel value={tabValue} index={1}>
          <Box>
            <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
              <Typography variant="h6">
                OAuth2 System Health
              </Typography>
              <Button
                variant="outlined"
                onClick={checkOAuth2Health}
                disabled={loadingHealth}
              >
                {loadingHealth ? <CircularProgress size={20} /> : 'Refresh'}
              </Button>
            </Box>

            {healthError && (
              <Alert severity="error" sx={{ mb: 2 }}>
                {healthError}
              </Alert>
            )}

            {loadingHealth ? (
              <Box display="flex" justifyContent="center" alignItems="center" minHeight="200px">
                <CircularProgress />
              </Box>
            ) : healthStatus ? (
              <Box display="flex" flexDirection="column" gap={2}>
                {/* Overall Status */}
                <Card>
                  <CardHeader
                    title="Overall Status"
                    action={
                      <Box display="flex" alignItems="center" gap={1}>
                        <Typography variant="h6" color={`${getHealthStatusColor(healthStatus.status)}.main`}>
                          {getHealthStatusIcon(healthStatus.status)}
                        </Typography>
                        <Typography variant="h6" color={`${getHealthStatusColor(healthStatus.status)}.main`}>
                          {healthStatus.status.toUpperCase()}
                        </Typography>
                      </Box>
                    }
                  />
                  <CardContent>
                    <Typography variant="body2" color="text.secondary">
                      Last checked: {new Date(healthStatus.timestamp).toLocaleString()}
                    </Typography>
                  </CardContent>
                </Card>

                {/* Detailed Checks */}
                <Card>
                  <CardHeader title="System Checks" />
                  <CardContent>
                    <Box display="flex" flexDirection="column" gap={2}>
                      {healthStatus.checks?.oauth2_client && (
                        <Box>
                          <Typography variant="subtitle1" gutterBottom>
                            OAuth2 Client
                          </Typography>
                          <Box display="flex" alignItems="center" gap={1} mb={1}>
                            <Typography variant="body2" color={`${getHealthStatusColor(healthStatus.checks.oauth2_client.status)}.main`}>
                              {getHealthStatusIcon(healthStatus.checks.oauth2_client.status)}
                            </Typography>
                            <Typography variant="body2">
                              {healthStatus.checks.oauth2_client.status}
                            </Typography>
                          </Box>
                          {healthStatus.checks.oauth2_client.client_id && (
                            <Typography variant="caption" color="text.secondary">
                              Client ID: {healthStatus.checks.oauth2_client.client_id}
                            </Typography>
                          )}
                          {healthStatus.checks.oauth2_client.error && (
                            <Alert severity="error" sx={{ mt: 1 }}>
                              {healthStatus.checks.oauth2_client.error}
                            </Alert>
                          )}
                        </Box>
                      )}

                      {healthStatus.checks?.clients && (
                        <Box>
                          <Typography variant="subtitle1" gutterBottom>
                            OAuth2 Clients
                          </Typography>
                          <Box display="flex" alignItems="center" gap={1} mb={1}>
                            <Typography variant="body2" color={`${getHealthStatusColor(healthStatus.checks.clients.status)}.main`}>
                              {getHealthStatusIcon(healthStatus.checks.clients.status)}
                            </Typography>
                            <Typography variant="body2">
                              {healthStatus.checks.clients.status}
                            </Typography>
                          </Box>
                          <Typography variant="body2" color="text.secondary">
                            {healthStatus.checks.clients.active_clients} active out of {healthStatus.checks.clients.total_clients} total clients
                          </Typography>
                        </Box>
                      )}

                      {healthStatus.checks?.token_generation && (
                        <Box>
                          <Typography variant="subtitle1" gutterBottom>
                            Token Generation
                          </Typography>
                          <Box display="flex" alignItems="center" gap={1} mb={1}>
                            <Typography variant="body2" color={`${getHealthStatusColor(healthStatus.checks.token_generation.status)}.main`}>
                              {getHealthStatusIcon(healthStatus.checks.token_generation.status)}
                            </Typography>
                            <Typography variant="body2">
                              {healthStatus.checks.token_generation.status}
                            </Typography>
                          </Box>
                          {healthStatus.checks.token_generation.test_token_length && (
                            <Typography variant="caption" color="text.secondary">
                              Test token length: {healthStatus.checks.token_generation.test_token_length} characters
                            </Typography>
                          )}
                          {healthStatus.checks.token_generation.error && (
                            <Alert severity="error" sx={{ mt: 1 }}>
                              {healthStatus.checks.token_generation.error}
                            </Alert>
                          )}
                        </Box>
                      )}

                      {healthStatus.checks?.database && (
                        <Box>
                          <Typography variant="subtitle1" gutterBottom>
                            Database Connection
                          </Typography>
                          <Box display="flex" alignItems="center" gap={1} mb={1}>
                            <Typography variant="body2" color={`${getHealthStatusColor(healthStatus.checks.database.status)}.main`}>
                              {getHealthStatusIcon(healthStatus.checks.database.status)}
                            </Typography>
                            <Typography variant="body2">
                              {healthStatus.checks.database.status}
                            </Typography>
                          </Box>
                          {healthStatus.checks.database.error && (
                            <Alert severity="error" sx={{ mt: 1 }}>
                              {healthStatus.checks.database.error}
                            </Alert>
                          )}
                        </Box>
                      )}
                    </Box>
                  </CardContent>
                </Card>

                {healthStatus.error && (
                  <Alert severity="error">
                    System Error: {healthStatus.error}
                  </Alert>
                )}
              </Box>
            ) : (
              <Alert severity="info">
                Click "Refresh" to check OAuth2 system health.
              </Alert>
            )}
          </Box>
        </TabPanel>
      </Card>
    </Box>
  );
};
