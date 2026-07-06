import React from 'react'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Paper,
  TextField,
  Typography
} from '@mui/material'
import { api } from '../../api'
import { useEcosystem } from '../../components/EcosystemProvider'
import { useSettings } from '../../contexts/SettingsContext'
import type { Agent } from '../../types'
import { useDebouncedFieldUpdate } from '../../utils/formUtils'
import AgentCheckinConfigSection from './AgentCheckinConfigSection'
import ApexLandingSelector from './ApexLandingSelector'


interface SystemConfigurationTabProps {
  form: any;
  agents: Agent[];
  onFieldChange: (field: string, value: any) => void;
  onNestedFieldChange: (path: string[], value: any) => void;
}

export default function SystemConfigurationTab({
  form,
  agents,
  onFieldChange,
  onNestedFieldChange
}: SystemConfigurationTabProps) {
  const { 
    id: ecosystemId,
    system_prompt: ecosystemSystemPrompt
  } = useEcosystem();
  
  const { updateFormField } = useSettings();
  const debouncedFieldUpdate = useDebouncedFieldUpdate(updateFormField, 300);

  const [triggering, setTriggering] = React.useState<'none' | 'checkin' | 'autonomy'>('none');
  const [triggerMessage, setTriggerMessage] = React.useState<{ type: 'success' | 'error'; text: string } | null>(null);

  const triggerSystemAgentOps = async (taskType: 'agent_check_in' | 'agent_autonomy_moment') => {
    try {
      setTriggerMessage(null);
      setTriggering(taskType === 'agent_check_in' ? 'checkin' : 'autonomy');
      const resp = await api.post(`/api/scheduler/agent-ops/system/trigger`, { task_type: taskType });
      const triggered = resp?.data?.triggered ?? 0;
      const skipped = resp?.data?.skipped_paused ?? 0;
      setTriggerMessage({ type: 'success', text: `Queued ${triggered} tasks (${skipped} paused)` });
    } catch (e: any) {
      setTriggerMessage({ type: 'error', text: e?.response?.data?.detail || e?.message || 'Failed to trigger tasks' });
    } finally {
      setTriggering('none');
    }
  };

  return (
    <Box>
      <Typography component="h3" variant="h6" gutterBottom>
        System Configuration
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
        Configure system-wide defaults that propagate to all ecosystems.
      </Typography>
      
      {/* Cascade Warning Banner */}
      <Alert severity="warning" sx={{ mb: 3 }}>
        <Typography variant="body2" sx={{ fontWeight: 600, mb: 1 }}>
          System Configuration - Cascade Behavior
        </Typography>
        <Typography variant="body2">
          Settings on this page apply to <strong>Ecosystem 1 (Admin)</strong> and automatically cascade to all other 
          ecosystems unless they have their own overrides. For ecosystem-specific settings, use the 
          <strong> Ecosystem Settings</strong> tab.
        </Typography>
      </Alert>

      {/* System Prompts */}
      <Paper sx={{ p: 3, mb: 3 }}>
        <Typography component="h3" variant="h6" gutterBottom>
          System Prompt
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          The default system prompt used by all agents. This provides foundational context about the platform architecture and agent capabilities.
        </Typography>
        <TextField
          label="System Prompt"
          value={ecosystemSystemPrompt || ''}
          onChange={(e) => debouncedFieldUpdate('system_prompt', e.target.value)}
          fullWidth
          multiline
          rows={6}
          placeholder="Enter the default system prompt for all agents..."
        />
      </Paper>

      {/* Apex Landing Page selector (page-as-data — DYNAMIC_PAGES.md) */}
      <ApexLandingSelector />

      {/* Agent Check-In Configuration (System Default) */}
      <Paper sx={{ p: 3 }}>
        <Typography component="h3" variant="h6" gutterBottom>
          Agent Check-In Defaults
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Configure the default check-in behavior for agents across all ecosystems. 
          Individual ecosystems can override these settings in their Ecosystem Settings.
        </Typography>
        <AgentCheckinConfigSection ecosystemId={ecosystemId} isSystemLevel={true} />
      </Paper>

      {/* Trigger Scheduled Agent Ops (System) */}
      <Paper sx={{ p: 3, mt: 3 }}>
        <Typography component="h3" variant="h6" gutterBottom>
          Trigger Scheduled Agent Work (System)
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Queue existing agent check-ins and autonomy moments immediately across all ecosystems (superuser only).
        </Typography>
        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          <Button
            variant="contained"
            onClick={() => triggerSystemAgentOps('agent_check_in')}
            disabled={triggering !== 'none'}
            startIcon={triggering === 'checkin' ? <CircularProgress size={16} /> : null}
          >
            Run check-ins now
          </Button>
          <Button
            variant="contained"
            onClick={() => triggerSystemAgentOps('agent_autonomy_moment')}
            disabled={triggering !== 'none'}
            startIcon={triggering === 'autonomy' ? <CircularProgress size={16} /> : null}
          >
            Run autonomy moments now
          </Button>
        </Box>
        {triggerMessage && (
          <Alert severity={triggerMessage.type} sx={{ mt: 2 }}>
            {triggerMessage.text}
          </Alert>
        )}
      </Paper>
    </Box>
  );
}
