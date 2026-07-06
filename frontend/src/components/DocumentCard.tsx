import React from 'react'
import Article from '@mui/icons-material/Article'
import Delete from '@mui/icons-material/Delete'
import DeleteForever from '@mui/icons-material/DeleteForever'
import Download from '@mui/icons-material/Download'
import Refresh from '@mui/icons-material/Refresh'
import SmartToy from '@mui/icons-material/SmartToy'
import Storage from '@mui/icons-material/Storage'
import Visibility from '@mui/icons-material/Visibility'
import {
  Box,
  Card,
  CardActions,
  CardContent,
  Grid,
  IconButton,
  Typography
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import {
  formatDate,
  formatFileSize,
  formatTime,
  getFileIcon,
  getStatusColor
} from '../utils/fileUtils'
import { buildUrlFromReference } from '../utils/resourceUrls'
import type { ResourceReference } from '../utils/resourceUrls'
import {
  CardButtonLayout,
  CardChipList,
  CardHeader,
  CardMetricRow,
  CardSection,
  CardTextField
} from './card'
import { useEcosystem } from './EcosystemProvider'
import { ContentVectorProgressIndicator } from './ProgressIndicator'
import { GameChip, GameTooltip } from './game'

export interface DocumentCardProps {
  document: {
    id: number;
    filename: string;
    title?: string;
    author?: string;
    file_size_bytes: number;
    uploaded_at: string;
    agent_id?: number;
    agent_name?: string;
    // Vector processing fields
    vector_processing_status?: 'not_started' | 'pending' | 'queued' | 'processing' | 'completed' | 'failed';
    vector_document_id?: number;
    vector_collection_id?: number;
    vector_processed_at?: string;
    vector_processing_error?: string;
    // Vector document details (when available)
    chunk_count?: number;
    total_tokens?: number;
    embedding_model_used?: string;
    collection_name?: string;
    embedding_dimension?: number;
    processing_status?: string; // For vector-db documents
    rag_task_id?: number; // Added for precise task polling
    // Summary (from Summary system)
    summary?: {
      id: number;
      title: string;
      summary: string;
      sentiment?: string;
      status?: string;
      key_points?: string[];
    };
    resource_refs?: Record<string, any>;
  };
  viewMode?: 'content' | 'vector-db';
  onView?: (document: any) => void;
  onViewChunks?: (document: any) => void;
  onProcessForVector?: (document: any) => void;
  onDownload?: (document: any) => void;
  onDelete?: (document: any) => void;
  onDeleteComplete?: (document: any) => void;
  onReprocess?: (document: any) => void;
  showActions?: boolean;
  isReprocessing?: boolean;
  isDeletingComplete?: boolean;
}

export default function DocumentCard({
  document,
  viewMode = 'content',
  onView,
  onViewChunks,
  onProcessForVector,
  onDownload,
  onDelete,
  onDeleteComplete,
  onReprocess,
  showActions = true,
  isReprocessing = false,
  isDeletingComplete = false
}: DocumentCardProps) {
  const isVectorDocument = viewMode === 'vector-db';
  const hasVectorData = document.vector_processing_status === 'completed' || isVectorDocument;
  const { ecosystemSlug } = useEcosystem()

  const authoredByRef = React.useMemo(() => {
    if (!document.resource_refs) return null
    // backend provides resource_refs.created_by_agent
    const ref = (document.resource_refs as any)?.created_by_agent
    if (!ref) return null
    return {
      type: 'agent',
      id: ref.id,
      slug: ref.slug,
      displayName: ref.displayName || ref.display_name || 'Agent',
      summary: ref.summary,
      urlPath: ref.urlPath || ref.url_path,
    } as ResourceReference
  }, [document.resource_refs])
  
  // Determine the processing status to display
  const processingStatus = isVectorDocument 
    ? document.processing_status 
    : document.vector_processing_status;
  
  // Get the appropriate status color
  const statusColor = getStatusColor(processingStatus || 'not_started');
  
  // Determine if we should show agent information
  const shouldShowAgent = document.agent_name && document.agent_name !== 'Unknown';
  
  // Get collection information
  const collectionInfo = document.collection_name || 
    (document.vector_collection_id ? `Collection ${document.vector_collection_id}` : null);

  return (
    <Card
      sx={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        position: 'relative',
        cursor: 'pointer',
        '&:hover': {
          boxShadow: 3,
        },
        transition: 'box-shadow 0.2s ease',
        // Visual lock state during re-processing
        ...(isReprocessing && {
          opacity: 0.6,
          pointerEvents: 'none',
          position: 'relative',
          '&::before': {
            content: '""',
            position: 'absolute',
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.1)',
            zIndex: 1,
            borderRadius: '4px'
          }
        }),
        // Visual lock state during complete deletion
        ...(isDeletingComplete && {
          opacity: 0.6,
          pointerEvents: 'none',
          position: 'relative',
          '&::before': {
            content: '""',
            position: 'absolute',
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            backgroundColor: 'rgba(255, 0, 0, 0.1)',
            zIndex: 1,
            borderRadius: '4px'
          }
        })
      }}>
      {/* CSS Animations */}
      <style>
        {`
          @keyframes spin {
            from { transform: rotate(0deg); }
            to { transform: rotate(360deg); }
          }
          @keyframes pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.5; }
          }
        `}
      </style>
      <CardContent sx={{ flexGrow: 1, pb: 1 }}>
        {/* Header with status badges */}
        <CardHeader
          leadingIcon={getFileIcon(document.filename)}
          leftBadges={[
            {
              label: processingStatus || 'not_started',
              color: statusColor as any,
              variant: 'outlined' as const
            },
            ...(document.summary ? [{
              label: 'Summarized',
              color: 'success' as const,
              variant: 'outlined' as const,
              tooltip: document.summary.title
            }] : []),
            ...(isReprocessing ? [{
              label: 'Re-processing...',
              color: 'warning' as const,
              variant: 'outlined' as const,
              icon: <Refresh sx={{ fontSize: '1rem' }} />
            }] : []),
            ...(shouldShowAgent ? [{
              label: document.agent_name || '',
              color: 'primary' as const,
              variant: 'outlined' as const,
              icon: <SmartToy sx={{ fontSize: '1rem' }} />
            }] : [])
          ]}
          rightBadges={[]}
        />
        
        {/* Document Title */}
        <Typography variant="h6" component="h3" noWrap gutterBottom>
          {document.title || document.filename}
        </Typography>

        {/* Authorship */}
        {ecosystemSlug && authoredByRef?.slug && (
          <Box sx={{ mb: 1 }}>
            <GameChip
              size="small"
              variant="outlined"
              label={`Authored by ${authoredByRef.displayName}`}
              component={RouterLink as any}
              to={buildUrlFromReference(authoredByRef, ecosystemSlug)}
              clickable
              sx={{ maxWidth: '100%' }}
            />
          </Box>
        )}
        
        {/* Summary - If available */}
        {document.summary && (
          <Box 
            sx={{ 
              mb: 2, 
              p: 1.5, 
              bgcolor: 'action.hover', 
              borderRadius: 1, 
              borderLeft: 3, 
              borderColor: 'primary.main' 
            }}
          >
            <Typography variant="subtitle2" fontWeight="bold" color="text.primary" gutterBottom>
              {document.summary.title}
            </Typography>
            <Typography 
              variant="body2" 
              color="text.secondary" 
              sx={{ 
                display: '-webkit-box',
                WebkitLineClamp: 2,
                WebkitBoxOrient: 'vertical',
                overflow: 'hidden'
              }}
            >
              {document.summary.summary}
            </Typography>
            {document.summary.key_points && document.summary.key_points.length > 0 && (
              <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
                • {document.summary.key_points[0]}
              </Typography>
            )}
          </Box>
        )}
        
        {/* Collection and Model Info */}
        {(collectionInfo || document.embedding_model_used) && (
          <CardSection mb={2}>
            <Box display="flex" gap={1} flexWrap="wrap">
              {collectionInfo && (
                <GameChip 
                  label={collectionInfo}
                  size="small"
                  variant="outlined"
                  color={document.agent_id ? "primary" : "info"}
                />
              )}
              {document.embedding_model_used && (
                <GameChip 
                  label={document.embedding_model_used.replace('huggingface:', '')}
                  size="small"
                  variant="outlined"
                  color="secondary"
                />
              )}
            </Box>
          </CardSection>
        )}
        
        {/* Progress Indicator - Show only when actively processing (not completed) */}
        {(document.vector_processing_status === 'queued' || 
          document.vector_processing_status === 'processing') && (
          <Box mt={1} mb={2}>
            <ContentVectorProgressIndicator 
              contentId={document.id} 
              taskId={document.rag_task_id?.toString()}
              showDetails={true}
            />
          </Box>
        )}
        
        {/* File Details - 2x2 Grid Layout */}
        <Box sx={{ mb: 2 }}>
          <Grid container spacing={1}>
            {/* Row 1: Size | Uploaded */}
            <Grid item xs={6}>
              <Typography 
                variant="caption" 
                color="text.secondary" 
                display="block"
                sx={{ mb: 0.25 }}
              >
                Size
              </Typography>
              <Typography variant="body2" sx={{ fontWeight: 500 }}>
                {formatFileSize(document.file_size_bytes)}
              </Typography>
            </Grid>
            <Grid item xs={6}>
              <Typography 
                variant="caption" 
                color="text.secondary" 
                display="block"
                sx={{ mb: 0.25 }}
              >
                Uploaded
              </Typography>
              <Typography variant="body2" sx={{ fontWeight: 500 }}>
                {formatDate(document.uploaded_at)} {formatTime(document.uploaded_at)}
              </Typography>
            </Grid>
            {/* Row 2: Tokens | Chunks */}
            <Grid item xs={6}>
              <Typography 
                variant="caption" 
                color="text.secondary" 
                display="block"
                sx={{ mb: 0.25 }}
              >
                Tokens
              </Typography>
              <Typography 
                variant="body2" 
                sx={{ 
                  fontWeight: 500,
                  fontFamily: hasVectorData && document.total_tokens ? 'monospace' : 'inherit'
                }}
              >
                {hasVectorData && document.total_tokens 
                  ? (typeof document.total_tokens === 'number' ? document.total_tokens.toLocaleString() : document.total_tokens)
                  : '-'}
              </Typography>
            </Grid>
            <Grid item xs={6}>
              <Typography 
                variant="caption" 
                color="text.secondary" 
                display="block"
                sx={{ mb: 0.25 }}
              >
                Chunks
              </Typography>
              <Typography 
                variant="body2" 
                sx={{ 
                  fontWeight: 500,
                  fontFamily: document.chunk_count ? 'monospace' : 'inherit'
                }}
              >
                {document.chunk_count ? document.chunk_count.toLocaleString() : '-'}
              </Typography>
            </Grid>
          </Grid>
        </Box>
        
        {/* Processing Overlay */}
        {isReprocessing && (
          <Box
            sx={{
              position: 'absolute',
              top: 0,
              left: 0,
              right: 0,
              bottom: 0,
              backgroundColor: 'rgba(0, 0, 0, 0.7)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              zIndex: 2,
              borderRadius: '4px'
            }}
          >
            <Box
              sx={{
                textAlign: 'center',
                color: 'white'
              }}
            >
              <Refresh sx={{ fontSize: '2rem', mb: 1, animation: 'spin 2s linear infinite' }} />
              <Typography variant="body2" fontWeight="bold">
                Re-processing...
              </Typography>
              <Typography variant="caption">
                Please wait
              </Typography>
            </Box>
          </Box>
        )}

        {/* Complete Deletion Overlay */}
        {isDeletingComplete && (
          <Box
            sx={{
              position: 'absolute',
              top: 0,
              left: 0,
              right: 0,
              bottom: 0,
              backgroundColor: 'rgba(255, 0, 0, 0.8)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              zIndex: 2,
              borderRadius: '4px'
            }}
          >
            <Box
              sx={{
                textAlign: 'center',
                color: 'white'
              }}
            >
              <DeleteForever sx={{ fontSize: '2rem', mb: 1, animation: 'pulse 1s ease-in-out infinite' }} />
              <Typography variant="body2" fontWeight="bold">
                Deleting Everything...
              </Typography>
              <Typography variant="caption">
                Please wait
              </Typography>
            </Box>
          </Box>
        )}
      </CardContent>
      
      {/* Actions */}
      {showActions && (
        <CardActions sx={{ p: 2, pt: 0 }}>
          <CardButtonLayout
            squareButtons={true}
            spacing={1}
            buttons={[
              // Content view: Process for Vector
              ...(viewMode === 'content' && onProcessForVector ? [{
                label: 'Vectorize',
                icon: <Storage />,
                onClick: () => onProcessForVector(document),
                variant: 'outlined' as const,
                disabled: 
                  document.vector_processing_status === 'queued' || 
                  document.vector_processing_status === 'processing' || 
                  document.vector_processing_status === 'completed'
              }] : []),
              // Content view: Download
              ...(viewMode === 'content' && onDownload ? [{
                label: 'Download',
                icon: <Download />,
                onClick: () => onDownload(document),
                variant: 'outlined' as const
              }] : []),
              // Vector-db view: View Chunks
              ...(viewMode === 'vector-db' && onViewChunks ? [{
                label: 'View Chunks',
                icon: <Article />,
                onClick: () => onViewChunks(document),
                variant: 'outlined' as const,
                color: 'primary' as const
              }] : []),
              // View document (if available)
              ...(onView ? [{
                label: 'View',
                icon: <Visibility />,
                onClick: () => onView(document),
                variant: 'outlined' as const
              }] : []),
              // Delete
              ...(onDelete ? [{
                label: viewMode === 'vector-db' ? 'Del Vector' : 'Delete',
                icon: <Delete />,
                onClick: () => onDelete(document),
                variant: 'outlined' as const,
                color: 'error' as const
              }] : []),
              // Vector-db: Delete Everything
              ...(viewMode === 'vector-db' && onDeleteComplete ? [{
                label: 'Del All',
                icon: isDeletingComplete ? <Refresh /> : <DeleteForever />,
                onClick: () => onDeleteComplete(document),
                variant: 'outlined' as const,
                color: 'error' as const,
                disabled: isDeletingComplete,
                loading: isDeletingComplete
              }] : [])
            ]}
          />
        </CardActions>
      )}
    </Card>
  );
} 