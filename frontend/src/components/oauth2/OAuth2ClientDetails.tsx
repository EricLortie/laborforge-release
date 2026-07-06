import React, { useState } from 'react'
import CancelIcon from '@mui/icons-material/Cancel'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CopyIcon from '@mui/icons-material/ContentCopy'
import EditIcon from '@mui/icons-material/Edit'
import RefreshIcon from '@mui/icons-material/Refresh'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CardHeader,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  IconButton,
  Typography
} from '@mui/material'
import { getOAuth2Health } from '../../api'
import { OAuth2ClientResponse } from '../../types'
import { GameChip, GameDialog, GameTooltip } from '../game'

interface OAuth2ClientDetailsProps {
  client: OAuth2ClientResponse;
  onClose: () => void;
  onEdit: () => void;
}

export const OAuth2ClientDetails: React.FC<OAuth2ClientDetailsProps> = ({
  client,
  onClose,
  onEdit
}) => {
  const [healthStatus, setHealthStatus] = useState<any>(null);
  const [loadingHealth, setLoadingHealth] = useState(false);

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
  };

  const checkHealth = async () => {
    try {
      setLoadingHealth(true);
      const response = await getOAuth2Health();
      setHealthStatus(response.data);
    } catch (err) {
      console.error('Failed to check OAuth2 health:', err);
    } finally {
      setLoadingHealth(false);
    }
  };

  const formatDate = (dateString: string) => {
    return new Date(dateString).toLocaleString('en-US', {
      year: 'numeric',
      month: 'long',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit'
    });
  };

  const getAuthorizationUrl = () => {
    const params = new URLSearchParams({
      response_type: 'code',
      client_id: client.client_id,
      redirect_uri: client.redirect_uris[0] || 'https://example.com/callback',
      scope: client.scopes.join(' '),
      state: 'example_state'
    });
    return `${window.location.origin}/oauth/authorize?${params.toString()}`;
  };

  return (
    <>
      <DialogTitle>
        <Box display="flex" justifyContent="space-between" alignItems="center">
          <Typography variant="h6">
            OAuth2 Client Details
          </Typography>
          <Box display="flex" gap={1}>
            <Button
              variant="outlined"
              startIcon={<RefreshIcon />}
              onClick={checkHealth}
              disabled={loadingHealth}
              size="small"
            >
              Check Health
            </Button>
            <Button
              variant="contained"
              startIcon={<EditIcon />}
              onClick={onEdit}
              size="small"
            >
              Edit
            </Button>
          </Box>
        </Box>
      </DialogTitle>
      <DialogContent>
        <Box display="flex" flexDirection="column" gap={3}>
          {/* Basic Information */}
          <Card>
            <CardHeader title="Basic Information" />
            <CardContent>
              <Box display="flex" flexDirection="column" gap={2}>
                <Box>
                  <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                    Client ID
                  </Typography>
                  <Box display="flex" alignItems="center" gap={1}>
                    <Typography variant="body1" fontFamily="monospace" sx={{ flex: 1 }}>
                      {client.client_id}
                    </Typography>
                    <GameTooltip title="Copy Client ID">
                      <IconButton
                        size="small"
                        onClick={() => copyToClipboard(client.client_id)}
                      >
                        <CopyIcon />
                      </IconButton>
                    </GameTooltip>
                  </Box>
                </Box>

                <Box>
                  <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                    Client Name
                  </Typography>
                  <Typography variant="body1">
                    {client.name}
                  </Typography>
                </Box>

                <Box>
                  <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                    Status
                  </Typography>
                  <GameChip
                    icon={client.is_active ? <CheckCircleIcon /> : <CancelIcon />}
                    label={client.is_active ? 'Active' : 'Inactive'}
                    color={client.is_active ? 'success' : 'default'}
                    size="small"
                  />
                </Box>
              </Box>
            </CardContent>
          </Card>

          {/* Redirect URIs */}
          <Card>
            <CardHeader title="Redirect URIs" />
            <CardContent>
              <Box display="flex" flexDirection="column" gap={1}>
                {client.redirect_uris.map((uri, index) => (
                  <Box key={index} display="flex" alignItems="center" gap={1}>
                    <Typography variant="body2" fontFamily="monospace" sx={{ flex: 1 }}>
                      {uri}
                    </Typography>
                    <GameTooltip title="Copy URI">
                      <IconButton
                        size="small"
                        onClick={() => copyToClipboard(uri)}
                      >
                        <CopyIcon />
                      </IconButton>
                    </GameTooltip>
                  </Box>
                ))}
              </Box>
            </CardContent>
          </Card>

          {/* Scopes */}
          <Card>
            <CardHeader title="Scopes" />
            <CardContent>
              <Box display="flex" flexWrap="wrap" gap={1}>
                {client.scopes.map((scope) => (
                  <GameChip
                    key={scope}
                    label={scope}
                    color="primary"
                    variant="outlined"
                    size="small"
                  />
                ))}
              </Box>
            </CardContent>
          </Card>

          {/* Timestamps */}
          <Card>
            <CardHeader title="Timestamps" />
            <CardContent>
              <Box
                sx={{
                  display: 'grid',
                  gridTemplateColumns: 'max-content 1fr',
                  rowGap: 1,
                  columnGap: 3,
                  alignItems: 'baseline',
                }}
              >
                <Typography variant="subtitle2" color="text.secondary">
                  Created
                </Typography>
                <Typography variant="body2">
                  {formatDate(client.created_at)}
                </Typography>
                <Typography variant="subtitle2" color="text.secondary">
                  Last Updated
                </Typography>
                <Typography variant="body2">
                  {formatDate(client.updated_at)}
                </Typography>
              </Box>
            </CardContent>
          </Card>

          {/* OAuth2 Health Status */}
          {healthStatus && (
            <Card>
              <CardHeader title="OAuth2 System Health" />
              <CardContent>
                <Box display="flex" flexDirection="column" gap={2}>
                  <Box display="flex" alignItems="center" gap={1}>
                    <Typography variant="subtitle2" color="text.secondary">
                      Overall Status:
                    </Typography>
                    <GameChip
                      label={healthStatus.status}
                      color={healthStatus.status === 'healthy' ? 'success' : 'error'}
                      size="small"
                    />
                  </Box>

                  {healthStatus.checks?.oauth2_client && (
                    <Box>
                      <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                        OAuth2 Client Status:
                      </Typography>
                      <GameChip
                        label={healthStatus.checks.oauth2_client.status}
                        color={healthStatus.checks.oauth2_client.status === 'healthy' ? 'success' : 'error'}
                        size="small"
                      />
                      {healthStatus.checks.oauth2_client.client_id === client.client_id && (
                        <Typography variant="caption" color="text.secondary" sx={{ ml: 1 }}>
                          (This client)
                        </Typography>
                      )}
                    </Box>
                  )}

                  {healthStatus.checks?.clients && (
                    <Box>
                      <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                        Total Clients:
                      </Typography>
                      <Typography variant="body2">
                        {healthStatus.checks.clients.active_clients} active out of {healthStatus.checks.clients.total_clients} total
                      </Typography>
                    </Box>
                  )}
                </Box>
              </CardContent>
            </Card>
          )}

          {/* Example Authorization URL */}
          <Card>
            <CardHeader title="Example Authorization URL" />
            <CardContent>
              <Typography variant="body2" color="text.secondary" paragraph>
                Use this URL to test the OAuth2 authorization flow:
              </Typography>
              <Box display="flex" alignItems="center" gap={1}>
                <Typography
                  variant="body2"
                  fontFamily="monospace"
                  sx={{
                    flex: 1,
                    wordBreak: 'break-all',
                    backgroundColor: 'grey.100',
                    padding: 1,
                    borderRadius: 1
                  }}
                >
                  {getAuthorizationUrl()}
                </Typography>
                <GameTooltip title="Copy Authorization URL">
                  <IconButton
                    size="small"
                    onClick={() => copyToClipboard(getAuthorizationUrl())}
                  >
                    <CopyIcon />
                  </IconButton>
                </GameTooltip>
              </Box>
            </CardContent>
          </Card>
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>
          Close
        </Button>
      </DialogActions>
    </>
  );
};
