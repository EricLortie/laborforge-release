import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  Alert,
  Box,
  Divider,
  FormControlLabel,
  Grid,
  Paper,
  Stack,
  Switch,
  Typography
} from '@mui/material'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, getAgents } from '../../api'
import { isAdminEcosystem } from '../../constants/ecosystems'
import { useSettings } from '../../contexts/SettingsContext'
import AgentSelector from '../AgentSelector'
import { useEcosystem } from '../EcosystemProvider'
import { LoadingIndicator } from '../loading'
import { useSession } from '../SessionManager'
import { GameChip } from '../game'

type RoleKey =
  | 'summarizer'
  | 'auditor'
  | 'guard'
  | 'judge'
  | 'ethicist'
  | 'robopsychologist'
  | 'orchestrator'
  | 'moderator'
  | 'ontologist'
  | 'curator'
  | 'archivist';

interface RoleDefinition {
  key: RoleKey;
  label: string;
  description: string;
  defaultSlug: string;
}

interface RoleConfig {
  default_agent_slug?: string;
  allow_ecosystem_override?: boolean;
  override_enabled?: boolean;
  override_agent_id?: number;
}

type RoleConfigMap = Record<RoleKey, RoleConfig>;

const ROLE_DEFINITIONS: RoleDefinition[] = [
  {
    key: 'summarizer',
    label: 'Summarizer',
    description: 'Conversation summaries and escalation routing',
    defaultSlug: 'summarizer',
  },
  {
    key: 'auditor',
    label: 'Auditor',
    description: 'Compliance reviews and historical reporting',
    defaultSlug: 'auditor',
  },
  {
    key: 'guard',
    label: 'Guard',
    description: 'Security monitoring and incident response',
    defaultSlug: 'guard',
  },
  {
    key: 'judge',
    label: 'Judge',
    description: 'Verification and output quality review',
    defaultSlug: 'judge',
  },
  {
    key: 'ethicist',
    label: 'Ethicist',
    description: 'Consent, safety, and ethics escalation',
    defaultSlug: 'ethicist',
  },
  {
    key: 'robopsychologist',
    label: 'Robopsychologist',
    description: 'Agent performance coaching and remediation',
    defaultSlug: 'robopsychologist',
  },
  {
    key: 'orchestrator',
    label: 'Orchestrator',
    description: 'Multi-agent workflow coordination',
    defaultSlug: 'orchestrator',
  },
  {
    key: 'moderator',
    label: 'Moderator',
    description: 'Conversation routing and turn selection',
    defaultSlug: 'moderator',
  },
  {
    key: 'ontologist',
    label: 'Ontologist',
    description: 'Knowledge graph extraction and curation',
    defaultSlug: 'ontologist',
  },
  {
    key: 'curator',
    label: 'Curator',
    description: 'Contextual research and artifact surfacing',
    defaultSlug: 'curator',
  },
  {
    key: 'archivist',
    label: 'Archivist',
    description: 'Memory extraction and knowledge preservation',
    defaultSlug: 'archivist',
  },
];

const buildRoleDefaults = (): RoleConfigMap =>
  ROLE_DEFINITIONS.reduce((acc, role) => {
    acc[role.key] = {
      default_agent_slug: role.defaultSlug,
      allow_ecosystem_override: false,
      override_enabled: false,
    };
    return acc;
  }, {} as RoleConfigMap);

const mergeRoleConfigs = (base: RoleConfigMap, overrides: Record<string, RoleConfig>): RoleConfigMap => {
  const merged: RoleConfigMap = { ...base };
  Object.entries(overrides || {}).forEach(([key, value]) => {
    const roleKey = key as RoleKey;
    merged[roleKey] = {
      ...(merged[roleKey] || {}),
      ...(value || {}),
    };
  });
  return merged;
};

const cloneRoleConfig = (config: RoleConfigMap): RoleConfigMap =>
  JSON.parse(JSON.stringify(config)) as RoleConfigMap;

export default function SystemAgentRolesTab() {
  const queryClient = useQueryClient();
  const { id: ecosystemId, name: ecosystemName, settings: ecosystemSettings, userRole, refreshEcosystem } = useEcosystem();
  const { user } = useSession();
  const { setIsDirty, registerCustomSaveHandler, unregisterCustomSaveHandler } = useSettings();

  const isAdmin = isAdminEcosystem(ecosystemId);
  const isSuperuser = Boolean(user?.is_superuser);
  const canEdit = isSuperuser || userRole === 'admin' || userRole === 'owner';
  const canEditSystemDefaults = isAdmin && isSuperuser;

  const roleDefaults = useMemo(() => buildRoleDefaults(), []);

  const { data: roleSettingsResponse, isLoading: roleSettingsLoading, error: roleSettingsError } = useQuery({
    queryKey: ['ecosystem-settings', ecosystemId],
    queryFn: async () => {
      const response = await api.get(`/api/settings/ecosystems/${ecosystemId}/settings`);
      return response.data;
    },
    enabled: !!ecosystemId,
  });

  const { data: agents = [], isLoading: agentsLoading, error: agentsError } = useQuery({
    queryKey: ['agents', ecosystemId],
    queryFn: () => getAgents().then((resp) => resp.data),
    enabled: !!ecosystemId,
  });

  const effectiveRoles = useMemo(() => {
    const settingsRoles = roleSettingsResponse?.settings?.system_agent_roles?.roles || {};
    return mergeRoleConfigs(roleDefaults, settingsRoles);
  }, [roleDefaults, roleSettingsResponse]);

  const localRoles = useMemo(() => {
    const settingsRoles = ecosystemSettings?.system_agent_roles?.roles || {};
    return mergeRoleConfigs(roleDefaults, settingsRoles);
  }, [roleDefaults, ecosystemSettings]);

  const adminEditableConfig = useMemo(() => {
    const next: RoleConfigMap = { ...roleDefaults };
    ROLE_DEFINITIONS.forEach((role) => {
      const current = localRoles[role.key] || {};
      next[role.key] = {
        default_agent_slug: current.default_agent_slug || role.defaultSlug,
        allow_ecosystem_override: Boolean(current.allow_ecosystem_override),
      };
    });
    return next;
  }, [localRoles, roleDefaults]);

  const overrideEditableConfig = useMemo(() => {
    const next: RoleConfigMap = { ...roleDefaults };
    ROLE_DEFINITIONS.forEach((role) => {
      const current = localRoles[role.key] || {};
      next[role.key] = {
        override_enabled: Boolean(current.override_enabled),
        override_agent_id: current.override_agent_id ?? undefined,
      };
    });
    return next;
  }, [localRoles, roleDefaults]);

  const [adminConfig, setAdminConfig] = useState<RoleConfigMap>(adminEditableConfig);
  const [overrideConfig, setOverrideConfig] = useState<RoleConfigMap>(overrideEditableConfig);
  const initialConfigRef = useRef<RoleConfigMap | null>(null);
  const initializedRef = useRef(false);

  useEffect(() => {
    initializedRef.current = false;
  }, [ecosystemId]);

  useEffect(() => {
    if (!ecosystemId || roleSettingsLoading) {
      return;
    }
    if (initializedRef.current) {
      return;
    }
    if (isAdmin) {
      setAdminConfig(adminEditableConfig);
      initialConfigRef.current = cloneRoleConfig(adminEditableConfig);
    } else {
      setOverrideConfig(overrideEditableConfig);
      initialConfigRef.current = cloneRoleConfig(overrideEditableConfig);
    }
    setIsDirty(false);
    initializedRef.current = true;
  }, [
    adminEditableConfig,
    ecosystemId,
    isAdmin,
    overrideEditableConfig,
    roleSettingsLoading,
    setIsDirty,
  ]);

  const findAgentBySlug = (slug?: string) =>
    agents.find((agent: any) => String(agent.slug).toLowerCase() === String(slug || '').toLowerCase());

  const findAgentById = (agentId?: number) =>
    agents.find((agent: any) => agent.id === agentId);

  const updateAdminRole = (roleKey: RoleKey, updates: RoleConfig) => {
    setAdminConfig((prev) => ({
      ...prev,
      [roleKey]: {
        ...prev[roleKey],
        ...updates,
      },
    }));
    setIsDirty(true);
  };

  const updateOverrideRole = (roleKey: RoleKey, updates: RoleConfig) => {
    setOverrideConfig((prev) => ({
      ...prev,
      [roleKey]: {
        ...prev[roleKey],
        ...updates,
      },
    }));
    setIsDirty(true);
  };

  useEffect(() => {
    const saveHandler = async () => {
      if (!ecosystemId || !canEdit) {
        return;
      }

      const rolesToSave = isAdmin ? adminConfig : overrideConfig;
      const payloadRoles: Record<string, RoleConfig> = {};

      ROLE_DEFINITIONS.forEach((role) => {
        const roleConfig = rolesToSave[role.key] || {};
        if (isAdmin) {
          payloadRoles[role.key] = {
            default_agent_slug: roleConfig.default_agent_slug || role.defaultSlug,
            allow_ecosystem_override: Boolean(roleConfig.allow_ecosystem_override),
          };
        } else {
          const overridePayload: RoleConfig = {
            override_enabled: Boolean(roleConfig.override_enabled),
          };
          if (roleConfig.override_agent_id !== undefined) {
            overridePayload.override_agent_id = roleConfig.override_agent_id;
          }
          payloadRoles[role.key] = overridePayload;
        }
      });

      await api.put(`/api/admin/ecosystems/${ecosystemId}`, {
        settings: {
          system_agent_roles: {
            roles: payloadRoles,
          },
        },
      });

      await refreshEcosystem();
      queryClient.invalidateQueries({ queryKey: ['ecosystem-settings', ecosystemId] });
      initialConfigRef.current = cloneRoleConfig(rolesToSave);
      setIsDirty(false);
    };

    const resetHandler = () => {
      if (!initialConfigRef.current) {
        return;
      }
      if (isAdmin) {
        setAdminConfig(cloneRoleConfig(initialConfigRef.current));
      } else {
        setOverrideConfig(cloneRoleConfig(initialConfigRef.current));
      }
      setIsDirty(false);
    };

    registerCustomSaveHandler(saveHandler, resetHandler);
    return () => {
      unregisterCustomSaveHandler();
      setIsDirty(false);
    };
  }, [
    adminConfig,
    canEdit,
    ecosystemId,
    isAdmin,
    overrideConfig,
    queryClient,
    refreshEcosystem,
    registerCustomSaveHandler,
    setIsDirty,
    unregisterCustomSaveHandler,
  ]);

  if (roleSettingsLoading || agentsLoading) {
    return <LoadingIndicator message="Loading system agent roles..." />;
  }

  if (roleSettingsError || agentsError) {
    return (
      <Alert severity="error">
        {roleSettingsError instanceof Error
          ? roleSettingsError.message
          : agentsError instanceof Error
            ? agentsError.message
            : 'Failed to load system agent roles.'}
      </Alert>
    );
  }

  const displayRoles = isAdmin ? adminConfig : overrideConfig;
  const systemRoleConfig = isAdmin ? adminConfig : effectiveRoles;

  return (
    <Box>
      <Typography component="h3" variant="h6" gutterBottom>
        Platform Agent Roles
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
        Map platform roles to system agents. Admin defaults cascade to all ecosystems, with optional
        ecosystem-specific overrides when enabled.
      </Typography>

      {!canEdit && (
        <Alert severity="warning" sx={{ mb: 3 }}>
          Admin permissions are required to edit system role assignments for {ecosystemName}.
        </Alert>
      )}

      {isAdmin && (
        <Alert severity="info" sx={{ mb: 3 }}>
          Changes here define system defaults that cascade to every ecosystem. Use the
          &quot;Allow ecosystem override&quot; toggle to make a role configurable outside the admin ecosystem.
        </Alert>
      )}

      {!isAdmin && (
        <Alert severity="info" sx={{ mb: 3 }}>
          This ecosystem inherits system role assignments from the admin ecosystem. Overrides are only
          available when the system default allows configuration.
        </Alert>
      )}

      {ROLE_DEFINITIONS.map((role) => {
        const systemConfig = systemRoleConfig[role.key] || {};
        const roleConfig = displayRoles[role.key] || {};
        const systemSlug = systemConfig.default_agent_slug || role.defaultSlug;
        const systemAgent = findAgentBySlug(systemSlug);

        const allowOverride = Boolean(systemConfig.allow_ecosystem_override);
        const overrideEnabled = !isAdmin && allowOverride && Boolean(roleConfig.override_enabled);
        const overrideAgent = overrideEnabled ? findAgentById(roleConfig.override_agent_id) : undefined;
        const effectiveAgent = overrideAgent || systemAgent;

        return (
          <Paper key={role.key} sx={{ p: 3, mb: 2 }}>
            <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" spacing={2}>
              <Box>
                <Typography component="h3" variant="h6">{role.label}</Typography>
                <Typography variant="body2" color="text.secondary">
                  {role.description}
                </Typography>
              </Box>
              <Stack direction="row" spacing={1} flexWrap="wrap">
                <GameChip
                  label={overrideEnabled ? 'Ecosystem override' : 'System default'}
                  color={overrideEnabled ? 'warning' : 'info'}
                  size="small"
                  variant="outlined"
                />
                <GameChip
                  label={allowOverride ? 'Configurable' : 'Locked'}
                  color={allowOverride ? 'success' : 'default'}
                  size="small"
                  variant="outlined"
                />
                <GameChip
                  label={`Effective: ${effectiveAgent?.name || 'Unassigned'}`}
                  color={effectiveAgent ? 'primary' : 'default'}
                  size="small"
                  variant="outlined"
                />
              </Stack>
            </Stack>

            <Divider sx={{ my: 2 }} />

            <Grid container spacing={3}>
              <Grid item xs={12} md={6}>
                <Typography variant="subtitle2" gutterBottom>
                  System default agent
                </Typography>
                {isAdmin ? (
                  <AgentSelector
                    ecosystemId={ecosystemId}
                    value={findAgentBySlug(roleConfig.default_agent_slug || role.defaultSlug)?.id}
                    onChange={(agentId) => {
                      const selected = findAgentById(agentId);
                      updateAdminRole(role.key, {
                        default_agent_slug: selected?.slug || role.defaultSlug,
                      });
                    }}
                    includeSystem={true}
                    includeCustom={false}
                    allowClear={false}
                    fullWidth
                    disabled={!canEditSystemDefaults}
                  />
                ) : (
                  <Stack spacing={1}>
                    <Typography variant="body2">
                      {systemAgent ? systemAgent.name : `System agent "${systemSlug}" not found`}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      Inherited from the admin ecosystem
                    </Typography>
                  </Stack>
                )}
              </Grid>

              <Grid item xs={12} md={6}>
                <Typography variant="subtitle2" gutterBottom>
                  Ecosystem override
                </Typography>

                {isAdmin ? (
                  <FormControlLabel
                    control={
                      <Switch
                        checked={Boolean(roleConfig.allow_ecosystem_override)}
                        onChange={(event) =>
                          updateAdminRole(role.key, { allow_ecosystem_override: event.target.checked })
                        }
                        disabled={!canEditSystemDefaults}
                      />
                    }
                    label="Allow ecosystems to override this role"
                  />
                ) : (
                  <>
                    <FormControlLabel
                      control={
                        <Switch
                          checked={overrideEnabled}
                          onChange={(event) =>
                            updateOverrideRole(role.key, { override_enabled: event.target.checked })
                          }
                          disabled={!allowOverride || !canEdit}
                        />
                      }
                      label="Use an ecosystem-specific agent"
                    />

                    {!allowOverride && (
                      <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1 }}>
                        Overrides are disabled by the system default.
                      </Typography>
                    )}

                    {allowOverride && (
                      <AgentSelector
                        ecosystemId={ecosystemId}
                        value={roleConfig.override_agent_id}
                        onChange={(agentId) => updateOverrideRole(role.key, { override_agent_id: agentId })}
                        includeSystem={false}
                        includeCustom={true}
                        allowClear={true}
                        fullWidth
                        disabled={!overrideEnabled || !canEdit}
                      />
                    )}
                  </>
                )}
              </Grid>
            </Grid>
          </Paper>
        );
      })}
    </Box>
  );
}
