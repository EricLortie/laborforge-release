import React, { useCallback, useMemo, useState } from 'react'
import Archive from '@mui/icons-material/Archive'
import Article from '@mui/icons-material/Article'
import AudioFile from '@mui/icons-material/AudioFile'
import CheckCircle from '@mui/icons-material/CheckCircle'
import Close from '@mui/icons-material/Close'
import CloudUpload from '@mui/icons-material/CloudUpload'
import Code from '@mui/icons-material/Code'
import Delete from '@mui/icons-material/Delete'
import Description from '@mui/icons-material/Description'
import Download from '@mui/icons-material/Download'
import Error from '@mui/icons-material/Error'
import ExpandMore from '@mui/icons-material/ExpandMore'
import Image from '@mui/icons-material/Image'
import Info from '@mui/icons-material/Info'
import PlayArrow from '@mui/icons-material/PlayArrow'
import Refresh from '@mui/icons-material/Refresh'
import Settings from '@mui/icons-material/Settings'
import Speed from '@mui/icons-material/Speed'
import Stop from '@mui/icons-material/Stop'
import Storage from '@mui/icons-material/Storage'
import Transform from '@mui/icons-material/Transform'
import VideoFile from '@mui/icons-material/VideoFile'
import Visibility from '@mui/icons-material/Visibility'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  FormControlLabel,
  FormHelperText,
  Grid,
  IconButton,
  InputLabel,
  LinearProgress,
  List,
  ListItem,
  ListItemIcon,
  ListItemSecondaryAction,
  ListItemText,
  MenuItem,
  Select,
  Step,
  StepContent,
  StepLabel,
  Stepper,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ProcessingWorkflow, fileProcessingApi } from '../../api/fileProcessing'
import { formatFileSize, getFileIcon } from '../../utils/fileUtils'
import { useEcosystem } from '../EcosystemProvider'
import { useSession } from '../SessionManager'
import { GameAccordion, GameChip, GameDialog, GameTooltip } from '../game'

interface FileProcessingDialogProps {
  open: boolean;
  onClose: () => void;
  workflows?: ProcessingWorkflow[];
}

interface ProcessingFile {
  file: File;
  status: 'pending' | 'uploading' | 'processing' | 'completed' | 'error';
  progress: number;
  message?: string;
  result?: any;
  error?: string;
}

interface ProcessingOptions {
  workflow: string;
  chunkingStrategy: string;
  transformationOptions: {
    resize?: { width?: number; height?: number };
    convertMode?: string;
    filters?: Record<string, boolean>;
    jpegQuality?: number;
    webpQuality?: number;
  };
  metadata: Record<string, any>;
}

export default function FileProcessingDialog({ 
  open, 
  onClose, 
  workflows = [] 
}: FileProcessingDialogProps) {
  const { id: ecosystemId } = useEcosystem();
  const { user } = useSession();
  const queryClient = useQueryClient();
  
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [processingFiles, setProcessingFiles] = useState<ProcessingFile[]>([]);
  const [activeStep, setActiveStep] = useState(0);
  const [dragActive, setDragActive] = useState(false);
  const [processingOptions, setProcessingOptions] = useState<ProcessingOptions>({
    workflow: 'content_extraction',
    chunkingStrategy: 'smart',
    transformationOptions: {},
    metadata: {}
  });

  // Queries
  const { data: availableWorkflows } = useQuery({
    queryKey: ['file-processing-workflows', ecosystemId],
    queryFn: () => fileProcessingApi.getAvailableWorkflows(),
    enabled: !!ecosystemId && open
  });

  const { data: supportedMimeTypes } = useQuery({
    queryKey: ['file-processing-supported-mime-types', ecosystemId],
    queryFn: () => fileProcessingApi.getSupportedMimeTypes(),
    enabled: !!ecosystemId && open
  });

  const { data: supportedTransformations } = useQuery({
    queryKey: ['file-processing-supported-transformations', ecosystemId],
    queryFn: () => fileProcessingApi.getSupportedTransformations(),
    enabled: !!ecosystemId && open
  });

  // Mutations
  const processFilesMutation = useMutation({
    mutationFn: async ({ files, options }: { files: File[]; options: ProcessingOptions }) => {
      // Create batch job for processing
      const fileData = files.map(file => ({
        file_path: file.name, // In real implementation, this would be the uploaded file path
        mime_type: file.type,
        metadata: {
          original_filename: file.name,
          file_size: file.size,
          uploaded_by: user?.id,
          ecosystem_id: ecosystemId,
          ...options.metadata
        }
      }));

      const result = await fileProcessingApi.createBatchJob(options.workflow, fileData, {
        chunking_strategy: options.chunkingStrategy,
        transformation_options: options.transformationOptions
      });

      return result;
    },
    onSuccess: (data) => {
      setProcessingFiles(prev => 
        prev.map(pf => ({ ...pf, status: 'completed', progress: 100, message: 'Processing completed' }))
      );
      
      // Invalidate queries to refresh data
      queryClient.invalidateQueries({ queryKey: ['file-processing-job-queue'] });
      queryClient.invalidateQueries({ queryKey: ['file-processing-storage-stats'] });
      
      // Close dialog after success
      setTimeout(() => {
        handleClose();
      }, 2000);
    },
    onError: (error) => {
      setProcessingFiles(prev => 
        prev.map(pf => ({ ...pf, status: 'error', error: error.message }))
      );
    }
  });

  // Handlers
  const handleFileSelect = useCallback((files: FileList | null) => {
    if (!files) return;
    
    const newFiles = Array.from(files).filter(file => {
      // Check file size (max 100MB for processing)
      if (file.size > 100 * 1024 * 1024) {
        alert(`File ${file.name} is too large. Maximum size is 100MB.`);
        return false;
      }
      
      // Check if MIME type is supported
      if (supportedMimeTypes && !supportedMimeTypes.includes(file.type)) {
        alert(`File type ${file.type} is not supported for processing.`);
        return false;
      }
      
      return true;
    });
    
    setSelectedFiles(prev => [...prev, ...newFiles]);
    
    // Initialize processing files
    const newProcessingFiles = newFiles.map(file => ({
      file,
      status: 'pending' as const,
      progress: 0,
      message: 'Ready for processing'
    }));
    
    setProcessingFiles(prev => [...prev, ...newProcessingFiles]);
  });

  const handleDrag = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
  }, []);

  const handleDragIn = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.dataTransfer.items && e.dataTransfer.items.length > 0) {
      setDragActive(true);
    }
  }, []);

  const handleDragOut = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
  }, []);

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      handleFileSelect(e.dataTransfer.files);
    }
  }, [handleFileSelect]);

  const handleRemoveFile = useCallback((index: number) => {
    setSelectedFiles(prev => prev.filter((_, i) => i !== index));
    setProcessingFiles(prev => prev.filter((_, i) => i !== index));
  }, []);

  const handleClearFiles = useCallback(() => {
    setSelectedFiles([]);
    setProcessingFiles([]);
  }, []);

  const handleProcessFiles = useCallback(() => {
    if (selectedFiles.length === 0) return;
    
    // Update processing files status
    setProcessingFiles(prev => 
      prev.map(pf => ({ ...pf, status: 'processing', progress: 0, message: 'Starting processing...' }))
    );
    
    // Start processing
    processFilesMutation.mutate({ files: selectedFiles, options: processingOptions });
  }, [selectedFiles, processingOptions, processFilesMutation]);

  const handleClose = useCallback(() => {
    setSelectedFiles([]);
    setProcessingFiles([]);
    setActiveStep(0);
    setDragActive(false);
    onClose();
  }, [onClose]);

  const handleNext = () => {
    setActiveStep((prevActiveStep) => prevActiveStep + 1);
  };

  const handleBack = () => {
    setActiveStep((prevActiveStep) => prevActiveStep - 1);
  };

  const handleReset = () => {
    setActiveStep(0);
  };

  // File type grouping
  const fileGroups = useMemo(() => {
    const groups: Record<string, ProcessingFile[]> = {
      'Documents': [],
      'Images': [],
      'Media': [],
      'Other': []
    };

    processingFiles.forEach(pf => {
      const mimeType = pf.file.type;
      if (mimeType.startsWith('text/') || mimeType.includes('pdf') || mimeType.includes('document')) {
        groups['Documents'].push(pf);
      } else if (mimeType.startsWith('image/')) {
        groups['Images'].push(pf);
      } else if (mimeType.startsWith('video/') || mimeType.startsWith('audio/')) {
        groups['Media'].push(pf);
      } else {
        groups['Other'].push(pf);
      }
    });

    return groups;
  }, [processingFiles]);

  // Workflow steps
  const steps = [
    {
      label: 'Select Files',
      description: 'Choose files to process and configure options'
    },
    {
      label: 'Configure Processing',
      description: 'Set workflow parameters and transformation options'
    },
    {
      label: 'Review & Process',
      description: 'Review configuration and start processing'
    }
  ];

  // Get file icon based on MIME type
  const getFileIconComponent = (mimeType: string) => {
    if (mimeType.startsWith('image/')) return <Image />;
    if (mimeType.startsWith('video/')) return <VideoFile />;
    if (mimeType.startsWith('audio/')) return <AudioFile />;
    if (mimeType.includes('pdf') || mimeType.includes('document')) return <Description />;
    if (mimeType.includes('code') || mimeType.includes('text')) return <Code />;
    if (mimeType.includes('archive') || mimeType.includes('zip')) return <Archive />;
    return <Article />;
  };

  return (
    <GameDialog compat 
      open={open} 
      onClose={handleClose}
      maxWidth="lg"
      fullWidth
    >
      <DialogTitle>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <Typography variant="h6">
            Advanced File Processing
          </Typography>
          <IconButton onClick={handleClose} size="small">
            <Close />
          </IconButton>
        </Box>
      </DialogTitle>

      <DialogContent>
        {/* Stepper */}
        <Box sx={{ mb: 3 }}>
          <Stepper activeStep={activeStep} orientation="horizontal">
            {steps.map((step, index) => (
              <Step key={step.label}>
                <StepLabel>
                  <Typography variant="subtitle2">{step.label}</Typography>
                </StepLabel>
              </Step>
            ))}
          </Stepper>
        </Box>

        {/* Step Content */}
        <Box>
          {/* Step 1: File Selection */}
          {activeStep === 0 && (
            <Box>
              <Typography variant="h6" gutterBottom>
                Select Files for Processing
              </Typography>
              
              {/* Drag & Drop Area */}
              <Box
                sx={{
                  border: '2px dashed',
                  borderColor: dragActive ? 'primary.main' : 'grey.300',
                  borderRadius: 2,
                  p: 4,
                  textAlign: 'center',
                  backgroundColor: dragActive ? 'primary.50' : 'grey.50',
                  transition: 'all 0.2s ease',
                  mb: 3
                }}
                onDragEnter={handleDragIn}
                onDragLeave={handleDragOut}
                onDragOver={handleDrag}
                onDrop={handleDrop}
              >
                <CloudUpload sx={{ fontSize: 48, color: 'primary.main', mb: 2 }} />
                <Typography variant="h6" gutterBottom>
                  Drag & Drop Files Here
                </Typography>
                <Typography variant="body2" color="text.secondary" paragraph>
                  or click to browse files
                </Typography>
                <Button
                  variant="contained"
                  component="label"
                  startIcon={<CloudUpload />}
                >
                  Browse Files
                  <input
                    type="file"
                    multiple
                    hidden
                    onChange={(e) => handleFileSelect(e.target.files)}
                  />
                </Button>
                <Typography variant="caption" color="text.secondary" sx={{ mt: 2, display: 'block' }}>
                  Supported formats: PDF, Office documents, images, text files, and more
                </Typography>
              </Box>

              {/* Selected Files */}
              {selectedFiles.length > 0 && (
                <Box>
                  <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
                    <Typography variant="h6">
                      Selected Files ({selectedFiles.length})
                    </Typography>
                    <Button
                      size="small"
                      color="error"
                      variant="outlined"
                      onClick={handleClearFiles}
                    >
                      Clear All
                    </Button>
                  </Box>
                  
                  <Grid container spacing={2}>
                    {selectedFiles.map((file, index) => (
                      <Grid item xs={12} sm={6} md={4} key={index}>
                        <Card elevation={1}>
                          <CardContent sx={{ p: 2 }}>
                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                              {getFileIconComponent(file.type)}
                              <Typography variant="body2" noWrap sx={{ flex: 1 }}>
                                {file.name}
                              </Typography>
                              <IconButton
                                size="small"
                                color="error"
                                onClick={() => handleRemoveFile(index)}
                              >
                                <Delete />
                              </IconButton>
                            </Box>
                            <Typography variant="caption" color="text.secondary">
                              {formatFileSize(file.size)} • {file.type}
                            </Typography>
                          </CardContent>
                        </Card>
                      </Grid>
                    ))}
                  </Grid>
                </Box>
              )}
            </Box>
          )}

          {/* Step 2: Configuration */}
          {activeStep === 1 && (
            <Box>
              <Typography variant="h6" gutterBottom>
                Configure Processing Options
              </Typography>
              
              <Grid container spacing={3}>
                {/* Workflow Selection */}
                <Grid item xs={12} md={6}>
                  <FormControl fullWidth>
                    <InputLabel>Processing Workflow</InputLabel>
                    <Select
                      value={processingOptions.workflow}
                      onChange={(e) => setProcessingOptions(prev => ({ 
                        ...prev, 
                        workflow: e.target.value 
                      }))}
                      label="Processing Workflow"
                    >
                      {availableWorkflows?.map((workflow) => (
                        <MenuItem key={workflow.name} value={workflow.name}>
                          <Box>
                            <Typography variant="body2">
                              {workflow.display_name}
                            </Typography>
                            <Typography variant="caption" color="text.secondary">
                              {workflow.description}
                            </Typography>
                          </Box>
                        </MenuItem>
                      ))}
                    </Select>
                    <FormHelperText>
                      Choose the processing workflow to apply to your files
                    </FormHelperText>
                  </FormControl>
                </Grid>

                {/* Chunking Strategy */}
                <Grid item xs={12} md={6}>
                  <FormControl fullWidth>
                    <InputLabel>Chunking Strategy</InputLabel>
                    <Select
                      value={processingOptions.chunkingStrategy}
                      onChange={(e) => setProcessingOptions(prev => ({ 
                        ...prev, 
                        chunkingStrategy: e.target.value 
                      }))}
                      label="Chunking Strategy"
                    >
                      <MenuItem value="fixed_size">Fixed Size</MenuItem>
                      <MenuItem value="semantic">Semantic (Recommended)</MenuItem>
                      <MenuItem value="paragraph">Paragraph-based</MenuItem>
                    </Select>
                    <FormHelperText>
                      How to split text content for processing
                    </FormHelperText>
                  </FormControl>
                </Grid>

                {/* Transformation Options */}
                <Grid item xs={12}>
                  <GameAccordion compat>
                    <AccordionSummary expandIcon={<ExpandMore />}>
                      <Typography variant="subtitle1">
                        Transformation Options
                      </Typography>
                    </AccordionSummary>
                    <AccordionDetails>
                      <Grid container spacing={2}>
                        <Grid item xs={12} md={6}>
                          <Typography variant="subtitle2" gutterBottom>
                            Image Transformations
                          </Typography>
                          <FormControlLabel
                            control={
                              <Switch
                                checked={!!processingOptions.transformationOptions.resize}
                                onChange={(e) => setProcessingOptions(prev => ({
                                  ...prev,
                                  transformationOptions: {
                                    ...prev.transformationOptions,
                                    resize: e.target.checked ? {} : undefined
                                  }
                                }))}
                              />
                            }
                            label="Enable resizing"
                          />
                          {processingOptions.transformationOptions.resize && (
                            <Box sx={{ mt: 2, ml: 2 }}>
                              <Grid container spacing={2}>
                                <Grid item xs={6}>
                                  <TextField
                                    label="Width"
                                    type="number"
                                    size="small"
                                    value={processingOptions.transformationOptions.resize.width || ''}
                                    onChange={(e) => setProcessingOptions(prev => ({
                                      ...prev,
                                      transformationOptions: {
                                        ...prev.transformationOptions,
                                        resize: {
                                          ...prev.transformationOptions.resize,
                                          width: e.target.value ? parseInt(e.target.value) : undefined
                                        }
                                      }
                                    }))}
                                  />
                                </Grid>
                                <Grid item xs={6}>
                                  <TextField
                                    label="Height"
                                    type="number"
                                    size="small"
                                    value={processingOptions.transformationOptions.resize.height || ''}
                                    onChange={(e) => setProcessingOptions(prev => ({
                                      ...prev,
                                      transformationOptions: {
                                        ...prev.transformationOptions,
                                        resize: {
                                          ...prev.transformationOptions.resize,
                                          height: e.target.value ? parseInt(e.target.value) : undefined
                                        }
                                      }
                                    }))}
                                  />
                                </Grid>
                              </Grid>
                            </Box>
                          )}
                        </Grid>
                        
                        <Grid item xs={12} md={6}>
                          <Typography variant="subtitle2" gutterBottom>
                            Quality Settings
                          </Typography>
                          <TextField
                            label="JPEG Quality"
                            type="number"
                            size="small"
                            fullWidth
                            value={processingOptions.transformationOptions.jpegQuality || 85}
                            onChange={(e) => setProcessingOptions(prev => ({
                              ...prev,
                              transformationOptions: {
                                ...prev.transformationOptions,
                                jpegQuality: parseInt(e.target.value)
                              }
                            }))}
                            inputProps={{ min: 1, max: 100 }}
                            sx={{ mb: 2 }}
                          />
                          <TextField
                            label="WebP Quality"
                            type="number"
                            size="small"
                            fullWidth
                            value={processingOptions.transformationOptions.webpQuality || 80}
                            onChange={(e) => setProcessingOptions(prev => ({
                              ...prev,
                              transformationOptions: {
                                ...prev.transformationOptions,
                                webpQuality: parseInt(e.target.value)
                              }
                            }))}
                            inputProps={{ min: 1, max: 100 }}
                          />
                        </Grid>
                      </Grid>
                    </AccordionDetails>
                  </GameAccordion>
                </Grid>

                {/* Metadata */}
                <Grid item xs={12}>
                  <TextField
                    label="Additional Metadata (JSON)"
                    multiline
                    rows={3}
                    fullWidth
                    value={JSON.stringify(processingOptions.metadata, null, 2)}
                    onChange={(e) => {
                      try {
                        const metadata = JSON.parse(e.target.value);
                        setProcessingOptions(prev => ({ ...prev, metadata }));
                      } catch (error) {
                        // Invalid JSON, ignore
                      }
                    }}
                    helperText="Add custom metadata for processing (optional)"
                  />
                </Grid>
              </Grid>
            </Box>
          )}

          {/* Step 3: Review & Process */}
          {activeStep === 2 && (
            <Box>
              <Typography variant="h6" gutterBottom>
                Review Configuration & Start Processing
              </Typography>
              
              {/* Configuration Summary */}
              <Card elevation={1} sx={{ mb: 3 }}>
                <CardContent>
                  <Typography variant="subtitle1" gutterBottom>
                    Processing Configuration
                  </Typography>
                  <Grid container spacing={2}>
                    <Grid item xs={12} md={6}>
                      <Typography variant="body2">
                        <strong>Workflow:</strong> {processingOptions.workflow.replace('_', ' ').toUpperCase()}
                      </Typography>
                      <Typography variant="body2">
                        <strong>Chunking:</strong> {processingOptions.chunkingStrategy}
                      </Typography>
                      <Typography variant="body2">
                        <strong>Files:</strong> {selectedFiles.length}
                      </Typography>
                    </Grid>
                    <Grid item xs={12} md={6}>
                      <Typography variant="body2">
                        <strong>Total Size:</strong> {formatFileSize(selectedFiles.reduce((sum, f) => sum + f.size, 0))}
                      </Typography>
                      <Typography variant="body2">
                        <strong>Transformations:</strong> {Object.keys(processingOptions.transformationOptions).length > 0 ? 'Enabled' : 'None'}
                      </Typography>
                    </Grid>
                  </Grid>
                </CardContent>
              </Card>

              {/* File Processing Status */}
              {processingFiles.length > 0 && (
                <Box>
                  <Typography variant="subtitle1" gutterBottom>
                    Processing Status
                  </Typography>
                  
                  {Object.entries(fileGroups).map(([groupName, files]) => {
                    if (files.length === 0) return null;
                    
                    return (
                      <GameAccordion compat key={groupName} sx={{ mb: 2 }}>
                        <AccordionSummary expandIcon={<ExpandMore />}>
                          <Typography variant="subtitle2">
                            {groupName} ({files.length})
                          </Typography>
                        </AccordionSummary>
                        <AccordionDetails>
                          <List dense>
                            {files.map((pf, index) => (
                              <ListItem key={index}>
                                <ListItemIcon>
                                  {getFileIconComponent(pf.file.type)}
                                </ListItemIcon>
                                <ListItemText
                                  primary={pf.file.name}
                                  secondary={
                                    <Box>
                                      <Typography variant="body2" color="text.secondary">
                                        {pf.message}
                                      </Typography>
                                      {pf.status === 'processing' && (
                                        <LinearProgress 
                                          variant="determinate" 
                                          value={pf.progress} 
                                          sx={{ mt: 1, height: 4 }}
                                        />
                                      )}
                                    </Box>
                                  }
                                />
                                <ListItemSecondaryAction>
                                  <GameChip
                                    label={pf.status}
                                    color={
                                      pf.status === 'completed' ? 'success' :
                                      pf.status === 'error' ? 'error' :
                                      pf.status === 'processing' ? 'primary' : 'default'
                                    }
                                    size="small"
                                  />
                                </ListItemSecondaryAction>
                              </ListItem>
                            ))}
                          </List>
                        </AccordionDetails>
                      </GameAccordion>
                    );
                  })}
                </Box>
              )}

              {/* Processing Progress */}
              {processFilesMutation.isPending && (
                <Box sx={{ mt: 3 }}>
                  <Typography variant="subtitle1" gutterBottom>
                    Processing Files...
                  </Typography>
                  <LinearProgress sx={{ height: 8, borderRadius: 4 }} />
                  <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                    This may take several minutes depending on file sizes and complexity
                  </Typography>
                </Box>
              )}

              {/* Error Display */}
              {processFilesMutation.isError && (
                <Alert severity="error" sx={{ mt: 2 }}>
                  {processFilesMutation.error?.message || 'An error occurred during processing'}
                </Alert>
              )}
            </Box>
          )}
        </Box>
      </DialogContent>

      <DialogActions sx={{ p: 3 }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', width: '100%' }}>
          <Box>
            {activeStep > 0 && (
              <Button onClick={handleBack} sx={{ mr: 1 }}>
                Back
              </Button>
            )}
            {activeStep === steps.length - 1 && (
              <Button onClick={handleReset}>
                Reset
              </Button>
            )}
          </Box>
          
          <Box>
            <Button onClick={handleClose} sx={{ mr: 1 }}>
              Cancel
            </Button>
            {activeStep < steps.length - 1 && (
              <Button
                variant="contained"
                onClick={handleNext}
                disabled={selectedFiles.length === 0}
              >
                Next
              </Button>
            )}
            {activeStep === steps.length - 1 && (
              <Button
                variant="contained"
                onClick={handleProcessFiles}
                disabled={selectedFiles.length === 0 || processFilesMutation.isPending}
                startIcon={processFilesMutation.isPending ? <CircularProgress size={16} /> : <PlayArrow />}
              >
                {processFilesMutation.isPending ? 'Processing...' : 'Start Processing'}
              </Button>
            )}
          </Box>
        </Box>
      </DialogActions>
    </GameDialog>
  );
} 