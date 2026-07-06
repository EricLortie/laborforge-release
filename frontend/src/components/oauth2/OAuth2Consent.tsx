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
  Checkbox,
  CircularProgress,
  Divider,
  FormControl,
  FormControlLabel,
  FormGroup,
  FormLabel,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Paper,
  Switch,
  Typography
} from '@mui/material'
import { OAuth2ClientResponse, OAuth2UserInfo } from '../../types'
import { GameChip } from '../game'

interface OAuth2ConsentProps {
  client: OAuth2ClientResponse;
  user: OAuth2UserInfo;
  requestedScopes: string[];
  onConsent: (grantedScopes: string[], rememberConsent: boolean) => void;
  onDeny: () => void;
}

const SCOPE_DESCRIPTIONS: Record<string, { title: string; description: string; required?: boolean }> = {
  'read': {
    title: 'Read Access',
    description: 'Read your account information, documents, and other data',
    required: true
  },
  'write': {
    title: 'Write Access',
    description: 'Create, modify, and delete your data and settings',
    required: true
  },
  'ecosystem': {
    title: 'Ecosystem Access',
    description: 'Access ecosystem-specific data and configuration',
    required: false
  },
  'admin': {
    title: 'Administrative Access',
    description: 'Full administrative access to system settings and user management',
    required: false
  }
};

export const OAuth2Consent: React.FC<OAuth2ConsentProps> = ({
  client,
  user,
  requestedScopes,
  onConsent,
  onDeny
}) => {
  const [grantedScopes, setGrantedScopes] = useState<string[]>([]);
  const [rememberConsent, setRememberConsent] = useState(false);
  const [processing, setProcessing] = useState(false);

  useEffect(() => {
    // Initialize with required scopes
    const requiredScopes = requestedScopes.filter(scope => 
      SCOPE_DESCRIPTIONS[scope]?.required
    );
    setGrantedScopes(requiredScopes);
  }, [requestedScopes]);

  const handleScopeToggle = (scope: string) => {
    const isRequired = SCOPE_DESCRIPTIONS[scope]?.required;
    if (isRequired) return; // Don't allow toggling required scopes

    setGrantedScopes(prev => 
      prev.includes(scope)
        ? prev.filter(s => s !== scope)
        : [...prev, scope]
    );
  };

  const handleConsent = async () => {
    setProcessing(true);
    try {
      await onConsent(grantedScopes, rememberConsent);
    } finally {
      setProcessing(false);
    }
  };

  const handleDeny = () => {
    onDeny();
  };

  const canProceed = grantedScopes.length > 0;

  return (
    <Box maxWidth="700px" mx="auto" mt={4}>
      <Card>
        <CardHeader
          avatar={<SecurityIcon color="primary" />}
          title="Grant Application Access"
          subheader={`${client.name} is requesting access to your LaborForge account`}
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
                <Typography variant="body2">
                  <strong>Redirect URIs:</strong> {client.redirect_uris.length} configured
                </Typography>
              </Box>
            </Paper>

            {/* User Information */}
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

            {/* Scope Selection */}
            <Paper variant="outlined" sx={{ p: 2 }}>
              <Typography variant="h6" gutterBottom>
                Permissions Requested
              </Typography>
              <Typography variant="body2" color="text.secondary" paragraph>
                The application is requesting the following permissions. You can choose which ones to grant:
              </Typography>
              
              <FormControl component="fieldset" fullWidth>
                <FormGroup>
                  {requestedScopes.map((scope) => {
                    const scopeInfo = SCOPE_DESCRIPTIONS[scope];
                    const isRequired = scopeInfo?.required || false;
                    const isGranted = grantedScopes.includes(scope);
                    
                    return (
                      <FormControlLabel
                        key={scope}
                        control={
                          <Checkbox
                            checked={isGranted}
                            onChange={() => handleScopeToggle(scope)}
                            disabled={isRequired}
                            color="primary"
                          />
                        }
                        label={
                          <Box>
                            <Box display="flex" alignItems="center" gap={1}>
                              <Typography variant="body1" fontWeight="medium">
                                {scopeInfo?.title || scope}
                              </Typography>
                              {isRequired && (
                                <GameChip
                                  label="Required"
                                  size="small"
                                  color="primary"
                                  variant="outlined"
                                />
                              )}
                            </Box>
                            <Typography variant="body2" color="text.secondary">
                              {scopeInfo?.description || 'Access to application resources'}
                            </Typography>
                          </Box>
                        }
                      />
                    );
                  })}
                </FormGroup>
              </FormControl>
            </Paper>

            {/* Remember Consent */}
            <Paper variant="outlined" sx={{ p: 2 }}>
              <Box display="flex" alignItems="center" justifyContent="space-between">
                <Box>
                  <Typography variant="body1" fontWeight="medium">
                    Remember this decision
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    Don't ask for consent again for this application
                  </Typography>
                </Box>
                <Switch
                  checked={rememberConsent}
                  onChange={(e) => setRememberConsent(e.target.checked)}
                  color="primary"
                />
              </Box>
            </Paper>

            {/* Security Notice */}
            <Alert severity="info" icon={<InfoIcon />}>
              <Typography variant="body2">
                <strong>Security Notice:</strong> Only grant permissions to applications you trust. 
                You can revoke access at any time from your account settings.
              </Typography>
            </Alert>

            {/* Action Buttons */}
            <Box display="flex" gap={2} justifyContent="flex-end">
              <Button
                variant="outlined"
                onClick={handleDeny}
                disabled={processing}
              >
                Deny Access
              </Button>
              <Button
                variant="contained"
                onClick={handleConsent}
                disabled={!canProceed || processing}
                startIcon={processing ? <CircularProgress size={20} /> : <CheckCircleIcon />}
              >
                {processing ? 'Processing...' : 'Grant Access'}
              </Button>
            </Box>

            {!canProceed && (
              <Alert severity="warning">
                You must grant at least one permission to proceed.
              </Alert>
            )}
          </Box>
        </CardContent>
      </Card>
    </Box>
  );
};
