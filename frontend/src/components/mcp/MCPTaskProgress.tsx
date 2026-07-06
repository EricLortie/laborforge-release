import React from 'react'
import CancelIcon from '@mui/icons-material/Cancel'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CloseIcon from '@mui/icons-material/Close'
import ErrorIcon from '@mui/icons-material/Error'
import WorkingIcon from '@mui/icons-material/HourglassEmpty'
import InputRequiredIcon from '@mui/icons-material/QuestionAnswer'
import RefreshIcon from '@mui/icons-material/Refresh'
import {
  Box,
  CircularProgress,
  Collapse,
  IconButton,
  LinearProgress,
  Paper,
  Stack,
  Typography,
  alpha
} from '@mui/material'
import { isMCPTaskTerminal } from '../../types/mcp'
import type { MCPTask, MCPTaskState } from '../../types/mcp'
import { GameChip } from '../game'
/**
 * MCPTaskProgress - MCP 2025-11-25 Task Progress Component
 *
 * Displays real-time progress for async MCP tool executions.
 * Integrates with useMCPTask hook for automatic polling.
 */

// =============================================================================
// Types
// =============================================================================

export interface MCPTaskProgressProps {
  /** Task data from useMCPTask hook */
  task: MCPTask | null
  /** Whether currently polling */
  isPolling?: boolean
  /** Progress percentage (0-100) */
  progressPercent?: number
  /** Progress message from server */
  progressMessage?: string
  /** Error object */
  error?: Error | null
  /** Tool name for display */
  toolName?: string
  /** Display variant */
  variant?: 'inline' | 'card' | 'minimal'
  /** Show cancel button */
  showCancel?: boolean
  /** Cancel callback */
  onCancel?: () => void
  /** Dismiss callback (for completed/failed) */
  onDismiss?: () => void
  /** Retry callback (for failed) */
  onRetry?: () => void
}

// =============================================================================
// Status Helpers
// =============================================================================

const getStatusColor = (
  status: MCPTaskState
): 'primary' | 'success' | 'error' | 'warning' | 'info' => {
  switch (status) {
    case 'working':
      return 'primary'
    case 'completed':
      return 'success'
    case 'failed':
      return 'error'
    case 'cancelled':
      return 'warning'
    case 'input_required':
      return 'info'
    default:
      return 'primary'
  }
}

const getStatusIcon = (status: MCPTaskState): React.ReactNode => {
  switch (status) {
    case 'working':
      return <WorkingIcon />
    case 'completed':
      return <CheckCircleIcon />
    case 'failed':
      return <ErrorIcon />
    case 'cancelled':
      return <CancelIcon />
    case 'input_required':
      return <InputRequiredIcon />
    default:
      return <WorkingIcon />
  }
}

const getStatusLabel = (status: MCPTaskState): string => {
  switch (status) {
    case 'working':
      return 'Working'
    case 'completed':
      return 'Completed'
    case 'failed':
      return 'Failed'
    case 'cancelled':
      return 'Cancelled'
    case 'input_required':
      return 'Input Required'
    default:
      return status
  }
}

// =============================================================================
// Minimal Variant
// =============================================================================

interface MinimalProgressProps {
  task: MCPTask
  progressPercent: number
}

const MinimalProgress: React.FC<MinimalProgressProps> = ({
  task,
  progressPercent,
}) => {
  const color = getStatusColor(task.status)
  const isTerminal = isMCPTaskTerminal(task.status)

  if (isTerminal) {
    return (
      <GameChip
        icon={getStatusIcon(task.status) as React.ReactElement}
        label={getStatusLabel(task.status)}
        size="small"
        color={color}
        variant="outlined"
      />
    )
  }

  return (
    <Stack direction="row" spacing={1} alignItems="center">
      <CircularProgress size={16} color={color} />
      <Typography variant="caption" color="text.secondary">
        {progressPercent > 0 ? `${progressPercent}%` : 'Working...'}
      </Typography>
    </Stack>
  )
}

// =============================================================================
// Inline Variant
// =============================================================================

interface InlineProgressProps {
  task: MCPTask
  progressPercent: number
  progressMessage: string
  toolName?: string
  showCancel?: boolean
  onCancel?: () => void
}

const InlineProgress: React.FC<InlineProgressProps> = ({
  task,
  progressPercent,
  progressMessage,
  toolName,
  showCancel,
  onCancel,
}) => {
  const color = getStatusColor(task.status)
  const isTerminal = isMCPTaskTerminal(task.status)

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 1,
        p: 1,
        borderRadius: 1,
        bgcolor: (theme) => alpha(theme.palette[color].main, 0.08),
        border: 1,
        borderColor: (theme) => alpha(theme.palette[color].main, 0.2),
      }}
    >
      {isTerminal ? (
        getStatusIcon(task.status)
      ) : (
        <CircularProgress size={20} color={color} />
      )}

      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography variant="body2" noWrap>
          {toolName || 'Task'}: {getStatusLabel(task.status)}
        </Typography>
        {!isTerminal && progressPercent > 0 && (
          <LinearProgress
            variant="determinate"
            value={progressPercent}
            color={color}
            sx={{ mt: 0.5, height: 4, borderRadius: 2 }}
          />
        )}
        {progressMessage && (
          <Typography variant="caption" color="text.secondary" noWrap>
            {progressMessage}
          </Typography>
        )}
      </Box>

      {showCancel && !isTerminal && onCancel && (
        <IconButton size="small" onClick={onCancel}>
          <CloseIcon fontSize="small" />
        </IconButton>
      )}
    </Box>
  )
}

// =============================================================================
// Card Variant
// =============================================================================

interface CardProgressProps {
  task: MCPTask
  progressPercent: number
  progressMessage: string
  toolName?: string
  error?: Error | null
  showCancel?: boolean
  onCancel?: () => void
  onDismiss?: () => void
  onRetry?: () => void
}

const CardProgress: React.FC<CardProgressProps> = ({
  task,
  progressPercent,
  progressMessage,
  toolName,
  error,
  showCancel,
  onCancel,
  onDismiss,
  onRetry,
}) => {
  const color = getStatusColor(task.status)
  const isTerminal = isMCPTaskTerminal(task.status)
  const isFailed = task.status === 'failed'

  return (
    <Paper
      elevation={2}
      sx={{
        p: 2,
        borderLeft: 4,
        borderColor: `${color}.main`,
      }}
    >
      <Stack direction="row" spacing={2} alignItems="flex-start">
        <Box
          sx={{
            color: `${color}.main`,
            display: 'flex',
            alignItems: 'center',
          }}
        >
          {isTerminal ? (
            getStatusIcon(task.status)
          ) : (
            <CircularProgress size={24} color={color} />
          )}
        </Box>

        <Box sx={{ flex: 1 }}>
          <Typography variant="subtitle2" fontWeight="medium">
            {toolName || 'Task'}: {getStatusLabel(task.status)}
          </Typography>

          {!isTerminal && (
            <Box sx={{ mt: 1 }}>
              <LinearProgress
                variant={progressPercent > 0 ? 'determinate' : 'indeterminate'}
                value={progressPercent}
                color={color}
                sx={{ height: 6, borderRadius: 3 }}
              />
              <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
                {progressPercent > 0 ? `${progressPercent}%` : 'Processing...'}
                {progressMessage && ` - ${progressMessage}`}
              </Typography>
            </Box>
          )}

          {isFailed && (error || task.error) && (
            <Typography variant="body2" color="error" sx={{ mt: 1 }}>
              {error?.message || task.error?.message || 'An error occurred'}
            </Typography>
          )}

          {task.status === 'completed' && task.result && (
            <Typography variant="caption" color="text.secondary" sx={{ mt: 1 }}>
              Task completed successfully
            </Typography>
          )}
        </Box>

        <Stack direction="row" spacing={0.5}>
          {showCancel && !isTerminal && onCancel && (
            <IconButton size="small" onClick={onCancel} title="Cancel">
              <CloseIcon fontSize="small" />
            </IconButton>
          )}
          {isFailed && onRetry && (
            <IconButton size="small" onClick={onRetry} title="Retry">
              <RefreshIcon fontSize="small" />
            </IconButton>
          )}
          {isTerminal && onDismiss && (
            <IconButton size="small" onClick={onDismiss} title="Dismiss">
              <CloseIcon fontSize="small" />
            </IconButton>
          )}
        </Stack>
      </Stack>
    </Paper>
  )
}

// =============================================================================
// Main Component
// =============================================================================

export const MCPTaskProgress: React.FC<MCPTaskProgressProps> = ({
  task,
  isPolling,
  progressPercent = 0,
  progressMessage = '',
  error,
  toolName,
  variant = 'inline',
  showCancel = true,
  onCancel,
  onDismiss,
  onRetry,
}) => {
  if (!task) {
    return null
  }

  switch (variant) {
    case 'minimal':
      return <MinimalProgress task={task} progressPercent={progressPercent} />

    case 'card':
      return (
        <CardProgress
          task={task}
          progressPercent={progressPercent}
          progressMessage={progressMessage}
          toolName={toolName}
          error={error}
          showCancel={showCancel}
          onCancel={onCancel}
          onDismiss={onDismiss}
          onRetry={onRetry}
        />
      )

    case 'inline':
    default:
      return (
        <InlineProgress
          task={task}
          progressPercent={progressPercent}
          progressMessage={progressMessage}
          toolName={toolName}
          showCancel={showCancel}
          onCancel={onCancel}
        />
      )
  }
}

// =============================================================================
// Task List Component
// =============================================================================

export interface MCPTaskListProps {
  tasks: MCPTask[]
  variant?: 'inline' | 'card' | 'minimal'
  onCancelTask?: (taskId: string) => void
  onDismissTask?: (taskId: string) => void
}

export const MCPTaskList: React.FC<MCPTaskListProps> = ({
  tasks,
  variant = 'inline',
  onCancelTask,
  onDismissTask,
}) => {
  if (tasks.length === 0) {
    return null
  }

  return (
    <Stack spacing={1}>
      {tasks.map((task) => (
        <MCPTaskProgress
          key={task.taskId}
          task={task}
          progressPercent={task.progress ? Math.round(task.progress * 100) : 0}
          progressMessage={task.message}
          variant={variant}
          onCancel={onCancelTask ? () => onCancelTask(task.taskId) : undefined}
          onDismiss={
            onDismissTask ? () => onDismissTask(task.taskId) : undefined
          }
        />
      ))}
    </Stack>
  )
}

export default MCPTaskProgress
