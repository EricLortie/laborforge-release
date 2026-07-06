import React, { useEffect, useMemo, useState } from 'react'
import Article from '@mui/icons-material/Article'
import CloseIcon from '@mui/icons-material/Close'
import CodeIcon from '@mui/icons-material/Code'
import Delete from '@mui/icons-material/Delete'
import DeleteForever from '@mui/icons-material/DeleteForever'
import DownloadIcon from '@mui/icons-material/Download'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import ImageIcon from '@mui/icons-material/Image'
import OpenInNew from '@mui/icons-material/OpenInNew'
import PdfIcon from '@mui/icons-material/PictureAsPdf'
import Refresh from '@mui/icons-material/Refresh'
import Storage from '@mui/icons-material/Storage'
import TextIcon from '@mui/icons-material/TextSnippet'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  Grid,
  IconButton,
  Paper,
  TextField,
  Typography
} from '@mui/material'
import ReactMarkdown from 'react-markdown'
import { useNavigate } from 'react-router-dom'
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter'
import { oneDark } from 'react-syntax-highlighter/dist/esm/styles/prism'
import remarkGfm from 'remark-gfm'
import { api } from '../api'
import { formatDate, formatFileSize, formatTime } from '../utils/fileUtils'
import { buildPublicDiscoverContentPath } from '../utils/publicDiscoverLinks'
import { ResponsiveImage } from './common/ResponsiveImage'
import DocumentSummarizationButton from './DocumentSummarizationButton'
import { SeoOverridesPanel } from './seo/SeoOverridesPanel'
import { GameAccordion, GameChip, GameDialog, GameTooltip } from './game'

export interface DocumentDetailsDialogProps {
  open: boolean;
  onClose: () => void;
  ecosystemSlug?: string;
  document: {
    id: number;
    filename: string;
    title?: string;
    author?: string;
    category?: string;
    slug?: string;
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
    // Additional metadata
    source_url?: string;
    tags?: string[];
    hero_image_url?: string | null;
    // Summary data
    summary?: {
      id: number;
      title: string;
      summary: string;
      sentiment?: string;
      status?: string;
      key_points?: string[];
    } | null;
  };
  viewMode?: 'content' | 'vector-db';
  onProcessForVector?: (document: any) => void;
  onDownload?: (document: any) => void;
  onDelete?: (document: any) => void;
  onDeleteComplete?: (document: any) => void;
  onReprocess?: (document: any) => void;
  onViewChunks?: (document: any) => void;
}

export default function DocumentDetailsDialog({
  open,
  onClose,
  document,
  ecosystemSlug,
  viewMode = 'content',
  onProcessForVector,
  onDownload,
  onDelete,
  onDeleteComplete,
  onReprocess,
  onViewChunks
}: DocumentDetailsDialogProps) {
  const isVectorDocument = viewMode === 'vector-db';
  const hasVectorData = document.vector_processing_status === 'completed' || isVectorDocument;
  const navigate = useNavigate();

  const publicPath = useMemo(() => {
    if (!ecosystemSlug) return null;
    return buildPublicDiscoverContentPath(ecosystemSlug, document.category, {
      contentSlug: document.slug || undefined,
      contentId: document.slug ? undefined : document.id,
    });
  }, [document.category, document.id, document.slug, ecosystemSlug]);

  // Content preview (admin/authenticated) using /api/content/{id}/view
  const [rawContent, setRawContent] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const fileType = useMemo(() => {
    const name = document.filename || '';
    const ext = name.includes('.') ? name.split('.').pop()!.toLowerCase() : '';
    return ext || '';
  }, [document.filename]);

  const viewUrl = useMemo(() => `/api/content/${document.id}/view`, [document.id]);
  const downloadUrl = useMemo(() => `/api/content/${document.id}/download`, [document.id]);

  const isTextType = useMemo(() => ['md', 'txt', 'html', 'htm', 'json', 'csv'].includes(fileType), [fileType]);
  const isImageType = useMemo(() => ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(fileType), [fileType]);

  const isPublicReadySummary = useMemo(() => {
    const status = document.summary?.status;
    if (!document.summary) return false;
    if (!status) return true; // legacy summaries without status
    return !['draft', 'archived'].includes(status);
  }, [document.summary]);

  // Hero image (presentation metadata)
  const [heroImageUrl, setHeroImageUrl] = useState<string | null>(document.hero_image_url ?? null);
  const [heroImageUrlInput, setHeroImageUrlInput] = useState<string>(document.hero_image_url ?? '');
  const [heroLoading, setHeroLoading] = useState(false);
  const [heroSaving, setHeroSaving] = useState(false);
  const [heroUploading, setHeroUploading] = useState(false);
  const [heroError, setHeroError] = useState<string | null>(null);

  useEffect(() => {
    // Reset local hero state when switching documents
    setHeroImageUrl(document.hero_image_url ?? null);
    setHeroImageUrlInput(document.hero_image_url ?? '');
  }, [document.id, document.hero_image_url]);

  useEffect(() => {
    if (!open) return;
    if (viewMode !== 'content') return;
    setHeroError(null);
    setHeroLoading(true);
    api.get(`/api/content/${document.id}/hero-image`)
      .then((resp) => {
        const url = resp?.data?.hero_image_url ?? null;
        setHeroImageUrl(url);
        setHeroImageUrlInput(url ?? '');
      })
      .catch((err) => setHeroError(err?.response?.data?.detail || err?.message || 'Failed to load hero image'))
      .finally(() => setHeroLoading(false));
  }, [open, viewMode, document.id]);

  useEffect(() => {
    if (!open) return;
    if (viewMode !== 'content') return;

    setRawContent(null);
    setPreviewError(null);

    if (!isTextType) return;

    setPreviewLoading(true);
    api.get(viewUrl, { responseType: 'text' })
      .then((resp) => setRawContent(resp.data))
      .catch((err) => setPreviewError(err?.message || 'Failed to load content preview'))
      .finally(() => setPreviewLoading(false));
  }, [open, viewMode, isTextType, viewUrl]);

  const renderPreview = () => {
    if (viewMode !== 'content') return null;

    // PDF
    if (fileType === 'pdf') {
      return (
        <Box sx={{ width: '100%', height: '70vh', minHeight: 520 }}>
          <iframe
            src={viewUrl}
            width="100%"
            height="100%"
            style={{ border: 'none', borderRadius: 8 }}
            title={document.filename}
          />
        </Box>
      );
    }

    // Images
    if (isImageType) {
      return (
        <Box sx={{ textAlign: 'center' }}>
          <ResponsiveImage
            src={viewUrl}
            alt={document.filename}
            defaultSize="full"
            boxProps={{
              sx: {
                maxWidth: '100%',
                maxHeight: '70vh',
                borderRadius: 1,
                boxShadow: '0 4px 20px rgba(0,0,0,0.3)',
              },
            }}
          />
        </Box>
      );
    }

    if (previewLoading) {
      return (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 3 }}>
          <CircularProgress />
        </Box>
      );
    }

    if (previewError) {
      return <Alert severity="error">{previewError}</Alert>;
    }

    if (!rawContent) {
      return (
        <Alert severity="info">
          No preview available for this file type. Use Download to view locally.
        </Alert>
      );
    }

    if (fileType === 'md') {
      return (
        <Paper sx={{ p: 2 }}>
          <Box sx={{
            '& pre': { borderRadius: 1, overflow: 'auto', bgcolor: '#1e1e1e' },
            '& code': { fontFamily: 'Fira Code, monospace', fontSize: '0.9em' },
            '& h1, & h2, & h3': { borderBottom: '1px solid', borderColor: 'divider', pb: 1, mt: 3 },
            '& h1:first-of-type': { mt: 0 },
          }}>
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                code({ inline, className, children, ...props }: any) {
                  const match = /language-(\w+)/.exec(className || '');
                  return !inline && match ? (
                    <SyntaxHighlighter
                      style={oneDark as any}
                      language={match[1]}
                      PreTag="div"
                      {...props}
                    >
                      {String(children).replace(/\n$/, '')}
                    </SyntaxHighlighter>
                  ) : (
                    <code className={className} {...props}>
                      {children}
                    </code>
                  );
                },
              }}
            >
              {rawContent}
            </ReactMarkdown>
          </Box>
        </Paper>
      );
    }

    if (fileType === 'json') {
      let formatted = rawContent;
      try {
        formatted = JSON.stringify(JSON.parse(rawContent), null, 2);
      } catch {
        // keep raw
      }
      return (
        <Paper sx={{ p: 2, bgcolor: '#0f172a' }}>
          <Typography component="pre" sx={{ m: 0, fontFamily: 'monospace', fontSize: '0.85rem', color: '#e2e8f0', whiteSpace: 'pre-wrap' }}>
            {formatted}
          </Typography>
        </Paper>
      );
    }

    return (
      <Paper sx={{ p: 2 }}>
        <Typography component="pre" sx={{ m: 0, fontFamily: 'monospace', fontSize: '0.85rem', whiteSpace: 'pre-wrap' }}>
          {rawContent}
        </Typography>
      </Paper>
    );
  };
  
  // Determine the processing status to display
  const processingStatus = isVectorDocument 
    ? document.processing_status 
    : document.vector_processing_status;
  
  // Get the appropriate status color
  const getStatusColor = (status: string) => {
    switch (status) {
      case 'completed': return 'success';
      case 'processing': case 'queued': return 'warning';
      case 'failed': return 'error';
      default: return 'default';
    }
  };
  
  // Determine if we should show agent information
  const shouldShowAgent = document.agent_name && document.agent_name !== 'Unknown';
  
  // Get collection information
  const collectionInfo = document.collection_name || 
    (document.vector_collection_id ? `Collection ${document.vector_collection_id}` : null);

  return (
    <GameDialog compat
      open={open}
      onClose={onClose}
      maxWidth="md"
      fullWidth
    >
      <DialogTitle>
        <Box display="flex" alignItems="center" justifyContent="space-between">
          <Typography variant="h6">
            {document.title || document.filename}
          </Typography>
          <IconButton onClick={onClose}>
            <CloseIcon />
          </IconButton>
        </Box>
      </DialogTitle>
      
      <DialogContent>
        {/* Basic Document Information */}
        <Box mb={3}>
          <Typography variant="h6" gutterBottom>
            Document Information
          </Typography>
          <Grid container spacing={2}>
            <Grid item xs={12} md={6}>
              <Typography variant="subtitle2" color="textSecondary">
                File ID
              </Typography>
              <Typography variant="body2">
                {document.id}
              </Typography>
            </Grid>
            
            <Grid item xs={12} md={6}>
              <Typography variant="subtitle2" color="textSecondary">
                File Size
              </Typography>
              <Typography variant="body2">
                {formatFileSize(document.file_size_bytes)}
              </Typography>
            </Grid>
            
            <Grid item xs={12} md={6}>
              <Typography variant="subtitle2" color="textSecondary">
                Uploaded
              </Typography>
              <Typography variant="body2">
                {formatDate(document.uploaded_at)}
              </Typography>
              <Typography variant="caption" color="textSecondary">
                {formatTime(document.uploaded_at)}
              </Typography>
            </Grid>
            
            {shouldShowAgent && (
              <Grid item xs={12} md={6}>
                <Typography variant="subtitle2" color="textSecondary">
                  Agent
                </Typography>
                <Typography variant="body2">
                  {document.agent_name}
                </Typography>
              </Grid>
            )}
            
            {document.author && (
              <Grid item xs={12} md={6}>
                <Typography variant="subtitle2" color="textSecondary">
                  Author
                </Typography>
                <Typography variant="body2">
                  {document.author}
                </Typography>
              </Grid>
            )}
            
            {document.source_url && (
              <Grid item xs={12}>
                <Typography variant="subtitle2" color="textSecondary">
                  Source URL
                </Typography>
                <Typography variant="body2">
                  {document.source_url}
                </Typography>
              </Grid>
            )}
            
            {document.tags && document.tags.length > 0 && (
              <Grid item xs={12}>
                <Typography variant="subtitle2" color="textSecondary" gutterBottom>
                  Tags
                </Typography>
                <Box display="flex" gap={1} flexWrap="wrap">
                  {document.tags.map((tag, index) => (
                    <GameChip key={index} label={tag} size="small" variant="outlined" />
                  ))}
                </Box>
              </Grid>
            )}
          </Grid>
        </Box>
        
        {/* Summary Section */}
        {document.summary && (
          <>
            <Divider sx={{ my: 3 }} />
            <Box mb={3}>
              <Typography variant="h6" gutterBottom>
                Summary
              </Typography>
              <Box 
                sx={{ 
                  p: 2, 
                  bgcolor: 'action.hover', 
                  borderRadius: 1, 
                  borderLeft: 3, 
                  borderColor: 'primary.main' 
                }}
              >
                <Typography variant="subtitle1" fontWeight="bold" color="primary" gutterBottom>
                  {document.summary.title}
                </Typography>
                <Typography variant="body2" color="text.secondary" paragraph>
                  {document.summary.summary}
                </Typography>
                {document.summary.key_points && document.summary.key_points.length > 0 && (
                  <Box mt={1}>
                    <Typography variant="caption" fontWeight="bold" color="text.secondary" display="block" gutterBottom>
                      Key Points:
                    </Typography>
                    {document.summary.key_points.slice(0, 3).map((point, idx) => (
                      <Typography key={idx} variant="caption" color="text.secondary" display="block" sx={{ ml: 1 }}>
                        • {point}
                      </Typography>
                    ))}
                  </Box>
                )}
                {document.summary.sentiment && (
                  <Box mt={1}>
                    <GameChip 
                      label={document.summary.sentiment} 
                      size="small" 
                      variant="outlined"
                      sx={{ mt: 1 }}
                    />
                  </Box>
                )}
              </Box>
            </Box>
          </>
        )}

        {/* Hero Image (for public cards/readers) */}
        {viewMode === 'content' && (
          <>
            <Divider sx={{ my: 3 }} />
            <Box mb={3}>
              <Typography variant="h6" gutterBottom>
                Hero Image
              </Typography>

              {heroError && <Alert severity="error" sx={{ mb: 2 }}>{heroError}</Alert>}
              {heroLoading && (
                <Box sx={{ display: 'flex', justifyContent: 'center', py: 2 }}>
                  <CircularProgress size={20} />
                </Box>
              )}

              {heroImageUrl ? (
                <Box sx={{ mb: 2 }}>
                  <ResponsiveImage
                    src={heroImageUrl}
                    alt="Hero"
                    defaultSize="medium"
                    srcSetSizes={['small', 'medium', 'large', 'xl']}
                    sizes="(max-width: 600px) 100vw, 800px"
                    boxProps={{
                      sx: {
                        width: '100%',
                        maxHeight: 260,
                        objectFit: 'cover',
                        borderRadius: 1,
                        border: 1,
                        borderColor: 'divider',
                        bgcolor: 'background.paper',
                        display: 'block',
                      },
                    }}
                    onError={(e: any) => {
                      // If it breaks, hide it and let user reset
                      try {
                        e.currentTarget.style.display = 'none'
                      } catch {}
                    }}
                  />
                </Box>
              ) : (
                <Alert severity="info" sx={{ mb: 2 }}>
                  No hero image set for this document.
                </Alert>
              )}

              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', alignItems: 'center' }}>
                <TextField
                  size="small"
                  label="Hero image URL"
                  value={heroImageUrlInput}
                  onChange={(e) => setHeroImageUrlInput(e.target.value)}
                  placeholder="https://... or /api/images/..."
                  sx={{ flex: 1, minWidth: 280 }}
                />
                <Button
                  variant="outlined"
                  disabled={heroSaving}
                  onClick={async () => {
                    setHeroError(null);
                    setHeroSaving(true);
                    try {
                      const resp = await api.put(`/api/content/${document.id}/hero-image`, {
                        hero_image_url: heroImageUrlInput,
                      });
                      const url = resp?.data?.hero_image_url ?? null;
                      setHeroImageUrl(url);
                      setHeroImageUrlInput(url ?? '');
                    } catch (err: any) {
                      setHeroError(err?.response?.data?.detail || err?.message || 'Failed to set hero image URL');
                    } finally {
                      setHeroSaving(false);
                    }
                  }}
                >
                  Save URL
                </Button>

                <Button
                  component="label"
                  variant="outlined"
                  disabled={heroUploading}
                >
                  Upload
                  <input
                    type="file"
                    accept="image/*"
                    hidden
                    onChange={async (e) => {
                      const f = e.target.files?.[0];
                      if (!f) return;
                      setHeroError(null);
                      setHeroUploading(true);
                      try {
                        const formData = new FormData();
                        formData.append('file', f);
                        const resp = await api.post(`/api/content/${document.id}/hero-image/upload`, formData, {
                          headers: { 'Content-Type': 'multipart/form-data' },
                        });
                        const url = resp?.data?.hero_image_url ?? null;
                        setHeroImageUrl(url);
                        setHeroImageUrlInput(url ?? '');
                      } catch (err: any) {
                        setHeroError(err?.response?.data?.detail || err?.message || 'Failed to upload hero image');
                      } finally {
                        setHeroUploading(false);
                        // allow re-uploading same file
                        try { (e.target as any).value = ''; } catch {}
                      }
                    }}
                  />
                </Button>

                <Button
                  color="error"
                  variant="outlined"
                  disabled={!heroImageUrl || heroSaving}
                  onClick={async () => {
                    setHeroError(null);
                    setHeroSaving(true);
                    try {
                      const resp = await api.delete(`/api/content/${document.id}/hero-image`);
                      const url = resp?.data?.hero_image_url ?? null;
                      setHeroImageUrl(url);
                      setHeroImageUrlInput(url ?? '');
                    } catch (err: any) {
                      setHeroError(err?.response?.data?.detail || err?.message || 'Failed to clear hero image');
                    } finally {
                      setHeroSaving(false);
                    }
                  }}
                >
                  Clear
                </Button>
              </Box>
            </Box>
          </>
        )}

        {/* Content Preview (authenticated admin view) */}
        {viewMode === 'content' && (
          <>
            <Divider sx={{ my: 3 }} />
            <Box mb={2}>
              <Typography variant="h6" gutterBottom>
                Content Preview
              </Typography>

              <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', mb: 1 }}>
                <GameChip
                  size="small"
                  variant="outlined"
                  icon={
                    fileType === 'pdf' ? <PdfIcon /> :
                    isImageType ? <ImageIcon /> :
                    isTextType ? (fileType === 'json' ? <CodeIcon /> : <TextIcon />) :
                    <Article />
                  }
                  label={fileType ? fileType.toUpperCase() : 'FILE'}
                />
                <Button
                  size="small"
                  variant="outlined"
                  startIcon={<DownloadIcon />}
                  onClick={() => {
                    if (onDownload) return onDownload(document);
                    window.open(downloadUrl, '_blank');
                  }}
                >
                  Download
                </Button>
              </Box>

              {renderPreview()}
            </Box>
          </>
        )}
        
        <Divider sx={{ my: 3 }} />
        
        {/* Vector Database Information */}
        <Box mb={3}>
          <Typography variant="h6" gutterBottom>
            Vector Database Information
          </Typography>
          
          {!hasVectorData ? (
            <Box p={2} bgcolor="action.hover" borderRadius={1}>
              <Typography variant="body2" color="textSecondary" gutterBottom>
                <strong>Status:</strong> Not yet processed for vector search
              </Typography>
              <Typography variant="body2" color="textSecondary">
                <strong>Note:</strong> This file is stored in basic content storage. To enable RAG capabilities, 
                it needs to be processed through the vector pipeline.
              </Typography>
            </Box>
          ) : document.vector_processing_status === 'queued' || document.vector_processing_status === 'processing' ? (
            <Box p={2} bgcolor="warning.light" borderRadius={1}>
              <Typography variant="body2" color="warning.contrastText" gutterBottom>
                <strong>Status:</strong> {document.vector_processing_status === 'queued' ? 'Queued for processing' : 'Currently processing'}
              </Typography>
              <Typography variant="body2" color="warning.contrastText">
                <strong>Note:</strong> This document is currently being processed for vector search. 
                Please wait for processing to complete before attempting to reprocess.
              </Typography>
            </Box>
          ) : (
            <Grid container spacing={2}>
              <Grid item xs={12} md={6}>
                <Typography variant="subtitle2" color="textSecondary">
                  Processing Status
                </Typography>
                <GameChip 
                  label={processingStatus || 'not_started'}
                  color={getStatusColor(processingStatus || 'not_started') as any}
                  size="small"
                />
              </Grid>
              
              {document.chunk_count && (
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" color="textSecondary">
                    Chunk Count
                  </Typography>
                  <Typography variant="body2">
                    {document.chunk_count.toLocaleString()}
                  </Typography>
                </Grid>
              )}
              
              {document.total_tokens && (
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" color="textSecondary">
                    Total Tokens
                  </Typography>
                  <Typography variant="body2">
                    {document.total_tokens.toLocaleString()}
                  </Typography>
                </Grid>
              )}
              
              {document.embedding_model_used && (
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" color="textSecondary">
                    Embedding Model
                  </Typography>
                  <Typography variant="body2">
                    {document.embedding_model_used}
                  </Typography>
                </Grid>
              )}
              
              {collectionInfo && (
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" color="textSecondary">
                    Collection
                  </Typography>
                  <Typography variant="body2">
                    {collectionInfo}
                  </Typography>
                </Grid>
              )}
              
              {document.embedding_dimension && (
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" color="textSecondary">
                    Vector Dimensions
                  </Typography>
                  <Typography variant="body2">
                    {document.embedding_dimension}d
                  </Typography>
                </Grid>
              )}
              
              {document.vector_processed_at && (
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" color="textSecondary">
                    Processed At
                  </Typography>
                  <Typography variant="body2">
                    {formatDate(document.vector_processed_at)}
                  </Typography>
                  <Typography variant="caption" color="textSecondary">
                    {formatTime(document.vector_processed_at)}
                  </Typography>
                </Grid>
              )}
              
              {document.vector_processing_error && (
                <Grid item xs={12}>
                  <Typography variant="subtitle2" color="textSecondary">
                    Processing Error
                  </Typography>
                  <Typography variant="body2" color="error.main">
                    {document.vector_processing_error}
                  </Typography>
                </Grid>
              )}
            </Grid>
          )}
        </Box>
        
        {/* Future Information Preview */}
        {!hasVectorData && (
          <Box mb={3}>
            <Typography variant="body2" gutterBottom>
              When processed for vector search, this would show:
            </Typography>
            <Box component="ul" mt={1} mb={2}>
              <Typography component="li">
                <strong>Chunk Count:</strong> Number of text chunks created for embedding
              </Typography>
              <Typography component="li">
                <strong>Total Tokens:</strong> Total token count across all chunks
              </Typography>
              <Typography component="li">
                <strong>Embedding Model:</strong> Model used to generate vectors
              </Typography>
              <Typography component="li">
                <strong>Processing Status:</strong> pending/processing/completed/failed
              </Typography>
              <Typography component="li">
                <strong>Collection:</strong> Vector collection it belongs to
              </Typography>
              <Typography component="li">
                <strong>Vector Dimensions:</strong> Size of embedding vectors
              </Typography>
            </Box>
          </Box>
        )}

        {viewMode === 'content' && publicPath && (
          <Box sx={{ mt: 2 }}>
            <GameAccordion compat>
              <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                <Typography sx={{ fontWeight: 700 }}>SEO Overrides (Public /discover)</Typography>
              </AccordionSummary>
              <AccordionDetails>
                <SeoOverridesPanel subjectType="content" subjectId={document.id} dense />
              </AccordionDetails>
            </GameAccordion>
          </Box>
        )}
      </DialogContent>
      
      <DialogActions>
        <Button onClick={onClose}>
          Close
        </Button>

        {viewMode === 'content' && publicPath && (
          <GameTooltip title={isPublicReadySummary ? "Open Public View" : "Public view is typically available after a published summary"}>
            {/* Tooltip needs a wrapper when the child can be disabled */}
            <Box>
              <Button
                startIcon={<OpenInNew />}
                onClick={() => navigate(publicPath)}
                variant="outlined"
                disabled={!isPublicReadySummary}
              >
                Open Public
              </Button>
            </Box>
          </GameTooltip>
        )}
        
        {/* Summarization Button - show when missing or draft */}
        {(!document.summary || document.summary.status === 'draft') && (
          <DocumentSummarizationButton 
            documentId={document.id}
            size="medium"
            variant="outlined"
            onSuccess={onClose}
          />
        )}
        
        {/* Action Buttons */}
        
        {/* Vector Processing Button - Only show if not already processed */}
        {viewMode === 'content' && onProcessForVector && 
         document.vector_processing_status !== 'completed' && (
          <Button 
            startIcon={<Storage />}
            onClick={() => onProcessForVector(document)}
            variant="contained"
            color="primary"
            disabled={
              document.vector_processing_status === 'queued' || 
              document.vector_processing_status === 'processing'
            }
            sx={{
              // Ensure proper contrast in dark mode
              color: 'white',
              '&:disabled': {
                color: 'text.disabled',
                backgroundColor: 'action.disabledBackground'
              }
            }}
          >
            {document.vector_processing_status === 'queued' ? 'Processing Queued...' :
             document.vector_processing_status === 'processing' ? 'Processing...' :
             document.vector_processing_status === 'failed' ? 'Retry Processing' :
             'Process for Vector Search'}
          </Button>
        )}
        
        {viewMode === 'vector-db' && onViewChunks && document.chunk_count && (
          <Button 
            startIcon={<Article />}
            onClick={() => onViewChunks(document)}
            variant="outlined"
          >
            View Chunks
          </Button>
        )}
        
        {/* Reprocessing is handled by the DocumentCard component - no duplicate button needed */}
        
        {onDelete && (
          <Button 
            startIcon={<Delete />}
            onClick={() => onDelete(document)}
            variant="outlined"
            color="error"
          >
            {viewMode === 'vector-db' ? 'Delete Vector Only' : 'Delete'}
          </Button>
        )}
        
        {viewMode === 'vector-db' && onDeleteComplete && (
          <Button 
            startIcon={<DeleteForever />}
            onClick={() => onDeleteComplete(document)}
            variant="contained"
            color="error"
          >
            Delete Everything
          </Button>
        )}
      </DialogActions>
    </GameDialog>
  );
} 