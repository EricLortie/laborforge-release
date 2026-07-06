import React, { useMemo, useState } from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import CloseIcon from '@mui/icons-material/Close'
import DeleteIcon from '@mui/icons-material/Delete'
import FactCheckIcon from '@mui/icons-material/FactCheck'
import FlagIcon from '@mui/icons-material/Flag'
import ContextIcon from '@mui/icons-material/Psychology'
import RefreshIcon from '@mui/icons-material/Refresh'
import TuneIcon from '@mui/icons-material/Tune'
import VisibilityIcon from '@mui/icons-material/Visibility'
import {
  Alert,
  Box,
  Button,
  DialogContent,
  DialogTitle,
  Grid,
  IconButton,
  Paper,
  Slider,
  Snackbar,
  Typography,
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import {
  deleteMemory,
  getMemories,
  getMemoryCategories,
  getMemoryEntityTypes,
  getMemoryStats,
  type AgentMemory,
  type MemoryStats,
} from '../api'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameChip, GameDialog, GameSearchFilterPanel, GameTooltip } from '../components/game'
import LoadingSpinner from '../components/LoadingSpinner'
import MemoryCard from '../components/MemoryCard'
import {
  SchemaList,
  type ListContext,
  type ListSchema,
} from '../components/authenticated'
import { buildResourceUrl } from '../utils/resourceUrls'

export default function MemoriesPage() {
  const qc = useQueryClient()
  const { id: ecosystemId, slug: ecosystemSlug } = useEcosystem()
  const navigate = useNavigate()

  // Filter state (entity/category/importance-min drive the server query)
  const [contentFilter, setContentFilter] = useState('')
  const [entityTypeFilter, setEntityTypeFilter] = useState<string>('all')
  const [categoryFilter, setCategoryFilter] = useState<string>('all')
  const [importanceRange, setImportanceRange] = useState<number[]>([0, 1])

  // Detail dialog state
  const [detailDialogOpen, setDetailDialogOpen] = useState(false)
  const [selectedMemory, setSelectedMemory] = useState<AgentMemory | null>(null)

  const [snackbar, setSnackbar] = useState<{ open: boolean; message: string; severity: 'success' | 'error' }>({
    open: false,
    message: '',
    severity: 'success',
  })

  const {
    data: memories = [],
    isLoading: memoriesLoading,
    isError: memoriesError,
    error: memoriesErrorObj,
  } = useQuery<AgentMemory[]>({
    queryKey: ['memories', ecosystemId, entityTypeFilter, categoryFilter, importanceRange],
    queryFn: () =>
      getMemories({
        entity_type: entityTypeFilter !== 'all' ? entityTypeFilter : undefined,
        category: categoryFilter !== 'all' ? categoryFilter : undefined,
        min_importance: importanceRange[0],
        limit: 200,
        sort: 'created_at',
        order: 'desc',
      }).then((r) => r.data),
    enabled: !!ecosystemId,
  })

  const { data: stats } = useQuery<MemoryStats>({
    queryKey: ['memory-stats', ecosystemId],
    queryFn: () => getMemoryStats().then((r) => r.data),
    enabled: !!ecosystemId,
  })

  const { data: categoriesData } = useQuery({
    queryKey: ['memory-categories'],
    queryFn: () => getMemoryCategories().then((r) => r.data),
    staleTime: Infinity,
  })

  const { data: entityTypesData } = useQuery({
    queryKey: ['memory-entity-types'],
    queryFn: () => getMemoryEntityTypes().then((r) => r.data),
    staleTime: Infinity,
  })

  const deleteM = useMutation<void, Error, number>({
    mutationFn: (id) => deleteMemory(id).then(() => {}),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['memories'] })
      qc.invalidateQueries({ queryKey: ['memory-stats'] })
      setSnackbar({ open: true, message: 'Memory deleted successfully', severity: 'success' })
    },
    onError: (error) => {
      setSnackbar({ open: true, message: `Failed to delete memory: ${error.message}`, severity: 'error' })
    },
  })

  // Content + importance-max are client-side; entity/category/importance-min are server-side (above).
  const filteredMemories = useMemo(
    () =>
      memories.filter((m) => {
        if (contentFilter && !m.content.toLowerCase().includes(contentFilter.toLowerCase())) return false
        if (m.importance_score < importanceRange[0] || m.importance_score > importanceRange[1]) return false
        return true
      }),
    [memories, contentFilter, importanceRange],
  )

  const viewMemory = (memory: AgentMemory) => {
    setSelectedMemory(memory)
    setDetailDialogOpen(true)
  }

  const closeDetailDialog = () => {
    setDetailDialogOpen(false)
    setSelectedMemory(null)
  }

  const handleDeleteMemory = (memory: AgentMemory) => {
    if (confirm('Delete this memory? This action cannot be undone.')) {
      deleteM.mutate(memory.id)
    }
  }

  const getCategoryIcon = (category: string) => {
    switch (category) {
      case 'preferences':
        return <TuneIcon sx={{ fontSize: 16 }} />
      case 'facts':
        return <FactCheckIcon sx={{ fontSize: 16 }} />
      case 'context':
        return <ContextIcon sx={{ fontSize: 16 }} />
      case 'goals':
        return <FlagIcon sx={{ fontSize: 16 }} />
      default:
        return null
    }
  }

  const getCategoryColor = (
    category: string,
  ): 'primary' | 'secondary' | 'success' | 'warning' | 'error' | 'info' => {
    switch (category) {
      case 'preferences':
        return 'secondary'
      case 'facts':
        return 'info'
      case 'context':
        return 'warning'
      case 'goals':
        return 'success'
      default:
        return 'primary'
    }
  }

  const getImportanceColor = (importance: number): 'success' | 'warning' | 'error' => {
    if (importance >= 0.8) return 'success'
    if (importance >= 0.5) return 'warning'
    return 'error'
  }

  const schema: ListSchema<AgentMemory> = useMemo(
    () => ({
      entity: 'memory',
      getRowKey: (m) => m.id,
      columns: [
        {
          key: 'category',
          label: 'Category',
          sortable: true,
          width: 140,
          render: (m) => (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              {getCategoryIcon(m.category)}
              <GameChip label={m.category} size="small" color={getCategoryColor(m.category)} />
            </Box>
          ),
        },
        {
          key: 'content',
          label: 'Content',
          sortable: true,
          render: (m) => (
            <GameTooltip title={m.content}>
              <Typography
                variant="body2"
                sx={{ maxWidth: 400, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
              >
                {m.content}
              </Typography>
            </GameTooltip>
          ),
        },
        { key: 'entity_type', label: 'Entity', sortable: true, width: 100 },
        {
          key: 'importance_score',
          label: 'Importance',
          sortable: true,
          width: 120,
          render: (m) => (
            <GameChip
              label={m.importance_score.toFixed(2)}
              color={getImportanceColor(m.importance_score)}
              size="small"
              variant={m.importance_score >= 0.8 ? 'filled' : 'outlined'}
            />
          ),
        },
        { key: 'accessed_count', label: 'Accesses', sortable: true, width: 100, align: 'right' },
        { key: 'created_at', label: 'Created', type: 'datetime', sortable: true, width: 150 },
      ],
      sort: { default: { key: 'created_at', dir: 'desc' } },
      view: {
        modes: ['grid', 'list'],
        renderCard: (m) => (
          <MemoryCard
            memory={m}
            onView={() => viewMemory(m)}
            onDelete={() => handleDeleteMemory(m)}
            onViewConversation={
              m.source_conversation_id
                ? () => navigate(buildResourceUrl('conversation', m.source_conversation_id!, ecosystemSlug))
                : undefined
            }
            canEdit={false}
            canDelete
          />
        ),
      },
      rowActions: [
        {
          id: 'view',
          label: 'View',
          icon: <VisibilityIcon fontSize="small" />,
          onClick: (m) => viewMemory(m),
        },
        {
          id: 'delete',
          label: 'Delete',
          icon: <DeleteIcon fontSize="small" />,
          destructive: true,
          onClick: (m) => handleDeleteMemory(m),
        },
      ],
      emptyMessage: 'No memories found',
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [ecosystemSlug],
  )

  const context: ListContext<AgentMemory> = { entity: null, mode: 'view', ecosystemSlug }

  if (memoriesLoading) {
    return (
      <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <LoadingSpinner message="Loading memories..." size="large" />
      </Box>
    )
  }

  if (memoriesError) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography color="error">Error loading memories: {(memoriesErrorObj as Error).message}</Typography>
      </Box>
    )
  }

  return (
    <Box sx={{ p: 3, bgcolor: 'background.default', color: 'text.primary' }}>
      <DiscoveryPageHeader
        title="Memories"
        description="Search and review long-term agent memory across conversations with a standardized authenticated page shell."
        actions={
          <GameChip
            label={`${filteredMemories.length} of ${memories.length}`}
            size="small"
            color="primary"
            variant="outlined"
            sx={{ fontSize: '0.75rem' }}
          />
        }
      />

      {/* Stats Section */}
      {stats && (
        <Paper sx={{ p: 2, mb: 3 }}>
          <Typography variant="h6" gutterBottom>
            Statistics
          </Typography>
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 2 }}>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Total Memories
              </Typography>
              <Typography variant="h6">{stats.total_memories}</Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Avg Importance
              </Typography>
              <Typography variant="h6">{stats.average_importance.toFixed(2)}</Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Total Accesses
              </Typography>
              <Typography variant="h6">{stats.total_accesses}</Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Old Memories (180d+)
              </Typography>
              <Typography variant="h6">{stats.old_memories_180d}</Typography>
            </Box>
          </Box>
        </Paper>
      )}

      {/* Filters (drive the server query + client content/importance filter) */}
      <Paper sx={{ p: 2, mb: 3 }}>
        <GameSearchFilterPanel
          searchPlaceholder="Search memory content..."
          searchValue={contentFilter}
          onSearchChange={setContentFilter}
          searchAriaLabel="Search memories"
          filters={[
            {
              key: 'entity_type',
              label: 'Entity Type',
              value: entityTypeFilter,
              onChange: (value) => setEntityTypeFilter(value as string),
              options: [
                { value: 'all', label: 'All Entities' },
                ...(entityTypesData?.entity_types.map((et) => ({ value: et.value, label: et.label })) || []),
              ],
              width: { xs: 12, sm: 6, md: 3 },
            },
            {
              key: 'category',
              label: 'Category',
              value: categoryFilter,
              onChange: (value) => setCategoryFilter(value as string),
              options: [
                { value: 'all', label: 'All Categories' },
                ...(categoriesData?.categories.map((cat) => ({ value: cat.value, label: cat.label })) || []),
              ],
              width: { xs: 12, sm: 6, md: 3 },
            },
          ]}
          sx={{ mb: 2 }}
        />

        <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, alignItems: 'center', flexWrap: 'wrap', px: 1 }}>
          <GameChip label={`${filteredMemories.length} memories`} color="primary" variant="outlined" />
          <Box sx={{ minWidth: 260, flex: 1 }}>
            <Typography variant="caption" color="text.secondary" gutterBottom>
              Importance Range: {importanceRange[0].toFixed(1)} - {importanceRange[1].toFixed(1)}
            </Typography>
            <Slider
              value={importanceRange}
              onChange={(_, newValue) => setImportanceRange(newValue as number[])}
              min={0}
              max={1}
              step={0.1}
              valueLabelDisplay="auto"
              sx={{ mt: 1 }}
            />
          </Box>
        </Box>
      </Paper>

      {/* Action buttons */}
      <Box sx={{ display: 'flex', gap: 2, mb: 2 }}>
        <Button
          variant="outlined"
          startIcon={<RefreshIcon />}
          onClick={() => {
            qc.invalidateQueries({ queryKey: ['memories'] })
            qc.invalidateQueries({ queryKey: ['memory-stats'] })
          }}
        >
          Refresh
        </Button>
      </Box>

      <SchemaList schema={schema} context={context} rows={filteredMemories} />

      {/* Memory Detail Dialog */}
      <GameDialog compat open={detailDialogOpen} onClose={closeDetailDialog} maxWidth="md" fullWidth>
        <DialogTitle>
          Memory Detail
          <IconButton onClick={closeDetailDialog} sx={{ position: 'absolute', right: 8, top: 8 }}>
            <CloseIcon />
          </IconButton>
        </DialogTitle>
        <DialogContent>
          {selectedMemory && (
            <Box>
              <Box sx={{ display: 'flex', gap: 2, mb: 2, flexWrap: 'wrap' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  {getCategoryIcon(selectedMemory.category)}
                  <GameChip label={selectedMemory.category} color={getCategoryColor(selectedMemory.category)} />
                </Box>
                <GameChip
                  label={`Importance: ${selectedMemory.importance_score.toFixed(2)}`}
                  color={getImportanceColor(selectedMemory.importance_score)}
                />
              </Box>

              <Paper
                sx={{
                  p: 2,
                  mb: 2,
                  bgcolor: 'var(--game-surface-dark)',
                  backgroundImage: 'none',
                  border: '1px solid var(--game-border-subtle)',
                }}
              >
                <Typography variant="body1">{selectedMemory.content}</Typography>
              </Paper>

              <Grid container spacing={2}>
                <Grid item xs={6}>
                  <Typography variant="caption" color="text.secondary">
                    Entity Type
                  </Typography>
                  <Typography variant="body2">{selectedMemory.entity_type}</Typography>
                </Grid>
                <Grid item xs={6}>
                  <Typography variant="caption" color="text.secondary">
                    Entity ID
                  </Typography>
                  <Typography variant="body2">{selectedMemory.entity_id}</Typography>
                </Grid>
                <Grid item xs={6}>
                  <Typography variant="caption" color="text.secondary">
                    Accessed Count
                  </Typography>
                  <Typography variant="body2">{selectedMemory.accessed_count}</Typography>
                </Grid>
                <Grid item xs={6}>
                  <Typography variant="caption" color="text.secondary">
                    Last Accessed
                  </Typography>
                  <Typography variant="body2">
                    {selectedMemory.last_accessed_at
                      ? new Date(selectedMemory.last_accessed_at).toLocaleString()
                      : 'Never'}
                  </Typography>
                </Grid>
                <Grid item xs={12}>
                  <Typography variant="caption" color="text.secondary">
                    Created
                  </Typography>
                  <Typography variant="body2">{new Date(selectedMemory.created_at).toLocaleString()}</Typography>
                </Grid>
                {selectedMemory.source_conversation_id && (
                  <Grid item xs={12}>
                    <Button
                      variant="outlined"
                      startIcon={<ChatIcon />}
                      onClick={() =>
                        navigate(buildResourceUrl('conversation', selectedMemory.source_conversation_id!, ecosystemSlug))
                      }
                    >
                      View Source Conversation
                    </Button>
                  </Grid>
                )}
              </Grid>
            </Box>
          )}
        </DialogContent>
      </GameDialog>

      <Snackbar
        open={snackbar.open}
        autoHideDuration={6000}
        onClose={() => setSnackbar((prev) => ({ ...prev, open: false }))}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
      >
        <Alert onClose={() => setSnackbar((prev) => ({ ...prev, open: false }))} severity={snackbar.severity} sx={{ width: '100%' }}>
          {snackbar.message}
        </Alert>
      </Snackbar>
    </Box>
  )
}
