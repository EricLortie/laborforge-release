import React, { useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import LinkIcon from '@mui/icons-material/Link'
import DisconnectIcon from '@mui/icons-material/Logout'
import RefreshIcon from '@mui/icons-material/Refresh'
import SendIcon from '@mui/icons-material/Send'
import DefaultIcon from '@mui/icons-material/Star'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  Grid,
  InputLabel,
  LinearProgress,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { GameDialog } from '../game'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import type { EmailProvider, EmailProviderCreate, EmailProviderUpdate, TestEmailRequest } from '../../types'
import { ProviderCard } from '../card/ProviderCard'
import { useEcosystem } from '../EcosystemProvider'
import { getIntegrationReadiness, IntegrationSurfaceHeader } from './IntegrationContract'


export default function EmailProvidersTab() {
  const { slug } = useEcosystem();
  const oauthProviderNames = new Set(['google_mail', 'microsoft_mail']);
  const [openDialog, setOpenDialog] = useState(false);
  const [openTestDialog, setOpenTestDialog] = useState(false);
  const [selectedProvider, setSelectedProvider] = useState<EmailProvider | null>(null);
  const [editingProvider, setEditingProvider] = useState<EmailProvider | null>(null);
  const [formData, setFormData] = useState<EmailProviderCreate>({
    provider_name: 'smtp',
    provider_config: {},
    is_default: false,
    is_active: true,
    daily_limit: null,
    supports_inbound: false,
    inbound_config: null
  });
  const [testEmail, setTestEmail] = useState<TestEmailRequest>({
    to_email: '',
    subject: 'LaborForge Test Email',
    message: 'This is a test email from LaborForge.'
  });

  const queryClient = useQueryClient();

  // Fetch email providers
  const { data: providers, isLoading, error } = useQuery({
    queryKey: ['email-providers'],
    queryFn: async () => {
      const response = await api.get('/api/email-providers');
      return response.data;
    }
  });

  // Create/Update provider mutation
  const saveProviderMutation = useMutation({
    mutationFn: async (data: EmailProviderCreate | EmailProviderUpdate) => {
      if (editingProvider) {
        return api.put(`/api/email-providers/${editingProvider.id}`, data);
      } else {
        return api.post('/api/email-providers', data);
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['email-providers'] });
      handleCloseDialog();
    }
  });

  // Delete provider mutation
  const deleteProviderMutation = useMutation({
    mutationFn: async (id: number) => {
      return api.delete(`/api/email-providers/${id}`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['email-providers'] });
    }
  });

  // Set default provider mutation
  const setDefaultMutation = useMutation({
    mutationFn: async (id: number) => {
      return api.put(`/api/email-providers/${id}/default`, {});
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['email-providers'] });
    }
  });

  // Test email mutation
  const testEmailMutation = useMutation({
    mutationFn: async (data: { provider_id: number; test_request: TestEmailRequest }) => {
      return api.post(`/api/email-providers/${data.provider_id}/test`, data.test_request);
    },
    onSuccess: () => {
      setOpenTestDialog(false);
      setTestEmail({
        to_email: '',
        subject: 'LaborForge Test Email',
        message: 'This is a test email from LaborForge.'
      });
    }
  });

  const connectMutation = useMutation({
    mutationFn: async (provider: EmailProvider) => {
      const redirectUri = `${window.location.origin}/oauth/integration/callback?provider_type=email&provider_id=${provider.id}&ecosystem_slug=${slug}`;
      const response = await api.get(`/api/email-providers/${provider.id}/oauth/url`, {
        params: { redirect_uri: redirectUri }
      });
      return response.data as { authorization_url: string };
    },
    onSuccess: (data) => {
      window.location.href = data.authorization_url;
    }
  });

  const refreshMutation = useMutation({
    mutationFn: async (providerId: number) => api.post(`/api/email-providers/${providerId}/oauth/refresh`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['email-providers'] });
    }
  });

  const disconnectMutation = useMutation({
    mutationFn: async (providerId: number) => api.delete(`/api/email-providers/${providerId}/oauth`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['email-providers'] });
    }
  });

  const handleOpenDialog = (provider?: EmailProvider) => {
    if (provider) {
      setEditingProvider(provider);
      setFormData({
        provider_name: provider.provider_name,
        provider_config: provider.provider_config,
        is_default: provider.is_default,
        is_active: provider.is_active,
        daily_limit: provider.daily_limit,
        supports_inbound: provider.supports_inbound || false,
        inbound_config: provider.inbound_config || null
      });
    } else {
      setEditingProvider(null);
      setFormData({
        provider_name: 'smtp',
        provider_config: {},
        is_default: false,
        is_active: true,
        daily_limit: null,
        supports_inbound: false,
        inbound_config: null
      });
    }
    setOpenDialog(true);
  };

  const handleCloseDialog = () => {
    setOpenDialog(false);
    setEditingProvider(null);
    setFormData({
      provider_name: 'smtp',
      provider_config: {},
      is_default: false,
      is_active: true,
      daily_limit: null,
      supports_inbound: false,
      inbound_config: null
    });
  };

  const handleSubmit = () => {
    saveProviderMutation.mutate(formData);
  };

  const handleDelete = (id: number) => {
    if (window.confirm('Are you sure you want to delete this email provider?')) {
      deleteProviderMutation.mutate(id);
    }
  };

  const handleSetDefault = (id: number) => {
    setDefaultMutation.mutate(id);
  };

  const handleOpenTestDialog = (provider: EmailProvider) => {
    setSelectedProvider(provider);
    setOpenTestDialog(true);
  };

  const handleTestEmail = () => {
    if (selectedProvider) {
      testEmailMutation.mutate({
        provider_id: selectedProvider.id,
        test_request: testEmail
      });
    }
  };

  const getProviderConfigFields = (providerName: string) => {
    switch (providerName) {
      case 'smtp':
        return (
          <>
            <TextField
              fullWidth
              label="SMTP Host"
              value={formData.provider_config.smtp_host || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, smtp_host: e.target.value }
              })}
              margin="normal"
              placeholder="smtp.gmail.com"
              required
            />
            <TextField
              fullWidth
              label="SMTP Port"
              type="number"
              value={formData.provider_config.smtp_port || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, smtp_port: parseInt(e.target.value) || 587 }
              })}
              margin="normal"
              placeholder="587"
              required
            />
            <TextField
              fullWidth
              label="Username (optional)"
              value={formData.provider_config.smtp_user || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, smtp_user: e.target.value }
              })}
              margin="normal"
            />
            <TextField
              fullWidth
              label="Password (optional)"
              type="password"
              value={formData.provider_config.smtp_password || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, smtp_password: e.target.value }
              })}
              margin="normal"
            />
            <TextField
              fullWidth
              label="From Address"
              value={formData.provider_config.from_address || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, from_address: e.target.value }
              })}
              margin="normal"
              placeholder="no-reply@example.com"
              required
            />
            <TextField
              fullWidth
              label="From Name (optional)"
              value={formData.provider_config.from_name || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, from_name: e.target.value }
              })}
              margin="normal"
              placeholder="LaborForge"
            />
            <Box sx={{ mt: 2 }}>
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.provider_config.use_tls || false}
                    onChange={(e) => setFormData({
                      ...formData,
                      provider_config: { ...formData.provider_config, use_tls: e.target.checked }
                    })}
                  />
                }
                label="Use TLS (recommended for port 587)"
              />
            </Box>
            <Box sx={{ mt: 1 }}>
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.provider_config.use_ssl || false}
                    onChange={(e) => setFormData({
                      ...formData,
                      provider_config: { ...formData.provider_config, use_ssl: e.target.checked }
                    })}
                  />
                }
                label="Use SSL (recommended for port 465)"
              />
            </Box>
          </>
        );
      
      case 'sendgrid':
        return (
          <>
            <TextField
              fullWidth
              label="SendGrid API Key"
              type="password"
              value={formData.provider_config.sendgrid_api_key || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, sendgrid_api_key: e.target.value }
              })}
              margin="normal"
              placeholder="SG...."
              required
            />
            <TextField
              fullWidth
              label="From Address"
              value={formData.provider_config.from_address || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, from_address: e.target.value }
              })}
              margin="normal"
              placeholder="no-reply@example.com"
              required
            />
            <TextField
              fullWidth
              label="From Name (optional)"
              value={formData.provider_config.from_name || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, from_name: e.target.value }
              })}
              margin="normal"
              placeholder="LaborForge"
            />
          </>
        );
      
      case 'aws_ses':
        return (
          <>
            <TextField
              fullWidth
              label="AWS Region"
              value={formData.provider_config.aws_region || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, aws_region: e.target.value }
              })}
              margin="normal"
              placeholder="us-east-1"
              required
            />
            <TextField
              fullWidth
              label="AWS Access Key"
              value={formData.provider_config.aws_access_key || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, aws_access_key: e.target.value }
              })}
              margin="normal"
              required
            />
            <TextField
              fullWidth
              label="AWS Secret Key"
              type="password"
              value={formData.provider_config.aws_secret_key || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, aws_secret_key: e.target.value }
              })}
              margin="normal"
              required
            />
            <TextField
              fullWidth
              label="From Address"
              value={formData.provider_config.from_address || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, from_address: e.target.value }
              })}
              margin="normal"
              placeholder="no-reply@example.com"
              required
            />
          </>
        );
      
      case 'mailgun':
        return (
          <>
            <TextField
              fullWidth
              label="Mailgun API Key"
              type="password"
              value={formData.provider_config.mailgun_api_key || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, mailgun_api_key: e.target.value }
              })}
              margin="normal"
              required
            />
            <TextField
              fullWidth
              label="Mailgun Domain"
              value={formData.provider_config.mailgun_domain || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, mailgun_domain: e.target.value }
              })}
              margin="normal"
              placeholder="mg.example.com"
              required
            />
            <TextField
              fullWidth
              label="From Address"
              value={formData.provider_config.from_address || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, from_address: e.target.value }
              })}
              margin="normal"
              placeholder="no-reply@example.com"
              required
            />
          </>
        );

      case 'google_mail':
      case 'microsoft_mail':
        return (
          <>
            <Alert severity="info" sx={{ mt: 1, mb: 2 }}>
              Save this provider record, then use the Connect action to complete OAuth.
            </Alert>
            <TextField
              fullWidth
              label="From Name (optional)"
              value={formData.provider_config.from_name || ''}
              onChange={(e) => setFormData({
                ...formData,
                provider_config: { ...formData.provider_config, from_name: e.target.value }
              })}
              margin="normal"
              placeholder="LaborForge"
            />
            <TextField
              fullWidth
              label="Polling Interval (seconds)"
              type="number"
              value={formData.inbound_config?.polling_interval || 60}
              onChange={(e) => setFormData({
                ...formData,
                inbound_config: {
                  ...(formData.inbound_config || {}),
                  method: 'api_poll',
                  polling_interval: parseInt(e.target.value, 10) || 60
                }
              })}
              margin="normal"
              helperText="How often LaborForge should poll the connected inbox"
            />
          </>
        );
      
      default:
        return null;
    }
  };

  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '50vh' }}>
        <CircularProgress />
      </Box>
    );
  }

  if (error) {
    return (
      <Alert severity="error">
        Failed to load email providers: {(error as Error).message}
      </Alert>
    );
  }

  const watchSummary = {
    total: (providers || []).filter((provider: EmailProvider) => Boolean(provider.watch_id)).length,
    watching: (providers || []).filter((provider: EmailProvider) => provider.watch_status === 'watching').length,
    degraded: (providers || []).filter((provider: EmailProvider) => provider.watch_status === 'degraded').length,
    paused: (providers || []).filter((provider: EmailProvider) => provider.watch_status === 'paused').length,
    push: (providers || []).filter((provider: EmailProvider) => provider.watch_mode === 'push').length,
    poll: (providers || []).filter((provider: EmailProvider) => provider.watch_mode === 'poll').length,
    hybrid: (providers || []).filter((provider: EmailProvider) => provider.watch_mode === 'hybrid').length,
  };

  return (
    <Box>
      <IntegrationSurfaceHeader
        title="Email Providers"
        description="Email delivery providers for outbound messages, notifications, and mailbox-compatible agent communication."
        readiness={getIntegrationReadiness({
          catalogCount: 6,
          configuredCount: providers?.length ?? 0,
          connectedCount: (providers || []).filter((provider: EmailProvider) => {
            const isOAuthProvider = oauthProviderNames.has(provider.provider_name);
            return isOAuthProvider ? provider.oauth_status === 'authenticated' : provider.is_active;
          }).length,
          degradedCount: watchSummary.degraded,
        })}
        lifecycle={{
          catalogCount: 6,
          configuredCount: providers?.length ?? 0,
          connectedCount: (providers || []).filter((provider: EmailProvider) => {
            const isOAuthProvider = oauthProviderNames.has(provider.provider_name);
            return isOAuthProvider ? provider.oauth_status === 'authenticated' : provider.is_active;
          }).length,
          degradedCount: watchSummary.degraded,
        }}
        connectionModel="Create a provider record, then configure credentials or complete OAuth. Inbound automation runs through a durable mailbox watch with poll or hybrid transport."
        verificationModel="Treat outbound as verified after test send, and inbound as operational only when the mailbox watch is healthy."
        agentHandoff="After provider setup, assign mailboxes and permissions to agents in the agent integrations flow."
        warning={watchSummary.degraded > 0 ? 'One or more mailbox watches are degraded. Review watch status before relying on autonomous inbox processing.' : 'SMTP remains the generic compatibility path. Google Mail and Microsoft Mail use first-class provider OAuth records.'}
        watchSummary={watchSummary}
        hubPath={`/ecosystem/${slug}/settings/integrations`}
        agentsPath={`/ecosystem/${slug}/agents`}
      />
      <Typography variant="h5" gutterBottom>
        Email Provider Configuration
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
        Configure email providers for notifications, reports, and agent communications.
      </Typography>

      {/* Add Provider Button */}
      <Box sx={{ mb: 3 }}>
        <Button
          variant="contained"
          startIcon={<AddIcon />}
          onClick={() => handleOpenDialog()}
        >
          Add Email Provider
        </Button>
      </Box>

      {/* Providers List */}
      <Grid container spacing={3}>
        {providers?.map((provider: EmailProvider) => {
          const isOAuthProvider = oauthProviderNames.has(provider.provider_name);
          const oauthConnected = provider.oauth_status === 'authenticated';

          // Build info fields
          const infoFields = [
            {
              label: 'From Address',
              value: provider.provider_config.from_address || provider.display_name || 'Not configured',
              monospace: true
            }
          ];

          // Add daily limit info if applicable
          if (provider.daily_limit) {
            infoFields.push({
              label: 'Daily Usage',
              value: `${provider.daily_sent_count} / ${provider.daily_limit}`
            });
          } else {
            infoFields.push({
              label: 'Daily Limit',
              value: 'Unlimited'
            });
          }

          // Add host/port if SMTP
          if (provider.provider_name === 'smtp' && provider.provider_config.smtp_host) {
            infoFields.push({
              label: 'Host',
              value: provider.provider_config.smtp_host
            });
            if (provider.provider_config.smtp_port) {
              infoFields.push({
                label: 'Port',
                value: String(provider.provider_config.smtp_port)
              });
            }
          }

          // Add supports_inbound info
          if (provider.supports_inbound) {
            infoFields.push({
              label: 'Inbound',
              value: provider.inbound_config?.method === 'api_poll' ? 'API Polling' : 'Enabled'
            });
          }

          if (isOAuthProvider) {
            infoFields.push({
              label: 'OAuth',
              value: provider.oauth_status || 'needs_auth'
            });
          }

          if (provider.watch_id) {
            infoFields.push({
              label: 'Watch',
              value: provider.watch_status || 'configured'
            });
            infoFields.push({
              label: 'Watch Mode',
              value: provider.watch_mode || 'poll'
            });
          }

          if (provider.watch_last_event_at) {
            infoFields.push({
              label: 'Last Event',
              value: new Date(provider.watch_last_event_at).toLocaleString()
            });
          }

          if (provider.watch_last_polled_at) {
            infoFields.push({
              label: 'Last Poll',
              value: new Date(provider.watch_last_polled_at).toLocaleString()
            });
          }

          if (provider.connected_account_id) {
            infoFields.push({
              label: 'Connected Account',
              value: String(provider.connected_account_id),
              monospace: true
            });
          }

          return (
            <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={provider.id}>
              <ProviderCard
                name={provider.display_name || `${provider.provider_name.charAt(0).toUpperCase() + provider.provider_name.slice(1)} Provider`}
                icon={provider.is_default ? <DefaultIcon sx={{ color: 'warning.main' }} /> : undefined}
                leftBadges={[
                  ...(provider.is_default ? [{
                    label: 'Default',
                    color: 'primary' as const,
                    variant: 'filled' as const
                  }] : []),
                  {
                    label: provider.is_active ? 'Active' : 'Inactive',
                    color: provider.is_active ? ('success' as const) : ('default' as const),
                    variant: 'filled' as const
                  },
                  ...(provider.supports_inbound ? [{
                    label: 'Inbound',
                    color: 'info' as const,
                    variant: 'outlined' as const
                  }] : []),
                  ...(provider.watch_id ? [{
                    label: provider.watch_status || 'configured',
                    color: provider.watch_status === 'watching'
                      ? ('success' as const)
                      : provider.watch_status === 'degraded'
                        ? ('warning' as const)
                        : ('default' as const),
                    variant: 'outlined' as const
                  }] : [])
                ]}
                rightBadges={[
                  ...(isOAuthProvider ? [{
                    label: provider.oauth_status || 'needs_auth',
                    color: oauthConnected ? ('success' as const) : ('warning' as const),
                    variant: 'outlined' as const
                  }] : []),
                  {
                    label: provider.provider_name.toUpperCase(),
                    variant: 'outlined' as const
                  },
                  ...(provider.watch_mode ? [{
                    label: provider.watch_mode.toUpperCase(),
                    variant: 'outlined' as const
                  }
                  ] : [])
                ]}
                infoFields={infoFields}
                actions={[
                  {
                    label: 'Test',
                    icon: <SendIcon />,
                    onClick: () => handleOpenTestDialog(provider),
                    variant: 'outlined',
                    color: 'info',
                    disabled: isOAuthProvider && !oauthConnected
                  },
                  ...(isOAuthProvider ? [{
                    label: 'Connect',
                    icon: <LinkIcon />,
                    onClick: () => connectMutation.mutate(provider),
                    variant: 'outlined' as const,
                    color: 'primary' as const,
                    disabled: oauthConnected
                  }, {
                    label: 'Refresh',
                    icon: <RefreshIcon />,
                    onClick: () => refreshMutation.mutate(provider.id),
                    variant: 'outlined' as const,
                    disabled: !oauthConnected
                  }, {
                    label: 'Disconnect',
                    icon: <DisconnectIcon />,
                    onClick: () => disconnectMutation.mutate(provider.id),
                    variant: 'outlined' as const,
                    color: 'warning' as const,
                    disabled: !oauthConnected
                  },
                  ] : []),
                  {
                    label: 'Edit',
                    icon: <EditIcon />,
                    onClick: () => handleOpenDialog(provider),
                    variant: 'outlined'
                  },
                  {
                    label: 'Delete',
                    icon: <DeleteIcon />,
                    onClick: () => handleDelete(provider.id),
                    variant: 'outlined',
                    color: 'error'
                  },
                  ...(!provider.is_default ? [{
                    label: 'Set Default',
                    icon: <DefaultIcon />,
                    onClick: () => handleSetDefault(provider.id),
                    variant: 'outlined',
                    color: 'primary' as const
                  }] : [])
                ]}
                children={
                  provider.daily_limit ? (
                    <Box sx={{ mb: 2 }}>
                      <LinearProgress 
                        variant="determinate" 
                        value={(provider.daily_sent_count / provider.daily_limit) * 100}
                        color={provider.daily_sent_count >= provider.daily_limit * 0.9 ? 'warning' : 'primary'}
                        sx={{ mt: 1 }}
                      />
                    </Box>
                  ) : undefined
                }
              />
            </Grid>
          );
        })}
      </Grid>

      {providers?.length === 0 && (
        <Alert severity="info" sx={{ mt: 2 }}>
          No email providers configured. Add one to enable email notifications.
        </Alert>
      )}

      {/* Add/Edit Provider Dialog */}
      <GameDialog compat open={openDialog} onClose={handleCloseDialog} maxWidth="sm" fullWidth>
        <DialogTitle>
          {editingProvider ? 'Edit Email Provider' : 'Add Email Provider'}
        </DialogTitle>
        <DialogContent>
          <FormControl fullWidth margin="normal">
            <InputLabel>Provider Type</InputLabel>
            <Select
              value={formData.provider_name}
              onChange={(e) => setFormData({
                ...formData,
                provider_name: e.target.value,
                provider_config: {},
                supports_inbound: ['google_mail', 'microsoft_mail'].includes(String(e.target.value)),
                inbound_config: ['google_mail', 'microsoft_mail'].includes(String(e.target.value))
                  ? { method: 'api_poll', polling_interval: 60 }
                  : null
              })}
            >
              <MenuItem value="smtp">SMTP (Generic)</MenuItem>
              <MenuItem value="google_mail">Google Mail (OAuth)</MenuItem>
              <MenuItem value="microsoft_mail">Microsoft Mail (OAuth)</MenuItem>
              <MenuItem value="sendgrid">SendGrid</MenuItem>
              <MenuItem value="aws_ses">AWS SES</MenuItem>
              <MenuItem value="mailgun">Mailgun</MenuItem>
            </Select>
          </FormControl>

          {getProviderConfigFields(formData.provider_name)}

          <TextField
            fullWidth
            label="Daily Sending Limit (optional)"
            type="number"
            value={formData.daily_limit || ''}
            onChange={(e) => setFormData({
              ...formData,
              daily_limit: e.target.value ? parseInt(e.target.value) : null
            })}
            margin="normal"
            placeholder="Leave empty for unlimited"
            helperText="Maximum emails this provider can send per day"
          />

          <Box sx={{ mt: 2 }}>
            <FormControlLabel
              control={
                <Switch
                  checked={formData.is_default}
                  onChange={(e) => setFormData({
                    ...formData,
                    is_default: e.target.checked
                  })}
                />
              }
              label="Set as default provider"
            />
          </Box>

          <Box sx={{ mt: 1 }}>
            <FormControlLabel
              control={
                <Switch
                  checked={formData.is_active}
                  onChange={(e) => setFormData({
                    ...formData,
                    is_active: e.target.checked
                  })}
                />
              }
              label="Active"
            />
          </Box>

          {/* Inbound Email Configuration */}
          <Box sx={{ mt: 3, pt: 2, borderTop: 1, borderColor: 'divider' }}>
            <Typography variant="subtitle2" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              Inbound Email (Receiving)
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              Enable this provider to receive emails for agents. SMTP uses IMAP polling, webhook providers push inbound messages, and OAuth mail providers use API polling.
            </Typography>
            
            <FormControlLabel
              control={
                <Switch
                  checked={formData.supports_inbound || false}
                  onChange={(e) => setFormData({
                    ...formData,
                    supports_inbound: e.target.checked,
                    inbound_config: e.target.checked ? {
                      method: formData.provider_name === 'smtp'
                        ? 'imap'
                        : ['google_mail', 'microsoft_mail'].includes(formData.provider_name)
                          ? 'api_poll'
                          : 'webhook',
                      ...(formData.inbound_config || {})
                    } : null
                  })}
                />
              }
              label="Enable inbound email"
            />

            {formData.supports_inbound && formData.provider_name === 'smtp' && (
              <Box sx={{ mt: 2, ml: 4 }}>
                <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1 }}>
                  IMAP Configuration (for receiving emails)
                </Typography>
                <TextField
                  fullWidth
                  size="small"
                  label="IMAP Host"
                  value={formData.inbound_config?.imap_host || ''}
                  onChange={(e) => setFormData({
                    ...formData,
                    inbound_config: {
                      ...formData.inbound_config,
                      method: 'imap',
                      imap_host: e.target.value
                    }
                  })}
                  margin="dense"
                  placeholder="imap.gmail.com"
                />
                <TextField
                  fullWidth
                  size="small"
                  label="IMAP Port"
                  type="number"
                  value={formData.inbound_config?.imap_port || 993}
                  onChange={(e) => setFormData({
                    ...formData,
                    inbound_config: {
                      ...formData.inbound_config,
                      method: 'imap',
                      imap_port: parseInt(e.target.value) || 993
                    }
                  })}
                  margin="dense"
                />
                <TextField
                  fullWidth
                  size="small"
                  label="IMAP Username"
                  value={formData.inbound_config?.imap_username || ''}
                  onChange={(e) => setFormData({
                    ...formData,
                    inbound_config: {
                      ...formData.inbound_config,
                      method: 'imap',
                      imap_username: e.target.value
                    }
                  })}
                  margin="dense"
                  placeholder="your-email@gmail.com"
                />
                <TextField
                  fullWidth
                  size="small"
                  label="IMAP Password"
                  type="password"
                  value={formData.inbound_config?.imap_password || ''}
                  onChange={(e) => setFormData({
                    ...formData,
                    inbound_config: {
                      ...formData.inbound_config,
                      method: 'imap',
                      imap_password: e.target.value
                    }
                  })}
                  margin="dense"
                  helperText="For Gmail, use an App Password"
                />
                <TextField
                  fullWidth
                  size="small"
                  label="Polling Interval (seconds)"
                  type="number"
                  value={formData.inbound_config?.polling_interval || 60}
                  onChange={(e) => setFormData({
                    ...formData,
                    inbound_config: {
                      ...formData.inbound_config,
                      method: 'imap',
                      polling_interval: parseInt(e.target.value) || 60
                    }
                  })}
                  margin="dense"
                  helperText="How often to check for new emails"
                />
              </Box>
            )}

            {formData.supports_inbound && !['smtp', 'google_mail', 'microsoft_mail'].includes(formData.provider_name) && (
              <Alert severity="info" sx={{ mt: 2, ml: 4 }}>
                <Typography variant="body2">
                  <strong>Webhook URL:</strong> Configure your {formData.provider_name.toUpperCase()} account to send inbound emails to:<br />
                  <code>/api/webhooks/email/{"<ecosystem_id>"}/{formData.provider_name}</code>
                </Typography>
              </Alert>
            )}

            {formData.supports_inbound && ['google_mail', 'microsoft_mail'].includes(formData.provider_name) && (
              <Alert severity="info" sx={{ mt: 2, ml: 4 }}>
                <Typography variant="body2">
                  This provider uses OAuth-backed inbox polling after you save it and complete the connect flow.
                </Typography>
              </Alert>
            )}
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseDialog}>Cancel</Button>
          <Button 
            onClick={handleSubmit} 
            variant="contained"
            disabled={saveProviderMutation.isPending}
          >
            {saveProviderMutation.isPending ? <CircularProgress size={20} /> : 'Save'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Test Email Dialog */}
      <GameDialog compat open={openTestDialog} onClose={() => setOpenTestDialog(false)} maxWidth="sm" fullWidth>
        <DialogTitle>
          Send Test Email
        </DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Send a test email using {selectedProvider?.provider_name.toUpperCase()} to verify configuration.
          </Typography>
          
          {testEmailMutation.isSuccess && (
            <Alert severity="success" sx={{ mb: 2 }} icon={<CheckCircleIcon />}>
              Test email sent successfully!
            </Alert>
          )}
          
          {testEmailMutation.isError && (
            <Alert severity="error" sx={{ mb: 2 }} icon={<WarningIcon />}>
              Failed to send test email: {(testEmailMutation.error as Error).message}
            </Alert>
          )}
          
          <TextField
            fullWidth
            label="To Email Address"
            value={testEmail.to_email}
            onChange={(e) => setTestEmail({ ...testEmail, to_email: e.target.value })}
            margin="normal"
            required
            placeholder="your@email.com"
          />
          <TextField
            fullWidth
            label="Subject"
            value={testEmail.subject}
            onChange={(e) => setTestEmail({ ...testEmail, subject: e.target.value })}
            margin="normal"
          />
          <TextField
            fullWidth
            label="Message"
            value={testEmail.message}
            onChange={(e) => setTestEmail({ ...testEmail, message: e.target.value })}
            margin="normal"
            multiline
            rows={4}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpenTestDialog(false)}>Cancel</Button>
          <Button 
            onClick={handleTestEmail} 
            variant="contained"
            startIcon={<SendIcon />}
            disabled={!testEmail.to_email || testEmailMutation.isPending}
          >
            {testEmailMutation.isPending ? <CircularProgress size={20} /> : 'Send Test'}
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}

