import React, { useState } from 'react'
import CheckCircle from '@mui/icons-material/CheckCircle'
import Error from '@mui/icons-material/Error'
import Refresh from '@mui/icons-material/Refresh'
import Warning from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  Step,
  StepContent,
  StepLabel,
  Stepper,
  TextField,
  Typography
} from '@mui/material'

import { GameChip, GameDialog } from './game'
interface ToolCallRetryProps {
  open: boolean;
  onClose: () => void;
  toolCall: {
    id: string;
    tool_id: string;
    input: any;
    error_message?: string;
    retry_count?: number;
  };
  onRetry: (toolCallId: string, retryOptions: RetryOptions) => Promise<void>;
}

interface RetryOptions {
  max_retries: number;
  retry_delay_ms: number;
  modify_input: boolean;
  modified_input?: any;
}

const ToolCallRetry: React.FC<ToolCallRetryProps> = ({
  open,
  onClose,
  toolCall,
  onRetry
}) => {
  const [retryOptions, setRetryOptions] = useState<RetryOptions>({
    max_retries: 3,
    retry_delay_ms: 1000,
    modify_input: false,
    modified_input: toolCall.input
  });
  const [retrying, setRetrying] = useState(false);
  const [retryStep, setRetryStep] = useState(0);
  const [retryResults, setRetryResults] = useState<Array<{
    attempt: number;
    success: boolean;
    error?: string;
    duration_ms: number;
  }>>([]);

  const handleRetry = async () => {
    try {
      setRetrying(true);
      setRetryStep(1);
      setRetryResults([]);
      
      // Simulate retry attempts
      for (let attempt = 1; attempt <= retryOptions.max_retries; attempt++) {
        setRetryStep(2);
        
        const startTime = Date.now();
        
        try {
          // This would be a real API call
          await new Promise(resolve => setTimeout(resolve, 1000 + Math.random() * 2000));
          
          const duration = Date.now() - startTime;
          const success = Math.random() > 0.3; // 70% success rate for demo
          
          setRetryResults(prev => [...prev, {
            attempt,
            success,
            error: success ? undefined : 'Tool execution failed',
            duration_ms: duration
          }]);
          
          if (success) {
            setRetryStep(3);
            break;
          }
        } catch (error) {
          const duration = Date.now() - startTime;
          setRetryResults(prev => [...prev, {
            attempt,
            success: false,
            error: error instanceof Error ? error.message : 'Unknown error',
            duration_ms: duration
          }]);
        }
        
        if (attempt < retryOptions.max_retries) {
          await new Promise(resolve => setTimeout(resolve, retryOptions.retry_delay_ms));
        }
      }
      
      if (retryResults.length === retryOptions.max_retries && !retryResults[retryResults.length - 1]?.success) {
        setRetryStep(4);
      }
      
    } catch (error) {
      console.error('Retry failed:', error);
    } finally {
      setRetrying(false);
    }
  };

  const handleClose = () => {
    setRetryStep(0);
    setRetryResults([]);
    onClose();
  };

  const getStepContent = (step: number) => {
    switch (step) {
      case 0:
        return (
          <Box>
            <Typography variant="body1" gutterBottom>
              The tool call failed. You can retry it with different options:
            </Typography>
            
            <FormControl fullWidth margin="normal">
              <InputLabel>Max Retries</InputLabel>
              <Select
                value={retryOptions.max_retries}
                onChange={(e) => setRetryOptions(prev => ({ 
                  ...prev, 
                  max_retries: e.target.value as number 
                }))}
              >
                <MenuItem value={1}>1</MenuItem>
                <MenuItem value={2}>2</MenuItem>
                <MenuItem value={3}>3</MenuItem>
                <MenuItem value={5}>5</MenuItem>
              </Select>
            </FormControl>
            
            <FormControl fullWidth margin="normal">
              <InputLabel>Retry Delay (ms)</InputLabel>
              <Select
                value={retryOptions.retry_delay_ms}
                onChange={(e) => setRetryOptions(prev => ({ 
                  ...prev, 
                  retry_delay_ms: e.target.value as number 
                }))}
              >
                <MenuItem value={500}>500ms</MenuItem>
                <MenuItem value={1000}>1s</MenuItem>
                <MenuItem value={2000}>2s</MenuItem>
                <MenuItem value={5000}>5s</MenuItem>
              </Select>
            </FormControl>
            
            <Box mt={2}>
              <Typography variant="subtitle2" gutterBottom>
                Original Input:
              </Typography>
              <Box 
                component="pre" 
                sx={{ 
                  bgcolor: 'action.hover', 
                  p: 1, 
                  borderRadius: 1, 
                  fontSize: '0.875rem',
                  overflow: 'auto'
                }}
              >
                {JSON.stringify(toolCall.input, null, 2)}
              </Box>
            </Box>
            
            {toolCall.error_message && (
              <Alert severity="error" sx={{ mt: 2 }}>
                <Typography variant="subtitle2">Error:</Typography>
                {toolCall.error_message}
              </Alert>
            )}
          </Box>
        );
      
      case 1:
        return (
          <Box textAlign="center">
            <CircularProgress size={48} />
            <Typography variant="h6" sx={{ mt: 2 }}>
              Preparing Retry...
            </Typography>
          </Box>
        );
      
      case 2:
        return (
          <Box>
            <Typography variant="h6" gutterBottom>
              Retrying Tool Call
            </Typography>
            <Typography variant="body2" color="textSecondary" gutterBottom>
              Attempt {retryResults.length + 1} of {retryOptions.max_retries}
            </Typography>
            <CircularProgress size={24} />
          </Box>
        );
      
      case 3:
        return (
          <Box textAlign="center">
            <CheckCircle color="success" sx={{ fontSize: 48 }} />
            <Typography variant="h6" color="success" sx={{ mt: 2 }}>
              Retry Successful!
            </Typography>
            <Typography variant="body2" color="textSecondary">
              The tool call completed successfully after {retryResults.length} attempts.
            </Typography>
          </Box>
        );
      
      case 4:
        return (
          <Box textAlign="center">
            <Error color="error" sx={{ fontSize: 48 }} />
            <Typography variant="h6" color="error" sx={{ mt: 2 }}>
              All Retries Failed
            </Typography>
            <Typography variant="body2" color="textSecondary">
              The tool call failed after {retryOptions.max_retries} attempts.
            </Typography>
          </Box>
        );
      
      default:
        return null;
    }
  };

  return (
    <GameDialog compat 
      open={open} 
      onClose={handleClose}
      maxWidth="md"
      fullWidth
    >
      <DialogTitle>
        <Box display="flex" alignItems="center" gap={1}>
          <Refresh />
          <Typography variant="h6">
            Retry Tool Call: {toolCall.tool_id}
          </Typography>
        </Box>
      </DialogTitle>
      
      <DialogContent>
        <Stepper activeStep={retryStep} orientation="vertical">
          <Step>
            <StepLabel>Configure Retry Options</StepLabel>
            <StepContent>
              {getStepContent(0)}
            </StepContent>
          </Step>
          
          <Step>
            <StepLabel>Execute Retries</StepLabel>
            <StepContent>
              {getStepContent(1)}
              {getStepContent(2)}
            </StepContent>
          </Step>
          
          <Step>
            <StepLabel>Results</StepLabel>
            <StepContent>
              {getStepContent(3)}
              {getStepContent(4)}
            </StepContent>
          </Step>
        </Stepper>
        
        {retryResults.length > 0 && (
          <Box mt={3}>
            <Typography variant="h6" gutterBottom>
              Retry Attempts:
            </Typography>
            {retryResults.map((result, index) => (
              <Box key={index} display="flex" alignItems="center" gap={2} mb={1}>
                <GameChip 
                  label={`Attempt ${result.attempt}`}
                  size="small"
                  color={result.success ? 'success' : 'error'}
                />
                <Typography variant="body2">
                  {result.success ? 'Success' : result.error}
                </Typography>
                <Typography variant="body2" color="textSecondary">
                  ({result.duration_ms}ms)
                </Typography>
              </Box>
            ))}
          </Box>
        )}
      </DialogContent>
      
      <DialogActions>
        <Button onClick={handleClose}>
          {retryStep === 0 ? 'Cancel' : 'Close'}
        </Button>
        {retryStep === 0 && (
          <Button 
            onClick={handleRetry}
            variant="contained"
            disabled={retrying}
            startIcon={retrying ? <CircularProgress size={16} /> : <Refresh />}
          >
            {retrying ? 'Retrying...' : 'Start Retry'}
          </Button>
        )}
      </DialogActions>
    </GameDialog>
  );
};

export default ToolCallRetry;
