import React, { useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import EmailIcon from '@mui/icons-material/Email'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import InfoIcon from '@mui/icons-material/Info'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import SettingsIcon from '@mui/icons-material/Settings'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Collapse,
  IconButton,
  Link,
  Paper,
  TextField,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import type { EmailProvider } from '../../types'
import { useEcosystem } from '../EcosystemProvider'
import { GameChip, GameTooltip } from '../game'
/**
 * EmailConfigSection - Agent email configuration component
 * 
 * Allows configuring an agent's email address for inbound/outbound correspondence.
 * Provides provider-agnostic email linking that ties to the ecosystem's email providers.
 */

interface EmailConfigSectionProps {
  email: string | null | undefined;
  onChange: (email: string | null) => void;
  agentName?: string;
  disabled?: boolean;
}

interface EmailProviderStatus {
  hasProviders: boolean;
  activeProviders: number;
  defaultProvider: EmailProvider | null;
  supportsInbound: boolean;
  providers: EmailProvider[];
}

export default function EmailConfigSection({
  email,
  onChange,
  agentName,
  disabled = false,
}: EmailConfigSectionProps) {
  const [showSetupInfo, setShowSetupInfo] = useState(false);
  const [emailError, setEmailError] = useState<string | null>(null);
  const navigate = useNavigate();
  const { slug } = useEcosystem();

  // Build the settings URL for email providers
  const emailSettingsUrl = `/ecosystem/${slug}/settings/email`;

  // Fetch email providers for the ecosystem using the email-providers API
  const { data: providerStatus, isLoading: providersLoading } = useQuery<EmailProviderStatus>({
    queryKey: ['email-provider-status'],
    queryFn: async () => {
      try {
        // Use the ecosystem-scoped email providers endpoint
        const response = await api.get('/api/email-providers');
        const providers: EmailProvider[] = response.data || [];
        
        const activeProviders = providers.filter(p => p.is_active);
        const defaultProvider = providers.find(p => p.is_default && p.is_active) || null;
        
        // All supported providers can handle inbound via SMTP/IMAP or webhooks
        const supportsInbound = activeProviders.some(p => 
          ['smtp', 'sendgrid', 'mailgun', 'postmark'].includes(p.provider_name)
        );
        
        return {
          hasProviders: providers.length > 0,
          activeProviders: activeProviders.length,
          defaultProvider,
          supportsInbound,
          providers,
        };
      } catch (error: any) {
        // If 404 (no providers), return empty status
        // Other errors should also return empty gracefully
        console.warn('Email provider status check failed:', error?.message || error);
        return {
          hasProviders: false,
          activeProviders: 0,
          defaultProvider: null,
          supportsInbound: false,
          providers: [],
        };
      }
    },
    staleTime: 60000, // 1 minute
    retry: 1, // Only retry once on failure
  });

  const handleEmailChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const value = event.target.value.trim();
    
    // Basic email validation
    if (value && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
      setEmailError('Please enter a valid email address');
    } else {
      setEmailError(null);
    }
    
    onChange(value || null);
  };

  const handleClearEmail = () => {
    onChange(null);
    setEmailError(null);
  };

  const isGmailAddress = email?.toLowerCase().includes('@gmail.com');
  const hasActiveProviders = providerStatus?.activeProviders && providerStatus.activeProviders > 0;

  return (
    <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
        <Box sx={{ width: 4, height: 24, bgcolor: 'success.main', borderRadius: 1 }} />
        <EmailIcon color="action" />
        <Typography variant="h6">
          Email Configuration
        </Typography>
        <GameTooltip title="Configure an email address for this agent to send and receive emails">
          <IconButton size="small">
            <InfoIcon fontSize="small" />
          </IconButton>
        </GameTooltip>
        {email && !emailError && (
          <GameChip 
            label="Configured" 
            size="small" 
            color="success" 
            icon={<CheckCircleIcon />}
          />
        )}
      </Box>
      
      <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
        Assign an email address to enable this agent to send and receive emails
      </Typography>

      {/* Email Provider Status */}
      {providersLoading ? (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
          <CircularProgress size={16} />
          <Typography variant="body2" color="text.secondary">
            Checking email provider status...
          </Typography>
        </Box>
      ) : !hasActiveProviders ? (
        <Alert 
          severity="warning" 
          sx={{ mb: 2 }}
          action={
            <Button 
              color="inherit" 
              size="small"
              endIcon={<OpenInNewIcon />}
              onClick={() => navigate(emailSettingsUrl)}
            >
              Configure
            </Button>
          }
        >
          <Typography variant="body2">
            <strong>No email providers configured.</strong> Email functionality requires at least one active email provider.
          </Typography>
        </Alert>
      ) : (
        <Alert severity="info" sx={{ mb: 2 }}>
          <Typography variant="body2">
            <strong>{providerStatus?.activeProviders} email provider(s) active.</strong>{' '}
            {providerStatus?.defaultProvider && (
              <>Default: {providerStatus.defaultProvider.provider_name.toUpperCase()}</>
            )}
          </Typography>
        </Alert>
      )}

      {/* Email Input */}
      <TextField
        fullWidth
        label="Agent Email Address"
        value={email || ''}
        onChange={handleEmailChange}
        disabled={disabled}
        error={!!emailError}
        helperText={emailError || 'Enter the email address this agent will use for correspondence'}
        placeholder="agent@example.com"
        InputProps={{
          startAdornment: <EmailIcon sx={{ mr: 1, color: 'action.active' }} />,
          endAdornment: email && (
            <Button 
              size="small" 
              onClick={handleClearEmail}
              disabled={disabled}
            >
              Clear
            </Button>
          ),
        }}
        sx={{ mb: 2 }}
      />

      {/* Gmail-specific guidance */}
      {isGmailAddress && (
        <Alert 
          severity="info" 
          sx={{ mb: 2 }}
          icon={<EmailIcon />}
        >
          <Typography variant="body2" sx={{ fontWeight: 'bold', mb: 1 }}>
            Gmail Address Detected
          </Typography>
          <Typography variant="body2">
            To use Gmail for agent emails, configure the SMTP provider with Gmail credentials:
          </Typography>
          <Box component="ul" sx={{ mt: 1, mb: 0, pl: 2 }}>
            <Typography component="li" variant="body2">
              SMTP Host: <code>smtp.gmail.com</code>
            </Typography>
            <Typography component="li" variant="body2">
              SMTP Port: <code>587</code> (TLS) or <code>465</code> (SSL)
            </Typography>
            <Typography component="li" variant="body2">
              Use an <Link href="https://support.google.com/accounts/answer/185833" target="_blank" rel="noopener">App Password</Link> instead of your regular password
            </Typography>
          </Box>
        </Alert>
      )}

      {/* Setup Information Toggle */}
      <Button
        variant="text"
        size="small"
        onClick={() => setShowSetupInfo(!showSetupInfo)}
        endIcon={showSetupInfo ? <ExpandLessIcon /> : <ExpandMoreIcon />}
        sx={{ mb: 1 }}
      >
        {showSetupInfo ? 'Hide' : 'Show'} How Email Works
      </Button>

      <Collapse in={showSetupInfo}>
        <Paper variant="outlined" sx={{ p: 2, bgcolor: 'background.default' }}>
          <Typography variant="subtitle2" gutterBottom>
            How Agent Email Works
          </Typography>
          
          <Typography variant="body2" sx={{ mb: 2 }}>
            When you assign an email address to an agent:
          </Typography>
          
          <Box component="ol" sx={{ pl: 2, m: 0 }}>
            <Typography component="li" variant="body2" sx={{ mb: 1 }}>
              <strong>Outbound Email:</strong> The agent can send emails using the ecosystem's configured email provider. 
              The "From" address will be the agent's email.
            </Typography>
            <Typography component="li" variant="body2" sx={{ mb: 1 }}>
              <strong>Inbound Email:</strong> Emails sent to the agent's address are routed to the agent via webhooks or IMAP polling. 
              The agent processes the email and can respond automatically.
            </Typography>
            <Typography component="li" variant="body2" sx={{ mb: 1 }}>
              <strong>Conversation Threading:</strong> Email threads are tracked using standard email headers (In-Reply-To, References).
              This creates a continuous conversation experience.
            </Typography>
          </Box>

          <Typography variant="subtitle2" sx={{ mt: 2, mb: 1 }}>
            Supported Email Providers
          </Typography>
          
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
            <GameChip label="SMTP/Gmail" size="small" variant="outlined" />
            <GameChip label="SendGrid" size="small" variant="outlined" />
            <GameChip label="Mailgun" size="small" variant="outlined" />
            <GameChip label="Postmark" size="small" variant="outlined" />
            <GameChip label="AWS SES" size="small" variant="outlined" />
          </Box>

          <Box sx={{ mt: 2 }}>
            <Button
              variant="outlined"
              size="small"
              startIcon={<SettingsIcon />}
              onClick={() => navigate(emailSettingsUrl)}
            >
              Configure Email Providers
            </Button>
          </Box>
        </Paper>
      </Collapse>

      {/* Email configuration tips */}
      {email && !emailError && hasActiveProviders && (
        <Alert severity="success" sx={{ mt: 2 }}>
          <Typography variant="body2">
            <strong>Email configured!</strong> This agent can now send and receive emails at <code>{email}</code>
          </Typography>
        </Alert>
      )}
    </Paper>
  );
}
