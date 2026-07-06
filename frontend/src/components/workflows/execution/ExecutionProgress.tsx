import React from 'react'
import AccessTimeIcon from '@mui/icons-material/AccessTime'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import HourglassEmptyIcon from '@mui/icons-material/HourglassEmpty'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import SkipNextIcon from '@mui/icons-material/SkipNext'
import {
  Box,
  LinearProgress,
  Paper,
  Stack,
  Typography,
  alpha
} from '@mui/material'
import type { ExecutionProgress as ExecutionProgressType, NodeExecutionStatus } from '../../../types/workflows'
import { GameChip, GameTooltip } from '../../game'
/**
 * Execution Progress Component
 * 
 * Displays real-time workflow execution progress with:
 * - Overall progress bar
 * - Node-by-node status
 * - Execution time
 * - Status indicators
 * 
 * Gold standard execution monitoring.
 */

interface ExecutionProgressProps {
  progress: ExecutionProgressType;
}

/**
 * Status icon mapping
 */
const STATUS_ICONS: Record<NodeExecutionStatus, React.ReactNode> = {
  pending: <HourglassEmptyIcon fontSize="small" />,
  running: <PlayArrowIcon fontSize="small" />,
  completed: <CheckCircleIcon fontSize="small" />,
  failed: <ErrorIcon fontSize="small" />,
  skipped: <SkipNextIcon fontSize="small" />,
};

/**
 * Status color mapping
 */
const STATUS_COLORS: Record<NodeExecutionStatus, string> = {
  pending: '#9e9e9e',
  running: '#2196f3',
  completed: '#4caf50',
  failed: '#f44336',
  skipped: '#ff9800',
};

/**
 * Format execution time
 */
const formatExecutionTime = (startTime: string, endTime?: string | null): string => {
  const start = new Date(startTime).getTime();
  const end = endTime ? new Date(endTime).getTime() : Date.now();
  const duration = end - start;

  if (duration < 1000) {
    return `${duration}ms`;
  } else if (duration < 60000) {
    return `${(duration / 1000).toFixed(1)}s`;
  } else {
    const minutes = Math.floor(duration / 60000);
    const seconds = Math.floor((duration % 60000) / 1000);
    return `${minutes}m ${seconds}s`;
  }
};

/**
 * Execution Progress Component
 */
export const ExecutionProgress: React.FC<ExecutionProgressProps> = ({ progress }) => {
  const progressPercentage = progress.total_nodes > 0
    ? (progress.completed_nodes / progress.total_nodes) * 100
    : 0;

  const isRunning = progress.status === 'running';
  const isCompleted = progress.status === 'completed';
  const isFailed = progress.status === 'failed';

  const executionTime = formatExecutionTime(progress.started_at, progress.completed_at);

  return (
    <Box>
      {/* Header */}
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Typography variant="h6" fontWeight="bold">
            Execution #{progress.execution_id}
          </Typography>
          <GameChip
            label={progress.status.toUpperCase()}
            size="small"
            sx={{
              bgcolor: alpha(
                isFailed ? STATUS_COLORS.failed : isCompleted ? STATUS_COLORS.completed : STATUS_COLORS.running,
                0.1
              ),
              color: isFailed ? STATUS_COLORS.failed : isCompleted ? STATUS_COLORS.completed : STATUS_COLORS.running,
              fontWeight: 'bold',
            }}
          />
        </Box>

        {/* Execution Time */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
          <AccessTimeIcon fontSize="small" color="action" />
          <Typography variant="body2" color="text.secondary">
            {executionTime}
          </Typography>
        </Box>
      </Box>

      {/* Progress Bar */}
      <Box sx={{ mb: 2 }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 1 }}>
          <Typography variant="body2" color="text.secondary">
            Progress: {progress.completed_nodes} / {progress.total_nodes} nodes
          </Typography>
          <Typography variant="body2" color="text.secondary">
            {progressPercentage.toFixed(0)}%
          </Typography>
        </Box>
        <LinearProgress
          variant="determinate"
          value={progressPercentage}
          sx={{
            height: 8,
            borderRadius: 1,
            bgcolor: alpha('#000', 0.1),
            '& .MuiLinearProgress-bar': {
              bgcolor: isFailed ? STATUS_COLORS.failed : isCompleted ? STATUS_COLORS.completed : STATUS_COLORS.running,
              borderRadius: 1,
            },
          }}
        />
      </Box>

      {/* Current Node */}
      {isRunning && progress.current_node_id && (
        <Paper
          sx={{
            p: 1.5,
            bgcolor: alpha(STATUS_COLORS.running, 0.05),
            borderLeft: 3,
            borderColor: STATUS_COLORS.running,
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                animation: 'pulse 1.5s ease-in-out infinite',
                '@keyframes pulse': {
                  '0%, 100%': { opacity: 1 },
                  '50%': { opacity: 0.5 },
                },
              }}
            >
              <PlayArrowIcon fontSize="small" sx={{ color: STATUS_COLORS.running }} />
            </Box>
            <Typography variant="body2" fontWeight="medium">
              Currently executing: <strong>{progress.current_node_id}</strong>
            </Typography>
          </Box>
        </Paper>
      )}
    </Box>
  );
};

/**
 * Node Execution List Component
 */
interface NodeExecutionListProps {
  events: ExecutionProgressType['events'];
}

export const NodeExecutionList: React.FC<NodeExecutionListProps> = ({ events }) => {
  // Group events by node
  const nodeExecutions = React.useMemo(() => {
    const grouped = new Map<string, typeof events>();
    
    events.forEach((event) => {
      if (event.node_id) {
        const existing = grouped.get(event.node_id) || [];
        grouped.set(event.node_id, [...existing, event]);
      }
    });

    return Array.from(grouped.entries()).map(([nodeId, nodeEvents]) => {
      const latestEvent = nodeEvents[nodeEvents.length - 1];
      return {
        nodeId,
        status: latestEvent.node_status || 'pending',
        events: nodeEvents,
      };
    });
  }, [events]);

  if (nodeExecutions.length === 0) {
    return (
      <Box sx={{ textAlign: 'center', py: 4 }}>
        <Typography variant="body2" color="text.secondary">
          No node executions yet
        </Typography>
      </Box>
    );
  }

  return (
    <Stack spacing={1}>
      {nodeExecutions.map(({ nodeId, status, events: nodeEvents }) => {
        const executionTime = nodeEvents[nodeEvents.length - 1]?.event?.execution_time_ms;
        const error = nodeEvents.find((e) => e.error)?.error;

        return (
          <Paper
            key={nodeId}
            sx={{
              p: 1.5,
              borderLeft: 3,
              borderColor: STATUS_COLORS[status as NodeExecutionStatus],
              bgcolor: alpha(STATUS_COLORS[status as NodeExecutionStatus], 0.05),
              transition: 'all 0.3s ease-in-out',
            }}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flex: 1, minWidth: 0 }}>
                {/* Status Icon */}
                <Box sx={{ color: STATUS_COLORS[status as NodeExecutionStatus] }}>
                  {STATUS_ICONS[status as NodeExecutionStatus]}
                </Box>

                {/* Node ID */}
                <GameTooltip title={nodeId}>
                  <Typography
                    variant="body2"
                    fontWeight="medium"
                    sx={{
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {nodeId}
                  </Typography>
                </GameTooltip>

                {/* Status Badge */}
                <GameChip
                  label={status}
                  size="small"
                  sx={{
                    height: 20,
                    fontSize: '0.7rem',
                    bgcolor: alpha(STATUS_COLORS[status as NodeExecutionStatus], 0.2),
                    color: STATUS_COLORS[status as NodeExecutionStatus],
                  }}
                />
              </Box>

              {/* Execution Time */}
              {executionTime !== undefined && (
                <Typography variant="caption" color="text.secondary">
                  {executionTime}ms
                </Typography>
              )}
            </Box>

            {/* Error Message */}
            {error && (
              <Box
                sx={{
                  mt: 1,
                  p: 1,
                  bgcolor: alpha(STATUS_COLORS.failed, 0.1),
                  borderRadius: 1,
                }}
              >
                <Typography variant="caption" color="error">
                  {error}
                </Typography>
              </Box>
            )}
          </Paper>
        );
      })}
    </Stack>
  );
};

export default ExecutionProgress;

