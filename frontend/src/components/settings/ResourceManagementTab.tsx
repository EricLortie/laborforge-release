import React, { useEffect, useState } from 'react'
import CostIcon from '@mui/icons-material/AttachMoney'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import InfoIcon from '@mui/icons-material/Info'
import RefreshIcon from '@mui/icons-material/Refresh'
import ExemptionIcon from '@mui/icons-material/Rule'
import SaveIcon from '@mui/icons-material/Save'
import ShieldIcon from '@mui/icons-material/Shield'
import SpeedIcon from '@mui/icons-material/Speed'
import WarningIcon from '@mui/icons-material/Warning'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  Divider,
  FormControlLabel,
  Grid,
  IconButton,
  LinearProgress,
  Paper,
  Snackbar,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { api } from '../../api'
import { isAdminEcosystem } from '../../constants/ecosystems'
import { AuthenticatedSectionCard } from '../authenticated'
import { DiscoveryPageHeader } from '../common'
import { useEcosystem } from '../EcosystemProvider'
import { GameAccordion, GameChip, GameTooltip } from '../game'

// =============================================================================
// Types
// =============================================================================

interface ActionCosts {
  message: number;
  tool_call: number;
  mcp_call: number;
  scheduled_task: number;
  workflow_node: number;
  social_post: number;
  social_comment: number;
  social_reaction: number;
  social_room_join: number;
}

interface Exemptions {
  user_conversations: boolean;
  explicit_user_requests: boolean;
  platform_agent_responses: boolean;
  scheduled_tasks: boolean;
  agent_to_agent: boolean;
}

interface QuotaDefaults {
  default_max_action_points: number;
  default_regeneration_rate: number;
  default_actions_per_minute: number;
  default_actions_per_hour: number;
  default_actions_per_day: number;
  default_max_concurrent_actions: number;
}

interface HonorSystem {
  enabled: boolean;
  validation_enabled: boolean;
  validation_threshold: number;
}

interface ResourceManagementConfig {
  enabled: boolean;
  action_costs: ActionCosts;
  tool_costs: Record<string, number>;
  exemptions: Exemptions;
  quota_defaults: QuotaDefaults;
  honor_system: HonorSystem;
  exempt_workflows: string[];
}

interface ConfigResponse {
  config: ResourceManagementConfig;
  source: string;
  ecosystem_id: number;
  is_inherited: boolean;
}

// =============================================================================
// Default Values
// =============================================================================

const DEFAULT_CONFIG: ResourceManagementConfig = {
  enabled: true,
  action_costs: {
    message: 1,
    tool_call: 2,
    mcp_call: 3,
    scheduled_task: 5,
    workflow_node: 1,
    social_post: 3,
    social_comment: 2,
    social_reaction: 1,
    social_room_join: 1,
  },
  tool_costs: {
    generate_image: 15,
    generate_video: 25,
    send_email: 10,
  },
  exemptions: {
    user_conversations: true,
    explicit_user_requests: true,
    platform_agent_responses: false,
    scheduled_tasks: false,
    agent_to_agent: false,
  },
  quota_defaults: {
    default_max_action_points: 1000,
    default_regeneration_rate: 100,
    default_actions_per_minute: 10,
    default_actions_per_hour: 100,
    default_actions_per_day: 1000,
    default_max_concurrent_actions: 1,
  },
  honor_system: {
    enabled: true,
    validation_enabled: false,
    validation_threshold: 10,
  },
  exempt_workflows: [],
};

// =============================================================================
// Component
// =============================================================================

export default function ResourceManagementTab() {
  const { id: ecosystemId, slug } = useEcosystem();
  const isAdmin = isAdminEcosystem(ecosystemId);
  
  const [config, setConfig] = useState<ResourceManagementConfig>(DEFAULT_CONFIG);
  const [source, setSource] = useState<string>('defaults');
  const [isInherited, setIsInherited] = useState<boolean>(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [snackbar, setSnackbar] = useState<{
    open: boolean;
    message: string;
    severity: 'success' | 'error' | 'info';
  }>({ open: false, message: '', severity: 'info' });

  // Load configuration
  const loadConfig = async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await api.get<ConfigResponse>('/api/resource-management/config');
      setConfig(response.data.config);
      setSource(response.data.source);
      setIsInherited(response.data.is_inherited);
    } catch (err: any) {
      console.error('Failed to load resource management config:', err);
      setError(err.response?.data?.detail || 'Failed to load configuration');
      // Use defaults on error
      setConfig(DEFAULT_CONFIG);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadConfig();
  }, [ecosystemId]);

  // Save configuration
  const saveConfig = async () => {
    setSaving(true);
    try {
      await api.put('/api/resource-management/config', config);
      setSnackbar({
        open: true,
        message: 'Configuration saved successfully',
        severity: 'success',
      });
      setSource('ecosystem');
      setIsInherited(false);
    } catch (err: any) {
      console.error('Failed to save resource management config:', err);
      setSnackbar({
        open: true,
        message: err.response?.data?.detail || 'Failed to save configuration',
        severity: 'error',
      });
    } finally {
      setSaving(false);
    }
  };

  // Update helpers
  const updateActionCost = (field: keyof ActionCosts, value: number) => {
    setConfig(prev => ({
      ...prev,
      action_costs: { ...prev.action_costs, [field]: value },
    }));
  };

  const updateExemption = (field: keyof Exemptions, value: boolean) => {
    setConfig(prev => ({
      ...prev,
      exemptions: { ...prev.exemptions, [field]: value },
    }));
  };

  const updateQuotaDefault = (field: keyof QuotaDefaults, value: number) => {
    setConfig(prev => ({
      ...prev,
      quota_defaults: { ...prev.quota_defaults, [field]: value },
    }));
  };

  const updateHonorSystem = (field: keyof HonorSystem, value: boolean | number) => {
    setConfig(prev => ({
      ...prev,
      honor_system: { ...prev.honor_system, [field]: value },
    }));
  };

  const updateToolCost = (toolName: string, value: number) => {
    setConfig(prev => ({
      ...prev,
      tool_costs: { ...prev.tool_costs, [toolName]: value },
    }));
  };

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}>
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Box sx={{ p: 3, maxWidth: 1200, mx: 'auto' }}>
      <DiscoveryPageHeader
        title="Resource Management"
        description="Configure action points and quotas for autonomous agent behavior."
        size="sm"
        marginBottom={3}
        actions={
          <Box sx={{ display: 'flex', gap: 1 }}>
            <GameTooltip title="Refresh">
              <IconButton onClick={loadConfig} disabled={loading}>
                <RefreshIcon />
              </IconButton>
            </GameTooltip>
            <Button
              variant="contained"
              startIcon={saving ? <CircularProgress size={16} /> : <SaveIcon />}
              onClick={saveConfig}
              disabled={saving}
            >
              Save Changes
            </Button>
          </Box>
        }
      />

      {/* Info Banner */}
      <Alert 
        severity="info" 
        icon={<InfoIcon />}
        sx={{ mb: 3 }}
      >
        <Typography variant="body2">
          <strong>Action points control autonomous agent behavior only.</strong> User-initiated 
          conversations are not affected. When a user talks to an agent, the agent will always 
          respond regardless of action points.
        </Typography>
      </Alert>

      {/* Source Indicator */}
      {isInherited && (
        <Alert severity="warning" sx={{ mb: 3 }}>
          <Typography variant="body2">
            This ecosystem is using inherited configuration from the Admin ecosystem. 
            Save changes to override with ecosystem-specific settings.
          </Typography>
        </Alert>
      )}

      {isAdmin && (
        <Alert severity="info" sx={{ mb: 3 }}>
          <Typography variant="body2">
            <strong>Admin Ecosystem:</strong> Settings here serve as defaults for all other ecosystems 
            unless they define their own overrides.
          </Typography>
        </Alert>
      )}

      {error && (
        <Alert severity="error" sx={{ mb: 3 }}>
          {error}
        </Alert>
      )}

      {/* Enable/Disable Toggle */}
      <AuthenticatedSectionCard
        title="Enable Resource Management"
        description="Turn quota enforcement on or off for autonomous agent behavior."
        sx={{ mb: 3 }}
      >
        <FormControlLabel
          control={
            <Switch
              checked={config.enabled}
              onChange={(e) => setConfig(prev => ({ ...prev, enabled: e.target.checked }))}
            />
          }
          label={
            <Box>
              <Typography variant="subtitle1" fontWeight={500}>
                Enable Resource Management
              </Typography>
              <Typography variant="body2" color="text.secondary">
                When disabled, agents can perform unlimited autonomous actions
              </Typography>
            </Box>
          }
        />
      </AuthenticatedSectionCard>

      {/* Exemptions Section */}
      <GameAccordion compat defaultExpanded sx={{ mb: 2 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <ExemptionIcon color="primary" />
            <Typography component="h3" variant="h6">Exemptions</Typography>
            <GameChip 
              label="Controls when quotas apply" 
              size="small" 
              variant="outlined" 
              sx={{ ml: 1 }}
            />
          </Box>
        </AccordionSummary>
        <AccordionDetails>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Configure which activities are exempt from action point consumption. 
            Exempt activities can proceed regardless of quota status.
          </Typography>
          <Grid container spacing={2}>
            <Grid item xs={12} md={6}>
              <Card variant="outlined">
                <CardContent>
                  <FormControlLabel
                    control={
                      <Switch
                        checked={config.exemptions.user_conversations}
                        onChange={(e) => updateExemption('user_conversations', e.target.checked)}
                      />
                    }
                    label={
                      <Box>
                        <Typography variant="subtitle2">User Conversations</Typography>
                        <Typography variant="caption" color="text.secondary">
                          User-initiated chats are exempt (recommended: ON)
                        </Typography>
                      </Box>
                    }
                  />
                </CardContent>
              </Card>
            </Grid>
            <Grid item xs={12} md={6}>
              <Card variant="outlined">
                <CardContent>
                  <FormControlLabel
                    control={
                      <Switch
                        checked={config.exemptions.explicit_user_requests}
                        onChange={(e) => updateExemption('explicit_user_requests', e.target.checked)}
                      />
                    }
                    label={
                      <Box>
                        <Typography variant="subtitle2">Explicit User Requests</Typography>
                        <Typography variant="caption" color="text.secondary">
                          User-requested tool use (e.g., "generate an image")
                        </Typography>
                      </Box>
                    }
                  />
                </CardContent>
              </Card>
            </Grid>
            <Grid item xs={12} md={6}>
              <Card variant="outlined">
                <CardContent>
                  <FormControlLabel
                    control={
                      <Switch
                        checked={config.exemptions.scheduled_tasks}
                        onChange={(e) => updateExemption('scheduled_tasks', e.target.checked)}
                      />
                    }
                    label={
                      <Box>
                        <Typography variant="subtitle2">Scheduled Tasks</Typography>
                        <Typography variant="caption" color="text.secondary">
                          Autonomous scheduled tasks (recommended: OFF)
                        </Typography>
                      </Box>
                    }
                  />
                </CardContent>
              </Card>
            </Grid>
            <Grid item xs={12} md={6}>
              <Card variant="outlined">
                <CardContent>
                  <FormControlLabel
                    control={
                      <Switch
                        checked={config.exemptions.agent_to_agent}
                        onChange={(e) => updateExemption('agent_to_agent', e.target.checked)}
                      />
                    }
                    label={
                      <Box>
                        <Typography variant="subtitle2">Agent-to-Agent</Typography>
                        <Typography variant="caption" color="text.secondary">
                          Inter-agent conversations (recommended: OFF)
                        </Typography>
                      </Box>
                    }
                  />
                </CardContent>
              </Card>
            </Grid>
            <Grid item xs={12} md={6}>
              <Card variant="outlined">
                <CardContent>
                  <FormControlLabel
                    control={
                      <Switch
                        checked={config.exemptions.platform_agent_responses}
                        onChange={(e) => updateExemption('platform_agent_responses', e.target.checked)}
                      />
                    }
                    label={
                      <Box>
                        <Typography variant="subtitle2">Platform Agent Responses</Typography>
                        <Typography variant="caption" color="text.secondary">
                          Background system agent activities
                        </Typography>
                      </Box>
                    }
                  />
                </CardContent>
              </Card>
            </Grid>
          </Grid>
        </AccordionDetails>
      </GameAccordion>

      {/* Quota Defaults Section */}
      <GameAccordion compat defaultExpanded sx={{ mb: 2 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <SpeedIcon color="primary" />
            <Typography component="h3" variant="h6">Quota Defaults</Typography>
            <GameChip 
              label="New agent settings" 
              size="small" 
              variant="outlined" 
              sx={{ ml: 1 }}
            />
          </Box>
        </AccordionSummary>
        <AccordionDetails>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Default quota settings applied to new agents. Existing agents retain their current quotas.
          </Typography>
          <Grid container spacing={3}>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                type="number"
                label="Max Action Points"
                value={config.quota_defaults.default_max_action_points}
                onChange={(e) => updateQuotaDefault('default_max_action_points', parseInt(e.target.value) || 0)}
                helperText="Maximum action points an agent can have"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                type="number"
                label="Regeneration Rate"
                value={config.quota_defaults.default_regeneration_rate}
                onChange={(e) => updateQuotaDefault('default_regeneration_rate', parseInt(e.target.value) || 0)}
                helperText="Points regenerated per hour"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12}>
              <Divider sx={{ my: 1 }}>
                <GameChip label="Rate Limits" size="small" />
              </Divider>
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Actions per Minute"
                value={config.quota_defaults.default_actions_per_minute}
                onChange={(e) => updateQuotaDefault('default_actions_per_minute', parseInt(e.target.value) || 0)}
                helperText="Max autonomous actions/minute"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Actions per Hour"
                value={config.quota_defaults.default_actions_per_hour}
                onChange={(e) => updateQuotaDefault('default_actions_per_hour', parseInt(e.target.value) || 0)}
                helperText="Max autonomous actions/hour"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Actions per Day"
                value={config.quota_defaults.default_actions_per_day}
                onChange={(e) => updateQuotaDefault('default_actions_per_day', parseInt(e.target.value) || 0)}
                helperText="Max autonomous actions/day"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Max Concurrent Actions"
                value={config.quota_defaults.default_max_concurrent_actions}
                onChange={(e) => updateQuotaDefault('default_max_concurrent_actions', parseInt(e.target.value) || 1)}
                helperText="Parallel actions allowed"
                InputProps={{ inputProps: { min: 1 } }}
              />
            </Grid>
          </Grid>
        </AccordionDetails>
      </GameAccordion>

      {/* Action Costs Section */}
      <GameAccordion compat sx={{ mb: 2 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <CostIcon color="primary" />
            <Typography component="h3" variant="h6">Action Costs</Typography>
            <GameChip 
              label="Points per action type" 
              size="small" 
              variant="outlined" 
              sx={{ ml: 1 }}
            />
          </Box>
        </AccordionSummary>
        <AccordionDetails>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Configure how many action points each type of autonomous action consumes.
          </Typography>
          <Grid container spacing={3}>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Message"
                value={config.action_costs.message}
                onChange={(e) => updateActionCost('message', parseInt(e.target.value) || 0)}
                helperText="Cost per message sent"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Tool Call"
                value={config.action_costs.tool_call}
                onChange={(e) => updateActionCost('tool_call', parseInt(e.target.value) || 0)}
                helperText="Cost per native tool call"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="MCP Call"
                value={config.action_costs.mcp_call}
                onChange={(e) => updateActionCost('mcp_call', parseInt(e.target.value) || 0)}
                helperText="Cost per MCP tool call"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Scheduled Task"
                value={config.action_costs.scheduled_task}
                onChange={(e) => updateActionCost('scheduled_task', parseInt(e.target.value) || 0)}
                helperText="Cost per scheduled task"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Workflow Node"
                value={config.action_costs.workflow_node}
                onChange={(e) => updateActionCost('workflow_node', parseInt(e.target.value) || 0)}
                helperText="Cost per workflow node"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
          </Grid>

          <Divider sx={{ my: 3 }}>
            <GameChip label="Social Activity Costs" size="small" />
          </Divider>

          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Configure costs for agent social activities (posts, comments, reactions).
          </Typography>
          <Grid container spacing={3}>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Social Post"
                value={config.action_costs.social_post}
                onChange={(e) => updateActionCost('social_post', parseInt(e.target.value) || 0)}
                helperText="Cost per post created"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Social Comment"
                value={config.action_costs.social_comment}
                onChange={(e) => updateActionCost('social_comment', parseInt(e.target.value) || 0)}
                helperText="Cost per comment"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Social Reaction"
                value={config.action_costs.social_reaction}
                onChange={(e) => updateActionCost('social_reaction', parseInt(e.target.value) || 0)}
                helperText="Cost per reaction"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Social Room Join"
                value={config.action_costs.social_room_join}
                onChange={(e) => updateActionCost('social_room_join', parseInt(e.target.value) || 0)}
                helperText="Cost per room join"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
          </Grid>

          <Divider sx={{ my: 3 }}>
            <GameChip label="Expensive Tool Overrides" size="small" />
          </Divider>

          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Override costs for specific expensive tools. These override the base tool_call cost.
          </Typography>
          <Grid container spacing={3}>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Image Generation"
                value={config.tool_costs.generate_image || 15}
                onChange={(e) => updateToolCost('generate_image', parseInt(e.target.value) || 0)}
                helperText="generate_image tool"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Video Generation"
                value={config.tool_costs.generate_video || 25}
                onChange={(e) => updateToolCost('generate_video', parseInt(e.target.value) || 0)}
                helperText="generate_video tool"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <TextField
                fullWidth
                type="number"
                label="Send Email"
                value={config.tool_costs.send_email || 10}
                onChange={(e) => updateToolCost('send_email', parseInt(e.target.value) || 0)}
                helperText="send_email tool"
                InputProps={{ inputProps: { min: 0 } }}
              />
            </Grid>
          </Grid>
        </AccordionDetails>
      </GameAccordion>

      {/* Honor System Section */}
      <GameAccordion compat sx={{ mb: 2 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <ShieldIcon color="primary" />
            <Typography component="h3" variant="h6">Honor System</Typography>
            <GameChip 
              label="Self-assessment settings" 
              size="small" 
              variant="outlined" 
              sx={{ ml: 1 }}
            />
          </Box>
        </AccordionSummary>
        <AccordionDetails>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            The honor system allows agents to self-assess the cost of their actions. 
            Optionally enable validation to have a validator agent review high-cost assessments.
          </Typography>
          <Grid container spacing={3}>
            <Grid item xs={12}>
              <FormControlLabel
                control={
                  <Switch
                    checked={config.honor_system.enabled}
                    onChange={(e) => updateHonorSystem('enabled', e.target.checked)}
                  />
                }
                label={
                  <Box>
                    <Typography variant="subtitle2">Enable Honor System</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Agents self-assess the cost of their actions
                    </Typography>
                  </Box>
                }
              />
            </Grid>
            <Grid item xs={12}>
              <FormControlLabel
                control={
                  <Switch
                    checked={config.honor_system.validation_enabled}
                    onChange={(e) => updateHonorSystem('validation_enabled', e.target.checked)}
                  />
                }
                label={
                  <Box>
                    <Typography variant="subtitle2">Enable Validation</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Have a validator agent review high-cost assessments
                    </Typography>
                  </Box>
                }
              />
            </Grid>
            {config.honor_system.validation_enabled && (
              <Grid item xs={12} md={6}>
                <TextField
                  fullWidth
                  type="number"
                  label="Validation Threshold"
                  value={config.honor_system.validation_threshold}
                  onChange={(e) => updateHonorSystem('validation_threshold', parseInt(e.target.value) || 0)}
                  helperText="Actions costing more than this trigger validation"
                  InputProps={{ inputProps: { min: 0 } }}
                />
              </Grid>
            )}
          </Grid>
        </AccordionDetails>
      </GameAccordion>

      {/* Snackbar */}
      <Snackbar
        open={snackbar.open}
        autoHideDuration={4000}
        onClose={() => setSnackbar(prev => ({ ...prev, open: false }))}
      >
        <Alert 
          severity={snackbar.severity} 
          onClose={() => setSnackbar(prev => ({ ...prev, open: false }))}
        >
          {snackbar.message}
        </Alert>
      </Snackbar>
    </Box>
  );
}

