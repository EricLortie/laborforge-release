import React from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import StopIcon from '@mui/icons-material/Stop'
import {
  Box,
  Button,
  CircularProgress,
  Typography,
  alpha
} from '@mui/material'
import { useWorkflowStore } from '../../stores/workflowStore'
import { GameChip } from '../game'
/**
 * Workflow Execute Button Component
 * 
 * Prominent button for executing workflows, positioned above the node config panel.
 * Provides clear visual feedback and execution status.
 */

interface WorkflowExecuteButtonProps {
  onExecute: () => void;
  onCancel: () => void;
  disabled?: boolean;
  helperText?: string | null;
}

/**
 * Workflow Execute Button Component
 */
export const WorkflowExecuteButton: React.FC<WorkflowExecuteButtonProps> = ({
  onExecute,
  onCancel,
  disabled = false,
  helperText = null,
}) => {
  const isExecuting = useWorkflowStore((state) => state.isExecuting);
  const executionProgress = useWorkflowStore((state) => state.executionProgress);
  const nodes = useWorkflowStore((state) => state.nodes);

  // Calculate execution status
  const hasNodes = nodes.length > 0;
  const isComplete = executionProgress?.status === 'completed';
  const hasError = executionProgress?.status === 'failed';
  const isRunning = isExecuting && !isComplete && !hasError;
  const latestError = executionProgress?.events[executionProgress.events.length - 1]?.error;

  // Get status color (returns theme path)
  const getStatusColor = () => {
    if (hasError) return 'error.main';
    if (isComplete) return 'success.main';
    if (isRunning) return 'primary.main';
    return 'text.secondary';
  };

  // Get status text
  const getStatusText = () => {
    if (hasError) return 'Failed';
    if (isComplete) return 'Completed';
    if (isRunning) {
      const completed = executionProgress?.completed_nodes || 0;
      const total = executionProgress?.total_nodes || 0;
      return `Running (${completed}/${total})`;
    }
    return 'Ready';
  };

  // Get button text
  const getButtonText = () => {
    if (isRunning) return 'Cancel Execution';
    if (!hasNodes) return 'Add Nodes First';
    return 'Execute Workflow';
  };

  // Get button icon
  const getButtonIcon = () => {
    if (isRunning) return <StopIcon />;
    if (hasError) return <ErrorIcon />;
    if (isComplete) return <CheckCircleIcon />;
    return <PlayArrowIcon />;
  };

  return (
    <Box
      sx={{
        width: 400,
        bgcolor: 'background.default',
        borderLeft: 1,
        borderBottom: 1,
        borderColor: 'divider',
        p: 2,
      }}
    >
      {/* Status Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          mb: 2,
        }}
      >
        <Typography variant="subtitle2" color="text.secondary">
          Workflow Status
        </Typography>
        <GameChip
          label={getStatusText()}
          size="small"
          icon={
            isRunning ? (
              <CircularProgress size={12} sx={{ color: 'inherit' }} />
            ) : undefined
          }
          sx={{
            bgcolor: (theme) => {
              if (hasError) return alpha(theme.palette.error.main, 0.1);
              if (isComplete) return alpha(theme.palette.success.main, 0.1);
              if (isRunning) return alpha(theme.palette.primary.main, 0.1);
              return alpha(theme.palette.grey[500], 0.1);
            },
            color: getStatusColor(),
            fontWeight: 600,
            fontSize: '0.75rem',
          }}
        />
      </Box>

      {/* Execute Button */}
      <Button
        variant="contained"
        size="large"
        fullWidth
        disabled={disabled || !hasNodes}
        onClick={isRunning ? onCancel : onExecute}
        startIcon={getButtonIcon()}
        color={isRunning ? 'error' : 'primary'}
        sx={{
          py: 1.5,
          fontSize: '1rem',
          fontWeight: 600,
          boxShadow: 2,
          '&:hover': {
            boxShadow: 4,
          },
          '&:disabled': {
            bgcolor: 'action.disabledBackground',
          },
        }}
      >
        {getButtonText()}
      </Button>

      {/* Progress Info */}
      {isRunning && executionProgress && (
        <Box sx={{ mt: 2 }}>
          <Typography variant="caption" color="text.secondary">
            Current Node: {executionProgress.current_node_id || 'Starting...'}
          </Typography>
        </Box>
      )}

      {helperText && (
        <Box sx={{ mt: 2 }}>
          <Typography variant="caption" color="text.secondary">
            {helperText}
          </Typography>
        </Box>
      )}

      {/* Error Message */}
      {hasError && latestError && (
        <Box
          sx={{
            mt: 2,
            p: 1.5,
            bgcolor: (theme) => alpha(theme.palette.error.main, 0.1),
            borderRadius: 1,
            border: 1,
            borderColor: (theme) => alpha(theme.palette.error.main, 0.3),
          }}
        >
          <Typography variant="caption" color="error" sx={{ fontWeight: 500 }}>
            Error: {latestError}
          </Typography>
        </Box>
      )}

      {/* Success Message */}
      {isComplete && !hasError && (
        <Box
          sx={{
            mt: 2,
            p: 1.5,
            bgcolor: (theme) => alpha(theme.palette.success.main, 0.1),
            borderRadius: 1,
            border: 1,
            borderColor: (theme) => alpha(theme.palette.success.main, 0.3),
          }}
        >
          <Typography variant="caption" color="success.main" sx={{ fontWeight: 500 }}>
            Workflow completed successfully
          </Typography>
        </Box>
      )}
    </Box>
  );
};
