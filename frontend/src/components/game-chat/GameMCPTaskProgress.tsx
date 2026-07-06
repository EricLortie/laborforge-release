import CancelIcon from '@mui/icons-material/Cancel'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import PendingIcon from '@mui/icons-material/HourglassEmpty'
import InputRequiredIcon from '@mui/icons-material/QuestionAnswer'
import WorkingIcon from '@mui/icons-material/Sync'
import {
  Box,
  IconButton,
  LinearProgress,
  Typography,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import type { MCPTaskState } from '../../types/mcp'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameTooltip } from '../game'

/**
 * GameMCPTaskProgress Component
 *
 * Game-styled progress indicator for MCP async tasks.
 * Displays task state, progress percentage, and optional cancel button.
 */

// =============================================================================
// TYPES
// =============================================================================

export interface GameMCPTaskProgressProps {
  /** Task ID */
  taskId: string
  /** Task state */
  state: MCPTaskState
  /** Progress percentage (0-100) */
  progress?: number
  /** Status message */
  message?: string
  /** Tool name being executed */
  toolName?: string
  /** Whether cancel is available */
  canCancel?: boolean
  /** Called when cancel is clicked */
  onCancel?: () => void
  /** Variant: minimal (inline), card (full), or floating */
  variant?: 'minimal' | 'card' | 'floating'
  /** Compact mode */
  compact?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const CardContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $state: MCPTaskState; $variant: string }>(
  ({ $state, $variant }) => ({
    borderRadius: $variant === 'minimal' ? '8px' : '12px',
    overflow: 'hidden',
    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.9))',
    border: `1px solid ${
      $state === 'failed' || $state === 'cancelled'
        ? 'var(--game-error, #ff5252)'
        : $state === 'completed'
        ? 'var(--game-success, #00c853)'
        : $state === 'input_required'
        ? 'var(--game-warning, #ffc107)'
        : 'var(--game-primary, #00f0ff)'
    }`,
    padding: $variant === 'minimal' ? '8px 12px' : '12px 16px',

    // Glow effect for active states
    boxShadow:
      $state === 'working'
        ? '0 0 20px var(--game-primary-glow, rgba(0, 240, 255, 0.2))'
        : $state === 'input_required'
        ? '0 0 20px rgba(255, 193, 7, 0.2)'
        : 'none',

    // Floating variant
    ...($variant === 'floating' && {
      position: 'absolute',
      bottom: 16,
      right: 16,
      zIndex: 10,
      minWidth: 200,
    }),
  })
)

const Header = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '10px',
  marginBottom: '8px',
})

const IconWrapper = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $state: MCPTaskState }>(({ $state }) => ({
  width: '28px',
  height: '28px',
  borderRadius: '6px',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  flexShrink: 0,
  background:
    $state === 'failed' || $state === 'cancelled'
      ? 'rgba(255, 82, 82, 0.15)'
      : $state === 'completed'
      ? 'rgba(0, 200, 83, 0.15)'
      : $state === 'input_required'
      ? 'rgba(255, 193, 7, 0.15)'
      : 'rgba(0, 240, 255, 0.1)',
  color:
    $state === 'failed' || $state === 'cancelled'
      ? 'var(--game-error, #ff5252)'
      : $state === 'completed'
      ? 'var(--game-success, #00c853)'
      : $state === 'input_required'
      ? 'var(--game-warning, #ffc107)'
      : 'var(--game-primary, #00f0ff)',

  // Animated spin for working state
  ...($state === 'working' && {
    animation: 'iconSpin 2s linear infinite',
  }),

  '@keyframes iconSpin': {
    '0%': { transform: 'rotate(0deg)' },
    '100%': { transform: 'rotate(360deg)' },
  },
}))

const TaskInfo = styled(Box)({
  flex: 1,
  minWidth: 0,
})

const TaskName = styled(Typography)({
  fontWeight: 600,
  fontSize: '0.85rem',
  color: 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-heading)',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  whiteSpace: 'nowrap',
})

const StatusText = styled(Typography)({
  fontSize: '0.75rem',
  color: 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-body)',
})

const StyledProgress = styled(LinearProgress, { shouldForwardProp: shouldForwardTransientProp })<{ $state: MCPTaskState }>(({ $state }) => ({
  height: 4,
  borderRadius: 2,
  backgroundColor: 'rgba(0, 240, 255, 0.1)',
  '& .MuiLinearProgress-bar': {
    backgroundColor:
      $state === 'failed' || $state === 'cancelled'
        ? 'var(--game-error, #ff5252)'
        : $state === 'completed'
        ? 'var(--game-success, #00c853)'
        : $state === 'input_required'
        ? 'var(--game-warning, #ffc107)'
        : 'var(--game-primary, #00f0ff)',
    borderRadius: 2,
  },
}))

const CancelButton = styled(IconButton)({
  padding: '4px',
  color: 'var(--game-text-muted, #64748b)',
  '&:hover': {
    color: 'var(--game-error, #ff5252)',
    background: 'rgba(255, 82, 82, 0.1)',
  },
})

// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

function getStateIcon(state: MCPTaskState) {
  switch (state) {
    case 'completed':
      return <SuccessIcon sx={{ fontSize: '1rem' }} />
    case 'failed':
    case 'cancelled':
      return <ErrorIcon sx={{ fontSize: '1rem' }} />
    case 'input_required':
      return <InputRequiredIcon sx={{ fontSize: '1rem' }} />
    case 'working':
      return <WorkingIcon sx={{ fontSize: '1rem' }} />
    default:
      return <PendingIcon sx={{ fontSize: '1rem' }} />
  }
}

function getStateLabel(state: MCPTaskState): string {
  switch (state) {
    case 'completed':
      return 'Completed'
    case 'failed':
      return 'Failed'
    case 'cancelled':
      return 'Cancelled'
    case 'input_required':
      return 'Input Required'
    case 'working':
      return 'Working...'
    default:
      return 'Pending'
  }
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameMCPTaskProgress({
  taskId,
  state,
  progress,
  message,
  toolName,
  canCancel = false,
  onCancel,
  variant = 'card',
  compact = false,
}: GameMCPTaskProgressProps) {
  const isActive = state === 'working' || state === 'input_required'
  const showProgress = isActive && progress !== undefined && progress > 0

  return (
    <AnimatePresence>
      <CardContainer
        $state={state}
        $variant={variant}
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -10 }}
        transition={{ duration: 0.2 }}
      >
        <Header>
          <IconWrapper $state={state}>
            {getStateIcon(state)}
          </IconWrapper>

          <TaskInfo>
            <TaskName>
              {toolName || `Task ${taskId.substring(0, 8)}`}
            </TaskName>
            <StatusText>
              {message || getStateLabel(state)}
              {showProgress && ` (${Math.round(progress)}%)`}
            </StatusText>
          </TaskInfo>

          {canCancel && isActive && onCancel && (
            <GameTooltip title="Cancel task">
              <CancelButton size="small" onClick={onCancel}>
                <CancelIcon sx={{ fontSize: '1rem' }} />
              </CancelButton>
            </GameTooltip>
          )}
        </Header>

        {showProgress && (
          <StyledProgress
            $state={state}
            variant="determinate"
            value={progress}
          />
        )}

        {isActive && !showProgress && (
          <StyledProgress
            $state={state}
            variant="indeterminate"
          />
        )}
      </CardContainer>
    </AnimatePresence>
  )
}

// =============================================================================
// TASK LIST COMPONENT
// =============================================================================

export interface GameMCPTaskListProps {
  tasks: Array<{
    taskId: string
    state: MCPTaskState
    progress?: number
    message?: string
    toolName?: string
  }>
  canCancel?: boolean
  onCancel?: (taskId: string) => void
  maxVisible?: number
}

export function GameMCPTaskList({
  tasks,
  canCancel = false,
  onCancel,
  maxVisible = 3,
}: GameMCPTaskListProps) {
  const visibleTasks = tasks.slice(0, maxVisible)
  const hiddenCount = tasks.length - maxVisible

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
      {visibleTasks.map((task) => (
        <GameMCPTaskProgress
          key={task.taskId}
          taskId={task.taskId}
          state={task.state}
          progress={task.progress}
          message={task.message}
          toolName={task.toolName}
          canCancel={canCancel}
          onCancel={onCancel ? () => onCancel(task.taskId) : undefined}
          variant="minimal"
          compact
        />
      ))}
      {hiddenCount > 0 && (
        <Typography
          variant="caption"
          sx={{
            color: 'var(--game-text-muted)',
            textAlign: 'center',
            fontFamily: 'var(--game-font-body)',
          }}
        >
          +{hiddenCount} more task{hiddenCount > 1 ? 's' : ''}
        </Typography>
      )}
    </Box>
  )
}

export default GameMCPTaskProgress
