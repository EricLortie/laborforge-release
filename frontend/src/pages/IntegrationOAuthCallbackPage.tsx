import React, { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Typography
} from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
import { api } from '../api'


type ProviderType = 'calendar' | 'project' | 'email';

export default function IntegrationOAuthCallbackPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const [status, setStatus] = useState<'loading' | 'success' | 'error'>('loading');
  const [message, setMessage] = useState<string>('Completing OAuth connection...');

  const params = useMemo(() => new URLSearchParams(location.search), [location.search]);
  const providerType = params.get('provider_type') as ProviderType | null;
  const providerId = params.get('provider_id');
  const ecosystemSlug = params.get('ecosystem_slug') || undefined;
  const code = params.get('code');
  const state = params.get('state');
  const error = params.get('error');
  const errorDescription = params.get('error_description');

  const redirectBase = useMemo(() => {
    const cleaned = new URLSearchParams(location.search);
    cleaned.delete('code');
    cleaned.delete('state');
    cleaned.delete('error');
    cleaned.delete('error_description');
    const query = cleaned.toString();
    return `${window.location.origin}${location.pathname}${query ? `?${query}` : ''}`;
  }, [location.pathname, location.search]);

  useEffect(() => {
    const run = async () => {
      if (error) {
        setStatus('error');
        setMessage(errorDescription || 'OAuth authorization failed.');
        return;
      }

      if (!providerType || !providerId || !code || !state) {
        setStatus('error');
        setMessage('Missing OAuth callback parameters (code and state required).');
        return;
      }

      try {
        // Resolve ecosystem ID from slug when returning from OAuth redirect
        // (EcosystemProvider may not have context yet on this page)
        let ecosystemIdHeader: Record<string, string> | undefined;
        if (ecosystemSlug) {
          try {
            const preview = await api.get<{ id: number }>(`/api/ecosystems/preview/${ecosystemSlug}`);
            if (preview.data?.id) {
              ecosystemIdHeader = { 'X-Ecosystem-ID': String(preview.data.id) };
            }
          } catch {
            setStatus('error');
            setMessage(`Could not resolve ecosystem "${ecosystemSlug}".`);
            return;
          }
        }

        await api.post(`/api/${providerType}-providers/${providerId}/oauth/callback`, null, {
          params: {
            code,
            redirect_uri: redirectBase,
            state,
          },
          headers: ecosystemIdHeader,
        });
        setStatus('success');
        setMessage('OAuth connection completed.');
      } catch (err: any) {
        setStatus('error');
        setMessage(err?.response?.data?.detail || 'Failed to complete OAuth connection.');
      }
    };

    run();
  }, [code, error, errorDescription, ecosystemSlug, providerId, providerType, redirectBase, state]);

  const handleReturn = () => {
    if (ecosystemSlug) {
      const target =
        providerType === 'calendar'
          ? `/ecosystem/${ecosystemSlug}/settings/calendar`
          : providerType === 'project'
            ? `/ecosystem/${ecosystemSlug}/settings/projects`
            : `/ecosystem/${ecosystemSlug}/settings/email`;
      navigate(target);
      return;
    }
    navigate('/');
  };

  return (
    <Box sx={{ p: 4, maxWidth: 520 }}>
      <Typography variant="h5" sx={{ mb: 2 }}>
        Integration Connection
      </Typography>
      {status === 'loading' && (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          <CircularProgress size={20} />
          <Typography variant="body2">{message}</Typography>
        </Box>
      )}
      {status === 'success' && (
        <Alert severity="success" sx={{ mb: 2 }}>
          {message}
        </Alert>
      )}
      {status === 'error' && (
        <Alert severity="error" sx={{ mb: 2 }}>
          {message}
        </Alert>
      )}

      <Button variant="contained" onClick={handleReturn}>
        Return to Settings
      </Button>
    </Box>
  );
}

