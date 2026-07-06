import React, { useCallback, useState } from 'react'
import AttachFileIcon from '@mui/icons-material/AttachFile'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CloseIcon from '@mui/icons-material/Close'
import DeleteIcon from '@mui/icons-material/Delete'
import ErrorIcon from '@mui/icons-material/Error'
import UploadIcon from '@mui/icons-material/Upload'
import {
  Alert,
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  LinearProgress,
  List,
  ListItem,
  ListItemIcon,
  ListItemSecondaryAction,
  ListItemText,
  Typography
} from '@mui/material'

import { GameChip, GameDialog } from '../game'
// Using native HTML5 drag and drop instead of react-dropzone

export interface FileUploadModalProps {
  open: boolean;
  onClose: () => void;
  onUpload: (files: UploadFile[]) => Promise<void>;
  maxFiles?: number;
  maxSize?: number; // in bytes
  acceptedTypes?: string[];
  disabled?: boolean;
}

export interface UploadFile {
  id: string;
  name: string;
  size: number;
  type: string;
  lastModified: number;
  status: 'pending' | 'uploading' | 'success' | 'error';
  progress?: number;
  error?: string;
  originalFile: File; // Store the original File object for upload
}

const FileUploadModal: React.FC<FileUploadModalProps> = ({
  open,
  onClose,
  onUpload,
  maxFiles = 10,
  maxSize = 50 * 1024 * 1024, // 50MB default
  acceptedTypes = [
    'image/*',
    'application/pdf',
    'text/*',
    'audio/*',
    'video/*',
    'application/msword',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/vnd.ms-excel',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'application/vnd.ms-powerpoint',
    'application/vnd.openxmlformats-officedocument.presentationml.presentation'
  ],
  disabled = false
}) => {
  const [files, setFiles] = useState<UploadFile[]>([]);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleFileSelect = useCallback((selectedFiles: FileList | null) => {
    if (!selectedFiles) return;
    
    setError(null);
    
    const newFiles = Array.from(selectedFiles);
    
    // Check file count limit
    if (files.length + newFiles.length > maxFiles) {
      setError(`Maximum ${maxFiles} files allowed`);
      return;
    }

    // Check file size and type
    const validFiles: UploadFile[] = [];
    const errors: string[] = [];

    newFiles.forEach(file => {
      // Debug logging
      console.log('Processing file:', {
        name: file.name,
        size: file.size,
        type: file.type,
        lastModified: file.lastModified
      });

      // Validate file name
      if (!file.name || file.name.trim() === '') {
        errors.push('File has no name');
        return;
      }

      // Validate file size
      if (!file.size || file.size <= 0) {
        errors.push(`${file.name} has invalid file size`);
        return;
      }

      if (file.size > maxSize) {
        errors.push(`${file.name} is too large (max ${Math.round(maxSize / 1024 / 1024)}MB)`);
        return;
      }

      const isValidType = acceptedTypes.some(type => {
        if (!file.type) return false; // Handle undefined/null file.type
        if (type.endsWith('/*')) {
          return file.type.startsWith(type.slice(0, -1));
        }
        return file.type === type;
      });

      if (!isValidType) {
        errors.push(`${file.name} has an unsupported file type`);
        return;
      }

      const uploadFile: UploadFile = {
        id: Math.random().toString(36).substr(2, 9),
        name: file.name,
        size: file.size,
        type: file.type,
        lastModified: file.lastModified,
        status: 'pending' as const,
        originalFile: file
      };
      
      // Debug the created file object
      console.log('Created upload file:', {
        id: uploadFile.id,
        name: uploadFile.name,
        size: uploadFile.size,
        type: uploadFile.type,
        status: uploadFile.status
      });
      
      validFiles.push(uploadFile);
    });

    if (errors.length > 0) {
      setError(errors.join(', '));
    }

    if (validFiles.length > 0) {
      setFiles(prev => [...prev, ...validFiles]);
    }
  }, [files.length, maxFiles, maxSize, acceptedTypes]);

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
  }, []);

  const handleDragEnter = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
  }, []);

  const handleDragLeave = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
  }, []);

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    
    if (disabled || uploading) return;
    
    const droppedFiles = e.dataTransfer.files;
    if (droppedFiles && droppedFiles.length > 0) {
      handleFileSelect(droppedFiles);
    }
  }, [disabled, uploading, handleFileSelect]);

  const removeFile = (fileId: string) => {
    setFiles(prev => prev.filter(f => f.id !== fileId));
  };

  const handleUpload = async () => {
    if (files.length === 0) return;

    setUploading(true);
    setError(null);

    try {
      // Show an honest indeterminate "uploading" state. onUpload is a single
      // awaited call with no per-file progress events, so we do NOT fake a
      // percentage — and we mark success/error ONLY from its real outcome.
      // (The previous code ran a setTimeout progress loop and flagged every
      // file 'success' BEFORE the real upload even started, so a failed upload
      // flashed as succeeded.)
      setFiles(prev => prev.map(f => ({ ...f, status: 'uploading' as const, progress: undefined })));

      // Call the actual upload function
      await onUpload(files);

      // Real success — reflect it, then close.
      setFiles(prev => prev.map(f => ({ ...f, status: 'success' as const, progress: 100 })));
      setTimeout(() => {
        handleClose();
      }, 800);

    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed');
      setFiles(prev => prev.map(f => ({ 
        ...f, 
        status: 'error' as const, 
        error: err instanceof Error ? err.message : 'Upload failed' 
      })));
    } finally {
      setUploading(false);
    }
  };

  const handleClose = () => {
    setFiles([]);
    setError(null);
    setUploading(false);
    onClose();
  };

  const getFileIcon = (file: UploadFile) => {
    if (!file.type) return '📎'; // Handle undefined/null file.type
    if (file.type.startsWith('image/')) return '🖼️';
    if (file.type.startsWith('audio/')) return '🎵';
    if (file.type.startsWith('video/')) return '🎬';
    if (file.type === 'application/pdf') return '📄';
    if (file.type.startsWith('text/')) return '📝';
    return '📎';
  };

  const getStatusIcon = (status: UploadFile['status']) => {
    switch (status) {
      case 'success':
        return <CheckCircleIcon color="success" />;
      case 'error':
        return <ErrorIcon color="error" />;
      case 'uploading':
        return <LinearProgress size={20} />;
      default:
        return <AttachFileIcon />;
    }
  };

  return (
    <GameDialog compat
      open={open}
      onClose={handleClose}
      maxWidth="sm"
      fullWidth
      PaperProps={{
        sx: { minHeight: 400 }
      }}
    >
      <DialogTitle>
        <Box display="flex" alignItems="center" justifyContent="space-between">
          <Box display="flex" alignItems="center" gap={1}>
            <AttachFileIcon />
            <Typography variant="h6">Upload Files</Typography>
          </Box>
          <IconButton onClick={handleClose} disabled={uploading}>
            <CloseIcon />
          </IconButton>
        </Box>
      </DialogTitle>

      <DialogContent>
        {/* Drop Zone */}
        <Box
          onDragOver={handleDragOver}
          onDragEnter={handleDragEnter}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          onClick={() => {
            if (!disabled && !uploading) {
              const input = document.createElement('input');
              input.type = 'file';
              input.multiple = true;
              input.accept = acceptedTypes.join(',');
              input.onchange = (e) => {
                const target = e.target as HTMLInputElement;
                handleFileSelect(target.files);
              };
              input.click();
            }
          }}
          sx={{
            border: '2px dashed',
            borderColor: 'divider',
            borderRadius: 2,
            p: 4,
            textAlign: 'center',
            cursor: disabled || uploading ? 'not-allowed' : 'pointer',
            backgroundColor: 'background.paper',
            transition: 'all 0.2s ease',
            mb: 3,
            '&:hover': {
              borderColor: 'primary.main',
              backgroundColor: 'action.hover'
            }
          }}
        >
          <UploadIcon sx={{ fontSize: 48, color: 'text.secondary', mb: 2 }} />
          <Typography variant="h6" gutterBottom>
            Drag & drop files here
          </Typography>
          <Typography variant="body2" color="text.secondary">
            or click to select files
          </Typography>
          <Typography variant="caption" color="text.secondary" sx={{ mt: 1, display: 'block' }}>
            Max {maxFiles} files, {Math.round(maxSize / 1024 / 1024)}MB each
          </Typography>
        </Box>

        {/* Error Alert */}
        {error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {error}
          </Alert>
        )}

        {/* File List */}
        {files.length > 0 && (
          <Box>
            <Typography variant="subtitle1" gutterBottom>
              Selected Files ({files.length})
            </Typography>
            <List dense>
              {files.map((file) => {
                // Debug the file being rendered
                console.log('Rendering file:', {
                  id: file.id,
                  name: file.name,
                  size: file.size,
                  type: file.type,
                  status: file.status
                });
                
                return (
                  <ListItem key={file.id} divider>
                    <ListItemIcon>
                      {getStatusIcon(file.status)}
                    </ListItemIcon>
                    <ListItemText
                      primary={
                        <Box display="flex" alignItems="center" gap={1}>
                          <Typography variant="body2">
                            {getFileIcon(file)} {file.name || 'No name'}
                          </Typography>
                          <GameChip
                            label={file.size ? `${Math.round((file.size / 1024 / 1024) * 100) / 100}MB` : 'Unknown size'}
                            size="small"
                            variant="outlined"
                          />
                        </Box>
                      }
                    secondary={
                      file.status === 'uploading' ? (
                        <LinearProgress
                          variant={file.progress !== undefined ? 'determinate' : 'indeterminate'}
                          value={file.progress}
                          sx={{ mt: 1 }}
                        />
                      ) : file.status === 'error' ? (
                        <Typography variant="caption" color="error">
                          {file.error}
                        </Typography>
                      ) : null
                    }
                  />
                  <ListItemSecondaryAction>
                    <IconButton
                      edge="end"
                      onClick={() => removeFile(file.id)}
                      disabled={uploading}
                      size="small"
                    >
                      <DeleteIcon />
                    </IconButton>
                  </ListItemSecondaryAction>
                </ListItem>
                );
              })}
            </List>
          </Box>
        )}
      </DialogContent>

      <DialogActions>
        <Button onClick={handleClose} disabled={uploading}>
          Cancel
        </Button>
        <Button
          onClick={handleUpload}
          variant="contained"
          disabled={files.length === 0 || uploading}
          startIcon={uploading ? <LinearProgress size={16} /> : <UploadIcon />}
        >
          {uploading ? 'Uploading...' : `Upload ${files.length} file${files.length !== 1 ? 's' : ''}`}
        </Button>
      </DialogActions>
    </GameDialog>
  );
};

export default FileUploadModal;
