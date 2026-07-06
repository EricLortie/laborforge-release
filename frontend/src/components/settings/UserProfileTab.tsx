import React, { useState } from 'react'
import CancelIcon from '@mui/icons-material/Cancel'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ComputerIcon from '@mui/icons-material/Computer'
import DevicesIcon from '@mui/icons-material/Devices'
import EditIcon from '@mui/icons-material/Edit'
import EmailIcon from '@mui/icons-material/Email'
import KeyIcon from '@mui/icons-material/Key'
import LanguageIcon from '@mui/icons-material/Language'
import LinkIcon from '@mui/icons-material/Link'
import LocationIcon from '@mui/icons-material/LocationOn'
import LockIcon from '@mui/icons-material/Lock'
import LogoutIcon from '@mui/icons-material/Logout'
import PublicIcon from '@mui/icons-material/Public'
import RefreshIcon from '@mui/icons-material/Refresh'
import SaveIcon from '@mui/icons-material/Save'
import SmartphoneIcon from '@mui/icons-material/Smartphone'
import VerifiedIcon from '@mui/icons-material/Verified'
import VisibilityIcon from '@mui/icons-material/Visibility'
import VisibilityOffIcon from '@mui/icons-material/VisibilityOff'
import {
  Alert,
  Avatar,
  Box,
  Button,
  Divider,
  FormControl,
  FormControlLabel,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Snackbar,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import axios from 'axios'
import { useEcosystem } from '../../components/EcosystemProvider'
import { useSession } from '../../components/SessionManager'
import SecuritySettingsSection from './SecuritySettingsSection'
import { GameAvatarWithStatusDot, GameChip, GameTooltip } from '../game'
import { useOwnPresence } from '../../hooks/useOwnPresence'
import { ownPresence } from '../../utils/presence'

export default function UserProfileTab() {
  const { user, isAuthenticated, updateUserProfile } = useSession();
  const { userRole } = useEcosystem();
  // Read-only here — the authenticated sidebar drives the heartbeat. Shows the
  // user their own live dot right next to the toggle that controls its visibility.
  const ownPresenceQuery = useOwnPresence();
  const presence = ownPresence(
    ownPresenceQuery.data?.online_state,
    Boolean(user?.privacy_settings?.show_online_status),
  );
  const [isEditing, setIsEditing] = useState(false);
  const [saveStatus, setSaveStatus] = useState<'idle' | 'saving' | 'success' | 'error'>('idle');
  const [saveMessage, setSaveMessage] = useState('');
  const [showApiKey, setShowApiKey] = useState(false);
  
  // Password change state
  const [showPasswordForm, setShowPasswordForm] = useState(false);
  const [passwordData, setPasswordData] = useState({
    current_password: '',
    new_password: '',
    confirm_password: ''
  });
  const [showCurrentPassword, setShowCurrentPassword] = useState(false);
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [passwordError, setPasswordError] = useState('');
  const [passwordStrength, setPasswordStrength] = useState<'weak' | 'medium' | 'strong' | null>(null);

  // Session management state
  const [sessions, setSessions] = useState<any[]>([]);
  const [sessionsLoading, setSessionsLoading] = useState(false);
  const [showSessions, setShowSessions] = useState(false);

  // Avatar upload state
  const [avatarFile, setAvatarFile] = useState<File | null>(null);
  const [avatarPreview, setAvatarPreview] = useState<string | null>(null);
  const [avatarUploading, setAvatarUploading] = useState(false);

  // Email verification state
  const [verificationLoading, setVerificationLoading] = useState(false);

  // Form state
  const [formData, setFormData] = useState({
    first_name: user?.first_name || '',
    last_name: user?.last_name || '',
    bio: user?.bio || '',
    timezone: user?.timezone || 'UTC',
    language_preference: user?.language_preference || 'en',
    ui_theme: user?.ui_theme || 'light',
    notification_preferences: user?.notification_preferences || {},
    privacy_settings: user?.privacy_settings || {},
    api_key: user?.api_key || '',
    // Extended profile fields
    location: (user as any)?.location || '',
    website_url: (user as any)?.website_url || '',
    social_links: (user as any)?.social_links || {},
    // Federation settings
    ap_federation_enabled: (user as any)?.ap_federation_enabled ?? true,
    ap_discoverable: (user as any)?.ap_discoverable ?? true,
  });

  const isSuperuser = user?.is_superuser || userRole === 'superuser';

  const handleFieldChange = (field: string, value: any) => {
    setFormData(prev => ({
      ...prev,
      [field]: value
    }));
  };

  const handleSave = async () => {
    setSaveStatus('saving');
    try {
      const response = await axios.put(`/api/users/${user?.id}/profile`, formData);
      
      if (response.status === 200) {
        // Update the local user state
        updateUserProfile(response.data);
        setSaveStatus('success');
        setSaveMessage('Profile updated successfully');
        setIsEditing(false);
      } else {
        throw new Error('Failed to update profile');
      }
    } catch (error: any) {
      console.error('Error updating profile:', error);
      setSaveStatus('error');
      setSaveMessage(error.response?.data?.detail || 'Failed to update profile');
    }
  };

  const handleCancel = () => {
    setFormData({
      first_name: user?.first_name || '',
      last_name: user?.last_name || '',
      bio: user?.bio || '',
      timezone: user?.timezone || 'UTC',
      language_preference: user?.language_preference || 'en',
      ui_theme: user?.ui_theme || 'light',
      notification_preferences: user?.notification_preferences || {},
      privacy_settings: user?.privacy_settings || {},
      api_key: user?.api_key || '',
      location: (user as any)?.location || '',
      website_url: (user as any)?.website_url || '',
      social_links: (user as any)?.social_links || {},
      ap_federation_enabled: (user as any)?.ap_federation_enabled ?? true,
      ap_discoverable: (user as any)?.ap_discoverable ?? true,
    });
    setIsEditing(false);
  };

  // Email verification handler
  const handleSendVerificationEmail = async () => {
    setVerificationLoading(true);
    try {
      await axios.post('/api/auth/send-verification-email');
      setSaveStatus('success');
      setSaveMessage('Verification email sent! Check your inbox.');
    } catch (error: any) {
      setSaveStatus('error');
      setSaveMessage(error.response?.data?.detail || 'Failed to send verification email');
    } finally {
      setVerificationLoading(false);
    }
  };

  const generateNewApiKey = async () => {
    try {
      const response = await axios.post(`/api/users/${user?.id}/generate-api-key`);
      if (response.status === 200) {
        const newApiKey = response.data.api_key;
        setFormData(prev => ({
          ...prev,
          api_key: newApiKey
        }));
        // Update the local user state
        updateUserProfile({ api_key: newApiKey });
        setSaveMessage('New API key generated successfully');
        setSaveStatus('success');
      }
    } catch (error: any) {
      console.error('Error generating API key:', error);
      setSaveMessage('Failed to generate API key');
      setSaveStatus('error');
    }
  };

  // Password strength checker
  const checkPasswordStrength = (password: string): 'weak' | 'medium' | 'strong' => {
    let strength = 0;
    if (password.length >= 8) strength++;
    if (password.length >= 12) strength++;
    if (/[a-z]/.test(password) && /[A-Z]/.test(password)) strength++;
    if (/\d/.test(password)) strength++;
    if (/[^a-zA-Z\d]/.test(password)) strength++;
    
    if (strength <= 2) return 'weak';
    if (strength <= 4) return 'medium';
    return 'strong';
  };

  const handlePasswordChange = (field: string, value: string) => {
    setPasswordData(prev => ({ ...prev, [field]: value }));
    setPasswordError('');
    
    // Check strength for new password
    if (field === 'new_password') {
      if (value) {
        setPasswordStrength(checkPasswordStrength(value));
      } else {
        setPasswordStrength(null);
      }
    }
    
    // Check if passwords match
    if (field === 'confirm_password' || field === 'new_password') {
      const newPass = field === 'new_password' ? value : passwordData.new_password;
      const confirmPass = field === 'confirm_password' ? value : passwordData.confirm_password;
      if (confirmPass && newPass !== confirmPass) {
        setPasswordError('Passwords do not match');
      }
    }
  };

  const handleChangePassword = async () => {
    // Validation
    if (!passwordData.current_password || !passwordData.new_password || !passwordData.confirm_password) {
      setPasswordError('All fields are required');
      return;
    }

    if (passwordData.new_password !== passwordData.confirm_password) {
      setPasswordError('New passwords do not match');
      return;
    }

    if (passwordData.new_password.length < 8) {
      setPasswordError('Password must be at least 8 characters');
      return;
    }

    if (passwordData.new_password === passwordData.current_password) {
      setPasswordError('New password must be different from current password');
      return;
    }

    setSaveStatus('saving');
    try {
      const response = await axios.post(`/api/users/change-password`, {
        current_password: passwordData.current_password,
        new_password: passwordData.new_password
      });
      
      if (response.status === 200) {
        setSaveStatus('success');
        setSaveMessage('Password changed successfully. You will be logged out shortly.');
        setShowPasswordForm(false);
        setPasswordData({ current_password: '', new_password: '', confirm_password: '' });
        setPasswordStrength(null);
        
        // Logout after 3 seconds
        setTimeout(() => {
          window.location.href = '/';
        }, 3000);
      }
    } catch (error: any) {
      console.error('Error changing password:', error);
      setSaveStatus('error');
      setPasswordError(error.response?.data?.detail || 'Failed to change password. Check your current password.');
    }
  };

  const handleCancelPasswordChange = () => {
    setShowPasswordForm(false);
    setPasswordData({ current_password: '', new_password: '', confirm_password: '' });
    setPasswordError('');
    setPasswordStrength(null);
  };

  // Session Management Functions
  const fetchSessions = async () => {
    setSessionsLoading(true);
    try {
      const response = await axios.get('/api/users/sessions');
      setSessions(response.data.sessions || []);
    } catch (error) {
      console.error('Error fetching sessions:', error);
      setSaveStatus('error');
      setSaveMessage('Failed to load sessions');
    } finally {
      setSessionsLoading(false);
    }
  };

  const handleRevokeSession = async (sessionId: number) => {
    try {
      const response = await axios.delete(`/api/users/sessions/${sessionId}`);
      
      // Check if we revoked our current session
      if (response.data.is_current_session) {
        setSaveStatus('success');
        setSaveMessage('Current session revoked. Logging out...');
        
        // Log out after 2 seconds
        setTimeout(() => {
          window.location.href = '/';
        }, 2000);
      } else {
        setSaveStatus('success');
        setSaveMessage('Session revoked successfully');
        fetchSessions(); // Refresh the list
      }
    } catch (error) {
      console.error('Error revoking session:', error);
      setSaveStatus('error');
      setSaveMessage('Failed to revoke session');
    }
  };

  const handleRevokeAllSessions = async () => {
    if (!confirm('Are you sure you want to log out from all other devices? This cannot be undone.')) {
      return;
    }
    
    try {
      const response = await axios.delete('/api/users/sessions');
      setSaveStatus('success');
      setSaveMessage(`Successfully revoked ${response.data.revoked_count} session(s)`);
      fetchSessions(); // Refresh the list
    } catch (error) {
      console.error('Error revoking all sessions:', error);
      setSaveStatus('error');
      setSaveMessage('Failed to revoke sessions');
    }
  };

  const toggleSessions = () => {
    if (!showSessions) {
      fetchSessions();
    }
    setShowSessions(!showSessions);
  };

  const getDeviceIcon = (userAgent: string) => {
    if (!userAgent) return <ComputerIcon />;
    const ua = userAgent.toLowerCase();
    if (ua.includes('mobile') || ua.includes('android') || ua.includes('iphone')) {
      return <SmartphoneIcon />;
    }
    return <ComputerIcon />;
  };

  const formatLastActivity = (timestamp: string) => {
    const date = new Date(timestamp);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffMins = Math.floor(diffMs / 60000);
    
    if (diffMins < 1) return 'Just now';
    if (diffMins < 60) return `${diffMins} minute${diffMins > 1 ? 's' : ''} ago`;
    
    const diffHours = Math.floor(diffMins / 60);
    if (diffHours < 24) return `${diffHours} hour${diffHours > 1 ? 's' : ''} ago`;
    
    const diffDays = Math.floor(diffHours / 24);
    if (diffDays < 7) return `${diffDays} day${diffDays > 1 ? 's' : ''} ago`;
    
    return date.toLocaleDateString();
  };

  // Avatar Upload Functions
  const handleAvatarSelect = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    // Validate file type
    if (!file.type.startsWith('image/')) {
      setSaveStatus('error');
      setSaveMessage('Please select an image file');
      return;
    }

    // Validate file size (5MB max)
    if (file.size > 5 * 1024 * 1024) {
      setSaveStatus('error');
      setSaveMessage('Image must be less than 5MB');
      return;
    }

    setAvatarFile(file);

    // Create preview
    const reader = new FileReader();
    reader.onloadend = () => {
      setAvatarPreview(reader.result as string);
    };
    reader.readAsDataURL(file);
  };

  const handleAvatarUpload = async () => {
    if (!avatarFile) return;

    setAvatarUploading(true);
    setSaveStatus('saving');

    try {
      const formData = new FormData();
      formData.append('file', avatarFile);

      const response = await axios.post('/api/users/avatar', formData, {
        headers: {
          'Content-Type': 'multipart/form-data',
        },
      });

      setSaveStatus('success');
      setSaveMessage('Avatar uploaded successfully');
      
      // Update user context with new avatar URL
      if (updateUserProfile) {
        updateUserProfile({ avatar_url: response.data.avatar_url });
      }

      // Clear preview
      setAvatarFile(null);
      setAvatarPreview(null);
    } catch (error: any) {
      console.error('Error uploading avatar:', error);
      setSaveStatus('error');
      setSaveMessage(error.response?.data?.detail || 'Failed to upload avatar');
    } finally {
      setAvatarUploading(false);
    }
  };

  const handleAvatarDelete = async () => {
    if (!confirm('Are you sure you want to delete your avatar?')) {
      return;
    }

    setSaveStatus('saving');

    try {
      await axios.delete('/api/users/avatar');

      setSaveStatus('success');
      setSaveMessage('Avatar deleted successfully');

      // Update user context
      if (updateUserProfile) {
        updateUserProfile({ avatar_url: null });
      }
    } catch (error: any) {
      console.error('Error deleting avatar:', error);
      setSaveStatus('error');
      setSaveMessage(error.response?.data?.detail || 'Failed to delete avatar');
    }
  };

  const handleCancelAvatarUpload = () => {
    setAvatarFile(null);
    setAvatarPreview(null);
  };

  if (!isAuthenticated || !user) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">Please log in to view your profile.</Alert>
      </Box>
    );
  }

  return (
    <Box sx={{ p: 3 }}>
      {/* Header */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 3 }}>
        <Box sx={{ position: 'relative' }}>
          <GameAvatarWithStatusDot
            tone={presence?.tone}
            label={presence?.label}
            show={Boolean(presence)}
            size="lg"
          >
            <Avatar
              src={avatarPreview || user.avatar_url}
              sx={{ width: 80, height: 80 }}
            >
              {user.first_name?.[0] || user.username[0]}
            </Avatar>
          </GameAvatarWithStatusDot>
          {avatarFile && (
            <Box sx={{ position: 'absolute', top: 0, right: 0 }}>
              <GameChip label="New" size="small" color="success" />
            </Box>
          )}
        </Box>
        <Box>
          <Typography variant="h4" gutterBottom>
            {user.first_name && user.last_name 
              ? `${user.first_name} ${user.last_name}` 
              : user.username
            }
          </Typography>
          <Typography variant="body1" color="text.secondary">
            {user.email}
          </Typography>
          {user.is_superuser && (
            <GameChip 
              label="Superuser" 
              color="primary" 
              size="small" 
              sx={{ mt: 1 }}
            />
          )}
        </Box>
        <Box sx={{ ml: 'auto', display: 'flex', gap: 1, alignItems: 'center' }}>
          {/* Avatar Upload/Delete Buttons */}
          {avatarFile ? (
            <>
              <Button
                variant="contained"
                size="small"
                onClick={handleAvatarUpload}
                disabled={avatarUploading}
              >
                {avatarUploading ? 'Uploading...' : 'Upload Avatar'}
              </Button>
              <Button
                variant="outlined"
                size="small"
                onClick={handleCancelAvatarUpload}
                disabled={avatarUploading}
              >
                Cancel
              </Button>
            </>
          ) : (
            <>
              <Button
                variant="outlined"
                size="small"
                component="label"
              >
                Change Avatar
                <input
                  type="file"
                  hidden
                  accept="image/*"
                  onChange={handleAvatarSelect}
                />
              </Button>
              {user.avatar_url && (
                <IconButton
                  size="small"
                  color="error"
                  onClick={handleAvatarDelete}
                  title="Delete avatar"
                >
                  <CancelIcon />
                </IconButton>
              )}
            </>
          )}
          
          {/* Edit Profile Button */}
          {!isEditing ? (
            <Button
              variant="contained"
              startIcon={<EditIcon />}
              onClick={() => setIsEditing(true)}
            >
              Edit Profile
            </Button>
          ) : (
            <Box sx={{ display: 'flex', gap: 1 }}>
              <Button
                variant="contained"
                startIcon={<SaveIcon />}
                onClick={handleSave}
                disabled={saveStatus === 'saving'}
              >
                Save
              </Button>
              <Button
                variant="outlined"
                startIcon={<CancelIcon />}
                onClick={handleCancel}
              >
                Cancel
              </Button>
            </Box>
          )}
        </Box>
      </Box>

      <Grid container spacing={3}>
        {/* Personal Information */}
        <Grid item xs={12} md={6}>
          <Paper sx={{ p: 3 }}>
            <Typography component="h3" variant="h6" gutterBottom>
              Personal Information
            </Typography>
            <Divider sx={{ mb: 2 }} />
            
            <Grid container spacing={2}>
              <Grid item xs={6}>
                <TextField
                  label="First Name"
                  value={formData.first_name}
                  onChange={(e) => handleFieldChange('first_name', e.target.value)}
                  fullWidth
                  disabled={!isEditing}
                  size="small"
                />
              </Grid>
              <Grid item xs={6}>
                <TextField
                  label="Last Name"
                  value={formData.last_name}
                  onChange={(e) => handleFieldChange('last_name', e.target.value)}
                  fullWidth
                  disabled={!isEditing}
                  size="small"
                />
              </Grid>
              <Grid item xs={12}>
                <TextField
                  label="Bio"
                  value={formData.bio}
                  onChange={(e) => handleFieldChange('bio', e.target.value)}
                  fullWidth
                  multiline
                  rows={3}
                  disabled={!isEditing}
                  size="small"
                />
              </Grid>
            </Grid>
          </Paper>
        </Grid>

        {/* Extended Profile */}
        <Grid item xs={12} md={6}>
          <Paper sx={{ p: 3 }}>
            <Typography component="h3" variant="h6" gutterBottom>
              Extended Profile
            </Typography>
            <Divider sx={{ mb: 2 }} />

            <Grid container spacing={2}>
              <Grid item xs={12}>
                <TextField
                  label="Location"
                  value={formData.location}
                  onChange={(e) => handleFieldChange('location', e.target.value)}
                  fullWidth
                  disabled={!isEditing}
                  size="small"
                  placeholder="City, Country"
                  InputProps={{
                    startAdornment: <LocationIcon sx={{ mr: 1, color: 'text.secondary' }} />,
                  }}
                />
              </Grid>
              <Grid item xs={12}>
                <TextField
                  label="Website"
                  value={formData.website_url}
                  onChange={(e) => handleFieldChange('website_url', e.target.value)}
                  fullWidth
                  disabled={!isEditing}
                  size="small"
                  placeholder="https://yourwebsite.com"
                  InputProps={{
                    startAdornment: <LinkIcon sx={{ mr: 1, color: 'text.secondary' }} />,
                  }}
                />
              </Grid>
              <Grid item xs={12}>
                <TextField
                  label="Twitter/X"
                  value={formData.social_links?.twitter || ''}
                  onChange={(e) => handleFieldChange('social_links', {
                    ...formData.social_links,
                    twitter: e.target.value
                  })}
                  fullWidth
                  disabled={!isEditing}
                  size="small"
                  placeholder="@username"
                />
              </Grid>
              <Grid item xs={12}>
                <TextField
                  label="LinkedIn"
                  value={formData.social_links?.linkedin || ''}
                  onChange={(e) => handleFieldChange('social_links', {
                    ...formData.social_links,
                    linkedin: e.target.value
                  })}
                  fullWidth
                  disabled={!isEditing}
                  size="small"
                  placeholder="linkedin.com/in/username"
                />
              </Grid>
              <Grid item xs={12}>
                <TextField
                  label="GitHub"
                  value={formData.social_links?.github || ''}
                  onChange={(e) => handleFieldChange('social_links', {
                    ...formData.social_links,
                    github: e.target.value
                  })}
                  fullWidth
                  disabled={!isEditing}
                  size="small"
                  placeholder="github.com/username"
                />
              </Grid>
            </Grid>
          </Paper>
        </Grid>

        {/* Email Verification & Federation */}
        <Grid item xs={12} md={6}>
          <Paper sx={{ p: 3 }}>
            <Typography component="h3" variant="h6" gutterBottom>
              Verification & Federation
            </Typography>
            <Divider sx={{ mb: 2 }} />

            {/* Email Verification Status */}
            <Box sx={{ mb: 3 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                <EmailIcon color="action" />
                <Typography variant="subtitle2">Email Verification</Typography>
                {(user as any)?.is_email_verified ? (
                  <GameChip
                    icon={<CheckCircleIcon />}
                    label="Verified"
                    color="success"
                    size="small"
                  />
                ) : (
                  <GameChip
                    label="Not Verified"
                    color="warning"
                    size="small"
                  />
                )}
              </Box>
              {!(user as any)?.is_email_verified && (
                <Button
                  variant="outlined"
                  size="small"
                  onClick={handleSendVerificationEmail}
                  disabled={verificationLoading}
                  startIcon={<EmailIcon />}
                >
                  {verificationLoading ? 'Sending...' : 'Send Verification Email'}
                </Button>
              )}
            </Box>

            {/* Verified Badge Status */}
            <Box sx={{ mb: 3 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                <VerifiedIcon color="action" />
                <Typography variant="subtitle2">Verified Badge</Typography>
                {(user as any)?.is_verified ? (
                  <GameChip
                    icon={<VerifiedIcon />}
                    label="Verified"
                    color="primary"
                    size="small"
                  />
                ) : (
                  <Typography variant="body2" color="text.secondary">
                    Not verified
                  </Typography>
                )}
              </Box>
            </Box>

            {/* Federation Settings */}
            <Box>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                <PublicIcon color="action" />
                <Typography variant="subtitle2">ActivityPub Federation</Typography>
              </Box>
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.ap_federation_enabled}
                    onChange={(e) => handleFieldChange('ap_federation_enabled', e.target.checked)}
                    disabled={!isEditing}
                  />
                }
                label="Enable federation"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.ap_discoverable}
                    onChange={(e) => handleFieldChange('ap_discoverable', e.target.checked)}
                    disabled={!isEditing}
                  />
                }
                label="Appear in directories"
              />
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 1 }}>
                Federation allows your profile to be visible across the fediverse (Mastodon, etc.)
              </Typography>
            </Box>
          </Paper>
        </Grid>

        {/* Profile Completeness */}
        <Grid item xs={12}>
          <Paper sx={{ p: 3 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
              <Typography component="h3" variant="h6">Profile Completeness</Typography>
              <GameChip
                label={`${(user as any)?.profile_completeness || 0}%`}
                color={(user as any)?.profile_completeness >= 80 ? 'success' : (user as any)?.profile_completeness >= 50 ? 'warning' : 'error'}
                size="small"
              />
            </Box>
            <Box sx={{ mt: 2, height: 8, bgcolor: 'grey.200', borderRadius: 1, overflow: 'hidden' }}>
              <Box
                sx={{
                  width: `${(user as any)?.profile_completeness || 0}%`,
                  height: '100%',
                  bgcolor: (user as any)?.profile_completeness >= 80 ? 'success.main' : (user as any)?.profile_completeness >= 50 ? 'warning.main' : 'error.main',
                  transition: 'width 0.3s ease',
                }}
              />
            </Box>
            <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
              Complete your profile to increase visibility and credibility.
            </Typography>
          </Paper>
        </Grid>

        {/* Preferences */}
        <Grid item xs={12} md={6}>
          <Paper sx={{ p: 3 }}>
            <Typography component="h3" variant="h6" gutterBottom>
              Preferences
            </Typography>
            <Divider sx={{ mb: 2 }} />
            
            <Grid container spacing={2}>
              <Grid item xs={6}>
                <FormControl fullWidth size="small" disabled={!isEditing}>
                  <InputLabel>Timezone</InputLabel>
                  <Select
                    value={formData.timezone}
                    label="Timezone"
                    onChange={(e) => handleFieldChange('timezone', e.target.value)}
                  >
                    <MenuItem value="UTC">UTC</MenuItem>
                    <MenuItem value="America/New_York">Eastern Time</MenuItem>
                    <MenuItem value="America/Chicago">Central Time</MenuItem>
                    <MenuItem value="America/Denver">Mountain Time</MenuItem>
                    <MenuItem value="America/Los_Angeles">Pacific Time</MenuItem>
                  </Select>
                </FormControl>
              </Grid>
              <Grid item xs={6}>
                <FormControl fullWidth size="small" disabled={!isEditing}>
                  <InputLabel>Language</InputLabel>
                  <Select
                    value={formData.language_preference}
                    label="Language"
                    onChange={(e) => handleFieldChange('language_preference', e.target.value)}
                  >
                    <MenuItem value="en">English</MenuItem>
                    <MenuItem value="es">Spanish</MenuItem>
                    <MenuItem value="fr">French</MenuItem>
                    <MenuItem value="de">German</MenuItem>
                  </Select>
                </FormControl>
              </Grid>
              <Grid item xs={12}>
                <FormControl fullWidth size="small" disabled={!isEditing}>
                  <InputLabel>Theme</InputLabel>
                  <Select
                    value={formData.ui_theme}
                    label="Theme"
                    onChange={(e) => handleFieldChange('ui_theme', e.target.value)}
                  >
                    <MenuItem value="light">Light</MenuItem>
                    <MenuItem value="dark">Dark</MenuItem>
                    <MenuItem value="auto">Auto</MenuItem>
                  </Select>
                </FormControl>
              </Grid>
            </Grid>
          </Paper>
        </Grid>

        {/* Password Change */}
        <Grid item xs={12}>
          <Paper sx={{ p: 3 }}>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
              <Typography component="h3" variant="h6">
                Password & Security
              </Typography>
              {!showPasswordForm && (
                <Button
                  variant="outlined"
                  startIcon={<LockIcon />}
                  onClick={() => setShowPasswordForm(true)}
                >
                  Change Password
                </Button>
              )}
            </Box>
            <Divider sx={{ mb: 2 }} />
            
            {showPasswordForm ? (
              <Box>
                {passwordError && (
                  <Alert severity="error" sx={{ mb: 2 }}>
                    {passwordError}
                  </Alert>
                )}
                
                <Grid container spacing={2}>
                  <Grid item xs={12}>
                    <TextField
                      label="Current Password"
                      type={showCurrentPassword ? 'text' : 'password'}
                      value={passwordData.current_password}
                      onChange={(e) => handlePasswordChange('current_password', e.target.value)}
                      fullWidth
                      size="small"
                      InputProps={{
                        endAdornment: (
                          <IconButton
                            onClick={() => setShowCurrentPassword(!showCurrentPassword)}
                            edge="end"
                            size="small"
                          >
                            {showCurrentPassword ? <VisibilityOffIcon /> : <VisibilityIcon />}
                          </IconButton>
                        ),
                      }}
                    />
                  </Grid>
                  <Grid item xs={12}>
                    <TextField
                      label="New Password"
                      type={showNewPassword ? 'text' : 'password'}
                      value={passwordData.new_password}
                      onChange={(e) => handlePasswordChange('new_password', e.target.value)}
                      fullWidth
                      size="small"
                      helperText="At least 8 characters, include uppercase, lowercase, number, and special character"
                      InputProps={{
                        endAdornment: (
                          <IconButton
                            onClick={() => setShowNewPassword(!showNewPassword)}
                            edge="end"
                            size="small"
                          >
                            {showNewPassword ? <VisibilityOffIcon /> : <VisibilityIcon />}
                          </IconButton>
                        ),
                      }}
                    />
                    {passwordStrength && (
                      <Box sx={{ mt: 1 }}>
                        <Typography variant="caption" color="text.secondary">
                          Password strength: 
                        </Typography>
                        <GameChip
                          label={passwordStrength.toUpperCase()}
                          size="small"
                          color={
                            passwordStrength === 'weak' ? 'error' :
                            passwordStrength === 'medium' ? 'warning' :
                            'success'
                          }
                          sx={{ ml: 1 }}
                        />
                      </Box>
                    )}
                  </Grid>
                  <Grid item xs={12}>
                    <TextField
                      label="Confirm New Password"
                      type={showConfirmPassword ? 'text' : 'password'}
                      value={passwordData.confirm_password}
                      onChange={(e) => handlePasswordChange('confirm_password', e.target.value)}
                      fullWidth
                      size="small"
                      error={!!passwordError && passwordError.includes('match')}
                      InputProps={{
                        endAdornment: (
                          <IconButton
                            onClick={() => setShowConfirmPassword(!showConfirmPassword)}
                            edge="end"
                            size="small"
                          >
                            {showConfirmPassword ? <VisibilityOffIcon /> : <VisibilityIcon />}
                          </IconButton>
                        ),
                      }}
                    />
                  </Grid>
                  <Grid item xs={12}>
                    <Box sx={{ display: 'flex', gap: 1, justifyContent: 'flex-end' }}>
                      <Button
                        variant="outlined"
                        onClick={handleCancelPasswordChange}
                      >
                        Cancel
                      </Button>
                      <Button
                        variant="contained"
                        onClick={handleChangePassword}
                        disabled={saveStatus === 'saving' || !!passwordError}
                      >
                        {saveStatus === 'saving' ? 'Changing...' : 'Change Password'}
                      </Button>
                    </Box>
                  </Grid>
                </Grid>
              </Box>
            ) : (
              <Typography variant="body2" color="text.secondary">
                Click "Change Password" to update your account password. You will be logged out after changing your password for security reasons.
              </Typography>
            )}
          </Paper>
        </Grid>

        {/* Security Settings (MFA & Connected Accounts) */}
        <Grid item xs={12}>
          <SecuritySettingsSection />
        </Grid>

        {/* Session Management */}
        <Grid item xs={12}>
          <Paper sx={{ p: 3 }}>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
              <Typography component="h3" variant="h6">
                Active Sessions
              </Typography>
              <Box>
                {showSessions && sessions.length > 0 && (
                  <Button
                    variant="outlined"
                    color="error"
                    size="small"
                    startIcon={<LogoutIcon />}
                    onClick={handleRevokeAllSessions}
                    sx={{ mr: 1 }}
                  >
                    Revoke All
                  </Button>
                )}
                <Button
                  variant="outlined"
                  startIcon={<DevicesIcon />}
                  onClick={toggleSessions}
                >
                  {showSessions ? 'Hide Sessions' : 'Show Sessions'}
                </Button>
              </Box>
            </Box>
            <Divider sx={{ mb: 2 }} />
            
            {showSessions ? (
              sessionsLoading ? (
                <Box sx={{ textAlign: 'center', py: 3 }}>
                  <Typography color="text.secondary">Loading sessions...</Typography>
                </Box>
              ) : sessions.length === 0 ? (
                <Typography variant="body2" color="text.secondary">
                  No active sessions found.
                </Typography>
              ) : (
                <Grid container spacing={2}>
                  {sessions.map((session) => (
                    <Grid item xs={12} key={session.id}>
                      <Paper 
                        variant="outlined" 
                        sx={{ 
                          p: 2, 
                          display: 'flex', 
                          alignItems: 'center',
                          '&:hover': { bgcolor: 'action.hover' }
                        }}
                      >
                        <Box sx={{ mr: 2, color: 'primary.main' }}>
                          {getDeviceIcon(session.user_agent)}
                        </Box>
                        <Box sx={{ flexGrow: 1 }}>
                          <Typography variant="subtitle2">
                            {session.device_info?.browser || 'Unknown Browser'} on {session.device_info?.os || 'Unknown OS'}
                          </Typography>
                          <Typography variant="body2" color="text.secondary">
                            IP: {session.ip_address || 'Unknown'}
                          </Typography>
                          <Typography variant="caption" color="text.secondary">
                            Last active: {formatLastActivity(session.last_activity)}
                          </Typography>
                        </Box>
                        <GameTooltip title="Revoke this session">
                          <IconButton
                            size="small"
                            color="error"
                            onClick={() => handleRevokeSession(session.id)}
                          >
                            <LogoutIcon />
                          </IconButton>
                        </GameTooltip>
                      </Paper>
                    </Grid>
                  ))}
                </Grid>
              )
            ) : (
              <Typography variant="body2" color="text.secondary">
                Click "Show Sessions" to view and manage your active login sessions across all devices.
              </Typography>
            )}
          </Paper>
        </Grid>

        {/* Account Information - Superuser Only */}
        {isSuperuser && (
          <Grid item xs={12}>
            <Paper sx={{ p: 3 }}>
              <Typography component="h3" variant="h6" gutterBottom>
                Account Information
              </Typography>
              <Divider sx={{ mb: 2 }} />
              
              <Grid container spacing={2}>
                <Grid item xs={12} md={6}>
                  <TextField
                    label="Username"
                    value={user.username}
                    fullWidth
                    disabled
                    size="small"
                    helperText="Username cannot be changed"
                  />
                </Grid>
                <Grid item xs={12} md={6}>
                  <TextField
                    label="Email"
                    value={user.email}
                    fullWidth
                    disabled
                    size="small"
                    helperText="Email cannot be changed"
                  />
                </Grid>
                <Grid item xs={12} md={6}>
                  <TextField
                    label="Account Created"
                    value={new Date(user.created_at).toLocaleDateString()}
                    fullWidth
                    disabled
                    size="small"
                  />
                </Grid>
                <Grid item xs={12} md={6}>
                  <TextField
                    label="Last Login"
                    value={user.last_login_at 
                      ? new Date(user.last_login_at).toLocaleDateString()
                      : 'Never'
                    }
                    fullWidth
                    disabled
                    size="small"
                  />
                </Grid>
                <Grid item xs={12} md={6}>
                  <TextField
                    label="Login Count"
                    value={user.login_count}
                    fullWidth
                    disabled
                    size="small"
                  />
                </Grid>
                <Grid item xs={12} md={6}>
                  <TextField
                    label="Status"
                    value={user.is_active ? 'Active' : 'Inactive'}
                    fullWidth
                    disabled
                    size="small"
                  />
                </Grid>
              </Grid>
            </Paper>
          </Grid>
        )}

        {/* API Key Management - Superuser Only */}
        {isSuperuser && (
          <Grid item xs={12}>
            <Paper sx={{ p: 3 }}>
              <Typography component="h3" variant="h6" gutterBottom>
                API Key Management
              </Typography>
              <Divider sx={{ mb: 2 }} />
              
              <Grid container spacing={2} alignItems="center">
                <Grid item xs={12} md={8}>
                  <TextField
                    label="API Key"
                    value={showApiKey ? formData.api_key : '••••••••••••••••••••••••••••••••'}
                    fullWidth
                    disabled
                    size="small"
                    InputProps={{
                      endAdornment: (
                        <IconButton
                          onClick={() => setShowApiKey(!showApiKey)}
                          edge="end"
                        >
                          {showApiKey ? <VisibilityOffIcon /> : <VisibilityIcon />}
                        </IconButton>
                      ),
                    }}
                  />
                </Grid>
                <Grid item xs={12} md={4}>
                  <Button
                    variant="outlined"
                    startIcon={<RefreshIcon />}
                    onClick={generateNewApiKey}
                    fullWidth
                  >
                    Generate New Key
                  </Button>
                </Grid>
              </Grid>
              
              <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                Use this API key to authenticate API requests. Keep it secure and never share it publicly.
              </Typography>
            </Paper>
          </Grid>
        )}

        {/* Notification Preferences */}
        <Grid item xs={12} md={6}>
          <Paper sx={{ p: 3 }}>
            <Typography component="h3" variant="h6" gutterBottom>
              Notification Preferences
            </Typography>
            <Divider sx={{ mb: 2 }} />
            
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.notification_preferences?.email_notifications || false}
                    onChange={(e) => handleFieldChange('notification_preferences', {
                      ...formData.notification_preferences,
                      email_notifications: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Email Notifications"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.notification_preferences?.push_notifications || false}
                    onChange={(e) => handleFieldChange('notification_preferences', {
                      ...formData.notification_preferences,
                      push_notifications: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Push Notifications"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.notification_preferences?.task_updates || false}
                    onChange={(e) => handleFieldChange('notification_preferences', {
                      ...formData.notification_preferences,
                      task_updates: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Task Updates"
              />
            </Box>
          </Paper>
        </Grid>

        {/* Privacy Settings */}
        <Grid item xs={12} md={6}>
          <Paper sx={{ p: 3 }}>
            <Typography component="h3" variant="h6" gutterBottom>
              Privacy Settings
            </Typography>
            <Divider sx={{ mb: 2 }} />
            
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.privacy_settings?.profile_public ?? true}
                    onChange={(e) => handleFieldChange('privacy_settings', {
                      ...formData.privacy_settings,
                      profile_public: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Public Profile"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.privacy_settings?.show_avatar ?? true}
                    onChange={(e) => handleFieldChange('privacy_settings', {
                      ...formData.privacy_settings,
                      show_avatar: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Show Avatar"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.privacy_settings?.show_bio ?? true}
                    onChange={(e) => handleFieldChange('privacy_settings', {
                      ...formData.privacy_settings,
                      show_bio: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Show Bio"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.privacy_settings?.show_location ?? true}
                    onChange={(e) => handleFieldChange('privacy_settings', {
                      ...formData.privacy_settings,
                      show_location: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Show Location"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.privacy_settings?.show_website ?? true}
                    onChange={(e) => handleFieldChange('privacy_settings', {
                      ...formData.privacy_settings,
                      show_website: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Show Website"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.privacy_settings?.show_social ?? true}
                    onChange={(e) => handleFieldChange('privacy_settings', {
                      ...formData.privacy_settings,
                      show_social: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Show Social Links"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.privacy_settings?.show_memberships ?? true}
                    onChange={(e) => handleFieldChange('privacy_settings', {
                      ...formData.privacy_settings,
                      show_memberships: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Show Ecosystem Memberships"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.privacy_settings?.show_online_status ?? false}
                    onChange={(e) => handleFieldChange('privacy_settings', {
                      ...formData.privacy_settings,
                      show_online_status: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Show Online Status"
              />
              <Typography variant="caption" color="text.secondary" sx={{ mt: -1.5 }}>
                Lets members of your ecosystems see when you're active. Off by default; you always see your own status.
              </Typography>
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.privacy_settings?.activity_visible || false}
                    onChange={(e) => handleFieldChange('privacy_settings', {
                      ...formData.privacy_settings,
                      activity_visible: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Activity Visible to Others"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={formData.privacy_settings?.data_analytics || false}
                    onChange={(e) => handleFieldChange('privacy_settings', {
                      ...formData.privacy_settings,
                      data_analytics: e.target.checked
                    })}
                    disabled={!isEditing}
                  />
                }
                label="Allow Data Analytics"
              />
              <Typography variant="caption" color="text.secondary">
                These visibility controls are used by your public profile page.
              </Typography>
            </Box>
          </Paper>
        </Grid>
      </Grid>

      {/* Status Messages */}
      <Snackbar
        open={saveStatus === 'success' || saveStatus === 'error'}
        autoHideDuration={6000}
        onClose={() => setSaveStatus('idle')}
      >
        <Alert 
          severity={saveStatus === 'success' ? 'success' : 'error'}
          onClose={() => setSaveStatus('idle')}
        >
          {saveMessage}
        </Alert>
      </Snackbar>
    </Box>
  );
} 