import React, { useEffect, useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import SecurityIcon from '@mui/icons-material/Security'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CardHeader,
  CircularProgress,
  Divider,
  Paper,
  Typography
} from '@mui/material'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { exchangeOAuth2Code, getOAuth2UserInfo } from '../../api'
import { OAuth2TokenResponse } from '../../types'


interface OAuth2CallbackProps {
  onSuccess?: (tokenResponse: OAuth2TokenResponse) => void;
  onError?: (error: string) => void;
}

export const OAuth2Callback: React.FC<OAuth2CallbackProps> = ({
  onSuccess,
  onError
}) => {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [tokenResponse, setTokenResponse] = useState<OAuth2TokenResponse | null>(null);
  const [userInfo, setUserInfo] = useState<any>(null);

  // Get OAuth2 callback parameters from URL
  const code = searchParams.get('code');
  const state = searchParams.get('state');
  const errorParam = searchParams.get('error');
  const errorDescription = searchParams.get('error_description');

  useEffect(() => {
    if (errorParam) {
      setError(errorDescription || errorParam);
      setLoading(false);
      return;
    }

    if (!code) {
      setError('Missing authorization code');
      setLoading(false);
      return;
    }

    exchangeCodeForToken();
  }, [code, errorParam, errorDescription]);

  const exchangeCodeForToken = async () => {
    try {
      setLoading(true);
      setError(null);

      // Exchange authorization code for access token (secure server-side exchange)
      const response = await exchangeOAuth2Code(
        code!,
        window.location.origin + window.location.pathname
      );

      setTokenResponse(response.data);
      setSuccess(true);

      // Get user info with the access token
      try {
        const userResponse = await getOAuth2UserInfo(response.data.access_token);
        setUserInfo(userResponse.data);
      } catch (userErr) {
        console.warn('Failed to fetch user info:', userErr);
      }

      // Call success callback if provided
      if (onSuccess) {
        onSuccess(response.data);
      }

    } catch (err: any) {
      const errorMessage = err.response?.data?.detail || 'Failed to exchange authorization code for access token';
      setError(errorMessage);
      
      if (onError) {
        onError(errorMessage);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleContinue = () => {
    // In a real implementation, you might redirect to the client application
    // or close the popup window
    navigate('/');
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
  };

  if (loading) {
    return (
      <Box display="flex" flexDirection="column" alignItems="center" minHeight="400px" justifyContent="center">
        <CircularProgress size={60} />
        <Typography variant="h6" sx={{ mt: 2 }}>
          Processing authorization...
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          Exchanging authorization code for access token
        </Typography>
      </Box>
    );
  }

  if (error) {
    return (
      <Box maxWidth="600px" mx="auto" mt={4}>
        <Card>
          <CardHeader
            avatar={<ErrorIcon color="error" />}
            title="Authorization Failed"
            subheader="There was an error processing your authorization"
          />
          <CardContent>
            <Alert severity="error" sx={{ mb: 2 }}>
              {error}
            </Alert>
            <Typography variant="body2" color="text.secondary" paragraph>
              The OAuth2 authorization process encountered an error. This could be due to:
            </Typography>
            <ul>
              <li>Invalid or expired authorization code</li>
              <li>Mismatched redirect URI</li>
              <li>Invalid client credentials</li>
              <li>Network connectivity issues</li>
            </ul>
            <Box display="flex" gap={2} justifyContent="flex-end" sx={{ mt: 3 }}>
              <Button variant="outlined" onClick={() => navigate('/')}>
                Go Home
              </Button>
              <Button variant="contained" onClick={() => window.location.reload()}>
                Try Again
              </Button>
            </Box>
          </CardContent>
        </Card>
      </Box>
    );
  }

  if (success && tokenResponse) {
    return (
      <Box maxWidth="600px" mx="auto" mt={4}>
        <Card>
          <CardHeader
            avatar={<CheckCircleIcon color="success" />}
            title="Authorization Successful"
            subheader="You have successfully authorized the application"
          />
          <CardContent>
            <Box display="flex" flexDirection="column" gap={3}>
              {/* Success Message */}
              <Alert severity="success">
                <Typography variant="body1">
                  The application has been successfully authorized and can now access your LaborForge account.
                </Typography>
              </Alert>

              {/* User Information */}
              {userInfo && (
                <Paper variant="outlined" sx={{ p: 2 }}>
                  <Typography variant="h6" gutterBottom>
                    User Information
                  </Typography>
                  <Box display="flex" flexDirection="column" gap={1}>
                    <Typography variant="body2">
                      <strong>Email:</strong> {userInfo.email}
                    </Typography>
                    {userInfo.name && (
                      <Typography variant="body2">
                        <strong>Name:</strong> {userInfo.name}
                      </Typography>
                    )}
                    {userInfo.ecosystem_name && (
                      <Typography variant="body2">
                        <strong>Ecosystem:</strong> {userInfo.ecosystem_name}
                      </Typography>
                    )}
                  </Box>
                </Paper>
              )}

              {/* Token Information */}
              <Paper variant="outlined" sx={{ p: 2 }}>
                <Typography variant="h6" gutterBottom>
                  Access Token Information
                </Typography>
                <Box display="flex" flexDirection="column" gap={1}>
                  <Box display="flex" alignItems="center" gap={1}>
                    <Typography variant="body2">
                      <strong>Token Type:</strong> {tokenResponse.token_type}
                    </Typography>
                  </Box>
                  <Box display="flex" alignItems="center" gap={1}>
                    <Typography variant="body2">
                      <strong>Expires In:</strong> {tokenResponse.expires_in} seconds
                    </Typography>
                  </Box>
                  <Box display="flex" alignItems="center" gap={1}>
                    <Typography variant="body2">
                      <strong>Scope:</strong> {tokenResponse.scope}
                    </Typography>
                  </Box>
                  {tokenResponse.refresh_token && (
                    <Box display="flex" alignItems="center" gap={1}>
                      <Typography variant="body2">
                        <strong>Refresh Token:</strong> Available
                      </Typography>
                    </Box>
                  )}
                </Box>
              </Paper>

              {/* Access Token (for demo purposes) */}
              <Paper variant="outlined" sx={{ p: 2 }}>
                <Typography variant="h6" gutterBottom>
                  Access Token
                </Typography>
                <Typography variant="body2" color="text.secondary" paragraph>
                  This is your access token. Keep it secure and don't share it with anyone.
                </Typography>
                <Box
                  sx={{
                    backgroundColor: 'grey.100',
                    padding: 2,
                    borderRadius: 1,
                    fontFamily: 'monospace',
                    fontSize: '0.875rem',
                    wordBreak: 'break-all',
                    position: 'relative'
                  }}
                >
                  {tokenResponse.access_token}
                  <Button
                    size="small"
                    onClick={() => copyToClipboard(tokenResponse.access_token)}
                    sx={{ position: 'absolute', top: 8, right: 8 }}
                  >
                    Copy
                  </Button>
                </Box>
              </Paper>

              {/* Action Buttons */}
              <Box display="flex" gap={2} justifyContent="flex-end">
                <Button variant="outlined" onClick={handleContinue}>
                  Continue
                </Button>
              </Box>
            </Box>
          </CardContent>
        </Card>
      </Box>
    );
  }

  return null;
};
