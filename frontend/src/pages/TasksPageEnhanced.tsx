import React, { useCallback, useEffect, useMemo, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import CheckIcon from '@mui/icons-material/CheckCircle'
import CloudIcon from '@mui/icons-material/Cloud'
import CloudOffIcon from '@mui/icons-material/CloudOff'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import FilterIcon from '@mui/icons-material/FilterList'
import PauseIcon from '@mui/icons-material/Pause'
import RunIcon from '@mui/icons-material/PlayArrow'
import RefreshIcon from '@mui/icons-material/Refresh'
import SettingsIcon from '@mui/icons-material/Settings'
import ViewIcon from '@mui/icons-material/Visibility'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Badge,
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  SelectChangeEvent,
  Switch,
  TextField,
  Toolbar,
  Typography
} from '@mui/material'
import {
  DataGrid,
  GridActionsCellItem,
  GridColDef,
  GridRowSelectionModel,
  GridToolbar
} from '@mui/x-data-grid'
import { AdapterDateFns } from '@mui/x-date-pickers/AdapterDateFns'
import { DateTimePicker } from '@mui/x-date-pickers/DateTimePicker'
import { LocalizationProvider } from '@mui/x-date-pickers/LocalizationProvider'
import cronstrue from 'cronstrue'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { AuthenticatedSectionCard } from '../components/authenticated'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import { LoadingIndicator } from '../components/loading'
import POSDropdown from '../components/POSDropdown'
import { TaskDashboard } from '../components/tasks/TaskDashboard'
import { useTaskWebSocket } from '../hooks/useTaskWebSocket'
import { formatRelativeTime } from '../utils/dateUtils'
import { getStatusColor } from '../utils/fileUtils'
import { GameChip, GameDialog, GameTooltip } from '../components/game'

interface Task {
  task_id: string
  task_type: string
  name: string
  schedule: string
  priority: string
  category: string
  ecosystem_id?: number
  created_by_user_id?: number
  created_by_agent_id?: number
  target_agent_id?: number
  message_content?: string
  function_name?: string
  function_params?: any
  input_data?: any
  scheduled_for?: string
  overdue_minutes?: number | null
  backlog_kind?: string | null
  diagnostic_excerpt?: string | null
  description?: string
  ecosystem_name?: string | null
  created_by_agent_name?: string | null
  target_agent_name?: string | null
  status: string
  is_paused: boolean
  last_run?: string
  next_run?: string
  result?: any
  error?: string
  created_at: string
  updated_at: string
  retry_count?: number
  max_retries?: number
  retry_delay?: number
  execution_timeout?: number
  last_error?: string
  execution_history?: any[]
  cron_expression?: string
  timezone?: string
  dependencies?: string
  dependencies_json?: string[]
  priority_score?: number
}

type BacklogFilter = 'all' | 'overdue' | 'agent_execution' | 'social'

interface TaskCreateRequest {
  created_by: string
  provider: string
  action_type: string
  description: string
  input_data?: any
  scheduled_for?: string
  requires_approval?: boolean
  dependencies?: string
  confidence?: number
  priority?: string
  max_retries?: number
  retry_delay?: number
  execution_timeout?: number
  cron_expression?: string
  timezone?: string
}

// Helper function to convert cron expression to human-readable text
const formatSchedule = (schedule: string | null | undefined): string => {
  if (!schedule) return 'One-time'
  
  try {
    return cronstrue.toString(schedule, { 
      use24HourTimeFormat: false,
      throwExceptionOnParseError: true 
    })
  } catch (error) {
    return schedule
  }
}

const formatNextRunTime = (dateString: string | null | undefined, schedule?: string, status?: string) => {
  if (!dateString) return 'Not scheduled'
  
  if (schedule === 'One-time' && status === 'completed') {
    return 'N/A'
  }
  
  const date: Date = new Date(dateString)
  const now: Date = new Date()
  
  if (date < now) {
    return 'Overdue'
  }
  
  return date.toLocaleString()
}

const formatLastRunTime = (dateString: string | null | undefined, status: string) => {
  if (status === 'running') return 'Running'
  if (!dateString) return 'Never'
  return formatRelativeTime(dateString)
}

const isQueueStatus = (status?: string) => {
  const normalized = (status || '').toLowerCase().trim()
  return normalized === 'scheduled' || normalized === 'pending' || normalized === 'queued'
}

const getScheduledAt = (task: Task) => task.scheduled_for || task.next_run

const getOverdueMinutes = (task: Task) => {
  if (typeof task.overdue_minutes === 'number') return task.overdue_minutes
  const scheduledAt = getScheduledAt(task)
  if (!scheduledAt || !isQueueStatus(task.status)) return null
  const scheduledMs = new Date(scheduledAt).getTime()
  if (Number.isNaN(scheduledMs) || scheduledMs >= Date.now()) return null
  return Math.max(0, Math.floor((Date.now() - scheduledMs) / 60000))
}

const isOverdueTask = (task: Task) => {
  const overdueMinutes = getOverdueMinutes(task)
  return overdueMinutes !== null && overdueMinutes >= 0
}

const isAgentExecutionBacklog = (task: Task) => (
  isQueueStatus(task.status) && (
    task.backlog_kind === 'agent_execution' ||
    task.function_name === 'execute_agent_task'
  )
)

const isSocialBacklog = (task: Task) => (
  isQueueStatus(task.status) && (
    task.backlog_kind === 'social_bootstrap' ||
    task.backlog_kind === 'social_scheduled' ||
    /public_post_init|welcome_post|create initial public post|socialite|content-freshness|ecosystem-social-publisher/i.test(
      `${task.task_id} ${task.description || ''} ${task.input_data?.job_slug || ''} ${task.input_data?.schedule_key || ''}`
    ) ||
    /create_post\(|["']create_post["']/.test(`${task.input_data?.message || ''} ${task.input_data?.prompt || ''}`)
  )
)

const formatBacklogLabel = (kind?: string | null) => {
  switch (kind) {
    case 'social_bootstrap': return 'Social bootstrap'
    case 'social_scheduled': return 'Social scheduled'
    case 'agent_execution': return 'Agent execution'
    case 'schedule_runner': return 'Schedule runner'
    default: return null
  }
}

export default function TasksPageEnhanced() {
  const [tasks, setTasks] = useState<Task[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [createDialogOpen, setCreateDialogOpen] = useState(false)
  const [selectionModel, setSelectionModel] = useState<GridRowSelectionModel>([])
  const [paginationModel, setPaginationModel] = useState({
    pageSize: 25,
    page: 0,
  })
  const [searchQuery, setSearchQuery] = useState('')
  const [selectedStatus, setSelectedStatus] = useState<string | 'all'>('all')
  const [selectedType, setSelectedType] = useState<string | 'all'>('all')
  const [selectedPriority, setSelectedPriority] = useState<string | 'all'>('all')
  const [selectedEcosystem, setSelectedEcosystem] = useState<string | 'all'>('all')
  const [selectedBacklog, setSelectedBacklog] = useState<BacklogFilter>('all')
  const [bulkActionLoading, setBulkActionLoading] = useState(false)
  const [showDashboard, setShowDashboard] = useState(true)

  const { id: currentEcosystemId, slug: ecosystemSlug } = useEcosystem()
  const navigate = useNavigate()

  const backlogStats = useMemo(() => {
    const overdue = tasks.filter(isOverdueTask)
    const agentExecution = tasks.filter(isAgentExecutionBacklog)
    const social = tasks.filter(isSocialBacklog)
    const oldestOverdueMinutes = overdue.reduce((max, task) => {
      const minutes = getOverdueMinutes(task) || 0
      return Math.max(max, minutes)
    }, 0)

    return {
      overdue: overdue.length,
      agentExecution: agentExecution.length,
      social: social.length,
      oldestOverdueMinutes,
    }
  }, [tasks])

  // Task creation dialog
  const [newTask, setNewTask] = useState<TaskCreateRequest>({
    created_by: '',
    provider: 'system',
    action_type: '',
    description: '',
    input_data: {},
    scheduled_for: new Date().toISOString(),
    requires_approval: false,
    dependencies: '',
    confidence: 0.5
  })
  
  useEffect(() => {
    loadTasks()
  }, [currentEcosystemId])

  const loadTasks = async () => {
    try {
      setLoading(true)
      const response = await api.get('/api/scheduler/tasks')
      
      // Validate and normalize task data
      const normalizedTasks = (response.data || []).map((task: any) => ({
        ...task,
        // Ensure required fields have defaults
        task_id: task.task_id || `unknown-${Date.now()}`,
        name: task.name || 'Unnamed Task',
        status: task.status || 'pending',
        task_type: task.task_type || 'unknown',
        category: task.category || 'unknown',
        priority: task.priority || 'normal',
        schedule: task.schedule || null,
        is_paused: task.is_paused || false,
      }))
      
      setTasks(normalizedTasks)
    } catch (err: any) {
      console.error('Error loading tasks:', err)
      setError(err.message || 'Failed to load tasks')
    } finally {
      setLoading(false)
    }
  }

  // ====== WEBSOCKET REAL-TIME UPDATES ======
  const handleTaskUpdate = useCallback((taskId: string, updates: Partial<Task>) => {
    setTasks(prevTasks =>
      prevTasks.map(task =>
        task.task_id === taskId
          ? { ...task, ...updates, updated_at: new Date().toISOString() }
          : task
      )
    )
  }, [])

  const { isConnected: wsConnected, error: wsError, reconnect: wsReconnect } = useTaskWebSocket({
    ecosystemId: currentEcosystemId,
    onTaskUpdate: handleTaskUpdate,
    enabled: true
  })

  const handleCreateTask = async () => {
    try {
      await api.post('/api/tasks', newTask)
      setCreateDialogOpen(false)
      setNewTask({
        created_by: '',
        provider: 'system',
        action_type: '',
        description: '',
        input_data: {},
        scheduled_for: new Date().toISOString(),
        requires_approval: false,
        dependencies: '',
        confidence: 0.5
      })
      loadTasks()
    } catch (err: any) {
      setError(err.message || 'Failed to create task')
    }
  }

  // ====== BULK ACTIONS WITH OPTIMISTIC UPDATES ======
  const handleBulkRun = async () => {
    try {
      setBulkActionLoading(true)
      const selectedIds = selectionModel as string[]
      
      // Optimistic update: Set status to "running" immediately
      const eligibleIds = selectedIds.filter(id => {
        const task = tasks.find(t => t.task_id === id)
        return task && task.status !== 'running' && task.status !== 'completed'
      })

      // Update UI immediately
      setTasks(prevTasks => 
        prevTasks.map(task => 
          eligibleIds.includes(task.task_id)
            ? { ...task, status: 'running', is_paused: false }
            : task
        )
      )
      
      // Run selected tasks sequentially
      for (const taskId of eligibleIds) {
        try {
          await api.post(`/api/scheduler/tasks/${taskId}/trigger`)
        } catch (err) {
          console.error(`Failed to run task ${taskId}:`, err)
          // Revert optimistic update on failure
          setTasks(prevTasks => 
            prevTasks.map(task => 
              task.task_id === taskId
                ? { ...task, status: 'failed', error: 'Failed to trigger task' }
                : task
            )
          )
        }
      }
      
      // Clear selection (WebSocket will handle status updates)
      setSelectionModel([])
      
    } catch (err: any) {
      setError(err.message || 'Failed to run tasks')
    } finally {
      setBulkActionLoading(false)
    }
  }

  const handleBulkPause = async () => {
    try {
      setBulkActionLoading(true)
      const selectedIds = selectionModel as string[]
      
      const eligibleIds = selectedIds.filter(id => {
        const task = tasks.find(t => t.task_id === id)
        return task && !task.is_paused && task.status !== 'running'
      })

      // Optimistic update
      setTasks(prevTasks => 
        prevTasks.map(task => 
          eligibleIds.includes(task.task_id)
            ? { ...task, is_paused: true }
            : task
        )
      )
      
      for (const taskId of eligibleIds) {
        await api.post(`/api/scheduler/tasks/${taskId}/pause`)
      }
      
      setSelectionModel([])
    } catch (err: any) {
      setError(err.message || 'Failed to pause tasks')
      // Revert on error
      await loadTasks()
    } finally {
      setBulkActionLoading(false)
    }
  }

  const handleBulkResume = async () => {
    try {
      setBulkActionLoading(true)
      const selectedIds = selectionModel as string[]
      
      const eligibleIds = selectedIds.filter(id => {
        const task = tasks.find(t => t.task_id === id)
        return task && task.is_paused
      })

      // Optimistic update
      setTasks(prevTasks => 
        prevTasks.map(task => 
          eligibleIds.includes(task.task_id)
            ? { ...task, is_paused: false }
            : task
        )
      )
      
      for (const taskId of eligibleIds) {
        await api.post(`/api/scheduler/tasks/${taskId}/resume`)
      }
      
      setSelectionModel([])
    } catch (err: any) {
      setError(err.message || 'Failed to resume tasks')
      // Revert on error
      await loadTasks()
    } finally {
      setBulkActionLoading(false)
    }
  }

  const handleBulkDelete = async () => {
    if (!confirm(`Are you sure you want to delete ${selectionModel.length} tasks?`)) {
      return
    }
    
    try {
      setBulkActionLoading(true)
      const selectedIds = selectionModel as string[]
      
      const eligibleIds = selectedIds.filter(id => {
        const task = tasks.find(t => t.task_id === id)
        return task && task.status !== 'running'
      })

      // Optimistic update: Remove from UI immediately
      setTasks(prevTasks => 
        prevTasks.filter(task => !eligibleIds.includes(task.task_id))
      )
      
      for (const taskId of eligibleIds) {
        await api.delete(`/api/scheduler/tasks/${taskId}`)
      }
      
      setSelectionModel([])
    } catch (err: any) {
      setError(err.message || 'Failed to delete tasks')
      // Reload on error to restore deleted tasks
      await loadTasks()
    } finally {
      setBulkActionLoading(false)
    }
  }

  // Individual action handlers with optimistic updates
  const handleRunTask = async (taskId: string) => {
    try {
      // Optimistic update
      setTasks(prevTasks => 
        prevTasks.map(task => 
          task.task_id === taskId
            ? { ...task, status: 'running', is_paused: false }
            : task
        )
      )
      
      await api.post(`/api/scheduler/tasks/${taskId}/trigger`)
      // WebSocket will handle the actual status update
    } catch (err: any) {
      setError(err.message || 'Failed to run task')
      // Revert optimistic update
      await loadTasks()
    }
  }

  const handlePauseTask = async (taskId: string) => {
    try {
      // Optimistic update
      setTasks(prevTasks => 
        prevTasks.map(task => 
          task.task_id === taskId
            ? { ...task, is_paused: true }
            : task
        )
      )
      
      await api.post(`/api/scheduler/tasks/${taskId}/pause`)
    } catch (err: any) {
      setError(err.message || 'Failed to pause task')
      await loadTasks()
    }
  }

  const handleResumeTask = async (taskId: string) => {
    try {
      // Optimistic update
      setTasks(prevTasks => 
        prevTasks.map(task => 
          task.task_id === taskId
            ? { ...task, is_paused: false }
            : task
        )
      )
      
      await api.post(`/api/scheduler/tasks/${taskId}/resume`)
    } catch (err: any) {
      setError(err.message || 'Failed to resume task')
      await loadTasks()
    }
  }

  const handleDeleteTask = async (taskId: string) => {
    if (!confirm('Are you sure you want to delete this task?')) {
      return
    }
    
    try {
      // Optimistic update: Remove from UI
      setTasks(prevTasks => prevTasks.filter(task => task.task_id !== taskId))
      
      await api.delete(`/api/scheduler/tasks/${taskId}`)
    } catch (err: any) {
      setError(err.message || 'Failed to delete task')
      // Restore task on error
      await loadTasks()
    }
  }

  const handleRetryTask = async (taskId: string) => {
    try {
      // Optimistic update: Set to running
      setTasks(prevTasks => 
        prevTasks.map(task => 
          task.task_id === taskId
            ? { ...task, status: 'running', error: undefined }
            : task
        )
      )
      
      await api.post(`/api/scheduler/tasks/${taskId}/retry`)
      // WebSocket will handle the actual status update
    } catch (err: any) {
      setError(err.message || 'Failed to retry task')
      await loadTasks()
    }
  }

  // DataGrid columns definition - Two-row card-style layout
  const columns: GridColDef[] = [
    {
      field: 'task_info',
      headerName: 'Task Details',
      flex: 1,
      minWidth: 600,
      sortable: false,
      renderCell: (params) => {
        const task = params.row as Task
        const overdueMinutes = getOverdueMinutes(task)
        const backlogLabel = formatBacklogLabel(task.backlog_kind)
        return (
          <Box sx={{ py: 1.5, width: '100%' }}>
            {/* Row 1: Status, Task ID, Badges */}
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1.5 }}>
              {/* Status Chip */}
              <GameChip 
                label={task.status || 'unknown'} 
                size="small" 
                color={getStatusColor(task.status || 'unknown')}
                sx={{ fontWeight: 600 }}
              />
              
              {/* Task ID */}
              <Typography 
                variant="caption" 
                sx={{ 
                  fontFamily: 'monospace', 
                  color: 'text.secondary',
                  fontSize: '0.75rem'
                }}
              >
                {task.task_id}
              </Typography>
              
              <Box sx={{ display: 'flex', gap: 0.5, ml: 'auto' }}>
                {/* Type Badge */}
                <GameChip 
                  label={task.task_type || 'unknown'} 
                  size="small" 
                  color="primary" 
                  variant="outlined"
                  sx={{ height: 20, fontSize: '0.7rem' }}
                />
                
                {/* Category Badge */}
                <GameChip 
                  label={task.category || 'unknown'} 
                  size="small" 
                  color="secondary" 
                  variant="outlined"
                  sx={{ height: 20, fontSize: '0.7rem' }}
                />
                
                {/* Priority Badge */}
                <GameChip 
                  label={task.priority || 'normal'} 
                  size="small" 
                  color={task.priority === 'high' ? 'error' : task.priority === 'normal' ? 'info' : 'default'}
                  sx={{ height: 20, fontSize: '0.7rem', fontWeight: 600 }}
                />

                {overdueMinutes !== null && (
                  <GameChip
                    icon={<WarningIcon sx={{ fontSize: '0.85rem !important' }} />}
                    label={`${overdueMinutes}m overdue`}
                    size="small"
                    color="warning"
                    sx={{ height: 20, fontSize: '0.7rem', fontWeight: 700 }}
                  />
                )}

                {backlogLabel && (
                  <GameChip
                    label={backlogLabel}
                    size="small"
                    color={task.backlog_kind?.startsWith('social') ? 'success' : 'warning'}
                    variant="outlined"
                    sx={{ height: 20, fontSize: '0.7rem', fontWeight: 600 }}
                  />
                )}
              </Box>
            </Box>
            
            {/* Row 2: Task Name (large and detailed) */}
            <Typography 
              variant="body1" 
              sx={{ 
                fontWeight: 600, 
                fontSize: '0.95rem',
                lineHeight: 1.4,
                color: 'text.primary',
                mb: 0.5
              }}
            >
              {task.name || 'Unnamed Task'}
            </Typography>

            {(task.ecosystem_name || task.target_agent_name || task.function_name) && (
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>
                {[
                  task.ecosystem_name ? `Ecosystem: ${task.ecosystem_name}` : null,
                  task.target_agent_name ? `Agent: ${task.target_agent_name}` : null,
                  task.function_name ? `Function: ${task.function_name}` : null,
                ].filter(Boolean).join(' · ')}
              </Typography>
            )}

            {task.diagnostic_excerpt && (
              <Typography
                variant="caption"
                sx={{
                  display: 'block',
                  color: 'text.secondary',
                  maxWidth: '100%',
                  whiteSpace: 'nowrap',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  mb: 0.5,
                }}
              >
                {task.diagnostic_excerpt}
              </Typography>
            )}
            
            {/* Row 3: Schedule and timing metadata */}
            <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', mt: 0.5 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <Typography variant="caption" color="text.secondary">
                  Schedule:
                </Typography>
                <Typography variant="caption" sx={{ fontWeight: 500 }}>
                  {task.schedule ? formatSchedule(task.schedule) : 'One-time'}
                </Typography>
              </Box>
              
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <Typography variant="caption" color="text.secondary">
                  Last Run:
                </Typography>
                <Typography variant="caption" sx={{ fontWeight: 500 }}>
                  {formatLastRunTime(task.last_run, task.status)}
                </Typography>
              </Box>
              
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <Typography variant="caption" color="text.secondary">
                  Next Run:
                </Typography>
                <Typography variant="caption" sx={{ fontWeight: 500 }}>
                  {formatNextRunTime(task.next_run, task.schedule, task.status)}
                </Typography>
              </Box>
            </Box>
          </Box>
        )
      },
    },
    {
      field: 'actions',
      type: 'actions',
      headerName: 'Actions',
      width: 120,
      getActions: (params) => {
        const task = params.row as Task
        const actions = [
          <GridActionsCellItem
            icon={<ViewIcon />}
            label="View"
            onClick={() => navigate(`/ecosystem/${ecosystemSlug}/tasks/${task.task_id}`)}
          />,
        ]

        // Add Run button if task is not running or completed
        if (task.status !== 'running' && !(task.status === 'completed' && task.schedule === 'one-time')) {
          actions.push(
            <GridActionsCellItem
              icon={<RunIcon />}
              label="Run"
              onClick={() => handleRunTask(task.task_id)}
            />
          )
        }

        // Add Pause/Resume button for recurring tasks
        if (task.status !== 'completed' && task.status !== 'failed' && task.schedule !== 'one-time') {
          if (task.is_paused) {
            actions.push(
              <GridActionsCellItem
                icon={<RunIcon />}
                label="Resume"
                onClick={() => handleResumeTask(task.task_id)}
              />
            )
          } else {
            actions.push(
              <GridActionsCellItem
                icon={<PauseIcon />}
                label="Pause"
                onClick={() => handlePauseTask(task.task_id)}
              />
            )
          }
        }

        // Add Retry button for failed tasks
        if (task.status === 'failed') {
          actions.push(
            <GridActionsCellItem
              icon={<RefreshIcon />}
              label="Retry"
              onClick={() => handleRetryTask(task.task_id)}
              showInMenu
            />
          )
        }

        // Add Delete button if task is not running
        if (task.status !== 'running') {
          actions.push(
            <GridActionsCellItem
              icon={<DeleteIcon />}
              label="Delete"
              onClick={() => handleDeleteTask(task.task_id)}
              showInMenu
            />
          )
        }

        return actions
      },
    },
  ]

  // Filter tasks - with null checks
  const filteredTasks = tasks.filter(task => {
    // Skip if task is invalid
    if (!task || !task.task_id) return false

    const matchesSearch = (task.name || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                          (task.task_id || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                          (task.task_type || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                          (task.category || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                          (task.priority || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                          (task.status || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                          (task.description || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                          (task.function_name || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                          (task.ecosystem_name || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                          (task.target_agent_name || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                          (task.diagnostic_excerpt || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                          (task.backlog_kind || '').toLowerCase().includes(searchQuery.toLowerCase())

    const matchesStatus = selectedStatus === 'all' || task.status === selectedStatus
    const matchesType = selectedType === 'all' || task.task_type === selectedType
    const matchesPriority = selectedPriority === 'all' || task.priority === selectedPriority
    
    const matchesEcosystem = selectedEcosystem === 'all' || 
                            (selectedEcosystem === 'system' && !task.ecosystem_id) ||
                            (selectedEcosystem !== 'system' && task.ecosystem_id === Number(selectedEcosystem))

    const matchesBacklog = selectedBacklog === 'all' ||
                           (selectedBacklog === 'overdue' && isOverdueTask(task)) ||
                           (selectedBacklog === 'agent_execution' && isAgentExecutionBacklog(task)) ||
                           (selectedBacklog === 'social' && isSocialBacklog(task))

    return matchesSearch && matchesStatus && matchesType && matchesPriority && matchesEcosystem && matchesBacklog
  })

  if (loading) {
    return (
      <Box display="flex" justifyContent="center" alignItems="center" minHeight="400px">
        <LoadingIndicator variant="page" message="Loading tasks..." />
      </Box>
    )
  }

  return (
    <Box sx={{ p: 3 }}>
      <DiscoveryPageHeader
        title="Task Management"
        description="Browse, filter, trigger, pause, resume, and delete scheduled tasks for the ecosystem."
        actions={
          <Box display="flex" gap={1}>
            <GameTooltip title={wsConnected ? 'Real-time updates active' : 'Reconnecting...'}>
              <Badge 
                color={wsConnected ? 'success' : 'error'} 
                variant="dot"
                overlap="circular"
              >
                {wsConnected ? (
                  <CloudIcon color="success" sx={{ fontSize: 20 }} />
                ) : (
                  <CloudOffIcon color="disabled" sx={{ fontSize: 20 }} />
                )}
              </Badge>
            </GameTooltip>
            <GameTooltip title="Refresh tasks">
              <IconButton onClick={loadTasks} size="medium">
                <RefreshIcon />
              </IconButton>
            </GameTooltip>
            <Button
              variant="outlined"
              onClick={() => navigate(`/ecosystem/${ecosystemSlug}/tasks/dashboard`)}
            >
              Dashboard
            </Button>
            <Button
              variant="contained"
              startIcon={<AddIcon />}
              onClick={() => setCreateDialogOpen(true)}
            >
              Create Task
            </Button>
          </Box>
        }
      />

      {error && (
        <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      {/* Bulk Actions Toolbar */}
      {selectionModel.length > 0 && (
        <AuthenticatedSectionCard sx={{ mb: 2, bgcolor: 'primary.light', color: 'primary.contrastText' }}>
          <Box display="flex" alignItems="center" justifyContent="space-between">
            <Typography variant="h6">
              {selectionModel.length} task{selectionModel.length > 1 ? 's' : ''} selected
            </Typography>
            <Box sx={{ display: 'flex', gap: 1 }}>
              <Button
                variant="contained"
                startIcon={<RunIcon />}
                onClick={handleBulkRun}
                disabled={bulkActionLoading}
                sx={{ bgcolor: 'success.main', '&:hover': { bgcolor: 'success.dark' } }}
              >
                Run
              </Button>
              <Button
                variant="contained"
                startIcon={<PauseIcon />}
                onClick={handleBulkPause}
                disabled={bulkActionLoading}
                sx={{ bgcolor: 'warning.main', '&:hover': { bgcolor: 'warning.dark' } }}
              >
                Pause
              </Button>
              <Button
                variant="contained"
                startIcon={<RunIcon />}
                onClick={handleBulkResume}
                disabled={bulkActionLoading}
                sx={{ bgcolor: 'info.main', '&:hover': { bgcolor: 'info.dark' } }}
              >
                Resume
              </Button>
              <Button
                variant="contained"
                startIcon={<DeleteIcon />}
                onClick={handleBulkDelete}
                disabled={bulkActionLoading}
                sx={{ bgcolor: 'error.main', '&:hover': { bgcolor: 'error.dark' } }}
              >
                Delete
              </Button>
            </Box>
          </Box>
        </AuthenticatedSectionCard>
      )}

      <AuthenticatedSectionCard
        title="Agent Execution Backlog"
        description="Launch diagnostics for overdue scheduled agent work, public post bootstrap tasks, and social publishing queues."
        sx={{ mb: 2 }}
      >
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: 'repeat(4, 1fr)' }, gap: 2 }}>
          {[
            { label: 'Overdue queued work', value: backlogStats.overdue, filter: 'overdue' as BacklogFilter, color: 'warning.main' },
            { label: 'Agent execution', value: backlogStats.agentExecution, filter: 'agent_execution' as BacklogFilter, color: 'info.main' },
            { label: 'Social backlog', value: backlogStats.social, filter: 'social' as BacklogFilter, color: 'success.main' },
            { label: 'Oldest overdue', value: backlogStats.oldestOverdueMinutes ? `${backlogStats.oldestOverdueMinutes}m` : '0m', filter: 'overdue' as BacklogFilter, color: 'error.main' },
          ].map((item) => (
            <Paper
              key={item.label}
              variant="outlined"
              onClick={() => setSelectedBacklog(item.filter)}
              sx={{
                p: 2,
                cursor: 'pointer',
                borderColor: selectedBacklog === item.filter ? item.color : 'divider',
                bgcolor: selectedBacklog === item.filter ? 'action.selected' : 'background.paper',
                '&:hover': { bgcolor: 'action.hover' },
              }}
            >
              <Typography variant="h5" sx={{ fontWeight: 800, color: item.color }}>
                {item.value}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                {item.label}
              </Typography>
            </Paper>
          ))}
        </Box>
        {backlogStats.overdue > 0 && (
          <Alert severity="warning" sx={{ mt: 2 }}>
            The queue contains overdue work. Use the backlog filter and task detail view to inspect the target agent, scheduler function, prompt excerpt, payload, and latest deferral/error.
          </Alert>
        )}
      </AuthenticatedSectionCard>

      <AuthenticatedSectionCard
        title="Task List"
        description="Filter the task queue, inspect overview metrics, and manage scheduled work in a single table."
      >
        {/* Filters */}
        <Box display="flex" justifyContent="space-between" alignItems="center" mb={2} gap={2} flexWrap="wrap">
          <TextField
            label="Search Tasks"
            variant="outlined"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            sx={{ 
              flexGrow: 1,
              minWidth: 200,
              '& .MuiInputBase-root': {
                minHeight: 48
              }
            }}
            InputProps={{
              startAdornment: <FilterIcon sx={{ mr: 1 }} />,
            }}
          />
          <POSDropdown
            label="Status"
            value={selectedStatus}
            onChange={setSelectedStatus}
            options={[
              { value: 'all', label: 'All Statuses' },
              { value: 'completed', label: 'Completed' },
              { value: 'running', label: 'Running' },
              { value: 'failed', label: 'Failed' },
              { value: 'pending', label: 'Pending' },
              { value: 'scheduled', label: 'Scheduled' },
              { value: 'queued', label: 'Queued' }
            ]}
          />
          <POSDropdown
            label="Backlog"
            value={selectedBacklog}
            onChange={(value) => setSelectedBacklog(value as BacklogFilter)}
            options={[
              { value: 'all', label: 'All Work' },
              { value: 'overdue', label: 'Overdue' },
              { value: 'agent_execution', label: 'Agent Execution' },
              { value: 'social', label: 'Social/Public Posts' }
            ]}
          />
          <POSDropdown
            label="Type"
            value={selectedType}
            onChange={setSelectedType}
            options={[
              { value: 'all', label: 'All Types' },
              { value: 'system', label: 'Platform' },
              { value: 'agent', label: 'Agent' },
              { value: 'ecosystem', label: 'Ecosystem' },
              { value: 'business', label: 'Business' }
            ]}
          />
          <POSDropdown
            label="Priority"
            value={selectedPriority}
            onChange={setSelectedPriority}
            options={[
              { value: 'all', label: 'All Priorities' },
              { value: 'high', label: 'High' },
              { value: 'normal', label: 'Normal' },
              { value: 'low', label: 'Low' }
            ]}
          />
          <POSDropdown
            label="Ecosystem"
            value={selectedEcosystem}
            onChange={setSelectedEcosystem}
            options={[
              { value: 'all', label: 'All Ecosystems' },
              { value: 'system', label: 'System Tasks' },
              { value: currentEcosystemId.toString(), label: 'Current Ecosystem' }
            ]}
          />
        </Box>

        {/* Dashboard */}
        <Box sx={{ mb: 2 }}>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 1, gap: 2, flexWrap: 'wrap' }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
              Overview
            </Typography>
            <FormControlLabel
              control={<Switch checked={showDashboard} onChange={(e) => setShowDashboard(e.target.checked)} />}
              label="Show dashboard"
            />
          </Box>
          {showDashboard && <TaskDashboard tasks={filteredTasks} title="Tasks dashboard" />}
        </Box>

        {/* DataGrid Table */}
        <DataGrid
          rows={filteredTasks}
          columns={columns}
          getRowId={(row) => row.task_id}
          getRowHeight={() => 'auto'}
          paginationModel={paginationModel}
          onPaginationModelChange={setPaginationModel}
          pageSizeOptions={[10, 25, 50, 100]}
          checkboxSelection
          disableRowSelectionOnClick
          rowSelectionModel={selectionModel}
          onRowSelectionModelChange={(newSelection) => {
            setSelectionModel(newSelection)
          }}
          slots={{
            toolbar: GridToolbar,
          }}
          slotProps={{
            toolbar: {
              showQuickFilter: false,
              printOptions: { disableToolbarButton: true },
              csvOptions: { disableToolbarButton: true },
            },
          }}
          autoHeight
          sx={{
            '& .MuiDataGrid-cell': {
              borderBottom: '1px solid',
              borderBottomColor: 'divider',
              py: 0,
            },
            '& .MuiDataGrid-columnHeaders': {
              backgroundColor: 'action.hover',
              borderBottom: '2px solid',
              borderBottomColor: 'divider',
            },
            '& .MuiDataGrid-row': {
              '&:hover': {
                backgroundColor: 'action.hover',
              },
              minHeight: '100px !important',
            },
            '& .MuiDataGrid-cell:focus': {
              outline: 'none',
            },
            '& .MuiDataGrid-cell:focus-within': {
              outline: 'none',
            },
          }}
        />
      </AuthenticatedSectionCard>

      {/* Create Task Dialog */}
      <GameDialog compat open={createDialogOpen} onClose={() => setCreateDialogOpen(false)} maxWidth="md" fullWidth>
        <DialogTitle>Create New Task</DialogTitle>
        <DialogContent>
          <Grid container spacing={2} sx={{ mt: 1 }}>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Created By"
                value={newTask.created_by}
                onChange={(e) => setNewTask({ ...newTask, created_by: e.target.value })}
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <FormControl fullWidth>
                <InputLabel>Provider</InputLabel>
                <Select
                  value={newTask.provider}
                  onChange={(e) => setNewTask({ ...newTask, provider: e.target.value })}
                >
                  <MenuItem value="system">System</MenuItem>
                  <MenuItem value="openai">OpenAI</MenuItem>
                  <MenuItem value="anthropic">Anthropic</MenuItem>
                  <MenuItem value="gemini">Gemini</MenuItem>
                  <MenuItem value="ollama">Ollama</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Action Type"
                value={newTask.action_type}
                onChange={(e) => setNewTask({ ...newTask, action_type: e.target.value })}
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Confidence"
                type="number"
                inputProps={{ min: 0, max: 1, step: 0.1 }}
                value={newTask.confidence}
                onChange={(e) => setNewTask({ ...newTask, confidence: parseFloat(e.target.value) })}
              />
            </Grid>
            <Grid item xs={12}>
              <TextField
                fullWidth
                label="Description"
                multiline
                rows={3}
                value={newTask.description}
                onChange={(e) => setNewTask({ ...newTask, description: e.target.value })}
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <LocalizationProvider dateAdapter={AdapterDateFns}>
                <DateTimePicker
                  label="Scheduled For"
                  value={new Date(newTask.scheduled_for || '')}
                  onChange={(date) => setNewTask({ 
                    ...newTask, 
                    scheduled_for: date?.toISOString() || new Date().toISOString() 
                  })}
                />
              </LocalizationProvider>
            </Grid>
            <Grid item xs={12} md={6}>
              <FormControlLabel
                control={
                  <Switch
                    checked={newTask.requires_approval}
                    onChange={(e) => setNewTask({ ...newTask, requires_approval: e.target.checked })}
                  />
                }
                label="Requires Approval"
              />
            </Grid>
            <Grid item xs={12}>
              <TextField
                fullWidth
                label="Dependencies"
                value={newTask.dependencies}
                onChange={(e) => setNewTask({ ...newTask, dependencies: e.target.value })}
                helperText="Comma-separated list of task IDs that must complete first"
              />
            </Grid>
            
            <Grid item xs={12} md={6}>
              <FormControl fullWidth>
                <InputLabel>Priority</InputLabel>
                <Select
                  value={newTask.priority || 'normal'}
                  onChange={(e) => setNewTask({ ...newTask, priority: e.target.value })}
                >
                  <MenuItem value="low">Low</MenuItem>
                  <MenuItem value="normal">Normal</MenuItem>
                  <MenuItem value="high">High</MenuItem>
                  <MenuItem value="critical">Critical</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Max Retries"
                type="number"
                inputProps={{ min: 0, max: 10 }}
                value={newTask.max_retries || 3}
                onChange={(e) => setNewTask({ ...newTask, max_retries: parseInt(e.target.value) })}
                helperText="Maximum retry attempts"
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Retry Delay (seconds)"
                type="number"
                inputProps={{ min: 0, step: 30 }}
                value={newTask.retry_delay || 300}
                onChange={(e) => setNewTask({ ...newTask, retry_delay: parseInt(e.target.value) })}
                helperText="Delay between retries"
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Execution Timeout (seconds)"
                type="number"
                inputProps={{ min: 0, step: 60 }}
                value={newTask.execution_timeout || 3600}
                onChange={(e) => setNewTask({ ...newTask, execution_timeout: parseInt(e.target.value) })}
                helperText="Task execution timeout"
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Cron Expression"
                value={newTask.cron_expression || ''}
                onChange={(e) => setNewTask({ ...newTask, cron_expression: e.target.value })}
                helperText="Cron expression for recurring tasks (optional)"
                placeholder="0 0 * * *"
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Timezone"
                value={newTask.timezone || 'UTC'}
                onChange={(e) => setNewTask({ ...newTask, timezone: e.target.value })}
                helperText="Timezone for scheduling"
              />
            </Grid>
          </Grid>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setCreateDialogOpen(false)}>Cancel</Button>
          <Button onClick={handleCreateTask} variant="contained">Create Task</Button>
        </DialogActions>
      </GameDialog>
    </Box>
  )
}

