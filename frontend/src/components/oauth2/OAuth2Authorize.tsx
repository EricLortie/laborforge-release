import React, { useEffect, useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import InfoIcon from '@mui/icons-material/Info'
import PersonIcon from '@mui/icons-material/Person'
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
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Paper,
  Typography
} from '@mui/material'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { getOAuth2Clients, getOAuth2UserInfo } from '../../api'
import { OAuth2ClientResponse, OAuth2UserInfo } from '../../types'
import { GameChip } from '../game'

interface OAuth2AuthorizeProps {
  onAuthorize?: (code: string) => void;
  onCancel?: () => void;
}

export const OAuth2Authorize: React.FC<OAuth2AuthorizeProps> = ({
  onAuthorize,
  onCancel
}) => {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  
  const [client, setClient] = useState<OAuth2ClientResponse | null>(null);
  const [user, setUser] = useState<OAuth2UserInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [authorizing, setAuthorizing] = useState(false);

  // Get OAuth2 parameters from URL
  const clientId = searchParams.get('client_id');
  const redirectUri = searchParams.get('redirect_uri');
  const scope = searchParams.get('scope');
  const state = searchParams.get('state');
  const responseType = searchParams.get('response_type');

  useEffect(() => {
    if (!clientId) {
      setError('Missing client_id parameter');
      setLoading(false);
      return;
    }

    if (responseType !== 'code') {
      setError('Unsupported response_type. Only "code" is supported.');
      setLoading(false);
      return;
    }

    loadClientAndUser();
  }, [clientId, responseType]);

  const loadClientAndUser = async () => {
    try {
      setLoading(true);
      setError(null);

      // Load OAuth2 client
      const clientsResponse = await getOAuth2Clients();
      const foundClient = clientsResponse.data.find(c => c.client_id === clientId);
      
      if (!foundClient) {
        setError('Invalid client_id');
        return;
      }

      if (!foundClient.is_active) {
        setError('OAuth2 client is inactive');
        return;
      }

      if (redirectUri && !foundClient.redirect_uris.includes(redirectUri)) {
        setError('Invalid redirect_uri');
        return;
      }

      setClient(foundClient);

      // Load current user info (you might need to implement this)
      // For now, we'll use a mock user
      setUser({
        sub: '1',
        email: 'admin@laborforge.local',
        name: 'Admin User',
        ecosystem_id: 1,
        ecosystem_name: 'admin'
      });

    } catch (err: any) {
      setError(err.response?.data?.detail || 'Failed to load OAuth2 client');
    } finally {
      setLoading(false);
    }
  };

  const handleAuthorize = async () => {
    if (!client) return;

    try {
      setAuthorizing(true);

      // Generate authorization code (in a real implementation, this would be done server-side)
      const authCode = `auth_code_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
      
      // Build redirect URL with authorization code
      const redirectUrl = new URL(redirectUri || client.redirect_uris[0]);
      redirectUrl.searchParams.set('code', authCode);
      if (state) {
        redirectUrl.searchParams.set('state', state);
      }

      // Redirect to client with authorization code
      window.location.href = redirectUrl.toString();

    } catch (err: any) {
      setError('Failed to authorize. Please try again.');
    } finally {
      setAuthorizing(false);
    }
  };

  const handleCancel = () => {
    if (onCancel) {
      onCancel();
    } else {
      navigate('/');
    }
  };

  const getScopeDescription = (scope: string) => {
    const descriptions: Record<string, string> = {
      'read': 'Read your account information and data',
      'write': 'Modify your account information and data',
      'ecosystem': 'Access ecosystem-specific data and settings',
      'admin': 'Administrative access to system settings'
    };
    return descriptions[scope] || 'Access to application resources';
  };

  if (loading) {
    return (
      <Box display="flex" justifyContent="center" alignItems="center" minHeight="400px">
        <CircularProgress />
      </Box>
    );
  }

  if (error) {
    return (
      <Box maxWidth="600px" mx="auto" mt={4}>
        <Alert severity="error" sx={{ mb: 2 }}>
          {error}
        </Alert>
        <Button variant="contained" onClick={handleCancel}>
          Go Back
        </Button>
      </Box>
    );
  }

  if (!client) {
    return (
      <Box maxWidth="600px" mx="auto" mt={4}>
        <Alert severity="error" sx={{ mb: 2 }}>
          OAuth2 client not found
        </Alert>
        <Button variant="contained" onClick={handleCancel}>
          Go Back
        </Button>
      </Box>
    );
  }

  const requestedScopes = scope ? scope.split(' ') : client.scopes;

  return (
    <Box maxWidth="600px" mx="auto" mt={4}>
      <Card>
        <CardHeader
          avatar={<SecurityIcon color="primary" />}
          title="Authorize Application"
          subheader={`${client.name} wants to access your LaborForge account`}
        />
        <CardContent>
          <Box display="flex" flexDirection="column" gap={3}>
            {/* Client Information */}
            <Paper variant="outlined" sx={{ p: 2 }}>
              <Typography variant="h6" gutterBottom>
                Application Details
              </Typography>
              <Box display="flex" flexDirection="column" gap={1}>
                <Typography variant="body2">
                  <strong>Name:</strong> {client.name}
                </Typography>
                <Typography variant="body2">
                  <strong>Client ID:</strong> {client.client_id}
                </Typography>
                {redirectUri && (
                  <Typography variant="body2">
                    <strong>Redirect URI:</strong> {redirectUri}
                  </Typography>
                )}
              </Box>
            </Paper>

            {/* User Information */}
            {user && (
              <Paper variant="outlined" sx={{ p: 2 }}>
                <Typography variant="h6" gutterBottom>
                  Authorizing as
                </Typography>
                <Box display="flex" alignItems="center" gap={2}>
                  <PersonIcon color="primary" />
                  <Box>
                    <Typography variant="body1" fontWeight="medium">
                      {user.name || user.email}
                    </Typography>
                    <Typography variant="body2" color="text.secondary">
                      {user.email}
                    </Typography>
                    {user.ecosystem_name && (
                      <Typography variant="caption" color="text.secondary">
                        Ecosystem: {user.ecosystem_name}
                      </Typography>
                    )}
                  </Box>
                </Box>
              </Paper>
            )}

            {/* Requested Permissions */}
            <Paper variant="outlined" sx={{ p: 2 }}>
              <Typography variant="h6" gutterBottom>
                This application is requesting the following permissions:
              </Typography>
              <List dense>
                {requestedScopes.map((scopeItem) => (
                  <ListItem key={scopeItem}>
                    <ListItemIcon>
                      <CheckCircleIcon color="primary" />
                    </ListItemIcon>
                    <ListItemText
                      primary={scopeItem}
                      secondary={getScopeDescription(scopeItem)}
                    />
                  </ListItem>
                ))}
              </List>
            </Paper>

            {/* Security Notice */}
            <Alert severity="info" icon={<InfoIcon />}>
              <Typography variant="body2">
                <strong>Security Notice:</strong> Only authorize applications you trust. 
                This will allow the application to access your LaborForge account with the permissions listed above.
              </Typography>
            </Alert>

            {/* Action Buttons */}
            <Box display="flex" gap={2} justifyContent="flex-end">
              <Button
                variant="outlined"
                onClick={handleCancel}
                disabled={authorizing}
              >
                Cancel
              </Button>
              <Button
                variant="contained"
                onClick={handleAuthorize}
                disabled={authorizing}
                startIcon={authorizing ? <CircularProgress size={20} /> : <SecurityIcon />}
              >
                {authorizing ? 'Authorizing...' : 'Authorize'}
              </Button>
            </Box>
          </Box>
        </CardContent>
      </Card>
    </Box>
  );
};
