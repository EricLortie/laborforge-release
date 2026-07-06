import React, { useEffect, useMemo, useState } from 'react'
import InfoIcon from '@mui/icons-material/Info'
import PauseIcon from '@mui/icons-material/Pause'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Divider,
  FormControlLabel,
  Grid,
  Paper,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import axios from 'axios'
import { isAdminEcosystem } from '../../constants/ecosystems'
import { useSettings } from '../../contexts/SettingsContext'
import { useEcosystem } from '../EcosystemProvider'
import { GameChip } from '../game'

type ActivityCategory =
  | 'interactive_chat'
  | 'autonomous_tasks'
  | 'agent_to_agent'
  | 'inbound_email'
  | 'mcp_tool_calls'

type CostVelocityGuardrails = {
  enabled: boolean
  minimum_recent_spend_usd: number
  minimum_baseline_spend_usd: number
}

type ActivityControlConfig = {
  mode: 'active' | 'paused'
  reason?: string
  block?: Partial<Record<ActivityCategory, boolean>>
  cost_guardrails?: {
    cost_velocity?: Partial<CostVelocityGuardrails>
  }
}

const ALL_CATEGORIES: Array<{ key: ActivityCategory; label: string; description: string }> = [
  {
    key: 'interactive_chat',
    label: 'Interactive Chat',
    description: 'User chat responses from agents',
  },
  {
    key: 'autonomous_tasks',
    label: 'Autonomous Tasks',
    description: 'Scheduled execution and background turns',
  },
  {
    key: 'agent_to_agent',
    label: 'Agent to Agent',
    description: 'Automated agent outreach and coordination',
  },
  {
    key: 'inbound_email',
    label: 'Inbound Email',
    description: 'Auto-responses triggered by inbound email',
  },
  {
    key: 'mcp_tool_calls',
    label: 'MCP Tool Calls',
    description: 'External tool calls via MCP servers',
  },
]

function normalizeConfig(value: any): ActivityControlConfig {
  const raw = value && typeof value === 'object' ? value : {}
  const mode = raw.mode === 'paused' ? 'paused' : 'active'
  const reason = typeof raw.reason === 'string' ? raw.reason : ''
  const block = raw.block && typeof raw.block === 'object' ? raw.block : {}
  const rawCostVelocity = raw.cost_guardrails?.cost_velocity && typeof raw.cost_guardrails.cost_velocity === 'object'
    ? raw.cost_guardrails.cost_velocity
    : {}
  const costVelocity: CostVelocityGuardrails = {
    enabled: rawCostVelocity.enabled !== false,
    minimum_recent_spend_usd: Number.isFinite(Number(rawCostVelocity.minimum_recent_spend_usd))
      ? Number(rawCostVelocity.minimum_recent_spend_usd)
      : 0.01,
    minimum_baseline_spend_usd: Number.isFinite(Number(rawCostVelocity.minimum_baseline_spend_usd))
      ? Number(rawCostVelocity.minimum_baseline_spend_usd)
      : 0.001,
  }
  return {
    mode,
    reason,
    block,
    cost_guardrails: {
      cost_velocity: costVelocity,
    },
  }
}

export default function ActivityControlTab() {
  const { id: ecosystemId, settings: ecosystemSettings } = useEcosystem()
  const {
    form,
    updateNestedField,
    registerCustomSaveHandler,
    unregisterCustomSaveHandler,
    setIsDirty,
  } = useSettings()

  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [effectiveLoading, setEffectiveLoading] = useState(false)
  const [effective, setEffective] = useState<any>(null)

  const isSystem = isAdminEcosystem(ecosystemId)

  const cfg: ActivityControlConfig = useMemo(() => {
    const current = form?.settings?.activity_control
    return normalizeConfig(current)
  }, [form?.settings?.activity_control])

  // Initialize settings.activity_control from ecosystem.settings (only once per ecosystem)
  useEffect(() => {
    const ecoCfg = normalizeConfig(ecosystemSettings?.activity_control)
    const hasCfg = form?.settings && Object.prototype.hasOwnProperty.call(form.settings, 'activity_control')
    if (!hasCfg) {
      updateNestedField(['settings', 'activity_control'], ecoCfg)
      // Do not mark dirty just because we hydrated the form
      setIsDirty(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ecosystemId])

  // Load effective decisions (system + ecosystem + agent/conversation flags)
  const loadEffective = async () => {
    setEffectiveLoading(true)
    try {
      const res = await axios.get('/api/activity-control/effective', {
        params: {},
      })
      setEffective(res.data)
    } catch (e: any) {
      setEffective(null)
    } finally {
      setEffectiveLoading(false)
    }
  }

  useEffect(() => {
    loadEffective()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ecosystemId])

  const setMode = (paused: boolean) => {
    updateNestedField(['settings', 'activity_control'], {
      ...(cfg || {}),
      mode: paused ? 'paused' : 'active',
      // When pausing for the first time, default to blocking everything unless explicitly configured.
      block: cfg.block && Object.keys(cfg.block).length > 0
        ? cfg.block
        : ALL_CATEGORIES.reduce((acc, c) => ({ ...acc, [c.key]: true }), {} as any),
    })
  }

  const setReason = (reason: string) => {
    updateNestedField(['settings', 'activity_control'], {
      ...(cfg || {}),
      reason,
    })
  }

  const toggleCategory = (key: ActivityCategory) => {
    const next = {
      ...(cfg.block || {}),
      [key]: !(cfg.block?.[key] ?? true),
    }
    updateNestedField(['settings', 'activity_control'], { ...(cfg || {}), block: next })
  }

  const setCostVelocityGuardrail = (
    key: keyof CostVelocityGuardrails,
    value: boolean | number,
  ) => {
    const current = cfg.cost_guardrails?.cost_velocity || {
      enabled: true,
      minimum_recent_spend_usd: 0.01,
      minimum_baseline_spend_usd: 0.001,
    }
    updateNestedField(['settings', 'activity_control'], {
      ...(cfg || {}),
      cost_guardrails: {
        ...(cfg.cost_guardrails || {}),
        cost_velocity: {
          ...current,
          [key]: value,
        },
      },
    })
  }

  const save = async () => {
    setSaving(true)
    setSaveError(null)
    try {
      await axios.put(`/api/admin/ecosystems/${ecosystemId}`, {
        settings: {
          activity_control: cfg,
        },
      })
      await loadEffective()
    } catch (e: any) {
      setSaveError(e?.response?.data?.detail || e?.message || 'Failed to save activity control')
    } finally {
      setSaving(false)
    }
  }

  // Register custom save handler so the global SettingsSaveBar does the correct, minimal write.
  useEffect(() => {
    registerCustomSaveHandler(save, () => {
      const ecoCfg = normalizeConfig(ecosystemSettings?.activity_control)
      updateNestedField(['settings', 'activity_control'], ecoCfg)
      setIsDirty(false)
    })
    return () => unregisterCustomSaveHandler()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ecosystemId, cfg.mode, cfg.reason, JSON.stringify(cfg.block || {})])

  return (
    <Box>
      <Paper sx={{ p: 2, mb: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2 }}>
          <Box>
            <Typography variant="h5" sx={{ fontWeight: 700 }}>
              Activity Control
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Gate agential behavior to prevent unwanted execution and spend.
            </Typography>
          </Box>
          <GameChip
            icon={cfg.mode === 'paused' ? <PauseIcon /> : <PlayArrowIcon />}
            label={cfg.mode === 'paused' ? 'Paused' : 'Active'}
            color={cfg.mode === 'paused' ? 'warning' : 'success'}
            variant="filled"
          />
        </Box>
      </Paper>

      {saveError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          {saveError}
        </Alert>
      )}

      <Paper sx={{ p: 2, mb: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <InfoIcon fontSize="small" />
          <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
            Scope
          </Typography>
        </Box>
        <Typography variant="body2" color="text.secondary">
          {isSystem
            ? 'This ecosystem is the system default (ecosystem 1). Changes apply platform-wide via cascading evaluation.'
            : 'This ecosystem overrides system defaults for the current tenant.'}
        </Typography>
      </Paper>

      <Paper sx={{ p: 2, mb: 2 }}>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>
          Master Switch
        </Typography>
        <FormControlLabel
          control={
            <Switch
              checked={cfg.mode === 'paused'}
              onChange={(e) => setMode(e.target.checked)}
            />
          }
          label={cfg.mode === 'paused' ? 'Paused' : 'Active'}
        />
        <TextField
          fullWidth
          size="small"
          label="Reason (optional)"
          value={cfg.reason || ''}
          onChange={(e) => setReason(e.target.value)}
          sx={{ mt: 2 }}
        />
      </Paper>

      <Paper sx={{ p: 2, mb: 2 }}>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>
          Category Gates
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          When paused, enabled categories are blocked. If no category configuration is provided, all categories are blocked.
        </Typography>
        <Grid container spacing={2}>
          {ALL_CATEGORIES.map((c) => {
            const checked = cfg.block?.[c.key] ?? true
            return (
              <Grid item xs={12} sm={6} md={4} key={c.key}>
                <Paper variant="outlined" sx={{ p: 1.5 }}>
                  <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 0.5 }}>
                    <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
                      {c.label}
                    </Typography>
                    <Switch
                      size="small"
                      checked={checked}
                      onChange={() => toggleCategory(c.key)}
                      disabled={cfg.mode !== 'paused'}
                    />
                  </Box>
                  <Typography variant="body2" color="text.secondary">
                    {c.description}
                  </Typography>
                  <Box sx={{ mt: 1 }}>
                    <GameChip
                      size="small"
                      variant="outlined"
                      color={cfg.mode === 'paused' && checked ? 'warning' : 'default'}
                      label={cfg.mode === 'paused' ? (checked ? 'Blocked' : 'Allowed') : 'Not enforced (active)'}
                    />
                  </Box>
                </Paper>
              </Grid>
            )
          })}
        </Grid>
      </Paper>

      <Paper sx={{ p: 2, mb: 2 }}>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>
          Cost Velocity Guardrails
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Suppress velocity-based degradation when spend is still too small to be meaningful. This keeps optional cost anomaly protection useful without pausing low-traffic ecosystems over tiny absolute amounts.
        </Typography>
        <FormControlLabel
          control={
            <Switch
              checked={cfg.cost_guardrails?.cost_velocity?.enabled ?? true}
              onChange={(e) => setCostVelocityGuardrail('enabled', e.target.checked)}
            />
          }
          label="Enable spend floors for cost velocity degradation"
        />
        <Grid container spacing={2} sx={{ mt: 0.5 }}>
          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              size="small"
              type="number"
              label="Minimum recent spend (USD)"
              inputProps={{ min: 0, step: 0.001 }}
              value={cfg.cost_guardrails?.cost_velocity?.minimum_recent_spend_usd ?? 0.01}
              onChange={(e) => setCostVelocityGuardrail('minimum_recent_spend_usd', Number(e.target.value || 0))}
              disabled={!(cfg.cost_guardrails?.cost_velocity?.enabled ?? true)}
              helperText="Velocity checks stay inactive until the most recent 60-minute spend reaches this floor."
            />
          </Grid>
          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              size="small"
              type="number"
              label="Minimum baseline spend (USD)"
              inputProps={{ min: 0, step: 0.001 }}
              value={cfg.cost_guardrails?.cost_velocity?.minimum_baseline_spend_usd ?? 0.001}
              onChange={(e) => setCostVelocityGuardrail('minimum_baseline_spend_usd', Number(e.target.value || 0))}
              disabled={!(cfg.cost_guardrails?.cost_velocity?.enabled ?? true)}
              helperText="The previous 60-minute baseline must also clear this floor before ratio-based pausing can trigger."
            />
          </Grid>
        </Grid>
      </Paper>

      <Paper sx={{ p: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
          <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
            Effective Decisions
          </Typography>
          <Button
            size="small"
            variant="outlined"
            onClick={loadEffective}
            disabled={effectiveLoading}
          >
            Refresh
          </Button>
        </Box>
        <Divider sx={{ mb: 2 }} />

        {effectiveLoading ? (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <CircularProgress size={18} />
            <Typography variant="body2" color="text.secondary">
              Loading effective state...
            </Typography>
          </Box>
        ) : effective?.decisions ? (
          <Grid container spacing={1.5}>
            {Object.entries(effective.decisions).map(([k, v]: any) => (
              <Grid item xs={12} sm={6} md={4} key={k}>
                <Paper variant="outlined" sx={{ p: 1.5 }}>
                  <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
                    {k}
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    {v.allowed ? 'Allowed' : `Blocked (${v.scope})`}
                  </Typography>
                  {!v.allowed && (
                    <Typography variant="caption" color="text.secondary">
                      {v.reason}
                    </Typography>
                  )}
                </Paper>
              </Grid>
            ))}
          </Grid>
        ) : (
          <Typography variant="body2" color="text.secondary">
            Effective state unavailable.
          </Typography>
        )}
      </Paper>
    </Box>
  )
}

