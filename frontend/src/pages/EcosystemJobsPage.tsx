import React, { useMemo, useState } from 'react'
import CatalogIcon from '@mui/icons-material/Apps'
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline'
import InstallIcon from '@mui/icons-material/Download'
import MoreVertIcon from '@mui/icons-material/MoreVert'
import SearchIcon from '@mui/icons-material/Search'
import SettingsIcon from '@mui/icons-material/Settings'
import StoreIcon from '@mui/icons-material/Store'
import TuneIcon from '@mui/icons-material/Tune'
import ViewListIcon from '@mui/icons-material/ViewList'
import ViewModuleIcon from '@mui/icons-material/ViewModule'
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Grid,
  IconButton,
  InputAdornment,
  ListItemIcon,
  ListItemText,
  MenuItem,
  Paper,
  Snackbar,
  Tab,
  Tabs,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  getJobsCatalog,
  installEcosystemJobRelease,
  listEcosystemJobInstalls,
  publishJobTemplate,
  uninstallEcosystemJobInstall,
  updateEcosystemJobInstall,
  updateJobTemplate
} from '../api'
import { DiscoveryPageHeader, ViewModeToggle } from '../components/common'
import DataTable, { Column } from '../components/DataTable'
import { useEcosystem } from '../components/EcosystemProvider'
import JobCard from '../components/jobs/JobCard'
import JobEditorDrawer, { JobEditorMode } from '../components/jobs/JobEditorDrawer'
import { useSession } from '../components/SessionManager'
import type { JobInstallRead, JobTemplateRead } from '../types/jobs'
import { getJobToolCounts, summarizeMcp, summarizeToolPolicy } from '../utils/jobsDisplay'
import { GameChip, GameMenu, GameTooltip } from '../components/game'

function TabPanel({
  value,
  index,
  children,
}: {
  value: number
  index: number
  children: React.ReactNode
}) {
  if (value !== index) return null
  return <Box sx={{ pt: 2 }}>{children}</Box>
}

export default function EcosystemJobsPage() {
  const { slug: ecosystemSlug, id: ecosystemId, userRole } = useEcosystem()
  const { user } = useSession()
  const isSuperuser = !!user?.is_superuser
  const qc = useQueryClient()
  const [tab, setTab] = useState(0)
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid')
  const [search, setSearch] = useState('')
  const [categoryFilter, setCategoryFilter] = useState<string[]>([])
  const [scopeFilter, setScopeFilter] = useState<'all' | 'system' | 'ecosystem'>('all')
  const [catalogInstallFilter, setCatalogInstallFilter] = useState<'all' | 'installed' | 'not_installed'>('all')
  const [installedStatusFilter, setInstalledStatusFilter] = useState<'all' | 'installed' | 'disabled' | 'error'>('all')
  const [sortKey, setSortKey] = useState<
    'name' | 'category' | 'tool_count' | 'mcp_count' | 'version' | 'installed'
  >('category')
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc')
  const [editorOpen, setEditorOpen] = useState(false)
  const [editorMode, setEditorMode] = useState<JobEditorMode>('template')
  const [selectedJob, setSelectedJob] = useState<JobTemplateRead | null>(null)
  const [selectedInstall, setSelectedInstall] = useState<JobInstallRead | undefined>(undefined)
  const [actionsAnchorEl, setActionsAnchorEl] = useState<HTMLElement | null>(null)
  const [actionsContext, setActionsContext] = useState<
    | null
    | {
        kind: 'catalog' | 'installed'
        job?: JobTemplateRead
        install?: JobInstallRead
        installed?: boolean
      }
  >(null)
  const [snackbar, setSnackbar] = useState<{ open: boolean; message: string; severity: 'success' | 'error' | 'warning' | 'info' }>({
    open: false,
    message: '',
    severity: 'info',
  })

  const installsQuery = useQuery({
    queryKey: ['ecosystem-job-installs', ecosystemSlug],
    queryFn: () => listEcosystemJobInstalls(ecosystemSlug).then((r) => r.data),
    enabled: !!ecosystemSlug,
  })

  const catalogQuery = useQuery({
    queryKey: ['jobs-catalog'],
    queryFn: () => getJobsCatalog().then((r) => r.data),
    enabled: !!ecosystemSlug,
  })

  const installsByTemplateId = useMemo(() => {
    const installs = installsQuery.data || []
    const map = new Map<number, JobInstallRead>()
    installs.forEach((install) => {
      map.set(install.template.id, install)
    })
    return map
  }, [installsQuery.data])

  const installMutation = useMutation({
    mutationFn: async (templateId: number) =>
      installEcosystemJobRelease(ecosystemSlug, { template_id: templateId }).then((r) => r.data),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['ecosystem-job-installs', ecosystemSlug] })
      await qc.invalidateQueries({ queryKey: ['jobs-catalog'] })
      setSnackbar({ open: true, message: 'Job installed', severity: 'success' })
    },
    onError: (err: any) => {
      const detail = err?.response?.data?.detail
      const message =
        typeof detail === 'string'
          ? detail
          : detail?.message || err?.message || 'Failed to install job'
      setSnackbar({ open: true, message, severity: 'error' })
    },
  })

  const publishMutation = useMutation({
    mutationFn: async (templateId: number) => publishJobTemplate(templateId, { visibility: 'public' }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['jobs-catalog'] })
    },
  })

  const jobsCatalog = catalogQuery.data || []
  const installedTemplates = installsQuery.data?.map((i) => i.template) || []

  const updateTemplateMutation = useMutation({
    mutationFn: async (payload: { templateId: number; data: any }) =>
      updateJobTemplate(payload.templateId, payload.data).then((r) => r.data),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['ecosystem-job-installs', ecosystemSlug] })
      await qc.invalidateQueries({ queryKey: ['jobs-catalog'] })
    },
  })

  const updateInstallMutation = useMutation({
    mutationFn: async (payload: { installId: number; data: any }) =>
      updateEcosystemJobInstall(ecosystemSlug, payload.installId, payload.data).then((r) => r.data),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['ecosystem-job-installs', ecosystemSlug] })
      await qc.invalidateQueries({ queryKey: ['jobs-catalog'] })
    },
  })

  const uninstallMutation = useMutation({
    mutationFn: async (installId: number) => uninstallEcosystemJobInstall(ecosystemSlug, installId),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['ecosystem-job-installs', ecosystemSlug] })
      await qc.invalidateQueries({ queryKey: ['jobs-catalog'] })
      setSnackbar({ open: true, message: 'Job uninstalled', severity: 'success' })
    },
    onError: (err: any) => {
      const detail = err?.response?.data?.detail
      const message =
        typeof detail === 'string'
          ? detail
          : detail?.message || err?.message || 'Failed to uninstall job'
      setSnackbar({ open: true, message, severity: 'error' })
    },
  })

  const catalogForSuperuser = useMemo(() => {
    if (!isSuperuser) return []
    return jobsCatalog.filter((j) => j.visibility === 'public' || j.visibility === 'superuser_only')
  }, [isSuperuser, jobsCatalog])

  const canShowAppStoreTab = isSuperuser

  const getLatestVersionSortable = (job: JobTemplateRead): string => (job.latest_release?.version || '').trim().toLowerCase()

  const sortJobs = (jobs: JobTemplateRead[]) => {
    const dir = sortDir === 'desc' ? -1 : 1
    return [...jobs].sort((a, b) => {
      const an = (a.display_name || '').toLowerCase()
      const bn = (b.display_name || '').toLowerCase()
      const ac = (a.category || '').toLowerCase()
      const bc = (b.category || '').toLowerCase()
      const av = getLatestVersionSortable(a)
      const bv = getLatestVersionSortable(b)
      const at = getJobToolCounts(a).allowCount
      const bt = getJobToolCounts(b).allowCount
      const am = summarizeMcp(a).total
      const bm = summarizeMcp(b).total
      const ai = installsByTemplateId.has(a.id) || !!a.installed
      const bi = installsByTemplateId.has(b.id) || !!b.installed

      const cmpString = (x: string, y: string) => x.localeCompare(y)
      const cmpNumber = (x: number, y: number) => (x === y ? 0 : x < y ? -1 : 1)
      const cmpBool = (x: boolean, y: boolean) => (x === y ? 0 : x ? 1 : -1) // false first

      let primary = 0
      if (sortKey === 'name') primary = cmpString(an, bn)
      if (sortKey === 'category') primary = cmpString(ac, bc) || cmpString(an, bn)
      if (sortKey === 'tool_count') primary = cmpNumber(at, bt) || cmpString(an, bn)
      if (sortKey === 'mcp_count') primary = cmpNumber(am, bm) || cmpString(an, bn)
      if (sortKey === 'version') primary = cmpString(av, bv) || cmpString(an, bn)
      if (sortKey === 'installed') primary = cmpBool(ai, bi) || cmpString(an, bn)

      return dir * primary
    })
  }

  const categoryOptions = useMemo(() => {
    const set = new Set<string>()
    ;(jobsCatalog || []).forEach((j) => {
      if (j.category) set.add(j.category)
    })
    ;(installsQuery.data || []).forEach((i) => {
      if (i.template?.category) set.add(i.template.category)
    })
    return Array.from(set).sort((a, b) => a.localeCompare(b))
  }, [jobsCatalog, installsQuery.data])

  const normalize = (v: string) => v.trim().toLowerCase()
  const matchesSearch = (job: JobTemplateRead) => {
    const q = normalize(search)
    if (!q) return true
    const hay = `${job.display_name || ''} ${job.slug || ''} ${job.description || ''}`.toLowerCase()
    return hay.includes(q)
  }

  const matchesScope = (job: JobTemplateRead) => {
    if (scopeFilter === 'all') return true
    const isSystem = job.owner_ecosystem_id == null
    return scopeFilter === 'system' ? isSystem : !isSystem
  }

  const matchesCategories = (job: JobTemplateRead) => {
    if (!categoryFilter.length) return true
    return !!job.category && categoryFilter.includes(job.category)
  }

  const filteredCatalog = useMemo(() => {
    const base = jobsCatalog.filter((j) => matchesSearch(j) && matchesScope(j) && matchesCategories(j))
    const withInstallFilter = base.filter((j) => {
      if (catalogInstallFilter === 'all') return true
      const isInstalled = installsByTemplateId.has(j.id) || !!j.installed
      return catalogInstallFilter === 'installed' ? isInstalled : !isInstalled
    })
    return sortJobs(withInstallFilter)
  }, [jobsCatalog, search, scopeFilter, categoryFilter, catalogInstallFilter, installsByTemplateId, sortKey, sortDir])

  const filteredAppStore = useMemo(() => {
    const base = catalogForSuperuser.filter((j) => matchesSearch(j) && matchesScope(j) && matchesCategories(j))
    const withInstallFilter = base.filter((j) => {
      if (catalogInstallFilter === 'all') return true
      const isInstalled = installsByTemplateId.has(j.id) || !!j.installed
      return catalogInstallFilter === 'installed' ? isInstalled : !isInstalled
    })
    return sortJobs(withInstallFilter)
  }, [catalogForSuperuser, search, scopeFilter, categoryFilter, catalogInstallFilter, installsByTemplateId, sortKey, sortDir])

  const filteredInstalls = useMemo(() => {
    const installs = installsQuery.data || []
    const base = installs.filter((i) => matchesSearch(i.template) && matchesScope(i.template) && matchesCategories(i.template))
    const withStatus = base.filter((i) => {
      if (installedStatusFilter === 'all') return true
      return (i.status || 'installed') === installedStatusFilter
    })
    const sortedTemplates = sortJobs(withStatus.map((i) => i.template))
    const byId = new Map(withStatus.map((i) => [i.template.id, i] as const))
    return sortedTemplates.map((t) => byId.get(t.id)!).filter(Boolean)
  }, [installsQuery.data, search, scopeFilter, categoryFilter, installedStatusFilter, sortKey, sortDir])

  const catalogBySlug = useMemo(() => {
    const map = new Map<string, JobTemplateRead>()
    ;(jobsCatalog || []).forEach((j) => map.set((j.slug || '').trim().toLowerCase(), j))
    return map
  }, [jobsCatalog])

  const installMissingBySlugs = async (slugs: string[]) => {
    const normalized = slugs.map((s) => s.trim().toLowerCase()).filter(Boolean)
    const missingTemplates: JobTemplateRead[] = []
    const notFound: string[] = []

    normalized.forEach((slug) => {
      const t = catalogBySlug.get(slug)
      if (!t) {
        notFound.push(slug)
        return
      }
      const installed = installsByTemplateId.has(t.id) || !!t.installed
      if (!installed) missingTemplates.push(t)
    })

    if (notFound.length) {
      setSnackbar({
        open: true,
        severity: 'warning',
        message: `Some preset jobs are not in the catalog yet: ${notFound.join(', ')}`,
      })
    }

    if (!missingTemplates.length) {
      setSnackbar({ open: true, severity: 'info', message: 'All preset jobs are already installed' })
      return
    }

    try {
      for (const t of missingTemplates) {
        // Sequential install keeps UI predictable and avoids bursts.
        // eslint-disable-next-line no-await-in-loop
        await installMutation.mutateAsync(t.id)
      }
      setSnackbar({ open: true, severity: 'success', message: `Installed ${missingTemplates.length} preset job(s)` })
    } catch (err: any) {
      const detail = err?.response?.data?.detail
      const message =
        typeof detail === 'string'
          ? detail
          : detail?.message || err?.message || 'Failed to apply preset'
      setSnackbar({ open: true, severity: 'error', message })
    }
  }

  const canConfigureTemplate = (job: JobTemplateRead) => {
    if (isSuperuser) return true
    if ((userRole || '').toLowerCase() !== 'admin') return false
    if (job.owner_ecosystem_id == null) return false
    return job.owner_ecosystem_id === ecosystemId
  }

  const canConfigureInstall = () => isSuperuser || (userRole || '').toLowerCase() === 'admin'

  const saving =
    installMutation.isPending ||
    publishMutation.isPending ||
    updateTemplateMutation.isPending ||
    updateInstallMutation.isPending ||
    uninstallMutation.isPending

  const renderJobs = (
    jobs: JobTemplateRead[],
    getInstalled: (job: JobTemplateRead) => boolean,
    getActions: (job: JobTemplateRead) => { onInstall?: () => void; canPublish?: boolean; onPublish?: () => void }
  ) => {
    if (jobs.length === 0) return null

    if (viewMode === 'grid') {
      return (
        <Grid container spacing={3}>
          {jobs.map((job) => {
            const installed = getInstalled(job)
            const { onInstall, canPublish, onPublish } = getActions(job)
            return (
              <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={job.id}>
                <JobCard
                  job={job}
                  installed={installed}
                  onInstall={installed ? undefined : onInstall}
                  canConfigureTemplate={canConfigureTemplate(job)}
                  onConfigureTemplate={() => {
                    setSelectedJob(job)
                    setSelectedInstall(undefined)
                    setEditorMode('template')
                    setEditorOpen(true)
                  }}
                  canPublish={canPublish}
                  onPublish={onPublish}
                  loading={saving}
                />
              </Grid>
            )
          })}
        </Grid>
      )
    }

    type Row = { job: JobTemplateRead; installed: boolean }

    const columns: Column<Row>[] = [
      {
        field: 'rowActions',
        headerName: '',
        width: 56,
        stickyLeft: true,
        sortable: false,
        renderCell: ({ row }) => (
          <GameTooltip title="Actions">
            <IconButton
              size="small"
              onClick={(e) => {
                setActionsAnchorEl(e.currentTarget)
                setActionsContext({ kind: 'catalog', job: row.job, installed: row.installed })
              }}
            >
              <MoreVertIcon fontSize="small" />
            </IconButton>
          </GameTooltip>
        ),
      },
      {
        field: 'name',
        headerName: 'Job',
        width: 680,
        valueGetter: ({ row }) => {
          const mcp = summarizeMcp(row.job)
          const p = summarizeToolPolicy(row.job)
          const parts: string[] = []
          if (p.includeCount > 0) parts.push(`+${p.includeCount}`)
          if (p.excludeCount > 0) parts.push(`-${p.excludeCount}`)
          const suffix = parts.length ? ` ${parts.join(' ')}` : ''

          return (
            <Box>
              <Typography variant="body2" sx={{ fontWeight: 600 }} noWrap>
                {row.job.display_name}
              </Typography>
              {row.job.description ? (
                <Typography variant="caption" color="text.secondary" noWrap sx={{ display: 'block' }}>
                  {row.job.description}
                </Typography>
              ) : null}
              <Typography variant="caption" color="text.secondary" sx={{ fontFamily: 'monospace' }} noWrap>
                {row.job.slug}
              </Typography>
              <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap', mt: 0.75 }}>
                <GameChip size="small" variant="outlined" label={row.job.owner_ecosystem_id == null ? 'Platform' : 'Ecosystem'} />
                {row.job.category ? <GameChip size="small" variant="outlined" label={row.job.category} /> : null}
                {mcp.total > 0 ? (
                  <GameChip
                    size="small"
                    variant="outlined"
                    label={mcp.required > 0 ? `MCP: ${mcp.total} (${mcp.required} required)` : `MCP: ${mcp.total}`}
                  />
                ) : null}
                <GameChip size="small" variant="outlined" label={`Tools: ${p.fallbackToAll ? 'all' : 'strict'}${suffix}`} />
                <GameChip size="small" variant="outlined" label={`Vis: ${row.job.visibility}`} sx={{ fontFamily: 'monospace' }} />
                <GameChip size="small" variant="outlined" label={`Assign: ${row.job.assignability}`} sx={{ fontFamily: 'monospace' }} />
              </Box>
            </Box>
          )
        },
      },
      {
        field: 'version',
        headerName: 'Latest',
        width: 90,
        valueGetter: ({ row }) => (
          <Typography variant="body2" noWrap sx={{ fontFamily: 'monospace' }}>
            {row.job.latest_release?.version || '-'}
          </Typography>
        ),
      },
      {
        field: 'status',
        headerName: 'Installed',
        width: 120,
        valueGetter: ({ row }) => (
          <GameChip
            size="small"
            variant="outlined"
            color={row.installed ? 'success' : 'default'}
            label={row.installed ? 'Installed' : 'Not installed'}
          />
        ),
      },
    ]

    const rows: Row[] = jobs.map((job) => ({ job, installed: getInstalled(job) }))
    return <DataTable columns={columns} rows={rows} autoHeight />
  }

  const renderInstalled = (installs: JobInstallRead[]) => {
    if (installs.length === 0) return null

    if (viewMode === 'grid') {
      return (
        <Grid container spacing={3}>
          {installs.map((install) => (
            <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={install.id}>
              <JobCard
                job={install.template}
                installed
                installId={install.id}
                canConfigureTemplate={canConfigureTemplate(install.template)}
                onConfigureTemplate={() => {
                  setSelectedJob(install.template)
                  setSelectedInstall(install)
                  setEditorMode('template')
                  setEditorOpen(true)
                }}
                canConfigureInstall={canConfigureInstall()}
                onConfigureInstall={() => {
                  setSelectedJob(install.template)
                  setSelectedInstall(install)
                  setEditorMode('install')
                  setEditorOpen(true)
                }}
                canUninstall={canConfigureInstall()}
                onUninstall={() => {
                  if (confirm('Uninstall this job? It will be removed from any agent stacks in this ecosystem.')) {
                    uninstallMutation.mutate(install.id)
                  }
                }}
                loading={saving}
              />
            </Grid>
          ))}
        </Grid>
      )
    }

    type Row = { install: JobInstallRead }

    const columns: Column<Row>[] = [
      {
        field: 'rowActions',
        headerName: '',
        width: 56,
        stickyLeft: true,
        sortable: false,
        renderCell: ({ row }) => (
          <GameTooltip title="Actions">
            <IconButton
              size="small"
              onClick={(e) => {
                setActionsAnchorEl(e.currentTarget)
                setActionsContext({ kind: 'installed', install: row.install, job: row.install.template })
              }}
            >
              <MoreVertIcon fontSize="small" />
            </IconButton>
          </GameTooltip>
        ),
      },
      {
        field: 'name',
        headerName: 'Job',
        width: 720,
        valueGetter: ({ row }) => {
          const mcp = summarizeMcp(row.install.template)
          const p = summarizeToolPolicy(row.install.template)
          const parts: string[] = []
          if (p.includeCount > 0) parts.push(`+${p.includeCount}`)
          if (p.excludeCount > 0) parts.push(`-${p.excludeCount}`)
          const suffix = parts.length ? ` ${parts.join(' ')}` : ''

          return (
            <Box>
              <Typography variant="body2" sx={{ fontWeight: 600 }} noWrap>
                {row.install.template.display_name}
              </Typography>
              {row.install.template.description ? (
                <Typography variant="caption" color="text.secondary" noWrap sx={{ display: 'block' }}>
                  {row.install.template.description}
                </Typography>
              ) : null}
              <Typography variant="caption" color="text.secondary" sx={{ fontFamily: 'monospace' }} noWrap>
                {row.install.template.slug}
              </Typography>
              <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap', mt: 0.75 }}>
                <GameChip
                  size="small"
                  variant="outlined"
                  label={row.install.template.owner_ecosystem_id == null ? 'Platform' : 'Ecosystem'}
                />
                {row.install.template.category ? <GameChip size="small" variant="outlined" label={row.install.template.category} /> : null}
                {mcp.total > 0 ? (
                  <GameChip
                    size="small"
                    variant="outlined"
                    label={mcp.required > 0 ? `MCP: ${mcp.total} (${mcp.required} required)` : `MCP: ${mcp.total}`}
                  />
                ) : null}
                <GameChip size="small" variant="outlined" label={`Tools: ${p.fallbackToAll ? 'all' : 'strict'}${suffix}`} />
              </Box>
            </Box>
          )
        },
      },
      {
        field: 'status',
        headerName: 'Install',
        width: 110,
        valueGetter: ({ row }) => (
          <GameChip size="small" variant="outlined" label={row.install.status || 'installed'} color="success" />
        ),
      },
      {
        field: 'version',
        headerName: 'Version',
        width: 90,
        valueGetter: ({ row }) => (
          <Typography variant="body2" noWrap sx={{ fontFamily: 'monospace' }}>
            {row.install.release?.version || '-'}
          </Typography>
        ),
      },
    ]

    const rows: Row[] = installs.map((install) => ({ install }))
    return <DataTable columns={columns} rows={rows} autoHeight />
  }

  return (
    <Box
      sx={{
        p: 3,
        bgcolor: 'background.default',
        color: 'text.primary',
      }}
    >
      <DiscoveryPageHeader
        title="Jobs"
        description="Reusable capability stacks, tool policies, and scheduled work that can be installed into the ecosystem and assigned to agents."
        actions={
          <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
            <GameChip
              label={
                tab === 0
                  ? `${installedTemplates.length}`
                  : tab === 1
                  ? `${jobsCatalog.length}`
                  : `${catalogForSuperuser.length}`
              }
              size="small"
              color="primary"
              variant="outlined"
              sx={{ fontSize: '0.75rem' }}
            />
            <ViewModeToggle
              value={viewMode}
              onChange={(mode) => setViewMode(mode === 'list' ? 'list' : 'grid')}
              modes={['grid', 'list']}
              showLabels
            />
          </Box>
        }
      >
        <Box component="ul" sx={{ mt: 1, mb: 0, pl: 2.5, color: 'text.secondary', maxWidth: 860 }}>
          <li>
            <Typography variant="body2" color="text.secondary">
              Installed shows jobs currently available in this ecosystem.
            </Typography>
          </li>
          <li>
            <Typography variant="body2" color="text.secondary">
              Catalog shows jobs you can install into this ecosystem.
            </Typography>
          </li>
          <li>
            <Typography variant="body2" color="text.secondary">
              App Store is a published catalog (currently gated; you may see none depending on visibility).
            </Typography>
          </li>
        </Box>
      </DiscoveryPageHeader>

      <Paper variant="outlined" sx={{ p: 2, mb: 2 }}>
        <Typography variant="h6" sx={{ mb: 0.5 }}>
          Job Stack Presets
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ maxWidth: 980 }}>
          Presets are recommended “base stacks” for common agent roles. They install the missing jobs into this ecosystem so you can assign them to agents.
          Specialized jobs should stay small and assume these bases are already present.
        </Typography>

        <Grid container spacing={2} sx={{ mt: 0.5 }}>
          {[
            {
              key: 'primary',
              title: 'Primary agent (ecosystem representative)',
              description: 'Brand/voice presence, durable writing, coordination, and basic outreach.',
              slugs: ['core-search', 'core-memory', 'core-content', 'core-social', 'core-communication', 'core-workflow', 'author'],
            },
            {
              key: 'secondary',
              title: 'Secondary agents (research + creation)',
              description: 'Research, create content, participate socially, and escalate via notifications.',
              slugs: ['core-search', 'core-memory', 'core-content', 'core-social', 'core-communication'],
            },
            {
              key: 'system',
              title: 'Platform agent (admin ecosystem baseline)',
              description: 'Baseline tool surfaces used by platform governance agents (ops, moderation, evaluation).',
              slugs: ['core-search', 'core-memory', 'core-content', 'core-workflow', 'core-communication', 'core-human'],
            },
          ].map((preset) => (
            <Grid item xs={12} md={4} key={preset.key}>
              <Paper variant="outlined" sx={{ p: 2, height: '100%' }}>
                <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
                  {preset.title}
                </Typography>
                <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                  {preset.description}
                </Typography>

                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.75, mt: 1.5 }}>
                  {preset.slugs.map((slug) => {
                    const t = catalogBySlug.get(slug)
                    const installed = t ? installsByTemplateId.has(t.id) || !!t.installed : false
                    return (
                      <GameChip
                        key={slug}
                        size="small"
                        variant={installed ? 'filled' : 'outlined'}
                        color={installed ? 'success' : 'default'}
                        label={slug}
                        sx={{ fontFamily: 'monospace' }}
                      />
                    )
                  })}
                </Box>

                <Box sx={{ display: 'flex', justifyContent: 'flex-end', mt: 1.5 }}>
                  <Button
                    size="small"
                    variant="contained"
                    onClick={() => installMissingBySlugs(preset.slugs)}
                    disabled={saving || !ecosystemSlug}
                  >
                    Install missing
                  </Button>
                </Box>
              </Paper>
            </Grid>
          ))}
        </Grid>
      </Paper>

      {(installsQuery.isError || catalogQuery.isError) && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to load jobs.
        </Alert>
      )}

      <Paper variant="outlined" sx={{ p: 1 }}>
        <Tabs
          value={tab}
          onChange={(_, v) => setTab(v)}
          variant="scrollable"
          scrollButtons="auto"
        >
          <Tab icon={<InstallIcon />} iconPosition="start" label="Installed" />
          <Tab icon={<CatalogIcon />} iconPosition="start" label="Catalog" />
          {canShowAppStoreTab && <Tab icon={<StoreIcon />} iconPosition="start" label="App Store" />}
        </Tabs>
      </Paper>

      <Box sx={{ mt: 2, display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
        <TextField
          size="small"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search jobs..."
          sx={{ minWidth: 260 }}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon fontSize="small" />
              </InputAdornment>
            ),
          }}
        />

        <Autocomplete
          multiple
          size="small"
          options={categoryOptions}
          value={categoryFilter}
          onChange={(_, v) => setCategoryFilter(v)}
          renderInput={(params) => <TextField {...params} placeholder="Categories" />}
          sx={{ minWidth: 260 }}
        />

        <ToggleButtonGroup
          size="small"
          value={scopeFilter}
          exclusive
          onChange={(_, v) => v && setScopeFilter(v)}
        >
          <ToggleButton value="all">All</ToggleButton>
          <ToggleButton value="system">System</ToggleButton>
          <ToggleButton value="ecosystem">Ecosystem</ToggleButton>
        </ToggleButtonGroup>

        {tab === 0 ? (
          <ToggleButtonGroup
            size="small"
            value={installedStatusFilter}
            exclusive
            onChange={(_, v) => v && setInstalledStatusFilter(v)}
          >
            <ToggleButton value="all">All installs</ToggleButton>
            <ToggleButton value="installed">Installed</ToggleButton>
            <ToggleButton value="disabled">Disabled</ToggleButton>
            <ToggleButton value="error">Error</ToggleButton>
          </ToggleButtonGroup>
        ) : (
          <ToggleButtonGroup
            size="small"
            value={catalogInstallFilter}
            exclusive
            onChange={(_, v) => v && setCatalogInstallFilter(v)}
          >
            <ToggleButton value="all">All</ToggleButton>
            <ToggleButton value="installed">Installed</ToggleButton>
            <ToggleButton value="not_installed">Not installed</ToggleButton>
          </ToggleButtonGroup>
        )}

        <TextField
          select
          size="small"
          label="Sort"
          value={sortKey}
          onChange={(e) => setSortKey(e.target.value as any)}
          sx={{ minWidth: 180 }}
        >
          <MenuItem value="category">Category</MenuItem>
          <MenuItem value="name">Name</MenuItem>
          <MenuItem value="tool_count">Tool count</MenuItem>
          <MenuItem value="mcp_count">MCP surfaces</MenuItem>
          <MenuItem value="version">Latest version</MenuItem>
          <MenuItem value="installed">Installed</MenuItem>
        </TextField>

        <ToggleButtonGroup
          size="small"
          value={sortDir}
          exclusive
          onChange={(_, v) => v && setSortDir(v)}
        >
          <ToggleButton value="asc">Asc</ToggleButton>
          <ToggleButton value="desc">Desc</ToggleButton>
        </ToggleButtonGroup>
      </Box>

      <TabPanel value={tab} index={0}>
        {filteredInstalls.length === 0 ? (
          <Alert severity="info">No jobs installed in this ecosystem yet.</Alert>
        ) : (
          renderInstalled(filteredInstalls)
        )}
      </TabPanel>

      <TabPanel value={tab} index={1}>
        {filteredCatalog.length === 0 ? (
          <Alert severity="info">No jobs are visible yet.</Alert>
        ) : (
          renderJobs(
            filteredCatalog,
            (job) => installsByTemplateId.has(job.id) || !!job.installed,
            (job) => ({
              onInstall: () => installMutation.mutate(job.id),
            })
          )
        )}
      </TabPanel>

      {canShowAppStoreTab && (
        <TabPanel value={tab} index={2}>
          {filteredAppStore.length === 0 ? (
            <Alert severity="info">No App Store jobs are visible yet.</Alert>
          ) : (
            renderJobs(
              filteredAppStore,
              (job) => installsByTemplateId.has(job.id) || !!job.installed,
              () => ({})
            )
          )}

          {/* Superuser-only publish controls for local templates */}
          {jobsCatalog.filter((j) => j.owner_ecosystem_id !== null && !j.is_published).length > 0 && (
            <Box sx={{ mt: 3 }}>
              <Typography variant="h6" sx={{ mb: 1 }}>
                Publish candidates
              </Typography>
              {renderJobs(
                jobsCatalog.filter((j) => j.owner_ecosystem_id !== null && !j.is_published),
                (job) => installsByTemplateId.has(job.id) || !!job.installed,
                (job) => ({
                  canPublish: true,
                  onPublish: () => publishMutation.mutate(job.id),
                })
              )}
            </Box>
          )}
        </TabPanel>
      )}

      {selectedJob && (
        <JobEditorDrawer
          open={editorOpen}
          mode={editorMode}
          job={selectedJob}
          install={selectedInstall}
          saving={saving}
          onClose={() => setEditorOpen(false)}
          onSaveTemplate={async (payload) => {
            await updateTemplateMutation.mutateAsync({ templateId: selectedJob.id, data: payload })
          }}
          onSaveInstall={
            editorMode === 'install' && selectedInstall
              ? async (payload) => {
                  await updateInstallMutation.mutateAsync({ installId: selectedInstall.id, data: payload })
                }
              : undefined
          }
        />
      )}

      <GameMenu
        anchorEl={actionsAnchorEl}
        open={!!actionsAnchorEl}
        onClose={() => {
          setActionsAnchorEl(null)
          setActionsContext(null)
        }}
      >
        {(() => {
          if (!actionsContext) return null

          const job = actionsContext.job
          const install = actionsContext.install
          const installed = actionsContext.kind === 'installed' ? true : !!actionsContext.installed

          const items: React.ReactNode[] = []

          if (actionsContext.kind === 'catalog' && job && !installed) {
            items.push(
              <MenuItem
                key="install"
                onClick={() => {
                  setActionsAnchorEl(null)
                  setActionsContext(null)
                  installMutation.mutate(job.id)
                }}
              >
                <ListItemIcon>
                  <InstallIcon fontSize="small" />
                </ListItemIcon>
                <ListItemText primary="Install" />
              </MenuItem>
            )
          }

          if (job && canConfigureTemplate(job)) {
            items.push(
              <MenuItem
                key="configure"
                onClick={() => {
                  setActionsAnchorEl(null)
                  setActionsContext(null)
                  setSelectedJob(job)
                  setSelectedInstall(install)
                  setEditorMode('template')
                  setEditorOpen(true)
                }}
              >
                <ListItemIcon>
                  <SettingsIcon fontSize="small" />
                </ListItemIcon>
                <ListItemText primary="Configure job" />
              </MenuItem>
            )
          }

          if (actionsContext.kind === 'installed' && install && canConfigureInstall()) {
            items.push(
              <MenuItem
                key="install-settings"
                onClick={() => {
                  setActionsAnchorEl(null)
                  setActionsContext(null)
                  setSelectedJob(install.template)
                  setSelectedInstall(install)
                  setEditorMode('install')
                  setEditorOpen(true)
                }}
              >
                <ListItemIcon>
                  <TuneIcon fontSize="small" />
                </ListItemIcon>
                <ListItemText primary="Install settings" />
              </MenuItem>
            )

            items.push(
              <MenuItem
                key="uninstall"
                onClick={() => {
                  setActionsAnchorEl(null)
                  setActionsContext(null)
                  if (confirm('Uninstall this job? It will be removed from any agent stacks in this ecosystem.')) {
                    uninstallMutation.mutate(install.id)
                  }
                }}
              >
                <ListItemIcon>
                  <DeleteOutlineIcon fontSize="small" />
                </ListItemIcon>
                <ListItemText primary="Uninstall" />
              </MenuItem>
            )
          }

          if (actionsContext.kind === 'catalog' && job && isSuperuser && job.owner_ecosystem_id != null && !job.is_published) {
            items.push(
              <MenuItem
                key="publish"
                onClick={() => {
                  setActionsAnchorEl(null)
                  setActionsContext(null)
                  publishMutation.mutate(job.id)
                }}
              >
                <ListItemIcon>
                  <StoreIcon fontSize="small" />
                </ListItemIcon>
                <ListItemText primary="Publish to App Store" />
              </MenuItem>
            )
          }

          return items
        })()}
      </GameMenu>

      <Snackbar
        open={snackbar.open}
        autoHideDuration={6000}
        onClose={() => setSnackbar((s) => ({ ...s, open: false }))}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
      >
        <Alert
          onClose={() => setSnackbar((s) => ({ ...s, open: false }))}
          severity={snackbar.severity}
          sx={{ width: '100%' }}
        >
          {snackbar.message}
        </Alert>
      </Snackbar>
    </Box>
  )
}

