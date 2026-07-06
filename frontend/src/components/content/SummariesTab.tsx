import React, { useMemo, useState } from 'react'
import RefreshIcon from '@mui/icons-material/Refresh'
import ThumbDownIcon from '@mui/icons-material/ThumbDown'
import ThumbUpIcon from '@mui/icons-material/ThumbUp'
import ViewListIcon from '@mui/icons-material/ViewList'
import ViewModuleIcon from '@mui/icons-material/ViewModule'
import ViewIcon from '@mui/icons-material/Visibility'
import {
  Alert,
  Box,
  Button,
  Card,
  CardActions,
  CardContent,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getSummaries, sendSummaryFeedback } from '../../api'
import DataTable, { Column } from '../DataTable'
import { useEcosystem } from '../EcosystemProvider'
import { LoadingIndicator } from '../loading'
import { InlineErrorInvestigationCard } from '../logging/InlineErrorInvestigationCard'
import SummaryCard from '../summaries/SummaryCard'
import type { SummaryRead } from '../../types'
import { formatRelativeTime } from '../../utils/dateUtils'
import { getStatusColor } from '../../utils/fileUtils'
import { GameChip, GameDialog } from '../game'

export default function SummariesTab() {
  const qc = useQueryClient()
  const { id: ecosystemId, slug } = useEcosystem()

  // Filter state
  const [filterType, setFilterType] = useState<string>('all')
  const [filterSentiment, setFilterSentiment] = useState<string>('all')
  const [searchTerm, setSearchTerm] = useState('')

  // View mode state
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('list')

  // Modal state
  const [selectedSummary, setSelectedSummary] = useState<SummaryRead | null>(null)
  const [detailModalOpen, setDetailModalOpen] = useState(false)

  // Load summaries with React Query
  const {
    data: summaries = [],
    isLoading,
    isError,
    error,
    refetch
  } = useQuery<SummaryRead[]>({
    queryKey: ['summaries', ecosystemId, filterType, filterSentiment],
    queryFn: () => getSummaries({
      subject_type: filterType !== 'all' ? filterType : undefined,
      sentiment: filterSentiment !== 'all' ? filterSentiment : undefined,
      limit: 100
    }).then((r) => r.data.summaries),
    enabled: !!ecosystemId,
  })

  // Feedback mutation
  const feedbackMutation = useMutation({
    mutationFn: ({ summaryId, feedback }: { summaryId: number; feedback: 'helpful' | 'unhelpful' }) =>
      sendSummaryFeedback(summaryId, feedback),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['summaries'] })
    },
  })

  // Filtered summaries based on search
  const filteredSummaries = useMemo(() => {
    if (!searchTerm) return summaries
    const term = searchTerm.toLowerCase()
    return summaries.filter(summary =>
      summary.title.toLowerCase().includes(term) ||
      summary.summary.toLowerCase().includes(term) ||
      summary.category?.toLowerCase().includes(term)
    )
  }, [summaries, searchTerm])

  const handleViewSummary = (summary: SummaryRead) => {
    setSelectedSummary(summary)
    setDetailModalOpen(true)
  }

  const handleSummaryFeedback = (summaryId: number, feedback: 'helpful' | 'unhelpful') => {
    feedbackMutation.mutate({ summaryId, feedback })
  }

  const getSentimentColor = (sentiment: string) => {
    const colors: Record<string, any> = {
      positive: 'success',
      negative: 'error',
      neutral: 'default',
      mixed: 'warning',
      escalation_needed: 'error'
    }
    return colors[sentiment] || 'default'
  }

  // DataTable columns
  const columns: Column<SummaryRead>[] = [
    {
      field: 'title',
      headerName: 'Title',
      flex: 2,
      renderCell: ({ row }) => (
        <Box>
          <Typography variant="body2" fontWeight={500}>
            {row.title}
          </Typography>
          {row.key_points && row.key_points.length > 0 && (
            <Typography variant="caption" color="textSecondary" sx={{ display: 'block', mt: 0.5 }}>
              {row.key_points[0].substring(0, 80)}{row.key_points[0].length > 80 ? '...' : ''}
            </Typography>
          )}
        </Box>
      ),
    },
    {
      field: 'subject_type',
      headerName: 'Type',
      width: 120,
      renderCell: ({ row }) => (
        <GameChip label={row.subject_type} size="small" variant="outlined" />
      ),
    },
    {
      field: 'sentiment',
      headerName: 'Sentiment',
      width: 120,
      renderCell: ({ row }) => (
        <GameChip
          label={row.sentiment}
          size="small"
          color={getSentimentColor(row.sentiment)}
        />
      ),
    },
    {
      field: 'status',
      headerName: 'Status',
      width: 120,
      renderCell: ({ row }) => (
        <GameChip
          label={row.status}
          size="small"
          color={getStatusColor(row.status)}
        />
      ),
    },
    {
      field: 'category',
      headerName: 'Category',
      width: 140,
      renderCell: ({ row }) => (
        row.category ? (
          <GameChip label={row.category} size="small" variant="outlined" />
        ) : null
      ),
    },
    {
      field: 'updated_at',
      headerName: 'Updated',
      width: 140,
      renderCell: ({ row }) => (
        <Typography variant="caption">
          {formatRelativeTime(row.updated_at)}
        </Typography>
      ),
    },
    {
      field: 'actions',
      headerName: 'Actions',
      width: 120,
      renderCell: ({ row }) => (
        <Box sx={{ display: 'flex', gap: 0.5 }}>
          <IconButton
            size="small"
            onClick={() => handleViewSummary(row)}
            title="View Details"
          >
            <ViewIcon fontSize="small" />
          </IconButton>
          <IconButton
            size="small"
            onClick={() => handleSummaryFeedback(row.id, 'helpful')}
            title="Mark Helpful"
            color="success"
          >
            <ThumbUpIcon fontSize="small" />
          </IconButton>
          <IconButton
            size="small"
            onClick={() => handleSummaryFeedback(row.id, 'unhelpful')}
            title="Mark Unhelpful"
            color="error"
          >
            <ThumbDownIcon fontSize="small" />
          </IconButton>
        </Box>
      ),
    },
  ]

  // Loading state
  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '50vh' }}>
        <LoadingIndicator variant="page" message="Loading summaries..." />
      </Box>
    )
  }

  // Error state
  if (isError) {
    // Try to surface server-provided diagnostic IDs (log_id/trace_id) inline.
    const axiosDetail =
      (error as any)?.response?.data?.detail ||
      (error as any)?.response?.data?.error ||
      (error as any)?.message ||
      'Unknown error'

    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">
          Failed to load summaries: {axiosDetail}
        </Alert>
        <InlineErrorInvestigationCard text={String(axiosDetail)} ecosystemSlug={slug} />
      </Box>
    )
  }

  return (
    <Box sx={{ p: 3 }}>
      {/* Header */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
        <Box>
          <Typography variant="h4" component="h1" gutterBottom>
            Summaries
          </Typography>
          <Typography variant="body2" color="textSecondary">
            Intelligent analysis and understanding of conversations and content
          </Typography>
        </Box>
        <Box sx={{ display: 'flex', gap: 1 }}>
          {/* View Mode Toggle */}
          <IconButton
            onClick={() => setViewMode('grid')}
            color={viewMode === 'grid' ? 'primary' : 'default'}
            title="Grid View"
          >
            <ViewModuleIcon />
          </IconButton>
          <IconButton
            onClick={() => setViewMode('list')}
            color={viewMode === 'list' ? 'primary' : 'default'}
            title="List View"
          >
            <ViewListIcon />
          </IconButton>
          <Button
            variant="outlined"
            startIcon={<RefreshIcon />}
            onClick={() => refetch()}
          >
            Refresh
          </Button>
        </Box>
      </Box>

      {/* Filters */}
      <Box sx={{ display: 'flex', gap: 2, mb: 3, flexWrap: 'wrap' }}>
        <TextField
          label="Search"
          variant="outlined"
          size="small"
          value={searchTerm}
          onChange={(e) => setSearchTerm(e.target.value)}
          sx={{ minWidth: 250 }}
        />
        
        <FormControl size="small" sx={{ minWidth: 150 }}>
          <InputLabel>Type</InputLabel>
          <Select
            value={filterType}
            onChange={(e) => setFilterType(e.target.value)}
            label="Type"
          >
            <MenuItem value="all">All Types</MenuItem>
            <MenuItem value="conversation">Conversation</MenuItem>
            <MenuItem value="workflow">Workflow</MenuItem>
            <MenuItem value="task">Task</MenuItem>
            <MenuItem value="agent">Agent</MenuItem>
            <MenuItem value="document">Document</MenuItem>
          </Select>
        </FormControl>

        <FormControl size="small" sx={{ minWidth: 150 }}>
          <InputLabel>Sentiment</InputLabel>
          <Select
            value={filterSentiment}
            onChange={(e) => setFilterSentiment(e.target.value)}
            label="Sentiment"
          >
            <MenuItem value="all">All Sentiments</MenuItem>
            <MenuItem value="positive">Positive</MenuItem>
            <MenuItem value="negative">Negative</MenuItem>
            <MenuItem value="neutral">Neutral</MenuItem>
            <MenuItem value="mixed">Mixed</MenuItem>
            <MenuItem value="escalation_needed">Escalation Needed</MenuItem>
          </Select>
        </FormControl>

        <Typography variant="body2" color="textSecondary" sx={{ ml: 'auto', alignSelf: 'center' }}>
          {filteredSummaries.length} {filteredSummaries.length === 1 ? 'summary' : 'summaries'}
        </Typography>
      </Box>

      {/* Grid or List View */}
      {viewMode === 'grid' ? (
        <Grid container spacing={2}>
          {filteredSummaries.length === 0 ? (
            <Grid item xs={12}>
              <Alert severity="info">
                No summaries found. Summaries are created automatically after conversation replies.
              </Alert>
            </Grid>
          ) : (
            filteredSummaries.map((summary) => (
              <Grid item xs={12} sm={6} md={4} key={summary.id}>
                <Card sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
                  <CardContent sx={{ flexGrow: 1 }}>
                    <Typography variant="h6" gutterBottom>
                      {summary.title}
                    </Typography>
                    <Box sx={{ display: 'flex', gap: 0.5, mb: 1, flexWrap: 'wrap' }}>
                      <GameChip label={summary.subject_type} size="small" variant="outlined" />
                      <GameChip label={summary.sentiment} size="small" color={getSentimentColor(summary.sentiment)} />
                      <GameChip label={summary.status} size="small" color={getStatusColor(summary.status)} />
                    </Box>
                    {summary.key_points && summary.key_points.length > 0 && (
                      <Typography variant="body2" color="textSecondary">
                        {summary.key_points[0].substring(0, 100)}{summary.key_points[0].length > 100 ? '...' : ''}
                      </Typography>
                    )}
                    <Typography variant="caption" color="textSecondary" display="block" sx={{ mt: 1 }}>
                      {formatRelativeTime(summary.updated_at)}
                    </Typography>
                  </CardContent>
                  <CardActions>
                    <Button size="small" onClick={() => handleViewSummary(summary)} startIcon={<ViewIcon />}>
                      View
                    </Button>
                    <IconButton
                      size="small"
                      onClick={() => handleSummaryFeedback(summary.id, 'helpful')}
                      title="Helpful"
                    >
                      <ThumbUpIcon fontSize="small" />
                    </IconButton>
                    <IconButton
                      size="small"
                      onClick={() => handleSummaryFeedback(summary.id, 'unhelpful')}
                      title="Unhelpful"
                    >
                      <ThumbDownIcon fontSize="small" />
                    </IconButton>
                  </CardActions>
                </Card>
              </Grid>
            ))
          )}
        </Grid>
      ) : (
        <DataTable
          columns={columns}
          rows={filteredSummaries}
          autoHeight
          maxHeight="calc(100vh - 300px)"
        />
      )}

      {/* Summary Detail Modal */}
      <GameDialog compat
        open={detailModalOpen}
        onClose={() => setDetailModalOpen(false)}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>
          Summary Details
        </DialogTitle>
        <DialogContent>
          {selectedSummary && (
            <SummaryCard
              summary={selectedSummary}
              onFeedback={handleSummaryFeedback}
            />
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDetailModalOpen(false)}>Close</Button>
        </DialogActions>
      </GameDialog>
    </Box>
  )
}
