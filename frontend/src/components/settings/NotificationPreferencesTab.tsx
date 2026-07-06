import React, { useEffect, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Divider,
  FormControl,
  FormControlLabel,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Slider,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import NotificationsIcon from '@mui/icons-material/Notifications'
import ApprovalIcon from '@mui/icons-material/HowToVote'
import SoundIcon from '@mui/icons-material/VolumeUp'
import TimerIcon from '@mui/icons-material/Timer'
import VisibilityIcon from '@mui/icons-material/Visibility'
import { api } from '../../api'
import {
  getApprovalPreferences,
  updateApprovalPreferences,
  resetApprovalPreferences,
  type ApprovalPreferences,
  DEFAULT_APPROVAL_PREFERENCES
} from '../../api/approvalPreferences'
import { listScopedSubscriptionIndex } from '../../api/social'
import { useEcosystem } from '../EcosystemProvider'
import type { ScopedSubscriptionIndexItem } from '../../types/social'
import { GameTooltip } from '../game'
/**
 * NotificationPreferencesTab
 *
 * Settings page for notification preferences:
 * - Per-category toggles (7 categories)
 * - Channel preferences (in-app, email, push, SMS)
 * - Digest mode (immediate, hourly, daily)
 * - Approval request specific settings (toast behavior, urgency thresholds, auto-dismiss)
 * - Auto-save on change
 */

const CATEGORIES = [
  { value: 'system', label: 'System', description: 'Quota warnings, maintenance, platform updates' },
  { value: 'agent', label: 'Agent', description: 'Escalations, mentions, performance alerts' },
  { value: 'task', label: 'Task', description: 'Task completions, failures, assignments' },
  { value: 'workflow', label: 'Workflow', description: 'Workflow execution lifecycle events' },
  { value: 'conversation', label: 'Conversation', description: 'New messages, mentions in conversations' },
  { value: 'content', label: 'Content', description: 'Document processing, social follows, subscribed posts, and content updates' },
  { value: 'collaboration', label: 'Collaboration', description: 'Invitations, role changes, team updates' },
];

export default function NotificationPreferencesTab() {
  const { id: ecosystemId } = useEcosystem();
  const [preferences, setPreferences] = useState<Record<string, any>>({});
  const [approvalPrefs, setApprovalPrefs] = useState<ApprovalPreferences | null>(null);
  const [scopedSubscriptions, setScopedSubscriptions] = useState<ScopedSubscriptionIndexItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  useEffect(() => {
    fetchAllPreferences();
  }, [ecosystemId]);

  const fetchAllPreferences = async () => {
    if (!ecosystemId) return;

    try {
      setLoading(true);
      setError(null);

      // Fetch both notification preferences and approval preferences in parallel
      const [notifResponse, approvalResponse, scopedResponse] = await Promise.all([
        api.get('/api/notifications/preferences', {
          params: { ecosystem_id: ecosystemId },
        }),
        getApprovalPreferences(ecosystemId),
        listScopedSubscriptionIndex(),
      ]);

      setPreferences(notifResponse.data);
      setApprovalPrefs(approvalResponse);
      setScopedSubscriptions(scopedResponse);
    } catch (error) {
      console.error('Failed to fetch preferences:', error);
      setError('Failed to load notification preferences');
    } finally {
      setLoading(false);
    }
  };

  const updatePreference = async (category: string, key: string, value: any) => {
    try {
      setSaving(true);
      setError(null);
      setSuccess(false);

      const current = preferences[category] || {
        in_app_enabled: true,
        email_enabled: true,
        push_enabled: false,
        sms_enabled: false,
        digest_mode: 'immediate',
      };

      await api.put(`/api/notifications/preferences/${category}`, {
        ...current,
        [key]: value,
      }, {
        params: { ecosystem_id: ecosystemId },
      });

      setPreferences(prev => ({
        ...prev,
        [category]: { ...current, [key]: value },
      }));

      setSuccess(true);
      setTimeout(() => setSuccess(false), 2000);
    } catch (error) {
      console.error('Failed to update preference:', error);
      setError('Failed to save preference');
    } finally {
      setSaving(false);
    }
  };

  const resetPreferences = async () => {
    if (!confirm('Reset all notification preferences to defaults?')) return;

    try {
      setSaving(true);
      setError(null);

      await api.post('/api/notifications/preferences/reset', null, {
        params: { ecosystem_id: ecosystemId },
      });

      setPreferences({});
      setSuccess(true);
      setTimeout(() => setSuccess(false), 2000);
    } catch (error) {
      console.error('Failed to reset preferences:', error);
      setError('Failed to reset preferences');
    } finally {
      setSaving(false);
    }
  };

  // ==========================================================================
  // Approval Preferences Functions
  // ==========================================================================

  const updateApprovalPref = async <K extends keyof ApprovalPreferences>(
    key: K,
    value: ApprovalPreferences[K]
  ) => {
    if (!ecosystemId || !approvalPrefs) return;

    try {
      setSaving(true);
      setError(null);
      setSuccess(false);

      const updated = await updateApprovalPreferences(ecosystemId, {
        ...approvalPrefs,
        [key]: value,
      });

      setApprovalPrefs(updated);
      setSuccess(true);
      setTimeout(() => setSuccess(false), 2000);
    } catch (error) {
      console.error('Failed to update approval preference:', error);
      setError('Failed to save approval preference');
    } finally {
      setSaving(false);
    }
  };

  const resetApprovalPrefs = async () => {
    if (!ecosystemId) return;
    if (!confirm('Reset approval notification preferences to defaults?')) return;

    try {
      setSaving(true);
      setError(null);

      await resetApprovalPreferences(ecosystemId);
      const fresh = await getApprovalPreferences(ecosystemId);
      setApprovalPrefs(fresh);

      setSuccess(true);
      setTimeout(() => setSuccess(false), 2000);
    } catch (error) {
      console.error('Failed to reset approval preferences:', error);
      setError('Failed to reset approval preferences');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', py: 8 }}>
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Box sx={{ p: 3, maxWidth: 900, mx: 'auto' }}>
      {/* Header */}
      <Box sx={{ mb: 4 }}>
        <Typography variant="h5" fontWeight={700} gutterBottom>
          Notification Preferences
        </Typography>
        <Typography variant="body2" color="text.secondary">
          Choose how you want to be notified for different types of events
        </Typography>
        <Alert severity="info" sx={{ mt: 2 }}>
          Manage delivery defaults here. Follow, subscribe, and watch controls live on the relevant user, agent, ecosystem, workflow, job, issue, and MCP surfaces.
        </Alert>
        <Paper sx={{ mt: 2, p: 2 }}>
          <Typography variant="subtitle1" fontWeight={700} gutterBottom>
            Active subscriptions
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            Review the workflows, jobs, MCP servers, and issues you are following, subscribed to, or watching across the platform.
          </Typography>
          {scopedSubscriptions.length === 0 ? (
            <Typography variant="body2" color="text.secondary">
              You do not have any active subscriptions yet.
            </Typography>
          ) : (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
              {scopedSubscriptions.slice(0, 12).map((subscription) => (
                <Box
                  key={subscription.subscription_id}
                  sx={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    gap: 2,
                    flexWrap: 'wrap',
                    py: 1,
                    borderBottom: '1px solid',
                    borderColor: 'divider',
                  }}
                >
                  <Box>
                    <Typography variant="body2" fontWeight={600}>
                      {subscription.target.label}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      {subscription.target.vocabulary}
                    </Typography>
                  </Box>
                  <Typography variant="caption" color={subscription.enabled ? 'success.main' : 'text.secondary'}>
                    {subscription.enabled ? 'Enabled' : 'Disabled'}
                  </Typography>
                </Box>
              ))}
            </Box>
          )}
        </Paper>
      </Box>

      {/* Status Messages */}
      {error && (
        <Alert severity="error" sx={{ mb: 3 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      {success && (
        <Alert severity="success" sx={{ mb: 3 }}>
          Preferences saved successfully
        </Alert>
      )}

      {/* Reset Button */}
      <Box sx={{ mb: 3, textAlign: 'right' }}>
        <Button
          variant="outlined"
          size="small"
          onClick={resetPreferences}
          disabled={saving}
        >
          Reset to Defaults
        </Button>
      </Box>

      {/* Category Preferences */}
      {CATEGORIES.map(category => {
        const prefs = preferences[category.value] || {
          in_app_enabled: true,
          email_enabled: true,
          push_enabled: false,
          sms_enabled: false,
          digest_mode: 'immediate',
        };

        return (
          <Paper key={category.value} sx={{ p: 3, mb: 2 }}>
            <Typography component="h3" variant="h6" fontWeight={600} gutterBottom>
              {category.label}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              {category.description}
            </Typography>

            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
              {/* In-App Notifications */}
              <FormControlLabel
                control={
                  <Switch
                    checked={prefs.in_app_enabled}
                    onChange={(e) => updatePreference(category.value, 'in_app_enabled', e.target.checked)}
                    disabled={saving}
                  />
                }
                label="In-App Notifications"
              />

              {/* Email Notifications */}
              <FormControlLabel
                control={
                  <Switch
                    checked={prefs.email_enabled}
                    onChange={(e) => updatePreference(category.value, 'email_enabled', e.target.checked)}
                    disabled={saving}
                  />
                }
                label="Email Notifications"
              />

              {/* Push Notifications (Future) */}
              <FormControlLabel
                control={
                  <Switch
                    checked={prefs.push_enabled}
                    onChange={(e) => updatePreference(category.value, 'push_enabled', e.target.checked)}
                    disabled={saving}
                  />
                }
                label={
                  <Box>
                    <Typography variant="body2">Push Notifications</Typography>
                    <Typography variant="caption" color="text.secondary">(Coming soon)</Typography>
                  </Box>
                }
                disabled
              />

              {/* SMS Notifications (Future) */}
              <FormControlLabel
                control={
                  <Switch
                    checked={prefs.sms_enabled}
                    onChange={(e) => updatePreference(category.value, 'sms_enabled', e.target.checked)}
                    disabled={saving}
                  />
                }
                label={
                  <Box>
                    <Typography variant="body2">SMS Notifications</Typography>
                    <Typography variant="caption" color="text.secondary">(Coming soon)</Typography>
                  </Box>
                }
                disabled
              />

              {/* Digest Mode */}
              {(prefs.in_app_enabled || prefs.email_enabled) && (
                <FormControl sx={{ minWidth: 250, mt: 1 }} size="small">
                  <InputLabel>Delivery Mode</InputLabel>
                  <Select
                    value={prefs.digest_mode || 'immediate'}
                    onChange={(e) => updatePreference(category.value, 'digest_mode', e.target.value)}
                    label="Delivery Mode"
                    disabled={saving}
                  >
                    <MenuItem value="immediate">Immediate (real-time)</MenuItem>
                    <MenuItem value="hourly">Hourly Digest</MenuItem>
                    <MenuItem value="daily">Daily Digest</MenuItem>
                  </Select>
                </FormControl>
              )}
            </Box>
          </Paper>
        );
      })}

      {/* Approval Request Settings */}
      <Divider sx={{ my: 4 }} />

      <Box sx={{ mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <ApprovalIcon color="primary" />
          <Typography variant="h5" fontWeight={700}>
            Approval Request Settings
          </Typography>
        </Box>
        <Typography variant="body2" color="text.secondary">
          Configure how approval requests from agents are displayed
        </Typography>
      </Box>

      {approvalPrefs && (
        <>
          {/* Toast Display Settings */}
          <Paper sx={{ p: 3, mb: 2 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
              <NotificationsIcon fontSize="small" />
              <Typography component="h3" variant="h6" fontWeight={600}>
                Toast Notifications
              </Typography>
            </Box>

            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
              <FormControlLabel
                control={
                  <Switch
                    checked={approvalPrefs.toast_enabled}
                    onChange={(e) => updateApprovalPref('toast_enabled', e.target.checked)}
                    disabled={saving}
                  />
                }
                label="Show approval toasts in corner of screen"
              />

              {approvalPrefs.toast_enabled && (
                <>
                  <FormControl sx={{ minWidth: 250 }} size="small">
                    <InputLabel>Show Toast For</InputLabel>
                    <Select
                      value={approvalPrefs.toast_urgency_threshold}
                      onChange={(e) => updateApprovalPref('toast_urgency_threshold', e.target.value as ApprovalPreferences['toast_urgency_threshold'])}
                      label="Show Toast For"
                      disabled={saving}
                    >
                      <MenuItem value="all">All urgency levels</MenuItem>
                      <MenuItem value="high">High and Critical only</MenuItem>
                      <MenuItem value="critical">Critical only</MenuItem>
                      <MenuItem value="none">None (disable toasts)</MenuItem>
                    </Select>
                  </FormControl>

                  <FormControl sx={{ minWidth: 250 }} size="small">
                    <InputLabel>Toast Position</InputLabel>
                    <Select
                      value={approvalPrefs.toast_position}
                      onChange={(e) => updateApprovalPref('toast_position', e.target.value as ApprovalPreferences['toast_position'])}
                      label="Toast Position"
                      disabled={saving}
                    >
                      <MenuItem value="top-right">Top Right</MenuItem>
                      <MenuItem value="top-left">Top Left</MenuItem>
                      <MenuItem value="bottom-right">Bottom Right</MenuItem>
                      <MenuItem value="bottom-left">Bottom Left</MenuItem>
                    </Select>
                  </FormControl>

                  <Box>
                    <Typography variant="body2" gutterBottom>
                      Max Visible Toasts: {approvalPrefs.toast_max_visible}
                    </Typography>
                    <Slider
                      value={approvalPrefs.toast_max_visible}
                      onChange={(_, value) => updateApprovalPref('toast_max_visible', value as number)}
                      min={1}
                      max={10}
                      step={1}
                      marks
                      valueLabelDisplay="auto"
                      disabled={saving}
                      sx={{ maxWidth: 300 }}
                    />
                  </Box>
                </>
              )}
            </Box>
          </Paper>

          {/* Auto-Dismiss Settings */}
          <Paper sx={{ p: 3, mb: 2 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
              <TimerIcon fontSize="small" />
              <Typography component="h3" variant="h6" fontWeight={600}>
                Auto-Dismiss Timing
              </Typography>
            </Box>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              Set how long toasts stay visible before automatically dismissing. Leave empty to require manual dismiss.
            </Typography>

            <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 2 }}>
              <TextField
                label="Low Urgency (seconds)"
                type="number"
                size="small"
                value={approvalPrefs.auto_dismiss_low_seconds ?? ''}
                onChange={(e) => {
                  const val = e.target.value === '' ? null : parseInt(e.target.value, 10);
                  updateApprovalPref('auto_dismiss_low_seconds', val);
                }}
                placeholder="Never"
                inputProps={{ min: 5, max: 600 }}
                disabled={saving}
              />

              <TextField
                label="Normal Urgency (seconds)"
                type="number"
                size="small"
                value={approvalPrefs.auto_dismiss_normal_seconds ?? ''}
                onChange={(e) => {
                  const val = e.target.value === '' ? null : parseInt(e.target.value, 10);
                  updateApprovalPref('auto_dismiss_normal_seconds', val);
                }}
                placeholder="Never"
                inputProps={{ min: 5, max: 600 }}
                disabled={saving}
              />

              <TextField
                label="High Urgency (seconds)"
                type="number"
                size="small"
                value={approvalPrefs.auto_dismiss_high_seconds ?? ''}
                onChange={(e) => {
                  const val = e.target.value === '' ? null : parseInt(e.target.value, 10);
                  updateApprovalPref('auto_dismiss_high_seconds', val);
                }}
                placeholder="Never"
                inputProps={{ min: 5, max: 600 }}
                disabled={saving}
              />

              <TextField
                label="Critical Urgency (seconds)"
                type="number"
                size="small"
                value={approvalPrefs.auto_dismiss_critical_seconds ?? ''}
                onChange={(e) => {
                  const val = e.target.value === '' ? null : parseInt(e.target.value, 10);
                  updateApprovalPref('auto_dismiss_critical_seconds', val);
                }}
                placeholder="Never"
                inputProps={{ min: 5, max: 600 }}
                disabled={saving}
              />
            </Box>
          </Paper>

          {/* Sound Settings */}
          <Paper sx={{ p: 3, mb: 2 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
              <SoundIcon fontSize="small" />
              <Typography component="h3" variant="h6" fontWeight={600}>
                Sound Alerts
              </Typography>
            </Box>

            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
              <FormControlLabel
                control={
                  <Switch
                    checked={approvalPrefs.sound_enabled}
                    onChange={(e) => updateApprovalPref('sound_enabled', e.target.checked)}
                    disabled={saving}
                  />
                }
                label="Play sound for approval requests"
              />

              {approvalPrefs.sound_enabled && (
                <FormControl sx={{ minWidth: 250 }} size="small">
                  <InputLabel>Play Sound For</InputLabel>
                  <Select
                    value={approvalPrefs.sound_urgency_threshold}
                    onChange={(e) => updateApprovalPref('sound_urgency_threshold', e.target.value as ApprovalPreferences['sound_urgency_threshold'])}
                    label="Play Sound For"
                    disabled={saving}
                  >
                    <MenuItem value="all">All urgency levels</MenuItem>
                    <MenuItem value="high">High and Critical only</MenuItem>
                    <MenuItem value="critical">Critical only</MenuItem>
                    <MenuItem value="none">None (disable sounds)</MenuItem>
                  </Select>
                </FormControl>
              )}
            </Box>
          </Paper>

          {/* Display Settings */}
          <Paper sx={{ p: 3, mb: 2 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
              <VisibilityIcon fontSize="small" />
              <Typography component="h3" variant="h6" fontWeight={600}>
                In-Chat Display
              </Typography>
            </Box>

            <FormControlLabel
              control={
                <Switch
                  checked={approvalPrefs.show_in_chat_artifact}
                  onChange={(e) => updateApprovalPref('show_in_chat_artifact', e.target.checked)}
                  disabled={saving}
                />
              }
              label="Show approval requests as cards within conversation"
            />
          </Paper>

          {/* Reset Approval Preferences */}
          <Box sx={{ textAlign: 'right', mt: 2 }}>
            <Button
              variant="outlined"
              size="small"
              onClick={resetApprovalPrefs}
              disabled={saving}
            >
              Reset Approval Settings to Defaults
            </Button>
          </Box>
        </>
      )}

      {/* Info Footer */}
      <Box sx={{ mt: 4, p: 2, bgcolor: 'action.hover', borderRadius: 1 }}>
        <Typography variant="caption" color="text.secondary">
          <strong>Note:</strong> Digest mode groups notifications together and sends them at regular intervals.
          Immediate mode delivers notifications in real-time as they occur.
          Critical notifications (priority: critical) are always delivered immediately regardless of digest settings.
        </Typography>
      </Box>
    </Box>
  );
}

