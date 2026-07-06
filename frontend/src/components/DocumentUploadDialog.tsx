import React, { useCallback, useState } from 'react'
import CheckCircle from '@mui/icons-material/CheckCircle'
import Close from '@mui/icons-material/Close'
import CloudUpload from '@mui/icons-material/CloudUpload'
import Description from '@mui/icons-material/Description'
import Error from '@mui/icons-material/Error'
import Speed from '@mui/icons-material/Speed'
import Storage from '@mui/icons-material/Storage'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  Grid,
  IconButton,
  InputLabel,
  LinearProgress,
  MenuItem,
  Select,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { vectorDbApi } from '../api/vectorDb'
import { formatFileSize, getFileIcon } from '../utils/fileUtils'
import { GameChip, GameDialog, GameTooltip } from './game'

interface DocumentUploadDialogProps {
  open: boolean;
  onClose: () => void;
  collections?: Array<{ name: string; description?: string }>;
}

interface UploadProgress {
  filename: string;
  status: 'uploading' | 'processing' | 'completed' | 'error';
  progress: number;
  message?: string;
}

export default function DocumentUploadDialog({ 
  open, 
  onClose, 
  collections = [] 
}: DocumentUploadDialogProps) {
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [selectedCollection, setSelectedCollection] = useState('default');
  const [uploadProgress, setUploadProgress] = useState<UploadProgress[]>([]);
  const [dragActive, setDragActive] = useState(false);

  const queryClient = useQueryClient();

  const uploadMutation = useMutation({
    mutationFn: async ({ file, collectionName }: { file: File; collectionName: string }) => {
      return vectorDbApi.uploadDocument(file, collectionName);
    },
    onSuccess: (data, variables) => {
      setUploadProgress(prev => 
        prev.map(p => 
          p.filename === variables.file.name 
            ? { ...p, status: 'completed', progress: 100, message: data.message }
            : p
        )
      );
      
      // Invalidate queries to refresh data
      queryClient.invalidateQueries({ queryKey: ['vector-documents'] });
      queryClient.invalidateQueries({ queryKey: ['vector-collections'] });
      queryClient.invalidateQueries({ queryKey: ['processing-status'] });
    },
    onError: (error, variables) => {
      setUploadProgress(prev => 
        prev.map(p => 
          p.filename === variables.file.name 
            ? { ...p, status: 'error', progress: 0, message: error.message }
            : p
        )
      );
    }
  });

  const handleFileSelect = useCallback((files: FileList | null) => {
    if (!files) return;
    
    const newFiles = Array.from(files).filter(file => {
      // Check file size (max 50MB)
      if (file.size > 50 * 1024 * 1024) {
        alert(`File ${file.name} is too large. Maximum size is 50MB.`);
        return false;
      }
      
      // Check file type
      const allowedTypes = [
        'text/plain', 'text/markdown', 'application/pdf', 
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'application/msword', 'text/html', 'application/json',
        'text/csv', 'application/xml'
      ];
      
      if (!allowedTypes.includes(file.type) && !file.name.match(/\.(txt|md|pdf|docx|doc|html|json|csv|xml)$/i)) {
        alert(`File ${file.name} is not a supported file type.`);
        return false;
      }
      
      return true;
    });
    
    setSelectedFiles(prev => [...prev, ...newFiles]);
    
    // Initialize progress for new files
    setUploadProgress(prev => [
      ...prev,
      ...newFiles.map(file => ({
        filename: file.name,
        status: 'uploading' as const,
        progress: 0
      }))
    ]);
  }, []);

  const handleDrag = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === 'dragenter' || e.type === 'dragover') {
      setDragActive(true);
    } else if (e.type === 'dragleave') {
      setDragActive(false);
    }
  }, []);

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      handleFileSelect(e.dataTransfer.files);
    }
  }, [handleFileSelect]);

  const handleUpload = async () => {
    if (selectedFiles.length === 0) return;
    
    for (const file of selectedFiles) {
      // Update progress to processing
      setUploadProgress(prev => 
        prev.map(p => 
          p.filename === file.name 
            ? { ...p, status: 'processing', progress: 50 }
            : p
        )
      );
      
      // Upload file
      uploadMutation.mutate({ file, collectionName: selectedCollection });
    }
  };

  const handleRemoveFile = (filename: string) => {
    setSelectedFiles(prev => prev.filter(f => f.name !== filename));
    setUploadProgress(prev => prev.filter(p => p.filename !== filename));
  };

  const handleClose = () => {
    setSelectedFiles([]);
    setUploadProgress([]);
    setSelectedCollection('default');
    onClose();
  };

  // Using imported formatFileSize utility

  // Using imported getFileIcon utility

  const getStatusIcon = (status: UploadProgress['status']) => {
    switch (status) {
      case 'uploading': return <CloudUpload color="primary" />;
      case 'processing': return <Speed color="warning" />;
      case 'completed': return <CheckCircle color="success" />;
      case 'error': return <Error color="error" />;
      default: return null;
    }
  };

  return (
    <GameDialog compat open={open} onClose={handleClose} maxWidth="md" fullWidth>
      <DialogTitle>
        <Box display="flex" alignItems="center" justifyContent="space-between">
          <Typography variant="h6">Upload Documents</Typography>
          <IconButton onClick={handleClose}>
            <Close />
          </IconButton>
        </Box>
      </DialogTitle>
      
      <DialogContent>
        <Grid container spacing={3}>
          {/* Collection Selection */}
          <Grid item xs={12}>
            <FormControl fullWidth>
              <InputLabel>Target Collection</InputLabel>
              <Select
                value={selectedCollection}
                onChange={(e) => setSelectedCollection(e.target.value)}
                label="Target Collection"
              >
                <MenuItem value="default">Default Collection</MenuItem>
                {collections.map((collection) => (
                  <MenuItem key={collection.name} value={collection.name}>
                    {collection.name}
                    {collection.description && (
                      <Typography variant="caption" display="block" color="textSecondary">
                        {collection.description}
                      </Typography>
                    )}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          </Grid>

          {/* File Upload Area */}
          <Grid item xs={12}>
            <Box
              onDragEnter={handleDrag}
              onDragLeave={handleDrag}
              onDragOver={handleDrag}
              onDrop={handleDrop}
              sx={{
                border: '2px dashed',
                borderColor: dragActive ? 'primary.main' : 'grey.300',
                borderRadius: 2,
                p: 3,
                textAlign: 'center',
                backgroundColor: dragActive ? 'action.hover' : 'background.paper',
                transition: 'all 0.2s ease',
                cursor: 'pointer'
              }}
              onClick={() => document.getElementById('file-input')?.click()}
            >
              <CloudUpload sx={{ fontSize: 48, color: 'primary.main', mb: 2 }} />
              <Typography variant="h6" gutterBottom>
                Drop files here or click to browse
              </Typography>
              <Typography variant="body2" color="textSecondary">
                Supported formats: PDF, DOCX, TXT, MD, HTML, JSON, CSV, XML (Max 50MB per file)
              </Typography>
              <input
                id="file-input"
                type="file"
                multiple
                accept=".pdf,.docx,.doc,.txt,.md,.html,.htm,.json,.csv,.xml"
                onChange={(e) => handleFileSelect(e.target.files)}
                style={{ display: 'none' }}
              />
            </Box>
          </Grid>

          {/* Selected Files */}
          {selectedFiles.length > 0 && (
            <Grid item xs={12}>
              <Typography variant="h6" gutterBottom>
                Selected Files ({selectedFiles.length})
              </Typography>
              <Box sx={{ maxHeight: 300, overflow: 'auto' }}>
                {selectedFiles.map((file, index) => {
                  const progress = uploadProgress.find(p => p.filename === file.name);
                  return (
                    <Card key={index} sx={{ mb: 1 }}>
                      <CardContent sx={{ py: 1 }}>
                        <Box display="flex" alignItems="center" justifyContent="space-between">
                          <Box display="flex" alignItems="center" flex={1}>
                            {getFileIcon(file.name)}
                            <Box ml={1} flex={1}>
                              <Typography variant="body2" noWrap>
                                {file.name}
                              </Typography>
                              <Typography variant="caption" color="textSecondary">
                                {formatFileSize(file.size)}
                              </Typography>
                            </Box>
                          </Box>
                          
                          <Box display="flex" alignItems="center">
                            {progress && (
                              <>
                                {getStatusIcon(progress.status)}
                                <Typography variant="caption" sx={{ ml: 1 }}>
                                  {progress.status}
                                </Typography>
                              </>
                            )}
                            <IconButton
                              size="small"
                              onClick={() => handleRemoveFile(file.name)}
                              sx={{ ml: 1 }}
                            >
                              <Close />
                            </IconButton>
                          </Box>
                        </Box>
                        
                        {progress && (
                          <Box mt={1}>
                            <LinearProgress 
                              variant="determinate" 
                              value={progress.progress} 
                              color={progress.status === 'error' ? 'error' : 'primary'}
                            />
                            {progress.message && (
                              <Typography variant="caption" color="textSecondary">
                                {progress.message}
                              </Typography>
                            )}
                          </Box>
                        )}
                      </CardContent>
                    </Card>
                  );
                })}
              </Box>
            </Grid>
          )}

          {/* Upload Progress Summary */}
          {uploadProgress.length > 0 && (
            <Grid item xs={12}>
              <Box display="flex" gap={1} flexWrap="wrap">
                <GameChip 
                  label={`Uploading: ${uploadProgress.filter(p => p.status === 'uploading').length}`}
                  color="primary"
                  size="small"
                />
                <GameChip 
                  label={`Processing: ${uploadProgress.filter(p => p.status === 'processing').length}`}
                  color="warning"
                  size="small"
                />
                <GameChip 
                  label={`Completed: ${uploadProgress.filter(p => p.status === 'completed').length}`}
                  color="success"
                  size="small"
                />
                <GameChip 
                  label={`Failed: ${uploadProgress.filter(p => p.status === 'error').length}`}
                  color="error"
                  size="small"
                />
              </Box>
            </Grid>
          )}

          {/* Error Messages */}
          {uploadProgress.some(p => p.status === 'error') && (
            <Grid item xs={12}>
              <Alert severity="error">
                Some files failed to upload. Please check the file formats and try again.
              </Alert>
            </Grid>
          )}
        </Grid>
      </DialogContent>
      
      <DialogActions>
        <Button onClick={handleClose}>Cancel</Button>
        <Button
          onClick={handleUpload}
          variant="contained"
          disabled={selectedFiles.length === 0 || uploadMutation.isPending}
          startIcon={<CloudUpload />}
        >
          Upload {selectedFiles.length > 0 && `(${selectedFiles.length})`}
        </Button>
      </DialogActions>
    </GameDialog>
  );
} 