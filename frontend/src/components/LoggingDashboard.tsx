import React, { useCallback, useEffect, useState } from 'react'
import BarChartIcon from '@mui/icons-material/BarChart'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import ClearIcon from '@mui/icons-material/Clear'
import DownloadIcon from '@mui/icons-material/Download'
import ErrorIcon from '@mui/icons-material/Error'
import InfoIcon from '@mui/icons-material/Info'
import LinkIcon from '@mui/icons-material/Link'
import PieChartIcon from '@mui/icons-material/PieChart'
import RefreshIcon from '@mui/icons-material/Refresh'
import TableChartIcon from '@mui/icons-material/TableChart'
import TimelineIcon from '@mui/icons-material/Timeline'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import ViewIcon from '@mui/icons-material/Visibility'
import WarningIcon from '@mui/icons-material/Warning'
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
  LinearProgress,
  List,
  ListItem,
  ListItemText,
  MenuItem,
  Pagination,
  Paper,
  Select,
  Stack,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import {
  ArcElement,
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Legend,
  LineElement,
  LinearScale,
  PointElement,
  Title,
  Tooltip as ChartTooltip
} from 'chart.js'
import { LogExportFormat, api, exportTenantLogs, getLogEntries } from '../api'
import { formatDateTime } from '../utils/dateTime'
import { ErrorCategory, extractErrorInfo } from '../utils/errorHandling'
import { useEcosystem } from './EcosystemProvider'
import { LoggingChartsGrid } from './logging/LoggingCharts'
import { NavigableLink, NavigableLinkGroup } from './logging/NavigableLink'
import { RelatedLogsViewer } from './logging/RelatedLogsViewer'
import { SimilarIssuesFinder } from './logging/SimilarIssuesFinder'
import { useSession } from './SessionManager'
import { GameChip, GameDataTable, GameDialog, GameTooltip } from './game'

// Register Chart.js components (for legacy compatibility if needed)
ChartJS.register(
  CategoryScale,
  LinearScale,
  BarElement,
  Title,
  ChartTooltip,
  Legend,
  ArcElement,
  PointElement,
  LineElement
)

// Map log level strings to Python logging integers
// Python logging levels: DEBUG=10, INFO=20, WARNING=30, ERROR=40, CRITICAL=50
const minLevelMap: Record<string, number> = {
  'ALL': 0,      // Show all logs
  'DEBUG': 10,
  'INFO': 20,
  'WARNING': 30,
  'ERROR': 40,
  'CRITICAL': 50
}

interface LogEntry {
  id: string
  log_id?: string  // Unique identifier for detailed context
  has_details?: boolean  // Flag indicating if detailed context is available
  timestamp: string
  level: 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL'
  message: string
  category?: string
  error_type?: string  // Top-level error type for filtering
  statusCode?: number
  requestId?: string
  context?: Record<string, any>
  duration?: number
  logger?: string
  event_type?: string
  user_id?: string
  ecosystem_id?: string
  agent_id?: string
  conversation_id?: string
  session_id?: string
  provider?: string
  model?: string
  tokens_used?: number
  memory_message_count?: number
  memory_context?: Record<string, any>
  message_context?: Record<string, any>
  agent_context?: Record<string, any>
  request_context?: Record<string, any>
  trace_id?: string  // Distributed trace ID
  span_id?: string   // Span ID within trace
  workflow_id?: string  // Workflow execution context
  task_id?: string      // Task/execution ID
}

interface ErrorStats {
  total: number
  byCategory: Record<string, number>
  byStatusCode: Record<string, number>
  recentErrors: LogEntry[]
}

interface PerformanceStats {
  avgResponseTime: number
  totalRequests: number
  successRate: number
  successfulRequests?: number
  requestErrorCount?: number
  slowestEndpoints: Array<{ endpoint: string; avgTime: number; count: number }>
}

interface ChatStats {
  totalSessions: number
  totalToolCalls: number
  toolErrorRate: number
  totalTokenUsage: number
}

// Helper function to parse structured log data
const parseStructuredLog = (logData: any, originalId?: string): LogEntry => {
  
  // Extract basic fields
  const timestamp = logData.timestamp || ''
  let level = logData.level || 'INFO'
  const message = logData.message || ''
  const logger = logData.logger || ''
  
  // Convert numeric level to string if needed
  if (typeof level === 'number') {
    const levelMap: Record<number, string> = {
      10: 'DEBUG',
      20: 'INFO',
      30: 'WARNING', 
      40: 'ERROR',
      50: 'CRITICAL'
    }
    level = levelMap[level] || 'INFO'
  } else if (typeof level === 'string') {
    level = level.toUpperCase()
  } else {
    level = 'INFO'
  }
  
  // Extract enhanced fields
  const log_id = logData.log_id
  const has_details = logData.has_details || false
  const event_type = logData.event_type
  const category = logData.category
  
  // Extract context fields
  const user_id = logData.user_id
  const ecosystem_id = logData.ecosystem_id
  const agent_id = logData.agent_id
  const conversation_id = logData.conversation_id
  const session_id = logData.session_id
  const provider = logData.provider
  const model = logData.model
  const requestId = logData.request_id
  
  // Extract performance metrics
  const duration = logData.duration_ms || logData.duration
  const statusCode = logData.status_code
  const tokens_used = logData.tokens_used
  const memory_message_count = logData.memory_message_count
  const memory_context = logData.memory_context
  const message_context = logData.message_context
  const agent_context = logData.agent_context
  const request_context = logData.request_context
  
  return {
    id: originalId || log_id || `log-${Date.now()}`,
    log_id: log_id,
    has_details: has_details,
    timestamp,
    level: level as 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL',
    message,
    category,
    statusCode,
    requestId,
    duration,
    logger,
    event_type,
    user_id,
    ecosystem_id,
    agent_id,
    conversation_id,
    session_id,
    provider,
    model,
    tokens_used,
    memory_message_count,
    memory_context,
    message_context,
    agent_context,
    request_context,
    context: logData
  }
}

export default function LoggingDashboard() {
  const ecosystem = useEcosystem()  // Get full ecosystem context
  const { user } = useSession()  // Get user for superuser check
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [filteredLogs, setFilteredLogs] = useState<LogEntry[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  
  // Multi-ecosystem support
  const [selectedView, setSelectedView] = useState<'current' | 'all' | 'global'>('current')
  const [userEcosystems, setUserEcosystems] = useState<Array<{id: number, name: string, slug: string}>>([])
  const [loadingEcosystems, setLoadingEcosystems] = useState(false)

  // Cross-ecosystem views are only allowed on the Admin ecosystem (id=1), and only for superusers.
  const canUseCrossEcosystemViews = Boolean(ecosystem?.id === 1 && user?.is_superuser)

  // Enforce boundaries: outside ecosystem 1, always show only the current ecosystem logs.
  useEffect(() => {
    if (!canUseCrossEcosystemViews && selectedView !== 'current') {
      setSelectedView('current')
    }
  }, [canUseCrossEcosystemViews, selectedView])
  
  // Modal state for detailed log viewing
  const [selectedLog, setSelectedLog] = useState<LogEntry | null>(null)
  const [detailModalOpen, setDetailModalOpen] = useState(false)
  const [logDetails, setLogDetails] = useState<any>(null)
  const [loadingDetails, setLoadingDetails] = useState(false)
  const [modalTab, setModalTab] = useState<'details' | 'similar' | 'related'>('details')
  
  // Load persisted filter preferences from localStorage
  const loadPersistedFilters = () => {
    const storageKey = 'loggingDashboardFilters'
    try {
      const saved = localStorage.getItem(storageKey)
      if (saved) {
        return JSON.parse(saved)
      }
    } catch (e) {
      console.warn('Failed to load persisted filters:', e)
    }
    // Default values
    return {
      levelFilter: 'WARNING', // Default to showing warnings and errors (user can filter to all/errors if needed)
      categoryFilter: 'ALL',
      errorTypeFilter: 'ALL',
      searchTerm: '',
      timeRange: '1h',
      customStartDate: '',
      customEndDate: '',
      loggerFilter: 'ALL',
      eventTypeFilter: 'ALL',
      workflowIdFilter: '',
      pageSize: 100
    }
  }

  const persistedFilters = loadPersistedFilters()

  // Filters
  const [levelFilter, setLevelFilter] = useState<string>(persistedFilters.levelFilter)
  const [categoryFilter, setCategoryFilter] = useState<string>(persistedFilters.categoryFilter)
  const [errorTypeFilter, setErrorTypeFilter] = useState<string>(persistedFilters.errorTypeFilter)
  const [searchTerm, setSearchTerm] = useState(persistedFilters.searchTerm)
  const [timeRange, setTimeRange] = useState(persistedFilters.timeRange)
  const [customStartDate, setCustomStartDate] = useState<string>(persistedFilters.customStartDate)
  const [customEndDate, setCustomEndDate] = useState<string>(persistedFilters.customEndDate)
  const [loggerFilter, setLoggerFilter] = useState<string>(persistedFilters.loggerFilter)
  const [eventTypeFilter, setEventTypeFilter] = useState<string>(persistedFilters.eventTypeFilter)
  const [workflowIdFilter, setWorkflowIdFilter] = useState<string>(persistedFilters.workflowIdFilter)
  
  // Pagination
  const [page, setPage] = useState(0)
  const [pageSize, setPageSize] = useState(persistedFilters.pageSize)
  const [totalCount, setTotalCount] = useState(0)
  
  // Sorting
  const [sortField, setSortField] = useState<keyof LogEntry>('timestamp')
  const [sortDirection, setSortDirection] = useState<'asc' | 'desc'>('desc') // Default to desc for latest first
  
  // View mode (table vs charts)
  const [viewMode, setViewMode] = useState<'table' | 'charts'>('table')
  const [chartType, setChartType] = useState<'category' | 'level' | 'errorType' | 'timeline' | 'performance'>('category')
  
  // Analytics data for enhanced charts
  const [analytics, setAnalytics] = useState<any>(null)
  const [analyticsLoading, setAnalyticsLoading] = useState(false)
  
  // Stats
  const [errorStats, setErrorStats] = useState<ErrorStats>({
    total: 0,
    byCategory: {},
    byStatusCode: {},
    recentErrors: []
  })
  const [performanceStats, setPerformanceStats] = useState<PerformanceStats>({
    avgResponseTime: 0,
    totalRequests: 0,
    successRate: 0,
    successfulRequests: 0,
    requestErrorCount: 0,
    slowestEndpoints: []
  })
  
  const [chatStats, setChatStats] = useState<ChatStats>({
    totalSessions: 0,
    totalToolCalls: 0,
    toolErrorRate: 0,
    totalTokenUsage: 0
  })

  const totalLogsInRange = (() => {
    // Prefer analytics when available (counts ALL logs matching filters, not just current page).
    const fromAnalytics = Number(analytics?.total_count)
    if (!Number.isNaN(fromAnalytics) && fromAnalytics >= 0) return fromAnalytics
    // Fallback: pagination total (backend reported total for current query)
    if (typeof totalCount === 'number' && totalCount >= 0) return totalCount
    return 0
  })()

  // Fetch user's ecosystems for selector
  useEffect(() => {
    const fetchUserEcosystems = async () => {
      setLoadingEcosystems(true)
      try {
        const response = await api.get('/api/user/ecosystems')
        setUserEcosystems(response.data)
      } catch (err) {
        console.error('Error fetching user ecosystems:', err)
      } finally {
        setLoadingEcosystems(false)
      }
    }
    
    if (user && canUseCrossEcosystemViews) {
      fetchUserEcosystems()
    }
  }, [user, canUseCrossEcosystemViews])

  // Calculate date range based on timeRange selector
  const getDateRange = useCallback(() => {
    if (timeRange === 'custom') {
      return {
        start_date: customStartDate || undefined,
        end_date: customEndDate || undefined
      }
    }
    
    const now = new Date()
    let start_date: string | undefined
    
    switch (timeRange) {
      case '15m':
        start_date = new Date(now.getTime() - 15 * 60 * 1000).toISOString()
        break
      case '1h':
        start_date = new Date(now.getTime() - 60 * 60 * 1000).toISOString()
        break
      case '6h':
        start_date = new Date(now.getTime() - 6 * 60 * 60 * 1000).toISOString()
        break
      case '24h':
        start_date = new Date(now.getTime() - 24 * 60 * 60 * 1000).toISOString()
        break
      case '7d':
        start_date = new Date(now.getTime() - 7 * 24 * 60 * 60 * 1000).toISOString()
        break
      case '30d':
        start_date = new Date(now.getTime() - 30 * 24 * 60 * 60 * 1000).toISOString()
        break
      default:
        start_date = undefined
    }
    
    return { start_date, end_date: undefined }
  }, [timeRange, customStartDate, customEndDate])

  const fetchLogs = useCallback(async () => {
    setLoading(true)
    setError(null)
    
    try {
      // Calculate pagination offset
      const offset = page * pageSize
      
      // Get date range
      const dateRange = getDateRange()
      
      let response
      
      // Build filter params for backend
      const filterParams: any = {
        min_level: minLevelMap[levelFilter] || 0,
        limit: pageSize,
        offset,
        ...dateRange
      }
      
      // Add all filters (backend now supports them)
      if (errorTypeFilter !== 'ALL') {
        filterParams.error_category = errorTypeFilter
      }
      if (categoryFilter !== 'ALL') {
        filterParams.category = categoryFilter
      }
      if (loggerFilter !== 'ALL') {
        filterParams.logger = loggerFilter
      }
      if (searchTerm) {
        filterParams.search_term = searchTerm
      }
      if (workflowIdFilter) {
        filterParams.workflow_id = workflowIdFilter
      }
      // Note: eventTypeFilter not yet supported by backend (would need JSON context query)
      
      // Route to correct endpoint based on selected view
      if (canUseCrossEcosystemViews && selectedView === 'global') {
        // Superuser global view
        response = await api.get('/api/logging/global/logs', {
          params: filterParams
        })
      } else if (canUseCrossEcosystemViews && selectedView === 'all') {
        // Multi-ecosystem view
        response = await api.get('/api/logging/my-ecosystems/logs', {
          params: filterParams
        })
      } else {
        // Single ecosystem view (current)
        if (!ecosystem?.id) {
          setError('No ecosystem selected')
          return
        }
        response = await getLogEntries({ 
          ecosystem_id: ecosystem.id,
          ...filterParams
        })
      }
      
      console.log('Log response:', response.data) // Debug log
      
      // Handle tenant-specific response structure
      const logEntries = response.data?.logs || []
      const summary = response.data?.summary
      const total = response.data?.total || response.data?.total_count || 0
      
      // Update total count for pagination
      setTotalCount(total)
      
      // Stats are calculated separately from ALL logs (see fetchStats function)
      // Don't calculate stats from filtered logs here
      
      console.log('Log entries to process:', logEntries) // Debug log
      
      // Transform the data to match LogEntry interface
      const transformedLogs: LogEntry[] = logEntries.map((log: any) => {
        // Convert numeric level to string
        let level = log.level
        if (typeof level === 'number') {
          const levelMap: Record<number, string> = {
            10: 'DEBUG',
            20: 'INFO',
            30: 'WARNING',
            40: 'ERROR',
            50: 'CRITICAL'
          }
          level = levelMap[level] || 'INFO'
        } else if (typeof level === 'string') {
          level = level.toUpperCase()
        } else {
          level = 'INFO'
        }
        
        // Parse timestamp properly
        let timestamp = log.timestamp
        if (timestamp) {
          try {
            // Ensure it's a valid ISO string
            const date = new Date(timestamp)
            if (!isNaN(date.getTime())) {
              timestamp = date.toISOString()
            } else {
              timestamp = new Date().toISOString()
            }
          } catch {
            timestamp = new Date().toISOString()
          }
        } else {
          timestamp = new Date().toISOString()
        }
        
        return {
          id: log.log_id || log.id || `log-${Date.now()}-${Math.random()}`,
          log_id: log.log_id || log.id,
          has_details: log.has_details || false,
          timestamp,
          level: level as 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL',
          message: log.message || 'No message',
          category: log.category || 'system',
          error_type: log.error_type || undefined,  // Top-level for filtering
          logger: log.logger || 'system',
          event_type: log.error_type || log.category || 'system',
          severity: log.severity || 'medium',
          duration: log.duration_ms || undefined,
          trace_id: log.trace_id,
          span_id: log.span_id,
          user_id: log.user_id,
          agent_id: log.agent_id,
          conversation_id: log.conversation_id,
          workflow_id: log.workflow_id,
          task_id: log.task_id,
          context: {
            ...log.context,
            error_type: log.error_type,
            request_id: log.request_id,
            user_id: log.user_id,
            agent_id: log.agent_id,
            conversation_id: log.conversation_id,
            workflow_id: log.workflow_id,
            task_id: log.task_id,
            provider: log.provider,
            model: log.model,
            operation_name: log.context?.operation_name,
            success: log.context?.success
          }
        }
      })
      
      setLogs(transformedLogs)
      
      // Stats are calculated separately from ALL logs (see fetchStats function)
      
    } catch (err: any) {
      console.error('Error fetching logs:', err) // Debug log
      setError(err.message || 'Failed to fetch logs')
    } finally {
      setLoading(false)
    }
  }, [ecosystem?.id, levelFilter, categoryFilter, errorTypeFilter, loggerFilter, searchTerm, workflowIdFilter, selectedView, canUseCrossEcosystemViews, page, pageSize, getDateRange])

  // Fetch stats from analytics endpoint (server-side aggregations for accuracy and performance)
  const fetchStats = useCallback(async () => {
    if (!ecosystem?.id) return
    
    try {
      const dateRange = getDateRange()
      const params: any = {
        min_level: 0, // Always use ALL logs for comprehensive stats
        ...dateRange
      }
      
      // Apply other filters (category, logger, etc.) but not level
      if (categoryFilter !== 'ALL') {
        params.category = categoryFilter
      }
      if (loggerFilter !== 'ALL') {
        params.logger = loggerFilter
      }
      if (searchTerm) {
        params.search_term = searchTerm
      }
      
      // Use analytics endpoint for server-side aggregations (efficient and accurate)
      const response = await api.get(`/api/logging/tenant/${ecosystem.id}/analytics`, { params })
      const analyticsResp = response.data
      setAnalytics(analyticsResp)
      
      // Extract performance metrics
      const perf = analyticsResp.performance || {}
      setPerformanceStats({
        avgResponseTime: perf.avg_response_time_ms || 0,
        totalRequests: perf.total_requests || 0,
        successRate: perf.success_rate || 0,
        successfulRequests: perf.successful_requests || 0,
        requestErrorCount: perf.request_error_count || 0,
        slowestEndpoints: [] // Could be added to analytics endpoint if needed
      })
      
      // Extract error stats
      const errors = analyticsResp.errors || {}
      setErrorStats({
        total: errors.total || 0,
        byCategory: errors.by_category || {},
        byStatusCode: {}, // Not currently in analytics, could be added
        recentErrors: analyticsResp.top_errors || []
      })
      
      // Extract chat and tool stats
      const chat = analyticsResp.chat || {}
      setChatStats({
        // Prefer the more intuitive field if present.
        totalSessions: chat.active_conversations ?? chat.total_sessions ?? 0,
        totalToolCalls: chat.total_tool_calls || 0,
        toolErrorRate: chat.tool_error_rate || 0,
        totalTokenUsage: chat.token_usage_logs || 0
      })
    } catch (err: any) {
      console.error('Error fetching stats:', err)
      // Don't set error state for stats - it's not critical
    }
  }, [ecosystem?.id, categoryFilter, loggerFilter, searchTerm, getDateRange])

  const fetchLogDetails = useCallback(async (logId: string) => {
    setLoadingDetails(true)
    try {
      const response = await fetch(`/api/logging/details/${logId}`, {
        credentials: 'include',
      })
      if (response.ok) {
        const details = await response.json()
        setLogDetails(details)
      } else {
        setError('Failed to fetch log details')
      }
    } catch (err: any) {
      setError(err.message || 'Failed to fetch log details')
    } finally {
      setLoadingDetails(false)
    }
  }, [])

  const handleViewDetails = useCallback(async (log: LogEntry) => {
    setSelectedLog(log)
    setDetailModalOpen(true)
    setLogDetails(null)
    
    if (log.log_id) {
      await fetchLogDetails(log.log_id)
    }
  }, [fetchLogDetails])

  const handleCloseModal = useCallback(() => {
    setDetailModalOpen(false)
    setSelectedLog(null)
    setLogDetails(null)
  }, [])

  const calculateStats = useCallback((logEntries: LogEntry[]) => {
    const errors = logEntries.filter(log => log.level === 'ERROR')
    const requests = logEntries.filter(log => log.message.includes('Request'))
    
    // Chat-specific stats
    const chatLogs = logEntries.filter(log => log.logger === 'chat')
    const chatSessions = chatLogs.filter(log => log.context?.event_type === 'request_started')
    const toolCalls = chatLogs.filter(log => log.context?.event_type === 'tool_called')
    const toolErrors = chatLogs.filter(log => log.context?.event_type === 'tool_error')
    const tokenUsage = chatLogs.filter(log => log.context?.event_type === 'token_usage')
    
    // Error stats
    const byCategory: Record<string, number> = {}
    const byStatusCode: Record<string, number> = {}
    
    errors.forEach(error => {
      if (error.category) {
        byCategory[error.category] = (byCategory[error.category] || 0) + 1
      }
      if (error.statusCode) {
        byStatusCode[error.statusCode.toString()] = (byStatusCode[error.statusCode.toString()] || 0) + 1
      }
    })
    
    setErrorStats({
      total: errors.length,
      byCategory,
      byStatusCode,
      recentErrors: errors.slice(0, 10)
    })
    
    // Performance stats
    const completedRequests = requests.filter(req => req.duration)
    const avgResponseTime = completedRequests.length > 0 
      ? completedRequests.reduce((sum, req) => sum + (req.duration || 0), 0) / completedRequests.length
      : 0
    
    const successRequests = requests.filter(req => !req.message.includes('failed'))
    const successRate = requests.length > 0 ? (successRequests.length / requests.length) * 100 : 0
    
    setPerformanceStats({
      avgResponseTime,
      totalRequests: requests.length,
      successRate,
      slowestEndpoints: [] // Would be calculated from real data
    })
    
    // Store chat stats for display
    setChatStats({
      totalSessions: chatSessions.length,
      totalToolCalls: toolCalls.length,
      toolErrorRate: toolCalls.length > 0 ? (toolErrors.length / toolCalls.length) * 100 : 0,
      totalTokenUsage: tokenUsage.length
    })
  }, [])

  // NOTE: With server-side pagination, we should NOT do client-side filtering
  // as it breaks the pagination counts. The filters below are disabled.
  // TODO: Move these filters to the backend API calls for proper pagination support.
  const applyFilters = useCallback(() => {
    // With server-side pagination, display the logs directly from API
    // No client-side filtering - the backend handles filtering via query params
    let filtered = logs
    
    // Sort the results (TODO: This should also be server-side for proper pagination)
    filtered.sort((a, b) => {
      let aValue: any = a[sortField]
      let bValue: any = b[sortField]
      
      // Handle different data types for sorting
      if (sortField === 'timestamp') {
        aValue = new Date(aValue as string).getTime()
        bValue = new Date(bValue as string).getTime()
      } else if (typeof aValue === 'string' && typeof bValue === 'string') {
        aValue = aValue.toLowerCase()
        bValue = bValue.toLowerCase()
      } else if (typeof aValue === 'number' && typeof bValue === 'number') {
        // Numbers sort naturally
      } else {
        // Convert to string for other types
        aValue = String(aValue || '').toLowerCase()
        bValue = String(bValue || '').toLowerCase()
      }
      
      if (sortDirection === 'asc') {
        return aValue < bValue ? -1 : aValue > bValue ? 1 : 0
      } else {
        return aValue > bValue ? -1 : aValue < bValue ? 1 : 0
      }
    })
    
    setFilteredLogs(filtered)
  }, [logs, sortField, sortDirection])

  useEffect(() => {
    fetchLogs()
    fetchStats() // Fetch stats separately from ALL logs
  }, [fetchLogs, fetchStats])

  // Persist filter preferences to localStorage whenever they change
  useEffect(() => {
    const storageKey = 'loggingDashboardFilters'
    try {
      localStorage.setItem(storageKey, JSON.stringify({
        levelFilter,
        categoryFilter,
        errorTypeFilter,
        searchTerm,
        timeRange,
        customStartDate,
        customEndDate,
        loggerFilter,
        eventTypeFilter,
        workflowIdFilter,
        pageSize
      }))
    } catch (e) {
      console.warn('Failed to persist filters:', e)
    }
  }, [levelFilter, categoryFilter, errorTypeFilter, searchTerm, timeRange, customStartDate, customEndDate, loggerFilter, eventTypeFilter, workflowIdFilter, pageSize])

  // Reset page to 0 when filters change (but not when page itself changes)
  useEffect(() => {
    setPage(0)
  }, [levelFilter, categoryFilter, errorTypeFilter, loggerFilter, searchTerm, workflowIdFilter, timeRange, customStartDate, customEndDate, pageSize, selectedView])

  useEffect(() => {
    applyFilters()
  }, [applyFilters])

  const getLevelColor = (level: string) => {
    switch (level) {
      case 'ERROR': return 'error'
      case 'WARNING': return 'warning'
      case 'INFO': return 'info'
      case 'DEBUG': return 'default'
      default: return 'default'
    }
  }

  const getLevelIcon = (level: string) => {
    switch (level) {
      case 'ERROR': return <ErrorIcon />
      case 'WARNING': return <WarningIcon />
      case 'INFO': return <InfoIcon />
      case 'DEBUG': return <InfoIcon />
      default: return <InfoIcon />
    }
  }

  const clearLogs = () => {
    setLogs([])
    setFilteredLogs([])
  }
  
  const clearFilters = () => {
    setLevelFilter('ALL')
    setCategoryFilter('ALL')
    setErrorTypeFilter('ALL')
    setLoggerFilter('ALL')
    setEventTypeFilter('ALL')
    setWorkflowIdFilter('')
    setSearchTerm('')
    setTimeRange('1h')
    setCustomStartDate('')
    setCustomEndDate('')
    setPageSize(100)
    setPage(0)
  }
  
  const fetchAnalytics = useCallback(async () => {
    if (viewMode !== 'charts' || !ecosystem) return
    
    setAnalyticsLoading(true)
    try {
      const dateRange = getDateRange()
      const params: any = {
        min_level: 0, // Analytics always use ALL logs for comprehensive stats
        ...dateRange
      }
      
      if (categoryFilter !== 'ALL') params.category = categoryFilter
      if (errorTypeFilter !== 'ALL') params.error_category = errorTypeFilter
      if (loggerFilter !== 'ALL') params.logger = loggerFilter
      if (searchTerm) params.search_term = searchTerm
      
      // Analytics are always scoped to the current ecosystem (tenant endpoint).
      // Cross-ecosystem aggregation is intentionally not supported here.
      const response = await api.get(`/api/logging/tenant/${ecosystem.id}/analytics`, { params })
      setAnalytics(response.data)
    } catch (error: any) {
      console.error('Error fetching analytics:', error)
      setAnalytics(null)
    } finally {
      setAnalyticsLoading(false)
    }
  }, [ecosystem, viewMode, categoryFilter, errorTypeFilter, loggerFilter, searchTerm, getDateRange, selectedView])
  
  useEffect(() => {
    if (viewMode === 'charts') {
      fetchAnalytics()
    }
  }, [viewMode, fetchAnalytics])

  const downloadLogs = () => {
    const logText = filteredLogs.map(log =>
      `${log.timestamp} [${log.level}] ${log.message}`
    ).join('\n')

    const blob = new Blob([logText], { type: 'text/plain' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `logs-${new Date().toISOString()}.txt`
    a.click()
    URL.revokeObjectURL(url)
  }

  const [exportLoading, setExportLoading] = useState(false)

  const handleExportLogs = async (format: LogExportFormat) => {
    if (!ecosystem?.id) {
      setError('No ecosystem selected for export')
      return
    }

    setExportLoading(true)
    try {
      const dateRange = getDateRange()
      await exportTenantLogs(ecosystem.id, format, {
        start_date: dateRange.start_date,
        end_date: dateRange.end_date,
        error_category: errorTypeFilter !== 'ALL' ? errorTypeFilter : undefined,
        category: categoryFilter !== 'ALL' ? categoryFilter : undefined,
        logger: loggerFilter !== 'ALL' ? loggerFilter : undefined,
        min_level: minLevelMap[levelFilter] || 0,
        limit: 1000  // Export up to 1000 logs
      })
    } catch (err: any) {
      console.error('Export failed:', err)
      setError(`Export failed: ${err.message || 'Unknown error'}`)
    } finally {
      setExportLoading(false)
    }
  }

  const cleanLogs = async () => {
    try {
      // SEC-008: Auth is now via httpOnly cookies (sent via credentials: 'include')
      const response = await fetch('/api/logs/clean', {
        method: 'POST',
        credentials: 'include', // Cookies handle auth
      })
      
      if (response.ok) {
        const result = await response.json()
        alert(`Logs cleaned successfully! Kept ${result.kept_entries} entries, removed ${result.removed_entries} invalid entries.`)
        fetchLogs() // Refresh the logs
      } else {
        alert('Failed to clean logs')
      }
    } catch (error) {
      console.error('Error cleaning logs:', error)
      alert('Error cleaning logs')
    }
  }

  // Helper function to format timestamp
  const formatLogTimestamp = (timestamp: string) => {
    return formatDateTime(timestamp)
  }

  const handleSort = (field: keyof LogEntry) => {
    if (sortField === field) {
      setSortDirection(sortDirection === 'asc' ? 'desc' : 'asc')
    } else {
      setSortField(field)
      setSortDirection('desc')
    }
  }

  const getSortIcon = (field: keyof LogEntry) => {
    if (sortField !== field) return null
    return sortDirection === 'asc' ? '↑' : '↓'
  }

  // Only show full-page loading on initial load (no logs yet)
  if (loading && logs.length === 0 && !error) {
    return (
      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', p: 6, minHeight: 400 }}>
        <CircularProgress size={40} sx={{ mb: 2 }} />
        <Typography variant="body1" color="text.secondary">
          Loading logging dashboard...
        </Typography>
      </Box>
    )
  }

  return (
    <Box sx={{ p: 3 }}>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
        <Typography variant="h4">
          Logging Dashboard
        </Typography>
        <Box sx={{ display: 'flex', gap: 2, alignItems: 'center' }}>
          {/* Ecosystem Selector (superuser-only, admin ecosystem only) */}
          {canUseCrossEcosystemViews && (
            <FormControl sx={{ minWidth: 200 }} size="small">
              <InputLabel>View Logs For</InputLabel>
              <Select
                value={selectedView}
                onChange={(e) => setSelectedView(e.target.value as 'current' | 'all' | 'global')}
                label="View Logs For"
                disabled={loadingEcosystems}
              >
                <MenuItem value="current">
                  Current Ecosystem ({ecosystem?.name || 'None'})
                </MenuItem>
                <MenuItem value="all">All Ecosystems</MenuItem>
                <MenuItem value="global">Global (System-wide)</MenuItem>
              </Select>
            </FormControl>
          )}
          <Button
            variant="outlined"
            startIcon={<RefreshIcon />}
            onClick={fetchLogs}
            disabled={loading}
          >
            {loading ? 'Refreshing...' : 'Refresh Logs'}
          </Button>
        </Box>
      </Box>
      
      {error && (
        <Alert severity="error" sx={{ mb: 2 }}>
          {error}
        </Alert>
      )}
      
      {/* Overview Stats - Compact Row */}
      <Paper sx={{ p: 2, mb: 3 }}>
        <Grid container spacing={2} alignItems="center">
          {/* Total Logs */}
          <Grid item xs={6} sm={3} md={2}>
            <Box sx={{ textAlign: 'center' }}>
              <Typography variant="h4" sx={{ fontWeight: 600 }}>
                {totalLogsInRange.toLocaleString()}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                Total Logs
              </Typography>
            </Box>
          </Grid>

          {/* Error Count */}
          <Grid item xs={6} sm={3} md={2}>
            <Box sx={{ textAlign: 'center' }}>
              <Typography variant="h4" sx={{ fontWeight: 600, color: errorStats.total > 0 ? 'error.main' : 'text.primary' }}>
                {errorStats.total.toLocaleString()}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                Errors
              </Typography>
            </Box>
          </Grid>

          {/* Success Rate */}
          <Grid item xs={6} sm={3} md={2}>
            <Box sx={{ textAlign: 'center' }}>
              <Typography variant="h4" sx={{ fontWeight: 600, color: 'success.main' }}>
                {performanceStats.totalRequests > 0 ? `${performanceStats.successRate.toFixed(0)}%` : '—'}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                Success Rate
              </Typography>
            </Box>
          </Grid>

          {/* Avg Duration */}
          <Grid item xs={6} sm={3} md={2}>
            <Box sx={{ textAlign: 'center' }}>
              <Typography variant="h4" sx={{ fontWeight: 600 }}>
                {performanceStats.avgResponseTime > 0 ? `${performanceStats.avgResponseTime.toFixed(0)}` : '—'}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                Avg ms
              </Typography>
            </Box>
          </Grid>

          {/* Conversations */}
          <Grid item xs={6} sm={3} md={2}>
            <Box sx={{ textAlign: 'center' }}>
              <Typography variant="h4" sx={{ fontWeight: 600, color: 'primary.main' }}>
                {chatStats.totalSessions}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                Conversations
              </Typography>
            </Box>
          </Grid>

          {/* Tool Calls */}
          <Grid item xs={6} sm={3} md={2}>
            <Box sx={{ textAlign: 'center' }}>
              <Typography variant="h4" sx={{ fontWeight: 600, color: 'info.main' }}>
                {chatStats.totalToolCalls}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                Tool Calls
              </Typography>
            </Box>
          </Grid>
        </Grid>
      </Paper>
      
      {/* View Mode Toggle */}
      <Paper sx={{ p: 2, mb: 2 }}>
        <Box sx={{ display: 'flex', gap: 2, alignItems: 'center', justifyContent: 'space-between' }}>
          <Box sx={{ display: 'flex', gap: 1 }}>
            <Button
              variant={viewMode === 'table' ? 'contained' : 'outlined'}
              startIcon={<TableChartIcon />}
              onClick={() => setViewMode('table')}
            >
              Table View
            </Button>
            <Button
              variant={viewMode === 'charts' ? 'contained' : 'outlined'}
              startIcon={<BarChartIcon />}
              onClick={() => setViewMode('charts')}
            >
              Chart View
            </Button>
          </Box>
          
          {viewMode === 'charts' && (
            <FormControl size="small" sx={{ minWidth: 200 }}>
              <InputLabel>Chart Type</InputLabel>
              <Select
                value={chartType}
                onChange={(e) => setChartType(e.target.value as any)}
                label="Chart Type"
              >
                <MenuItem value="category">Errors by Category</MenuItem>
                <MenuItem value="level">Logs by Level</MenuItem>
                <MenuItem value="errorType">Errors by Type</MenuItem>
                <MenuItem value="timeline">Timeline (Hourly)</MenuItem>
                <MenuItem value="performance">Performance (Response Times)</MenuItem>
              </Select>
            </FormControl>
          )}
        </Box>
      </Paper>
      
      {/* Filters - Organized Layout */}
      <Paper sx={{ p: 2, mb: 3 }}>
        {/* Row 1: Primary Filters */}
        <Grid container spacing={2} alignItems="center" sx={{ mb: 2 }}>
          <Grid item xs={6} sm={4} md={2}>
            <FormControl fullWidth size="small">
              <InputLabel>Time Range</InputLabel>
              <Select
                value={timeRange}
                onChange={(e) => setTimeRange(e.target.value)}
                label="Time Range"
              >
                <MenuItem value="15m">Last 15 min</MenuItem>
                <MenuItem value="1h">Last hour</MenuItem>
                <MenuItem value="6h">Last 6 hours</MenuItem>
                <MenuItem value="24h">Last 24 hours</MenuItem>
                <MenuItem value="7d">Last 7 days</MenuItem>
                <MenuItem value="30d">Last 30 days</MenuItem>
                <MenuItem value="custom">Custom...</MenuItem>
              </Select>
            </FormControl>
          </Grid>

          <Grid item xs={6} sm={4} md={2}>
            <FormControl fullWidth size="small">
              <InputLabel>Level</InputLabel>
              <Select
                value={levelFilter}
                onChange={(e) => setLevelFilter(e.target.value)}
                label="Level"
              >
                <MenuItem value="ALL">All Levels</MenuItem>
                <MenuItem value="ERROR">Errors Only</MenuItem>
                <MenuItem value="WARNING">Warnings+</MenuItem>
                <MenuItem value="INFO">Info+</MenuItem>
                <MenuItem value="DEBUG">Debug+</MenuItem>
              </Select>
            </FormControl>
          </Grid>

          <Grid item xs={6} sm={4} md={2}>
            <FormControl fullWidth size="small">
              <InputLabel>Category</InputLabel>
              <Select
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                label="Category"
              >
                <MenuItem value="ALL">All Categories</MenuItem>
                <MenuItem divider sx={{ my: 0.5, borderColor: 'divider' }} disabled>
                  <Typography variant="caption" color="text.secondary">— Operations —</Typography>
                </MenuItem>
                <MenuItem value="llm">LLM Calls</MenuItem>
                <MenuItem value="conversation">Conversations</MenuItem>
                <MenuItem value="tool">Tool Execution</MenuItem>
                <MenuItem value="memory">Memory</MenuItem>
                <MenuItem value="social">Social</MenuItem>
                <MenuItem divider sx={{ my: 0.5, borderColor: 'divider' }} disabled>
                  <Typography variant="caption" color="text.secondary">— System —</Typography>
                </MenuItem>
                <MenuItem value="system">System</MenuItem>
                <MenuItem value="performance">Performance</MenuItem>
                <MenuItem value="scheduler">Scheduler</MenuItem>
                <MenuItem divider sx={{ my: 0.5, borderColor: 'divider' }} disabled>
                  <Typography variant="caption" color="text.secondary">— Errors —</Typography>
                </MenuItem>
                <MenuItem value="server_error">Server Error</MenuItem>
                <MenuItem value="client_error">Client Error</MenuItem>
                <MenuItem value="network_error">Network Error</MenuItem>
                <MenuItem value="database_error">Database Error</MenuItem>
              </Select>
            </FormControl>
          </Grid>

          <Grid item xs={6} sm={4} md={3}>
            <TextField
              fullWidth
              size="small"
              label="Search"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Search message or context..."
              InputProps={{
                sx: { pr: searchTerm ? 0 : undefined }
              }}
            />
          </Grid>

          <Grid item xs={12} sm={8} md={3}>
            <Box sx={{ display: 'flex', gap: 1 }}>
              <Button
                variant="contained"
                startIcon={<RefreshIcon />}
                onClick={fetchLogs}
                disabled={loading}
                sx={{ flex: 1 }}
              >
                {loading ? 'Loading...' : 'Refresh'}
              </Button>
              <GameTooltip title="Clear all filters">
                <Button
                  variant="outlined"
                  onClick={clearFilters}
                  sx={{ minWidth: 'auto', px: 1.5 }}
                >
                  <ClearIcon />
                </Button>
              </GameTooltip>
            </Box>
          </Grid>
        </Grid>

        {/* Row 2: Advanced Filters (collapsible feel via lighter styling) */}
        <Box sx={{ pt: 1, borderTop: 1, borderColor: 'divider' }}>
          <Grid container spacing={2} alignItems="center">
            <Grid item xs={6} sm={4} md={2}>
              <FormControl fullWidth size="small">
                <InputLabel>Error Type</InputLabel>
                <Select
                  value={errorTypeFilter}
                  onChange={(e) => setErrorTypeFilter(e.target.value)}
                  label="Error Type"
                >
                  <MenuItem value="ALL">All Types</MenuItem>
                  <MenuItem value="llm_error">LLM Error</MenuItem>
                  <MenuItem value="tool_error">Tool Error</MenuItem>
                  <MenuItem value="database_error">Database</MenuItem>
                  <MenuItem value="external_api_error">External API</MenuItem>
                  <MenuItem value="validation_error">Validation</MenuItem>
                  <MenuItem value="auth_error">Auth</MenuItem>
                  <MenuItem value="permission_error">Permission</MenuItem>
                  <MenuItem value="rate_limit_error">Rate Limit</MenuItem>
                </Select>
              </FormControl>
            </Grid>

            <Grid item xs={6} sm={4} md={2}>
              <FormControl fullWidth size="small">
                <InputLabel>Logger</InputLabel>
                <Select
                  value={loggerFilter}
                  onChange={(e) => setLoggerFilter(e.target.value)}
                  label="Logger"
                >
                  <MenuItem value="ALL">All Loggers</MenuItem>
                  <MenuItem value="modules.scheduler">Scheduler</MenuItem>
                  <MenuItem value="chat">Chat</MenuItem>
                  <MenuItem value="api">API</MenuItem>
                  <MenuItem value="providers">Providers</MenuItem>
                  <MenuItem value="middleware">Middleware</MenuItem>
                </Select>
              </FormControl>
            </Grid>

            <Grid item xs={6} sm={4} md={2}>
              <TextField
                fullWidth
                size="small"
                label="Workflow ID"
                value={workflowIdFilter}
                onChange={(e) => setWorkflowIdFilter(e.target.value)}
                placeholder="wf-..."
              />
            </Grid>

            <Grid item xs={6} sm={4} md={2}>
              <FormControl fullWidth size="small">
                <InputLabel>Page Size</InputLabel>
                <Select
                  value={pageSize}
                  onChange={(e) => setPageSize(Number(e.target.value))}
                  label="Page Size"
                >
                  <MenuItem value={50}>50</MenuItem>
                  <MenuItem value={100}>100</MenuItem>
                  <MenuItem value={200}>200</MenuItem>
                  <MenuItem value={500}>500</MenuItem>
                </Select>
              </FormControl>
            </Grid>

            <Grid item xs={12} sm={8} md={4}>
              <Box sx={{ display: 'flex', gap: 1, justifyContent: 'flex-end' }}>
                <GameTooltip title="Export as Markdown for AI analysis">
                  <Button
                    variant="outlined"
                    size="small"
                    startIcon={<DownloadIcon />}
                    onClick={() => handleExportLogs('markdown')}
                    disabled={exportLoading || !ecosystem?.id}
                  >
                    MD
                  </Button>
                </GameTooltip>
                <GameTooltip title="Export as JSON">
                  <Button
                    variant="outlined"
                    size="small"
                    startIcon={<DownloadIcon />}
                    onClick={() => handleExportLogs('json')}
                    disabled={exportLoading || !ecosystem?.id}
                  >
                    JSON
                  </Button>
                </GameTooltip>
              </Box>
            </Grid>
          </Grid>
        </Box>
      </Paper>
      
      {/* Custom Date Range (only show if custom selected) */}
      {timeRange === 'custom' && (
        <Paper sx={{ p: 2, mb: 3 }}>
          <Grid container spacing={2} alignItems="center">
            <Grid item xs={12} md={3}>
              <TextField
                fullWidth
                size="small"
                label="Start Date"
                type="datetime-local"
                value={customStartDate}
                onChange={(e) => setCustomStartDate(e.target.value)}
                InputLabelProps={{ shrink: true }}
              />
            </Grid>
            <Grid item xs={12} md={3}>
              <TextField
                fullWidth
                size="small"
                label="End Date"
                type="datetime-local"
                value={customEndDate}
                onChange={(e) => setCustomEndDate(e.target.value)}
                InputLabelProps={{ shrink: true }}
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <Typography variant="caption" color="text.secondary">
                Leave end date empty to include all logs up to now
              </Typography>
            </Grid>
          </Grid>
        </Paper>
      )}
      
      {/* Pagination and Info */}
      <Paper sx={{ p: 2, mb: 3 }}>
        <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={2}>
          <Typography variant="body2" color="text.secondary">
            Showing {logs.length > 0 ? (page * pageSize) + 1 : 0}-{Math.min((page + 1) * pageSize, totalCount)} of {totalCount} logs
          </Typography>
          <Pagination 
            count={Math.ceil(totalCount / pageSize)} 
            page={page + 1} 
            onChange={(e, newPage) => setPage(newPage - 1)}
            color="primary"
            showFirstButton
            showLastButton
          />
        </Stack>
      </Paper>
      
      {/* Enhanced Chart View */}
      {viewMode === 'charts' && (
        <Box>
          <LoggingChartsGrid analytics={analytics} loading={analyticsLoading} />
        </Box>
      )}
      
      {/* Logs Table */}
      {viewMode === 'table' && (
        <GameDataTable
          data={filteredLogs}
          getRowKey={(log: any) => log.id}
          sortColumn={sortField}
          sortDirection={sortDirection}
          onSortChange={(column) => handleSort(column as any)}
          columns={[
            {
              key: 'timestamp',
              label: 'Timestamp',
              sortable: true,
              render: (_v, log: any) => formatLogTimestamp(log.timestamp),
            },
            {
              key: 'level',
              label: 'Level',
              sortable: true,
              render: (_v, log: any) => (
                <GameChip
                  icon={getLevelIcon(log.level)}
                  label={log.level}
                  color={getLevelColor(log.level) as any}
                  size="small"
                />
              ),
            },
            ...(selectedView === 'all' || selectedView === 'global'
              ? [
                  {
                    key: 'ecosystem_id',
                    label: 'Ecosystem',
                    render: (_v: unknown, log: any) =>
                      log.ecosystem_id ? (
                        <GameChip
                          label={`Ecosystem ${log.ecosystem_id}`}
                          size="small"
                          variant="outlined"
                          color="primary"
                        />
                      ) : (
                        <GameChip
                          label="System"
                          size="small"
                          variant="outlined"
                          color="default"
                        />
                      ),
                  },
                ]
              : []),
            {
              key: 'message',
              label: 'Message',
              sortable: true,
              render: (_v, log: any) =>
                log.message && log.message.length > 100 ? (
                  <GameTooltip title={log.message} arrow>
                    <span style={{ cursor: 'help' }}>
                      {log.message.substring(0, 100)}...
                    </span>
                  </GameTooltip>
                ) : (
                  log.message
                ),
            },
            {
              key: 'category',
              label: 'Category',
              sortable: true,
              render: (_v, log: any) =>
                log.category ? (
                  <GameChip label={log.category} size="small" variant="outlined" />
                ) : null,
            },
            {
              key: 'duration',
              label: 'Duration',
              sortable: true,
              render: (_v, log: any) => (log.duration ? `${log.duration}ms` : ''),
            },
            {
              key: 'details',
              label: 'Details',
              render: (_v, log: any) => (
                <IconButton onClick={() => handleViewDetails(log)}>
                  <ViewIcon />
                </IconButton>
              ),
            },
          ]}
        />
      )}
      
      {/* Bottom Pagination (Table View) */}
      {viewMode === 'table' && filteredLogs.length > 0 && (
        <Paper sx={{ p: 2, mt: 2 }}>
          <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={2}>
            <Typography variant="body2" color="text.secondary">
              Showing {logs.length > 0 ? (page * pageSize) + 1 : 0}-{Math.min((page + 1) * pageSize, totalCount)} of {totalCount} logs
            </Typography>
            <Pagination 
              count={Math.ceil(totalCount / pageSize)} 
              page={page + 1} 
              onChange={(e, newPage) => setPage(newPage - 1)}
              color="primary"
              showFirstButton
              showLastButton
            />
          </Stack>
        </Paper>
      )}
      
      {viewMode === 'table' && filteredLogs.length === 0 && !loading && (
        <Paper sx={{ p: 6, textAlign: 'center' }}>
          <InfoIcon sx={{ fontSize: 48, color: 'text.disabled', mb: 2 }} />
          <Typography variant="h6" color="text.secondary" gutterBottom>
            No logs found
          </Typography>
          <Typography variant="body2" color="text.disabled" sx={{ mb: 3 }}>
            {levelFilter !== 'ALL' || categoryFilter !== 'ALL' || searchTerm
              ? 'Try adjusting your filters or expanding the time range.'
              : `No logs recorded in the selected time range (${timeRange}).`
            }
          </Typography>
          <Box sx={{ display: 'flex', gap: 1, justifyContent: 'center' }}>
            {(levelFilter !== 'ALL' || categoryFilter !== 'ALL' || searchTerm) && (
              <Button variant="outlined" size="small" onClick={clearFilters}>
                Clear Filters
              </Button>
            )}
            <Button variant="outlined" size="small" onClick={fetchLogs}>
              Refresh
            </Button>
          </Box>
        </Paper>
      )}

      {viewMode === 'table' && loading && (
        <Paper sx={{ p: 6, textAlign: 'center' }}>
          <CircularProgress size={32} sx={{ mb: 2 }} />
          <Typography variant="body2" color="text.secondary">
            Loading logs...
          </Typography>
        </Paper>
      )}

      {/* Log Details Modal */}
      <GameDialog compat 
        open={detailModalOpen} 
        onClose={handleCloseModal}
        maxWidth="lg"
        fullWidth
      >
        <DialogTitle>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <ViewIcon />
            <Typography variant="h6">Log Details</Typography>
          </Box>
          
          {/* Tabs */}
          <Tabs value={modalTab} onChange={(_, value) => setModalTab(value)} sx={{ mt: 2 }}>
            <Tab value="details" label="Details" icon={<ViewIcon />} iconPosition="start" />
            <Tab value="similar" label="Similar Issues" icon={<TrendingUpIcon />} iconPosition="start" />
            <Tab value="related" label="Related Logs" icon={<LinkIcon />} iconPosition="start" />
          </Tabs>
        </DialogTitle>
        <DialogContent>
          {selectedLog && (
            <Box>
              {/* Details Tab */}
              {modalTab === 'details' && (
                <Box>
              {/* Basic Log Info */}
              <Card sx={{ mb: 2 }}>
                <CardContent>
                  <Typography variant="h6" gutterBottom>Basic Information</Typography>
                  <Grid container spacing={2}>
                    <Grid item xs={6}>
                      <Typography variant="body2" color="textSecondary">Timestamp</Typography>
                      <Typography variant="body1">{formatLogTimestamp(selectedLog.timestamp)}</Typography>
                    </Grid>
                    <Grid item xs={6}>
                      <Typography variant="body2" color="textSecondary">Level</Typography>
                      <GameChip
                        icon={getLevelIcon(selectedLog.level)}
                        label={selectedLog.level}
                        color={getLevelColor(selectedLog.level) as any}
                        size="small"
                      />
                    </Grid>
                    <Grid item xs={12}>
                      <Typography variant="body2" color="textSecondary">Message</Typography>
                      <Typography variant="body1" sx={{ fontFamily: 'monospace', fontSize: '0.95rem' }}>
                        {selectedLog.message}
                      </Typography>
                    </Grid>
                    <Grid item xs={6}>
                      <Typography variant="body2" color="textSecondary">Category</Typography>
                      <GameChip label={selectedLog.category} size="small" variant="outlined" />
                    </Grid>
                    <Grid item xs={6}>
                      <Typography variant="body2" color="textSecondary">Logger</Typography>
                      <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>{selectedLog.logger}</Typography>
                    </Grid>
                    {selectedLog.severity && (
                      <Grid item xs={6}>
                        <Typography variant="body2" color="textSecondary">Severity</Typography>
                        <GameChip 
                          label={selectedLog.severity} 
                          size="small" 
                          color={selectedLog.severity === 'critical' ? 'error' : selectedLog.severity === 'high' ? 'warning' : 'default'}
                        />
                      </Grid>
                    )}
                    {selectedLog.duration && (
                      <Grid item xs={6}>
                        <Typography variant="body2" color="textSecondary">Duration</Typography>
                        <Typography variant="body1">{selectedLog.duration.toFixed(2)}ms</Typography>
                      </Grid>
                    )}
                  </Grid>
                </CardContent>
              </Card>

              {/* Error Details (Traceback, File Location) */}
              {(logDetails?.traceback || logDetails?.error_type || logDetails?.logger) && (
                <Card sx={{ mb: 2 }}>
                  <CardContent>
                    <Typography variant="h6" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1, color: 'error.main' }}>
                      <ErrorIcon />
                      Error Details
                    </Typography>
                    <Grid container spacing={2}>
                      {logDetails.error_type && (
                        <Grid item xs={12} md={6}>
                          <Typography variant="body2" color="textSecondary">Error Type</Typography>
                          <GameChip label={logDetails.error_type} color="error" size="small" />
                        </Grid>
                      )}
                      {logDetails.logger && (
                        <Grid item xs={12} md={6}>
                          <Typography variant="body2" color="textSecondary">Logger</Typography>
                          <Typography variant="body1" sx={{ fontFamily: 'monospace', fontSize: '0.85rem' }}>
                            {logDetails.logger}
                          </Typography>
                        </Grid>
                      )}
                      {logDetails.pathname && (
                        <Grid item xs={12} md={8}>
                          <Typography variant="body2" color="textSecondary">File</Typography>
                          <Typography variant="body1" sx={{ fontFamily: 'monospace', fontSize: '0.85rem' }}>
                            {logDetails.pathname}
                          </Typography>
                        </Grid>
                      )}
                      {logDetails.lineno && (
                        <Grid item xs={6} md={2}>
                          <Typography variant="body2" color="textSecondary">Line</Typography>
                          <Typography variant="body1" sx={{ fontFamily: 'monospace', fontWeight: 'bold' }}>
                            {logDetails.lineno}
                          </Typography>
                        </Grid>
                      )}
                      {logDetails.funcName && (
                        <Grid item xs={6} md={2}>
                          <Typography variant="body2" color="textSecondary">Function</Typography>
                          <Typography variant="body1" sx={{ fontFamily: 'monospace', fontSize: '0.85rem' }}>
                            {logDetails.funcName}
                          </Typography>
                        </Grid>
                      )}
                      {logDetails.traceback && (
                        <Grid item xs={12}>
                          <Typography variant="body2" color="textSecondary" gutterBottom>Stack Trace</Typography>
                          <Box sx={{
                            backgroundColor: 'var(--game-surface-dark)',
                            border: '1px solid var(--game-danger)',
                            borderRadius: 'var(--game-radius-sm)',
                            p: 2,
                            maxHeight: '400px',
                            overflow: 'auto',
                            fontFamily: 'monospace',
                            fontSize: '0.75rem',
                            whiteSpace: 'pre-wrap',
                            wordBreak: 'break-word',
                            lineHeight: 1.6
                          }}>
                            {logDetails.traceback}
                          </Box>
                        </Grid>
                      )}
                    </Grid>
                  </CardContent>
                </Card>
              )}

              {/* Context Information */}
              {selectedLog.context && Object.keys(selectedLog.context).filter(k => selectedLog.context[k] != null).length > 0 && (
                <Card sx={{ mb: 2 }}>
                  <CardContent>
                    <Typography variant="h6" gutterBottom>Context</Typography>
                    <Grid container spacing={2}>
                      {selectedLog.context.request_id && (
                        <Grid item xs={12}>
                          <Typography variant="body2" color="textSecondary">Request ID</Typography>
                          <Typography variant="body1" sx={{ fontFamily: 'monospace', fontSize: '0.85rem' }}>
                            {selectedLog.context.request_id}
                          </Typography>
                        </Grid>
                      )}
                      {selectedLog.context.operation_name && (
                        <Grid item xs={12}>
                          <Typography variant="body2" color="textSecondary">Operation</Typography>
                          <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                            {selectedLog.context.operation_name}
                          </Typography>
                        </Grid>
                      )}
                      {selectedLog.context.provider && (
                        <Grid item xs={6}>
                          <Typography variant="body2" color="textSecondary">Provider</Typography>
                          <Typography variant="body1">{selectedLog.context.provider}</Typography>
                        </Grid>
                      )}
                      {selectedLog.context.model && (
                        <Grid item xs={6}>
                          <Typography variant="body2" color="textSecondary">Model</Typography>
                          <Typography variant="body1">{selectedLog.context.model}</Typography>
                        </Grid>
                      )}
                      {selectedLog.context.user_id && (
                        <Grid item xs={6}>
                          <Typography variant="body2" color="textSecondary">User ID</Typography>
                          <Typography variant="body1">{selectedLog.context.user_id}</Typography>
                        </Grid>
                      )}
                      {selectedLog.context.agent_id && (
                        <Grid item xs={6}>
                          <Typography variant="body2" color="textSecondary">Agent ID</Typography>
                          <Typography variant="body1">{selectedLog.context.agent_id}</Typography>
                        </Grid>
                      )}
                      {selectedLog.context.conversation_id && (
                        <Grid item xs={6}>
                          <Typography variant="body2" color="textSecondary">Conversation ID</Typography>
                          <Typography variant="body1">{selectedLog.context.conversation_id}</Typography>
                        </Grid>
                      )}
                      {selectedLog.context.error_type && (
                        <Grid item xs={6}>
                          <Typography variant="body2" color="textSecondary">Error Type</Typography>
                          <GameChip label={selectedLog.context.error_type} size="small" color="error" variant="outlined" />
                        </Grid>
                      )}
                      {typeof selectedLog.context.success !== 'undefined' && (
                        <Grid item xs={6}>
                          <Typography variant="body2" color="textSecondary">Success</Typography>
                          <GameChip 
                            label={selectedLog.context.success ? 'Yes' : 'No'} 
                            size="small" 
                            color={selectedLog.context.success ? 'success' : 'error'}
                          />
                        </Grid>
                      )}
                    </Grid>
                  </CardContent>
                </Card>
              )}

              {/* Context Information */}
              {logDetails && (
                <Card sx={{ mb: 2 }}>
                  <CardContent>
                    <Typography variant="h6" gutterBottom>Detailed Context</Typography>
                    
                    {/* Conversation Context */}
                    {logDetails.detailed_context?.conversation_context && typeof logDetails.detailed_context.conversation_context === 'object' && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 'bold', color: 'primary.main' }}>
                          Conversation Context
                        </Typography>
                        <Grid container spacing={1}>
                          {Object.entries(logDetails.detailed_context.conversation_context).map(([key, value]) => (
                            <Grid item xs={6} key={key}>
                              <Typography variant="body2" color="textSecondary">
                                {key.replace(/_/g, ' ').toUpperCase()}
                              </Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {String(value)}
                              </Typography>
                            </Grid>
                          ))}
                        </Grid>
                      </Box>
                    )}

                    {/* LLM Context */}
                    {logDetails.detailed_context?.llm_context && typeof logDetails.detailed_context.llm_context === 'object' && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 'bold', color: 'primary.main' }}>
                          LLM Context
                        </Typography>
                        <Grid container spacing={1}>
                          {Object.entries(logDetails.detailed_context.llm_context).map(([key, value]) => (
                            <Grid item xs={6} key={key}>
                              <Typography variant="body2" color="textSecondary">
                                {key.replace(/_/g, ' ').toUpperCase()}
                              </Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {String(value)}
                              </Typography>
                            </Grid>
                          ))}
                        </Grid>
                      </Box>
                    )}

                    {/* Tool Context */}
                    {logDetails.detailed_context?.tool_context && typeof logDetails.detailed_context.tool_context === 'object' && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 'bold', color: 'primary.main' }}>
                          Tool Usage
                        </Typography>
                        <Grid container spacing={1}>
                          {Object.entries(logDetails.detailed_context.tool_context).map(([key, value]) => (
                            <Grid item xs={12} key={key}>
                              <Typography variant="body2" color="textSecondary">
                                {key.replace(/_/g, ' ').toUpperCase()}
                              </Typography>
                              {key === 'tool_input' || key === 'tool_output' ? (
                                <Box sx={{ 
                                  backgroundColor: 'background.paper',
                                  border: '1px solid',
                                  borderColor: 'divider',
                                  p: 1,
                                  borderRadius: 1,
                                  fontSize: '12px',
                                  overflow: 'auto',
                                  maxHeight: '150px',
                                  my: 0.5,
                                  fontFamily: 'monospace'
                                }}>
                                  {String(value)}
                                </Box>
                              ) : (
                                <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                  {String(value)}
                                </Typography>
                              )}
                            </Grid>
                          ))}
                        </Grid>
                      </Box>
                    )}

                    {/* Performance Metrics */}
                    {logDetails.detailed_context?.duration_ms && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 'bold', color: 'primary.main' }}>
                          Performance Metrics
                        </Typography>
                        <Grid container spacing={1}>
                          <Grid item xs={6}>
                            <Typography variant="body2" color="textSecondary">Duration</Typography>
                            <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                              {logDetails.detailed_context.duration_ms}ms
                            </Typography>
                          </Grid>
                          {logDetails.detailed_context.tokens_used && (
                            <Grid item xs={6}>
                              <Typography variant="body2" color="textSecondary">Tokens Used</Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {logDetails.detailed_context.tokens_used}
                              </Typography>
                            </Grid>
                          )}
                          {logDetails.detailed_context.memory_message_count && (
                            <Grid item xs={6}>
                              <Typography variant="body2" color="textSecondary">Memory Messages</Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {logDetails.detailed_context.memory_message_count}
                              </Typography>
                            </Grid>
                          )}
                        </Grid>
                      </Box>
                    )}

                    {/* Memory Context */}
                    {logDetails.detailed_context?.memory_context && typeof logDetails.detailed_context.memory_context === 'object' && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 'bold', color: 'primary.main' }}>
                          Memory Context
                        </Typography>
                        <Grid container spacing={1}>
                          {Object.entries(logDetails.detailed_context.memory_context).map(([key, value]) => (
                            <Grid item xs={6} key={key}>
                              <Typography variant="body2" color="textSecondary">
                                {key.replace(/_/g, ' ').toUpperCase()}
                              </Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {String(value)}
                              </Typography>
                            </Grid>
                          ))}
                        </Grid>
                      </Box>
                    )}

                    {/* Message Context */}
                    {logDetails.detailed_context?.message_context && typeof logDetails.detailed_context.message_context === 'object' && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 'bold', color: 'primary.main' }}>
                          Message Context
                        </Typography>
                        <Grid container spacing={1}>
                          {Object.entries(logDetails.detailed_context.message_context).map(([key, value]) => (
                            <Grid item xs={12} key={key}>
                              <Typography variant="body2" color="textSecondary">
                                {key.replace(/_/g, ' ').toUpperCase()}
                              </Typography>
                              {key === 'user_message' || key === 'agent_response' ? (
                                <Box sx={{ 
                                  backgroundColor: 'background.paper',
                                  border: '1px solid',
                                  borderColor: 'divider',
                                  p: 1,
                                  borderRadius: 1,
                                  fontSize: '12px',
                                  overflow: 'auto',
                                  maxHeight: '150px',
                                  my: 0.5,
                                  fontFamily: 'monospace'
                                }}>
                                  {String(value)}
                                </Box>
                              ) : (
                                <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                  {String(value)}
                                </Typography>
                              )}
                            </Grid>
                          ))}
                        </Grid>
                      </Box>
                    )}

                    {/* Agent Context */}
                    {logDetails.detailed_context?.agent_context && typeof logDetails.detailed_context.agent_context === 'object' && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 'bold', color: 'primary.main' }}>
                          Agent Context
                        </Typography>
                        <Grid container spacing={1}>
                          {Object.entries(logDetails.detailed_context.agent_context).map(([key, value]) => (
                            <Grid item xs={12} key={key}>
                              <Typography variant="body2" color="textSecondary">
                                {key.replace(/_/g, ' ').toUpperCase()}
                              </Typography>
                              {key === 'agent_persona' ? (
                                <Box sx={{ 
                                  backgroundColor: 'background.paper',
                                  border: '1px solid',
                                  borderColor: 'divider',
                                  p: 1,
                                  borderRadius: 1,
                                  fontSize: '12px',
                                  overflow: 'auto',
                                  maxHeight: '150px',
                                  my: 0.5,
                                  fontFamily: 'monospace'
                                }}>
                                  {String(value)}
                                </Box>
                              ) : (
                                <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                  {String(value)}
                                </Typography>
                              )}
                            </Grid>
                          ))}
                        </Grid>
                      </Box>
                    )}

                    {/* Request Context */}
                    {logDetails.detailed_context?.request_context && typeof logDetails.detailed_context.request_context === 'object' && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 'bold', color: 'primary.main' }}>
                          Request Context
                        </Typography>
                        <Grid container spacing={1}>
                          {Object.entries(logDetails.detailed_context.request_context).map(([key, value]) => (
                            <Grid item xs={6} key={key}>
                              <Typography variant="body2" color="textSecondary">
                                {key.replace(/_/g, ' ').toUpperCase()}
                              </Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {String(value)}
                              </Typography>
                            </Grid>
                          ))}
                        </Grid>
                      </Box>
                    )}

                    {/* User and Ecosystem Info */}
                    {(logDetails.detailed_context?.user_id || logDetails.detailed_context?.ecosystem_id || logDetails.detailed_context?.agent_id || logDetails.detailed_context?.conversation_id) && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 'bold', color: 'primary.main' }}>
                          Context Information
                        </Typography>
                        <Grid container spacing={1}>
                          {logDetails.detailed_context?.user_id && (
                            <Grid item xs={6}>
                              <Typography variant="body2" color="textSecondary">User ID</Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {logDetails.detailed_context.user_id}
                              </Typography>
                            </Grid>
                          )}
                          {logDetails.detailed_context?.ecosystem_id && (
                            <Grid item xs={6}>
                              <Typography variant="body2" color="textSecondary">Ecosystem ID</Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {logDetails.detailed_context.ecosystem_id}
                              </Typography>
                            </Grid>
                          )}
                          {logDetails.detailed_context?.agent_id && (
                            <Grid item xs={6}>
                              <Typography variant="body2" color="textSecondary">Agent ID</Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {logDetails.detailed_context.agent_id}
                              </Typography>
                            </Grid>
                          )}
                          {logDetails.detailed_context?.conversation_id && (
                            <Grid item xs={6}>
                              <Typography variant="body2" color="textSecondary">Conversation ID</Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {logDetails.detailed_context.conversation_id}
                              </Typography>
                            </Grid>
                          )}
                          {logDetails.detailed_context?.session_id && (
                            <Grid item xs={6}>
                              <Typography variant="body2" color="textSecondary">Session ID</Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {logDetails.detailed_context.session_id}
                              </Typography>
                            </Grid>
                          )}
                          {logDetails.detailed_context?.provider && (
                            <Grid item xs={6}>
                              <Typography variant="body2" color="textSecondary">Provider</Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {logDetails.detailed_context.provider}
                              </Typography>
                            </Grid>
                          )}
                          {logDetails.detailed_context?.model && (
                            <Grid item xs={6}>
                              <Typography variant="body2" color="textSecondary">Model</Typography>
                              <Typography variant="body1" sx={{ fontFamily: 'monospace' }}>
                                {logDetails.detailed_context.model}
                              </Typography>
                            </Grid>
                          )}
                        </Grid>
                      </Box>
                    )}

                    {/* Raw Log Data */}
                    <Box sx={{ mb: 2 }}>
                      <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 'bold', color: 'primary.main' }}>
                        Raw Log Data
                      </Typography>
                      <Box sx={{ 
                        backgroundColor: 'background.paper',
                        border: '1px solid',
                        borderColor: 'divider',
                        p: 1.5,
                        borderRadius: 1,
                        fontSize: '12px',
                        overflow: 'auto',
                        maxHeight: '200px',
                        my: 0.5,
                        whiteSpace: 'pre-wrap',
                        fontFamily: 'monospace'
                      }}>
                        {JSON.stringify(logDetails.detailed_context, null, 2)}
                      </Box>
                    </Box>

                    {/* Additional Context */}
                    {logDetails.detailed_context && typeof logDetails.detailed_context === 'object' && Object.entries(logDetails.detailed_context).filter(([key, value]) => 
                      !['conversation_context', 'llm_context', 'tool_context', 'request_context'].includes(key)
                    ).length > 0 && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 'bold', color: 'primary.main' }}>
                          Additional Context
                        </Typography>
                        <List>
                          {Object.entries(logDetails.detailed_context).filter(([key, value]) => 
                            !['conversation_context', 'llm_context', 'tool_context', 'request_context'].includes(key)
                          ).map(([key, value]) => (
                            <ListItem key={key} sx={{ flexDirection: 'column', alignItems: 'flex-start' }}>
                              <ListItemText
                                primary={
                                  <Typography variant="subtitle2" sx={{ textTransform: 'capitalize', fontWeight: 'bold' }}>
                                    {key.replace(/_/g, ' ')}
                                  </Typography>
                                }
                                secondary={
                                  <Box sx={{ mt: 1 }}>
                                    {typeof value === 'object' ? (
                                      <Box sx={{ 
                                        backgroundColor: 'background.paper',
                                        border: '1px solid',
                                        borderColor: 'divider',
                                        p: 1,
                                        borderRadius: 1,
                                        fontSize: '12px',
                                        overflow: 'auto',
                                        maxHeight: '200px',
                                        fontFamily: 'monospace'
                                      }}>
                                        {JSON.stringify(value, null, 2)}
                                      </Box>
                                    ) : (
                                      <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
                                        {String(value)}
                                      </Typography>
                                    )}
                                  </Box>
                                }
                              />
                              <Divider sx={{ width: '100%', mt: 1 }} />
                            </ListItem>
                          ))}
                        </List>
                      </Box>
                    )}
                  </CardContent>
                </Card>
              )}

              {/* Context Summary */}
              {logDetails?.context_summary && typeof logDetails.context_summary === 'object' && (
                <Card>
                  <CardContent>
                    <Typography variant="h6" gutterBottom>Context Summary</Typography>
                    <Grid container spacing={2}>
                      {Object.entries(logDetails.context_summary).map(([key, value]) => (
                        <Grid item xs={6} key={key}>
                          <Typography variant="body2" color="textSecondary" sx={{ textTransform: 'capitalize' }}>
                            {key.replace(/_/g, ' ')}
                          </Typography>
                          {typeof value === 'object' ? (
                            <Box sx={{ 
                              backgroundColor: 'background.paper',
                              border: '1px solid',
                              borderColor: 'divider',
                              p: 0.5,
                              borderRadius: 1,
                              fontSize: '11px',
                              my: 0.5,
                              fontFamily: 'monospace'
                            }}>
                              {JSON.stringify(value, null, 2)}
                            </Box>
                          ) : (
                            <Typography variant="body1">{String(value)}</Typography>
                          )}
                        </Grid>
                      ))}
                    </Grid>
                  </CardContent>
                </Card>
              )}
                </Box>
              )}
              
              {/* Similar Issues Tab */}
              {modalTab === 'similar' && selectedLog.log_id && (
                <Box sx={{ mt: 2 }}>
                  <SimilarIssuesFinder 
                    logId={selectedLog.log_id}
                    timeWindowHours={168}
                    limit={10}
                  />
                </Box>
              )}
              
              {/* Related Logs Tab */}
              {modalTab === 'related' && (
                <Box sx={{ mt: 2 }}>
                  <RelatedLogsViewer
                    query={{
                      user_id: selectedLog.user_id ? parseInt(selectedLog.user_id) : undefined,
                      agent_id: selectedLog.agent_id ? parseInt(selectedLog.agent_id) : undefined,
                      conversation_id: selectedLog.conversation_id ? parseInt(selectedLog.conversation_id) : undefined,
                      trace_id: selectedLog.trace_id,
                      logger: selectedLog.logger,  // Same logger = same code path
                      category: selectedLog.category,  // Same category
                      time_window_hours: 24,
                      limit: 50
                    }}
                  />
                </Box>
              )}
              
              {/* Navigable Links Section - Always visible */}
              {(selectedLog.trace_id || selectedLog.user_id || selectedLog.agent_id || selectedLog.conversation_id || selectedLog.workflow_id) && (
                <Card sx={{ mt: 2 }}>
                  <CardContent>
                    <Typography variant="h6" gutterBottom>Quick Navigation</Typography>
                    <NavigableLinkGroup>
                      {selectedLog.trace_id && (
                        <NavigableLink type="trace" id={selectedLog.trace_id} />
                      )}
                      {selectedLog.user_id && (
                        <NavigableLink type="user" id={selectedLog.user_id} />
                      )}
                      {selectedLog.agent_id && (
                        <NavigableLink type="agent" id={selectedLog.agent_id} />
                      )}
                      {selectedLog.conversation_id && (
                        <NavigableLink type="conversation" id={selectedLog.conversation_id} />
                      )}
                      {selectedLog.workflow_id && (
                        <NavigableLink type="workflow" id={selectedLog.workflow_id} />
                      )}
                    </NavigableLinkGroup>
                  </CardContent>
                </Card>
              )}
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseModal}>Close</Button>
        </DialogActions>
      </GameDialog>
    </Box>
  )
} 