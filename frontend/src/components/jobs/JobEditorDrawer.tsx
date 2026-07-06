import React, { useMemo, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Divider,
  Drawer,
  FormControl,
  FormControlLabel,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  SwipeableDrawer,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { useTheme } from '@mui/material/styles'
import useMediaQuery from '@mui/material/useMediaQuery'
import { api } from '../../api'
import type { JobInstallRead, JobTemplateRead } from '../../types/jobs'
import MCPToolSelectorModal from '../mcp/MCPToolSelectorModal'
import { GameAccordion, GameChip } from '../game'

export type JobEditorMode = 'template' | 'install'

type MCPRequirement = {
  selectorType: 'mcp_definition' | 'mcp_instance'
  definitionName?: string
  instanceId?: number
  scope: 'ecosystem' | 'platform' | 'any'
  required: boolean
  permissionLevel: 'read' | 'write' | 'admin'
  allowedTools: string[]
  deniedTools: string[]
}

type ToolPolicy = {
  fallback_to_all: boolean
  always_include: string[]
  always_exclude: string[]
  max_tools_per_agent?: number | null
}

type ScheduledTaskDefinition = {
  key: string
  display_name: string
  description: string
  cadence: {
    cron?: string
    interval_minutes?: number
  }
  enabled: boolean
  delivery: {
    mode: 'per_agent_task'
    dedupe_window_minutes: number
  }
  prompt?: string
}

export interface JobEditorDrawerProps {
  open: boolean
  mode: JobEditorMode
  job: JobTemplateRead
  install?: JobInstallRead
  onClose: () => void
  onSaveTemplate: (payload: {
    display_name: string
    description: string | null
    category: string | null
    visibility: string
    assignability: string
    mcp_requirements: Record<string, any>
    tool_policy: Record<string, any>
  }) => Promise<void>
  onSaveInstall?: (payload: { install_config_overrides: Record<string, any>; status: string }) => Promise<void>
  saving?: boolean
}

function normalizeToolList(v: any): string[] {
  if (!Array.isArray(v)) return []
  return v.filter((x) => typeof x === 'string' && x.trim()).map((x) => x.trim())
}

function parseTemplateRequirements(value: any): MCPRequirement[] {
  const reqs = value?.requirements
  if (!Array.isArray(reqs)) return []
  return reqs
    .filter((r: any) => r && typeof r === 'object')
    .map((r: any): MCPRequirement => ({
      selectorType: (String(r.selectorType || 'mcp_definition') as any) || 'mcp_definition',
      definitionName: r.definitionName != null ? String(r.definitionName) : undefined,
      instanceId:
        r.instanceId != null
          ? Number(r.instanceId)
          : r.mcp_instance_id != null
          ? Number(r.mcp_instance_id)
          : r.instance_id != null
          ? Number(r.instance_id)
          : undefined,
      scope: (String(r.scope || 'ecosystem') as any) || 'ecosystem',
      required: !!r.required,
      permissionLevel: (String(r.permissionLevel || 'read') as any) || 'read',
      allowedTools: normalizeToolList(r.allowedTools),
      deniedTools: normalizeToolList(r.deniedTools),
    }))
}

function parseTemplateToolPolicy(value: any): ToolPolicy {
  return {
    fallback_to_all: value?.fallback_to_all !== false,
    always_include: normalizeToolList(value?.always_include),
    always_exclude: normalizeToolList(value?.always_exclude),
    max_tools_per_agent:
      value?.max_tools_per_agent != null && !Number.isNaN(Number(value.max_tools_per_agent))
        ? Number(value.max_tools_per_agent)
        : null,
  }
}

function parseScheduledTasks(value: any): ScheduledTaskDefinition[] {
  if (!Array.isArray(value)) return []
  return value
    .filter((x: any) => x && typeof x === 'object')
    .map((x: any): ScheduledTaskDefinition => ({
      key: String(x.key || '').trim(),
      display_name: String(x.display_name || x.key || '').trim(),
      description: String(x.description || '').trim(),
      cadence: {
        cron: typeof x.cadence?.cron === 'string' ? x.cadence.cron : undefined,
        interval_minutes:
          x.cadence?.interval_minutes != null && !Number.isNaN(Number(x.cadence.interval_minutes))
            ? Number(x.cadence.interval_minutes)
            : undefined,
      },
      enabled: x.enabled !== false,
      delivery: {
        mode: 'per_agent_task',
        dedupe_window_minutes:
          x.delivery?.dedupe_window_minutes != null && !Number.isNaN(Number(x.delivery.dedupe_window_minutes))
            ? Number(x.delivery.dedupe_window_minutes)
            : 120,
      },
      prompt: typeof x.prompt === 'string' ? x.prompt : undefined,
    }))
    .filter((x) => x.key)
}

function renderScheduledTaskEditor(
  tasks: ScheduledTaskDefinition[],
  setTasks: (next: ScheduledTaskDefinition[]) => void,
  opts: { modeLabel: string }
) {
  const updateAt = (idx: number, patch: Partial<ScheduledTaskDefinition>) => {
    setTasks(tasks.map((t, i) => (i === idx ? { ...t, ...patch } : t)))
  }
  const removeAt = (idx: number) => setTasks(tasks.filter((_, i) => i !== idx))
  const addOne = () => {
    const baseKey = `task_${tasks.length + 1}`
    setTasks([
      ...tasks,
      {
        key: baseKey,
        display_name: 'Scheduled work',
        description: '',
        cadence: { interval_minutes: 1440 },
        enabled: true,
        delivery: { mode: 'per_agent_task', dedupe_window_minutes: 120 },
        prompt: '',
      },
    ])
  }

  return (
    <Box sx={{ display: 'grid', gap: 2 }}>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2 }}>
        <Typography variant="subtitle2" fontWeight={700}>
          Scheduled work ({tasks.length})
        </Typography>
        <Button variant="outlined" onClick={addOne}>
          Add schedule
        </Button>
      </Box>
      <Typography variant="body2" color="text.secondary" sx={{ mt: -1 }}>
        Scheduled work definitions are reusable prompts that are delivered to agents assigned this job. Use interval minutes for simple cadence, or cron for calendar scheduling.
      </Typography>

      {tasks.length === 0 ? (
        <Typography variant="body2" color="text.secondary">
          None.
        </Typography>
      ) : null}

      {tasks.map((t, idx) => {
        const cadenceLabel =
          t.cadence?.cron && t.cadence.cron.trim()
            ? `cron:${t.cadence.cron.trim()}`
            : t.cadence?.interval_minutes
            ? `every ${t.cadence.interval_minutes}m`
            : 'unscheduled'
        return (
          <GameAccordion compat
            key={`${idx}-${t.key}`}
            defaultExpanded={idx === 0}
            disableGutters
            elevation={0}
            sx={{
              border: 1,
              borderColor: 'divider',
              borderRadius: 2,
              '&:before': { display: 'none' },
              overflow: 'hidden',
            }}
          >
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0, width: '100%' }}>
                <Typography variant="subtitle2" fontWeight={700} noWrap sx={{ minWidth: 0, flex: 1 }}>
                  {t.display_name || t.key}
                </Typography>
                <GameChip size="small" variant="outlined" label={cadenceLabel} sx={{ fontFamily: 'monospace' }} />
                <GameChip size="small" variant="outlined" label={t.enabled ? 'enabled' : 'disabled'} />
              </Box>
            </AccordionSummary>
            <AccordionDetails>
              <Box sx={{ display: 'grid', gap: 2 }}>
                <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, alignItems: 'center' }}>
                  <Typography variant="subtitle2" fontWeight={700}>
                    {opts.modeLabel} schedule {idx + 1}
                  </Typography>
                  <Button color="inherit" variant="text" onClick={() => removeAt(idx)}>
                    Remove
                  </Button>
                </Box>

                <FormControlLabel
                  control={<Switch checked={t.enabled} onChange={(e) => updateAt(idx, { enabled: e.target.checked })} />}
                  label="Enabled"
                />

                <TextField
                  label="Key"
                  value={t.key}
                  onChange={(e) => updateAt(idx, { key: e.target.value })}
                  helperText="Stable identifier for overrides (unique within job)."
                />
                <TextField
                  label="Display name"
                  value={t.display_name}
                  onChange={(e) => updateAt(idx, { display_name: e.target.value })}
                />
                <TextField
                  label="Description"
                  value={t.description}
                  onChange={(e) => updateAt(idx, { description: e.target.value })}
                  multiline
                  minRows={2}
                />

                <Divider />

                <Typography variant="subtitle2" fontWeight={700}>
                  Cadence
                </Typography>

                <TextField
                  label="Interval minutes"
                  type="number"
                  value={t.cadence?.interval_minutes ?? ''}
                  onChange={(e) => {
                    const raw = e.target.value
                    const next = raw.trim() === '' ? undefined : Number(raw)
                    updateAt(idx, { cadence: { ...t.cadence, interval_minutes: Number.isNaN(next as any) ? undefined : next } })
                  }}
                  helperText="Example: 1440 = daily. Leave empty when using cron."
                />
                <TextField
                  label="Cron (minute hour day month dow)"
                  value={t.cadence?.cron ?? ''}
                  onChange={(e) => updateAt(idx, { cadence: { ...t.cadence, cron: e.target.value } })}
                  helperText="Example: 0 16 * * 1 (Mondays 16:00). Leave empty when using interval."
                />

                <Divider />

                <Typography variant="subtitle2" fontWeight={700}>
                  Delivery
                </Typography>
                <TextField
                  label="Dedupe window minutes"
                  type="number"
                  value={t.delivery?.dedupe_window_minutes ?? 120}
                  onChange={(e) => {
                    const raw = e.target.value
                    const next = raw.trim() === '' ? 120 : Number(raw)
                    const safe = Number.isNaN(next as any) ? 120 : next
                    updateAt(idx, { delivery: { ...t.delivery, dedupe_window_minutes: safe, mode: 'per_agent_task' } })
                  }}
                  helperText="Prevents duplicate fanout when the runner retries."
                />

                <Divider />

                <TextField
                  label="Prompt (optional)"
                  value={t.prompt ?? ''}
                  onChange={(e) => updateAt(idx, { prompt: e.target.value })}
                  multiline
                  minRows={3}
                  helperText="Extra instructions for the work. Keep it tool-agnostic."
                />
              </Box>
            </AccordionDetails>
          </GameAccordion>
        )
      })}
    </Box>
  )
}

export default function JobEditorDrawer({
  open,
  mode,
  job,
  install,
  onClose,
  onSaveTemplate,
  onSaveInstall,
  saving = false,
}: JobEditorDrawerProps) {
  const theme = useTheme()
  const isDesktop = useMediaQuery(theme.breakpoints.up('md'))
  const [error, setError] = useState<string | null>(null)

  const [displayName, setDisplayName] = useState(job.display_name)
  const [description, setDescription] = useState(job.description || '')
  const [category, setCategory] = useState(job.category || '')
  const [visibility, setVisibility] = useState(job.visibility || 'ecosystem_only')
  const [assignability, setAssignability] = useState(job.assignability || 'any_agent')

  const [installStatus, setInstallStatus] = useState(install?.status || 'installed')

  const [toolPolicy, setToolPolicy] = useState<ToolPolicy>(parseTemplateToolPolicy(job.tool_policy))
  const [requirements, setRequirements] = useState<MCPRequirement[]>(parseTemplateRequirements(job.mcp_requirements))
  const [scheduledTasks, setScheduledTasks] = useState<ScheduledTaskDefinition[]>(
    parseScheduledTasks((job as any).scheduled_tasks)
  )

  // Install overrides: first-class toggles + editors
  const installOverrides = install?.install_config_overrides || {}
  const [overrideToolPolicyEnabled, setOverrideToolPolicyEnabled] = useState<boolean>(
    !!installOverrides?.tool_policy
  )
  const [overrideRequirementsEnabled, setOverrideRequirementsEnabled] = useState<boolean>(
    !!installOverrides?.mcp_requirements
  )
  const [installToolPolicy, setInstallToolPolicy] = useState<ToolPolicy>(
    parseTemplateToolPolicy(installOverrides?.tool_policy || {})
  )
  const [installRequirements, setInstallRequirements] = useState<MCPRequirement[]>(
    parseTemplateRequirements(installOverrides?.mcp_requirements || {})
  )

  const [overrideScheduledTasksEnabled, setOverrideScheduledTasksEnabled] = useState<boolean>(
    Array.isArray(installOverrides?.scheduled_tasks)
  )
  const [installScheduledTasks, setInstallScheduledTasks] = useState<ScheduledTaskDefinition[]>(
    parseScheduledTasks(installOverrides?.scheduled_tasks || [])
  )

  // MCP definitions for dropdowns
  const [definitions, setDefinitions] = useState<Array<{ name: string; display_name: string }>>([])
  const [definitionsError, setDefinitionsError] = useState<string | null>(null)

  const [instances, setInstances] = useState<
    Array<{ id: number; instance_name: string; ecosystem_id?: number | null; definition_name?: string | null; enabled: boolean }>
  >([])
  const [instancesError, setInstancesError] = useState<string | null>(null)

  const [jobOptions, setJobOptions] = useState<{ categories: string[] }>({
    categories: [],
  })
  const [optionsError, setOptionsError] = useState<string | null>(null)

  const [categoryMode, setCategoryMode] = useState<'select' | 'custom'>('select')
  const [categoryCustom, setCategoryCustom] = useState('')

  // Tool selector modal state (used for tool_policy and per-requirement allow/deny lists)
  const [toolSelectorOpen, setToolSelectorOpen] = useState(false)
  const [toolSelectorTitle, setToolSelectorTitle] = useState('Select tools')
  const [toolSelectorDescription, setToolSelectorDescription] = useState<string | undefined>(undefined)
  const [toolSelectorSelected, setToolSelectorSelected] = useState<string[]>([])
  const [toolSelectorServerInstanceId, setToolSelectorServerInstanceId] = useState<number | undefined>(undefined)
  const [toolSelectorApply, setToolSelectorApply] = useState<(tools: string[]) => void>(() => () => {})

  // Reset local state when a different job opens
  React.useEffect(() => {
    setError(null)
    setDisplayName(job.display_name)
    setDescription(job.description || '')
    setCategory(job.category || '')
    setVisibility(job.visibility || 'ecosystem_only')
    setAssignability(job.assignability || 'any_agent')
    setToolPolicy(parseTemplateToolPolicy(job.tool_policy))
    setRequirements(parseTemplateRequirements(job.mcp_requirements))
    setScheduledTasks(parseScheduledTasks((job as any).scheduled_tasks))
  }, [job.id])

  React.useEffect(() => {
    // Keep select/custom modes consistent with current values + loaded options
    const normalizedCategory = (category || '').trim()
    if (!normalizedCategory) {
      setCategoryMode('select')
      setCategoryCustom('')
    } else if (jobOptions.categories.includes(normalizedCategory)) {
      setCategoryMode('select')
      setCategoryCustom('')
    } else {
      setCategoryMode('custom')
      setCategoryCustom(normalizedCategory)
    }

    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobOptions.categories.join('|'), job.id])

  React.useEffect(() => {
    setInstallStatus(install?.status || 'installed')
    const overrides = install?.install_config_overrides || {}
    setOverrideToolPolicyEnabled(!!overrides?.tool_policy)
    setOverrideRequirementsEnabled(!!overrides?.mcp_requirements)
    setInstallToolPolicy(parseTemplateToolPolicy(overrides?.tool_policy || {}))
    setInstallRequirements(parseTemplateRequirements(overrides?.mcp_requirements || {}))
    setOverrideScheduledTasksEnabled(Array.isArray(overrides?.scheduled_tasks))
    setInstallScheduledTasks(parseScheduledTasks(overrides?.scheduled_tasks || []))
  }, [install?.id])

  React.useEffect(() => {
    const loadDefinitions = async () => {
      if (!open) return
      setDefinitionsError(null)
      try {
        const res = await api.get('/api/mcp-servers/definitions')
        const defs = (res.data || [])
          .filter((d: any) => d && d.name)
          .map((d: any) => ({ name: String(d.name), display_name: String(d.display_name || d.name) }))
          .sort((a: any, b: any) => a.display_name.localeCompare(b.display_name))
        setDefinitions(defs)
      } catch (e: any) {
        setDefinitionsError(e?.response?.data?.detail || 'Failed to load MCP definitions')
      }
    }
    loadDefinitions()
  }, [open])

  React.useEffect(() => {
    const loadInstances = async () => {
      if (!open) return
      setInstancesError(null)
      try {
        const res = await api.get('/api/mcp-servers/')
        const rows = (res.data || [])
          .filter((x: any) => x && x.id != null)
          .map((x: any) => ({
            id: Number(x.id),
            instance_name: String(x.instance_name || x.instanceName || `instance-${x.id}`),
            ecosystem_id: x.ecosystem_id ?? null,
            definition_name: x.definition_name ?? null,
            enabled: x.enabled !== false,
          }))
          .sort((a: any, b: any) => a.instance_name.localeCompare(b.instance_name))
        setInstances(rows)
      } catch (e: any) {
        setInstancesError(e?.response?.data?.detail || 'Failed to load MCP server instances')
      }
    }
    loadInstances()
  }, [open])

  React.useEffect(() => {
    const loadOptions = async () => {
      if (!open) return
      setOptionsError(null)
      try {
        const res = await api.get('/api/jobs/options')
        const categories = Array.isArray(res.data?.categories) ? res.data.categories.map(String) : []
        setJobOptions({ categories })
      } catch (e: any) {
        setOptionsError(e?.response?.data?.detail || 'Failed to load job options')
      }
    }
    loadOptions()
  }, [open])

  const getInstanceScope = (instanceId?: number) => {
    const inst = instances.find((i) => i.id === instanceId)
    if (!inst) return 'ecosystem' as const
    return inst.ecosystem_id == null ? ('platform' as const) : ('ecosystem' as const)
  }

  const title = useMemo(() => {
    if (mode === 'install') return 'Configure job install'
    return 'Configure job template'
  }, [mode])

  const openToolSelector = (opts: {
    title: string
    description?: string
    selected: string[]
    onApply: (tools: string[]) => void
    serverInstanceId?: number
  }) => {
    setToolSelectorTitle(opts.title)
    setToolSelectorDescription(opts.description)
    setToolSelectorSelected(opts.selected)
    setToolSelectorApply(() => opts.onApply)
    setToolSelectorServerInstanceId(opts.serverInstanceId)
    setToolSelectorOpen(true)
  }

  const removeFromList = (list: string[], value: string) => list.filter((x) => x !== value)

  const renderToolChips = (tools: string[], onRemove?: (tool: string) => void) => {
    if (tools.length === 0) {
      return <Typography variant="body2" color="text.secondary">None</Typography>
    }
    return (
      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
        {tools.map((t) => (
          <GameChip key={t} label={t} onDelete={onRemove ? () => onRemove(t) : undefined} sx={{ fontFamily: 'monospace' }} />
        ))}
      </Box>
    )
  }

  const handleSave = async () => {
    setError(null)
    try {
      if (mode === 'install') {
        if (!install || !onSaveInstall) throw new Error('Install configuration not available')
        const nextOverrides: Record<string, any> = {}
        if (overrideToolPolicyEnabled) nextOverrides.tool_policy = installToolPolicy
        if (overrideRequirementsEnabled) {
          const normalizedInstallReqs = installRequirements.map((r) => ({
            selectorType: r.selectorType,
            definitionName: r.selectorType === 'mcp_definition' ? (r.definitionName || '') : undefined,
            instanceId: r.selectorType === 'mcp_instance' ? r.instanceId : undefined,
            scope: r.selectorType === 'mcp_instance' ? getInstanceScope(r.instanceId) : r.scope,
            required: r.required,
            permissionLevel: r.permissionLevel,
            allowedTools: r.allowedTools,
            deniedTools: r.deniedTools,
          }))
          nextOverrides.mcp_requirements = { requirements: normalizedInstallReqs }
        }
        if (overrideScheduledTasksEnabled) {
          nextOverrides.scheduled_tasks = installScheduledTasks
        }
        await onSaveInstall({ install_config_overrides: nextOverrides, status: installStatus || 'installed' })
        onClose()
        return
      }

      if (!displayName.trim()) throw new Error('Display name is required')

      const normalizedReqs = requirements.map((r) => ({
        selectorType: r.selectorType,
        definitionName: r.selectorType === 'mcp_definition' ? (r.definitionName || '') : undefined,
        instanceId: r.selectorType === 'mcp_instance' ? r.instanceId : undefined,
        scope: r.selectorType === 'mcp_instance' ? getInstanceScope(r.instanceId) : r.scope,
        required: r.required,
        permissionLevel: r.permissionLevel,
        allowedTools: r.allowedTools,
        deniedTools: r.deniedTools,
      }))

      await onSaveTemplate({
        display_name: displayName.trim(),
        description: description.trim() ? description.trim() : null,
        category: category.trim() ? category.trim() : null,
        visibility,
        assignability,
        mcp_requirements: { requirements: normalizedReqs },
        tool_policy: toolPolicy,
        scheduled_tasks: scheduledTasks,
      })
      onClose()
    } catch (e: any) {
      setError(e?.message || 'Failed to save')
    }
  }

  const addScheduledTask = () => {
    const baseKey = `task_${scheduledTasks.length + 1}`
    setScheduledTasks([
      ...scheduledTasks,
      {
        key: baseKey,
        display_name: 'Scheduled work',
        description: '',
        cadence: { interval_minutes: 1440 },
        enabled: true,
        delivery: { mode: 'per_agent_task', dedupe_window_minutes: 120 },
        prompt: '',
      },
    ])
  }

  const updateScheduledTask = (idx: number, patch: Partial<ScheduledTaskDefinition>) => {
    setScheduledTasks(scheduledTasks.map((t, i) => (i === idx ? { ...t, ...patch } : t)))
  }

  const removeScheduledTask = (idx: number) => {
    setScheduledTasks(scheduledTasks.filter((_, i) => i !== idx))
  }

  const addInstallScheduledTask = () => {
    const baseKey = `task_${installScheduledTasks.length + 1}`
    setInstallScheduledTasks([
      ...installScheduledTasks,
      {
        key: baseKey,
        display_name: 'Scheduled work',
        description: '',
        cadence: { interval_minutes: 1440 },
        enabled: true,
        delivery: { mode: 'per_agent_task', dedupe_window_minutes: 120 },
        prompt: '',
      },
    ])
  }

  const updateInstallScheduledTask = (idx: number, patch: Partial<ScheduledTaskDefinition>) => {
    setInstallScheduledTasks(installScheduledTasks.map((t, i) => (i === idx ? { ...t, ...patch } : t)))
  }

  const removeInstallScheduledTask = (idx: number) => {
    setInstallScheduledTasks(installScheduledTasks.filter((_, i) => i !== idx))
  }

  const renderToolPolicyEditor = (policy: ToolPolicy, setPolicy: (next: ToolPolicy) => void) => {
    return (
      <Box sx={{ display: 'grid', gap: 2 }}>
        <FormControlLabel
          control={
            <Switch
              checked={policy.fallback_to_all}
              onChange={(e) => setPolicy({ ...policy, fallback_to_all: e.target.checked })}
            />
          }
          label="Fallback to all tools"
        />
        <Typography variant="body2" color="text.secondary" sx={{ mt: -1 }}>
          When enabled, the job starts from all available tools and then applies include/exclude rules. When disabled, the job starts empty and only tools in Always include will be added.
        </Typography>

        <TextField
          label="Max tools per agent"
          type="number"
          value={policy.max_tools_per_agent ?? ''}
          onChange={(e) => {
            const raw = e.target.value
            const next = raw.trim() === '' ? null : Number(raw)
            setPolicy({ ...policy, max_tools_per_agent: Number.isNaN(next as any) ? null : next })
          }}
          helperText="Optional. Limits the final tool list size."
        />

        <Box>
          <Typography variant="subtitle2" fontWeight={600} sx={{ mb: 1 }}>
            Always include
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: -0.5, mb: 1 }}>
            Tools that should be available even if they are not discovered automatically. This is commonly used for critical “core” tools.
          </Typography>
          <Box sx={{ display: 'flex', gap: 1, mb: 1, flexWrap: 'wrap' }}>
            <Button
              variant="outlined"
              onClick={() =>
                openToolSelector({
                  title: 'Always include tools',
                  description: 'Tools that are forced into the toolset (after permissions).',
                  selected: policy.always_include,
                  onApply: (tools) => setPolicy({ ...policy, always_include: tools }),
                })
              }
            >
              Select tools
            </Button>
            {policy.always_include.length > 0 ? (
              <Button
                variant="text"
                color="inherit"
                onClick={() => setPolicy({ ...policy, always_include: [] })}
              >
                Clear
              </Button>
            ) : null}
          </Box>
          {renderToolChips(policy.always_include, (tool) =>
            setPolicy({ ...policy, always_include: removeFromList(policy.always_include, tool) })
          )}
        </Box>

        <Box>
          <Typography variant="subtitle2" fontWeight={600} sx={{ mb: 1 }}>
            Always exclude
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: -0.5, mb: 1 }}>
            Tools that should never be available when this job is active, even if they would normally be discovered.
          </Typography>
          <Box sx={{ display: 'flex', gap: 1, mb: 1, flexWrap: 'wrap' }}>
            <Button
              variant="outlined"
              color="inherit"
              onClick={() =>
                openToolSelector({
                  title: 'Always exclude tools',
                  description: 'Tools that are removed from the toolset.',
                  selected: policy.always_exclude,
                  onApply: (tools) => setPolicy({ ...policy, always_exclude: tools }),
                })
              }
            >
              Select tools
            </Button>
            {policy.always_exclude.length > 0 ? (
              <Button
                variant="text"
                color="inherit"
                onClick={() => setPolicy({ ...policy, always_exclude: [] })}
              >
                Clear
              </Button>
            ) : null}
          </Box>
          {renderToolChips(policy.always_exclude, (tool) =>
            setPolicy({ ...policy, always_exclude: removeFromList(policy.always_exclude, tool) })
          )}
        </Box>
      </Box>
    )
  }

  const renderRequirementsEditor = (
    reqs: MCPRequirement[],
    setReqs: (next: MCPRequirement[]) => void
  ) => {
    const updateAt = (idx: number, patch: Partial<MCPRequirement>) => {
      setReqs(reqs.map((r, i) => (i === idx ? { ...r, ...patch } : r)))
    }

    const addRow = () => {
      const defaultDefName = definitions[0]?.name || ''
      setReqs([
        ...reqs,
        {
          selectorType: 'mcp_definition',
          definitionName: defaultDefName || undefined,
          scope: 'ecosystem',
          required: true,
          permissionLevel: 'read',
          allowedTools: [],
          deniedTools: [],
        },
      ])
    }

    const removeRow = (idx: number) => setReqs(reqs.filter((_, i) => i !== idx))

    const toTitleCase = (v: string) => (v || '').slice(0, 1).toUpperCase() + (v || '').slice(1)

    const getDefinitionLabel = (name?: string) => {
      if (!name) return 'Unknown definition'
      const d = definitions.find((x) => x.name === name)
      return d?.display_name || name
    }

    const getInstanceLabel = (id?: number) => {
      if (!id) return 'Unknown instance'
      const inst = instances.find((x) => x.id === id)
      if (!inst) return `Instance #${id}`
      const def = inst.definition_name ? ` (${inst.definition_name})` : ''
      const enabled = inst.enabled === false ? ' [disabled]' : ''
      return `${inst.instance_name}${def}${enabled}`
    }

    const getRequirementSummary = (r: MCPRequirement) => {
      const base =
        r.selectorType === 'mcp_definition'
          ? getDefinitionLabel(r.definitionName)
          : getInstanceLabel(r.instanceId)

      const scope =
        r.selectorType === 'mcp_instance'
          ? toTitleCase(getInstanceScope(r.instanceId))
          : toTitleCase(r.scope)

      const required = r.required ? 'Required' : 'Optional'
      const perm = toTitleCase(r.permissionLevel)
      const allow = r.allowedTools?.length ? `Allow ${r.allowedTools.length}` : null
      const deny = r.deniedTools?.length ? `Deny ${r.deniedTools.length}` : null

      return { base, scope, required, perm, allow, deny }
    }

    return (
      <Box sx={{ display: 'grid', gap: 2 }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2 }}>
          <Typography variant="subtitle2" fontWeight={600}>
            MCP requirements
          </Typography>
          <Button variant="outlined" onClick={addRow}>
            Add requirement
          </Button>
        </Box>
        <Typography variant="body2" color="text.secondary" sx={{ mt: -1 }}>
          MCP requirements describe external capability surfaces this job expects. A definition is a capability type (what it is). An instance is a specific configured server (which one). Required requirements must be available to install the job.
        </Typography>

        {reqs.length === 0 ? (
          <Typography variant="body2" color="text.secondary">
            No requirements.
          </Typography>
        ) : null}

        {reqs.map((r, idx) => {
          const instanceScope = r.selectorType === 'mcp_instance' ? getInstanceScope(r.instanceId) : r.scope
          const summary = getRequirementSummary(r)
          return (
            <GameAccordion compat
              key={`${idx}-${r.selectorType}-${r.definitionName || ''}-${r.instanceId || ''}`}
              defaultExpanded={idx === 0}
              disableGutters
              elevation={0}
              sx={{
                border: 1,
                borderColor: 'divider',
                borderRadius: 2,
                '&:before': { display: 'none' },
                overflow: 'hidden',
              }}
            >
              <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0, width: '100%' }}>
                  <Typography variant="subtitle2" fontWeight={700} noWrap sx={{ minWidth: 0, flex: 1 }}>
                    {summary.base}
                  </Typography>
                  <GameChip size="small" variant="outlined" label={`${summary.required} • ${summary.perm}`} />
                  <GameChip size="small" variant="outlined" label={summary.scope} sx={{ fontFamily: 'monospace' }} />
                  {summary.allow ? <GameChip size="small" variant="outlined" label={summary.allow} /> : null}
                  {summary.deny ? <GameChip size="small" variant="outlined" label={summary.deny} /> : null}
                </Box>
              </AccordionSummary>

              <AccordionDetails>
                <Box sx={{ display: 'grid', gap: 2 }}>
                  <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, alignItems: 'center' }}>
                    <Typography variant="subtitle2" fontWeight={700}>
                      Requirement {idx + 1}
                    </Typography>
                    <Button color="inherit" variant="text" onClick={() => removeRow(idx)}>
                      Remove
                    </Button>
                  </Box>

                  <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 2 }}>
                    <FormControl fullWidth>
                      <InputLabel>Selector type</InputLabel>
                      <Select
                        label="Selector type"
                        value={r.selectorType}
                        onChange={(e) => {
                          const nextType = e.target.value as MCPRequirement['selectorType']
                          if (nextType === 'mcp_instance') {
                            const first = instances[0]
                            updateAt(idx, {
                              selectorType: 'mcp_instance',
                              instanceId: first?.id,
                              definitionName: undefined,
                              scope: getInstanceScope(first?.id),
                            })
                          } else {
                            updateAt(idx, {
                              selectorType: 'mcp_definition',
                              definitionName: definitions[0]?.name || undefined,
                              instanceId: undefined,
                              scope: 'ecosystem',
                            })
                          }
                        }}
                      >
                        <MenuItem value="mcp_definition">Definition (capability type)</MenuItem>
                        <MenuItem value="mcp_instance">Instance (specific server)</MenuItem>
                      </Select>
                    </FormControl>

                    {r.selectorType === 'mcp_definition' ? (
                      <FormControl fullWidth>
                        <InputLabel>Definition</InputLabel>
                        <Select
                          label="Definition"
                          value={r.definitionName || ''}
                          onChange={(e) => updateAt(idx, { definitionName: String(e.target.value || '') || undefined })}
                        >
                          {definitions.map((d) => (
                            <MenuItem key={d.name} value={d.name}>
                              {d.display_name}
                            </MenuItem>
                          ))}
                        </Select>
                      </FormControl>
                    ) : (
                      <FormControl fullWidth>
                        <InputLabel>Instance</InputLabel>
                        <Select
                          label="Instance"
                          value={r.instanceId ?? ''}
                          onChange={(e) => {
                            const nextId = e.target.value === '' ? undefined : Number(e.target.value)
                            updateAt(idx, { instanceId: nextId, scope: getInstanceScope(nextId) })
                          }}
                        >
                          {instances.map((inst) => (
                            <MenuItem key={inst.id} value={inst.id}>
                              {inst.instance_name}
                              {inst.definition_name ? ` (${inst.definition_name})` : ''}
                              {inst.enabled === false ? ' [disabled]' : ''}
                            </MenuItem>
                          ))}
                        </Select>
                      </FormControl>
                    )}

                    {r.selectorType === 'mcp_definition' ? (
                      <FormControl fullWidth>
                        <InputLabel>Scope</InputLabel>
                        <Select
                          label="Scope"
                          value={r.scope}
                          onChange={(e) => updateAt(idx, { scope: e.target.value as any })}
                        >
                          <MenuItem value="ecosystem">Ecosystem</MenuItem>
                          <MenuItem value="platform">Platform</MenuItem>
                          <MenuItem value="any">Any</MenuItem>
                        </Select>
                      </FormControl>
                    ) : (
                      <TextField
                        label="Scope"
                        value={toTitleCase(instanceScope)}
                        disabled
                        helperText="Instance scope is derived from the selected server."
                      />
                    )}

                    <FormControl fullWidth>
                      <InputLabel>Permission level</InputLabel>
                      <Select
                        label="Permission level"
                        value={r.permissionLevel}
                        onChange={(e) => updateAt(idx, { permissionLevel: e.target.value as any })}
                      >
                        <MenuItem value="read">Read</MenuItem>
                        <MenuItem value="write">Write</MenuItem>
                        <MenuItem value="admin">Admin</MenuItem>
                      </Select>
                    </FormControl>
                  </Box>

                  <FormControlLabel
                    control={
                      <Switch checked={r.required} onChange={(e) => updateAt(idx, { required: e.target.checked })} />
                    }
                    label="Required"
                  />
                  <Typography variant="body2" color="text.secondary" sx={{ mt: -1 }}>
                    If required, the job can only be installed when this MCP surface exists and is enabled. If optional, the job can install without it.
                  </Typography>

                  <Divider />

                  <GameAccordion compat
                    disableGutters
                    elevation={0}
                    sx={{ border: 1, borderColor: 'divider', borderRadius: 2, '&:before': { display: 'none' } }}
                  >
                    <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                      <Typography variant="subtitle2" fontWeight={700}>
                        Tool allow/deny (optional)
                      </Typography>
                      <Box sx={{ display: 'flex', gap: 1, ml: 2, flexWrap: 'wrap' }}>
                        {r.allowedTools.length ? <GameChip size="small" variant="outlined" label={`Allow ${r.allowedTools.length}`} /> : null}
                        {r.deniedTools.length ? <GameChip size="small" variant="outlined" label={`Deny ${r.deniedTools.length}`} /> : null}
                      </Box>
                    </AccordionSummary>
                    <AccordionDetails>
                      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                        Use this only when a job should limit tools within a specific MCP surface. Most jobs should rely on overall Tool policy instead.
                      </Typography>

                      <Box sx={{ display: 'grid', gap: 2 }}>
                        <Box>
                          <Typography variant="subtitle2" fontWeight={600} sx={{ mb: 1 }}>
                            Allowed tools
                          </Typography>
                          <Box sx={{ display: 'flex', gap: 1, mb: 1, flexWrap: 'wrap' }}>
                            <Button
                              variant="outlined"
                              onClick={() =>
                                openToolSelector({
                                  title: 'Allowed tools',
                                  description: 'Tools that are allowed for this MCP surface.',
                                  selected: r.allowedTools,
                                  serverInstanceId: r.selectorType === 'mcp_instance' ? r.instanceId : undefined,
                                  onApply: (tools) => updateAt(idx, { allowedTools: tools }),
                                })
                              }
                            >
                              Select tools
                            </Button>
                            {r.allowedTools.length > 0 ? (
                              <Button variant="text" color="inherit" onClick={() => updateAt(idx, { allowedTools: [] })}>
                                Clear
                              </Button>
                            ) : null}
                          </Box>
                          {renderToolChips(r.allowedTools, (tool) =>
                            updateAt(idx, { allowedTools: removeFromList(r.allowedTools, tool) })
                          )}
                        </Box>

                        <Box>
                          <Typography variant="subtitle2" fontWeight={600} sx={{ mb: 1 }}>
                            Denied tools
                          </Typography>
                          <Box sx={{ display: 'flex', gap: 1, mb: 1, flexWrap: 'wrap' }}>
                            <Button
                              variant="outlined"
                              color="inherit"
                              onClick={() =>
                                openToolSelector({
                                  title: 'Denied tools',
                                  description: 'Tools that are denied for this MCP surface.',
                                  selected: r.deniedTools,
                                  serverInstanceId: r.selectorType === 'mcp_instance' ? r.instanceId : undefined,
                                  onApply: (tools) => updateAt(idx, { deniedTools: tools }),
                                })
                              }
                            >
                              Select tools
                            </Button>
                            {r.deniedTools.length > 0 ? (
                              <Button variant="text" color="inherit" onClick={() => updateAt(idx, { deniedTools: [] })}>
                                Clear
                              </Button>
                            ) : null}
                          </Box>
                          {renderToolChips(r.deniedTools, (tool) =>
                            updateAt(idx, { deniedTools: removeFromList(r.deniedTools, tool) })
                          )}
                        </Box>
                      </Box>
                    </AccordionDetails>
                  </GameAccordion>
                </Box>
              </AccordionDetails>
            </GameAccordion>
          )
        })}
      </Box>
    )
  }

  const drawerContent = (
    <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      {/* Swipe indicator (mobile only) */}
      {!isDesktop ? (
        <Box
          sx={{
            position: 'absolute',
            top: 8,
            left: '50%',
            transform: 'translateX(-50%)',
            width: 40,
            height: 4,
            bgcolor: 'divider',
            borderRadius: 2,
            zIndex: 1,
          }}
        />
      ) : null}

      {/* Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          p: 2,
          borderBottom: 1,
          borderColor: 'divider',
        }}
      >
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="h6" fontWeight={600} noWrap>
            {title}
          </Typography>
          <Typography variant="caption" color="text.secondary" sx={{ fontFamily: 'monospace' }}>
            {job.slug}
          </Typography>
        </Box>
        <IconButton onClick={onClose} size="small">
          <CloseIcon />
        </IconButton>
      </Box>

      <Box sx={{ p: 2, overflow: 'auto', flex: 1 }}>
          {error ? (
            <Alert severity="error" sx={{ mb: 2 }}>
              {error}
            </Alert>
          ) : null}

          {definitionsError ? (
            <Alert severity="warning" sx={{ mb: 2 }}>
              {definitionsError}
            </Alert>
          ) : null}

          {instancesError ? (
            <Alert severity="warning" sx={{ mb: 2 }}>
              {instancesError}
            </Alert>
          ) : null}

          {optionsError ? (
            <Alert severity="warning" sx={{ mb: 2 }}>
              {optionsError}
            </Alert>
          ) : null}

          {mode === 'install' ? (
            <Box sx={{ display: 'grid', gap: 2 }}>
              <Typography variant="subtitle1" fontWeight={700}>
                Install settings
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Install settings apply only to this ecosystem. Use overrides when you need different tool access or MCP requirements here without changing the underlying job template.
              </Typography>

              <FormControl fullWidth>
                <InputLabel>Status</InputLabel>
                <Select label="Status" value={installStatus} onChange={(e) => setInstallStatus(String(e.target.value))}>
                  <MenuItem value="installed">Installed</MenuItem>
                  <MenuItem value="disabled">Disabled</MenuItem>
                  <MenuItem value="error">Error</MenuItem>
                </Select>
              </FormControl>

              <Divider />

              <Typography variant="subtitle1" fontWeight={700}>
                Install overrides
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Overrides replace parts of the template for this ecosystem only. If an override is disabled, the job uses the template defaults.
              </Typography>

              <FormControlLabel
                control={
                  <Switch
                    checked={overrideToolPolicyEnabled}
                    onChange={(e) => setOverrideToolPolicyEnabled(e.target.checked)}
                  />
                }
                label="Override tool policy"
              />
              <Typography variant="body2" color="text.secondary" sx={{ mt: -1 }}>
                Use this to tighten or expand the final tool list for agents in this ecosystem without changing the global template.
              </Typography>
              {overrideToolPolicyEnabled ? renderToolPolicyEditor(installToolPolicy, setInstallToolPolicy) : null}

              <Divider />

              <FormControlLabel
                control={
                  <Switch
                    checked={overrideRequirementsEnabled}
                    onChange={(e) => setOverrideRequirementsEnabled(e.target.checked)}
                  />
                }
                label="Override MCP requirements"
              />
              <Typography variant="body2" color="text.secondary" sx={{ mt: -1 }}>
                Use this when the MCP servers available in this ecosystem differ from the template assumptions (for example, different instances or scopes).
              </Typography>
              {overrideRequirementsEnabled ? renderRequirementsEditor(installRequirements, setInstallRequirements) : null}

              <Divider />

              <FormControlLabel
                control={
                  <Switch
                    checked={overrideScheduledTasksEnabled}
                    onChange={(e) => setOverrideScheduledTasksEnabled(e.target.checked)}
                  />
                }
                label="Override scheduled work"
              />
              <Typography variant="body2" color="text.secondary" sx={{ mt: -1 }}>
                Overrides replace the job’s scheduled work definitions for this ecosystem only. Disable to use the template defaults.
              </Typography>
              {overrideScheduledTasksEnabled
                ? renderScheduledTaskEditor(installScheduledTasks, setInstallScheduledTasks, { modeLabel: 'Install override' })
                : null}
            </Box>
          ) : (
            <Box sx={{ display: 'grid', gap: 3 }}>
              <Box sx={{ display: 'grid', gap: 2 }}>
                <Typography variant="subtitle1" fontWeight={700}>
                  Metadata
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  These fields describe what the job is and where it appears in the Jobs catalog. Agents do not automatically gain a job; it must be installed into an ecosystem and then assigned to an agent.
                </Typography>

                <TextField
                  label="Display name"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  required
                />
                <TextField
                  label="Description"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  multiline
                  minRows={3}
                />
                <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 2 }}>
                  <FormControl fullWidth>
                    <InputLabel>Category</InputLabel>
                    <Select
                      label="Category"
                      value={categoryMode === 'custom' ? '__custom__' : category || ''}
                      onChange={(e) => {
                        const v = String(e.target.value || '')
                        if (v === '__custom__') {
                          setCategoryMode('custom')
                          setCategoryCustom(category || '')
                          return
                        }
                        setCategoryMode('select')
                        setCategoryCustom('')
                        setCategory(v)
                      }}
                    >
                      <MenuItem value="">
                        <em>None</em>
                      </MenuItem>
                      {jobOptions.categories.map((c) => (
                        <MenuItem key={c} value={c}>
                          {c}
                        </MenuItem>
                      ))}
                      <MenuItem value="__custom__">Custom…</MenuItem>
                    </Select>
                  </FormControl>

                  {categoryMode === 'custom' ? (
                    <TextField
                      label="Custom category"
                      value={categoryCustom}
                      onChange={(e) => {
                        const v = e.target.value
                        setCategoryCustom(v)
                        setCategory(v)
                      }}
                    />
                  ) : (
                    <Box />
                  )}
                </Box>

                <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 2 }}>
                  <FormControl fullWidth>
                    <InputLabel>Visibility</InputLabel>
                    <Select label="Visibility" value={visibility} onChange={(e) => setVisibility(String(e.target.value))}>
                      <MenuItem value="ecosystem_only">Ecosystem only</MenuItem>
                      <MenuItem value="system">System</MenuItem>
                      <MenuItem value="superuser_only">Superuser only</MenuItem>
                      <MenuItem value="public">Public (App Store)</MenuItem>
                    </Select>
                  </FormControl>

                  <FormControl fullWidth>
                    <InputLabel>Assignability</InputLabel>
                    <Select
                      label="Assignability"
                      value={assignability}
                      onChange={(e) => setAssignability(String(e.target.value))}
                    >
                      <MenuItem value="any_agent">Any agent</MenuItem>
                      <MenuItem value="platform_agents_only">Platform agents only</MenuItem>
                    </Select>
                  </FormControl>
                </Box>
                <Typography variant="body2" color="text.secondary" sx={{ mt: -1 }}>
                  Visibility controls who can see the job in catalogs. Assignability controls which agents are allowed to have the job in their stack.
                </Typography>
              </Box>

              <Divider />

              <Box sx={{ display: 'grid', gap: 2 }}>
                <Typography variant="subtitle1" fontWeight={700}>
                  Tool policy
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  Tool policy controls the final tool list an agent is allowed to use when this job is in its stack. Include and exclude lists are applied after tool discovery and permissions.
                </Typography>
                {renderToolPolicyEditor(toolPolicy, setToolPolicy)}
              </Box>

              <Divider />

              {renderScheduledTaskEditor(scheduledTasks, setScheduledTasks, { modeLabel: 'Template' })}

              <Divider />

              {renderRequirementsEditor(requirements, setRequirements)}
            </Box>
          )}
        </Box>

      <Box
        sx={{
          p: 2,
          borderTop: 1,
          borderColor: 'divider',
          display: 'flex',
          gap: 1,
          justifyContent: 'flex-end',
          pb: !isDesktop ? 'max(16px, var(--safe-area-inset-bottom))' : undefined,
        }}
      >
        <Button variant="outlined" onClick={onClose} disabled={saving}>
          Cancel
        </Button>
        <Button variant="contained" onClick={handleSave} disabled={saving}>
          Save
        </Button>
      </Box>
    </Box>
  )

  return (
    <>
      {isDesktop ? (
        <Drawer
          anchor="right"
          open={open}
          onClose={onClose}
          sx={{
            '& .MuiDrawer-paper': {
              width: { xs: '100vw', md: 640 },
              maxWidth: '100vw',
              height: '100vh',
              bgcolor: 'background.paper',
            },
          }}
        >
          {drawerContent}
        </Drawer>
      ) : (
        <SwipeableDrawer
          anchor="bottom"
          open={open}
          onClose={onClose}
          onOpen={() => {}}
          disableSwipeToOpen
          sx={{
            '& .MuiDrawer-paper': {
              height: { xs: '92dvh', sm: '80vh' },
              maxHeight: '92dvh',
              borderTopLeftRadius: 16,
              borderTopRightRadius: 16,
              bgcolor: 'background.paper',
            },
          }}
        >
          {drawerContent}
        </SwipeableDrawer>
      )}

      <MCPToolSelectorModal
        open={toolSelectorOpen}
        onClose={() => setToolSelectorOpen(false)}
        selectedTools={toolSelectorSelected}
        onSelectionChange={(tools) => toolSelectorApply(tools)}
        title={toolSelectorTitle}
        description={toolSelectorDescription}
        serverInstanceId={toolSelectorServerInstanceId}
      />
    </>
  )
}

