import React from 'react'
import {
  Alert,
  Box,
  LinearProgress,
  Typography
} from '@mui/material'
import { TaskProgress, useContentVectorProgress } from '../hooks/useTaskProgress'
import { LoadingIndicator } from './loading'
import { GameChip } from './game'

interface ProgressIndicatorProps {
  progress?: TaskProgress;
  isLoading?: boolean;
  error?: string;
  showDetails?: boolean;
  size?: 'small' | 'medium' | 'large';
}

export const ProgressIndicator: React.FC<ProgressIndicatorProps> = ({
  progress,
  isLoading = false,
  error,
  showDetails = true,
  size = 'medium'
}) => {
  if (isLoading) {
    return (
      <LoadingIndicator 
        variant="inline" 
        message="Loading progress..." 
        size={size === 'small' ? 16 : size === 'large' ? 24 : 20}
      />
    );
  }

  if (error) {
    return (
      <Alert severity="error" sx={{ py: 0 }}>
        <Typography variant="body2">{error}</Typography>
      </Alert>
    );
  }

  if (!progress) {
    return null;
  }

  const { status, progress: progressValue, processing_stage, stage_details } = progress;

  // Determine color based on status
  const getStatusColor = (status: string) => {
    switch (status.toLowerCase()) {
      case 'completed':
      case 'success':
        return 'success';
      case 'processing':
      case 'running':
        return 'primary';
      case 'failed':
      case 'error':
        return 'error';
      case 'queued':
      case 'pending':
        return 'warning';
      default:
        return 'default';
    }
  };

  return (
    <Box>
      {/* Progress Bar */}
      <Box display="flex" alignItems="center" gap={1} mb={1}>
        <LinearProgress 
          variant="determinate" 
          value={progressValue || 0} 
          sx={{ flexGrow: 1 }}
        />
        <Typography variant="body2" color="text.secondary" minWidth={40}>
          {progressValue || 0}%
        </Typography>
      </Box>

      {/* Status and Stage - Only show if not completed or if progress < 100% */}
      {(!status || status.toLowerCase() !== 'completed' || (progressValue || 0) < 100) && (
        <Box display="flex" alignItems="center" gap={1} flexWrap="wrap">
          <GameChip 
            label={status || 'Unknown'} 
            color={getStatusColor(status) as any}
            size="small"
            variant="outlined"
          />
          
          {processing_stage && (
            <GameChip 
              label={processing_stage} 
              color="primary"
              size="small"
              variant="outlined"
            />
          )}
        </Box>
      )}

      {/* Stage Details */}
      {showDetails && stage_details && (
        <Typography 
          variant="body2" 
          color="text.secondary" 
          sx={{ mt: 1, fontStyle: 'italic' }}
        >
          {stage_details}
        </Typography>
      )}
    </Box>
  );
};

// Specialized progress indicator for content vector processing
export const ContentVectorProgressIndicator: React.FC<{
  contentId?: number;
  taskId?: string;
  showDetails?: boolean;
}> = ({ contentId, taskId, showDetails = true }) => {
  const { data: response, isLoading, error } = useContentVectorProgress(contentId, taskId);
  
  // Extract the actual task data from the response
  const progress = response && 'data' in response ? response.data : response;
  
  // Convert the Task to TaskProgress format
  const taskProgress: TaskProgress | undefined = progress ? {
    status: progress.status || 'unknown',
    progress: ('rag_progress' in progress ? progress.rag_progress : 
               'progress' in progress ? progress.progress : 0) || 0,
    processing_stage: ('rag_metadata' in progress ? progress.rag_metadata?.processing_stage :
                       'processing_stage' in progress ? progress.processing_stage : undefined) || undefined,
    stage_details: ('rag_metadata' in progress ? progress.rag_metadata?.stage_details :
                    'stage_details' in progress ? progress.stage_details : undefined) || undefined,
    result_summary: ('rag_result_summary' in progress ? progress.rag_result_summary :
                     'result_summary' in progress ? progress.result_summary : undefined) || undefined
  } : undefined;

  // Safely extract error message
  const getErrorMessage = (err: any): string => {
    if (typeof err === 'string') return err;
    if (err?.message) return err.message;
    if (err?.response?.data?.detail) return err.response.data.detail;
    return 'Unknown error occurred';
  };

  return (
    <ProgressIndicator
      progress={taskProgress}
      isLoading={isLoading}
      error={error ? getErrorMessage(error) : undefined}
      showDetails={showDetails}
      size="small"
    />
  );
}; 