import React, { useCallback, useMemo, useState } from 'react'
import Article from '@mui/icons-material/Article'
import Assessment from '@mui/icons-material/Assessment'
import CheckCircle from '@mui/icons-material/CheckCircle'
import CloudUpload from '@mui/icons-material/CloudUpload'
import Error from '@mui/icons-material/Error'
import Info from '@mui/icons-material/Info'
import Memory from '@mui/icons-material/Memory'
import PlayArrow from '@mui/icons-material/PlayArrow'
import Queue from '@mui/icons-material/Queue'
import Refresh from '@mui/icons-material/Refresh'
import Schedule from '@mui/icons-material/Schedule'
import Settings from '@mui/icons-material/Settings'
import Speed from '@mui/icons-material/Speed'
import Stop from '@mui/icons-material/Stop'
import Storage from '@mui/icons-material/Storage'
import Transform from '@mui/icons-material/Transform'
import Warning from '@mui/icons-material/Warning'
import {
  Alert,
  AlertTitle,
  Box,
  Button,
  Card,
  CardActions,
  CardContent,
  CircularProgress,
  Divider,
  Grid,
  IconButton,
  LinearProgress,
  Paper,
  Snackbar,
  Tab,
  Tabs,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BatchProcessingJob, ProcessingWorkflow, fileProcessingApi } from '../../api/fileProcessing'
import { formatDate } from '../../utils/dateUtils'
import { formatFileSize } from '../../utils/fileUtils'
import { useEcosystem } from '../EcosystemProvider'
import { useSession } from '../SessionManager'
import { GameChip, GameTooltip } from '../game'

// Tab Panel Component
interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
}

function TabPanel(props: TabPanelProps) {
  const { children, value, index, ...other } = props;

  return (
    <div
      role="tabpanel"
      hidden={value !== index}
      id={`file-processing-tabpanel-${index}`}
      aria-labelledby={`file-processing-tab-${index}`}
      {...other}
    >
      {value === index && (
        <Box sx={{ p: 3 }}>
          {children}
        </Box>
      )}
    </div>
  );
}

// Status helpers shared by the main panel and its module-scope sub-tabs (e.g. BatchJobsTab).
function getStatusColor(status: string) {
  switch (status) {
    case 'completed': return 'success';
    case 'running': return 'primary';
    case 'queued': return 'warning';
    case 'failed': return 'error';
    case 'cancelled': return 'default';
    default: return 'default';
  }
}

function getStatusIcon(status: string) {
  switch (status) {
    case 'completed': return <CheckCircle />;
    case 'running': return <CircularProgress size={16} />;
    case 'queued': return <Schedule />;
    case 'failed': return <Error />;
    case 'cancelled': return <Stop />;
    default: return <Info />;
  }
}

// Main File Processing Tab Panel Component
interface FileProcessingTabPanelProps {
  setSnackbar: (snackbar: {
    open: boolean;
    message: string;
    severity: 'success' | 'error' | 'info';
  }) => void;
}

export default function FileProcessingTabPanel({ setSnackbar }: FileProcessingTabPanelProps) {
  const { id: ecosystemId } = useEcosystem();
  const { user } = useSession();
  const queryClient = useQueryClient();
  
  const [tabValue, setTabValue] = useState(0);
  const [snackbar, setLocalSnackbar] = useState<{
    open: boolean;
    message: string;
    severity: 'success' | 'error' | 'info';
  }>({
    open: false,
    message: '',
    severity: 'info'
  });

  // Queries
  const { data: workflows, isLoading: workflowsLoading, error: workflowsError } = useQuery({
    queryKey: ['file-processing-workflows', ecosystemId],
    queryFn: () => fileProcessingApi.getAvailableWorkflows(),
    enabled: !!ecosystemId,
    // Ensure workflows is always an array, even on API failure
    select: (data) => data || [],
    // Provide fallback data
    initialData: [],
    // Add error handling
    retry: false,
    retryOnMount: false
  });

  const { data: jobQueueStatus, isLoading: queueLoading, error: queueError } = useQuery({
    queryKey: ['file-processing-job-queue', ecosystemId],
    queryFn: () => fileProcessingApi.getJobQueueStatus(),
    enabled: !!ecosystemId,
    refetchInterval: 5000, // Refresh every 5 seconds
    // Ensure jobQueueStatus is always an object, even on API failure
    select: (data) => data || null,
    initialData: null,
    // Add error handling
    retry: false,
    retryOnMount: false
  });

  const { data: storageStats, isLoading: storageLoading, error: storageError } = useQuery({
    queryKey: ['file-processing-storage-stats', ecosystemId],
    queryFn: () => fileProcessingApi.getStorageUsageStats(),
    enabled: !!ecosystemId,
    // Ensure storageStats is always an object, even on API failure
    select: (data) => data || null,
    initialData: null,
    // Add error handling
    retry: false,
    retryOnMount: false
  });

  const { data: performanceSummary, isLoading: performanceLoading, error: performanceError } = useQuery({
    queryKey: ['file-processing-performance', ecosystemId],
    queryFn: () => fileProcessingApi.getPerformanceSummary(),
    enabled: !!ecosystemId,
    // Ensure performanceSummary is always an object, even on API failure
    select: (data) => data || null,
    initialData: null,
    // Add error handling
    retry: false,
    retryOnMount: false
  });

  // Mutations
  const cancelJobMutation = useMutation({
    mutationFn: (jobId: string) => fileProcessingApi.cancelBatchJob(jobId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['file-processing-job-queue'] });
      setLocalSnackbar({
        open: true,
        message: 'Job cancelled successfully',
        severity: 'success'
      });
    },
    onError: (error) => {
      setLocalSnackbar({
        open: true,
        message: `Failed to cancel job: ${error.message}`,
        severity: 'error'
      });
    }
  });

  const clearCacheMutation = useMutation({
    mutationFn: () => fileProcessingApi.clearEcosystemCache(),
    onSuccess: () => {
      setLocalSnackbar({
        open: true,
        message: 'Cache cleared successfully',
        severity: 'success'
      });
    },
    onError: (error) => {
      setLocalSnackbar({
        open: true,
        message: `Failed to clear cache: ${error.message}`,
        severity: 'error'
      });
    }
  });

  // Handlers
  const handleTabChange = (event: React.SyntheticEvent, newValue: number) => {
    setTabValue(newValue);
  };

  const handleCancelJob = (jobId: string) => {
    cancelJobMutation.mutate(jobId);
  };

  const handleClearCache = () => {
    clearCacheMutation.mutate();
  };

  const handleSnackbarClose = () => {
    setLocalSnackbar(prev => ({ ...prev, open: false }));
  };

  // Tab configuration
  const tabs = [
    {
      label: 'Workflows',
      icon: <PlayArrow />,
      description: 'Configure and manage processing workflows'
    },
    {
      label: 'Batch Jobs',
      icon: <Queue />,
      description: 'Monitor and control batch processing jobs'
    },
    {
      label: 'Storage & Cache',
      icon: <Storage />,
      description: 'Storage usage and cache management'
    },
    {
      label: 'Performance',
      icon: <Speed />,
      description: 'Performance metrics and monitoring'
    }
  ];

  return (
    <Box sx={{ width: '100%' }}>
      {/* Header */}
      <Paper elevation={1} sx={{ p: 3, mb: 3 }}>
        <Typography variant="h4" gutterBottom>
          File Processing
        </Typography>
        <Typography variant="body1" color="text.secondary">
          Advanced file processing workflows including content extraction, vector embedding, and file transformation
        </Typography>
      </Paper>

      {/* Tabs */}
      <Paper elevation={1} sx={{ mb: 3 }}>
        <Tabs
          value={tabValue}
          onChange={handleTabChange}
          aria-label="file processing tabs"
          variant="scrollable"
          scrollButtons="auto"
        >
          {tabs.map((tab, index) => (
            <Tab
              key={index}
              label={
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  {tab.icon}
                  {tab.label}
                </Box>
              }
              {...a11yProps(index)}
            />
          ))}
        </Tabs>
      </Paper>

      {/* Tab Panels */}
      <TabPanel value={tabValue} index={0}>
        <WorkflowsTab 
          workflows={workflows} 
          isLoading={workflowsLoading}
          setSnackbar={setLocalSnackbar}
        />
      </TabPanel>

      <TabPanel value={tabValue} index={1}>
        <BatchJobsTab 
          jobQueueStatus={jobQueueStatus}
          isLoading={queueLoading}
          onCancelJob={handleCancelJob}
          setSnackbar={setLocalSnackbar}
        />
      </TabPanel>

      <TabPanel value={tabValue} index={2}>
        <StorageCacheTab 
          storageStats={storageStats}
          isLoading={storageLoading}
          onClearCache={handleClearCache}
          isClearingCache={clearCacheMutation.isPending}
          setSnackbar={setLocalSnackbar}
        />
      </TabPanel>

      <TabPanel value={tabValue} index={3}>
        <PerformanceTab 
          performanceSummary={performanceSummary}
          isLoading={performanceLoading}
          setSnackbar={setLocalSnackbar}
        />
      </TabPanel>

      {/* Snackbar */}
      <Snackbar
        open={snackbar.open}
        autoHideDuration={6000}
        onClose={handleSnackbarClose}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
      >
        <Alert
          onClose={handleSnackbarClose}
          severity={snackbar.severity}
          sx={{ width: '100%' }}
        >
          {snackbar.message}
        </Alert>
      </Snackbar>
    </Box>
  );
}

// Accessibility helper
function a11yProps(index: number) {
  return {
    id: `file-processing-tab-${index}`,
    'aria-controls': `file-processing-tabpanel-${index}`,
  };
}

// Workflows Tab Component
interface WorkflowsTabProps {
  workflows?: ProcessingWorkflow[];
  isLoading: boolean;
  setSnackbar: (snackbar: { open: boolean; message: string; severity: 'success' | 'error' | 'info' }) => void;
}

function WorkflowsTab({ workflows, isLoading, setSnackbar }: WorkflowsTabProps) {
  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}>
        <CircularProgress />
      </Box>
    );
  }

  // Check if there's an error (workflows will be empty array if API fails)
  if (!workflows || workflows.length === 0) {
    return (
      <Alert severity="info">
        <AlertTitle>File Processing Workflows</AlertTitle>
        <Typography variant="body2" sx={{ mb: 2 }}>
          Advanced file processing workflows are not yet implemented in the backend.
        </Typography>
        <Typography variant="body2" sx={{ mb: 2 }}>
          This feature will include:
        </Typography>
        <Box component="ul" sx={{ pl: 2, mb: 2 }}>
          <li>Content extraction from various file formats</li>
          <li>Vector embedding generation</li>
          <li>File transformation and conversion</li>
          <li>Batch processing workflows</li>
        </Box>
        <Typography variant="body2" color="text.secondary">
          For now, use the basic file upload and vector processing features available in other tabs.
        </Typography>
      </Alert>
    );
  }

  return (
    <Grid container spacing={3}>
      {workflows.map((workflow) => (
        <Grid item xs={12} md={6} lg={4} key={workflow.name}>
          <Card elevation={2}>
            <CardContent>
              <Typography variant="h6" gutterBottom>
                {workflow.display_name}
              </Typography>
              <Typography variant="body2" color="text.secondary" paragraph>
                {workflow.description}
              </Typography>
              
              <Box sx={{ mb: 2 }}>
                <GameChip 
                  label={`${workflow.total_stages} stages`}
                  size="small"
                  color="primary"
                  variant="outlined"
                />
              </Box>

              <Typography variant="subtitle2" gutterBottom>
                Processing Stages:
              </Typography>
              <Box component="ul" sx={{ pl: 2, m: 0 }}>
                {workflow.stages.map((stage, index) => (
                  <Box component="li" key={index} sx={{ mb: 1 }}>
                    <Typography variant="body2">
                      <strong>{index + 1}.</strong> {stage.description}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      Timeout: {stage.timeout}s | Retry: {stage.retry_on_failure ? 'Yes' : 'No'}
                    </Typography>
                  </Box>
                ))}
              </Box>
            </CardContent>
            <CardActions>
              <Button 
                size="small" 
                startIcon={<PlayArrow />}
                variant="contained"
                fullWidth
              >
                Start Workflow
              </Button>
            </CardActions>
          </Card>
        </Grid>
      ))}
    </Grid>
  );
}

// Batch Jobs Tab Component
interface BatchJobsTabProps {
  jobQueueStatus?: {
    queue_length: number;
    active_jobs: number;
    max_concurrent_jobs: number;
    available_slots: number;
    queued_jobs: Array<Partial<BatchProcessingJob>>;
    active_job_details: Array<BatchProcessingJob>;
  };
  isLoading: boolean;
  onCancelJob: (jobId: string) => void;
  setSnackbar: (snackbar: { open: boolean; message: string; severity: 'success' | 'error' | 'info' }) => void;
}

function BatchJobsTab({ jobQueueStatus, isLoading, onCancelJob, setSnackbar }: BatchJobsTabProps) {
  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}>
        <CircularProgress />
      </Box>
    );
  }

  // Check if there's an error or no data
  if (!jobQueueStatus) {
    return (
      <Alert severity="info">
        <AlertTitle>Batch Job Processing</AlertTitle>
        <Typography variant="body2" sx={{ mb: 2 }}>
          Advanced batch job processing is not yet implemented in the backend.
        </Typography>
        <Typography variant="body2" sx={{ mb: 2 }}>
          This feature will include:
        </Typography>
        <Box component="ul" sx={{ pl: 2, mb: 2 }}>
          <li>Job queue management</li>
          <li>Batch file processing</li>
          <li>Progress tracking and monitoring</li>
          <li>Error handling and retry logic</li>
        </Box>
        <Typography variant="body2" color="text.secondary">
          For now, use the basic file upload and processing features available in other tabs.
        </Typography>
      </Alert>
    );
  }

  return (
    <Box>
      {/* Queue Status Overview */}
      <Grid container spacing={3} sx={{ mb: 4 }}>
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="primary">
                {jobQueueStatus?.queue_length || 0}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Queued Jobs
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="secondary">
                {jobQueueStatus?.active_jobs || 0}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Active Jobs
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="info.main">
                {jobQueueStatus?.available_slots || 0}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Available Slots
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="success.main">
                {jobQueueStatus?.max_concurrent_jobs || 0}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Max Concurrent
              </Typography>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* Active Jobs */}
      {jobQueueStatus?.active_job_details && jobQueueStatus.active_job_details.length > 0 && (
        <Box sx={{ mb: 4 }}>
          <Typography variant="h6" gutterBottom>
            Active Jobs
          </Typography>
          <Grid container spacing={2}>
            {jobQueueStatus.active_job_details.map((job) => (
              <Grid item xs={12} key={job.job_id}>
                <Card elevation={1}>
                  <CardContent>
                    <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
                      <Box>
                        <Typography variant="subtitle1">
                          {job.workflow_name.replace('_', ' ').toUpperCase()}
                        </Typography>
                        <Typography variant="body2" color="text.secondary">
                          Job ID: {job.job_id}
                        </Typography>
                      </Box>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        {getStatusIcon(job.status)}
                        <GameChip 
                          label={job.status}
                          color={getStatusColor(job.status) as any}
                          size="small"
                        />
                      </Box>
                    </Box>
                    
                    <Box sx={{ mb: 2 }}>
                      <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 1 }}>
                        <Typography variant="body2">
                          Progress: {job.overall_progress}%
                        </Typography>
                        <Typography variant="body2">
                          Stage {job.current_stage + 1} of {job.total_stages}
                        </Typography>
                      </Box>
                      <LinearProgress 
                        variant="determinate" 
                        value={job.overall_progress} 
                        sx={{ height: 8, borderRadius: 4 }}
                      />
                    </Box>
                    
                    <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <Typography variant="body2" color="text.secondary">
                        Files: {job.files_count} | Started: {formatDate(job.start_time || '')}
                      </Typography>
                      <Button
                        size="small"
                        color="error"
                        variant="outlined"
                        startIcon={<Stop />}
                        onClick={() => onCancelJob(job.job_id)}
                      >
                        Cancel
                      </Button>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
            ))}
          </Grid>
        </Box>
      )}

      {/* Queued Jobs */}
      {jobQueueStatus?.queued_jobs && jobQueueStatus.queued_jobs.length > 0 && (
        <Box>
          <Typography variant="h6" gutterBottom>
            Queued Jobs
          </Typography>
          <Grid container spacing={2}>
            {jobQueueStatus.queued_jobs.map((job) => (
              <Grid item xs={12} key={job.job_id}>
                <Card elevation={1}>
                  <CardContent>
                    <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <Box>
                        <Typography variant="subtitle1">
                          {job.workflow_name?.replace('_', ' ').toUpperCase()}
                        </Typography>
                        <Typography variant="body2" color="text.secondary">
                          Job ID: {job.job_id} | Files: {job.files_count}
                        </Typography>
                      </Box>
                      <GameChip 
                        label="queued"
                        color="warning"
                        size="small"
                      />
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
            ))}
          </Grid>
        </Box>
      )}

      {jobQueueStatus.active_job_details.length === 0 && jobQueueStatus.queued_jobs.length === 0 && (
        <Alert severity="info">
          No active or queued jobs. All processing is complete.
        </Alert>
      )}
    </Box>
  );
}

// Storage & Cache Tab Component
interface StorageCacheTabProps {
  storageStats?: {
    ecosystem_id: number;
    total_files: number;
    total_size_bytes: number;
    total_size_mb: number;
    total_size_gb: number;
    kind_counts: Record<string, number>;
    content_type_counts: Record<string, number>;
    calculated_at: string;
  };
  isLoading: boolean;
  onClearCache: () => void;
  isClearingCache: boolean;
  setSnackbar: (snackbar: { open: boolean; message: string; severity: 'success' | 'error' | 'info' }) => void;
}

function StorageCacheTab({ storageStats, isLoading, onClearCache, isClearingCache, setSnackbar }: StorageCacheTabProps) {
  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}>
        <CircularProgress />
      </Box>
    );
  }

  // Check if there's an error or no data
  if (!storageStats) {
    return (
      <Alert severity="info">
        <AlertTitle>Storage & Cache Management</AlertTitle>
        <Typography variant="body2" sx={{ mb: 2 }}>
          Advanced storage analytics and cache management is not yet implemented in the backend.
        </Typography>
        <Typography variant="body2" sx={{ mb: 2 }}>
          This feature will include:
        </Typography>
        <Box component="ul" sx={{ pl: 2, mb: 2 }}>
          <li>Storage usage statistics</li>
          <li>File type distribution analysis</li>
          <li>Cache performance metrics</li>
          <li>Storage optimization recommendations</li>
        </Box>
        <Typography variant="body2" color="text.secondary">
          For now, use the basic file management features available in other tabs.
        </Typography>
      </Alert>
    );
  }

  return (
    <Box>
      {/* Storage Overview */}
      <Grid container spacing={3} sx={{ mb: 4 }}>
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="primary">
                {storageStats.total_files.toLocaleString()}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Total Files
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="secondary">
                {storageStats.total_size_gb.toFixed(2)}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Total Size (GB)
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="info.main">
                {Object.keys(storageStats.kind_counts).length}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                File Types
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="success.main">
                {Object.keys(storageStats.content_type_counts).length}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                MIME Types
              </Typography>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* File Type Distribution */}
      <Grid container spacing={3}>
        <Grid item xs={12} md={6}>
          <Card elevation={2}>
            <CardContent>
              <Typography variant="h6" gutterBottom>
                Files by Kind
              </Typography>
              <Box>
                {Object.entries(storageStats.kind_counts).map(([kind, count]) => (
                  <Box key={kind} sx={{ display: 'flex', justifyContent: 'space-between', mb: 1 }}>
                    <Typography variant="body2">
                      {kind.replace('_', ' ').toUpperCase()}
                    </Typography>
                    <Typography variant="body2" color="primary">
                      {count.toLocaleString()}
                    </Typography>
                  </Box>
                ))}
              </Box>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} md={6}>
          <Card elevation={2}>
            <CardContent>
              <Typography variant="h6" gutterBottom>
                Files by Content Type
              </Typography>
              <Box>
                {Object.entries(storageStats.content_type_counts)
                  .sort(([, a], [, b]) => b - a)
                  .slice(0, 10)
                  .map(([contentType, count]) => (
                    <Box key={contentType} sx={{ display: 'flex', justifyContent: 'space-between', mb: 1 }}>
                      <Typography variant="body2" noWrap sx={{ maxWidth: '60%' }}>
                        {contentType}
                      </Typography>
                      <Typography variant="body2" color="primary">
                        {count.toLocaleString()}
                      </Typography>
                    </Box>
                  ))}
              </Box>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* Cache Management */}
      <Box sx={{ mt: 4 }}>
        <Card elevation={2}>
          <CardContent>
            <Typography variant="h6" gutterBottom>
              Cache Management
            </Typography>
            <Typography variant="body2" color="text.secondary" paragraph>
              Clear the ecosystem cache to free up memory and ensure fresh data retrieval.
            </Typography>
            <Button
              variant="outlined"
              color="warning"
              startIcon={<Memory />}
              onClick={onClearCache}
              disabled={isClearingCache}
            >
              {isClearingCache ? 'Clearing...' : 'Clear Ecosystem Cache'}
            </Button>
          </CardContent>
        </Card>
      </Box>

      <Typography variant="caption" color="text.secondary" sx={{ mt: 2, display: 'block' }}>
        Last updated: {formatDate(storageStats.calculated_at)}
      </Typography>
    </Box>
  );
}

// Performance Tab Component
interface PerformanceTabProps {
  performanceSummary?: {
    total_operations: number;
    success_rate: number;
    average_duration_ms: number;
    operations_by_type: Record<string, number>;
    operations_by_provider: Record<string, number>;
  };
  isLoading: boolean;
  setSnackbar: (snackbar: { open: boolean; message: string; severity: 'success' | 'error' | 'info' }) => void;
}

function PerformanceTab({ performanceSummary, isLoading, setSnackbar }: PerformanceTabProps) {
  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}>
        <CircularProgress />
      </Box>
    );
  }

  // Check if there's an error or no data
  if (!performanceSummary) {
    return (
      <Alert severity="info">
        <AlertTitle>Performance Analytics</AlertTitle>
        <Typography variant="body2" sx={{ mb: 2 }}>
          Advanced performance analytics is not yet implemented in the backend.
        </Typography>
        <Typography variant="body2" sx={{ mb: 2 }}>
          This feature will include:
        </Typography>
        <Box component="ul" sx={{ pl: 2, mb: 2 }}>
          <li>Operation success rates</li>
          <li>Performance metrics and timing</li>
          <li>Provider performance analysis</li>
          <li>System optimization insights</li>
        </Box>
        <Typography variant="body2" color="text.secondary">
          For now, use the basic file management features available in other tabs.
        </Typography>
      </Alert>
    );
  }

  return (
    <Box>
      {/* Performance Overview */}
      <Grid container spacing={3} sx={{ mb: 4 }}>
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="primary">
                {performanceSummary.total_operations.toLocaleString()}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Total Operations
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="success.main">
                {(performanceSummary.success_rate * 100).toFixed(1)}%
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Success Rate
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="info.main">
                {performanceSummary.average_duration_ms.toFixed(0)}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Avg Duration (ms)
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} sm={6} md={3}>
          <Card elevation={2}>
            <CardContent sx={{ textAlign: 'center' }}>
              <Typography variant="h4" color="secondary">
                {Object.keys(performanceSummary.operations_by_type).length}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Operation Types
              </Typography>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* Operations by Type */}
      <Grid container spacing={3}>
        <Grid item xs={12} md={6}>
          <Card elevation={2}>
            <CardContent>
              <Typography variant="h6" gutterBottom>
                Operations by Type
              </Typography>
              <Box>
                {Object.entries(performanceSummary.operations_by_type)
                  .sort(([, a], [, b]) => b - a)
                  .map(([operationType, count]) => (
                    <Box key={operationType} sx={{ display: 'flex', justifyContent: 'space-between', mb: 1 }}>
                      <Typography variant="body2">
                        {operationType.replace('_', ' ').toUpperCase()}
                      </Typography>
                      <Typography variant="body2" color="primary">
                        {count.toLocaleString()}
                      </Typography>
                    </Box>
                  ))}
              </Box>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} md={6}>
          <Card elevation={2}>
            <CardContent>
              <Typography variant="h6" gutterBottom>
                Operations by Provider
              </Typography>
              <Box>
                {Object.entries(performanceSummary.operations_by_provider)
                  .sort(([, a], [, b]) => b - a)
                  .map(([provider, count]) => (
                    <Box key={provider} sx={{ display: 'flex', justifyContent: 'space-between', mb: 1 }}>
                      <Typography variant="body2">
                        {provider}
                      </Typography>
                      <Typography variant="body2" color="primary">
                        {count.toLocaleString()}
                      </Typography>
                    </Box>
                  ))}
              </Box>
            </CardContent>
          </Card>
        </Grid>
      </Grid>
    </Box>
  );
} 