import React from 'react'
import ProcessedIcon from '@mui/icons-material/CheckCircle'
import DocumentIcon from '@mui/icons-material/Description'
import ErrorIcon from '@mui/icons-material/Error'
import PendingIcon from '@mui/icons-material/Schedule'
import VectorIcon from '@mui/icons-material/Storage'
import {
  Alert,
  Box,
  Card,
  CardContent,
  CardHeader,
  Grid,
  LinearProgress,
  Paper,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography
} from '@mui/material'
import LoadingSpinner from '../../../components/LoadingSpinner'
import { EmptyState } from '../components/InsightPrimitives'
import { useRagStats } from '../hooks/useAnalyticsHooks'
import { formatNumber, formatPercentage } from '../utils/formatters'
import { GameChip } from '../../../components/game'
/**
 * RAG Analytics Panel
 * 
 * Displays comprehensive RAG system statistics including vector databases, documents, and embeddings.
 * New in v0.32.6
 */

interface RagAnalyticsPanelProps {
  data?: any  // Dashboard data (unused - panel fetches own data)
  scope?: {
    scopeType?: 'platform' | 'ecosystem'
    ecosystemId?: number
    timeRange?: '1d' | '7d' | '30d' | '90d'
  }
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
  density?: 'summary' | 'expanded'
}

const formatBytes = (bytes: number | null | undefined): string => {
  if (!bytes || bytes === 0) return '0 B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return `${(bytes / Math.pow(k, i)).toFixed(1)} ${sizes[i] ?? 'B'}`
}

export const RagAnalyticsPanel: React.FC<RagAnalyticsPanelProps> = ({
  data: _dashboardData,  // Unused - panel fetches own data
  scope,
  ecosystemId: propEcosystemId,
  timeRange: propTimeRange = '7d',
  density = 'expanded'  // Default to expanded since we removed the toggle
}) => {
  // Extract values from scope or use direct props
  const ecosystemId = scope?.ecosystemId ?? propEcosystemId
  const timeRange = scope?.timeRange ?? propTimeRange
  
  const { data, isLoading, error } = useRagStats({
    ecosystemId,
    timeRange,
    includeCollections: density === 'expanded',
    includeDocuments: density === 'expanded',
    includeAudit: false
  })

  if (isLoading) {
    return (
      <Card>
        <CardContent>
          <LoadingSpinner message="Loading RAG analytics..." />
        </CardContent>
      </Card>
    )
  }

  if (error) {
    return (
      <Card>
        <CardContent>
          <Alert severity="error">
            Failed to load RAG analytics: {error.message}
          </Alert>
        </CardContent>
      </Card>
    )
  }

  if (!data?.success || !data.data) {
    return (
      <Card>
        <CardContent>
          <EmptyState
            title="No RAG Data"
            description="No RAG system analytics available for the selected time range."
          />
        </CardContent>
      </Card>
    )
  }

  const { 
    provider_overview, 
    document_statistics: document_stats, // Backend returns document_statistics
    vector_analytics, 
    collections, 
    top_documents: documents // Backend returns top_documents
  } = data.data

  return (
    <Card>
      <CardHeader
        title="RAG Analytics"
        subheader={`Last ${timeRange} • ${provider_overview?.total_providers ?? 0} providers`}
      />
      <CardContent>
        <Grid container spacing={3}>
          {/* Overview Metrics */}
          <Grid item xs={12}>
            <Grid container spacing={2}>
              <Grid item xs={6} sm={3}>
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
                    <VectorIcon color="primary" fontSize="small" />
                    <Typography variant="h4" color="primary">
                      {formatNumber(provider_overview?.total_collections ?? 0)}
                    </Typography>
                  </Box>
                  <Typography variant="body2" color="text.secondary">
                    Collections
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    {formatNumber(provider_overview?.total_vectors ?? 0)} vectors
                  </Typography>
                </Box>
              </Grid>
              
              <Grid item xs={6} sm={3}>
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
                    <DocumentIcon color="success" fontSize="small" />
                    <Typography variant="h4" color="success.main">
                      {formatNumber(document_stats?.total_documents ?? 0)}
                    </Typography>
                  </Box>
                  <Typography variant="body2" color="text.secondary">
                    Documents
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    {formatNumber(document_stats?.total_chunks ?? 0)} chunks
                  </Typography>
                </Box>
              </Grid>
              
              <Grid item xs={6} sm={3}>
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
                    <ProcessedIcon color="info" fontSize="small" />
                    <Typography variant="h4" color="info.main">
                      {formatNumber(document_stats?.processed_documents ?? 0)}
                    </Typography>
                  </Box>
                  <Typography variant="body2" color="text.secondary">
                    Processed
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    {formatPercentage((document_stats?.processed_documents ?? 0) / (document_stats?.total_documents ?? 1) * 100)} complete
                  </Typography>
                </Box>
              </Grid>
              
              <Grid item xs={6} sm={3}>
                <Box>
                  <Typography variant="h4">
                    {formatBytes(document_stats?.total_size_bytes ?? 0)}
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    Total Size
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    {(document_stats?.average_chunks_per_document ?? 0).toFixed(1)} avg chunks/doc
                  </Typography>
                </Box>
              </Grid>
            </Grid>
          </Grid>

          {/* Provider Types */}
          {Object.keys(provider_overview?.providers_by_type ?? {}).length > 0 && (
            <Grid item xs={12} md={6}>
              <Typography variant="subtitle2" gutterBottom>
                Vector Database Providers
              </Typography>
              <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                {Object.entries(provider_overview?.providers_by_type ?? {}).map(([type, count]) => (
                  <Box key={type} sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                    <Typography variant="body2" sx={{ textTransform: 'capitalize' }}>
                      {type}
                    </Typography>
                    <GameChip
                      label={formatNumber(count as number)}
                      size="small"
                      color="primary"
                      variant="outlined"
                    />
                  </Box>
                ))}
              </Box>
            </Grid>
          )}

          {/* Document Status */}
          <Grid item xs={12} md={6}>
            <Typography variant="subtitle2" gutterBottom>
              Document Processing Status
            </Typography>
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <ProcessedIcon color="success" fontSize="small" />
                  <Typography variant="body2">Processed</Typography>
                </Box>
                <GameChip
                  label={formatNumber(document_stats?.processed_documents ?? 0)}
                  size="small"
                  color="success"
                  variant="outlined"
                />
              </Box>
              
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <PendingIcon color="warning" fontSize="small" />
                  <Typography variant="body2">Pending</Typography>
                </Box>
                <GameChip
                  label={formatNumber(document_stats?.pending_documents ?? 0)}
                  size="small"
                  color="warning"
                  variant="outlined"
                />
              </Box>
              
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <ErrorIcon color="error" fontSize="small" />
                  <Typography variant="body2">Failed</Typography>
                </Box>
                <GameChip
                  label={formatNumber(document_stats?.failed_documents ?? 0)}
                  size="small"
                  color="error"
                  variant="outlined"
                />
              </Box>
            </Box>
          </Grid>

          {/* Chunking Strategies */}
          {Object.keys(document_stats?.documents_by_chunking_strategy ?? {}).length > 0 && (
            <Grid item xs={12}>
              <Typography variant="subtitle2" gutterBottom>
                Chunking Strategies
              </Typography>
              <Grid container spacing={2}>
                {Object.entries(document_stats?.documents_by_chunking_strategy ?? {}).map(([strategy, count]) => (
                  <Grid item xs={6} sm={3} key={strategy}>
                    <Box sx={{ p: 2, bgcolor: 'primary.50', borderRadius: 1 }}>
                      <Typography variant="h6" color="primary">
                        {formatNumber(count as number)}
                      </Typography>
                      <Typography variant="body2" color="text.secondary" sx={{ textTransform: 'capitalize' }}>
                        {strategy.replace('_', ' ')}
                      </Typography>
                    </Box>
                  </Grid>
                ))}
              </Grid>
            </Grid>
          )}

          {/* Vector Analytics */}
          {vector_analytics && (vector_analytics?.total_queries ?? 0) > 0 && (
            <Grid item xs={12}>
              <Typography variant="subtitle2" gutterBottom>
                Query Performance
              </Typography>
              <Grid container spacing={2}>
                <Grid item xs={6} sm={3}>
                  <Typography variant="body2" color="text.secondary">Total Queries</Typography>
                  <Typography variant="h6">{formatNumber(vector_analytics?.total_queries ?? 0)}</Typography>
                </Grid>
                <Grid item xs={6} sm={3}>
                  <Typography variant="body2" color="text.secondary">Avg Latency</Typography>
                  <Typography variant="h6">{Math.round(vector_analytics?.average_query_latency_ms ?? 0)}ms</Typography>
                </Grid>
                <Grid item xs={6} sm={3}>
                  <Typography variant="body2" color="text.secondary">P95 Latency</Typography>
                  <Typography variant="h6">{Math.round(vector_analytics?.p95_query_latency_ms ?? 0)}ms</Typography>
                </Grid>
                <Grid item xs={6} sm={3}>
                  <Typography variant="body2" color="text.secondary">Error Rate</Typography>
                  <Typography variant="h6" color={(vector_analytics?.error_rate ?? 0) > 5 ? 'error.main' : 'success.main'}>
                    {formatPercentage(vector_analytics?.error_rate ?? 0)}
                  </Typography>
                </Grid>
              </Grid>
            </Grid>
          )}

          {/* Collections Table (Expanded Mode) */}
          {density === 'expanded' && collections && collections.length > 0 && (
            <Grid item xs={12}>
              <Typography variant="subtitle2" gutterBottom>
                Vector Collections
              </Typography>
              <TableContainer component={Paper} variant="outlined">
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Collection Name</TableCell>
                      <TableCell>Provider</TableCell>
                      <TableCell align="right">Vectors</TableCell>
                      <TableCell align="right">Dimension</TableCell>
                      <TableCell>Distance Metric</TableCell>
                      <TableCell>Embedding Model</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {collections.slice(0, 10).map((collection, index) => (
                      <TableRow key={index} hover>
                        <TableCell>
                          <Typography variant="body2" fontWeight="medium">
                            {collection.collection_name}
                          </Typography>
                        </TableCell>
                        <TableCell>{collection.provider_name}</TableCell>
                        <TableCell align="right">{formatNumber(collection.vector_count)}</TableCell>
                        <TableCell align="right">{collection.dimension}</TableCell>
                        <TableCell sx={{ textTransform: 'capitalize' }}>{collection.distance_metric}</TableCell>
                        <TableCell>
                          <Typography variant="body2" noWrap sx={{ maxWidth: 200 }}>
                            {collection.embedding_model}
                          </Typography>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
            </Grid>
          )}

          {/* Documents Table (Expanded Mode) */}
          {density === 'expanded' && documents && documents.length > 0 && (
            <Grid item xs={12}>
              <Typography variant="subtitle2" gutterBottom>
                Top Documents
              </Typography>
              <TableContainer component={Paper} variant="outlined">
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Document Name</TableCell>
                      <TableCell align="right">Chunks</TableCell>
                      <TableCell align="right">Size</TableCell>
                      <TableCell>Status</TableCell>
                      <TableCell>Chunking Strategy</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {documents.slice(0, 10).map((doc, index) => (
                      <TableRow key={index} hover>
                        <TableCell>
                          <Typography variant="body2" fontWeight="medium" noWrap sx={{ maxWidth: 250 }}>
                            {doc.document_name}
                          </Typography>
                        </TableCell>
                        <TableCell align="right">{formatNumber(doc.chunk_count)}</TableCell>
                        <TableCell align="right">{formatBytes(doc.size_bytes)}</TableCell>
                        <TableCell>
                          <GameChip
                            label={doc.processing_status}
                            size="small"
                            color={doc.processing_status === 'processed' ? 'success' : doc.processing_status === 'failed' ? 'error' : 'warning'}
                            variant="outlined"
                          />
                        </TableCell>
                        <TableCell sx={{ textTransform: 'capitalize' }}>
                          {doc?.chunking_strategy?.replace('_', ' ') ?? 'N/A'}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
            </Grid>
          )}
        </Grid>
      </CardContent>
    </Card>
  )
}

export default RagAnalyticsPanel

