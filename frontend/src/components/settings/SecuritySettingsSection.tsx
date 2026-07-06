import React, { useEffect, useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CopyIcon from '@mui/icons-material/ContentCopy'
import LinkIcon from '@mui/icons-material/Link'
import LinkOffIcon from '@mui/icons-material/LinkOff'
import PhoneIcon from '@mui/icons-material/PhoneAndroid'
import RefreshIcon from '@mui/icons-material/Refresh'
import SecurityIcon from '@mui/icons-material/Security'
import VisibilityIcon from '@mui/icons-material/Visibility'
import VisibilityOffIcon from '@mui/icons-material/VisibilityOff'
import WarningIcon from '@mui/icons-material/Warning'
import AppleIcon from '@mui/icons-material/Apple'
import GoogleIcon from '@mui/icons-material/Google'
import MicrosoftIcon from '@mui/icons-material/Microsoft'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  Grid,
  IconButton,
  List,
  ListItem,
  ListItemIcon,
  ListItemSecondaryAction,
  ListItemText,
  Paper,
  TextField,
  Typography
} from '@mui/material'
import { QRCodeSVG } from 'qrcode.react'
import {
  MFASetupResponse,
  MFAStatus,
  SSOProvider,
  disableMFA,
  enableMFA,
  getMFAStatus,
  getSSOProviders,
  initiateSSO,
  regenerateBackupCodes,
  setupMFA,
  unlinkSSOProvider
} from '../../api'
import { useSession } from '../SessionManager'
import { useToast } from '../ToastContext'
import { GameChip, GameDialog, GameTooltip } from '../game'

interface SecuritySettingsSectionProps {
  onStatusChange?: () => void;
}

/**
 * Security Settings Section
 *
 * Includes:
 * - MFA (Two-Factor Authentication) setup and management
 * - Connected OAuth accounts management
 */
export default function SecuritySettingsSection({ onStatusChange }: SecuritySettingsSectionProps) {
  const { user } = useSession();
  const { showToast } = useToast();

  // MFA State
  const [mfaStatus, setMfaStatus] = useState<MFAStatus | null>(null);
  const [mfaLoading, setMfaLoading] = useState(true);
  const [mfaSetupData, setMfaSetupData] = useState<MFASetupResponse | null>(null);
  const [showMfaSetup, setShowMfaSetup] = useState(false);
  const [mfaCode, setMfaCode] = useState('');
  const [mfaEnabling, setMfaEnabling] = useState(false);
  const [showDisableMfa, setShowDisableMfa] = useState(false);
  const [disablePassword, setDisablePassword] = useState('');
  const [showBackupCodes, setShowBackupCodes] = useState(false);
  const [backupCodes, setBackupCodes] = useState<string[]>([]);
  const [regeneratingCodes, setRegeneratingCodes] = useState(false);
  const [regenerateCode, setRegenerateCode] = useState('');
  const [showRegenerateDialog, setShowRegenerateDialog] = useState(false);

  // OAuth State
  const [ssoProviders, setSsoProviders] = useState<SSOProvider[]>([]);
  const [ssoLoading, setSsoLoading] = useState(true);
  const [showUnlinkDialog, setShowUnlinkDialog] = useState(false);
  const [unlinkProvider, setUnlinkProvider] = useState<string | null>(null);
  const [unlinkPassword, setUnlinkPassword] = useState('');
  const [unlinking, setUnlinking] = useState(false);
  const [showPassword, setShowPassword] = useState(false);

  // Provider icons mapping
  const providerIcons: Record<string, React.ReactElement> = {
    google: <GoogleIcon />,
    microsoft: <MicrosoftIcon />,
    apple: <AppleIcon />,
  };

  const providerColors: Record<string, string> = {
    google: '#4285F4',
    microsoft: '#00A4EF',
    apple: '#000000',
  };

  const providerLabels: Record<string, string> = {
    google: 'Google',
    microsoft: 'Microsoft',
    apple: 'Apple',
  };

  // Fetch MFA status
  useEffect(() => {
    fetchMFAStatus();
  }, []);

  // Fetch SSO providers
  useEffect(() => {
    fetchSSOProviders();
  }, []);

  const fetchMFAStatus = async () => {
    try {
      setMfaLoading(true);
      const response = await getMFAStatus();
      setMfaStatus(response.data);
    } catch (error) {
      console.error('Failed to fetch MFA status:', error);
    } finally {
      setMfaLoading(false);
    }
  };

  const fetchSSOProviders = async () => {
    try {
      setSsoLoading(true);
      const response = await getSSOProviders();
      setSsoProviders(response.data || []);
    } catch (error) {
      console.error('Failed to fetch SSO providers:', error);
    } finally {
      setSsoLoading(false);
    }
  };

  // MFA Handlers
  const handleStartMfaSetup = async () => {
    try {
      const response = await setupMFA();
      setMfaSetupData(response.data);
      setBackupCodes(response.data.backup_codes);
      setShowMfaSetup(true);
    } catch (error: any) {
      showToast(error.response?.data?.detail || 'Failed to start MFA setup', 'error');
    }
  };

  const handleEnableMfa = async () => {
    if (mfaCode.length !== 6) {
      showToast('Please enter a 6-digit code', 'error');
      return;
    }

    try {
      setMfaEnabling(true);
      await enableMFA(mfaCode);
      showToast('Two-factor authentication enabled successfully', 'success');
      setShowMfaSetup(false);
      setMfaCode('');
      setMfaSetupData(null);
      fetchMFAStatus();
      onStatusChange?.();
    } catch (error: any) {
      showToast(error.response?.data?.detail || 'Invalid code. Please try again.', 'error');
    } finally {
      setMfaEnabling(false);
    }
  };

  const handleDisableMfa = async () => {
    if (!disablePassword) {
      showToast('Please enter your password', 'error');
      return;
    }

    try {
      setMfaEnabling(true);
      await disableMFA(disablePassword);
      showToast('Two-factor authentication disabled', 'success');
      setShowDisableMfa(false);
      setDisablePassword('');
      fetchMFAStatus();
      onStatusChange?.();
    } catch (error: any) {
      showToast(error.response?.data?.detail || 'Invalid password', 'error');
    } finally {
      setMfaEnabling(false);
    }
  };

  const handleRegenerateBackupCodes = async () => {
    if (regenerateCode.length < 6) {
      showToast('Please enter a valid code', 'error');
      return;
    }

    try {
      setRegeneratingCodes(true);
      const response = await regenerateBackupCodes(regenerateCode);
      setBackupCodes(response.data.backup_codes);
      setShowRegenerateDialog(false);
      setShowBackupCodes(true);
      setRegenerateCode('');
      showToast('Backup codes regenerated successfully', 'success');
      fetchMFAStatus();
    } catch (error: any) {
      showToast(error.response?.data?.detail || 'Invalid code', 'error');
    } finally {
      setRegeneratingCodes(false);
    }
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
    showToast('Copied to clipboard', 'success');
  };

  // OAuth Handlers
  const handleLinkProvider = (providerName: string) => {
    // Initiate OAuth flow for linking
    const redirectUri = `${window.location.origin}/api/sso/callback/${providerName}`;
    window.location.href = initiateSSO(providerName, undefined, redirectUri);
  };

  const handleUnlinkProvider = async () => {
    if (!unlinkProvider || !unlinkPassword) {
      showToast('Please enter your password', 'error');
      return;
    }

    try {
      setUnlinking(true);
      await unlinkSSOProvider(unlinkProvider, unlinkPassword);
      showToast(`${providerLabels[unlinkProvider] || unlinkProvider} account unlinked`, 'success');
      setShowUnlinkDialog(false);
      setUnlinkProvider(null);
      setUnlinkPassword('');
      onStatusChange?.();
    } catch (error: any) {
      showToast(error.response?.data?.detail || 'Failed to unlink account', 'error');
    } finally {
      setUnlinking(false);
    }
  };

  // Check if user has a linked OAuth provider
  const linkedProvider = user?.oauth_provider;
  const linkedProviderEmail = user?.oauth_provider_email;

  return (
    <Box>
      {/* MFA Section */}
      <Paper sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
          <SecurityIcon color="primary" />
          <Typography component="h3" variant="h6">Two-Factor Authentication</Typography>
          {mfaStatus?.enabled && (
            <GameChip label="Enabled" color="success" size="small" sx={{ ml: 1 }} />
          )}
        </Box>
        <Divider sx={{ mb: 2 }} />

        {mfaLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 3 }}>
            <CircularProgress size={24} />
          </Box>
        ) : mfaStatus?.enabled ? (
          <Box>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              Your account is protected with two-factor authentication using an authenticator app.
            </Typography>

            <Grid container spacing={2} sx={{ mb: 2 }}>
              <Grid item xs={12} sm={6}>
                <Typography variant="caption" color="text.secondary">
                  Enabled
                </Typography>
                <Typography variant="body2">
                  {mfaStatus.enabled_at
                    ? new Date(mfaStatus.enabled_at).toLocaleDateString()
                    : 'Recently'
                  }
                </Typography>
              </Grid>
              <Grid item xs={12} sm={6}>
                <Typography variant="caption" color="text.secondary">
                  Backup Codes Remaining
                </Typography>
                <Typography variant="body2">
                  {mfaStatus.backup_codes_remaining} of 10
                  {mfaStatus.backup_codes_remaining <= 2 && (
                    <GameChip
                      label="Low"
                      color="warning"
                      size="small"
                      sx={{ ml: 1 }}
                    />
                  )}
                </Typography>
              </Grid>
            </Grid>

            <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
              <Button
                variant="outlined"
                size="small"
                startIcon={<RefreshIcon />}
                onClick={() => setShowRegenerateDialog(true)}
              >
                Regenerate Backup Codes
              </Button>
              <Button
                variant="outlined"
                size="small"
                color="error"
                onClick={() => setShowDisableMfa(true)}
              >
                Disable 2FA
              </Button>
            </Box>
          </Box>
        ) : (
          <Box>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              Add an extra layer of security to your account by requiring a verification code
              from your authenticator app when you sign in.
            </Typography>
            <Button
              variant="contained"
              startIcon={<PhoneIcon />}
              onClick={handleStartMfaSetup}
            >
              Set Up Two-Factor Authentication
            </Button>
          </Box>
        )}
      </Paper>

      {/* Connected Accounts Section */}
      <Paper sx={{ p: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
          <LinkIcon color="primary" />
          <Typography component="h3" variant="h6">Connected Accounts</Typography>
        </Box>
        <Divider sx={{ mb: 2 }} />

        {ssoLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 3 }}>
            <CircularProgress size={24} />
          </Box>
        ) : (
          <Box>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              Connect your account to sign in faster with your existing accounts.
            </Typography>

            <List>
              {['google', 'microsoft', 'apple'].map((provider) => {
                const isAvailable = ssoProviders.some(
                  p => p.provider_name === provider && p.is_active
                );
                const isLinked = linkedProvider === provider;
                const providerLabel = providerLabels[provider] || provider;

                if (!isAvailable && !isLinked) return null;

                return (
                  <ListItem
                    key={provider}
                    sx={{
                      bgcolor: 'background.default',
                      borderRadius: 1,
                      mb: 1,
                      border: '1px solid',
                      borderColor: 'divider',
                    }}
                  >
                    <ListItemIcon sx={{ color: providerColors[provider] }}>
                      {providerIcons[provider]}
                    </ListItemIcon>
                    <ListItemText
                      primary={providerLabel}
                      secondary={
                        isLinked
                          ? linkedProviderEmail || 'Connected'
                          : 'Not connected'
                      }
                    />
                    <ListItemSecondaryAction>
                      {isLinked ? (
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                          <GameChip
                            icon={<CheckCircleIcon />}
                            label="Connected"
                            size="small"
                            color="success"
                            variant="outlined"
                          />
                          <GameTooltip title="Unlink account">
                            <IconButton
                              size="small"
                              onClick={() => {
                                setUnlinkProvider(provider);
                                setShowUnlinkDialog(true);
                              }}
                            >
                              <LinkOffIcon />
                            </IconButton>
                          </GameTooltip>
                        </Box>
                      ) : (
                        <Button
                          variant="outlined"
                          size="small"
                          startIcon={<LinkIcon />}
                          onClick={() => handleLinkProvider(provider)}
                          sx={{
                            borderColor: providerColors[provider],
                            color: providerColors[provider],
                          }}
                        >
                          Connect
                        </Button>
                      )}
                    </ListItemSecondaryAction>
                  </ListItem>
                );
              })}
            </List>

            {linkedProvider && !user?.hashed_password && (
              <Alert severity="info" sx={{ mt: 2 }}>
                You signed up with {providerLabels[linkedProvider] || linkedProvider}.
                Set a password in the security section above to enable unlinking.
              </Alert>
            )}
          </Box>
        )}
      </Paper>

      {/* MFA Setup Dialog */}
      <GameDialog compat
        open={showMfaSetup}
        onClose={() => !mfaEnabling && setShowMfaSetup(false)}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>Set Up Two-Factor Authentication</DialogTitle>
        <DialogContent>
          {mfaSetupData && (
            <Box>
              <Typography variant="body2" sx={{ mb: 2 }}>
                Scan this QR code with your authenticator app (Google Authenticator, Authy, etc.)
              </Typography>

              <Box sx={{ display: 'flex', justifyContent: 'center', mb: 3 }}>
                <Paper sx={{ p: 2, display: 'inline-block' }}>
                  <QRCodeSVG value={mfaSetupData.qr_uri} size={200} />
                </Paper>
              </Box>

              <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                Or enter this code manually:
              </Typography>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 3 }}>
                <TextField
                  value={mfaSetupData.secret}
                  fullWidth
                  size="small"
                  InputProps={{ readOnly: true }}
                />
                <IconButton onClick={() => copyToClipboard(mfaSetupData.secret)}>
                  <CopyIcon />
                </IconButton>
              </Box>

              <Divider sx={{ my: 2 }} />

              <Typography variant="body2" sx={{ mb: 2 }}>
                Enter the 6-digit code from your authenticator app to verify setup:
              </Typography>
              <TextField
                value={mfaCode}
                onChange={(e) => setMfaCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                placeholder="000000"
                fullWidth
                inputProps={{
                  maxLength: 6,
                  style: { textAlign: 'center', letterSpacing: '0.5em', fontSize: '1.5em' }
                }}
              />

              <Alert severity="warning" sx={{ mt: 3 }}>
                <Typography variant="subtitle2" gutterBottom>
                  Save your backup codes!
                </Typography>
                <Typography variant="body2" sx={{ mb: 1 }}>
                  Store these codes securely. Each can be used once if you lose access to your authenticator.
                </Typography>
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, mt: 1 }}>
                  {backupCodes.map((code, i) => (
                    <GameChip key={i} label={code} size="small" variant="outlined" />
                  ))}
                </Box>
                <Button
                  size="small"
                  startIcon={<CopyIcon />}
                  onClick={() => copyToClipboard(backupCodes.join('\n'))}
                  sx={{ mt: 1 }}
                >
                  Copy All Codes
                </Button>
              </Alert>
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setShowMfaSetup(false)} disabled={mfaEnabling}>
            Cancel
          </Button>
          <Button
            variant="contained"
            onClick={handleEnableMfa}
            disabled={mfaCode.length !== 6 || mfaEnabling}
          >
            {mfaEnabling ? <CircularProgress size={20} /> : 'Enable 2FA'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Disable MFA Dialog */}
      <GameDialog compat open={showDisableMfa} onClose={() => !mfaEnabling && setShowDisableMfa(false)}>
        <DialogTitle>Disable Two-Factor Authentication</DialogTitle>
        <DialogContent>
          <Alert severity="warning" sx={{ mb: 2 }}>
            Disabling two-factor authentication will make your account less secure.
          </Alert>
          <Typography variant="body2" sx={{ mb: 2 }}>
            Enter your password to confirm:
          </Typography>
          <TextField
            type={showPassword ? 'text' : 'password'}
            value={disablePassword}
            onChange={(e) => setDisablePassword(e.target.value)}
            fullWidth
            placeholder="Password"
            InputProps={{
              endAdornment: (
                <IconButton onClick={() => setShowPassword(!showPassword)} edge="end">
                  {showPassword ? <VisibilityOffIcon /> : <VisibilityIcon />}
                </IconButton>
              ),
            }}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setShowDisableMfa(false)} disabled={mfaEnabling}>
            Cancel
          </Button>
          <Button
            variant="contained"
            color="error"
            onClick={handleDisableMfa}
            disabled={!disablePassword || mfaEnabling}
          >
            {mfaEnabling ? <CircularProgress size={20} /> : 'Disable 2FA'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Regenerate Backup Codes Dialog */}
      <GameDialog compat open={showRegenerateDialog} onClose={() => !regeneratingCodes && setShowRegenerateDialog(false)}>
        <DialogTitle>Regenerate Backup Codes</DialogTitle>
        <DialogContent>
          <Alert severity="info" sx={{ mb: 2 }}>
            This will invalidate all existing backup codes and generate new ones.
          </Alert>
          <Typography variant="body2" sx={{ mb: 2 }}>
            Enter a code from your authenticator app to confirm:
          </Typography>
          <TextField
            value={regenerateCode}
            onChange={(e) => setRegenerateCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
            placeholder="000000"
            fullWidth
            inputProps={{
              maxLength: 6,
              style: { textAlign: 'center', letterSpacing: '0.5em', fontSize: '1.5em' }
            }}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setShowRegenerateDialog(false)} disabled={regeneratingCodes}>
            Cancel
          </Button>
          <Button
            variant="contained"
            onClick={handleRegenerateBackupCodes}
            disabled={regenerateCode.length !== 6 || regeneratingCodes}
          >
            {regeneratingCodes ? <CircularProgress size={20} /> : 'Regenerate'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* View Backup Codes Dialog */}
      <GameDialog compat open={showBackupCodes} onClose={() => setShowBackupCodes(false)}>
        <DialogTitle>Your New Backup Codes</DialogTitle>
        <DialogContent>
          <Alert severity="warning" sx={{ mb: 2 }}>
            Save these codes securely. Each can be used once if you lose access to your authenticator.
          </Alert>
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, justifyContent: 'center' }}>
            {backupCodes.map((code, i) => (
              <GameChip key={i} label={code} variant="outlined" />
            ))}
          </Box>
        </DialogContent>
        <DialogActions>
          <Button
            startIcon={<CopyIcon />}
            onClick={() => copyToClipboard(backupCodes.join('\n'))}
          >
            Copy All
          </Button>
          <Button variant="contained" onClick={() => setShowBackupCodes(false)}>
            Done
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Unlink OAuth Dialog */}
      <GameDialog compat open={showUnlinkDialog} onClose={() => !unlinking && setShowUnlinkDialog(false)}>
        <DialogTitle>
          Unlink {unlinkProvider ? providerLabels[unlinkProvider] : ''} Account
        </DialogTitle>
        <DialogContent>
          <Alert severity="warning" sx={{ mb: 2 }}>
            You will no longer be able to sign in with this account.
          </Alert>
          <Typography variant="body2" sx={{ mb: 2 }}>
            Enter your password to confirm:
          </Typography>
          <TextField
            type={showPassword ? 'text' : 'password'}
            value={unlinkPassword}
            onChange={(e) => setUnlinkPassword(e.target.value)}
            fullWidth
            placeholder="Password"
            InputProps={{
              endAdornment: (
                <IconButton onClick={() => setShowPassword(!showPassword)} edge="end">
                  {showPassword ? <VisibilityOffIcon /> : <VisibilityIcon />}
                </IconButton>
              ),
            }}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setShowUnlinkDialog(false)} disabled={unlinking}>
            Cancel
          </Button>
          <Button
            variant="contained"
            color="error"
            onClick={handleUnlinkProvider}
            disabled={!unlinkPassword || unlinking}
          >
            {unlinking ? <CircularProgress size={20} /> : 'Unlink Account'}
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}
