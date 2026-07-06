import React, { useEffect, useState } from 'react'
import InfoIcon from '@mui/icons-material/Info'
import RefreshIcon from '@mui/icons-material/Refresh'
import SaveIcon from '@mui/icons-material/Save'
import SyncIcon from '@mui/icons-material/Sync'
import {
  Alert,
  Box,
  Button,
  FormControl,
  FormControlLabel,
  Grid,
  InputLabel,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { api } from '../../api'
import { GameChip, GameTooltip } from '../game'
/**
 * Agent Check-In Configuration Component
 * 
 * Configures automatic check-in intervals for agents.
 * Used in both System Configuration (as default) and Ecosystem Settings (as override).
 * 
 * Cascading behavior:
 * 1. System defaults (admin ecosystem ID 1)
 * 2. Ecosystem-level overrides
 * 3. Agent-level overrides (just enabled/disabled)
 */

interface AgentCheckinConfigProps {
  /**
   * Ecosystem ID for this config
   */
  ecosystemId: number;
  
  /**
   * Whether this is the system-level (admin ecosystem) config
   * If true, shows "System Default" messaging
   * If false, shows "Override" messaging with reset option
   */
  isSystemLevel?: boolean;
}

interface CheckinConfig {
  enabled: boolean;
  interval_hours: number;
  schedule_hour: number;
  include_tool_list: boolean;
}

/**
 * Agent Check-In Configuration Section
 * 
 * Provides UI for configuring agent self-check-in scheduled tasks.
 */
export default function AgentCheckinConfigSection({ 
  ecosystemId, 
  isSystemLevel = false 
}: AgentCheckinConfigProps) {
  const [config, setConfig] = useState<CheckinConfig>({
    enabled: true,
    interval_hours: 1,
    schedule_hour: 9,
    include_tool_list: true
  });
  const [systemConfig, setSystemConfig] = useState<CheckinConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [message, setMessage] = useState<{ type: 'success' | 'error' | 'info', text: string } | null>(null);
  const [hasOverride, setHasOverride] = useState(false);

  useEffect(() => {
    loadConfig();
  }, [ecosystemId]);

  const loadConfig = async () => {
    try {
      setLoading(true);
      setMessage(null);
      
      // Load current ecosystem config
      const response = await api.get(`/api/scheduler/agent-checkins/config`);
      setConfig(response.data);

      // If not system level, also load system default for comparison
      if (!isSystemLevel) {
        try {
          const systemResponse = await api.get(`/api/scheduler/agent-checkins/config/system`);
          setSystemConfig(systemResponse.data);
          
          // Check if current config differs from system (i.e., has override)
          const isOverridden = JSON.stringify(response.data) !== JSON.stringify(systemResponse.data);
          setHasOverride(isOverridden);
        } catch (err) {
          // System config endpoint might not exist yet, ignore
          console.debug('Could not load system config for comparison');
        }
      }
    } catch (error: any) {
      console.error('Error loading check-in config:', error);
      // Extract meaningful error message
      const errorMsg = error.response?.data?.detail || error.message || 'Failed to load check-in configuration';
      // Only show error if it's not a common "no config yet" scenario
      // The form will show with defaults, allowing user to save initial config
      if (error.response?.status !== 404) {
        setMessage({ type: 'error', text: typeof errorMsg === 'string' ? errorMsg : 'Failed to load configuration' });
      }
      // Keep default config values so form is still usable
    } finally {
      setLoading(false);
    }
  };

  const handleSave = async () => {
    try {
      setLoading(true);
      await api.put(`/api/scheduler/agent-checkins/config`, config);
      setMessage({ type: 'success', text: 'Check-in configuration saved successfully' });
      setHasOverride(true);
    } catch (error: any) {
      console.error('Error saving check-in config:', error);
      setMessage({ type: 'error', text: error.response?.data?.detail || 'Failed to save configuration' });
    } finally {
      setLoading(false);
    }
  };

  const handleResetToSystem = async () => {
    if (!systemConfig) return;
    
    try {
      setLoading(true);
      // Reset by saving the system config values
      await api.put(`/api/scheduler/agent-checkins/config`, systemConfig);
      setConfig(systemConfig);
      setHasOverride(false);
      setMessage({ type: 'info', text: 'Reset to system defaults' });
    } catch (error: any) {
      console.error('Error resetting check-in config:', error);
      setMessage({ type: 'error', text: 'Failed to reset configuration' });
    } finally {
      setLoading(false);
    }
  };

  const handleSync = async () => {
    try {
      setSyncing(true);
      const response = await api.post(`/api/scheduler/agent-checkins/sync`);
      setMessage({
        type: 'success',
        text: `Sync complete: ${response.data.tasks_created} created, ${response.data.tasks_updated} updated`
      });
    } catch (error: any) {
      console.error('Error syncing check-in tasks:', error);
      setMessage({ type: 'error', text: 'Failed to sync check-in tasks' });
    } finally {
      setSyncing(false);
    }
  };

  // Show minimal loading state only on initial load
  const [initialLoad, setInitialLoad] = useState(true);
  
  useEffect(() => {
    if (!loading && initialLoad) {
      setInitialLoad(false);
    }
  }, [loading, initialLoad]);

  if (loading && initialLoad) {
    return <Typography color="text.secondary">Loading check-in configuration...</Typography>;
  }

  return (
    <Box>
      {/* Status indicator for ecosystem-level config */}
      {!isSystemLevel && (
        <Box sx={{ mb: 2, display: 'flex', alignItems: 'center', gap: 1 }}>
          {hasOverride ? (
            <GameChip 
              label="Custom Override" 
              color="primary" 
              size="small" 
              variant="outlined"
            />
          ) : (
            <GameChip 
              label="Using System Default" 
              color="default" 
              size="small" 
              variant="outlined"
            />
          )}
          <GameTooltip title="Agent check-ins cascade from system defaults unless overridden at the ecosystem level">
            <InfoIcon fontSize="small" color="action" />
          </GameTooltip>
        </Box>
      )}

      <Grid container spacing={2}>
        <Grid item xs={12}>
          <FormControlLabel
            control={
              <Switch
                checked={config.enabled}
                onChange={(e) => setConfig({ ...config, enabled: e.target.checked })}
              />
            }
            label={isSystemLevel ? "Enable Agent Check-Ins (System Default)" : "Enable Agent Check-Ins"}
          />
          <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
            {isSystemLevel 
              ? "When enabled, agents across all ecosystems will receive periodic check-in prompts (unless overridden per-ecosystem)."
              : "When enabled, agents in this ecosystem will receive periodic check-in prompts to review their state and take action."
            }
          </Typography>
        </Grid>

        {config.enabled && (
          <>
            {/* Two-column layout for interval and schedule hour */}
            <Grid item xs={12} sm={config.interval_hours === 24 ? 6 : 12}>
              <FormControl fullWidth>
                <InputLabel>Check-In Interval</InputLabel>
                <Select
                  value={config.interval_hours}
                  label="Check-In Interval"
                  onChange={(e) => setConfig({ ...config, interval_hours: Number(e.target.value) })}
                >
                  <MenuItem value={1}>Every Hour</MenuItem>
                  <MenuItem value={2}>Every 2 Hours</MenuItem>
                  <MenuItem value={3}>Every 3 Hours</MenuItem>
                  <MenuItem value={4}>Every 4 Hours</MenuItem>
                  <MenuItem value={6}>Every 6 Hours</MenuItem>
                  <MenuItem value={8}>Every 8 Hours</MenuItem>
                  <MenuItem value={12}>Every 12 Hours</MenuItem>
                  <MenuItem value={24}>Daily</MenuItem>
                </Select>
              </FormControl>
            </Grid>

            {/* Schedule Hour - only shown for daily interval */}
            {config.interval_hours === 24 && (
              <Grid item xs={12} sm={6}>
                <TextField
                  fullWidth
                  type="number"
                  label="Schedule Hour"
                  value={config.schedule_hour}
                  onChange={(e) => setConfig({ ...config, schedule_hour: Number(e.target.value) })}
                  inputProps={{ min: 0, max: 23 }}
                  helperText="Hour of day (0-23) when daily check-in runs"
                />
              </Grid>
            )}

            {/* Include Tool List option */}
            <Grid item xs={12}>
              <FormControlLabel
                control={
                  <Switch
                    checked={config.include_tool_list}
                    onChange={(e) => setConfig({ ...config, include_tool_list: e.target.checked })}
                  />
                }
                label="Include Tool List in Check-In Prompts"
              />
              <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                When enabled, check-in prompts will include a list of available tools for the agent.
              </Typography>
            </Grid>
          </>
        )}

        <Grid item xs={12}>
          <Box sx={{ display: 'flex', gap: 2, mt: 2, flexWrap: 'wrap' }}>
            <Button
              variant="contained"
              onClick={handleSave}
              disabled={loading}
              startIcon={<SaveIcon />}
            >
              Save Configuration
            </Button>
            <Button
              variant="outlined"
              onClick={handleSync}
              disabled={syncing}
              startIcon={<SyncIcon />}
            >
              {syncing ? 'Syncing...' : 'Sync Check-In Tasks'}
            </Button>
            {!isSystemLevel && hasOverride && (
              <Button
                variant="outlined"
                color="secondary"
                onClick={handleResetToSystem}
                disabled={loading || !systemConfig}
                startIcon={<RefreshIcon />}
              >
                Reset to System Default
              </Button>
            )}
          </Box>
        </Grid>
      </Grid>

      {message && (
        <Alert
          severity={message.type}
          onClose={() => setMessage(null)}
          sx={{ mt: 2 }}
        >
          {message.text}
        </Alert>
      )}
      
      {/* Show info message when viewing defaults that haven't been customized */}
      {!loading && !message && !hasOverride && !isSystemLevel && (
        <Alert severity="info" sx={{ mt: 2 }}>
          Using system defaults. Save to create a custom configuration for this ecosystem.
        </Alert>
      )}
    </Box>
  );
}

