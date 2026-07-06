import React, { useEffect, useState } from 'react'
import AppleIcon from '@mui/icons-material/Apple'
import GoogleIcon from '@mui/icons-material/Google'
import MicrosoftIcon from '@mui/icons-material/Microsoft'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Divider,
  Typography
} from '@mui/material'
import { SSOProvider, getSSOProviders, initiateSSO } from '../../api'
import { useToast } from '../ToastContext'


interface SSOButtonsProps {
  ecosystemId?: number;
  onProviderClick?: (providerName: string) => void;
  showDivider?: boolean;
  variant?: 'contained' | 'outlined';
  size?: 'small' | 'medium' | 'large';
}

/**
 * SSO Buttons Component
 * 
 * Displays available SSO provider buttons (Google, Microsoft, Apple).
 * Automatically fetches available providers and only shows active ones.
 */
export default function SSOButtons({
  ecosystemId,
  onProviderClick,
  showDivider = true,
  variant = 'outlined',
  size = 'medium'
}: SSOButtonsProps) {
  const [providers, setProviders] = useState<SSOProvider[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [initiatingProvider, setInitiatingProvider] = useState<string | null>(null);
  const { showToast } = useToast();

  // Fetch available SSO providers
  useEffect(() => {
    const fetchProviders = async () => {
      try {
        setLoading(true);
        setError(null);
        const response = await getSSOProviders(ecosystemId);
        setProviders(response.data || []);
      } catch (err: any) {
        console.error('Failed to fetch SSO providers:', err);
        setError('Failed to load SSO providers');
        // Don't show error toast - SSO is optional
      } finally {
        setLoading(false);
      }
    };

    fetchProviders();
  }, [ecosystemId]);

  const handleProviderClick = async (providerName: string) => {
    try {
      setInitiatingProvider(providerName);
      
      // Call optional callback
      if (onProviderClick) {
        onProviderClick(providerName);
      }

      // Build redirect URL
      const redirectUri = `${window.location.origin}/api/sso/callback/${providerName}`;
      
      // Get SSO initiation URL
      const authUrl = initiateSSO(providerName, ecosystemId, redirectUri);
      
      // Redirect to OAuth provider
      window.location.href = authUrl;
    } catch (err: any) {
      console.error(`Failed to initiate SSO for ${providerName}:`, err);
      showToast(`Failed to start ${providerName} login`, 'error');
      setInitiatingProvider(null);
    }
  };

  // Provider configuration
  const providerConfig: Record<string, { label: string; icon: React.ReactElement; color: string }> = {
    google: {
      label: 'Continue with Google',
      icon: <GoogleIcon />,
      color: '#4285F4'
    },
    microsoft: {
      label: 'Continue with Microsoft',
      icon: <MicrosoftIcon />,
      color: '#00A4EF'
    },
    apple: {
      label: 'Continue with Apple',
      icon: <AppleIcon />,
      color: '#000000'
    }
  };

  // Filter to only show configured providers
  const availableProviders = providers.filter(p => 
    p.is_active && providerConfig[p.provider_name]
  );

  // Don't render anything if no providers available
  if (!loading && availableProviders.length === 0) {
    return null;
  }

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', py: 2 }}>
        <CircularProgress size={24} />
      </Box>
    );
  }

  if (error) {
    return (
      <Alert severity="warning" sx={{ mb: 2 }}>
        {error}
      </Alert>
    );
  }

  return (
    <Box>
      {showDivider && (
        <>
          <Divider sx={{ my: 2 }}>
            <Typography variant="body2" color="text.secondary">
              OR
            </Typography>
          </Divider>
        </>
      )}

      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
        {availableProviders.map((provider) => {
          const config = providerConfig[provider.provider_name];
          if (!config) return null;

          const isInitiating = initiatingProvider === provider.provider_name;

          return (
            <Button
              key={provider.provider_name}
              variant={variant}
              size={size}
              fullWidth
              startIcon={isInitiating ? <CircularProgress size={20} /> : config.icon}
              onClick={() => handleProviderClick(provider.provider_name)}
              disabled={isInitiating || !!initiatingProvider}
              sx={{
                ...(variant === 'outlined' && {
                  borderColor: config.color,
                  color: config.color,
                  '&:hover': {
                    borderColor: config.color,
                    backgroundColor: `${config.color}08`
                  }
                }),
                ...(variant === 'contained' && {
                  backgroundColor: config.color,
                  color: '#fff',
                  '&:hover': {
                    backgroundColor: config.color,
                    opacity: 0.9
                  }
                })
              }}
            >
              {isInitiating ? 'Connecting...' : config.label}
            </Button>
          );
        })}
      </Box>
    </Box>
  );
}

