import React, { useEffect, useState } from 'react'
import AttachFileIcon from '@mui/icons-material/AttachFile'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import RefreshIcon from '@mui/icons-material/Refresh'
import VisibilityIcon from '@mui/icons-material/Visibility'
import {
  Alert,
  Box,
  Collapse,
  IconButton,
  LinearProgress,
  Paper,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { getContent } from '../../api/content'
import { GameChip, GameTooltip } from '../game'

export interface ChatFileUploadProps {
  fileId: number;
  filename: string;
  uploadTime: string;
  onFileReady?: (fileId: number) => void;
  onFileError?: (fileId: number, error: string) => void;
  showDetails?: boolean;
}

interface FileProcessingStatus {
  status: 'uploading' | 'queued' | 'processing' | 'completed' | 'failed';
  progress: number;
  message: string;
  error?: string;
  chunks?: number;
  searchable?: boolean;
}

const ChatFileUpload: React.FC<ChatFileUploadProps> = ({
  fileId,
  filename,
  uploadTime,
  onFileReady,
  onFileError,
  showDetails = false
}) => {
  const [expanded, setExpanded] = useState(false);
  const [processingStatus, setProcessingStatus] = useState<FileProcessingStatus>({
    status: 'uploading',
    progress: 0,
    message: 'Uploading file...'
  });

  // Poll for file processing status
  const { data: contentData } = useQuery({
    queryKey: ['content', fileId],
    queryFn: async () => {
      const resp = await getContent(fileId)
      return resp.data
    },
    refetchInterval: (data) => {
      // Stop polling when processing is complete or failed
      if (!data || data.vector_processing_status === 'completed' || data.vector_processing_status === 'failed') {
        return false;
      }
      return 2000; // Poll every 2 seconds
    },
    enabled: true
  });

  useEffect(() => {
    if (contentData) {
      const status = contentData.vector_processing_status;
      const error = contentData.vector_processing_error;
      
      let newStatus: FileProcessingStatus;
      
      switch (status) {
        case 'pending':
          newStatus = {
            status: 'queued',
            progress: 10,
            message: 'File queued for processing...'
          };
          break;
        case 'queued':
          newStatus = {
            status: 'queued',
            progress: 20,
            message: 'Processing in background...'
          };
          break;
        case 'processing':
          newStatus = {
            status: 'processing',
            progress: 60,
            message: 'Generating searchable content...'
          };
          break;
        case 'completed':
          newStatus = {
            status: 'completed',
            progress: 100,
            message: 'File is now searchable in conversations',
            searchable: true
          };
          onFileReady?.(fileId);
          break;
        case 'failed':
          newStatus = {
            status: 'failed',
            progress: 0,
            message: 'Processing failed',
            error: error || 'Unknown error'
          };
          onFileError?.(fileId, error || 'Unknown error');
          break;
        default:
          newStatus = {
            status: 'uploading',
            progress: 0,
            message: 'Uploading file...'
          };
      }
      
      setProcessingStatus(newStatus);
    }
  }, [contentData, fileId, onFileReady, onFileError]);

  const getStatusIcon = () => {
    switch (processingStatus.status) {
      case 'completed':
        return <CheckCircleIcon color="success" />;
      case 'failed':
        return <ErrorIcon color="error" />;
      case 'processing':
        return <RefreshIcon className="animate-spin" />;
      default:
        return <AttachFileIcon />;
    }
  };

  const getStatusColor = () => {
    switch (processingStatus.status) {
      case 'completed':
        return 'success';
      case 'failed':
        return 'error';
      case 'processing':
        return 'primary';
      default:
        return 'default';
    }
  };

  return (
    <Paper 
      elevation={1} 
      sx={{ 
        p: 2, 
        mb: 1, 
        border: '1px solid',
        borderColor: processingStatus.status === 'completed' ? 'success.main' : 'divider',
        backgroundColor: processingStatus.status === 'completed' ? 'success.50' : 'background.paper'
      }}
    >
      <Box display="flex" alignItems="center" gap={2}>
        {getStatusIcon()}
        
        <Box flex={1} minWidth={0}>
          <Typography variant="body2" fontWeight="medium" noWrap>
            {filename}
          </Typography>
          
          <Box display="flex" alignItems="center" gap={1} mt={0.5}>
            <GameChip 
              label={processingStatus.message}
              size="small"
              color={getStatusColor() as any}
              variant={processingStatus.status === 'completed' ? 'filled' : 'outlined'}
            />
            
            {processingStatus.status === 'completed' && (
              <GameChip 
                label="Searchable"
                size="small"
                color="success"
                variant="filled"
              />
            )}
          </Box>
          
          {processingStatus.status === 'processing' && (
            <LinearProgress 
              variant="determinate" 
              value={processingStatus.progress} 
              sx={{ mt: 1, height: 4, borderRadius: 2 }}
            />
          )}
        </Box>
        
        {showDetails && (
          <IconButton 
            size="small" 
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? <ExpandLessIcon /> : <ExpandMoreIcon />}
          </IconButton>
        )}
      </Box>
      
      <Collapse in={expanded}>
        <Box mt={2} pt={2} borderTop="1px solid" borderColor="divider">
          <Typography variant="caption" color="text.secondary">
            Uploaded: {new Date(uploadTime).toLocaleString()}
          </Typography>
          
          {processingStatus.error && (
            <Alert severity="error" sx={{ mt: 1 }}>
              {processingStatus.error}
            </Alert>
          )}
          
          {processingStatus.status === 'completed' && (
            <Box mt={1}>
              <Typography variant="caption" color="text.secondary">
                This file is now searchable in conversations. You can ask questions about its content.
              </Typography>
            </Box>
          )}
        </Box>
      </Collapse>
    </Paper>
  );
};

export default ChatFileUpload;

