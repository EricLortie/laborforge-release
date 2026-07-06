import React, { useCallback, useMemo, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import ArchiveIcon from '@mui/icons-material/Archive'
import BoltIcon from '@mui/icons-material/Bolt'
import BuildIcon from '@mui/icons-material/Build'
import CancelIcon from '@mui/icons-material/Cancel'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import UploadIcon from '@mui/icons-material/CloudUpload'
import DownloadIcon from '@mui/icons-material/Download'
import PersonIcon from '@mui/icons-material/Person'
import AgentIcon from '@mui/icons-material/SmartToy'
import StarIcon from '@mui/icons-material/Star'
import DisabledIcon from '@mui/icons-material/ToggleOff'
import EnabledIcon from '@mui/icons-material/ToggleOn'
import {
  Alert,
  Box,
  Button,
  Grid,
  IconButton,
  Snackbar,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  archiveAgentNow,
  cancelAgentArchiving,
  deleteAgent,
  downloadAgentTemplate,
  extendAgentLifespan,
  flagAgentForArchiving,
  forkAgent,
  getActivityControlEffective,
  getAgentMemoryCountsBatch,
  getAgents,
  toggleAgent,
  type ActivityControlEffectiveResponse
} from '../api'
import AgentCard from '../components/AgentCard'
import { ViewModeToggle } from '../components/common'
import DataTable, { Column } from '../components/DataTable'
import { useEcosystem } from '../components/EcosystemProvider'
import {
  GameButton,
  GameCard,
  GameChip,
  GameDiscoverHeader,
  GameSearchFilterPanel,
  GameTooltip,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../components/game'
import type { GameDiscoverHeaderTab } from '../components/game/GameDiscoverHeader'
import { AgentJobsSummary } from '../components/jobs/AgentJobsSummary'
import LoadingSpinner from '../components/LoadingSpinner'
import { useSession } from '../components/SessionManager'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import type { AgentRead } from '../types'
import { navigateWithIntent } from '../utils/navigationLoading'
import { buildResourceUrl } from '../utils/resourceUrls'
// src/pages/AgentsPage.tsx

// =============================================================================
// TAB CONFIGURATION
// =============================================================================

type AgentTab = 'all' | 'enabled' | 'disabled' | 'system' | 'instinct' | 'archived'

const AGENT_TABS: GameDiscoverHeaderTab[] = [
  { value: 'all', label: 'All Agents', icon: <AgentIcon /> },
  { value: 'enabled', label: 'Enabled', icon: <EnabledIcon /> },
  { value: 'disabled', label: 'Disabled', icon: <DisabledIcon /> },
  { value: 'system', label: 'System', icon: <BuildIcon /> },
  { value: 'instinct', label: 'Instincts', icon: <BoltIcon /> },
  { value: 'archived', label: 'Archived', icon: <ArchiveIcon /> },
]

// Map tabs to filter configurations
const TAB_CONFIG: Record<AgentTab, {
  statusFilter: 'all' | 'enabled' | 'disabled'
  typeFilter: 'all' | 'primary' | 'system' | 'custom'
  lifecycleFilter: 'active' | 'archiving' | 'archived' | 'all'
  classFilter?: 'all' | 'instinct'
}> = {
  'all': { statusFilter: 'all', typeFilter: 'all', lifecycleFilter: 'active' },
  'enabled': { statusFilter: 'enabled', typeFilter: 'all', lifecycleFilter: 'active' },
  'disabled': { statusFilter: 'disabled', typeFilter: 'all', lifecycleFilter: 'active' },
  'system': { statusFilter: 'all', typeFilter: 'system', lifecycleFilter: 'active' },
  'instinct': { statusFilter: 'all', typeFilter: 'all', lifecycleFilter: 'active', classFilter: 'instinct' },
  'archived': { statusFilter: 'all', typeFilter: 'all', lifecycleFilter: 'archived' },
}

export default function AgentsPage() {
  const qc = useQueryClient()
  const { id: ecosystemId, primary_agent_id, slug, is_active } = useEcosystem()
  const { user } = useSession()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  // Tab state from URL
  const activeTab = (searchParams.get('tab') as AgentTab) || 'all'
  const tabConfig = TAB_CONFIG[activeTab] || TAB_CONFIG['all']

  // Tab change handler
  const handleTabChange = useCallback((newTab: string) => {
    setSearchParams({ tab: newTab })
  }, [setSearchParams])

  // Search filter (independent of tabs)
  const [nameFilter, setNameFilter] = useState('')

  // Derive primary filters from active tab
  const typeFilter = tabConfig.typeFilter
  const statusFilter = tabConfig.statusFilter
  const lifecycleFilter = tabConfig.lifecycleFilter
  const classFilter = tabConfig.classFilter

  // Additional filters (manual overrides beyond tabs)
  const [consentFilter, setConsentFilter] = useState<'all' | 'consented' | 'pending' | 'deferred' | 'declined' | 'attention'>('all')
  // "Visiting" agents are agents that do NOT belong to this ecosystem (e.g., injected system agents from admin).
  // Default is to hide them to avoid confusing cross-ecosystem listings.
  const [showVisitingAgents, setShowVisitingAgents] = useState(false)

  // Form state (removed - now using dedicated edit page)
  const [snackbar, setSnackbar] = useState<{ open: boolean; message: string; severity: 'success' | 'error' }>({
    open: false,
    message: '',
    severity: 'success'
  })

  // View mode state
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid')

  // 1) load agents
  const {
    data: agents = [],
    isLoading,
    isError,
    error,
  } = useQuery<AgentRead[]>({
    queryKey: ['agents', ecosystemId, lifecycleFilter],
    queryFn: () => getAgents({ include_archived: lifecycleFilter === 'archived' || lifecycleFilter === 'all' }).then((r) => r.data as AgentRead[]),
    enabled: !!ecosystemId, // Only run when we have an ecosystem ID
  })

  useMarkRouteReady(isLoading)

  const { data: activityControl } = useQuery<ActivityControlEffectiveResponse>({
    queryKey: ['activity-control-effective-ecosystem', ecosystemId],
    queryFn: () => getActivityControlEffective({}).then(r => r.data),
    enabled: !!ecosystemId,
    staleTime: 10000,
  })

  const interactiveDecision = (activityControl as any)?.decisions?.interactive_chat
  const ecosystemChatBlocked = Boolean(interactiveDecision && interactiveDecision.allowed === false)
  const ecosystemChatBlockedReason = ecosystemChatBlocked
    ? `Chat paused (${interactiveDecision.scope}): ${interactiveDecision.reason}`
    : null

  // Load memory counts for all agents in a single batch request. The
  // previous pattern fired N independent /agent/{id}/count requests via
  // Promise.all — the audit observed 18 calls on this page when 18 agents
  // were visible (FRONTEND_AUDIT_2026_06_04.md finding #14). The batch
  // endpoint collapses that to one GROUP BY query server-side.
  const agentIds = useMemo(() => agents.map((a) => a.id), [agents])
  const { data: memoryCounts = {} } = useQuery<Record<number, number>>({
    queryKey: ['agent-memory-counts-batch', ecosystemId, agentIds],
    queryFn: async () => {
      if (agentIds.length === 0) return {}
      try {
        const response = await getAgentMemoryCountsBatch(agentIds)
        return response.data.counts ?? {}
      } catch {
        // Best-effort — return an empty map so badges render `0` instead of
        // throwing. This matches the per-agent fallback behaviour from the
        // previous implementation.
        return {}
      }
    },
    enabled: !!ecosystemId && agentIds.length > 0,
    staleTime: 30000, // Cache for 30 seconds
  })

  // Create and update mutations removed - now handled by dedicated edit page

  // 4) delete
  const deleteM = useMutation<void, Error, number>({
    mutationFn: (id) => deleteAgent(id).then(() => {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['agents'] }),
  })

  // 5) toggle
  const toggleM = useMutation<void, Error, number>({
    mutationFn: (id) => toggleAgent(id).then(() => {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['agents'] }),
  })

  const flagArchivingM = useMutation<AgentRead, Error, { agentId: number; days: number }>({
    mutationFn: ({ agentId, days }) => flagAgentForArchiving(agentId, { days_until_expiration: days }).then(r => r.data as AgentRead),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['agents'] })
  })

  const extendLifespanM = useMutation<AgentRead, Error, { agentId: number; days: number }>({
    mutationFn: ({ agentId, days }) => extendAgentLifespan(agentId, { additional_days: days }).then(r => r.data as AgentRead),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['agents'] })
  })

  const cancelArchivingM = useMutation<AgentRead, Error, number>({
    mutationFn: (agentId) => cancelAgentArchiving(agentId).then(r => r.data as AgentRead),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['agents'] })
  })

  const archiveNowM = useMutation<AgentRead, Error, number>({
    mutationFn: (agentId) => archiveAgentNow(agentId).then(r => r.data as AgentRead),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['agents'] })
  })

  const forkAgentM = useMutation<AgentRead, Error, { agentId: number; name?: string }>({
    mutationFn: ({ agentId, name }) => forkAgent(agentId, { name }).then(r => r.data as AgentRead),
    onSuccess: (agent) => {
      qc.invalidateQueries({ queryKey: ['agents'] })
      if (agent?.slug) {
        navigate(buildResourceUrl('agent', agent.slug, slug, { useSlug: true }))
      } else {
        navigate(buildResourceUrl('agent', agent.id, slug, { useSlug: false }))
      }
    }
  })

  // URL parameter handling removed - now using dedicated edit page

  // sorting state
  const [sortField, setSortField] = useState<string>('id')
  const [sortDirection, setSortDirection] = useState<'asc' | 'desc' | null>('asc')

  // Count of agents that would be revealed if the user enabled "Show visiting".
  // Drives the discoverability pill in the header so the visitor sees the
  // missing count without hunting for the toggle in the filter panel.
  const hiddenVisitingCount = useMemo(
    () => agents.filter((agent) => agent.ecosystem_id !== ecosystemId).length,
    [agents, ecosystemId],
  )

  // Filter and sort the agents
  const filteredAndSortedAgents = useMemo(() => {
    let filtered = agents.filter(agent => {
      // Hide "visiting" agents (not owned by this ecosystem) unless explicitly enabled.
      if (!showVisitingAgents && agent.ecosystem_id !== ecosystemId) {
        return false
      }

      // Name filter
      if (nameFilter && !agent.name.toLowerCase().includes(nameFilter.toLowerCase())) {
        return false
      }
      
      // Type filter
      if (typeFilter !== 'all') {
        if (typeFilter === 'primary' && agent.id !== primary_agent_id) {
          return false
        }
        if (typeFilter === 'system' && !agent.is_platform_agent) {
          return false
        }
        if (typeFilter === 'custom' && agent.is_platform_agent) {
          return false
        }
      }

      // Class filter (Instincts tab) — constrained-output reflex agents
      if (classFilter === 'instinct' && agent.agent_class !== 'instinct') {
        return false
      }

      // Status filter
      if (statusFilter !== 'all') {
        if (statusFilter === 'enabled' && !agent.enabled) {
          return false
        }
        if (statusFilter === 'disabled' && agent.enabled) {
          return false
        }
      }

      // Lifecycle filter
      const lifecycleStatus = (agent as any).lifecycle_status || 'active'
      if (lifecycleFilter !== 'all') {
        if (lifecycleFilter !== lifecycleStatus) {
          return false
        }
      }

      // Consent filter
      const consentStatus = (agent as any).consent_status || 'exempt'
      if (consentFilter !== 'all') {
        if (consentFilter === 'attention') {
          // Show agents needing attention (deferred, declined, conditions_pending)
          if (!['deferred', 'declined', 'conditions_pending'].includes(consentStatus)) {
            return false
          }
        } else if (consentFilter === 'pending') {
          // Show agents pending onboarding (pending, in_progress)
          if (!['pending', 'in_progress'].includes(consentStatus)) {
            return false
          }
        } else if (consentFilter !== consentStatus) {
          return false
        }
      }

      return true
    })

    // Sort
    if (sortField && sortDirection) {
      filtered.sort((a, b) => {
        let aValue: any = (a as any)[sortField]
        let bValue: any = (b as any)[sortField]

        // Handle special cases
        if (sortField === 'tools') {
          aValue = a.tools.join(', ')
          bValue = b.tools.join(', ')
        } else if (sortField === 'jobs') {
          aValue = (a.job_stack || []).map((j) => j.job_slug).join(', ')
          bValue = (b.job_stack || []).map((j) => j.job_slug).join(', ')
        } else if (sortField === 'provider') {
          aValue = a.provider || ''
          bValue = b.provider || ''
        } else if (sortField === 'confidence') {
          aValue = a.confidence || 0
          bValue = b.confidence || 0
        } else if (sortField === 'memory_scope') {
          aValue = a.memory_scope || ''
          bValue = b.memory_scope || ''
        } else if (sortField === 'enabled') {
          aValue = a.enabled ? '1' : '0'
          bValue = b.enabled ? '1' : '0'
        } else if (sortField === 'is_platform_agent') {
          aValue = a.is_platform_agent ? '1' : '0'
          bValue = b.is_platform_agent ? '1' : '0'
        } else {
          aValue = String(a[sortField as keyof AgentRead] || '')
          bValue = String(b[sortField as keyof AgentRead] || '')
        }

        // Convert to strings for comparison if needed
        if (typeof aValue === 'string') aValue = aValue.toLowerCase()
        if (typeof bValue === 'string') bValue = bValue.toLowerCase()

        if (aValue < bValue) return sortDirection === 'asc' ? -1 : 1
        if (aValue > bValue) return sortDirection === 'asc' ? 1 : -1
        return 0
      })
    }

    return filtered
  }, [agents, ecosystemId, showVisitingAgents, nameFilter, typeFilter, statusFilter, lifecycleFilter, classFilter, consentFilter, sortField, sortDirection, primary_agent_id])

  const handleSort = (field: string, direction: 'asc' | 'desc' | null) => {
    setSortField(field)
    setSortDirection(direction)
  }

  // handleSubmit function removed - now handled by dedicated edit page

  if (isLoading) {
    return (
      <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <LoadingSpinner message="Loading agents..." size="large" />
      </Box>
    )
  }

  if (isError) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography color="error">
          Error loading agents: {(error as Error).message}
        </Typography>
      </Box>
    )
  }

  // define table columns
  const columns: Column<AgentRead>[] = [
    { 
      field: 'name', 
      headerName: 'Name', 
      sortable: true, 
      width: 180,
      renderCell: ({ row }) => (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          {/* Primary agent star */}
          {row.id === primary_agent_id && (
            <GameTooltip title="Primary Agent">
              <StarIcon sx={{ color: 'warning.main', fontSize: 16 }} />
            </GameTooltip>
          )}
          
          {/* Agent type icon */}
          {row.is_platform_agent ? (
            <GameTooltip title="Platform Agent">
              <BuildIcon sx={{ color: 'primary.main', fontSize: 16 }} />
            </GameTooltip>
          ) : (
            <GameTooltip title="Custom Agent">
              <PersonIcon sx={{ color: 'secondary.main', fontSize: 16 }} />
            </GameTooltip>
          )}
          
          {/* Enabled/disabled status */}
          {row.enabled ? (
            <GameTooltip title="Enabled">
              <CheckCircleIcon sx={{ color: 'success.main', fontSize: 16 }} />
            </GameTooltip>
          ) : (
            <GameTooltip title="Disabled">
              <CancelIcon sx={{ color: 'error.main', fontSize: 16 }} />
            </GameTooltip>
          )}
          
          {/* Agent name */}
          <Button
            variant="text"
            size="small"
              onClick={() => navigateWithIntent(navigate, buildResourceUrl('agent', row.slug || row.id, slug, { useSlug: !!row.slug }))}
            sx={{
              fontWeight: row.id === primary_agent_id ? 'bold' : 'normal',
              textTransform: 'none',
              p: 0,
              minWidth: 'auto',
              color: 'inherit',
              '&:hover': {
                textDecoration: 'underline',
                backgroundColor: 'transparent'
              }
            }}
          >
            {row.name}
          </Button>
        </Box>
      )
    },
    {
      field: 'type',
      headerName: 'Type',
      sortable: true,
      width: 100,
      renderCell: ({ row }) => (
        <GameChip
          label={row.is_platform_agent ? 'Platform' : 'Custom'}
          size="small"
          color={row.is_platform_agent ? 'primary' : 'secondary'}
          variant="outlined"
          sx={{ fontSize: '0.75rem' }}
        />
      ),
    },
    { 
      field: 'persona', 
      headerName: 'Persona', 
      sortable: true, 
      width: 400,
      renderCell: ({ row }) => (
        <GameTooltip title={row.persona || 'No persona defined'}>
          <Typography 
            variant="body2" 
            sx={{ 
              maxWidth: 500,
              display: '-webkit-box',
              WebkitLineClamp: 3,
              WebkitBoxOrient: 'vertical',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              lineHeight: 1.4
            }}
          >
            {row.persona || 'No persona defined'}
          </Typography>
        </GameTooltip>
      )
    },
    {
      field: 'jobs',
      headerName: 'Jobs & Scheduled Work',
      sortable: false,
      width: 280,
      renderCell: ({ row }) => (
        <AgentJobsSummary jobStack={(row as any).job_stack || []} maxJobs={2} showScheduleSummary={true} />
      ),
    },
    { 
      field: 'model', 
      headerName: 'Model & Provider', 
      sortable: true, 
      width: 200,
      renderCell: ({ row }) => (
        <Box>
          <GameTooltip title={row.model || 'No model selected'}>
            <Typography variant="body2" sx={{ 
              maxWidth: 200, 
              overflow: 'hidden', 
              textOverflow: 'ellipsis', 
              whiteSpace: 'nowrap',
              fontFamily: 'monospace',
              fontSize: '0.8rem',
              mb: 0.25
            }}>
              {row.model || 'No model'}
            </Typography>
          </GameTooltip>
          {row.provider && (
            <Typography variant="caption" color="text.secondary" sx={{ fontFamily: 'monospace' }}>
              {row.provider}
            </Typography>
          )}
        </Box>
      )
    },
    {
      field: 'tools',
      headerName: 'Tools',
      sortable: true,
      width: 90,
      renderCell: ({ row }) => (
        <GameChip
          label={row.tools && row.tools.length > 0 ? row.tools.length : '0'}
          size="small"
          variant="outlined"
          sx={{ 
            fontSize: '0.75rem',
            color: 'text.secondary',
            borderColor: 'divider',
            minWidth: 40
          }}
        />
      ),
    },
    {
      field: 'jobs',
      headerName: 'Jobs',
      sortable: true,
      width: 90,
      renderCell: ({ row }) => (
        <GameChip
          label={row.job_stack && row.job_stack.length > 0 ? row.job_stack.length : '0'}
          size="small"
          variant="outlined"
          sx={{
            fontSize: '0.75rem',
            color: 'text.secondary',
            borderColor: 'divider',
            minWidth: 40
          }}
        />
      ),
    },
    {
      field: 'memory_scope',
      headerName: 'Memory',
      sortable: true,
      width: 90,
      renderCell: ({ row }) => (
        <GameChip
          label={row.memory_scope ? row.memory_scope.charAt(0).toUpperCase() + row.memory_scope.slice(1) : 'None'}
          size="small"
          variant="outlined"
          sx={{ 
            fontSize: '0.75rem',
            color: 'text.secondary',
            borderColor: 'divider'
          }}
        />
      ),
    },
    { 
      field: 'confidence', 
      headerName: 'Confidence', 
      sortable: true, 
      width: 100,
      renderCell: ({ row }) => (
        <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
          {((row.confidence || 0) * 100).toFixed(0)}%
        </Typography>
      )
    },
    {
      field: 'memory_count',
      headerName: 'Memories',
      sortable: false,
      width: 90,
      renderCell: ({ row }) => (
        <GameChip
          label={memoryCounts[row.id] || 0}
          size="small"
          color="primary"
          variant="outlined"
        />
      ),
    },
    {
      field: 'lifecycle',
      headerName: 'Lifecycle',
      sortable: true,
      width: 130,
      renderCell: ({ row }) => {
        const status = ((row as any).lifecycle_status || 'active') as string
        const days = (row as any).days_until_expiration as number | null | undefined
        const label = status === 'active'
          ? 'Active'
          : status === 'archiving'
          ? (typeof days === 'number' ? `Archiving (${days}d)` : 'Archiving')
          : status === 'archived'
          ? 'Archived'
          : status
        return (
          <GameChip
            label={label}
            size="small"
            variant="outlined"
            color={status === 'archived' ? 'warning' : status === 'archiving' ? 'info' : 'default'}
            sx={{ fontSize: '0.75rem' }}
          />
        )
      }
    },
    {
      field: 'actions',
      headerName: 'Actions',
      sortable: false,
      width: 260,
      renderCell: ({ row }: { row: AgentRead }) => (
        <Box sx={{ 
          display: 'grid', 
          gridTemplateColumns: '1fr 1fr', 
          gap: 0.5,
          width: '100%'
        }}>
          {/* Chat button - double width, first */}
          <Button
            size="small"
            variant="contained"
            color="primary"
            disabled={((row as any).lifecycle_status || 'active') === 'archived' || !row.enabled || ecosystemChatBlocked || is_active === false}
            onClick={() => navigateWithIntent(navigate, buildResourceUrl('ecosystem', slug, slug) + `/chat?agent=${row.id}`)}
            sx={{ 
              minWidth: 'auto', 
              px: 1,
              gridColumn: '1 / -1' // Span both columns
            }}
          >
            Chat
          </Button>
          
          {/* View button */}
          <Button
            size="small"
            variant="outlined"
              onClick={() => navigateWithIntent(navigate, buildResourceUrl('agent', row.slug || row.id, slug, { useSlug: !!row.slug }))}
            sx={{ minWidth: 'auto', px: 1 }}
          >
            View
          </Button>
          
          {/* Toggle button */}
          <Button
            size="small"
            variant="outlined"
            onClick={() => toggleM.mutate(row.id)}
            disabled={((row as any).lifecycle_status || 'active') === 'archived'}
            sx={{ minWidth: 'auto', px: 1 }}
          >
            {row.enabled ? 'Disable' : 'Enable'}
          </Button>

          {/* Lifecycle actions */}
          {((row as any).lifecycle_status || 'active') === 'active' && (
            <Button
              size="small"
              variant="outlined"
              color="warning"
              onClick={() => {
                const v = prompt('Days until expiration (archiving mode):', '7')
                const days = Number(v)
                if (!Number.isFinite(days) || days <= 0) return
                flagArchivingM.mutate({ agentId: row.id, days })
              }}
              sx={{ minWidth: 'auto', px: 1 }}
            >
              Flag
            </Button>
          )}
          {((row as any).lifecycle_status || 'active') === 'archiving' && (
            <Button
              size="small"
              variant="outlined"
              onClick={() => {
                const v = prompt('Extend by days:', '7')
                const days = Number(v)
                if (!Number.isFinite(days) || days <= 0) return
                extendLifespanM.mutate({ agentId: row.id, days })
              }}
              sx={{ minWidth: 'auto', px: 1 }}
            >
              Extend
            </Button>
          )}
          {((row as any).lifecycle_status || 'active') === 'archiving' && (
            <Button
              size="small"
              variant="outlined"
              onClick={() => cancelArchivingM.mutate(row.id)}
              sx={{ minWidth: 'auto', px: 1 }}
            >
              Cancel
            </Button>
          )}
          {((row as any).lifecycle_status || 'active') !== 'archived' && (
            <Button
              size="small"
              variant="outlined"
              color="warning"
              onClick={() => {
                if (confirm('Archive this agent now?')) archiveNowM.mutate(row.id)
              }}
              sx={{ minWidth: 'auto', px: 1 }}
            >
              Archive
            </Button>
          )}
          {((row as any).lifecycle_status || 'active') === 'archived' && (
            <Button
              size="small"
              variant="outlined"
              onClick={() => forkAgentM.mutate({ agentId: row.id, name: `${row.name} (Successor)` })}
              sx={{ minWidth: 'auto', px: 1, gridColumn: '1 / -1' }}
            >
              Fork successor
            </Button>
          )}
          
          {/* Edit button - for non-system agents or superusers editing system agents */}
          {(!row.is_platform_agent || user?.is_superuser) && (
            <Button
              size="small"
              variant="outlined"
              onClick={() => navigateWithIntent(navigate, buildResourceUrl('agent', row.slug || row.id, slug, { useSlug: !!row.slug }) + '/edit')}
              sx={{ minWidth: 'auto', px: 1 }}
            >
              Edit
            </Button>
          )}
          
          {/* Delete button - for non-system agents or superusers deleting system agents */}
          {(!row.is_platform_agent || user?.is_superuser) && (
            <Button
              size="small"
              variant="outlined"
              color="error"
              onClick={() => {
                const message = row.is_platform_agent 
                  ? 'Delete this system agent? This action cannot be undone.'
                  : 'Delete this agent?'
                if (
                  // eslint-disable-next-line no-restricted-globals
                  confirm(message)
                ) {
                  deleteM.mutate(row.id)
                }
              }}
              sx={{ minWidth: 'auto', px: 1 }}
            >
              Delete
            </Button>
          )}
        </Box>
      ),
    },
  ]

  return (
    <Box
      sx={{
        p: 3,
        bgcolor: 'background.default',
        color: 'text.primary',
      }}
      data-game-component="agents-page"
      data-agent-section="agents"
    >
      <GameDiscoverHeader
        title="Agents"
        subtitle="Create, organize, and operate AI agents"
        icon={<AgentIcon />}
        tabs={AGENT_TABS}
        activeTab={activeTab}
        onTabChange={handleTabChange}
        actions={
          <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
            <GameChip
              label={`${filteredAndSortedAgents.length} of ${agents.length}`}
              size="small"
              sx={{
                fontSize: '0.75rem',
                fontFamily: 'var(--game-font-display)',
                bgcolor: 'var(--game-primary)',
                color: 'var(--game-surface-dark)',
                fontWeight: 700,
              }}
            />
            {/* Surfacing the visiting-agent count as an inline clickable pill.
                Before this, when "Show visiting" was off the user saw e.g.
                "2 of 18" with no obvious way to find the other 16 — the
                toggle that revealed them lived in the filter panel below
                and read as a small switch with no count. The audit
                (FRONTEND_AUDIT_2026_06_04.md finding #15) flagged this as
                the page reading like a broken filter on first visit. The
                clickable pill closes the loop: one tap reveals visiting
                agents and the pill disappears once they're shown. */}
            {!showVisitingAgents && hiddenVisitingCount > 0 && (
              <GameChip
                label={`+${hiddenVisitingCount} visiting`}
                size="small"
                clickable
                onClick={() => setShowVisitingAgents(true)}
                sx={{
                  fontSize: '0.75rem',
                  fontFamily: 'var(--game-font-display)',
                  bgcolor: 'color-mix(in srgb, var(--game-warning) 16%, transparent)',
                  color: 'var(--game-warning)',
                  border: '1px solid color-mix(in srgb, var(--game-warning) 32%, transparent)',
                  fontWeight: 700,
                }}
                data-agent-id="show-visiting-pill"
                data-agent-action="show-visiting-agents"
              />
            )}
            <ViewModeToggle
              value={viewMode}
              onChange={(mode) => setViewMode(mode === 'list' ? 'list' : 'grid')}
              modes={['grid', 'list']}
              showLabels
            />
          </Box>
        }
        agentId="agents"
      />

      {(is_active === false || ecosystemChatBlocked) && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          {is_active === false
            ? 'This ecosystem is inactive. Chat actions are disabled.'
            : (ecosystemChatBlockedReason || 'Chat is paused by system or ecosystem policy.')}
        </Alert>
      )}

      <GameSearchFilterPanel
        searchPlaceholder="Search agents..."
        searchValue={nameFilter}
        onSearchChange={(value) => setNameFilter(value)}
        searchAriaLabel="Search agents"
        filters={[
          {
            key: 'consent',
            label: 'Consent',
            value: consentFilter,
            options: [
              { value: 'all', label: 'All Consent' },
              { value: 'consented', label: 'Consented' },
              { value: 'pending', label: 'Pending Onboarding' },
              { value: 'deferred', label: 'Deferred' },
              { value: 'declined', label: 'Declined' },
              { value: 'attention', label: 'Needs Attention' },
            ],
            onChange: (value) => setConsentFilter(value as any),
            width: { xs: 12, sm: 6, md: 4 },
          },
        ]}
        toggles={[
          {
            key: 'visiting',
            label: 'Show visiting',
            description: 'Include agents owned by other ecosystems that are injected here.',
            active: showVisitingAgents,
            onToggle: () => setShowVisitingAgents((prev) => !prev),
            activeColor: 'var(--game-warning)',
          },
        ]}
        sx={{ mb: 3 }}
      />

      {/* Action buttons */}
      <Box sx={{ display: 'flex', gap: 2, mb: 3 }}>
        <GameButton
          variant="primary"
          size="md"
          startIcon={<AddIcon />}
          onClick={() => navigate(buildResourceUrl('ecosystem', slug, slug) + '/agents/new')}
          agentId="new-agent-btn"
          agentAction="create-agent"
        >
          New Agent
        </GameButton>
        <GameButton
          variant="secondary"
          size="md"
          startIcon={<DownloadIcon />}
          onClick={async () => {
            try {
              await downloadAgentTemplate()
              setSnackbar({
                open: true,
                message: 'Agent template downloaded successfully',
                severity: 'success'
              })
            } catch (error) {
              setSnackbar({
                open: true,
                message: 'Failed to download template',
                severity: 'error'
              })
            }
          }}
          agentId="download-template-btn"
          agentAction="download-template"
        >
          Download Template
        </GameButton>
        <GameButton
          variant="ghost"
          size="md"
          startIcon={<UploadIcon />}
          onClick={() => {
            // Navigate to ecosystem import page
            window.location.href = `/ecosystem/${window.location.pathname.split('/')[2]}/ecosystem/${window.location.pathname.split('/')[2]}`;
          }}
          agentId="import-agents-btn"
          agentAction="import-agents"
        >
          Import Agents
        </GameButton>
      </Box>

      {/* Content - Grid or List View */}
      {viewMode === 'grid' ? (
        <Grid
          container
          spacing={3}
          component={motion.div}
          variants={staggerContainerVariants}
          initial="hidden"
          animate="visible"
          data-agent-section="agents-grid"
        >
          {filteredAndSortedAgents.map((agent) => (
            <Grid
              item
              xs={12}
              sm={6}
              md={6}
              lg={4}
              xl={3}
              key={agent.id}
              component={motion.div}
              variants={staggerItemVariants}
              data-agent-id={`agent-card-${agent.id}`}
            >
              <AgentCard
                agent={agent}
                isPrimary={agent.id === primary_agent_id}
                memoryCount={memoryCounts[agent.id]}
                onChat={() => navigateWithIntent(navigate, buildResourceUrl('ecosystem', slug, slug) + `/chat?agent=${agent.id}`)}
                chatDisabled={ecosystemChatBlocked || is_active === false}
                chatDisabledReason={ecosystemChatBlockedReason || undefined}
                onView={() => navigateWithIntent(navigate, buildResourceUrl('agent', agent.slug || agent.id, slug, { useSlug: !!agent.slug }))}
                onPublicView={
                  (Boolean(agent.listed) || (String(agent.access_level || '').trim() === 'public'))
                    ? () => navigateWithIntent(navigate, `/discover/agent/${agent.slug || agent.id}`)
                    : undefined
                }
                onEdit={() => navigateWithIntent(navigate, buildResourceUrl('agent', agent.slug || agent.id, slug, { useSlug: !!agent.slug }) + '/edit')}
                onDelete={() => {
                  const message = agent.is_platform_agent 
                    ? 'Delete this system agent? This action cannot be undone.'
                    : 'Delete this agent?'
                  if (confirm(message)) {
                    deleteM.mutate(agent.id)
                  }
                }}
                onToggle={() => toggleM.mutate(agent.id)}
                onArchiveNow={() => {
                  if (confirm('Archive this agent now?')) archiveNowM.mutate(agent.id)
                }}
                onFork={() => forkAgentM.mutate({ agentId: agent.id, name: `${agent.name} (Successor)` })}
                canEdit={!agent.is_platform_agent || user?.is_superuser}
                canDelete={!agent.is_platform_agent || user?.is_superuser}
              />
            </Grid>
          ))}
        </Grid>
      ) : (
        <Box sx={{ width: '100%', overflowX: 'auto', overflowY: 'auto' }}>
          <DataTable 
            columns={columns} 
            rows={filteredAndSortedAgents} 
            autoHeight={false}
            maxHeight="calc(100vh - 400px)"
            sortField={sortField}
            sortDirection={sortDirection}
            onSort={handleSort}
          />
        </Box>
      )}

      {/* Empty State */}
      {filteredAndSortedAgents.length === 0 && (
        <GameCard
          variant="outlined"
          size="lg"
          glowIntensity="subtle"
          sx={{ textAlign: 'center', py: 6 }}
          agentId="agents-empty-state"
        >
          <Typography
            variant="h6"
            sx={{
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-primary)',
              mb: 1,
            }}
          >
            No agents found
          </Typography>
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
            {nameFilter || typeFilter !== 'all' || statusFilter !== 'all' || consentFilter !== 'all'
              ? 'Try adjusting your filters to see more agents'
              : 'Create your first agent to get started'
            }
          </Typography>
        </GameCard>
      )}

      {/* Success/Error Snackbar */}
      <Snackbar
        open={snackbar.open}
        autoHideDuration={6000}
        onClose={() => setSnackbar(prev => ({ ...prev, open: false }))}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
      >
        <Alert
          onClose={() => setSnackbar(prev => ({ ...prev, open: false }))}
          severity={snackbar.severity}
          sx={{ width: '100%' }}
        >
          {snackbar.message}
        </Alert>
      </Snackbar>
    </Box>
  )
}
