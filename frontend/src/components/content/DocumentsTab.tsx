import React, { useCallback, useEffect, useMemo, useState } from 'react'
import Add from '@mui/icons-material/Add'
import ArchitectureIcon from '@mui/icons-material/Architecture'
import Article from '@mui/icons-material/Article'
import ArticleIcon from '@mui/icons-material/Article'
import AssessmentIcon from '@mui/icons-material/Assessment'
import AssignmentIcon from '@mui/icons-material/Assignment'
import Business from '@mui/icons-material/Business'
import CategoryIcon from '@mui/icons-material/Category'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import Close from '@mui/icons-material/Close'
import Cloud from '@mui/icons-material/Cloud'
import CloudUpload from '@mui/icons-material/CloudUpload'
import CloudUploadIcon from '@mui/icons-material/CloudUpload'
import CodeIcon from '@mui/icons-material/Code'
import Delete from '@mui/icons-material/Delete'
import DeleteIcon from '@mui/icons-material/Delete'
import DescriptionIcon from '@mui/icons-material/Description'
import Download from '@mui/icons-material/Download'
import DragIndicator from '@mui/icons-material/DragIndicator'
import Edit from '@mui/icons-material/Edit'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandLess from '@mui/icons-material/ExpandLess'
import ExpandMore from '@mui/icons-material/ExpandMore'
import FilterList from '@mui/icons-material/FilterList'
import FilterListIcon from '@mui/icons-material/FilterList'
import Folder from '@mui/icons-material/Folder'
import FolderIcon from '@mui/icons-material/Folder'
import GavelIcon from '@mui/icons-material/Gavel'
import ImageIcon from '@mui/icons-material/Image'
import Info from '@mui/icons-material/Info'
import FileIcon from '@mui/icons-material/InsertDriveFile'
import KeyboardArrowDown from '@mui/icons-material/KeyboardArrowDown'
import KeyboardArrowUp from '@mui/icons-material/KeyboardArrowUp'
import MenuBookIcon from '@mui/icons-material/MenuBook'
import MoreVert from '@mui/icons-material/MoreVert'
import NewReleasesIcon from '@mui/icons-material/NewReleases'
import PdfIcon from '@mui/icons-material/PictureAsPdf'
import PolicyIcon from '@mui/icons-material/Policy'
import Refresh from '@mui/icons-material/Refresh'
import RefreshIcon from '@mui/icons-material/Refresh'
import ScheduleIcon from '@mui/icons-material/Schedule'
import SchoolIcon from '@mui/icons-material/School'
import ScienceIcon from '@mui/icons-material/Science'
import Search from '@mui/icons-material/Search'
import SearchIcon from '@mui/icons-material/Search'
import Settings from '@mui/icons-material/Settings'
import Share from '@mui/icons-material/Share'
import SmartToy from '@mui/icons-material/SmartToy'
import Sort from '@mui/icons-material/Sort'
import Storage from '@mui/icons-material/Storage'
import StorageIcon from '@mui/icons-material/Storage'
import SummarizeIcon from '@mui/icons-material/Summarize'
import TableChartIcon from '@mui/icons-material/TableChart'
import Transform from '@mui/icons-material/Transform'
import ViewList from '@mui/icons-material/ViewList'
import ViewModule from '@mui/icons-material/ViewModule'
import Visibility from '@mui/icons-material/Visibility'
import {
  Alert,
  Box,
  Button,
  Card,
  CardActions,
  CardContent,
  CircularProgress,
  Collapse,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  FormControlLabel,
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
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  TableSortLabel,
  TextField,
  Typography,
  alpha
} from '@mui/material'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link as RouterLink, useNavigate } from 'react-router-dom'
import { getAgents } from '../../api'
import {
  batchUploadContent,
  batchUploadContentProgrammatic,
  deleteContent,
  getContentList,
  type BatchUploadResponse,
  uploadContent
} from '../../api/content'
import { VectorDocument, vectorDbApi } from '../../api/vectorDb'
import { AuthenticatedSectionCard } from '../authenticated'
import { DiscoveryPageHeader, ViewModeToggle } from '../common'
import DocumentCard from '../DocumentCard'
import DocumentDetailsDialog from '../DocumentDetailsDialog'
import { useEcosystem } from '../EcosystemProvider'
import { GameChip, GameDialog, GameSearchFilterPanel, GameTooltip } from '../game'
import LoadingSpinner from '../LoadingSpinner'
import POSDropdown from '../POSDropdown'
import VectorProcessingControls from '../VectorProcessingControls'
import VectorStatusBadge from '../VectorStatusBadge'
import { useVectorProcessing } from '../../hooks/useVectorProcessing'
import type { AgentRead as Agent, Content, ContentListResponse, ContentUploadResponse, ExtendedContent } from '../../types'
import { formatDate, formatFileSize, formatTime, getFileIcon } from '../../utils/fileUtils'
import { buildPublicDiscoverContentPath } from '../../utils/publicDiscoverLinks'
import { buildUrlFromReference } from '../../utils/resourceUrls'
import type { ResourceReference } from '../../utils/resourceUrls'
// frontend/src/components/content/DocumentsTab.tsx

// Category interface for content table
interface Category {
  id: number;
  slug: string;
  name: string;
  description?: string;
  icon?: string;
  is_public?: boolean;
  is_system?: boolean;
  display_order?: number;
  document_count?: number;
}

// Enhanced table row component with expandable summary
interface ContentTableRowProps {
  item: Content;
  extendedItem: ExtendedContent | undefined;
  agent: Agent | undefined;
  category: Category | undefined;
  ecosystemSlug?: string;
  onView: (item: Content) => void;
  onProcessForVector: (item: Content) => void;
  onDownload: (item: Content) => void;
  onDelete: (item: Content) => void;
  isDeleting: boolean;
}

function ContentTableRow({
  item,
  extendedItem,
  agent,
  category,
  ecosystemSlug,
  onView,
  onProcessForVector,
  onDownload,
  onDelete,
  isDeleting
}: ContentTableRowProps) {
  const [open, setOpen] = useState(false);
  const hasSummary = !!item.summary;
  const navigate = useNavigate();
  const authoredByRef = useMemo(() => {
    const refs: any = (item as any)?.resource_refs
    const ref = refs?.created_by_agent
    if (!ref) return null
    return {
      type: 'agent',
      id: ref.id,
      slug: ref.slug,
      displayName: ref.displayName || ref.display_name || 'Agent',
      summary: ref.summary,
      urlPath: ref.urlPath || ref.url_path,
    } as ResourceReference
  }, [item])

  const publicPath = useMemo(() => {
    if (!ecosystemSlug) return null;
    return buildPublicDiscoverContentPath(ecosystemSlug, item.category, {
      contentSlug: item.slug || undefined,
      contentId: item.slug ? undefined : item.id,
    });
  }, [ecosystemSlug, item.category, item.id, item.slug]);
  
  return (
    <>
      <TableRow 
        sx={{ 
          '& > *': { borderBottom: hasSummary && open ? 'none' : undefined },
          '&:hover': { bgcolor: 'action.hover' },
          cursor: hasSummary ? 'pointer' : 'default'
        }}
        onClick={() => hasSummary && setOpen(!open)}
      >
        {/* Expand indicator */}
        <TableCell sx={{ width: 40, p: 0.5 }}>
          {hasSummary && (
            <IconButton size="small" onClick={(e) => { e.stopPropagation(); setOpen(!open); }}>
              {open ? <KeyboardArrowUp /> : <KeyboardArrowDown />}
            </IconButton>
          )}
        </TableCell>
        
        {/* Filename with icon */}
        <TableCell>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            {getFileIcon(item.filename || '')}
            <Box>
              <Typography variant="body2" fontWeight={500} sx={{ 
                maxWidth: 280,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap'
              }}>
                {item.filename || 'Unknown'}
              </Typography>
              {item.title && item.title !== item.filename && (
                <Typography variant="caption" color="text.secondary" sx={{
                  display: 'block',
                  maxWidth: 280,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap'
                }}>
                  {item.title}
                </Typography>
              )}
            </Box>
          </Box>
        </TableCell>
        
        {/* Category */}
        <TableCell>
          {category ? (
            <GameChip
              label={category.name}
              size="small"
              variant="outlined"
              color="secondary"
              sx={{ fontSize: '0.7rem' }}
            />
          ) : item.category ? (
            <GameChip
              label={item.category}
              size="small"
              variant="outlined"
              sx={{ fontSize: '0.7rem' }}
            />
          ) : (
            <Typography variant="body2" color="text.secondary">-</Typography>
          )}
        </TableCell>
        
        {/* Agent */}
        <TableCell>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <SmartToy sx={{ fontSize: 14, color: agent ? 'primary.main' : 'text.disabled' }} />
            <Typography variant="body2" color={agent ? 'text.primary' : 'text.secondary'}>
              {agent?.name || 'Ecosystem'}
            </Typography>
          </Box>
          {ecosystemSlug && authoredByRef?.slug && (
            <Box sx={{ mt: 0.5 }}>
              <GameChip
                size="small"
                variant="outlined"
                label={`Authored by ${authoredByRef.displayName}`}
                component={RouterLink as any}
                to={buildUrlFromReference(authoredByRef, ecosystemSlug)}
                clickable
                sx={{ fontSize: '0.7rem' }}
                onClick={(e) => e.stopPropagation()}
              />
            </Box>
          )}
        </TableCell>
        
        {/* Size */}
        <TableCell>
          <Typography variant="body2" sx={{ fontFamily: 'monospace', fontSize: '0.75rem' }}>
            {formatFileSize(extendedItem?.file_size_bytes || item.vector_document_details?.file_size_bytes || 0)}
          </Typography>
        </TableCell>
        
        {/* Vector Status */}
        <TableCell>
          <VectorStatusBadge
            status={item.vector_processing_status || 'not_started'}
            size="small"
          />
        </TableCell>
        
        {/* Chunks */}
        <TableCell align="center">
          {(extendedItem?.chunk_count || 0) > 0 ? (
            <GameChip
              label={(extendedItem?.chunk_count || 0).toLocaleString()}
              size="small"
              color="primary"
              variant="outlined"
              sx={{ fontSize: '0.7rem', minWidth: 40 }}
            />
          ) : (
            <Typography variant="body2" color="text.secondary">-</Typography>
          )}
        </TableCell>
        
        {/* Summary indicator */}
        <TableCell align="center">
          {hasSummary ? (
            <GameTooltip title={item.summary?.title || 'Has summary'}>
              <SummarizeIcon color="success" fontSize="small" />
            </GameTooltip>
          ) : (
            <Typography variant="body2" color="text.secondary">-</Typography>
          )}
        </TableCell>
        
        {/* Uploaded */}
        <TableCell>
          <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
            {formatDate(item.uploaded_at)}
          </Typography>
          <Typography variant="caption" color="text.secondary" sx={{ fontSize: '0.65rem', display: 'block' }}>
            {formatTime(item.uploaded_at)}
          </Typography>
        </TableCell>
        
        {/* Actions */}
        <TableCell>
          <Box sx={{ display: 'flex', gap: 0.25 }}>
            <GameTooltip title="View Details">
              <IconButton size="small" onClick={(e) => { e.stopPropagation(); onView(item); }}>
                <Visibility fontSize="small" />
              </IconButton>
            </GameTooltip>
            {publicPath && (
              <GameTooltip title={item.slug ? "Open Public View" : "Open Public View (ID fallback)"}>
                <IconButton
                  size="small"
                  onClick={(e) => {
                    e.stopPropagation();
                    navigate(publicPath);
                  }}
                  // Public discover pages currently only guarantee visibility for summarized content.
                  disabled={!hasSummary}
                >
                  <Share fontSize="small" />
                </IconButton>
              </GameTooltip>
            )}
            {item.vector_processing_status !== 'completed' && item.vector_processing_status !== 'processing' && (
              <GameTooltip title="Process for Vector">
                <IconButton size="small" color="primary" onClick={(e) => { e.stopPropagation(); onProcessForVector(item); }}>
                  <Transform fontSize="small" />
                </IconButton>
              </GameTooltip>
            )}
            <GameTooltip title="Download">
              <IconButton size="small" onClick={(e) => { e.stopPropagation(); onDownload(item); }}>
                <Download fontSize="small" />
              </IconButton>
            </GameTooltip>
            <GameTooltip title="Delete">
              <IconButton 
                size="small" 
                color="error" 
                onClick={(e) => { e.stopPropagation(); onDelete(item); }}
                disabled={isDeleting}
              >
                <Delete fontSize="small" />
              </IconButton>
            </GameTooltip>
          </Box>
        </TableCell>
      </TableRow>
      
      {/* Expandable summary row */}
      {hasSummary && (
        <TableRow>
          <TableCell sx={{ py: 0 }} colSpan={10}>
            <Collapse in={open} timeout="auto" unmountOnExit>
              <Box sx={{ 
                py: 2, 
                px: 3,
                mx: 2,
                my: 1,
                bgcolor: (theme) => alpha(theme.palette.primary.main, 0.04),
                borderRadius: 1,
                borderLeft: 3,
                borderColor: 'primary.main'
              }}>
                <Typography variant="subtitle2" fontWeight="bold" color="primary" gutterBottom>
                  {item.summary?.title || 'Summary'}
                </Typography>
                <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                  {item.summary?.summary}
                </Typography>
                {item.summary?.key_points && item.summary.key_points.length > 0 && (
                  <Box sx={{ mt: 1 }}>
                    <Typography variant="caption" fontWeight="medium" color="text.secondary">
                      Key Points:
                    </Typography>
                    <Box component="ul" sx={{ m: 0, pl: 2 }}>
                      {item.summary.key_points.slice(0, 3).map((point, idx) => (
                        <Typography component="li" variant="caption" color="text.secondary" key={idx}>
                          {point}
                        </Typography>
                      ))}
                    </Box>
                  </Box>
                )}
                {item.summary?.sentiment && (
                  <GameChip 
                    label={`Sentiment: ${item.summary.sentiment}`}
                    size="small"
                    variant="outlined"
                    sx={{ mt: 1, fontSize: '0.65rem' }}
                  />
                )}
              </Box>
            </Collapse>
          </TableCell>
        </TableRow>
      )}
    </>
  );
}

// Content table view component
interface ContentTableViewProps {
  content: Content[];
  extendedContent: ExtendedContent[];
  agents: Agent[];
  categories: Category[];
  sortField: string;
  sortDirection: 'asc' | 'desc' | null;
  onSort: (field: string, direction: 'asc' | 'desc' | null) => void;
  onView: (item: Content) => void;
  onProcessForVector: (item: Content) => void;
  onDownload: (item: Content) => void;
  onDelete: (item: Content) => void;
  isDeleting: boolean;
  ecosystemSlug?: string;
}

function ContentTableView({
  content,
  extendedContent,
  agents,
  categories,
  sortField,
  sortDirection,
  onSort,
  onView,
  onProcessForVector,
  onDownload,
  onDelete,
  isDeleting,
  ecosystemSlug
}: ContentTableViewProps) {
  
  const handleSort = (field: string) => {
    let newDirection: 'asc' | 'desc' | null;
    if (sortField === field) {
      if (sortDirection === 'asc') newDirection = 'desc';
      else if (sortDirection === 'desc') newDirection = null;
      else newDirection = 'asc';
    } else {
      newDirection = 'asc';
    }
    onSort(field, newDirection);
  };
  
  const columns = [
    { id: 'expand', label: '', width: 40, sortable: false },
    { id: 'filename', label: 'Document', width: 300, sortable: true },
    { id: 'category', label: 'Category', width: 120, sortable: true },
    { id: 'agent_id', label: 'Agent', width: 130, sortable: true },
    { id: 'file_size_bytes', label: 'Size', width: 90, sortable: true },
    { id: 'vector_processing_status', label: 'Status', width: 130, sortable: true },
    { id: 'chunk_count', label: 'Chunks', width: 70, sortable: true },
    { id: 'summary', label: 'Summary', width: 70, sortable: false },
    { id: 'uploaded_at', label: 'Uploaded', width: 100, sortable: true },
    { id: 'actions', label: 'Actions', width: 150, sortable: false },
  ];
  
  return (
    <TableContainer component={Paper} sx={{ maxHeight: 'calc(100vh - 300px)' }}>
      <Table stickyHeader size="small">
        <TableHead>
          <TableRow>
            {columns.map((column) => (
              <TableCell
                key={column.id}
                sx={{ 
                  width: column.width,
                  fontWeight: 600,
                  bgcolor: 'background.paper'
                }}
              >
                {column.sortable ? (
                  <TableSortLabel
                    active={sortField === column.id}
                    direction={sortField === column.id && sortDirection ? sortDirection : 'asc'}
                    onClick={() => handleSort(column.id)}
                  >
                    {column.label}
                  </TableSortLabel>
                ) : (
                  column.label
                )}
              </TableCell>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          {content.map((item) => (
            <ContentTableRow
              key={item.id}
              item={item}
              extendedItem={extendedContent.find(ext => ext.id === item.id)}
              agent={agents.find(a => a.id === item.agent_id)}
              category={categories.find(c => c.slug === item.category)}
              ecosystemSlug={ecosystemSlug}
              onView={onView}
              onProcessForVector={onProcessForVector}
              onDownload={onDownload}
              onDelete={onDelete}
              isDeleting={isDeleting}
            />
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  );
}

export default function DocumentsTab() {
  const qc = useQueryClient()
  const { id: ecosystemId, ecosystem: currentEcosystem } = useEcosystem() // Renamed ecosystem to currentEcosystem to avoid conflict
  const ecosystemSlug = currentEcosystem?.slug

  // Refs for file inputs
  const batchFileInputRef = React.useRef<HTMLInputElement>(null)

  // vector processing hook
  const vectorProcessing = useVectorProcessing()

  // Get ecosystem defaults from context
  const ecosystem = useEcosystem()
  const ecosystemDefaults = {
    default_embedding_model: ecosystem?.default_embedding_model,
    default_chunk_size: ecosystem?.default_chunk_size,
    default_chunk_overlap: ecosystem?.default_chunk_overlap,
    default_vector_collection: ecosystem?.default_vector_collection
  }

  // Debug logging for ecosystem context (no emoji; keep logs copy/paste safe)
  console.log('[ContentPage] Ecosystem Context:', {
    ecosystemId,
    hasEcosystem: !!ecosystem,
    default_embedding_model: ecosystem?.default_embedding_model,
    default_chunk_size: ecosystem?.default_chunk_size,
    default_chunk_overlap: ecosystem?.default_chunk_overlap
  })

  // local state (MUST be defined before queries that reference these values)
  const [selectedAgent, setSelectedAgent] = useState<string>('')
  const [file, setFile] = useState<File | null>(null)
  const [files, setFiles] = useState<File[]>([])
  const [uploadProgress, setUploadProgress] = useState<Record<string, number>>({})
  const [batchResults, setBatchResults] = useState<Record<string, BatchUploadResponse>>({})
  const [notif, setNotif] = useState<{
    open: boolean
    message: string
    severity: 'success' | 'error' | 'warning' | 'info'
  }>({ open: false, message: '', severity: 'info' })

  // New state for enhanced interface
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid')
  const userSetViewModeRef = React.useRef(false)

  const configuredContentManagementStyle = (currentEcosystem as any)?.content_views?.app?.content_management?.style as
    | 'file'
    | 'newsletter'
    | 'magazine'
    | undefined

  // Apply ecosystem-configured default view (once) when ecosystem loads
  useEffect(() => {
    if (!configuredContentManagementStyle) return
    if (userSetViewModeRef.current) return
    setViewMode(configuredContentManagementStyle === 'file' ? 'list' : 'grid')
  }, [configuredContentManagementStyle])

  const setViewModeUser = useCallback((mode: 'grid' | 'list') => {
    userSetViewModeRef.current = true
    setViewMode(mode)
  }, [])
  const [searchQuery, setSearchQuery] = useState('')
  const [uploadScope, setUploadScope] = useState<'ecosystem' | 'agent'>('ecosystem')
  const [uploadCategory, setUploadCategory] = useState('general') // Default to 'general'
  const [filterAgent, setFilterAgent] = useState<string>('all') // Filter for viewing content ('all', 'ecosystem', or agent ID)
  const [filterCategory, setFilterCategory] = useState<string>('all')
  const [dragActive, setDragActive] = useState(false)
  const [viewingFile, setViewingFile] = useState<Content | null>(null)
  const [showVectorProcessing, setShowVectorProcessing] = useState(false)
  const [selectedContentForProcessing, setSelectedContentForProcessing] = useState<Content | null>(null)
  const [showDetailsDialog, setShowDetailsDialog] = useState(false)
  const [selectedContent, setSelectedContent] = useState<Content | null>(null)
  const [showFileProcessing, setShowFileProcessing] = useState(false)
  const [categories, setCategories] = useState<Category[]>([])
  const [sortField, setSortField] = useState<string>('id')
  const [sortDirection, setSortDirection] = useState<'asc' | 'desc' | null>('asc')

  // fetch agents for dropdown
  const { data: agents = [], isLoading: loadingAgents } = useQuery<Agent[]>({
    queryKey: ['agents', ecosystemId],
    queryFn: () => getAgents().then((r) => r.data as Agent[]),
    enabled: !!ecosystemId, // Only run when we have an ecosystem ID
  })

  const [page, setPage] = useState(0)
  const [rowsPerPage, setRowsPerPage] = useState(50)

  // fetch content list (server-side pagination + filters)
  const {
    data: contentResponse,
    isLoading: loadingContent,
    isError: isContentError,
    error: contentError,
  } = useQuery<ContentListResponse>({
    queryKey: ['content', ecosystemId, page, rowsPerPage, filterAgent, filterCategory, searchQuery],
    queryFn: () =>
      getContentList({
        limit: rowsPerPage,
        offset: page * rowsPerPage,
        category: filterCategory === 'all' ? undefined : filterCategory,
        search: searchQuery || undefined
      }),
    enabled: !!ecosystemId, // Only run when we have an ecosystem ID
    placeholderData: keepPreviousData, // React Query v5 pattern
  })

  // Extract content array from response - simplified mapping
  const content = useMemo(() => {
    if (!contentResponse?.items) return []
    return contentResponse.items.map((item: Content): Content => ({
      ...item,
      message: item.filename // Ensure message field is set for consistency
    }))
  }, [contentResponse])

  const totalContent = contentResponse?.total || 0

  // Reset pagination when filters change
  useEffect(() => {
    setPage(0)
  }, [ecosystemId, filterCategory, searchQuery, filterAgent])

  // Create extended content with additional fields for DocumentCard - simplified
  const extendedContent = useMemo(() => {
    return content.map((item: Content): ExtendedContent => ({
      ...item,
      // Add minimal fields needed for DocumentCard
      file_size_bytes: item.vector_document_details?.file_size_bytes || 0,
      chunk_count: item.vector_document_details?.chunk_count || 0,
      total_tokens: item.vector_document_details?.total_tokens || 0,
      embedding_model_used: item.vector_document_details?.embedding_model_used,
      collection_name: item.vector_document_details?.collection_name,
      embedding_dimension: item.vector_document_details?.embedding_dimension,
      agent_name: item.agent_id ? agents.find(a => a.id === item.agent_id)?.name : undefined
    }))
  }, [content, agents])

  // (local state moved above queries)

  // Fetch dynamic categories
  useEffect(() => {
    console.log('[ContentPage] Category fetch effect triggered', { 
      ecosystemId,
      hasEcosystem: !!ecosystemId 
    });
    
    if (ecosystemId) {
      const url = `/api/ecosystems/${ecosystemId}/categories`;
      console.log('[ContentPage] Fetching categories from:', url);
      
      fetch(url)
        .then(res => {
          console.log('[ContentPage] Categories response status:', res.status);
          if (!res.ok) {
            throw new Error(`Failed to fetch categories: ${res.status} ${res.statusText}`);
          }
          return res.json();
        })
        .then(data => {
          console.log('[ContentPage] Fetched categories:', data);
          console.log('[ContentPage] Categories count:', data?.length || 0);
          setCategories(data || []);
          // Set default upload category if 'general' exists, otherwise first category
          if (data && data.length > 0) {
            const generalCategory = data.find((cat: any) => cat.slug === 'general');
            const defaultSlug = generalCategory ? 'general' : data[0].slug;
            console.log('[ContentPage] Setting default category to:', defaultSlug);
            setUploadCategory(defaultSlug);
          } else {
            console.warn('[ContentPage] No categories available');
          }
        })
        .catch(err => {
          console.error('[ContentPage] Failed to fetch categories:', err);
          setCategories([]); // Set empty array on error
        });
    } else {
      console.warn('[ContentPage] No ecosystem ID, skipping category fetch');
    }
  }, [ecosystemId]);

  // Clear selected agent when switching to ecosystem scope
  useEffect(() => {
    if (uploadScope === 'ecosystem') {
      setSelectedAgent('')
    }
  }, [uploadScope])

  // sorting state (moved above queries)

  // sort the content
  const sortedContent = React.useMemo(() => {
    if (!sortField || !sortDirection) return content

    return [...content].sort((a, b) => {
      let aValue: any = (a as any)[sortField]
      let bValue: any = (b as any)[sortField]

      // Convert to strings for comparison if needed
      if (typeof aValue === 'string') aValue = aValue.toLowerCase()
      if (typeof bValue === 'string') bValue = bValue.toLowerCase()

      if (aValue < bValue) return sortDirection === 'asc' ? -1 : 1
      if (aValue > bValue) return sortDirection === 'asc' ? 1 : -1
      return 0
    })
  }, [content, sortField, sortDirection])

  const handleSort = (field: string, direction: 'asc' | 'desc' | null) => {
    setSortField(field)
    setSortDirection(direction)
  }

  // mutation: upload new file
  const uploadMut = useMutation({
    mutationFn: (formData: FormData) => uploadContent(formData).then((r) => r.data as ContentUploadResponse),
    onSuccess: (data) => {
      // Immediately add the new content to the cache so the card appears right away
      const newContent: Content = {
        id: data.id,
        filename: data.filename,
        path: data.path,
        category: data.category,
        agent_id: data.agent_id,
        uploaded_at: data.uploaded_at,
        vector_processing_status: data.vector_processing_status || 'queued',
        vector_processing_error: data.vector_processing_error,
        vector_document_id: undefined,
        vector_collection_id: undefined,
        vector_processed_at: undefined,
        rag_task_id: data.rag_task_id,
        message: data.message
      };

      // Update the query cache to immediately show the new content
      qc.setQueryData(['content', ecosystemId], (oldData: any) => {
        if (!oldData) return [newContent];
        return [newContent, ...oldData];
      });

      // Also invalidate queries to ensure data consistency
      qc.invalidateQueries({ queryKey: ['content', ecosystemId] })
      qc.invalidateQueries({ queryKey: ['vector-documents', ecosystemId] })

      // Check if this was a background RAG task
      if (data.rag_task_id) {
        setNotif({
          open: true,
          message: `Upload succeeded! Document "${data.filename}" has been queued for background processing. The card will update as processing progresses.`,
          severity: 'success'
        })
      } else if (data.vector_processing_status === 'failed') {
        setNotif({
          open: true,
          message: `Upload succeeded but vector processing failed: ${data.vector_processing_error || 'Unknown error'}`,
          severity: 'warning'
        })
      } else {
        setNotif({ open: true, message: 'Upload succeeded', severity: 'success' })
      }

      setFile(null)
    },
    onError: () => {
      setNotif({ open: true, message: 'Upload failed', severity: 'error' })
    }
  })

  // mutation: batch upload files
  const batchUploadMut = useMutation({
    mutationFn: ({ files, agentId }: { files: File[], agentId?: number }) =>
      batchUploadContent(files, agentId).then((r) => r.data as BatchUploadResponse[]),
    onSuccess: (results) => {
      // Process batch results
      const newResults: Record<string, BatchUploadResponse> = {}
      const successfulUploads: Content[] = []

      results.forEach(result => {
        newResults[result.filename] = result

        if (result.success && result.content_id) {
          // Create content object for successful uploads
          const newContent: Content = {
            id: result.content_id,
            filename: result.filename,
            path: result.path || '', // Ensure path is present
            category: uploadCategory, // Use current upload category
            agent_id: selectedAgent ? parseInt(selectedAgent) : undefined,
            uploaded_at: new Date().toISOString(),
            vector_processing_status: 'queued',
            vector_processing_error: undefined,
            vector_document_id: undefined,
            vector_collection_id: undefined,
            vector_processed_at: undefined,
            rag_task_id: result.rag_task_id || undefined,
            message: result.message
          }
          successfulUploads.push(newContent)
        }
      })

      // Update batch results state
      setBatchResults(newResults)

      // Update the query cache to immediately show new content
      if (successfulUploads.length > 0) {
        qc.setQueryData(['content', ecosystemId], (oldData: any) => {
          if (!oldData) return successfulUploads
          return [...successfulUploads, ...oldData]
        })
      }

      // Invalidate queries to ensure data consistency
      qc.invalidateQueries({ queryKey: ['content', ecosystemId] })
      qc.invalidateQueries({ queryKey: ['vector-documents', ecosystemId] })

      // Show notification
      const successCount = results.filter(r => r.success).length
      const failureCount = results.length - successCount

      if (failureCount === 0) {
        setNotif({
          open: true,
          message: `Successfully uploaded ${successCount} files. All documents have been queued for background processing.`,
          severity: 'success'
        })
      } else {
        setNotif({
          open: true,
          message: `Upload completed: ${successCount} successful, ${failureCount} failed. Check individual file results below.`,
          severity: 'warning'
        })
      }

      // Clear files after successful batch upload
      setFiles([])
      setUploadProgress({})
    },
    onError: (error: Error) => {
      setNotif({ open: true, message: `Batch upload failed: ${error.message}`, severity: 'error' })
    }
  })

  // mutation: delete an entry
  const deleteMut = useMutation({
    mutationFn: (id: number) => deleteContent(id).then(() => { }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['content', ecosystemId] })
      setNotif({ open: true, message: 'Deleted', severity: 'info' })
    },
    onError: () => {
      setNotif({ open: true, message: 'Delete failed', severity: 'error' })
    }
  })

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    // Clear previous file selection first
    setFile(null)

    // Ensure ecosystem is loaded
    if (!ecosystem) {
      setNotif({
        open: true,
        message: 'Ecosystem configuration not loaded. Please wait and try again.',
        severity: 'error'
      })
      return
    }

    // Check if default embedding model is configured
    if (!ecosystem.default_embedding_model) {
      setNotif({
        open: true,
        message: 'Cannot upload documents: No default embedding model configured. Please configure an embedding model in Settings → Model Configuration → Embedding',
        severity: 'error'
      })
      return
    }

    if (e.target.files?.[0]) {
      const selectedFile = e.target.files[0]
      console.log('File selected:', selectedFile.name, selectedFile.size, selectedFile.type)

      // Check if file is already uploaded
      if (content?.some(item => item.filename === selectedFile.name)) {
        setNotif({
          open: true,
          message: `File "${selectedFile.name}" is already uploaded`,
          severity: 'warning'
        })
        return
      }

      setFile(selectedFile)
    }
  }

  const handleMultipleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    console.log('handleMultipleFileChange called', e.target.files)

    // Clear previous file selection first
    setFiles([])
    setBatchResults({})
    setUploadProgress({})

    // Ensure ecosystem is loaded
    if (!ecosystem) {
      setNotif({
        open: true,
        message: 'Ecosystem configuration not loaded. Please wait and try again.',
        severity: 'error'
      })
      return
    }

    // Check if default embedding model is configured
    if (!ecosystem.default_embedding_model) {
      setNotif({
        open: true,
        message: 'Cannot upload documents: No default embedding model configured. Please configure an embedding model in Settings → Model Configuration → Embedding',
        severity: 'error'
      })
      return
    }

    const selectedFiles = Array.from(e.target.files || [])

    // Validation
    if (selectedFiles.length > 20) {
      setNotif({
        open: true,
        message: 'Maximum 20 files allowed per batch upload',
        severity: 'error'
      })
      return
    }

    // Check for duplicate filenames
    const filenames = selectedFiles.map(f => f.name)
    if (filenames.length !== new Set(filenames).size) {
      setNotif({
        open: true,
        message: 'Duplicate filenames are not allowed in batch upload',
        severity: 'error'
      })
      return
    }

    // Calculate total size
    const totalSize = selectedFiles.reduce((sum, file) => sum + file.size, 0)
    const maxTotalSize = 100 * 1024 * 1024 // 100MB
    if (totalSize > maxTotalSize) {
      setNotif({
        open: true,
        message: `Total file size (${(totalSize / 1024 / 1024).toFixed(1)}MB) exceeds maximum allowed (100MB)`,
        severity: 'error'
      })
      return
    }

    // Check for already uploaded files
    const alreadyUploaded = selectedFiles.filter(file =>
      content?.some(item => item.filename === file.name)
    )

    if (alreadyUploaded.length > 0) {
      setNotif({
        open: true,
        message: `Some files are already uploaded: ${alreadyUploaded.map(f => f.name).join(', ')}`,
        severity: 'warning'
      })
      // Remove already uploaded files from selection
      const newFiles = selectedFiles.filter(file =>
        !content?.some(item => item.filename === file.name)
      )
      setFiles(newFiles)
    } else {
      setFiles(selectedFiles)
    }
  }

  const handleUpload = () => {
    if (!file) {
      setNotif({ open: true, message: 'Please select a file', severity: 'warning' })
      return
    }

    // Ensure ecosystem is loaded
    if (!ecosystem) {
      setNotif({
        open: true,
        message: 'Ecosystem configuration not loaded. Please wait and try again.',
        severity: 'error'
      })
      return
    }

    // Check if default embedding model is configured
    if (!ecosystem.default_embedding_model) {
      setNotif({
        open: true,
        message: 'Cannot upload documents: No default embedding model configured. Please configure an embedding model in Settings → Model Configuration → Embedding',
        severity: 'error'
      })
      return
    }

    const form = new FormData()
    form.append('file', file)
    form.append('category', uploadCategory)

    // Find category ID if available
    const selectedCat = categories.find(c => c.slug === uploadCategory);
    if (selectedCat) {
      form.append('category_id', selectedCat.id.toString());
    }

    // For ecosystem-level uploads, don't specify an agent (will use ecosystem-level collection)
    // For agent-specific uploads, include the agent_id
    if (uploadScope === 'agent') {
      if (!selectedAgent) {
        setNotif({
          open: true,
          message: 'Please select an agent for agent-specific uploads',
          severity: 'warning'
        })
        return
      }
      form.append('agent_id', selectedAgent)
    }
    // For ecosystem uploads, don't append agent_id - will create ecosystem-level collection

    uploadMut.mutate(form)
  }

  const handleBatchUpload = () => {
    if (files.length === 0) {
      setNotif({ open: true, message: 'Please select files for batch upload', severity: 'warning' })
      return
    }

    // Ensure ecosystem is loaded
    if (!ecosystem) {
      setNotif({
        open: true,
        message: 'Ecosystem configuration not loaded. Please wait and try again.',
        severity: 'error'
      })
      return
    }

    // Check if default embedding model is configured
    if (!ecosystem.default_embedding_model) {
      setNotif({
        open: true,
        message: 'Cannot upload documents: No default embedding model configured. Please configure an embedding model in Settings → Model Configuration → Embedding',
        severity: 'error'
      })
      return
    }

    // For agent-specific uploads, validate agent selection
    if (uploadScope === 'agent' && !selectedAgent) {
      setNotif({
        open: true,
        message: 'Please select an agent for agent-specific uploads',
        severity: 'warning'
      })
      return
    }

    // Start batch upload
    const agentId = uploadScope === 'agent' && selectedAgent ? parseInt(selectedAgent) : undefined
    batchUploadMut.mutate({ files, agentId })
  }

  const clearFileSelection = () => {
    setFile(null)
    // Clear the file input element
    const fileInput = document.getElementById('file-input') as HTMLInputElement
    if (fileInput) {
      fileInput.value = ''
    }
  }

  const handleDelete = (document: any) => {
    if (window.confirm(`Delete "${document.filename}"? This will also remove any associated vector data and processing tasks.`)) {
      deleteMut.mutate(document.id)
    }
  }

  const handleViewFile = (item: Content) => {
    setSelectedContent(item)
    setShowDetailsDialog(true)
  }

  const handleProcessForVector = (item: Content) => {
    setSelectedContentForProcessing(item)
    setShowVectorProcessing(true)
  }

  const handleDownload = (item: Content) => {
    // Create a temporary link element to trigger download
    const link = document.createElement('a')
    link.href = `/api/content/${item.id}/download`
    link.download = item.filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
  }

  // Drag & Drop handlers
  const handleDrag = useCallback((e: React.DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
    if (e.type === 'dragenter' || e.type === 'dragover') {
      setDragActive(true)
    } else if (e.type === 'dragleave') {
      setDragActive(false)
    }
  }, [])

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
    setDragActive(false)

    // Ensure ecosystem is loaded
    if (!ecosystem) {
      setNotif({
        open: true,
        message: 'Ecosystem configuration not loaded. Please wait and try again.',
        severity: 'error'
      })
      return
    }

    // Check if default embedding model is configured
    if (!ecosystem.default_embedding_model) {
      setNotif({
        open: true,
        message: 'Cannot upload documents: No default embedding model configured. Please configure an embedding model in Settings → Model Configuration → Embedding',
        severity: 'error'
      })
      return
    }

    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      const droppedFiles = Array.from(e.dataTransfer.files)
      console.log('Files dropped:', droppedFiles.map(f => f.name), 'Count:', droppedFiles.length)

      // If multiple files, use batch upload
      if (droppedFiles.length > 1) {
        // Use the same validation logic as handleMultipleFileChange
        if (droppedFiles.length > 20) {
          setNotif({
            open: true,
            message: 'Maximum 20 files allowed per batch upload',
            severity: 'error'
          })
          return
        }

        // Check for duplicate filenames
        const filenames = droppedFiles.map(f => f.name)
        if (filenames.length !== new Set(filenames).size) {
          setNotif({
            open: true,
            message: 'Duplicate filenames are not allowed in batch upload',
            severity: 'error'
          })
          return
        }

        // Calculate total size
        const totalSize = droppedFiles.reduce((sum, file) => sum + file.size, 0)
        const maxTotalSize = 100 * 1024 * 1024 // 100MB
        if (totalSize > maxTotalSize) {
          setNotif({
            open: true,
            message: `Total file size (${(totalSize / 1024 / 1024).toFixed(1)}MB) exceeds maximum allowed (100MB)`,
            severity: 'error'
          })
          return
        }

        // Check for already uploaded files
        const alreadyUploaded = droppedFiles.filter(file =>
          content?.some(item => item.filename === file.name)
        )

        if (alreadyUploaded.length > 0) {
          setNotif({
            open: true,
            message: `Some files are already uploaded: ${alreadyUploaded.map(f => f.name).join(', ')}`,
            severity: 'warning'
          })
          // Remove already uploaded files from selection
          const newFiles = droppedFiles.filter(file =>
            !content?.some(item => item.filename === file.name)
          )
          setFiles(newFiles)
        } else {
          setFiles(droppedFiles)
        }
      } else {
        // Single file - use existing single file logic
        const droppedFile = droppedFiles[0]

        // Check if file is already uploaded
        if (content?.some(item => item.filename === droppedFile.name)) {
          setNotif({
            open: true,
            message: `File "${droppedFile.name}" is already uploaded`,
            severity: 'warning'
          })
          return
        }

        setFile(droppedFile)
      }
    }
  }, [content, ecosystem?.default_embedding_model])

  // Prevent default drag behavior on the entire page
  useEffect(() => {
    const preventDefaultDrag = (e: DragEvent) => {
      e.preventDefault()
    }

    document.addEventListener('dragover', preventDefaultDrag)
    document.addEventListener('drop', preventDefaultDrag)

    return () => {
      document.removeEventListener('dragover', preventDefaultDrag)
      document.removeEventListener('drop', preventDefaultDrag)
    }
  }, [])

  // Enhanced content filtering and sorting
  const filteredContent = useMemo(() => {
    if (!content) return []

    // Server already paginates and applies the main filters. Keep lightweight
    // client-side filtering only for view-specific tweaks if needed.
    return content
  }, [content])

  // Show loading state if ecosystem context is not ready
  if (!ecosystem || loadingAgents || loadingContent) {
    return (
      <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <LoadingSpinner message="Loading ecosystem configuration..." size="large" />
      </Box>
    )
  }

  return (
    <Box sx={{ p: 3 }}>
      <DiscoveryPageHeader
        title="Content Management"
        description="Upload, organize, search, and manage documents at the ecosystem or agent level."
        actions={
          <Button
            variant="outlined"
            startIcon={<Refresh />}
            onClick={() => qc.invalidateQueries({ queryKey: ['content', ecosystemId] })}
            disabled={loadingContent}
            size="small"
          >
            Refresh
          </Button>
        }
      />

      {isContentError && (
        <Alert severity="error" sx={{ mb: 3 }}>
          <Typography variant="body2" sx={{ fontWeight: 600 }}>
            Failed to load content list
          </Typography>
          <Typography variant="caption" component="div" sx={{ opacity: 0.9 }}>
            {(contentError as any)?.response?.data?.detail ||
              (contentError as any)?.message ||
              'Unknown error'}
          </Typography>
          <Typography variant="caption" component="div" sx={{ opacity: 0.8, mt: 0.5 }}>
            This usually indicates an auth/session issue, a missing X-Ecosystem-ID header, or a stale frontend bundle calling the wrong endpoint.
          </Typography>
        </Alert>
      )}

      {/* Vector Processing Configuration Warning (uploads are still allowed) */}
      {!ecosystem.default_embedding_model && (
        <Alert severity="warning" sx={{ mb: 3 }}>
          <Typography variant="body2">
            <strong>Vector processing is not configured:</strong> Uploads will still be stored, but documents will not be
            processed for vector search/RAG until an embedding model is configured.
            <br />
            <Typography variant="caption" component="span">
              Configure this in <strong>Settings → Model Configuration → Embedding</strong>.
            </Typography>
          </Typography>
        </Alert>
      )}

        {/* Enhanced Upload Interface */}
        <AuthenticatedSectionCard
          title="Upload Content"
          description="Add ecosystem-level or agent-level files for storage, search, and vector processing."
          sx={{
            mb: 3,
            border: '2px dashed',
            borderColor: dragActive ? 'primary.main' : 'grey.300',
            backgroundColor: dragActive ? 'action.hover' : 'background.paper',
            transition: 'all 0.2s ease',
            cursor: 'pointer',
            opacity: 1
          }}
          cardProps={{
            onDragEnter: handleDrag as any,
            onDragLeave: handleDrag as any,
            onDragOver: ((e: any) => {
              e.preventDefault()
              e.stopPropagation()
              handleDrag(e)
            }) as any,
            onDrop: ((e: any) => {
              e.preventDefault()
              e.stopPropagation()
              handleDrop(e)
            }) as any,
            onClick: (() => document.getElementById('file-input')?.click()) as any,
          }}
        >
          <Box textAlign="center">
            <CloudUpload sx={{
              fontSize: 64,
              color: ecosystem.default_embedding_model ? 'primary.main' : 'warning.main',
              mb: 2
            }} />
            <Typography variant="h6" gutterBottom>
              {dragActive ? 'Drop files here' : 'Drag & drop files here or click to browse'}
            </Typography>
            <Typography variant="body2" color="textSecondary" mb={3}>
              {ecosystem.default_embedding_model
                ? 'Supported formats: PDF, DOCX, TXT, MD, HTML, JSON, CSV, XML (Max 50MB per file)'
                : 'Uploads are stored now. Vector processing will begin after an embedding model is configured.'}
            </Typography>

            <Box display="flex" gap={2} justifyContent="center" flexWrap="wrap">
              <Box onClick={(e) => e.stopPropagation()}>
                <POSDropdown
                  label="Upload Scope"
                  value={uploadScope}
                  onChange={(value) => setUploadScope(value as 'ecosystem' | 'agent')}
                  options={[
                    { value: 'ecosystem', label: 'Ecosystem Level' },
                    { value: 'agent', label: 'Specific Agent' }
                  ]}
                />
              </Box>

              <Box onClick={(e) => e.stopPropagation()}>
                <FormControl size="small" sx={{ minWidth: 150 }}>
                  <InputLabel>Category</InputLabel>
                  <Select
                    value={uploadCategory}
                    label="Category"
                    onChange={(e) => setUploadCategory(e.target.value)}
                  >
                    {categories.length > 0 ? (
                      categories.map((cat) => (
                        <MenuItem key={cat.slug} value={cat.slug}>
                          {cat.name}
                        </MenuItem>
                      ))
                    ) : (
                      <MenuItem value="general">General</MenuItem>
                    )}
                  </Select>
                </FormControl>
              </Box>

              {uploadScope === 'agent' && (
                <Box onClick={(e) => e.stopPropagation()}>
                  <POSDropdown
                    label="Agent (Required)"
                    value={selectedAgent}
                    onChange={setSelectedAgent}
                    options={agents.map((a) => ({
                      value: String(a.id),
                      label: a.name
                    }))}
                  />
                </Box>
              )}
            </Box>

            {file && (
              <Box mt={2} p={2} bgcolor="action.hover" borderRadius={1}>
                <Typography variant="body2" color="primary">
                  Selected: {file.name} ({formatFileSize(file.size)})
                </Typography>
              </Box>
            )}

            <Box mt={3} display="flex" gap={2} justifyContent="center" flexWrap="wrap">
              <Button
                variant="contained"
                size="large"
                disabled={!file || uploadMut.isPending}
                onClick={(e) => {
                  e.stopPropagation()
                  handleUpload()
                }}
              >
                {uploadMut.isPending ? 'Uploading…' :
                  (file ? 'Upload Document' : 'Select Document')}
              </Button>

              <Button
                variant="outlined"
                size="large"
                onClick={(e) => {
                  e.stopPropagation()
                  if (batchFileInputRef.current) {
                    console.log('Triggering batch file input click via ref')
                    batchFileInputRef.current.click()
                  } else {
                    console.error('Batch file input ref not found')
                    setNotif({
                      open: true,
                      message: 'Batch file input not found. Please refresh the page and try again.',
                      severity: 'error'
                    })
                  }
                }}
              >
                Select Multiple Files
              </Button>

              {file && (
                <Button
                  variant="outlined"
                  size="large"
                  onClick={(e) => {
                    e.stopPropagation()
                    clearFileSelection()
                  }}
                >
                  Clear Selection
                </Button>
              )}
            </Box>
          </Box>

          <input
            id="file-input"
            type="file"
            hidden
            onChange={handleFileChange}
            accept=".pdf,.docx,.doc,.txt,.md,.html,.htm,.json,.csv,.xml"
          />

          <input
            ref={batchFileInputRef}
            id="batch-file-input"
            type="file"
            multiple
            hidden
            onChange={handleMultipleFileChange}
            accept=".pdf,.docx,.doc,.txt,.md,.html,.htm,.json,.csv,.xml"
          />
        </AuthenticatedSectionCard>

        {/* Batch Upload Section */}
        {files.length > 0 && (
          <AuthenticatedSectionCard
            title={`Batch Upload (${files.length} files)`}
            description="Review the selected files, start the upload, and inspect per-file results."
            sx={{ mb: 3, border: '1px solid', borderColor: 'primary.main' }}
          >

            <Box mb={2}>
              <Typography variant="body2" color="textSecondary" gutterBottom>
                Selected files for batch upload:
              </Typography>

              <List dense>
                {files.map((file, index) => (
                  <ListItem key={index} sx={{ py: 0.5 }}>
                    <ListItemIcon>
                      <Article />
                    </ListItemIcon>
                    <ListItemText
                      primary={file.name}
                      secondary={`${(file.size / 1024 / 1024).toFixed(2)} MB`}
                    />
                    <ListItemSecondaryAction>
                      <IconButton
                        edge="end"
                        size="small"
                        onClick={() => {
                          setFiles(files.filter((_, i) => i !== index))
                        }}
                      >
                        <Close />
                      </IconButton>
                    </ListItemSecondaryAction>
                  </ListItem>
                ))}
              </List>
            </Box>

            <Box display="flex" gap={2} flexWrap="wrap">
              <Button
                variant="contained"
                color="primary"
                onClick={handleBatchUpload}
                disabled={batchUploadMut.isPending}
                startIcon={batchUploadMut.isPending ? <CircularProgress size={20} /> : <CloudUpload />}
              >
                {batchUploadMut.isPending ? 'Uploading...' : `Upload ${files.length} Files`}
              </Button>

              <Button
                variant="outlined"
                onClick={() => {
                  setFiles([])
                  setBatchResults({})
                  setUploadProgress({})
                }}
              >
                Clear Selection
              </Button>
            </Box>

            {/* Batch Upload Results */}
            {Object.keys(batchResults).length > 0 && (
              <Box mt={3}>
                <Typography variant="subtitle1" gutterBottom>
                  Upload Results:
                </Typography>

                <List dense>
                  {Object.entries(batchResults).map(([filename, result]) => (
                    <ListItem key={filename} sx={{ py: 0.5 }}>
                      <ListItemIcon>
                        {result.success ? (
                          <GameChip
                            label="Success"
                            color="success"
                            size="small"
                            icon={<CloudUpload />}
                          />
                        ) : (
                          <GameChip
                            label="Failed"
                            color="error"
                            size="small"
                            icon={<Close />}
                          />
                        )}
                      </ListItemIcon>
                      <ListItemText
                        primary={filename}
                        secondary={result.message}
                      />
                    </ListItem>
                  ))}
                </List>
              </Box>
            )}
          </AuthenticatedSectionCard>
        )}

        {/* Search and View Controls */}
        <Box sx={{ mb: 3 }}>
          <GameSearchFilterPanel
            searchPlaceholder="Search content..."
            searchValue={searchQuery}
            onSearchChange={setSearchQuery}
            searchAriaLabel="Search content"
            filters={[
              {
                key: 'agent',
                label: 'Filter by',
                value: filterAgent,
                onChange: setFilterAgent,
                options: [
                  { value: 'all', label: 'All Content' },
                  { value: 'ecosystem', label: 'Ecosystem Only' },
                  ...agents.map((a) => ({
                    value: String(a.id),
                    label: `Agent: ${a.name}`
                  })),
                ],
                width: { xs: 12, sm: 6, md: 3 },
              },
              {
                key: 'category',
                label: 'Category',
                value: filterCategory,
                onChange: setFilterCategory,
                options: [
                  { value: 'all', label: 'All Categories' },
                  ...categories.map((cat) => ({
                    value: cat.slug,
                    label: cat.name,
                  })),
                ],
                width: { xs: 12, sm: 6, md: 3 },
              },
            ]}
            sx={{ mb: 2 }}
          />
          <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
            <ViewModeToggle
              value={viewMode}
              onChange={(mode) => setViewModeUser(mode === 'list' ? 'list' : 'grid')}
              modes={['grid', 'list']}
              showLabels
            />
          </Box>
        </Box>

        <AuthenticatedSectionCard
          title="Content Library"
          description="Browse uploaded documents in grid or list mode, then inspect, reprocess, download, or delete them."
          sx={{ mb: 3 }}
        >
          {/* Content Display */}
          {filteredContent.length === 0 ? (
            <Box textAlign="center" py={8}>
              <Storage sx={{ fontSize: 80, color: 'text.secondary', mb: 2 }} />
              <Typography variant="h6" color="textSecondary" gutterBottom>
                No content found
              </Typography>
              <Typography variant="body2" color="textSecondary">
                {searchQuery ? 'Try adjusting your search' : 'Upload your first document to get started'}
              </Typography>
            </Box>
          ) : viewMode === 'grid' ? (
            <Grid container spacing={3}>
              {filteredContent.map((item) => {
                const agent = agents.find((a) => a.id === item.agent_id)
                const extendedItem = extendedContent.find(ext => ext.id === item.id)
                return (
                  <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={item.id}>
                    <DocumentCard
                      document={{
                        id: item.id,
                        filename: item.filename,
                        file_size_bytes: extendedItem?.file_size_bytes || 0,
                        uploaded_at: item.uploaded_at,
                        agent_id: item.agent_id,
                        agent_name: extendedItem?.agent_name || 'Unknown',
                        resource_refs: item.resource_refs,
                        vector_processing_status: item.vector_processing_status,
                        vector_document_id: item.vector_document_id,
                        vector_collection_id: item.vector_collection_id,
                        vector_processed_at: item.vector_processed_at,
                        vector_processing_error: item.vector_processing_error,
                        chunk_count: extendedItem?.chunk_count,
                        total_tokens: extendedItem?.total_tokens,
                        embedding_model_used: extendedItem?.embedding_model_used,
                        collection_name: extendedItem?.collection_name,
                        embedding_dimension: extendedItem?.embedding_dimension,
                        summary: item.summary || undefined
                      }}
                      viewMode="content"
                      onView={handleViewFile}
                      onProcessForVector={handleProcessForVector}
                      onDelete={handleDelete}
                      showActions={true}
                    />
                  </Grid>
                )
              })}
            </Grid>
          ) : (
            <ContentTableView
              content={filteredContent}
              extendedContent={extendedContent}
              agents={agents}
              categories={categories}
              sortField={sortField}
              sortDirection={sortDirection}
              onSort={handleSort}
              onView={handleViewFile}
              onProcessForVector={handleProcessForVector}
              onDownload={handleDownload}
              onDelete={handleDelete}
              isDeleting={deleteMut.isPending}
              ecosystemSlug={ecosystemSlug}
            />
          )}

          {/* Pagination */}
          <Box sx={{ mt: 2 }}>
            <TablePagination
              component="div"
              count={totalContent}
              page={page}
              onPageChange={(_, newPage) => setPage(newPage)}
              rowsPerPage={rowsPerPage}
              onRowsPerPageChange={(e) => {
                setRowsPerPage(parseInt(e.target.value, 10))
                setPage(0)
              }}
              rowsPerPageOptions={[25, 50, 100, 200]}
            />
          </Box>
        </AuthenticatedSectionCard>

        {/* Vector Processing Controls */}
        {selectedContentForProcessing && (
          <VectorProcessingControls
            open={showVectorProcessing}
            onClose={() => {
              setShowVectorProcessing(false)
              setSelectedContentForProcessing(null)
            }}
            contentId={selectedContentForProcessing.id}
            filename={selectedContentForProcessing.filename}
            currentStatus={selectedContentForProcessing.vector_processing_status}
            ecosystemDefaults={ecosystemDefaults}
            agents={agents}
            selectedAgentId={selectedContentForProcessing.agent_id || undefined}
            onAgentChange={(agentId) => {
              if (selectedContentForProcessing) {
                setSelectedContentForProcessing({
                  ...selectedContentForProcessing,
                  agent_id: agentId || 0
                });
              }
            }}
          />
        )}

        {/* Document Details Dialog */}
        {selectedContent && (
          <DocumentDetailsDialog
            open={showDetailsDialog}
            onClose={() => {
              setShowDetailsDialog(false)
              setSelectedContent(null)
            }}
            ecosystemSlug={ecosystemSlug}
            document={{
              id: selectedContent.id,
              filename: selectedContent.filename,
              slug: selectedContent.slug,
              category: selectedContent.category,
              hero_image_url: selectedContent.hero_image_url,
              file_size_bytes: extendedContent.find(ext => ext.id === selectedContent.id)?.file_size_bytes || 0,
              uploaded_at: selectedContent.uploaded_at,
              agent_id: selectedContent.agent_id,
              agent_name: extendedContent.find(ext => ext.id === selectedContent.id)?.agent_name || 'Unknown',
              vector_processing_status: selectedContent.vector_processing_status,
              vector_document_id: selectedContent.vector_document_id,
              vector_collection_id: selectedContent.vector_collection_id,
              vector_processed_at: selectedContent.vector_processed_at,
              vector_processing_error: selectedContent.vector_processing_error,
              chunk_count: extendedContent.find(ext => ext.id === selectedContent.id)?.chunk_count,
              total_tokens: extendedContent.find(ext => ext.id === selectedContent.id)?.total_tokens,
              embedding_model_used: extendedContent.find(ext => ext.id === selectedContent.id)?.embedding_model_used,
              collection_name: extendedContent.find(ext => ext.id === selectedContent.id)?.collection_name,
              embedding_dimension: extendedContent.find(ext => ext.id === selectedContent.id)?.embedding_dimension,
              summary: selectedContent.summary || undefined
            }}
            viewMode="content"
            onProcessForVector={handleProcessForVector}
            onReprocess={handleProcessForVector}
            onDelete={handleDelete}
          />
        )}

        <Snackbar
          open={notif.open}
          autoHideDuration={3000}
          onClose={() => setNotif((n) => ({ ...n, open: false }))}
        >
          <Alert
            severity={notif.severity}
            onClose={() => setNotif((n) => ({ ...n, open: false }))}
          >
            {notif.message}
          </Alert>
        </Snackbar>
    </Box>
  )
}

