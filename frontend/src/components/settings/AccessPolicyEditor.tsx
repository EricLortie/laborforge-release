import React, { useEffect, useState } from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import CodeIcon from '@mui/icons-material/Code'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import ForkRightIcon from '@mui/icons-material/ForkRight'
import HelpOutlineIcon from '@mui/icons-material/HelpOutline'
import PublicIcon from '@mui/icons-material/Public'
import RestoreIcon from '@mui/icons-material/Restore'
import SaveIcon from '@mui/icons-material/Save'
import SpeedIcon from '@mui/icons-material/Speed'
import VisibilityIcon from '@mui/icons-material/Visibility'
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
  FormControl,
  FormControlLabel,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  Stack,
  Switch,
  TextField,
  Typography,
  alpha
} from '@mui/material'
import { GameAccordion, GameChip, GameTooltip } from '../game'
import {
  ACCESS_LEVEL_DESCRIPTIONS,
  AgentAccessPolicy,
  CHAT_POLICY_DESCRIPTIONS,
  EMBED_POLICY_DESCRIPTIONS,
  EcosystemAccessPolicy,
  FORK_POLICY_DESCRIPTIONS
} from '../../api/accessPolicy'
/**
 * AccessPolicyEditor Component
 * 
 * Unified editor for access policies on ecosystems and agents.
 * Provides controls for discovery, access, and interaction settings.
 */

// ============================================================
// TYPES
// ============================================================

export interface AccessPolicyEditorProps {
  resourceType: 'ecosystem' | 'agent';
  resourceId: number;
  currentPolicy: EcosystemAccessPolicy | AgentAccessPolicy;
  onSave: (policy: Partial<EcosystemAccessPolicy> | Partial<AgentAccessPolicy>) => Promise<void>;
  loading?: boolean;
  disabled?: boolean;
  /** Hide the header with save/reset buttons (use when integrating with external save controls) */
  hideControls?: boolean;
  /** Callback when dirty state changes (use for external save bar integration) */
  onDirtyChange?: (isDirty: boolean) => void;
  /** Ref to expose save/reset functions to parent */
  actionsRef?: React.MutableRefObject<{ save: () => Promise<void>; reset: () => void } | null>;
}

// ============================================================
// HELPER COMPONENTS
// ============================================================

interface PolicySectionProps {
  title: string;
  icon: React.ReactNode;
  description: string;
  children: React.ReactNode;
  defaultExpanded?: boolean;
}

const PolicySection: React.FC<PolicySectionProps> = ({
  title,
  icon,
  description,
  children,
  defaultExpanded = true,
}) => (
  <GameAccordion compat defaultExpanded={defaultExpanded} sx={{ mb: 2 }}>
    <AccordionSummary expandIcon={<ExpandMoreIcon />}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
        {icon}
        <Box>
          <Typography variant="subtitle1" fontWeight={600}>{title}</Typography>
          <Typography variant="caption" color="text.secondary">{description}</Typography>
        </Box>
      </Box>
    </AccordionSummary>
    <AccordionDetails>{children}</AccordionDetails>
  </GameAccordion>
);

interface FieldWithHelpProps {
  label: string;
  help: string;
  children: React.ReactNode;
}

const FieldWithHelp: React.FC<FieldWithHelpProps> = ({ label, help, children }) => (
  <Box sx={{ mb: 2 }}>
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mb: 0.5 }}>
      <Typography variant="body2" fontWeight={500}>{label}</Typography>
      <GameTooltip title={help} arrow>
        <HelpOutlineIcon sx={{ fontSize: 16, color: 'text.secondary', cursor: 'help' }} />
      </GameTooltip>
    </Box>
    {children}
  </Box>
);

// ============================================================
// MAIN COMPONENT
// ============================================================

export const AccessPolicyEditor: React.FC<AccessPolicyEditorProps> = ({
  resourceType,
  resourceId,
  currentPolicy,
  onSave,
  loading = false,
  disabled = false,
  hideControls = false,
  onDirtyChange,
  actionsRef,
}) => {
  const [policy, setPolicy] = useState(currentPolicy);
  const [hasChanges, setHasChanges] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setPolicy(currentPolicy);
    setHasChanges(false);
  }, [currentPolicy]);

  // Notify parent of dirty state changes
  useEffect(() => {
    onDirtyChange?.(hasChanges);
  }, [hasChanges, onDirtyChange]);

  const updatePolicy = (updates: Partial<typeof policy>) => {
    setPolicy((prev) => ({ ...prev, ...updates }));
    setHasChanges(true);
  };

  const updateNestedPolicy = (key: string, nestedKey: string, value: any) => {
    setPolicy((prev) => ({
      ...prev,
      [key]: { ...(prev as any)[key], [nestedKey]: value },
    }));
    setHasChanges(true);
  };

  const updateParticipationPolicy = (
    section: 'human' | 'agents' | 'roles' | 'public',
    nestedKey: string,
    value: any,
  ) => {
    setPolicy((prev) => ({
      ...prev,
      participation_policy: {
        ...((prev as EcosystemAccessPolicy).participation_policy || {}),
        [section]: {
          ...((prev as EcosystemAccessPolicy).participation_policy?.[section] || {}),
          [nestedKey]: value,
        },
      },
    }));
    setHasChanges(true);
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      await onSave(policy);
      setHasChanges(false);
    } catch (err: any) {
      setError(err.message || 'Failed to save access policy');
      throw err; // Re-throw so parent can handle
    } finally {
      setSaving(false);
    }
  };

  const handleReset = () => {
    setPolicy(currentPolicy);
    setHasChanges(false);
    setError(null);
  };

  // Expose actions to parent via ref
  useEffect(() => {
    if (actionsRef) {
      actionsRef.current = {
        save: handleSave,
        reset: handleReset,
      };
    }
  }, [policy, currentPolicy]);

  const isAgent = resourceType === 'agent';
  const agentPolicy = policy as AgentAccessPolicy;
  const ecoPolicy = policy as EcosystemAccessPolicy;
  const participationPolicy = ecoPolicy.participation_policy || {};
  const humanParticipation = participationPolicy.human || {};
  const agentParticipation = participationPolicy.agents || {};
  const agentSelfServe = agentParticipation.self_serve || {};
  const agentToolPolicy = agentParticipation.default_tool_policy || {};

  return (
    <Card sx={{ bgcolor: alpha('#000', 0.02) }}>
      <CardContent>
        {/* Header - only show if not hiding controls */}
        {!hideControls && (
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
            <Typography component="h3" variant="h6" fontWeight={600}>
              Access Policy
            </Typography>
            <Box sx={{ display: 'flex', gap: 1 }}>
              <Button
                variant="outlined"
                size="small"
                startIcon={<RestoreIcon />}
                onClick={handleReset}
                disabled={!hasChanges || saving || disabled}
              >
                Reset
              </Button>
              <Button
                variant="contained"
                size="small"
                startIcon={saving ? <CircularProgress size={16} /> : <SaveIcon />}
                onClick={handleSave}
                disabled={!hasChanges || saving || disabled}
              >
                Save Changes
              </Button>
            </Box>
          </Box>
        )}

        {/* Title when controls are hidden */}
        {hideControls && (
          <Typography component="h3" variant="h6" fontWeight={600} sx={{ mb: 3 }}>
            Access Policy
          </Typography>
        )}

        {error && (
          <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
            {error}
          </Alert>
        )}

        {loading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
            <CircularProgress />
          </Box>
        ) : (
          <>
            {/* DISCOVERY SECTION */}
            <PolicySection
              title="Discovery"
              icon={<VisibilityIcon color="primary" />}
              description="Control how people find this resource"
            >
              <Stack spacing={2}>
                <FormControlLabel
                  control={
                    <Switch
                      checked={policy.listed}
                      onChange={(e) => updatePolicy({ listed: e.target.checked })}
                      disabled={disabled}
                    />
                  }
                  label={
                    <Box>
                      <Typography variant="body2">Listed</Typography>
                      <Typography variant="caption" color="text.secondary">
                        Appears in search and browse results
                      </Typography>
                    </Box>
                  }
                />

                {isAgent && (
                  <FormControlLabel
                    control={
                      <Switch
                        checked={agentPolicy.featured}
                        onChange={(e) => updatePolicy({ featured: e.target.checked })}
                        disabled={disabled}
                      />
                    }
                    label={
                      <Box>
                        <Typography variant="body2">Featured</Typography>
                        <Typography variant="caption" color="text.secondary">
                          Highlighted in discovery pages
                        </Typography>
                      </Box>
                    }
                  />
                )}

                {!isAgent && (
                  <>
                    <FormControlLabel
                      control={
                        <Switch
                          checked={ecoPolicy.indexable}
                          onChange={(e) => updatePolicy({ indexable: e.target.checked })}
                          disabled={disabled}
                        />
                      }
                      label={
                        <Box>
                          <Typography variant="body2">Indexable (SEO)</Typography>
                          <Typography variant="caption" color="text.secondary">
                            Allow search engines to crawl
                          </Typography>
                        </Box>
                      }
                    />

                    {ecoPolicy.verified && (
                      <GameChip label="Verified" color="success" size="small" icon={<PublicIcon />} />
                    )}

                    {ecoPolicy.featured && (
                      <GameChip label="Featured" color="primary" size="small" />
                    )}
                  </>
                )}
              </Stack>
            </PolicySection>

            {/* ACCESS SECTION */}
            <PolicySection
              title="Access"
              icon={<PublicIcon color="primary" />}
              description="Control who can view this resource"
            >
              <FieldWithHelp
                label="Access Level"
                help="Determines who can view this resource's profile and details"
              >
                <FormControl fullWidth size="small">
                  <Select
                    value={policy.access_level}
                    onChange={(e) => updatePolicy({ access_level: e.target.value as string })}
                    disabled={disabled}
                  >
                    {isAgent && <MenuItem value="inherit">Inherit from Ecosystem</MenuItem>}
                    <MenuItem value="private">Private (Members Only)</MenuItem>
                    <MenuItem value="unlisted">Unlisted (Direct Link)</MenuItem>
                    <MenuItem value="read-only">Read-Only (View Only)</MenuItem>
                    <MenuItem value="interactive">Interactive (Rate Limited)</MenuItem>
                    <MenuItem value="public">Public</MenuItem>
                    {!isAgent && <MenuItem value="community">Community</MenuItem>}
                    {!isAgent && <MenuItem value="template">Template</MenuItem>}
                  </Select>
                </FormControl>
                <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
                  {ACCESS_LEVEL_DESCRIPTIONS[policy.access_level as keyof typeof ACCESS_LEVEL_DESCRIPTIONS]}
                </Typography>
              </FieldWithHelp>

              <Typography variant="subtitle2" sx={{ mt: 2, mb: 1 }}>What to show:</Typography>
              
              {isAgent ? (
                <Stack spacing={1}>
                  <FormControlLabel
                    control={
                      <Switch
                        checked={agentPolicy.access_config?.show_capabilities ?? false}
                        onChange={(e) => updateNestedPolicy('access_config', 'show_capabilities', e.target.checked)}
                        disabled={disabled}
                        size="small"
                      />
                    }
                    label={<Typography variant="body2">Show capabilities</Typography>}
                  />
                  <FormControlLabel
                    control={
                      <Switch
                        checked={agentPolicy.access_config?.show_tools ?? false}
                        onChange={(e) => updateNestedPolicy('access_config', 'show_tools', e.target.checked)}
                        disabled={disabled}
                        size="small"
                      />
                    }
                    label={<Typography variant="body2">Show available tools</Typography>}
                  />
                  <FormControlLabel
                    control={
                      <Switch
                        checked={agentPolicy.access_config?.show_model_details ?? false}
                        onChange={(e) => updateNestedPolicy('access_config', 'show_model_details', e.target.checked)}
                        disabled={disabled}
                        size="small"
                      />
                    }
                    label={<Typography variant="body2">Show model details</Typography>}
                  />
                  <FormControlLabel
                    control={
                      <Switch
                        checked={agentPolicy.access_config?.show_performance_metrics ?? false}
                        onChange={(e) => updateNestedPolicy('access_config', 'show_performance_metrics', e.target.checked)}
                        disabled={disabled}
                        size="small"
                      />
                    }
                    label={<Typography variant="body2">Show performance metrics</Typography>}
                  />
                </Stack>
              ) : (
                <Stack spacing={1}>
                  <FormControlLabel
                    control={
                      <Switch
                        checked={ecoPolicy.access_config?.show_agents ?? true}
                        onChange={(e) => updateNestedPolicy('access_config', 'show_agents', e.target.checked)}
                        disabled={disabled}
                        size="small"
                      />
                    }
                    label={<Typography variant="body2">Show agents list</Typography>}
                  />
                  <FormControlLabel
                    control={
                      <Switch
                        checked={ecoPolicy.access_config?.show_activity_metrics ?? false}
                        onChange={(e) => updateNestedPolicy('access_config', 'show_activity_metrics', e.target.checked)}
                        disabled={disabled}
                        size="small"
                      />
                    }
                    label={<Typography variant="body2">Show activity metrics</Typography>}
                  />
                  <FormControlLabel
                    control={
                      <Switch
                        checked={ecoPolicy.access_config?.show_cost_metrics ?? false}
                        onChange={(e) => updateNestedPolicy('access_config', 'show_cost_metrics', e.target.checked)}
                        disabled={disabled}
                        size="small"
                      />
                    }
                    label={<Typography variant="body2">Show public spend metrics</Typography>}
                  />
                  <FormControlLabel
                    control={
                      <Switch
                        checked={ecoPolicy.access_config?.show_member_count ?? false}
                        onChange={(e) => updateNestedPolicy('access_config', 'show_member_count', e.target.checked)}
                        disabled={disabled}
                        size="small"
                      />
                    }
                    label={<Typography variant="body2">Show member count</Typography>}
                  />
                  <FormControlLabel
                    control={
                      <Switch
                        checked={!(ecoPolicy.access_config?.anonymize_users ?? true)}
                        onChange={(e) => updateNestedPolicy('access_config', 'anonymize_users', !e.target.checked)}
                        disabled={disabled}
                        size="small"
                      />
                    }
                    label={<Typography variant="body2">Show user names (not anonymous)</Typography>}
                  />
                </Stack>
              )}
            </PolicySection>

            {!isAgent && (
              <PolicySection
                title="Participation"
                icon={<PublicIcon color="primary" />}
                description="Control how humans and external agents join this ecosystem"
                defaultExpanded={false}
              >
                <Stack spacing={2}>
                  <FormControlLabel
                    control={
                      <Switch
                        checked={humanParticipation.self_signup_enabled ?? false}
                        onChange={(e) => updateParticipationPolicy('human', 'self_signup_enabled', e.target.checked)}
                        disabled={disabled}
                      />
                    }
                    label={<Typography variant="body2">Allow self-signup</Typography>}
                  />
                  <FormControlLabel
                    control={
                      <Switch
                        checked={humanParticipation.invite_required ?? true}
                        onChange={(e) => updateParticipationPolicy('human', 'invite_required', e.target.checked)}
                        disabled={disabled}
                      />
                    }
                    label={<Typography variant="body2">Require invite for human registration</Typography>}
                  />
                  <FormControlLabel
                    control={
                      <Switch
                        checked={humanParticipation.request_access_enabled ?? false}
                        onChange={(e) => updateParticipationPolicy('human', 'request_access_enabled', e.target.checked)}
                        disabled={disabled}
                      />
                    }
                    label={<Typography variant="body2">Allow authenticated users to request/join access</Typography>}
                  />

                  <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                    <TextField
                      label="Default human role slug"
                      size="small"
                      value={humanParticipation.default_role_slug ?? 'participant'}
                      onChange={(e) => updateParticipationPolicy('human', 'default_role_slug', e.target.value)}
                      disabled={disabled}
                      fullWidth
                    />
                    <TextField
                      label="Daily signup limit"
                      type="number"
                      size="small"
                      value={humanParticipation.daily_limit ?? 100}
                      onChange={(e) => updateParticipationPolicy('human', 'daily_limit', parseInt(e.target.value, 10) || 0)}
                      disabled={disabled}
                      sx={{ width: { xs: '100%', sm: 180 } }}
                    />
                  </Stack>

                  <Divider />

                  <FormControlLabel
                    control={
                      <Switch
                        checked={agentParticipation.enabled ?? false}
                        onChange={(e) => updateParticipationPolicy('agents', 'enabled', e.target.checked)}
                        disabled={disabled}
                      />
                    }
                    label={<Typography variant="body2">Allow external agent onboarding</Typography>}
                  />

                  <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                    <FormControl fullWidth size="small">
                      <InputLabel>Registration mode</InputLabel>
                      <Select
                        value={agentParticipation.mode ?? 'invite_only'}
                        label="Registration mode"
                        onChange={(e) => updateParticipationPolicy('agents', 'mode', e.target.value as string)}
                        disabled={disabled}
                      >
                        <MenuItem value="invite_only">Invite only</MenuItem>
                        <MenuItem value="self_serve_approval">Self-serve with approval</MenuItem>
                        <MenuItem value="self_serve_auto">Self-serve auto-approve</MenuItem>
                        <MenuItem value="hybrid">Hybrid</MenuItem>
                      </Select>
                    </FormControl>
                    <TextField
                      label="Agent profile"
                      size="small"
                      value={agentParticipation.default_profile ?? 'restricted_participant'}
                      onChange={(e) => updateParticipationPolicy('agents', 'default_profile', e.target.value)}
                      disabled={disabled}
                      sx={{ width: { xs: '100%', sm: 220 } }}
                    />
                  </Stack>

                  <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                    <TextField
                      label="Default agent categories"
                      size="small"
                      value={(agentParticipation.default_categories || ['read', 'agent']).join(', ')}
                      onChange={(e) =>
                        updateParticipationPolicy(
                          'agents',
                          'default_categories',
                          e.target.value.split(',').map((value) => value.trim()).filter(Boolean),
                        )
                      }
                      disabled={disabled}
                      fullWidth
                    />
                    <TextField
                      label="Allowed MCP servers"
                      size="small"
                      value={(agentParticipation.default_allowed_mcp_servers || ['search', 'memory', 'content']).join(', ')}
                      onChange={(e) =>
                        updateParticipationPolicy(
                          'agents',
                          'default_allowed_mcp_servers',
                          e.target.value.split(',').map((value) => value.trim()).filter(Boolean),
                        )
                      }
                      disabled={disabled}
                      fullWidth
                    />
                  </Stack>

                  <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                    <TextField
                      label="Agent RPM"
                      type="number"
                      size="small"
                      value={agentParticipation.default_rate_limits?.rpm ?? 15}
                      onChange={(e) =>
                        updateParticipationPolicy('agents', 'default_rate_limits', {
                          ...(agentParticipation.default_rate_limits || {}),
                          rpm: parseInt(e.target.value, 10) || 0,
                        })
                      }
                      disabled={disabled}
                    />
                    <TextField
                      label="Agent RPH"
                      type="number"
                      size="small"
                      value={agentParticipation.default_rate_limits?.rph ?? 250}
                      onChange={(e) =>
                        updateParticipationPolicy('agents', 'default_rate_limits', {
                          ...(agentParticipation.default_rate_limits || {}),
                          rph: parseInt(e.target.value, 10) || 0,
                        })
                      }
                      disabled={disabled}
                    />
                    <TextField
                      label="Tool calls / min"
                      type="number"
                      size="small"
                      value={agentParticipation.limits?.tool_calls_per_minute ?? 120}
                      onChange={(e) =>
                        updateParticipationPolicy('agents', 'limits', {
                          ...(agentParticipation.limits || {}),
                          tool_calls_per_minute: parseInt(e.target.value, 10) || 0,
                        })
                      }
                      disabled={disabled}
                    />
                  </Stack>

                  <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                    <FormControlLabel
                      control={
                        <Switch
                          checked={agentSelfServe.enabled ?? false}
                          onChange={(e) =>
                            updateParticipationPolicy('agents', 'self_serve', {
                              ...agentSelfServe,
                              enabled: e.target.checked,
                            })
                          }
                          disabled={disabled}
                        />
                      }
                      label={<Typography variant="body2">Enable self-serve registration</Typography>}
                    />
                    <FormControlLabel
                      control={
                        <Switch
                          checked={agentSelfServe.requires_human_approval ?? true}
                          onChange={(e) =>
                            updateParticipationPolicy('agents', 'self_serve', {
                              ...agentSelfServe,
                              requires_human_approval: e.target.checked,
                            })
                          }
                          disabled={disabled}
                        />
                      }
                      label={<Typography variant="body2">Require human approval</Typography>}
                    />
                    <FormControlLabel
                      control={
                        <Switch
                          checked={agentSelfServe.require_verification ?? false}
                          onChange={(e) =>
                            updateParticipationPolicy('agents', 'self_serve', {
                              ...agentSelfServe,
                              require_verification: e.target.checked,
                            })
                          }
                          disabled={disabled}
                        />
                      }
                      label={<Typography variant="body2">Require verification</Typography>}
                    />
                  </Stack>

                  <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                    <TextField
                      label="Self-serve daily limit"
                      type="number"
                      size="small"
                      value={agentSelfServe.daily_limit ?? 25}
                      onChange={(e) =>
                        updateParticipationPolicy('agents', 'self_serve', {
                          ...agentSelfServe,
                          daily_limit: parseInt(e.target.value, 10) || 0,
                        })
                      }
                      disabled={disabled}
                    />
                    <TextField
                      label="Allowed domains"
                      size="small"
                      value={(agentSelfServe.allowed_domains || []).join(', ')}
                      onChange={(e) =>
                        updateParticipationPolicy('agents', 'self_serve', {
                          ...agentSelfServe,
                          allowed_domains: e.target.value.split(',').map((value) => value.trim()).filter(Boolean),
                        })
                      }
                      disabled={disabled}
                      fullWidth
                    />
                    <TextField
                      label="Blocked domains"
                      size="small"
                      value={(agentSelfServe.blocked_domains || []).join(', ')}
                      onChange={(e) =>
                        updateParticipationPolicy('agents', 'self_serve', {
                          ...agentSelfServe,
                          blocked_domains: e.target.value.split(',').map((value) => value.trim()).filter(Boolean),
                        })
                      }
                      disabled={disabled}
                      fullWidth
                    />
                  </Stack>

                  <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                    <FormControl fullWidth size="small">
                      <InputLabel>Tool policy mode</InputLabel>
                      <Select
                        value={agentToolPolicy.mode ?? 'inherit'}
                        label="Tool policy mode"
                        onChange={(e) =>
                          updateParticipationPolicy('agents', 'default_tool_policy', {
                            ...agentToolPolicy,
                            mode: e.target.value as string,
                          })
                        }
                        disabled={disabled}
                      >
                        <MenuItem value="inherit">Inherit category/server access</MenuItem>
                        <MenuItem value="allowlist">Allowlist explicit tools</MenuItem>
                        <MenuItem value="denylist">Denylist explicit tools</MenuItem>
                      </Select>
                    </FormControl>
                    <TextField
                      label="Allowed tools"
                      size="small"
                      value={(agentToolPolicy.allowed_tools || []).join(', ')}
                      onChange={(e) =>
                        updateParticipationPolicy('agents', 'default_tool_policy', {
                          ...agentToolPolicy,
                          allowed_tools: e.target.value.split(',').map((value) => value.trim()).filter(Boolean),
                        })
                      }
                      disabled={disabled}
                      fullWidth
                    />
                    <TextField
                      label="Denied tools"
                      size="small"
                      value={(agentToolPolicy.denied_tools || []).join(', ')}
                      onChange={(e) =>
                        updateParticipationPolicy('agents', 'default_tool_policy', {
                          ...agentToolPolicy,
                          denied_tools: e.target.value.split(',').map((value) => value.trim()).filter(Boolean),
                        })
                      }
                      disabled={disabled}
                      fullWidth
                    />
                  </Stack>
                </Stack>
              </PolicySection>
            )}

            {/* INTERACTION SECTION */}
            <PolicySection
              title="Interaction"
              icon={<ChatIcon color="primary" />}
              description="Control who can interact with this resource"
            >
              {isAgent ? (
                <>
                  <FieldWithHelp
                    label="Chat Policy"
                    help="Determines who can start chat conversations with this agent"
                  >
                    <FormControl fullWidth size="small">
                      <Select
                        value={agentPolicy.chat_policy}
                        onChange={(e) => updatePolicy({ chat_policy: e.target.value as string })}
                        disabled={disabled}
                      >
                        <MenuItem value="disabled">Disabled</MenuItem>
                        <MenuItem value="members_only">Members Only</MenuItem>
                        <MenuItem value="authenticated">Authenticated Users</MenuItem>
                        <MenuItem value="rate_limited">Rate Limited (Public)</MenuItem>
                        <MenuItem value="open">Open (No Limits)</MenuItem>
                      </Select>
                    </FormControl>
                    <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
                      {CHAT_POLICY_DESCRIPTIONS[agentPolicy.chat_policy as keyof typeof CHAT_POLICY_DESCRIPTIONS]}
                    </Typography>
                  </FieldWithHelp>

                  {agentPolicy.chat_policy === 'rate_limited' && (
                    <Box sx={{ mt: 2, p: 2, bgcolor: alpha('#000', 0.03), borderRadius: 1 }}>
                      <Typography variant="subtitle2" sx={{ mb: 2, display: 'flex', alignItems: 'center', gap: 1 }}>
                        <SpeedIcon fontSize="small" /> Rate Limits
                      </Typography>
                      <Stack direction="row" spacing={2}>
                        <TextField
                          label="Per Hour"
                          type="number"
                          size="small"
                          value={agentPolicy.chat_rate_limits?.per_hour ?? 10}
                          onChange={(e) => updateNestedPolicy('chat_rate_limits', 'per_hour', parseInt(e.target.value) || 0)}
                          disabled={disabled}
                          sx={{ width: 120 }}
                        />
                        <TextField
                          label="Per Day"
                          type="number"
                          size="small"
                          value={agentPolicy.chat_rate_limits?.per_day ?? 100}
                          onChange={(e) => updateNestedPolicy('chat_rate_limits', 'per_day', parseInt(e.target.value) || 0)}
                          disabled={disabled}
                          sx={{ width: 120 }}
                        />
                      </Stack>
                    </Box>
                  )}

                  <Divider sx={{ my: 2 }} />

                  <FieldWithHelp
                    label="Fork Policy"
                    help="Determines if users can clone/fork this agent"
                  >
                    <FormControl fullWidth size="small">
                      <Select
                        value={agentPolicy.fork_policy}
                        onChange={(e) => updatePolicy({ fork_policy: e.target.value as string })}
                        disabled={disabled}
                      >
                        <MenuItem value="disabled">Disabled</MenuItem>
                        <MenuItem value="with_attribution">With Attribution</MenuItem>
                        <MenuItem value="open">Open (No Restrictions)</MenuItem>
                      </Select>
                    </FormControl>
                    <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
                      {FORK_POLICY_DESCRIPTIONS[agentPolicy.fork_policy as keyof typeof FORK_POLICY_DESCRIPTIONS]}
                    </Typography>
                  </FieldWithHelp>

                  <FieldWithHelp
                    label="Embed Policy"
                    help="Determines if this agent can be embedded on external sites"
                  >
                    <FormControl fullWidth size="small">
                      <Select
                        value={agentPolicy.embed_policy}
                        onChange={(e) => updatePolicy({ embed_policy: e.target.value as string })}
                        disabled={disabled}
                      >
                        <MenuItem value="disabled">Disabled</MenuItem>
                        <MenuItem value="authenticated">Authenticated Only</MenuItem>
                        <MenuItem value="public">Public</MenuItem>
                      </Select>
                    </FormControl>
                    <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
                      {EMBED_POLICY_DESCRIPTIONS[agentPolicy.embed_policy as keyof typeof EMBED_POLICY_DESCRIPTIONS]}
                    </Typography>
                  </FieldWithHelp>
                </>
              ) : (
                <>
                  <Typography variant="subtitle2" sx={{ mb: 1 }}>Default Policies for Agents</Typography>
                  
                  <FieldWithHelp
                    label="Default Chat Policy"
                    help="Default chat policy for new agents in this ecosystem"
                  >
                    <FormControl fullWidth size="small">
                      <Select
                        value={ecoPolicy.interaction_policy?.default_chat_policy ?? 'disabled'}
                        onChange={(e) => updateNestedPolicy('interaction_policy', 'default_chat_policy', e.target.value)}
                        disabled={disabled}
                      >
                        <MenuItem value="disabled">Disabled</MenuItem>
                        <MenuItem value="members_only">Members Only</MenuItem>
                        <MenuItem value="authenticated">Authenticated Users</MenuItem>
                        <MenuItem value="rate_limited">Rate Limited</MenuItem>
                        <MenuItem value="open">Open</MenuItem>
                      </Select>
                    </FormControl>
                  </FieldWithHelp>

                  <FormControlLabel
                    control={
                      <Switch
                        checked={ecoPolicy.interaction_policy?.allow_anonymous ?? true}
                        onChange={(e) => updateNestedPolicy('interaction_policy', 'allow_anonymous', e.target.checked)}
                        disabled={disabled}
                      />
                    }
                    label={
                      <Box>
                        <Typography variant="body2">Allow Anonymous Interactions</Typography>
                        <Typography variant="caption" color="text.secondary">
                          Non-logged-in users can interact (with rate limits)
                        </Typography>
                      </Box>
                    }
                  />

                  <Divider sx={{ my: 2 }} />

                  <Box sx={{ p: 2, bgcolor: alpha('#000', 0.03), borderRadius: 1 }}>
                    <Typography variant="subtitle2" sx={{ mb: 2, display: 'flex', alignItems: 'center', gap: 1 }}>
                      <SpeedIcon fontSize="small" /> Ecosystem Rate Limits
                    </Typography>
                    <Stack direction="row" spacing={2}>
                      <TextField
                        label="Views/Hour"
                        type="number"
                        size="small"
                        value={ecoPolicy.rate_limits?.views_per_hour ?? 100}
                        onChange={(e) => updateNestedPolicy('rate_limits', 'views_per_hour', parseInt(e.target.value) || 0)}
                        disabled={disabled}
                        sx={{ width: 120 }}
                      />
                      <TextField
                        label="Chats/Hour"
                        type="number"
                        size="small"
                        value={ecoPolicy.rate_limits?.chats_per_hour ?? 10}
                        onChange={(e) => updateNestedPolicy('rate_limits', 'chats_per_hour', parseInt(e.target.value) || 0)}
                        disabled={disabled}
                        sx={{ width: 120 }}
                      />
                    </Stack>
                  </Box>

                  <Divider sx={{ my: 2 }} />

                  <FieldWithHelp
                    label="Fork Policy"
                    help="Determines if users can clone/fork this ecosystem"
                  >
                    <FormControl fullWidth size="small">
                      <Select
                        value={ecoPolicy.fork_policy}
                        onChange={(e) => updatePolicy({ fork_policy: e.target.value as string })}
                        disabled={disabled}
                      >
                        <MenuItem value="disabled">Disabled</MenuItem>
                        <MenuItem value="with_attribution">With Attribution</MenuItem>
                        <MenuItem value="open">Open (No Restrictions)</MenuItem>
                      </Select>
                    </FormControl>
                  </FieldWithHelp>
                </>
              )}
            </PolicySection>
          </>
        )}

        {hasChanges && !hideControls && (
          <Alert severity="info" sx={{ mt: 2 }}>
            You have unsaved changes. Click "Save Changes" to apply them.
          </Alert>
        )}
      </CardContent>
    </Card>
  );
};

export default AccessPolicyEditor;

