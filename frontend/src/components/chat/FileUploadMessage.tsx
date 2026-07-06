import React, { useState } from 'react'
import AttachFileIcon from '@mui/icons-material/AttachFile'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import DownloadIcon from '@mui/icons-material/Download'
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
  Paper,
  Typography
} from '@mui/material'
import { formatFileSize, getFileIcon } from '../../utils/fileUtils'
import { GameChip, GameTooltip } from '../game'

export interface FileUploadMessageProps {
  files: Array<{
    id: number;
    filename: string;
    size: number;
    type: string;
    uploadTime: string;
    processingStatus: 'uploading' | 'queued' | 'processing' | 'completed' | 'failed' | 'not_applicable';
    processingError?: string;
    chunks?: number;
    searchable?: boolean;
    extractedContent?: string;  // NEW: Full extracted text
    contentPreview?: string;    // NEW: Truncated preview
  }>;
  onFileReady?: (fileId: number) => void;
  onFileError?: (fileId: number, error: string) => void;
  onViewFile?: (fileId: number) => void;
  onDownloadFile?: (fileId: number) => void;
  showContentPreview?: boolean;  // NEW: Whether to show content preview
}

const FileUploadMessage: React.FC<FileUploadMessageProps> = ({
  files,
  onFileReady,
  onFileError,
  onViewFile,
  onDownloadFile,
  showContentPreview = true
}) => {
  const [expanded, setExpanded] = useState(false);

  const getStatusIcon = (status: string) => {
    switch (status) {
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

  const getStatusColor = (status: string) => {
    switch (status) {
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

  const getStatusMessage = (status: string) => {
    switch (status) {
      case 'uploading':
        return 'Uploading...';
      case 'queued':
        return 'Queued for processing...';
      case 'processing':
        return 'Processing for search...';
      case 'completed':
        return 'Ready for search';
      case 'failed':
        return 'Processing failed';
      case 'not_applicable':
        return 'Ready for chat';
      default:
        return 'Unknown status';
    }
  };

  const completedFiles = files.filter(f => f.processingStatus === 'completed');
  const chatFiles = files.filter(f => f.processingStatus === 'not_applicable');
  const processingFiles = files.filter(f => ['uploading', 'queued', 'processing'].includes(f.processingStatus));
  const failedFiles = files.filter(f => f.processingStatus === 'failed');

  return (
    <Paper 
      elevation={1} 
      sx={{ 
        p: 2, 
        mb: 1, 
        border: '1px solid',
        borderColor: completedFiles.length > 0 ? 'success.main' : 'divider',
        backgroundColor: completedFiles.length > 0 ? 'success.50' : 'background.paper'
      }}
    >
      <Box display="flex" alignItems="center" gap={2}>
        <AttachFileIcon color="primary" />
        
        <Box flex={1}>
          <Typography variant="body2" fontWeight="medium">
            {files.length === 1 ? 'File uploaded' : `${files.length} files uploaded`}
          </Typography>
          
          <Box display="flex" alignItems="center" gap={1} mt={0.5}>
            {completedFiles.length > 0 && (
              <GameChip 
                label={`${completedFiles.length} ready`}
                size="small"
                color="success"
                variant="filled"
              />
            )}
            
            {chatFiles.length > 0 && (
              <GameChip 
                label={`${chatFiles.length} ready for chat`}
                size="small"
                color="info"
                variant="filled"
              />
            )}
            
            {processingFiles.length > 0 && (
              <GameChip 
                label={`${processingFiles.length} processing`}
                size="small"
                color="primary"
                variant="outlined"
              />
            )}
            
            {failedFiles.length > 0 && (
              <GameChip 
                label={`${failedFiles.length} failed`}
                size="small"
                color="error"
                variant="outlined"
              />
            )}
          </Box>
        </Box>
        
        <IconButton 
          size="small" 
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? <ExpandLessIcon /> : <ExpandMoreIcon />}
        </IconButton>
      </Box>
      
      <Collapse in={expanded}>
        <Box mt={2} pt={2} borderTop="1px solid" borderColor="divider">
          {files.map((file) => (
            <Box key={file.id} display="flex" alignItems="center" gap={2} mb={1}>
              {getFileIcon(file.filename)}
              
              <Box flex={1} minWidth={0}>
                <Typography variant="body2" fontWeight="medium" noWrap>
                  {file.filename}
                </Typography>
                
                <Box display="flex" alignItems="center" gap={1} mt={0.5}>
                  <GameChip 
                    label={getStatusMessage(file.processingStatus)}
                    size="small"
                    color={getStatusColor(file.processingStatus) as any}
                    variant={file.processingStatus === 'completed' ? 'filled' : 'outlined'}
                  />
                  
                  <Typography variant="caption" color="text.secondary">
                    {formatFileSize(file.size)}
                  </Typography>
                  
                  {file.chunks && (
                    <Typography variant="caption" color="text.secondary">
                      • {file.chunks} chunks
                    </Typography>
                  )}
                </Box>
                
                {file.processingError && (
                  <Alert severity="error" sx={{ mt: 1 }}>
                    {file.processingError}
                  </Alert>
                )}
                
                {/* Content Preview for Chat Files */}
                {showContentPreview && file.contentPreview && file.processingStatus === 'not_applicable' && (
                  <Box sx={{ mt: 1, p: 2, bgcolor: 'background.default', borderRadius: 1, border: '1px solid', borderColor: 'divider' }}>
                    <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
                      Content preview from {file.filename}:
                    </Typography>
                    <Typography variant="body2" sx={{ maxHeight: 200, overflow: 'auto', whiteSpace: 'pre-wrap' }}>
                      {file.contentPreview}
                    </Typography>
                    {file.extractedContent && file.extractedContent.length > file.contentPreview.length && (
                      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
                        ... (showing first 500 characters)
                      </Typography>
                    )}
                  </Box>
                )}
              </Box>
              
              <Box display="flex" gap={0.5}>
                {file.processingStatus === 'completed' && (
                  <GameTooltip title="View file details">
                    <IconButton 
                      size="small"
                      onClick={() => onViewFile?.(file.id)}
                    >
                      <VisibilityIcon />
                    </IconButton>
                  </GameTooltip>
                )}
                
                <GameTooltip title="Download file">
                  <IconButton 
                    size="small"
                    onClick={() => onDownloadFile?.(file.id)}
                  >
                    <DownloadIcon />
                  </IconButton>
                </GameTooltip>
              </Box>
            </Box>
          ))}
          
          {(completedFiles.length > 0 || chatFiles.length > 0) && (
            <Box mt={2}>
              <Typography variant="caption" color="text.secondary">
                💡 {completedFiles.length > 0 && chatFiles.length > 0 
                  ? 'These files are ready for use. Some are searchable in conversations, others are available for immediate discussion.'
                  : completedFiles.length > 0 
                    ? 'These files are now searchable in conversations. You can ask questions about their content.'
                    : 'These files are ready for immediate discussion. The agent can analyze and discuss their content.'
                }
              </Typography>
            </Box>
          )}
        </Box>
      </Collapse>
    </Paper>
  );
};

export default FileUploadMessage;
