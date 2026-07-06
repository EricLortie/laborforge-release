import React, { useEffect, useRef, useState } from 'react'
import {
  Alert,
  Box,
  CircularProgress,
  Paper,
  Typography
} from '@mui/material'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useSession } from '../components/SessionManager'
import { useToast } from '../components/ToastContext'


/**
 * SSO Callback Page
 * 
 * Handles OAuth callback from SSO providers.
 * Extracts access token from URL, stores it, and redirects to dashboard.
 */
export default function SSOCallbackPage() {
  const [searchParams] = useSearchParams();
  const { slug } = useParams<{ slug: string }>();
  const navigate = useNavigate();
  const { refreshSession } = useSession();
  const { showToast } = useToast();
  
  const [status, setStatus] = useState<'processing' | 'success' | 'error'>('processing');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const ran = useRef(false);

  useEffect(() => {
    const handleCallback = async () => {
      if (ran.current) return;
      ran.current = true;
      try {
        // Cookie-first SSO: server sets HttpOnly cookies during /api/sso/callback/*.
        // We keep support for legacy token-in-URL for backwards compatibility.
        const accessToken = searchParams.get('access_token');
        const provider = searchParams.get('provider');
        const error = searchParams.get('sso_error');

        // Handle OAuth errors
        if (error) {
          setStatus('error');
          setErrorMessage(getErrorMessage(error));
          showToast(`SSO login failed: ${getErrorMessage(error)}`, 'error');
          
          // Redirect to login after delay
          setTimeout(() => {
            navigate(`/ecosystem/${slug || 'admin'}/login`, { replace: true });
          }, 3000);
          return;
        }

        // SEC-008: Auth is now handled via httpOnly cookies set by the server.
        // Clear any legacy localStorage tokens to prevent stale token issues.
        localStorage.removeItem('access_token');
        localStorage.removeItem('refresh_token');

        // Refresh cookie-session auth state (source of truth for the app)
        await refreshSession();

        setStatus('success');
        showToast(`Successfully signed in with ${provider || 'SSO'}!`, 'success');

        // Redirect to dashboard
        const returnUrl = searchParams.get('returnUrl');
        if (returnUrl) {
          navigate(decodeURIComponent(returnUrl), { replace: true });
        } else {
          navigate(`/ecosystem/${slug || 'admin'}/dashboard`, { replace: true });
        }
      } catch (err: any) {
        console.error('SSO callback error:', err);
        setStatus('error');
        setErrorMessage('An unexpected error occurred during SSO login');
        showToast('SSO login failed: Unexpected error', 'error');
        
        setTimeout(() => {
          navigate(`/ecosystem/${slug || 'admin'}/login`, { replace: true });
        }, 3000);
      }
    };

    handleCallback();
  }, [searchParams, navigate, slug, refreshSession, showToast]);

  const getErrorMessage = (error: string): string => {
    const errorMessages: Record<string, string> = {
      'access_denied': 'Access was denied. Please try again.',
      'invalid_state': 'Invalid authentication state. Please try again.',
      'token_exchange_failed': 'Failed to exchange authorization code. Please try again.',
      'userinfo_failed': 'Failed to retrieve user information. Please try again.',
      'missing_userinfo': 'Missing required user information. Please try again.',
      'user_creation_failed': 'Failed to create user account. Please contact support.',
      'sso_link_required': 'This email is already registered. Please link your account.',
    };
    
    return errorMessages[error] || `SSO error: ${error}`;
  };

  return (
    <Box
      display="flex"
      flexDirection="column"
      alignItems="center"
      justifyContent="center"
      minHeight="100vh"
      sx={{ p: 2 }}
    >
      <Paper sx={{ p: 4, maxWidth: 400, width: '100%', textAlign: 'center' }}>
        {status === 'processing' && (
          <>
            <CircularProgress sx={{ mb: 2 }} />
            <Typography variant="h6" gutterBottom>
              Completing Sign In...
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Please wait while we verify your authentication.
            </Typography>
          </>
        )}

        {status === 'success' && (
          <>
            <Typography variant="h6" gutterBottom color="success.main">
              Sign In Successful!
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Redirecting to dashboard...
            </Typography>
          </>
        )}

        {status === 'error' && (
          <>
            <Alert severity="error" sx={{ mb: 2 }}>
              {errorMessage || 'An error occurred during SSO login'}
            </Alert>
            <Typography variant="body2" color="text.secondary">
              Redirecting to login page...
            </Typography>
          </>
        )}
      </Paper>
    </Box>
  );
}

