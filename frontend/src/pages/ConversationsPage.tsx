import React, { useCallback, useEffect, useState } from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import DownloadIcon from '@mui/icons-material/Download'
import EditIcon from '@mui/icons-material/Edit'
import GroupIcon from '@mui/icons-material/Group'
import MessageIcon from '@mui/icons-material/Message'
import PersonIcon from '@mui/icons-material/Person'
import RefreshIcon from '@mui/icons-material/Refresh'
import ScheduleIcon from '@mui/icons-material/Schedule'
import SmsIcon from '@mui/icons-material/Sms'
import ViewIcon from '@mui/icons-material/Visibility'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  Grid,
  IconButton,
  InputLabel,
  List,
  ListItem,
  ListItemText,
  MenuItem,
  Select,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography
} from '@mui/material'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Conversation, PaginationMeta, api, getConversationsListPaginated, renameConversation } from '../api'
import { ArtifactRenderer } from '../components/artifacts/ArtifactRenderer'
import { AuthenticatedSectionCard } from '../components/authenticated'
import { DiscoveryPageHeader } from '../components/common'
import { PaginationControls } from '../components/common/PaginationControls'
import { CreateMultiAgentConversationModal } from '../components/conversations/CreateMultiAgentConversationModal'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameButton, GameChip, GameDataTable, GameDialog, GameSearchFilterPanel } from '../components/game'
import type { GameTableColumn } from '../components/game'
import POSDropdown from '../components/POSDropdown'
import SummaryCard from '../components/summaries/SummaryCard'
import { usePagination } from '../hooks/usePagination'
import { formatRelativeTime } from '../utils/dateUtils'
import { getStatusColor } from '../utils/fileUtils'
import { buildResourceUrl } from '../utils/resourceUrls'
import { truncateText } from '../utils/textUtils'

export default function ConversationsPage() {
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [paginationMeta, setPaginationMeta] = useState<PaginationMeta | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selectedConversation, setSelectedConversation] = useState<Conversation | null>(null)
  const [detailModalOpen, setDetailModalOpen] = useState(false)
  const [summaries, setSummaries] = useState<Record<number, any>>({})
  const [selectedSummary, setSelectedSummary] = useState<any>(null)
  const [summaryModalOpen, setSummaryModalOpen] = useState(false)
  const [filterAgent, setFilterAgent] = useState<string>('all')
  const [filterType, setFilterType] = useState<string>('all')
  const [filterStatus, setFilterStatus] = useState<string>('active')
  const [filterSource, setFilterSource] = useState<string>('all')
  const [searchTerm, setSearchTerm] = useState('')
  const [sortField, setSortField] = useState<'last_activity_at' | 'created_at' | 'updated_at' | 'agent_name' | 'message_count'>('last_activity_at')
  const [sortDirection, setSortDirection] = useState<'asc' | 'desc'>('desc')
  const [downloadFormat, setDownloadFormat] = useState<'markdown' | 'json'>('markdown')
  const [exportMode, setExportMode] = useState<'simple' | 'detailed'>('simple')
  const [exportLimit, setExportLimit] = useState<number>(25)
  const [downloading, setDownloading] = useState(false)
  const [renameTarget, setRenameTarget] = useState<Conversation | null>(null)
  const [renameValue, setRenameValue] = useState('')
  const [renameSaving, setRenameSaving] = useState(false)
  const navigate = useNavigate()
  const { id: ecosystemId, slug } = useEcosystem()
  const [createMultiAgentOpen, setCreateMultiAgentOpen] = useState(false)

  // Pagination hook
  const { page, pageSize, setPage, setPageSize, pageSizeOptions, resetPagination } = usePagination({
    initialPage: 1,
    initialPageSize: 50,
    pageSizeOptions: [10, 25, 50, 100],
  })

  // Filter change handlers that reset to page 1
  const handleFilterAgentChange = useCallback((value: string) => {
    setFilterAgent(value)
    setPage(1)
  }, [setPage])

  const handleFilterStatusChange = useCallback((value: string) => {
    setFilterStatus(value)
    setPage(1)
  }, [setPage])

  const handleFilterTypeChange = useCallback((value: string) => {
    setFilterType(value)
    setPage(1)
  }, [setPage])

  const handleFilterSourceChange = useCallback((value: string) => {
    setFilterSource(value)
    setPage(1)
  }, [setPage])

  const handleSearchChange = useCallback((value: string) => {
    setSearchTerm(value)
    setPage(1)
  }, [setPage])

  const loadConversations = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)

      // Build params for server-side filtering
      const params: Record<string, any> = {
        page,
        page_size: pageSize,
      }

      // Apply server-side filters
      if (filterStatus !== 'all') {
        params.status = filterStatus
      }
      if (filterAgent !== 'all') {
        params.agent_id = parseInt(filterAgent, 10)
      }
      if (filterType !== 'all') {
        params.conversation_type = filterType
      }
      if (searchTerm) {
        params.search = searchTerm
      }

      const response = await getConversationsListPaginated(params)
      const conversationList = response.items || []
      setConversations(conversationList)
      setPaginationMeta(response.meta)

      // Fetch summaries for all conversations
      loadSummaries(conversationList)
    } catch (err: any) {
      setError(err.message || 'Failed to load conversations')
      setConversations([])
      setPaginationMeta(null)
    } finally {
      setLoading(false)
    }
  }, [page, pageSize, filterStatus, filterAgent, filterType, searchTerm])

  const getSummarizationChip = (conv: Conversation) => {
    const s = conv?.conversation_metadata?.summarization || {}
    const status = String(s?.status || '').trim()
    if (!status) return null

    const label =
      status === 'up_to_date'
        ? 'Summarized'
        : status === 'queued'
        ? 'Summarization queued'
        : status === 'running'
        ? 'Summarizing'
        : status === 'stale'
        ? 'Summary stale'
        : status === 'failed'
        ? 'Summarization failed'
        : status === 'missing'
        ? 'No summary'
        : `Summarization: ${status}`

    const color =
      status === 'up_to_date'
        ? 'success'
        : status === 'queued' || status === 'running'
        ? 'info'
        : status === 'stale'
        ? 'warning'
        : status === 'failed'
        ? 'error'
        : 'default'

    return <GameChip size="small" label={label} color={color as any} variant="outlined" />
  }

  const getAuditChip = (conv: Conversation) => {
    const audit = (conv as any)?.conversation_metadata?.audit || {}
    if (!audit?.enabled) return null

    const status = String(audit?.status || 'active').trim()
    const label =
      status === 'restricted'
        ? 'Audit restricted'
        : status === 'monitoring'
          ? 'Audit monitoring'
          : 'Audit active'
    const color = status === 'restricted' ? 'warning' : status === 'monitoring' ? 'info' : 'default'
    return <GameChip size="small" label={label} color={color as any} variant="outlined" />
  }

  const loadSummaries = async (conversationList: Conversation[]) => {
    // Fetch summaries for each conversation
    const summaryPromises = conversationList.map(async (conv) => {
      try {
        const response = await api.get(
          `/api/summaries/by-subject/conversation/${conv.id}`,
          {
            params: { ecosystem_id: conv.ecosystem_id },
            headers: {
              'X-Ecosystem-ID': conv.ecosystem_id.toString()
            }
          }
        )
        if (response.data.found) {
          return { id: conv.id, summary: response.data }
        }
        return null
      } catch (err) {
        console.error(`Failed to fetch summary for conversation ${conv.id}:`, err)
        return null
      }
    })

    const results = await Promise.all(summaryPromises)
    const summaryMap: Record<number, any> = {}
    results.forEach(result => {
      if (result) {
        summaryMap[result.id] = result.summary
      }
    })
    setSummaries(summaryMap)
  }

  const getEnrichedSnippet = (summary: any): string => {
    const oneLiner = String(summary?.one_liner || summary?.oneLiner || '').trim()
    if (oneLiner) return oneLiner

    const body = String(summary?.summary || '').trim()
    if (!body) return ''

    // Prefer the first sentence if it’s not too short/long, otherwise fall back to a clamp.
    const sentence = body.split(/\.\s+/)[0]?.trim() || ''
    const candidate = sentence && sentence.length >= 40 && sentence.length <= 220 ? sentence : body
    return truncateText(candidate.replace(/\s+/g, ' '), 220)
  }

  const handleViewSummary = (conversationId: number) => {
    const summary = summaries[conversationId]
    if (summary) {
      setSelectedSummary(summary)
      setSummaryModalOpen(true)
    }
  }

  const handleSummaryFeedback = async (summaryId: number, feedback: 'helpful' | 'unhelpful') => {
    try {
      await api.post(`/api/summaries/${summaryId}/feedback`, null, {
        params: { feedback }
      })
      // Optionally show success message or update local state
      console.log(`Feedback recorded: ${feedback}`)
    } catch (err) {
      console.error('Failed to record feedback:', err)
    }
  }

  const handleRefreshSummary = async (summaryId: number) => {
    // This would trigger a re-summarization (future feature)
    console.log(`Refresh summary ${summaryId}`)
  }

  const handleDownloadConversations = async () => {
    try {
      setDownloading(true)

      // Calculate effective export limit using server-side total when available
      const totalAvailable = paginationMeta?.total_items ?? sortedConversations.length
      const effectiveLimit = Math.min(totalAvailable, exportLimit)

      // Build query params based on current filters
      const params = new URLSearchParams()
      params.append('limit', effectiveLimit.toString())
      params.append('format', downloadFormat)

      // Export shaping: simple vs detailed
      if (exportMode === 'detailed') {
        // Advanced export: full transcript + diagnostics (matches prior behavior)
        params.append('include_messages', 'true')
        params.append('include_mcp_tool_call_logs', 'true')
        params.append('include_message_debug_fields', 'true')
        params.append('include_diagnostic_logs', 'true')
        params.append('diagnostic_log_limit', '200')
      } else {
        // Simple export: messages + metadata without advanced diagnostics (MCP logs, debug fields)
        params.append('include_messages', 'true')
        params.append('include_mcp_tool_call_logs', 'false')
        params.append('include_message_debug_fields', 'false')
        params.append('include_diagnostic_logs', 'false')
        params.append('diagnostic_log_limit', '0')
      }
      
      if (filterAgent !== 'all') {
        params.append('agent_id', filterAgent)
      }
      
      if (filterType !== 'all') {
        params.append('conversation_type', filterType)
      }
      
      if (searchTerm) {
        params.append('search', searchTerm)
      }
      
      // Make request
      const response = await api.get(`/api/conversations/export?${params.toString()}`, {
        responseType: 'blob'
      })
      
      // Determine filename based on format
      const extension = downloadFormat === 'json' ? 'json' : 'md'
      const filename = `conversations_export_${new Date().toISOString().slice(0, 10)}.${extension}`
      
      // Create download link
      const blob = new Blob([response.data], { 
        type: downloadFormat === 'json' ? 'application/json' : 'text/markdown' 
      })
      const url = window.URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      window.URL.revokeObjectURL(url)
      
    } catch (err: any) {
      console.error('Download failed:', err)
      setError(err.message || 'Failed to download conversations')
    } finally {
      setDownloading(false)
    }
  }

  const handleDownloadConversation = async (conversationId: number) => {
    try {
      setDownloading(true)
      const params = new URLSearchParams()
      params.append('format', downloadFormat)
      params.append('include_messages', 'true')
      // Per-conversation export defaults to full diagnostics for admin debugging
      params.append('include_mcp_tool_call_logs', 'true')
      params.append('include_message_debug_fields', 'true')
      params.append('include_diagnostic_logs', 'true')
      params.append('diagnostic_log_limit', '500')

      const response = await api.get(`/api/conversations/${conversationId}/export?${params.toString()}`, {
        responseType: 'blob'
      })

      const extension = downloadFormat === 'json' ? 'json' : 'md'
      const filename = `conversation_${conversationId}_export_${new Date().toISOString().slice(0, 10)}.${extension}`

      const blob = new Blob([response.data], {
        type: downloadFormat === 'json' ? 'application/json' : 'text/markdown'
      })
      const url = window.URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      window.URL.revokeObjectURL(url)
    } catch (err: any) {
      console.error('Conversation export failed:', err)
      setError(err.message || 'Failed to export conversation')
    } finally {
      setDownloading(false)
    }
  }

  useEffect(() => {
    loadConversations()
  }, [loadConversations])

  const handleViewConversation = (conversation: Conversation) => {
    // Older list payloads may lack slug; the conversation routes accept a
    // numeric id as fallback (see _get_conversation_by_slug).
    navigate(buildResourceUrl('conversation', conversation.slug || conversation.id, slug))
  }

  const handleViewDetails = (conversation: Conversation) => {
    setSelectedConversation(conversation)
    setDetailModalOpen(true)
  }

  const handleCloseModal = () => {
    setDetailModalOpen(false)
    setSelectedConversation(null)
  }

  const handleOpenRename = (conversation: Conversation) => {
    setRenameTarget(conversation)
    setRenameValue(conversation.title || '')
  }

  const handleCloseRename = () => {
    setRenameTarget(null)
    setRenameValue('')
  }

  const handleSaveRename = async () => {
    if (!renameTarget) return
    const trimmed = renameValue.trim()
    if (!trimmed) return
    try {
      setRenameSaving(true)
      await renameConversation(String(renameTarget.slug || renameTarget.id), trimmed)
      handleCloseRename()
      loadConversations()
    } catch (err: any) {
      setError(err.message || 'Failed to rename conversation')
    } finally {
      setRenameSaving(false)
    }
  }

  const getConversationContext = (conversation: Conversation) => {
    const meta = (conversation as { conversation_metadata?: { conversation_context?: Record<string, unknown> } })
      ?.conversation_metadata
    const ctx = meta?.conversation_context
    return ctx && typeof ctx === 'object' ? ctx : null
  }

  const formatContextLabel = (value: unknown): string => {
    if (!value || typeof value !== 'string') return '—'
    return value.replace(/_/g, ' ')
  }

  const handleSort = (field: 'last_activity_at' | 'created_at' | 'updated_at' | 'agent_name' | 'message_count') => {
    if (sortField === field) {
      setSortDirection(sortDirection === 'asc' ? 'desc' : 'asc')
    } else {
      setSortField(field)
      setSortDirection('desc')
    }
  }

  const sortConversations = (conversations: Conversation[]) => {
    return [...conversations].sort((a, b) => {
      let aValue: any
      let bValue: any

      switch (sortField) {
        case 'last_activity_at':
          aValue = new Date((a.last_activity_at || a.last_message_at || a.updated_at) as any).getTime()
          bValue = new Date((b.last_activity_at || b.last_message_at || b.updated_at) as any).getTime()
          break
        case 'created_at':
          aValue = new Date(a.created_at).getTime()
          bValue = new Date(b.created_at).getTime()
          break
        case 'updated_at':
          aValue = new Date(a.updated_at).getTime()
          bValue = new Date(b.updated_at).getTime()
          break
        case 'agent_name':
          aValue = a.agent_name || ''
          bValue = b.agent_name || ''
          break
        case 'message_count':
          aValue = a.message_count
          bValue = b.message_count
          break
        default:
          return 0
      }

      if (sortDirection === 'asc') {
        return aValue > bValue ? 1 : -1
      } else {
        return aValue < bValue ? 1 : -1
      }
    })
  }

  // Client-side filtering for conversation type only (server handles status, agent, search)
  // Type mapping is complex due to legacy naming conventions
  const filteredConversations = conversations.filter(conv => {
    // Filter by conversation type (handle both hyphenated and underscore versions)
    const isGroupChat = ['supervised_group', 'supervised-group', 'network_group', 'network-group', 'mixed_group', 'mixed-group'].includes(conv.conversation_type || '')
    const isAgentAgent = conv.conversation_type === 'agent-agent' || conv.conversation_type === 'agent_agent'
    const isUserAgent = conv.conversation_type === 'user-agent' || conv.conversation_type === 'user_agent' || (!isGroupChat && !isAgentAgent)

    const matchesType = filterType === 'all' ||
      (filterType === 'one_on_one' && isUserAgent) ||
      (filterType === 'agent_agent' && isAgentAgent) ||
      (filterType === 'group' && isGroupChat) ||
      // Handle direct type matches for specific filter values
      conv.conversation_type === filterType ||
      conv.conversation_type === filterType.replace('-', '_')

    const ctx = (conv as { conversation_metadata?: { conversation_context?: { source?: string } } })
      ?.conversation_metadata?.conversation_context
    const source = ctx?.source
    const matchesSource = filterSource === 'all' || source === filterSource

    return matchesType && matchesSource
  })

  const sortedConversations = sortConversations(filteredConversations)

  const uniqueAgents = Array.from(new Set(conversations.map(c => c.agent_id)))
    .map(id => conversations.find(c => c.agent_id === id))
    .filter(Boolean)

  const uniqueSources = Array.from(
    new Set(
      conversations
        .map((c) => getConversationContext(c)?.source)
        .filter((s): s is string => typeof s === 'string' && s.length > 0)
    )
  ).sort()

  const getConversationTypeLabel = (conversation: Conversation) => {
    const type = conversation.conversation_type
    if (!type || type === 'user-agent' || type === 'one_on_one') return '1-on-1'
    if (type === 'sms') return 'SMS'
    if (type === 'supervised-group' || type === 'supervised_group') return 'Supervised Group'
    if (type === 'network-group' || type === 'network_group') return 'Network Group'
    if (type === 'mixed-group' || type === 'mixed_group') return 'Mixed Group'
    if (type === 'agent-agent' || type === 'agent_agent') return 'Agent-to-Agent'
    return type
  }

  const getInteractionLabel = (conversation: Conversation): string | null => {
    const meta = (conversation as any)?.conversation_metadata
    if (!meta || typeof meta !== 'object') return null

    // Only show this label when we have explicit initiation context (tasks/system runs, etc.)
    const isTaskRun = Boolean(meta?.scheduled_run) || meta?.source === 'agent_task_executor'
    const initiator = meta?.initiator
    if (!isTaskRun && !initiator) return null

    const initiatorType = initiator?.type
    if (initiatorType === 'agent') {
      // Scheduled/system-triggered agent work (system is represented by a system agent)
      if (isTaskRun) return 'Platform Agent → Agent'
      return 'Agent → Agent'
    }
    if (initiatorType === 'user') return 'User → Agent'
    return 'System → Agent'
  }

  const getConversationTypeColor = (conversation: Conversation): 'default' | 'primary' | 'secondary' | 'info' | 'success' => {
    const type = conversation.conversation_type
    if (!type || type === 'user-agent' || type === 'one_on_one') return 'default'
    if (type === 'sms') return 'success'
    if (type === 'supervised-group' || type === 'supervised_group') return 'primary'
    if (type === 'network-group' || type === 'network_group') return 'secondary'
    if (type === 'mixed-group' || type === 'mixed_group') return 'info'
    if (type === 'agent-agent' || type === 'agent_agent') return 'secondary'
    return 'default'
  }

  // Using imported getStatusColor utility

  // Using imported utilities instead of local functions

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', p: 3 }}>
        <CircularProgress />
      </Box>
    )
  }

  return (
    <Box sx={{ p: 3 }}>
      <DiscoveryPageHeader
        title="Conversation History"
        description="Review conversation activity, inspect summaries, and export transcripts with diagnostic context."
        actions={
          <GameButton
            variant="primary"
            onClick={() => setCreateMultiAgentOpen(true)}
            startIcon={<GroupIcon />}
            disabled={!ecosystemId}
          >
            New multi-agent conversation
          </GameButton>
        }
      />

      <CreateMultiAgentConversationModal
        open={createMultiAgentOpen}
        onClose={() => setCreateMultiAgentOpen(false)}
        ecosystemId={ecosystemId}
        ecosystemSlug={slug}
        onCreated={() => {
          // Refresh the list so the new conversation shows up next time the
          // user comes back from the viewer.
          loadConversations()
        }}
      />

      {error && (
        <Alert severity="error" sx={{ mb: 2 }}>
          {error}
        </Alert>
      )}

      {/* Filters + Export (separated to avoid overlap) */}
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: '1fr', lg: 'minmax(0, 1fr) 420px' },
          gap: 2,
          mb: 2,
          alignItems: 'start',
        }}
      >
        {/* Filters */}
        <AuthenticatedSectionCard
          title="Filters"
          description="Search by message, title, agent, status, and conversation type."
          actions={
            <Button
              variant="outlined"
              startIcon={<RefreshIcon />}
              onClick={loadConversations}
              size="small"
              sx={{ whiteSpace: 'nowrap' }}
            >
              Refresh
            </Button>
          }
        >
          <GameSearchFilterPanel
            searchPlaceholder="Search conversations..."
            searchValue={searchTerm}
            onSearchChange={handleSearchChange}
            searchAriaLabel="Search conversations"
            filters={[
              {
                key: 'agent',
                label: 'Agent',
                value: filterAgent,
                onChange: handleFilterAgentChange,
                options: [
                  { value: 'all', label: 'All Agents' },
                  ...uniqueAgents.map((conv) => ({
                    value: conv!.agent_id.toString(),
                    label: conv!.agent_name || `Agent ${conv!.agent_id}`,
                  })),
                ],
                width: { xs: 12, sm: 6, md: 4 },
              },
              {
                key: 'status',
                label: 'Status',
                value: filterStatus,
                onChange: handleFilterStatusChange,
                options: [
                  { value: 'active', label: 'Active' },
                  { value: 'completed', label: 'Completed' },
                  { value: 'archived', label: 'Archived' },
                  { value: 'deleted', label: 'Deleted' },
                  { value: 'all', label: 'All Statuses' },
                ],
                width: { xs: 12, sm: 6, md: 4 },
              },
              {
                key: 'type',
                label: 'Type',
                value: filterType,
                onChange: handleFilterTypeChange,
                options: [
                  { value: 'all', label: 'All Types' },
                  { value: 'one_on_one', label: 'User-Agent' },
                  { value: 'agent_agent', label: 'Agent-Agent' },
                  { value: 'supervised-group', label: 'Supervised Group' },
                  { value: 'network-group', label: 'Network Group' },
                  { value: 'mixed-group', label: 'Mixed Group' },
                  { value: 'group', label: 'Group Chats (Legacy)' },
                ],
                width: { xs: 12, sm: 6, md: 4 },
              },
              {
                key: 'source',
                label: 'Source',
                value: filterSource,
                onChange: handleFilterSourceChange,
                options: [
                  { value: 'all', label: 'All Sources' },
                  ...uniqueSources.map((source) => ({
                    value: source,
                    label: formatContextLabel(source),
                  })),
                ],
                width: { xs: 12, sm: 6, md: 4 },
              },
            ]}
            sx={{ mb: 2 }}
          />

          <Typography variant="body2" color="text.secondary">
            Showing <b>{sortedConversations.length}</b> of <b>{paginationMeta?.total_items ?? conversations.length}</b> conversations
            {paginationMeta && paginationMeta.total_pages > 1 && (
              <> (page {paginationMeta.page} of {paginationMeta.total_pages})</>
            )}
          </Typography>
        </AuthenticatedSectionCard>

        {/* Export */}
        <AuthenticatedSectionCard
          title="Export"
          description="Download matching conversations as markdown or JSON with simple or advanced diagnostics."
        >
          {/* Top row: 3 controls (Simple/Advanced toggle, Format, Count). Button stays the same below. */}
          <Grid container spacing={1.5} alignItems="center" sx={{ mt: 1 }}>
            <Grid item xs={12}>
              <ToggleButtonGroup
                value={exportMode}
                exclusive
                onChange={(_, v) => {
                  if (!v) return
                  setExportMode(v)
                }}
                size="small"
                fullWidth
                sx={{
                  bgcolor: 'background.paper',
                  '& .MuiToggleButton-root': {
                    flex: 1,
                    textTransform: 'none',
                    fontWeight: 600,
                    py: 1,
                  },
                }}
              >
                <ToggleButton value="simple" title="Messages only (no tool logs or debug data)">Simple</ToggleButton>
                <ToggleButton value="detailed" title="Full transcript with MCP logs and debug context">Advanced</ToggleButton>
              </ToggleButtonGroup>
            </Grid>

            <Grid item xs={12} sm={6}>
              <POSDropdown
                label="Format"
                value={downloadFormat}
                onChange={(val) => setDownloadFormat(val as 'markdown' | 'json')}
                options={[
                  { value: 'markdown', label: 'Markdown' },
                  { value: 'json', label: 'JSON' },
                ]}
                fullWidth
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <POSDropdown
                label="Export Count"
                value={String(exportLimit)}
                onChange={(val) => setExportLimit(Number(val))}
                options={[
                  { value: '10', label: '10' },
                  { value: '25', label: '25' },
                  { value: '50', label: '50' },
                  { value: '100', label: '100' },
                ]}
                fullWidth
              />
            </Grid>

            <Grid item xs={12}>
              {(() => {
                const totalAvailable = paginationMeta?.total_items ?? sortedConversations.length
                const effectiveExportCount = Math.min(totalAvailable, exportLimit)
                return (
                  <Button
                    variant="contained"
                    color="primary"
                    startIcon={downloading ? <CircularProgress size={16} color="inherit" /> : <DownloadIcon />}
                    onClick={handleDownloadConversations}
                    disabled={downloading || totalAvailable === 0}
                    fullWidth
                    size="small"
                    sx={{ minHeight: 40 }}
                    title={`Download up to ${effectiveExportCount} of ${totalAvailable} matching conversations (${exportMode === 'detailed' ? 'advanced' : 'simple'})`}
                  >
                    {downloading ? 'Exporting...' : `Export (${effectiveExportCount})`}
                  </Button>
                )
              })()}
            </Grid>
          </Grid>
        </AuthenticatedSectionCard>
      </Box>

      {/* Conversations Table */}
      <AuthenticatedSectionCard
        title="Results"
        description="Detailed transcript history with summary shortcuts and per-conversation export actions."
      >
        <GameDataTable<Conversation>
          data={sortedConversations}
          getRowKey={(c) => c.id}
          sortColumn={sortField}
          sortDirection={sortDirection}
          onSortChange={(column, direction) => {
            // GameDataTable cycles asc → desc → null. ConversationsPage's
            // handleSort is two-state (asc ↔ desc); coerce a `null` direction
            // back through it so we land on the same toggle the old
            // SortableHeader produced.
            handleSort(column as typeof sortField)
            if (direction === null) {
              // No-op: handleSort already toggled. Avoid setting null state.
            }
          }}
          // Expansion is used here purely to render the first-message
          // preview as a full-width detail panel beneath each row.
          // Always expanded (no toggle in the original UI either).
          isRowExpandable={(c) => !!c.first_message}
          expandedKeys={sortedConversations
            .filter((c) => !!c.first_message)
            .map((c) => c.id)}
          renderExpandedRow={(c) => (
            <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1, px: 4, py: 1 }}>
              <MessageIcon
                fontSize="small"
                sx={{ mt: 0.2, flexShrink: 0, color: 'var(--game-text-muted)' }}
              />
              <Typography
                variant="body2"
                sx={{
                  color: 'var(--game-text-secondary)',
                  fontWeight: 400,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  width: '100%',
                }}
              >
                {truncateText(c.first_message ?? '', 150)}
              </Typography>
            </Box>
          )}
          columns={[
            {
              key: 'conversation',
              label: 'Conversation',
              width: 300,
              render: (_v, conversation) => (
                <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.5, maxWidth: 450 }}>
                  {/* Title - use summary, meaningful title, or first message */}
                  <Typography
                    variant="body2"
                    sx={{
                      fontWeight: summaries[conversation.id] ? 600 : 500,
                      lineHeight: 1.3,
                      color: 'var(--game-text-primary)',
                      cursor: 'pointer',
                      '&:hover': { textDecoration: 'underline' },
                      display: '-webkit-box',
                      WebkitLineClamp: 2,
                      WebkitBoxOrient: 'vertical',
                      overflow: 'hidden',
                    }}
                    onClick={(e) => {
                      e.stopPropagation()
                      handleViewConversation(conversation)
                    }}
                  >
                    {(() => {
                      // Priority: summary title > meaningful title > first message > fallback
                      if (summaries[conversation.id]?.title) {
                        return truncateText(summaries[conversation.id].title, 100)
                      }
                      // Skip redundant "Chat with Agent X" titles - use first message instead
                      const title = conversation.title || ''
                      const isRedundantTitle = /^Chat with Agent \d+$/i.test(title) || title.trim() === ''
                      if (!isRedundantTitle && title) {
                        return truncateText(title, 100)
                      }
                      if (conversation.first_message) {
                        return truncateText(conversation.first_message, 100)
                      }
                      return `Conversation #${conversation.id}`
                    })()}
                  </Typography>
                  {/* Enriched context (Summary object) */}
                  {summaries[conversation.id] && (
                    <Typography
                      variant="body2"
                      sx={{
                        color: 'var(--game-text-secondary)',
                        lineHeight: 1.35,
                        display: '-webkit-box',
                        WebkitLineClamp: 2,
                        WebkitBoxOrient: 'vertical',
                        overflow: 'hidden',
                        cursor: 'pointer',
                        '&:hover': { textDecoration: 'underline' },
                      }}
                      onClick={(e) => {
                        e.stopPropagation()
                        handleViewSummary(conversation.id)
                      }}
                      title="View enriched context"
                    >
                      {getEnrichedSnippet(summaries[conversation.id])}
                    </Typography>
                  )}

                  {/* Participants row */}
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mt: 0.5 }}>
                    {(() => {
                      const allParticipants: Array<{
                        id: number
                        type: string
                        name?: string
                        role?: string
                        isPrimary?: boolean
                      }> = []
                      allParticipants.push({
                        id: conversation.agent_id,
                        type: 'agent',
                        name:
                          conversation.resource_refs?.agent?.displayName ||
                          conversation.agent_name ||
                          `Agent ${conversation.agent_id}`,
                        role: 'primary',
                        isPrimary: true,
                      })
                      if (conversation.participants) {
                        conversation.participants.forEach((p: any) => {
                          if (p.type === 'agent' && p.id === conversation.agent_id) return
                          allParticipants.push({
                            id: p.id,
                            type: p.type,
                            name: p.name,
                            role: p.role,
                          })
                        })
                      }
                      const visibleParticipants = allParticipants.slice(0, 4)
                      const remainingCount = allParticipants.length - 4
                      return (
                        <>
                          {visibleParticipants.map((p, idx) => (
                            <GameChip
                              key={`${p.type}-${p.id}-${idx}`}
                              label={p.name || (p.type === 'agent' ? `Agent #${p.id}` : `User #${p.id}`)}
                              size="small"
                              variant="outlined"
                              color={p.type === 'agent' ? (p.isPrimary ? 'primary' : 'secondary') : 'default'}
                              icon={p.type === 'user' ? <PersonIcon /> : undefined}
                              sx={{
                                height: 22,
                                fontSize: '0.65rem',
                                '& .MuiChip-icon': { fontSize: '0.85rem' },
                              }}
                            />
                          ))}
                          {remainingCount > 0 && (
                            <GameChip
                              label={`+${remainingCount} more`}
                              size="small"
                              variant="outlined"
                              sx={{ height: 22, fontSize: '0.65rem' }}
                            />
                          )}
                        </>
                      )
                    })()}
                  </Box>
                </Box>
              ),
            },
            {
              key: 'type',
              label: 'Type',
              render: (_v, conversation) => (
                <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.5 }}>
                  <GameChip
                    label={getConversationTypeLabel(conversation)}
                    color={getConversationTypeColor(conversation)}
                    size="small"
                    icon={
                      conversation.conversation_type === 'sms' ? (
                        <SmsIcon />
                      ) : conversation.participants && conversation.participants.length > 1 ? (
                        <GroupIcon />
                      ) : (
                        <PersonIcon />
                      )
                    }
                  />
                  {getInteractionLabel(conversation) && (
                    <GameChip
                      label={getInteractionLabel(conversation)}
                      variant="outlined"
                      size="small"
                      sx={{ alignSelf: 'flex-start' }}
                    />
                  )}
                  {conversation.participants && conversation.participants.length > 1 && (
                    <Typography
                      variant="caption"
                      sx={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 0.3,
                        color: 'var(--game-text-muted)',
                        opacity: 0.9,
                      }}
                    >
                      <GroupIcon fontSize="inherit" />
                      {conversation.participants.length} participants
                    </Typography>
                  )}
                </Box>
              ),
            },
            {
              key: 'provenance',
              label: 'Source / Audience',
              render: (_v, conversation) => {
                const ctx = getConversationContext(conversation)
                const source = ctx?.source
                const audience = ctx?.audience
                if (!source && !audience) {
                  return (
                    <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                      —
                    </Typography>
                  )
                }
                return (
                  <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.5, alignItems: 'flex-start' }}>
                    {source ? (
                      <GameChip
                        label={formatContextLabel(source)}
                        size="small"
                        variant={source === 'public_chat_page' ? 'filled' : 'outlined'}
                        color={source === 'public_chat_page' ? 'primary' : 'default'}
                      />
                    ) : null}
                    {audience ? (
                      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                        {formatContextLabel(audience)}
                      </Typography>
                    ) : null}
                  </Box>
                )
              },
            },
            {
              key: 'message_count',
              label: 'Messages',
              sortable: true,
              render: (_v, conversation) => (
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <MessageIcon fontSize="small" sx={{ color: 'var(--game-text-muted)' }} />
                  <Typography variant="body2" sx={{ color: 'var(--game-text-primary)' }}>
                    {conversation.message_count || 0}
                  </Typography>
                </Box>
              ),
            },
            {
              key: 'status',
              label: 'Status',
              render: (_v, conversation) => (
                <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.5, alignItems: 'flex-start' }}>
                  <GameChip
                    label={conversation.status}
                    color={getStatusColor(conversation.status) as any}
                    size="small"
                  />
                  {getSummarizationChip(conversation)}
                  {getAuditChip(conversation)}
                </Box>
              ),
            },
            {
              key: 'created_at',
              label: 'First Message',
              sortable: true,
              render: (_v, conversation) => (
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <ScheduleIcon fontSize="small" sx={{ color: 'var(--game-text-muted)' }} />
                  <Typography variant="body2" sx={{ color: 'var(--game-text-primary)' }}>
                    {formatRelativeTime(conversation.created_at)}
                  </Typography>
                </Box>
              ),
            },
            {
              key: 'last_activity_at',
              label: 'Last Activity',
              sortable: true,
              render: (_v, conversation) => (
                <Typography variant="body2" sx={{ color: 'var(--game-text-primary)' }}>
                  {formatRelativeTime(
                    (conversation.last_activity_at ||
                      conversation.last_message_at ||
                      conversation.updated_at) as any
                  )}
                </Typography>
              ),
            },
            {
              key: 'actions',
              label: 'Actions',
              render: (_v, conversation) => (
                <Box sx={{ display: 'flex', gap: 1 }}>
                  <IconButton
                    size="small"
                    onClick={(e) => {
                      e.stopPropagation()
                      handleViewConversation(conversation)
                    }}
                    title="View conversation"
                  >
                    <ChatIcon />
                  </IconButton>
                  <IconButton
                    size="small"
                    onClick={(e) => {
                      e.stopPropagation()
                      handleViewDetails(conversation)
                    }}
                    title="View details"
                  >
                    <ViewIcon />
                  </IconButton>
                  <IconButton
                    size="small"
                    onClick={(e) => {
                      e.stopPropagation()
                      handleOpenRename(conversation)
                    }}
                    title="Rename conversation"
                  >
                    <EditIcon />
                  </IconButton>
                  <IconButton
                    size="small"
                    onClick={(e) => {
                      e.stopPropagation()
                      handleDownloadConversation(conversation.id)
                    }}
                    disabled={downloading}
                    title={`Export full diagnostics (${downloadFormat.toUpperCase()})`}
                  >
                    <DownloadIcon />
                  </IconButton>
                </Box>
              ),
            },
          ]}
        />

        {/* Pagination Controls */}
        {paginationMeta && (
          <PaginationControls
            page={page}
            pageSize={pageSize}
            totalItems={paginationMeta.total_items}
            totalPages={paginationMeta.total_pages}
            onPageChange={setPage}
            onPageSizeChange={setPageSize}
            pageSizeOptions={pageSizeOptions}
            disabled={loading}
          />
        )}
      </AuthenticatedSectionCard>

      {/* Conversation Details Modal */}
      <GameDialog compat
        open={detailModalOpen}
        onClose={handleCloseModal}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <ChatIcon />
            <Typography variant="h6">Conversation Details</Typography>
          </Box>
        </DialogTitle>
        <DialogContent>
          {selectedConversation && (
            <Box>
              <Grid container spacing={2}>
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" sx={{ color: 'text.secondary', opacity: 0.9, fontWeight: 600 }}>Agent</Typography>
                  <Typography variant="body1" fontWeight="medium">
                    {selectedConversation.agent_name || `Agent ${selectedConversation.agent_id}`}
                  </Typography>
                </Grid>
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" sx={{ color: 'text.secondary', opacity: 0.9, fontWeight: 600 }}>Status</Typography>
                  <GameChip
                    label={selectedConversation.status}
                    color={getStatusColor(selectedConversation.status) as any}
                    size="small"
                  />
                </Grid>
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" sx={{ color: 'text.secondary', opacity: 0.9, fontWeight: 600 }}>Created</Typography>
                  <Typography variant="body1">
                    {formatRelativeTime(selectedConversation.created_at)}
                  </Typography>
                </Grid>
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" sx={{ color: 'text.secondary', opacity: 0.9, fontWeight: 600 }}>Updated</Typography>
                  <Typography variant="body1">
                    {formatRelativeTime(selectedConversation.updated_at)}
                  </Typography>
                </Grid>
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" sx={{ color: 'text.secondary', opacity: 0.9, fontWeight: 600 }}>Messages</Typography>
                  <Typography variant="body1">
                    {selectedConversation.message_count} messages
                  </Typography>
                </Grid>
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" sx={{ color: 'text.secondary', opacity: 0.9, fontWeight: 600 }}>Conversation ID</Typography>
                  <Typography variant="body1" fontFamily="monospace">
                    {selectedConversation.id}
                  </Typography>
                </Grid>
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" sx={{ color: 'text.secondary', opacity: 0.9, fontWeight: 600 }}>Type</Typography>
                  <GameChip
                    label={getConversationTypeLabel(selectedConversation)}
                    color={getConversationTypeColor(selectedConversation)}
                    size="small"
                  />
                </Grid>
                {selectedConversation.participants && selectedConversation.participants.length > 1 && (
                  <Grid item xs={12}>
                    <Typography variant="subtitle2" gutterBottom sx={{ color: 'text.secondary', opacity: 0.9, fontWeight: 600 }}>Participants</Typography>
                    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
                      {selectedConversation.participants.map((participant, idx) => (
                        <GameChip
                          key={idx}
                          label={`${participant.type}: ${participant.role}`}
                          size="small"
                          variant="outlined"
                          icon={participant.type === 'agent' ? <PersonIcon /> : <GroupIcon />}
                        />
                      ))}
                    </Box>
                  </Grid>
                )}
                {selectedConversation.agent_persona && (
                  <Grid item xs={12}>
                    <Typography variant="subtitle2" sx={{ color: 'text.secondary', opacity: 0.9, fontWeight: 600 }}>Agent Persona</Typography>
                    <Typography variant="body1">
                      {selectedConversation.agent_persona}
                    </Typography>
                  </Grid>
                )}
                {selectedConversation.first_message && (
                  <Grid item xs={12}>
                    <Typography variant="subtitle2" sx={{ color: 'text.secondary', opacity: 0.9, fontWeight: 600 }}>First Message</Typography>
                    <Typography variant="body1">
                      {selectedConversation.first_message}
                    </Typography>
                  </Grid>
                )}
              </Grid>
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseModal}>Close</Button>
          {selectedConversation && (
            <Button
              variant="contained"
              startIcon={<ChatIcon />}
              onClick={() => {
                handleCloseModal()
                handleViewConversation(selectedConversation)
              }}
            >
              View Conversation
            </Button>
          )}
        </DialogActions>
      </GameDialog>

      {/* Rename Conversation Modal */}
      <GameDialog compat
        open={!!renameTarget}
        onClose={handleCloseRename}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <EditIcon />
            <Typography variant="h6">Rename Conversation</Typography>
          </Box>
        </DialogTitle>
        <DialogContent>
          <TextField
            autoFocus
            fullWidth
            label="Title"
            value={renameValue}
            onChange={(e) => setRenameValue(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                handleSaveRename()
              }
            }}
            inputProps={{ maxLength: 300 }}
            sx={{ mt: 1 }}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseRename} disabled={renameSaving}>Cancel</Button>
          <Button
            variant="contained"
            onClick={handleSaveRename}
            disabled={renameSaving || !renameValue.trim()}
            startIcon={renameSaving ? <CircularProgress size={16} color="inherit" /> : <EditIcon />}
          >
            {renameSaving ? 'Saving...' : 'Save'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Summary Details Modal */}
      <GameDialog compat
        open={summaryModalOpen}
        onClose={() => setSummaryModalOpen(false)}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <PersonIcon />
            <Typography variant="h6">Conversation context</Typography>
          </Box>
        </DialogTitle>
        <DialogContent>
          {selectedSummary && (
            <SummaryCard
              summary={selectedSummary}
              onFeedback={handleSummaryFeedback}
              onRefresh={handleRefreshSummary}
            />
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setSummaryModalOpen(false)}>Close</Button>
        </DialogActions>
      </GameDialog>
    </Box>
  )
} 