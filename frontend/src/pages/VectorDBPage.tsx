import React, { useEffect, useMemo, useState } from 'react'
import Add from '@mui/icons-material/Add'
import Article from '@mui/icons-material/Article'
import Assessment from '@mui/icons-material/Assessment'
import CheckCircle from '@mui/icons-material/CheckCircle'
import Close from '@mui/icons-material/Close'
import Cloud from '@mui/icons-material/Cloud'
import CloudUpload from '@mui/icons-material/CloudUpload'
import Delete from '@mui/icons-material/Delete'
import DeleteForever from '@mui/icons-material/DeleteForever'
import Description from '@mui/icons-material/Description'
import Download from '@mui/icons-material/Download'
import Edit from '@mui/icons-material/Edit'
import EditIcon from '@mui/icons-material/Edit'
import Error from '@mui/icons-material/Error'
import ExpandMore from '@mui/icons-material/ExpandMore'
import Info from '@mui/icons-material/Info'
import Memory from '@mui/icons-material/Memory'
import NavigateBefore from '@mui/icons-material/NavigateBefore'
import NavigateNext from '@mui/icons-material/NavigateNext'
import Refresh from '@mui/icons-material/Refresh'
import Search from '@mui/icons-material/Search'
import Settings from '@mui/icons-material/Settings'
import SettingsIcon from '@mui/icons-material/Settings'
import Sort from '@mui/icons-material/Sort'
import Speed from '@mui/icons-material/Speed'
import Star from '@mui/icons-material/Star'
import Storage from '@mui/icons-material/Storage'
import TrendingDown from '@mui/icons-material/TrendingDown'
import TrendingUp from '@mui/icons-material/TrendingUp'
import ViewList from '@mui/icons-material/ViewList'
import ViewModule from '@mui/icons-material/ViewModule'
import Visibility from '@mui/icons-material/Visibility'
import {
  AccordionDetails,
  AccordionSummary,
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
  FormControlLabel,
  FormHelperText,
  Grid,
  IconButton,
  InputLabel,
  LinearProgress,
  List,
  ListItem,
  ListItemIcon,
  ListItemSecondaryAction,
  ListItemText,
  MenuItem,
  Paper,
  Select,
  Snackbar,
  Switch,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ConfiguredProvider,
  ProcessingStatus,
  VectorCollection,
  VectorProvider,
  vectorDbApi
} from '../api/vectorDb'
import { AuthenticatedSectionCard } from '../components/authenticated'
import { ProviderCard } from '../components/card/ProviderCard'
import { DiscoveryPageHeader, ViewModeToggle } from '../components/common'
import DataTable from '../components/DataTable'
import DocumentCard from '../components/DocumentCard'
import DocumentDetailsDialog from '../components/DocumentDetailsDialog'
import DocumentUploadDialog from '../components/DocumentUploadDialog'
import { useEcosystem } from '../components/EcosystemProvider'
import { LoadingIndicator } from '../components/loading'
import { useSession } from '../components/SessionManager'
import VectorSearchInterface from '../components/VectorSearchInterface'
import AnalyticsService from '../services/analyticsService'
import { formatDate } from '../utils/dateUtils'
import { formatFileSize, getFileIcon, getStatusColor } from '../utils/fileUtils'
import { GameAccordion, GameChip, GameDialog, GameTooltip } from '../components/game'

// Enhanced Document Management Component
interface EnhancedDocumentsTabProps {
  setSnackbar: (snackbar: {
    open: boolean;
    message: string;
    severity: 'success' | 'error' | 'info';
  }) => void;
}

function EnhancedDocumentsTab({ setSnackbar }: EnhancedDocumentsTabProps) {
  const { id: ecosystemId } = useEcosystem();
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid');
  const [uploadDialog, setUploadDialog] = useState(false);
  const [selectedCollection, setSelectedCollection] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedStatus, setSelectedStatus] = useState<string>('all');
  const [sortBy, setSortBy] = useState<string>('uploaded_at');
  const [sortDirection, setSortDirection] = useState<'asc' | 'desc'>('desc');
  const [selectedDocument, setSelectedDocument] = useState<any>(null);
  const [showDetailsDialog, setShowDetailsDialog] = useState(false);
  const [showChunksDialog, setShowChunksDialog] = useState(false);
  
  // Chunk viewer state
  const [chunksData, setChunksData] = useState<any>(null);
  const [currentChunkIndex, setCurrentChunkIndex] = useState(0);
  const [chunksLoading, setChunksLoading] = useState(false);
  const [chunkSearchQuery, setChunkSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<number[]>([]);
  const [currentSearchIndex, setCurrentSearchIndex] = useState(0);

  const queryClient = useQueryClient();

  // Fetch documents
  const { data: documentsData, isLoading: documentsLoading } = useQuery({
    queryKey: ['vector-documents', ecosystemId, selectedCollection, selectedStatus],
    queryFn: () => {
      const params = {
        collection_name: selectedCollection === 'all' ? undefined : selectedCollection,
        status: selectedStatus === 'all' ? undefined : selectedStatus
      };
      console.log('Fetching documents with params:', params);
      return vectorDbApi.getDocuments(params);
    },
    enabled: !!ecosystemId
  });

  // Debug logging for documents data
  useEffect(() => {
    if (documentsData) {
      console.log('Documents data received:', documentsData);
      console.log('Selected status:', selectedStatus);
      console.log('Total documents:', documentsData.documents?.length);
      
      // Log unique status values to help with debugging
      if (documentsData.documents) {
        const statuses = new Set();
        documentsData.documents.forEach((doc: any) => {
          if (doc.processing_status) statuses.add(doc.processing_status);
          if (doc.vector_processing_status) statuses.add(doc.vector_processing_status);
        });
        console.log('Available status values:', Array.from(statuses));
      }
    }
  }, [documentsData, selectedStatus]);

  // Fetch collections
  const { data: collectionsData, isLoading: collectionsLoading } = useQuery({
    queryKey: ['vector-collections', ecosystemId],
    queryFn: vectorDbApi.getCollections,
    enabled: !!ecosystemId
  });

  // Delete document mutation
  const deleteMutation = useMutation({
    mutationFn: (documentId: number) => vectorDbApi.deleteDocument(documentId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['vector-documents'] });
      queryClient.invalidateQueries({ queryKey: ['vector-collections'] });
    }
  });

  // Complete deletion mutation (deletes document AND original content)
  const deleteCompleteMutation = useMutation({
    mutationFn: (documentId: number) => vectorDbApi.deleteDocumentComplete(documentId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['vector-documents'] });
      queryClient.invalidateQueries({ queryKey: ['vector-collections'] });
      setSnackbar({
        open: true,
        message: 'Document and original content completely deleted',
        severity: 'success'
      });
    },
    onError: (error: any) => {
      setSnackbar({
        open: true,
        message: `Failed to delete document completely: ${error.message}`,
        severity: 'error'
      });
    }
  });

  // Reprocess document mutation
  const reprocessMutation = useMutation({
    mutationFn: (documentId: number) => vectorDbApi.reprocessDocument(documentId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['vector-documents'] });
      setSnackbar({
        open: true,
        message: 'Document re-processing started successfully',
        severity: 'success'
      });
    },
    onError: (error: any) => {
      setSnackbar({
        open: true,
        message: `Failed to start re-processing: ${error.message}`,
        severity: 'error'
      });
    }
  });

  // Filter and sort documents
  const filteredDocuments = useMemo(() => {
    if (!documentsData?.documents) return [];
    
    let filtered = documentsData.documents.filter((doc: any) => {
      // Search query filtering
      const matchesSearch = searchQuery === '' || 
        doc.filename.toLowerCase().includes(searchQuery.toLowerCase()) ||
        (doc.title && doc.title.toLowerCase().includes(searchQuery.toLowerCase())) ||
        (doc.author && doc.author.toLowerCase().includes(searchQuery.toLowerCase()));
      
      // Collection filtering
      const matchesCollection = selectedCollection === 'all' || 
        doc.collection_name === selectedCollection;
      
      return matchesSearch && matchesCollection;
    });
    
    // Sort
    filtered.sort((a: any, b: any) => {
      let aValue = a[sortBy];
      let bValue = b[sortBy];
      
      if (sortBy === 'uploaded_at') {
        aValue = new Date(aValue).getTime();
        bValue = new Date(bValue).getTime();
      }
      
      if (aValue < bValue) return sortDirection === 'asc' ? -1 : 1;
      if (aValue > bValue) return sortDirection === 'asc' ? 1 : -1;
      return 0;
    });
    
    return filtered;
  }, [documentsData?.documents, searchQuery, selectedCollection, sortBy, sortDirection]);

  const handleView = (document: any) => {
    setSelectedDocument(document);
    setShowDetailsDialog(true);
  };

  const handleViewChunks = async (document: any) => {
    setSelectedDocument(document);
    setShowChunksDialog(true);
    setChunksLoading(true);
    setCurrentChunkIndex(0);
    
    try {
      const chunks = await vectorDbApi.getDocumentChunks(document.id);
      setChunksData(chunks);
    } catch (error: any) {
      console.error('Failed to fetch chunks:', error);
      setSnackbar({
        open: true,
        message: 'Failed to fetch document chunks',
        severity: 'error'
      });
    } finally {
      setChunksLoading(false);
    }
  };

  const handleDelete = (document: any) => {
    const message = `Delete vector document "${document.filename}"?\n\nThis will:\n• Remove the document from vector search\n• Keep the original file in /content\n• Allow you to re-process it later\n\nThis is the SAFE option - your original file is preserved.`;
    
    if (confirm(message)) {
      deleteMutation.mutate(document.id);
    }
  };

  const handleDeleteComplete = (document: any) => {
    const message = `⚠️ COMPLETE DELETION: "${document.filename}"\n\nThis will:\n• Remove the document from vector search\n• DELETE the original file permanently\n• Cannot be undone\n\n⚠️ WARNING: This is PERMANENT and cannot be undone!`;
    
    if (confirm(message)) {
      deleteCompleteMutation.mutate(document.id);
    }
  };

  const handleReprocess = (document: any) => {
    if (confirm(`Re-process "${document.title || document.filename}"? This will regenerate embeddings with current settings.`)) {
      reprocessMutation.mutate(document.id);
    }
  };

  const handleUpload = () => {
    setUploadDialog(true);
  };

  const handleCloseDetails = () => {
    setShowDetailsDialog(false);
    setSelectedDocument(null);
  };

  const handleCloseChunks = () => {
    setShowChunksDialog(false);
    setSelectedDocument(null);
    setChunksData(null);
    setCurrentChunkIndex(0);
  };

  const handleNextChunk = () => {
    if (chunksData && currentChunkIndex < chunksData.chunks.length - 1) {
      setCurrentChunkIndex(currentChunkIndex + 1);
    }
  };

  const handlePrevChunk = () => {
    if (currentChunkIndex > 0) {
      setCurrentChunkIndex(currentChunkIndex - 1);
    }
  };

  const handleChunkIndexChange = (index: number) => {
    if (chunksData && index >= 0 && index < chunksData.chunks.length) {
      setCurrentChunkIndex(index);
    }
  };

  const handleChunkSearch = (query: string) => {
    setChunkSearchQuery(query);
    if (!query.trim() || !chunksData) {
      setSearchResults([]);
      setCurrentSearchIndex(0);
      return;
    }

    const results: number[] = [];
    chunksData.chunks.forEach((chunk: any, index: number) => {
      if (chunk.content.toLowerCase().includes(query.toLowerCase())) {
        results.push(index);
      }
    });
    
    setSearchResults(results);
    setCurrentSearchIndex(0);
    
    if (results.length > 0) {
      setCurrentChunkIndex(results[0]);
    }
  };

  const handleNextSearchResult = () => {
    if (searchResults.length > 0) {
      const nextIndex = (currentSearchIndex + 1) % searchResults.length;
      setCurrentSearchIndex(nextIndex);
      setCurrentChunkIndex(searchResults[nextIndex]);
    }
  };

  const handlePrevSearchResult = () => {
    if (searchResults.length > 0) {
      const prevIndex = currentSearchIndex === 0 ? searchResults.length - 1 : currentSearchIndex - 1;
      setCurrentSearchIndex(prevIndex);
      setCurrentChunkIndex(searchResults[prevIndex]);
    }
  };

  // Keyboard navigation
  React.useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!showChunksDialog || !chunksData) return;
      
      switch (event.key) {
        case 'ArrowLeft':
          event.preventDefault();
          if (event.ctrlKey && searchResults.length > 0) {
            handlePrevSearchResult();
          } else {
            handlePrevChunk();
          }
          break;
        case 'ArrowRight':
          event.preventDefault();
          if (event.ctrlKey && searchResults.length > 0) {
            handleNextSearchResult();
          } else {
            handleNextChunk();
          }
          break;
        case 'Home':
          event.preventDefault();
          setCurrentChunkIndex(0);
          break;
        case 'End':
          event.preventDefault();
          setCurrentChunkIndex(chunksData.chunks.length - 1);
          break;
        case 'f':
          if (event.ctrlKey) {
            event.preventDefault();
            // Focus search input
            const searchInput = document.querySelector('input[placeholder="Search within chunks..."]') as HTMLInputElement;
            if (searchInput) {
              searchInput.focus();
              searchInput.select();
            }
          }
          break;
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [showChunksDialog, chunksData, currentChunkIndex, searchResults]);

  // Fetch analytics data
  const { data: analyticsData, isLoading: analyticsLoading } = useQuery({
    queryKey: ['vector-analytics', ecosystemId],
    queryFn: AnalyticsService.getVectorDBAnalytics,
    enabled: !!ecosystemId
  });

  // Calculate stats from analytics data
  const stats = {
    total: analyticsData?.totalDocuments || 0,
    completed: analyticsData?.completedDocuments || 0,
    processing: analyticsData?.processingDocuments || 0,
    failed: analyticsData?.failedDocuments || 0
  };

  // Debug logging to understand the data
  console.log('VectorDBPage Debug - Analytics Data:', analyticsData);
  console.log('VectorDBPage Debug - Documents Data:', documentsData);
  console.log('VectorDBPage Debug - Calculated Stats:', stats);

  // Using imported formatFileSize utility

  // Using imported formatDate utility

  // Using imported getFileIcon utility

  // Using imported getStatusColor utility

  return (
    <Box>
      <DiscoveryPageHeader
        title="Document Management"
        description="Manage and organize your vectorized knowledge base."
        size="sm"
        marginBottom={3}
        actions={
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
            <Button
              variant="contained"
              startIcon={<CloudUpload />}
              onClick={handleUpload}
              size="large"
            >
              Upload Documents
            </Button>
            
            <Button
              variant="outlined"
              startIcon={<Refresh />}
              onClick={() => queryClient.invalidateQueries({ queryKey: ['vector-analytics'] })}
              disabled={analyticsLoading}
              size="large"
            >
              Refresh
            </Button>
          </Box>
        }
      />

      {/* Stats Cards */}
      <Grid container spacing={3} mb={3}>
        <Grid item xs={12} sm={6} md={3}>
          <Card>
            <CardContent>
              <Box display="flex" alignItems="center" justifyContent="space-between">
                <Box>
                  <Typography variant="h4">
                    {analyticsLoading ? <CircularProgress size={24} /> : stats.total}
                  </Typography>
                  <Typography variant="body2" color="textSecondary">Total Documents</Typography>
                </Box>
                <Storage color="primary" sx={{ fontSize: 40 }} />
              </Box>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card>
            <CardContent>
              <Box display="flex" alignItems="center" justifyContent="space-between">
                <Box>
                  <Typography variant="h4" color="success.main">
                    {analyticsLoading ? <CircularProgress size={24} /> : stats.completed}
                  </Typography>
                  <Typography variant="body2" color="textSecondary">
                    Processed
                  </Typography>
                </Box>
                <Article color="primary" sx={{ fontSize: 40 }} />
              </Box>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card>
            <CardContent>
              <Box display="flex" alignItems="center" justifyContent="space-between">
                <Box>
                  <Typography variant="h4" color="warning.main">
                    {analyticsLoading ? <CircularProgress size={24} /> : stats.processing}
                  </Typography>
                  <Typography variant="body2" color="textSecondary">Processing</Typography>
                </Box>
                <Refresh color="primary" sx={{ fontSize: 40 }} />
              </Box>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card>
            <CardContent>
              <Box display="flex" alignItems="center" justifyContent="space-between">
                <Box>
                  <Typography variant="h4" color="error.main">
                    {analyticsLoading ? <CircularProgress size={24} /> : stats.failed}
                  </Typography>
                  <Typography variant="body2" color="textSecondary">Failed</Typography>
                </Box>
                <Info color="primary" sx={{ fontSize: 40 }} />
              </Box>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* Additional Analytics Info */}
      {analyticsData && (
        <Grid container spacing={3} mb={3}>
          {/* Collection Overview & Analytics */}
          <Grid item xs={12}>
            <Card>
              <CardContent>
                <Typography variant="h6" gutterBottom>
                  Collection Overview & Analytics
                </Typography>
                
                <Grid container spacing={3} sx={{ mb: 2 }}>
                  <Grid item xs={3}>
                    <Box textAlign="center">
                      <Typography variant="h4" color="primary">
                        {analyticsData?.totalCollections || 0}
                      </Typography>
                      <Typography variant="body2" color="textSecondary">
                        Collections
                      </Typography>
                    </Box>
                  </Grid>
                  <Grid item xs={3}>
                    <Box textAlign="center">
                      <Typography variant="h4" color="primary">
                        {analyticsData?.totalChunks || 0}
                      </Typography>
                      <Typography variant="body2" color="textSecondary">
                        Total Chunks
                      </Typography>
                    </Box>
                  </Grid>
                  <Grid item xs={3}>
                    <Box textAlign="center">
                      <Typography variant="h4" color="primary">
                        {analyticsData?.totalTokens ? 
                          typeof analyticsData.totalTokens === 'number' ? 
                            analyticsData.totalTokens.toLocaleString() : 
                            analyticsData.totalTokens 
                          : 0}
                      </Typography>
                      <Typography variant="body2" color="textSecondary">
                        Total Tokens
                      </Typography>
                    </Box>
                  </Grid>
                  <Grid item xs={3}>
                    <Box textAlign="center">
                      <Typography variant="h4" color="primary">
                        {analyticsData?.averageChunkSize ? Math.round(analyticsData.averageChunkSize) : 0}
                      </Typography>
                      <Typography variant="body2" color="textSecondary">
                        Avg Chunk Size
                      </Typography>
                    </Box>
                  </Grid>
                </Grid>
              </CardContent>
            </Card>
          </Grid>
        </Grid>
      )}

      {/* Search and Filters */}
      <Box display="flex" gap={2} mb={3} flexWrap="wrap" alignItems="center">
        <TextField
          placeholder="Search documents..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          size="small"
          sx={{ minWidth: 300 }}
          InputProps={{
            startAdornment: <Search sx={{ mr: 1, color: 'text.secondary' }} />
          }}
        />
        
        <FormControl size="small" sx={{ minWidth: 150 }}>
          <InputLabel>Collection</InputLabel>
          <Select
            value={selectedCollection}
            onChange={(e) => setSelectedCollection(e.target.value)}
            label="Collection"
          >
            <MenuItem value="all">All Collections</MenuItem>
            {collectionsData?.collections?.map((collection: any) => (
              <MenuItem key={collection.collection_name} value={collection.collection_name}>
                {collection.collection_name}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
        
        <FormControl size="small" sx={{ minWidth: 150 }}>
          <InputLabel>Status</InputLabel>
          <Select
            value={selectedStatus}
            onChange={(e) => setSelectedStatus(e.target.value)}
            label="Status"
          >
            <MenuItem value="all">All Statuses</MenuItem>
            <MenuItem value="completed">Completed</MenuItem>
            <MenuItem value="processing">Processing</MenuItem>
            <MenuItem value="pending">Pending</MenuItem>
            <MenuItem value="queued">Queued</MenuItem>
            <MenuItem value="failed">Failed</MenuItem>
            <MenuItem value="uploaded">Uploaded</MenuItem>
            <MenuItem value="extracted">Extracted</MenuItem>
            <MenuItem value="vector_processed">Vector Processed</MenuItem>
          </Select>
        </FormControl>
        
        <FormControl size="small" sx={{ minWidth: 120 }}>
          <InputLabel>Sort By</InputLabel>
          <Select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
            label="Sort By"
          >
            <MenuItem value="uploaded_at">Upload Date</MenuItem>
            <MenuItem value="filename">Filename</MenuItem>
            <MenuItem value="title">Title</MenuItem>
            <MenuItem value="author">Author</MenuItem>
          </Select>
        </FormControl>
        
        <Button
          variant="outlined"
          onClick={() => setSortDirection(sortDirection === 'asc' ? 'desc' : 'asc')}
          startIcon={<Sort />}
        >
          {sortDirection === 'asc' ? 'Ascending' : 'Descending'}
        </Button>
        
        <Box sx={{ ml: 'auto', display: 'flex', gap: 1 }}>
          <GameTooltip title="Grid View">
            <IconButton
              onClick={() => setViewMode('grid')}
              color={viewMode === 'grid' ? 'primary' : 'default'}
            >
              <ViewModule />
            </IconButton>
          </GameTooltip>
          <GameTooltip title="List View">
            <IconButton
              onClick={() => setViewMode('list')}
              color={viewMode === 'list' ? 'primary' : 'default'}
            >
              <ViewList />
            </IconButton>
          </GameTooltip>
        </Box>
      </Box>

      {/* Filter Summary */}
      {(selectedCollection !== 'all' || selectedStatus !== 'all' || searchQuery) && (
        <Box mb={2} display="flex" justifyContent="space-between" alignItems="center">
          <Typography variant="body2" color="textSecondary">
            Showing {filteredDocuments.length} of {documentsData?.documents?.length || 0} documents
            {selectedCollection !== 'all' && ` • Collection: ${selectedCollection}`}
            {selectedStatus !== 'all' && ` • Status: ${selectedStatus}`}
            {searchQuery && ` • Search: "${searchQuery}"`}
          </Typography>
          
          <Button
            size="small"
            variant="outlined"
            onClick={() => {
              setSelectedCollection('all');
              setSelectedStatus('all');
              setSearchQuery('');
            }}
          >
            Clear Filters
          </Button>
        </Box>
      )}

      {/* Document List */}
      {/* Loading State */}
      {documentsLoading && (
        <Box py={4}>
          <LoadingIndicator variant="section" message="Loading documents..." />
        </Box>
      )}

      {/* Empty State */}
      {!documentsLoading && filteredDocuments.length === 0 ? (
        <Box textAlign="center" py={8}>
          <Storage sx={{ fontSize: 80, color: 'text.secondary', mb: 2 }} />
          <Typography variant="h6" color="textSecondary" gutterBottom>
            No documents found
          </Typography>
          <Typography variant="body2" color="textSecondary" mb={3}>
            {searchQuery || selectedCollection !== 'all' 
              ? 'Try adjusting your search or filters'
              : 'Upload your first document to get started'
            }
          </Typography>
          {!searchQuery && selectedCollection === 'all' && (
            <Button variant="contained" onClick={handleUpload}>
              Upload Documents
            </Button>
          )}
        </Box>
      ) : viewMode === 'grid' ? (
        <Grid container spacing={3}>
          {filteredDocuments.map((document: any) => (
            <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={document.id}>
              <DocumentCard
                document={document}
                viewMode="vector-db"
                onView={handleView}
                onViewChunks={handleViewChunks}
                onReprocess={handleReprocess}
                onDelete={handleDelete}
                onDeleteComplete={handleDeleteComplete}
                showActions={true}
                isReprocessing={reprocessMutation.isPending && reprocessMutation.variables === document.id}
                isDeletingComplete={deleteCompleteMutation.isPending && deleteCompleteMutation.variables === document.id}
              />
            </Grid>
          ))}
        </Grid>
      ) : (
        <DataTable 
          columns={[
            {
              field: 'filename',
              headerName: 'Filename',
              flex: 1.5,
              renderCell: ({ row }: any) => (
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
                  {getFileIcon(row.filename)}
                  <Typography variant="body2" noWrap title={row.filename}>{row.filename}</Typography>
                </Box>
              )
            },
            {
              field: 'title',
              headerName: 'Title',
              flex: 1.5,
              renderCell: ({ row }: any) => (
                <Typography variant="body2" noWrap title={row.title || 'N/A'}>{row.title || 'N/A'}</Typography>
              )
            },
            {
              field: 'summary',
              headerName: 'Summary',
              flex: 2,
              renderCell: ({ row }: any) => (
                row.summary ? (
                  <Box sx={{ minWidth: 0, overflow: 'hidden' }}>
                    <Typography variant="body2" fontWeight="bold" color="primary" noWrap title={row.summary.title}>
                      {row.summary.title}
                    </Typography>
                    <Typography 
                      variant="caption" 
                      color="text.secondary"
                      noWrap
                      component="div"
                      title={row.summary.summary}
                    >
                      {row.summary.summary}
                    </Typography>
                  </Box>
                ) : (
                  <Typography variant="caption" color="text.secondary" fontStyle="italic" noWrap>
                    No summary available
                  </Typography>
                )
              )
            },
            {
              field: 'author',
              headerName: 'Author',
              width: 100,
              renderCell: ({ row }: any) => (
                <Typography variant="body2" noWrap>{row.author || 'Unknown'}</Typography>
              )
            },
            {
              field: 'processing_status',
              headerName: 'Status',
              width: 90,
              renderCell: ({ row }: any) => (
                <GameChip 
                  label={row.processing_status}
                  color={getStatusColor(row.processing_status) as any}
                  size="small"
                />
              )
            },
            {
              field: 'chunk_count',
              headerName: 'Chunks',
              width: 70,
              renderCell: ({ row }: any) => (
                <Typography variant="body2">{row.chunk_count || 0}</Typography>
              )
            },
            {
              field: 'uploaded_at',
              headerName: 'Uploaded',
              width: 110,
              renderCell: ({ row }: any) => (
                <Typography variant="body2" noWrap>{formatDate(row.uploaded_at)}</Typography>
              )
            },
            {
              field: 'actions',
              headerName: 'Actions',
              width: 120,
              renderCell: ({ row }: any) => (
                <Box display="flex" gap={0.5}>
                  <GameTooltip title="View Details">
                    <IconButton size="small" onClick={() => handleView(row)}>
                      <Visibility fontSize="small" />
                    </IconButton>
                  </GameTooltip>
                  <GameTooltip title="View Chunks">
                    <IconButton size="small" onClick={() => handleViewChunks(row)}>
                      <Article fontSize="small" />
                    </IconButton>
                  </GameTooltip>
                  <GameTooltip title="Delete Vector">
                    <IconButton 
                      size="small" 
                      color="error"
                      onClick={() => handleDelete(row)}
                    >
                      <Delete fontSize="small" />
                    </IconButton>
                  </GameTooltip>
                </Box>
              )
            }
          ]} 
          rows={filteredDocuments} 
          autoHeight 
          sortField={sortBy}
          sortDirection={sortDirection}
          onSort={(field) => setSortBy(field)}
        />
      )}

      {/* Upload Dialog */}
      <DocumentUploadDialog
        open={uploadDialog}
        onClose={() => setUploadDialog(false)}
        collections={collectionsData?.collections.map(c => ({ name: c.name, description: c.description })) || []}
      />

      {/* Document Details Dialog */}
      {selectedDocument && (
        <DocumentDetailsDialog
          open={showDetailsDialog}
          onClose={handleCloseDetails}
          document={selectedDocument}
          viewMode="vector-db"
          onViewChunks={handleViewChunks}
          onReprocess={handleReprocess}
          onDelete={handleDelete}
          onDeleteComplete={handleDeleteComplete}
        />
      )}

      {/* Chunks Dialog */}
      {selectedDocument && (
        <GameDialog compat
          open={showChunksDialog}
          onClose={handleCloseChunks}
          maxWidth="lg"
          fullWidth
        >
          <DialogTitle>
            <Box display="flex" alignItems="center" justifyContent="space-between">
              <Typography variant="h6">
                Chunks for: {selectedDocument.title || selectedDocument.filename}
              </Typography>
              <IconButton onClick={handleCloseChunks}>
                <Close />
              </IconButton>
            </Box>
          </DialogTitle>
          <DialogContent>
            {chunksLoading ? (
              <Box display="flex" justifyContent="center" alignItems="center" minHeight="200px">
                <CircularProgress />
              </Box>
            ) : chunksData && chunksData.chunks.length > 0 ? (
              <>
                {/* Chunk Navigation */}
                <Box display="flex" alignItems="center" justifyContent="space-between" mb={2}>
                  <Box display="flex" alignItems="center" gap={1}>
                    <Button
                      variant="outlined"
                      size="small"
                      onClick={handlePrevChunk}
                      disabled={currentChunkIndex === 0}
                      startIcon={<NavigateBefore />}
                    >
                      Previous
                    </Button>
                    <Typography variant="body2">
                      Chunk {currentChunkIndex + 1} of {chunksData.chunks.length}
                    </Typography>
                    <Button
                      variant="outlined"
                      size="small"
                      onClick={handleNextChunk}
                      disabled={currentChunkIndex === chunksData.chunks.length - 1}
                      endIcon={<NavigateNext />}
                    >
                      Next
                    </Button>
                  </Box>
                  
                  {/* Chunk Type Badge */}
                  <GameChip
                    label={chunksData.chunks[currentChunkIndex]?.chunk_type || 'Unknown'}
                    size="small"
                    color="primary"
                    variant="outlined"
                  />
                </Box>

                {/* Quick Chunk Navigation */}
                <Box display="flex" alignItems="center" gap={2} mb={2}>
                  <Typography variant="body2" color="textSecondary">
                    Jump to chunk:
                  </Typography>
                  <FormControl size="small" sx={{ minWidth: 120 }}>
                    <Select
                      value={currentChunkIndex}
                      onChange={(e) => handleChunkIndexChange(Number(e.target.value))}
                      displayEmpty
                    >
                      {chunksData.chunks.map((chunk: any, index: number) => (
                        <MenuItem key={chunk.id || index} value={index}>
                          Chunk {index + 1} ({chunk.tokens_used || 0} tokens)
                        </MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                  
                  <GameTooltip title="Keyboard shortcuts: ←/→ arrows, Home/End keys, Ctrl+←/→ for search results, Ctrl+F to focus search">
                    <Info fontSize="small" color="action" />
                  </GameTooltip>
                </Box>

                {/* Chunk Search */}
                <Box display="flex" alignItems="center" gap={2} mb={2}>
                  <TextField
                    size="small"
                    placeholder="Search within chunks..."
                    value={chunkSearchQuery}
                    onChange={(e) => handleChunkSearch(e.target.value)}
                    sx={{ minWidth: 200 }}
                  />
                  {searchResults.length > 0 && (
                    <>
                      <Typography variant="body2" color="textSecondary">
                        {currentSearchIndex + 1} of {searchResults.length} results
                      </Typography>
                      <Button
                        size="small"
                        variant="outlined"
                        onClick={handlePrevSearchResult}
                        startIcon={<NavigateBefore />}
                      >
                        Prev
                      </Button>
                      <Button
                        size="small"
                        variant="outlined"
                        onClick={handleNextSearchResult}
                        endIcon={<NavigateNext />}
                      >
                        Next
                      </Button>
                    </>
                  )}
                </Box>

                {/* Chunk Content */}
                <Paper variant="outlined" sx={{ p: 2, mb: 2, minHeight: '200px', maxHeight: '400px', overflow: 'auto' }}>
                  <Typography variant="body1" component="pre" sx={{ 
                    whiteSpace: 'pre-wrap', 
                    wordBreak: 'break-word',
                    fontFamily: 'inherit',
                    margin: 0
                  }}>
                    {(() => {
                      const content = chunksData.chunks[currentChunkIndex]?.content || 'No content available';
                      if (chunkSearchQuery && searchResults.length > 0) {
                        // Highlight search terms
                        const regex = new RegExp(`(${chunkSearchQuery.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'gi');
                        const parts = content.split(regex);
                        return parts.map((part: string, index: number) => 
                          regex.test(part) ? (
                            <span key={index} style={{ backgroundColor: '#ffeb3b', fontWeight: 'bold' }}>
                              {part}
                            </span>
                          ) : part
                        );
                      }
                      return content;
                    })()}
                  </Typography>
                </Paper>

                {/* Chunk Metadata */}
                <Box display="flex" flexWrap="wrap" gap={2} mb={2}>
                  <Box>
                    <Typography variant="caption" color="textSecondary">Tokens Used</Typography>
                    <Typography variant="body2">
                      {chunksData.chunks[currentChunkIndex]?.tokens_used || 0}
                    </Typography>
                  </Box>
                  {chunksData.chunks[currentChunkIndex]?.start_token !== undefined && (
                    <Box>
                    <Typography variant="caption" color="textSecondary">Start Token</Typography>
                    <Typography variant="body2">
                      {chunksData.chunks[currentChunkIndex]?.start_token}
                    </Typography>
                  </Box>
                  )}
                  {chunksData.chunks[currentChunkIndex]?.end_token !== undefined && (
                    <Box>
                    <Typography variant="caption" color="textSecondary">End Token</Typography>
                    <Typography variant="body2">
                      {chunksData.chunks[currentChunkIndex]?.end_token}
                    </Typography>
                  </Box>
                  )}
                  {chunksData.chunks[currentChunkIndex]?.chunk_metadata && Object.keys(chunksData.chunks[currentChunkIndex].chunk_metadata).length > 0 && (
                    <Box>
                      <Typography variant="caption" color="textSecondary">Metadata</Typography>
                      <Typography variant="body2">
                        {JSON.stringify(chunksData.chunks[currentChunkIndex].chunk_metadata, null, 2)}
                      </Typography>
                    </Box>
                  )}
                </Box>

                {/* Document Summary */}
                <Box mt={2} p={2} bgcolor="action.hover" borderRadius={1}>
                  <Typography variant="body2">
                    <strong>Total Chunks:</strong> {chunksData.total_count || selectedDocument.chunk_count || 0}
                  </Typography>
                  <Typography variant="body2">
                    <strong>Total Tokens:</strong> {selectedDocument.total_tokens?.toLocaleString() || 0}
                  </Typography>
                  <Typography variant="body2">
                    <strong>Embedding Model:</strong> {selectedDocument.embedding_model_used || 'N/A'}
                  </Typography>
                </Box>
              </>
            ) : (
              <Box textAlign="center" py={4}>
                <Typography variant="body1" color="textSecondary">
                  No chunks found for this document
                </Typography>
              </Box>
            )}
          </DialogContent>
          <DialogActions>
            <Button onClick={handleCloseChunks}>Close</Button>
          </DialogActions>
        </GameDialog>
      )}
    </Box>
  );
}

interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
}

function TabPanel(props: TabPanelProps) {
  const { children, value, index, ...other } = props;

  return (
    <div
      role="tabpanel"
      hidden={value !== index}
      id={`vector-tabpanel-${index}`}
      aria-labelledby={`vector-tab-${index}`}
      {...other}
    >
      {value === index && <Box sx={{ py: 2 }}>{children}</Box>}
    </div>
  );
}

export default function VectorDBPage() {
  const [selectedProvider, setSelectedProvider] = useState<string>('');
  const [configDialog, setConfigDialog] = useState(false);
  const [uploadDialog, setUploadDialog] = useState(false);
  const [activeTab, setActiveTab] = useState(0); // Start with Documents tab
  const [providerConfig, setProviderConfig] = useState({
    chunk_size: 1000,
    chunk_overlap: 200,
    connection_config: {} as Record<string, any>,
    is_default: false,
    is_public: false
  });
  const [snackbar, setSnackbar] = useState<{
    open: boolean;
    message: string;
    severity: 'success' | 'error' | 'info';
  }>({
    open: false,
    message: '',
    severity: 'info'
  });

  const handleCloseSnackbar = () => {
    setSnackbar(prev => ({ ...prev, open: false }));
  };

  const queryClient = useQueryClient();

  // Query for configured providers
  const { data: configuredProviders, isLoading: loadingConfiguredProviders } = useQuery({
    queryKey: ['configured-providers'],
    queryFn: vectorDbApi.getConfiguredProviders,
  })

  // Query for available providers
  const { data: availableProviders, isLoading: loadingAvailableProviders } = useQuery({
    queryKey: ['available-providers'],
    queryFn: vectorDbApi.getAvailableProviders,
  })

  // Query for collections
  const { data: collectionsData, isLoading: loadingCollections } = useQuery({
    queryKey: ['collections'],
    queryFn: vectorDbApi.getCollections,
  })

  // Fetch health status
  const { data: healthData, isLoading: loadingHealth } = useQuery({
    queryKey: ['vector-health'],
    queryFn: vectorDbApi.getHealth,
  })

  // Fetch processing status
  const { data: processingStatus, isLoading: processingLoading } = useQuery({
    queryKey: ['processing-status'],
    queryFn: vectorDbApi.getProcessingStatus
  });

  const ecosystem = useEcosystem();
  const loadingEcosystem = ecosystem.loading;

  // Configure provider mutation
  const configureMutation = useMutation({
    mutationFn: vectorDbApi.configureProvider,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['configured-providers'] });
      setConfigDialog(false);
    }
  });

  const handleProviderSelect = (provider: VectorProvider) => {
    setSelectedProvider(provider.name);
    setConfigDialog(true);
  };

  // Provider management handlers
  const handleSetDefault = async (providerId: number) => {
    try {
      const result = await vectorDbApi.setProviderAsDefault(providerId);
      if (result.success) {
        queryClient.invalidateQueries({ queryKey: ['configured-providers'] });
        // TODO: Add toast notification for success
        console.log('Success:', result.message);
      }
    } catch (error) {
      console.error('Failed to set provider as default:', error);
      // TODO: Add toast notification for error
    }
  };

  const handleToggleActive = async (providerId: number) => {
    try {
      console.log('Toggling active status for provider:', providerId);
      const result = await vectorDbApi.toggleProviderActive(providerId);
      console.log('Toggle result:', result);
      if (result.success) {
        queryClient.invalidateQueries({ queryKey: ['configured-providers'] });
        // TODO: Add toast notification for success
        console.log('Success:', result.message);
      } else {
        console.error('Toggle failed:', result.message);
      }
    } catch (error) {
      console.error('Failed to toggle provider active status:', error);
      // TODO: Add toast notification for error
    }
  };

  const handleTogglePublic = async (providerId: number) => {
    try {
      console.log('Toggling public status for provider:', providerId);
      const result = await vectorDbApi.toggleProviderPublic(providerId);
      console.log('Toggle public result:', result);
      if (result.success) {
        queryClient.invalidateQueries({ queryKey: ['configured-providers'] });
        // TODO: Add toast notification for success
        console.log('Success:', result.message);
      } else {
        console.error('Toggle public failed:', result.message);
      }
    } catch (error) {
      console.error('Failed to toggle provider public status:', error);
      // TODO: Add toast notification for error
    }
  };

  const handleEditProvider = (provider: any) => {
    // Pre-populate the configuration dialog with existing provider data
    setSelectedProvider(provider.provider_name);
    
    setProviderConfig({
      chunk_size: provider.chunk_size || 1000,
      chunk_overlap: provider.chunk_overlap || 200,
      connection_config: provider.connection_config || {},
      is_default: provider.is_default || false,
      is_public: provider.is_public || false
    });
    
    setConfigDialog(true);
  };

  const handleDeleteProvider = async (providerId: number) => {
    if (window.confirm('Are you sure you want to delete this provider?')) {
      try {
        await vectorDbApi.deleteProvider(providerId);
        queryClient.invalidateQueries({ queryKey: ['configured-providers'] });
        // Show success message
      } catch (error) {
        console.error('Failed to delete provider:', error);
        // Show error message
      }
    }
  };

  const getProviderStatus = (providerName: string) => {
    if (!healthData?.providers) return 'unknown';
    const provider = healthData.providers[providerName];
    return provider?.status || 'unknown';
  };

  // Using imported utilities instead of local functions

  return (
    <Box sx={{ p: 3 }}>
      {/* CSS Animation for spinning refresh icon */}
      <style>
        {`
          @keyframes spin {
            from { transform: rotate(0deg); }
            to { transform: rotate(360deg); }
          }
        `}
      </style>
      <DiscoveryPageHeader
        title="Vector Database Management"
        description="Manage documents, search, collections, and provider configuration for the ecosystem vector database."
        size="md"
        marginBottom={2}
      />

      {/* Main Content Tabs */}
      <AuthenticatedSectionCard
        title="Vector Database Views"
        description="Switch between document management, search, collections, and provider configuration."
      >
        <Tabs
          value={activeTab}
          onChange={(_, newValue) => setActiveTab(newValue)}
          aria-label="vector database tabs"
        >
          <Tab label="Documents" />
          <Tab label="Search" />
          <Tab label="Collections" />
          <Tab label="Providers" />
        </Tabs>

        {/* Documents Tab */}
        <TabPanel value={activeTab} index={0}>
          <Box sx={{ p: 3 }}>
            <EnhancedDocumentsTab setSnackbar={setSnackbar} />
          </Box>
        </TabPanel>

        {/* Search Tab */}
        <TabPanel value={activeTab} index={1}>
          <Box sx={{ p: 3 }}>
            <VectorSearchInterface 
              collections={collectionsData?.collections.map(c => ({ name: c.name, description: c.description })) || []}
            />
          </Box>
        </TabPanel>

        {/* Collections Tab */}
        <TabPanel value={activeTab} index={2}>
          <Box sx={{ p: 3 }}>
            <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
              <Typography variant="h6">Collections</Typography>
              <Button
                variant="outlined"
                startIcon={<Refresh />}
                onClick={() => {
                  // Refresh all collection statistics
                  if (collectionsData?.collections) {
                    collectionsData.collections.forEach((collection: any) => {
                      vectorDbApi.refreshCollectionStatistics(collection.id);
                    });
                  }
                  // Refetch collections data
                  queryClient.invalidateQueries({ queryKey: ['collections'] });
                }}
                disabled={loadingCollections}
              >
                Refresh Statistics
              </Button>
            </Box>
            
            {/* Automatic Collection Management Information */}
            <Box mb={4}>
              <Box display="flex" alignItems="center" gap={1} mb={2}>
                <Info color="primary" />
                <Typography variant="h6">Automatic Collection Management</Typography>
              </Box>
              <Typography variant="body1" color="textSecondary" paragraph>
                Collections are automatically created when you upload documents with different embedding models. 
                Each collection is optimized for its specific model's embedding dimensions. You don't need to manually 
                create collections. The system will create them automatically based on the embedding model used for each document.
              </Typography>
            </Box>

            {/* How Collections Work */}
            <Box mb={4}>
              <Typography variant="h6" gutterBottom>How Collections Work</Typography>
              <Typography variant="body1" color="textSecondary" paragraph>
                Vector collections are automatically managed containers that store document embeddings. 
                Each collection is optimized for a specific embedding model and dimension.
              </Typography>
              
              <Grid container spacing={3} mb={3}>
                <Grid item xs={12} md={4}>
                  <Card>
                    <CardContent>
                      <Typography variant="h6" gutterBottom>Automatic Creation</Typography>
                      <Typography variant="body2" color="textSecondary">
                        Collections are created automatically when you upload documents with new embedding models. 
                        No manual configuration needed.
                      </Typography>
                    </CardContent>
                  </Card>
                </Grid>
                <Grid item xs={12} md={4}>
                  <Card>
                    <CardContent>
                      <Typography variant="h6" gutterBottom>Dimension Optimization</Typography>
                      <Typography variant="body2" color="textSecondary">
                        Each collection is optimized for its model's embedding dimensions, ensuring optimal 
                        performance and storage efficiency.
                      </Typography>
                    </CardContent>
                  </Card>
                </Grid>
                <Grid item xs={12} md={4}>
                  <Card>
                    <CardContent>
                      <Typography variant="h6" gutterBottom>Ecosystem Isolation</Typography>
                      <Typography variant="body2" color="textSecondary">
                        Collections are isolated per ecosystem, providing secure separation between 
                        different user environments.
                      </Typography>
                    </CardContent>
                  </Card>
                </Grid>
              </Grid>
            </Box>

            {/* Collections List */}
            {loadingCollections ? (
              <Box py={4}>
                <LoadingIndicator variant="section" message="Loading collections..." />
              </Box>
            ) : collectionsData?.collections?.length === 0 ? (
              <Box textAlign="center" py={8}>
                <Storage sx={{ fontSize: 80, color: 'text.secondary', mb: 2 }} />
                <Typography variant="h6" color="textSecondary" gutterBottom>
                  No collections found
                </Typography>
                <Typography variant="body2" color="textSecondary">
                  Collections will be created automatically when you upload your first document.
                </Typography>
              </Box>
            ) : (
              <Grid container spacing={3}>
                {collectionsData?.collections?.map((collection: any) => (
                  <Grid item xs={12} md={6} lg={4} key={collection.id}>
                    <Card>
                      <CardContent>
                        <Box display="flex" alignItems="center" justifyContent="space-between" mb={1}>
                          <Typography variant="h6">{collection.name}</Typography>
                          <GameChip 
                            label={`${collection.document_count || 0} docs`}
                            size="small"
                            color="primary"
                          />
                        </Box>
                        
                        {collection.description && (
                          <Typography variant="body2" color="textSecondary" mb={2}>
                            {collection.description}
                          </Typography>
                        )}
                        
                        {/* Show auto-creation status */}
                        {collection.auto_created && (
                          <GameChip 
                            label="Auto-created"
                            size="small"
                            color="success"
                            variant="outlined"
                            sx={{ mb: 1 }}
                          />
                        )}
                        
                        {/* Show model information */}
                        {collection.created_for_model && (
                          <Typography variant="caption" color="textSecondary" display="block" mb={1}>
                            Model: {collection.created_for_model}
                          </Typography>
                        )}
                        
                        {/* Show provider information */}
                        {collection.created_for_provider && (
                          <Typography variant="caption" color="textSecondary" display="block" mb={1}>
                            Provider: {collection.created_for_provider}
                          </Typography>
                        )}
                        
                        {/* Show creation metadata if available */}
                        {collection.collection_metadata && collection.collection_metadata.created_at && (
                          <Typography variant="caption" color="textSecondary" display="block" mb={1}>
                            Created: {new Date(collection.collection_metadata.created_at).toLocaleDateString()}
                          </Typography>
                        )}
                        
                        <Box display="flex" gap={1} flexWrap="wrap">
                          <GameChip 
                            label={`${collection.embedding_dimension || 'Unknown'}d vectors`}
                            size="small"
                            variant="outlined"
                          />
                          <GameChip 
                            label={`${(collection.total_tokens || 0).toLocaleString()} tokens`}
                            size="small"
                            variant="outlined"
                          />
                          <GameChip 
                            label={formatFileSize(collection.storage_size_bytes || 0)}
                            size="small"
                            variant="outlined"
                          />
                        </Box>
                      </CardContent>
                    </Card>
                  </Grid>
                ))}
              </Grid>
            )}
          </Box>
        </TabPanel>

        {/* Providers Tab */}
        <TabPanel value={activeTab} index={3}>
          <Box sx={{ p: 3 }}>
            <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
              <Typography variant="h6">Vector Providers</Typography>
              <Button
                variant="contained"
                startIcon={<Add />}
                onClick={() => setConfigDialog(true)}
              >
                Add Provider
              </Button>
            </Box>
          
            {/* Ecosystem Default Explanation */}
            <Alert severity="info" sx={{ mb: 3 }}>
              <Typography variant="body2">
                <strong>Ecosystem Default Embedding Model:</strong> {ecosystem?.default_embedding_model || 'Not configured'} 
                <br />
                <Typography variant="caption" component="span">
                  All vector DB providers use this ecosystem default embedding model. Configure it in{' '}
                  <strong>Settings → Model Configuration → Embedding</strong> to ensure consistency across all 
                  vector operations and simplify provider management.
                </Typography>
              </Typography>
            </Alert>
            
            <Typography variant="h6" gutterBottom>
              Configured Providers
            </Typography>
            
            {loadingConfiguredProviders ? (
              <LinearProgress />
            ) : configuredProviders?.providers ? (
              <Grid container spacing={2} sx={{ mb: 4 }}>
                {configuredProviders.providers.map((provider) => {
                  const infoFields = [
                    {
                      label: 'Embedding Model',
                      value: provider.embedding_model || 'Using ecosystem default'
                    },
                    {
                      label: 'Chunk Size',
                      value: `${provider.chunk_size || 1000} tokens`
                    },
                    {
                      label: 'Chunk Overlap',
                      value: `${provider.chunk_overlap || 200} tokens`
                    }
                  ];

                  const actions = [
                    {
                      label: 'Edit',
                      icon: <EditIcon />,
                      onClick: () => handleEditProvider(provider),
                      variant: 'outlined' as const
                    },
                    {
                      label: provider.is_active ? 'Deactivate' : 'Activate',
                      icon: <SettingsIcon />,
                      onClick: () => handleToggleActive(provider.id),
                      variant: 'outlined' as const,
                      color: 'secondary' as const
                    },
                    ...(!provider.is_default ? [{
                      label: 'Set Default',
                      icon: <Star />,
                      onClick: () => handleSetDefault(provider.id),
                      variant: 'outlined' as const,
                      color: 'primary' as const
                    }] : []),
                    ...(!provider.is_default ? [{
                      label: 'Delete',
                      icon: <Delete />,
                      onClick: () => handleDeleteProvider(provider.id),
                      variant: 'outlined' as const,
                      color: 'error' as const
                    }] : [])
                  ];

                  return (
                    <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={provider.id}>
                      <ProviderCard
                        name={provider.provider_name.toUpperCase()}
                        icon={provider.is_default ? <Star sx={{ color: 'warning.main' }} /> : undefined}
                        leftBadges={[
                          {
                            label: provider.provider_name.toUpperCase(),
                            color: 'primary' as const,
                            variant: 'filled' as const
                          },
                          ...(provider.is_public ? [{
                            label: 'Public',
                            color: 'secondary' as const,
                            variant: 'outlined' as const
                          }] : [])
                        ]}
                        rightBadges={[
                          {
                            label: provider.is_active ? 'Active' : 'Inactive',
                            color: (provider.is_active ? 'success' : 'default') as const,
                            variant: 'filled' as const
                          }
                        ]}
                        infoFields={infoFields}
                        actions={actions}
                      />
                    </Grid>
                  );
                })}
              </Grid>
            ) : (
              <Typography color="textSecondary">No providers configured</Typography>
            )}
          </Box>
        </TabPanel>

        {/* Available Providers - Show Second */}
        <TabPanel value={activeTab} index={3}>
          <Box sx={{ p: 3 }}>
            <Typography variant="h6" gutterBottom>
              Available Providers
            </Typography>
            
            <Typography variant="body2" color="textSecondary" paragraph>
              These providers support the smart chunking system with various strategies and processing capabilities.
            </Typography>
            
            <Grid container spacing={3}>
              {/* Chroma Provider */}
              <Grid item xs={12} md={6} lg={4}>
                <Card>
                  <CardContent>
                    <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                      <Typography variant="h6">Chroma</Typography>
                      <GameChip label="Local" color="success" size="small" />
                    </Box>
                    
                    <Typography variant="body2" color="textSecondary" paragraph>
                      Lightweight vector database optimized for smart chunking workflows
                    </Typography>
                    
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="primary" gutterBottom>
                        Smart Chunking Features
                      </Typography>
                      <Box display="flex" gap={1} flexWrap="wrap" mb={1}>
                        <GameChip label="semantic" size="small" variant="outlined" />
                        <GameChip label="paragraph" size="small" variant="outlined" />
                        <GameChip label="code-aware" size="small" variant="outlined" />
                        <GameChip label="table-aware" size="small" variant="outlined" />
                      </Box>
                      <Typography variant="caption" color="textSecondary">
                        Supports all chunking strategies with dynamic sizing
                      </Typography>
                    </Box>
                    
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="primary" gutterBottom>
                        Processing Capabilities
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Text documents (TXT, MD, DOCX)
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Code files with syntax awareness
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • PDFs with table detection
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Structured data (CSV, JSON, XML)
                      </Typography>
                    </Box>
                    
                    <Box display="flex" gap={1} flexWrap="wrap">
                      <GameChip label="fast" size="small" variant="outlined" />
                      <GameChip label="lightweight" size="small" variant="outlined" />
                      <GameChip label="python-native" size="small" variant="outlined" />
                    </Box>
                    
                    <Box mt={2}>
                      <Button
                        size="small"
                        variant="contained"
                        fullWidth
                        onClick={() => setConfigDialog(true)}
                      >
                        Configure
                      </Button>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
              
              {/* PGVector Provider */}
              <Grid item xs={12} md={6} lg={4}>
                <Card>
                  <CardContent>
                    <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                      <Typography variant="h6">PGVector</Typography>
                      <GameChip label="Local" color="success" size="small" />
                    </Box>
                    
                    <Typography variant="body2" color="textSecondary" paragraph>
                      PostgreSQL extension with ACID compliance for production smart chunking
                    </Typography>
                    
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="primary" gutterBottom>
                        Smart Chunking Features
                      </Typography>
                      <Box display="flex" gap={1} flexWrap="wrap" mb={1}>
                        <GameChip label="semantic" size="small" variant="outlined" />
                        <GameChip label="paragraph" size="small" variant="outlined" />
                        <GameChip label="code-aware" size="small" variant="outlined" />
                        <GameChip label="table-aware" size="small" variant="outlined" />
                      </Box>
                      <Typography variant="caption" color="textSecondary">
                        Full strategy support with PostgreSQL reliability
                      </Typography>
                    </Box>
                    
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="primary" gutterBottom>
                        Processing Capabilities
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • All document types supported
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Advanced metadata indexing
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Transactional chunking operations
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Complex query support
                      </Typography>
                    </Box>
                    
                    <Box display="flex" gap={1} flexWrap="wrap">
                      <GameChip label="acid-compliant" size="small" variant="outlined" />
                      <GameChip label="sql-native" size="small" variant="outlined" />
                      <GameChip label="enterprise" size="small" variant="outlined" />
                    </Box>
                    
                    <Box mt={2}>
                      <Button
                        size="small"
                        variant="contained"
                        fullWidth
                        onClick={() => setConfigDialog(true)}
                      >
                        Configure
                      </Button>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
              
              {/* Pinecone Provider */}
              <Grid item xs={12} md={6} lg={4}>
                <Card>
                  <CardContent>
                    <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                      <Typography variant="h6">Pinecone</Typography>
                      <GameChip label="Cloud" color="default" size="small" />
                    </Box>
                    
                    <Typography variant="body2" color="textSecondary" paragraph>
                      Managed vector service with auto-scaling for large-scale smart chunking
                    </Typography>
                    
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="primary" gutterBottom>
                        Smart Chunking Features
                      </Typography>
                      <Box display="flex" gap={1} flexWrap="wrap" mb={1}>
                        <GameChip label="semantic" size="small" variant="outlined" />
                        <GameChip label="paragraph" size="small" variant="outlined" />
                        <GameChip label="code-aware" size="small" variant="outlined" />
                        <GameChip label="table-aware" size="small" variant="outlined" />
                      </Box>
                      <Typography variant="caption" color="textSecondary">
                        Cloud-optimized chunking with managed infrastructure
                      </Typography>
                    </Box>
                    
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="primary" gutterBottom>
                        Processing Capabilities
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • High-throughput document processing
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Auto-scaling for batch operations
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Global distribution for low latency
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Managed backup and recovery
                      </Typography>
                    </Box>
                    
                    <Box display="flex" gap={1} flexWrap="wrap">
                      <GameChip label="managed" size="small" variant="outlined" />
                      <GameChip label="auto-scaling" size="small" variant="outlined" />
                      <GameChip label="global" size="small" variant="outlined" />
                    </Box>
                    
                    <Box mt={2}>
                      <Button
                        size="small"
                        variant="contained"
                        fullWidth
                        onClick={() => setConfigDialog(true)}
                      >
                        Configure
                      </Button>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
              
              {/* Weaviate Provider */}
              <Grid item xs={12} md={6} lg={4}>
                <Card>
                  <CardContent>
                    <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                      <Typography variant="h6">Weaviate</Typography>
                      <GameChip label="Both" color="info" size="small" />
                    </Box>
                    
                    <Typography variant="body2" color="textSecondary" paragraph>
                      Advanced vector database with semantic search and ML integration
                    </Typography>
                    
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="primary" gutterBottom>
                        Smart Chunking Features
                      </Typography>
                      <Box display="flex" gap={1} flexWrap="wrap" mb={1}>
                        <GameChip label="semantic" size="small" variant="outlined" />
                        <GameChip label="paragraph" size="small" variant="outlined" />
                        <GameChip label="code-aware" size="small" variant="outlined" />
                        <GameChip label="table-aware" size="small" variant="outlined" />
                      </Box>
                      <Typography variant="caption" color="textSecondary">
                        Enhanced semantic understanding with ML models
                      </Typography>
                    </Box>
                    
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="primary" gutterBottom>
                        Processing Capabilities
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Advanced semantic chunking
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • ML-powered content understanding
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • GraphQL API for complex queries
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Multi-modal content support
                      </Typography>
                    </Box>
                    
                    <Box display="flex" gap={1} flexWrap="wrap">
                      <GameChip label="ml-integration" size="small" variant="outlined" />
                      <GameChip label="semantic-search" size="small" variant="outlined" />
                      <GameChip label="graphql" size="small" variant="outlined" />
                    </Box>
                    
                    <Box mt={2}>
                      <Button
                        size="small"
                        variant="contained"
                        fullWidth
                        onClick={() => setConfigDialog(true)}
                      >
                        Configure
                      </Button>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
              
              {/* Milvus Provider */}
              <Grid item xs={12} md={6} lg={4}>
                <Card>
                  <CardContent>
                    <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                      <Typography variant="h6">Milvus</Typography>
                      <GameChip label="Local" color="success" size="small" />
                    </Box>
                    
                    <Typography variant="body2" color="textSecondary" paragraph>
                      Distributed vector database for enterprise-scale smart chunking
                    </Typography>
                    
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="primary" gutterBottom>
                        Smart Chunking Features
                      </Typography>
                      <Box display="flex" gap={1} flexWrap="wrap" mb={1}>
                        <GameChip label="semantic" size="small" variant="outlined" />
                        <GameChip label="paragraph" size="small" variant="outlined" />
                        <GameChip label="code-aware" size="small" variant="outlined" />
                        <GameChip label="table-aware" size="small" variant="outlined" />
                      </Box>
                      <Typography variant="caption" color="textSecondary">
                        High-performance chunking for massive datasets
                      </Typography>
                    </Box>
                    
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="primary" gutterBottom>
                        Processing Capabilities
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Distributed chunking processing
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Advanced indexing for fast retrieval
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Horizontal scaling for growth
                      </Typography>
                      <Typography variant="caption" color="textSecondary" display="block">
                        • Enterprise-grade reliability
                      </Typography>
                    </Box>
                    
                    <Box display="flex" gap={1} flexWrap="wrap">
                      <GameChip label="distributed" size="small" variant="outlined" />
                      <GameChip label="high-scale" size="small" variant="outlined" />
                      <GameChip label="enterprise" size="small" variant="outlined" />
                    </Box>
                    
                    <Box mt={2}>
                      <Button
                        size="small"
                        variant="contained"
                        fullWidth
                        onClick={() => setConfigDialog(true)}
                      >
                        Configure
                      </Button>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
            </Grid>
          </Box>
        </TabPanel>
      </AuthenticatedSectionCard>

      {/* Provider Configuration Dialog */}
      <GameDialog compat 
        open={configDialog} 
        onClose={() => {
          setConfigDialog(false);
          // Reset LLM provider selection when dialog closes
          // setSelectedLLMProvider(''); // This state variable was removed
          // setFullModelValue(''); // This state variable was removed
          setProviderConfig({
            chunk_size: 1000,
            chunk_overlap: 200,
            connection_config: {} as Record<string, any>,
            is_default: false,
            is_public: false
          });
        }} 
        maxWidth="md" 
        fullWidth
      >
        <DialogTitle>
          {selectedProvider ? `Configure ${selectedProvider}` : 'Configure Provider'}
        </DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="textSecondary" mb={3}>
            Set up the {selectedProvider} provider with your preferred configuration.
          </Typography>
          
          <Grid container spacing={2}>
            <Grid item xs={12}>
              <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                Current Configuration
              </Typography>
              <Box sx={{ p: 2, bgcolor: 'background.paper', borderRadius: 1, border: 1, borderColor: 'divider' }}>
                <Typography variant="body2" sx={{ mb: 1 }}>
                  <strong>Provider:</strong> {selectedProvider || 'Not configured'}
                </Typography>
                <Typography variant="body2" sx={{ mb: 1 }}>
                  <strong>Embedding Model:</strong> Using ecosystem default
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  Vector DB providers use the ecosystem default embedding model configured in Settings → Model Configuration
                </Typography>
              </Box>
            </Grid>
            
            {/* Provider-Specific Connection Configuration */}
            <Grid item xs={12}>
              <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                Connection Configuration
              </Typography>
              {selectedProvider === 'chroma' && (
                <TextField
                  label="Persist Directory"
                  value={providerConfig.connection_config.persist_directory || ''}
                  onChange={(e) => setProviderConfig(prev => ({ 
                    ...prev, 
                    connection_config: { 
                      ...prev.connection_config, 
                      persist_directory: e.target.value 
                    } 
                  }))}
                  fullWidth
                  margin="normal"
                  placeholder="/app/data/vector_db/chroma/ecosystem_1"
                  helperText="Directory where ChromaDB will store data"
                />
              )}
              
              {selectedProvider === 'qdrant' && (
                <>
                  <Grid container spacing={2}>
                    <Grid item xs={6}>
                      <TextField
                        label="Host"
                        value={providerConfig.connection_config.host || ''}
                        onChange={(e) => setProviderConfig(prev => ({ 
                          ...prev, 
                          connection_config: { 
                            ...prev.connection_config, 
                            host: e.target.value 
                          } 
                        }))}
                        fullWidth
                        margin="normal"
                        placeholder="localhost"
                      />
                    </Grid>
                    <Grid item xs={6}>
                      <TextField
                        label="Port"
                        type="number"
                        value={providerConfig.connection_config.port || ''}
                        onChange={(e) => setProviderConfig(prev => ({ 
                          ...prev, 
                          connection_config: { 
                            ...prev.connection_config, 
                            port: parseInt(e.target.value) || 6333 
                          } 
                        }))}
                        fullWidth
                        margin="normal"
                        placeholder="6333"
                      />
                    </Grid>
                  </Grid>
                  <TextField
                    label="API Key (Optional)"
                    value={providerConfig.connection_config.api_key || ''}
                    onChange={(e) => setProviderConfig(prev => ({ 
                      ...prev, 
                      connection_config: { 
                        ...prev.connection_config, 
                        api_key: e.target.value 
                      } 
                    }))}
                    fullWidth
                    margin="normal"
                    placeholder="Leave empty if not required"
                  />
                </>
              )}
              
              {selectedProvider === 'pgvector' && (
                <>
                  <Grid container spacing={2}>
                    <Grid item xs={6}>
                      <TextField
                        label="Host"
                        value={providerConfig.connection_config.host || ''}
                        onChange={(e) => setProviderConfig(prev => ({ 
                          ...prev, 
                          connection_config: { 
                            ...prev.connection_config, 
                            host: e.target.value 
                          } 
                        }))}
                        fullWidth
                        margin="normal"
                        placeholder="localhost"
                      />
                    </Grid>
                    <Grid item xs={6}>
                      <TextField
                        label="Port"
                        type="number"
                        value={providerConfig.connection_config.port || ''}
                        onChange={(e) => setProviderConfig(prev => ({ 
                          ...prev, 
                          connection_config: { 
                            ...prev.connection_config, 
                            port: parseInt(e.target.value) || 5432 
                          } 
                        }))}
                        fullWidth
                        margin="normal"
                        placeholder="5432"
                      />
                    </Grid>
                  </Grid>
                  <Grid container spacing={2}>
                    <Grid item xs={6}>
                      <TextField
                        label="Database"
                        value={providerConfig.connection_config.database || ''}
                        onChange={(e) => setProviderConfig(prev => ({ 
                          ...prev, 
                          connection_config: { 
                            ...prev.connection_config, 
                            database: e.target.value 
                          } 
                        }))}
                        fullWidth
                        margin="normal"
                        placeholder="app_db"
                      />
                    </Grid>
                    <Grid item xs={6}>
                      <TextField
                        label="User"
                        value={providerConfig.connection_config.user || ''}
                        onChange={(e) => setProviderConfig(prev => ({ 
                          ...prev, 
                          connection_config: { 
                            ...prev.connection_config, 
                            user: e.target.value 
                          } 
                        }))}
                        fullWidth
                        margin="normal"
                        placeholder="postgres"
                      />
                    </Grid>
                  </Grid>
                  <TextField
                    label="Password"
                    type="password"
                    value={providerConfig.connection_config.password || ''}
                    onChange={(e) => setProviderConfig(prev => ({ 
                      ...prev, 
                      connection_config: { 
                        ...prev.connection_config, 
                        password: e.target.value 
                      } 
                    }))}
                    fullWidth
                    margin="normal"
                    placeholder="Enter database password"
                  />
                </>
              )}
            </Grid>
            
            <Grid item xs={12} md={6}>
              <TextField
                label="Chunk Size"
                type="number"
                value={providerConfig.chunk_size}
                onChange={(e) => setProviderConfig(prev => ({ ...prev, chunk_size: parseInt(e.target.value) || 1000 }))}
                fullWidth
                margin="normal"
                inputProps={{ min: 100, max: 10000, step: 100 }}
                helperText="Number of tokens per document chunk"
              />
            </Grid>
            
            <Grid item xs={12} md={6}>
              <TextField
                label="Chunk Overlap"
                type="number"
                value={providerConfig.chunk_overlap}
                onChange={(e) => setProviderConfig(prev => ({ ...prev, chunk_overlap: parseInt(e.target.value) || 200 }))}
                fullWidth
                margin="normal"
                inputProps={{ min: 0, max: 5000, step: 100 }}
                helperText="Overlap between consecutive chunks"
              />
            </Grid>
            
            <Grid item xs={12}>
              <FormControlLabel
                control={
                  <Switch
                    checked={providerConfig.is_default}
                    onChange={(e: React.ChangeEvent<HTMLInputElement>) => setProviderConfig(prev => ({ ...prev, is_default: e.target.checked }))}
                  />
                }
                label="Set as ecosystem default vector provider"
              />
              <FormHelperText>
                Only one provider can be the default. This will be used for new document uploads.
              </FormHelperText>
            </Grid>
            
            {/* Public Provider Toggle - Only for Ecosystem 1 */}
            {ecosystem?.id === 1 && (
              <Grid item xs={12}>
                <FormControlLabel
                  control={
                    <Switch
                      checked={providerConfig.is_public}
                      onChange={(e: React.ChangeEvent<HTMLInputElement>) => setProviderConfig(prev => ({ ...prev, is_public: e.target.checked }))}
                    />
                  }
                  label="Share this provider with other ecosystems"
                />
                <FormHelperText>
                  When enabled, other ecosystems can inherit this provider configuration.
                </FormHelperText>
              </Grid>
            )}
          </Grid>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfigDialog(false)}>Cancel</Button>
          <Button 
            onClick={() => {
              configureMutation.mutate({
                provider_name: selectedProvider,
                connection_config: providerConfig.connection_config,
                embedding_model: '', // Will use ecosystem default
                chunk_size: providerConfig.chunk_size,
                chunk_overlap: providerConfig.chunk_overlap,
                is_default: providerConfig.is_default,
                is_public: providerConfig.is_public
              });
            }}
            variant="contained"
            disabled={configureMutation.isPending}
          >
            {configureMutation.isPending ? 'Configuring...' : 'Configure'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Document Upload Dialog */}
      <DocumentUploadDialog
        open={uploadDialog}
        onClose={() => setUploadDialog(false)}
        collections={collectionsData?.collections.map(c => ({ name: c.name, description: c.description })) || []}
      />
      
      {/* Snackbar for notifications */}
      <Snackbar
        open={snackbar.open}
        autoHideDuration={6000}
        onClose={handleCloseSnackbar}
      >
        <Alert 
          onClose={handleCloseSnackbar} 
          severity={snackbar.severity}
          sx={{ width: '100%' }}
        >
          {snackbar.message}
        </Alert>
      </Snackbar>
    </Box>
  );
} 