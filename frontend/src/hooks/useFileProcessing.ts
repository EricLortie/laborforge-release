import { useCallback, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BatchProcessingJob, ProcessingWorkflow, fileProcessingApi } from '../api/fileProcessing'
import { useEcosystem } from '../components/EcosystemProvider'


export function useFileProcessing() {
  const { id: ecosystemId } = useEcosystem();
  const queryClient = useQueryClient();
  
  // State for file processing operations
  const [selectedWorkflow, setSelectedWorkflow] = useState<string>('content_extraction');
  const [processingOptions, setProcessingOptions] = useState({
    chunkingStrategy: 'smart',
    transformationOptions: {},
    metadata: {}
  });

  // Queries
  const { data: workflows, isLoading: workflowsLoading } = useQuery({
    queryKey: ['file-processing-workflows', ecosystemId],
    queryFn: () => fileProcessingApi.getAvailableWorkflows(),
    enabled: !!ecosystemId
  });

  const { data: jobQueueStatus, isLoading: queueLoading } = useQuery({
    queryKey: ['file-processing-job-queue', ecosystemId],
    queryFn: () => fileProcessingApi.getJobQueueStatus(),
    enabled: !!ecosystemId,
    refetchInterval: 5000 // Refresh every 5 seconds
  });

  const { data: storageStats, isLoading: storageLoading } = useQuery({
    queryKey: ['file-processing-storage-stats', ecosystemId],
    queryFn: () => fileProcessingApi.getStorageUsageStats(),
    enabled: !!ecosystemId
  });

  const { data: performanceSummary, isLoading: performanceLoading } = useQuery({
    queryKey: ['file-processing-performance', ecosystemId],
    queryFn: () => fileProcessingApi.getPerformanceSummary(),
    enabled: !!ecosystemId
  });

  // Mutations
  const createBatchJobMutation = useMutation({
    mutationFn: (files: Array<{
      file_path: string;
      mime_type: string;
      metadata?: Record<string, any>;
      output_mime_type?: string;
      transformation_options?: Record<string, any>;
    }>) => fileProcessingApi.createBatchJob(selectedWorkflow, files, {
      chunking_strategy: processingOptions.chunkingStrategy,
      transformation_options: processingOptions.transformationOptions
    }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['file-processing-job-queue'] });
      queryClient.invalidateQueries({ queryKey: ['file-processing-storage-stats'] });
    }
  });

  const cancelJobMutation = useMutation({
    mutationFn: (jobId: string) => fileProcessingApi.cancelBatchJob(jobId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['file-processing-job-queue'] });
    }
  });

  const clearCacheMutation = useMutation({
    mutationFn: () => fileProcessingApi.clearEcosystemCache(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['file-processing-cache-stats'] });
    }
  });

  // Handlers
  const handleCreateBatchJob = useCallback((files: Array<{
    file_path: string;
    mime_type: string;
    metadata?: Record<string, any>;
    output_mime_type?: string;
    transformation_options?: Record<string, any>;
  }>) => {
    return createBatchJobMutation.mutateAsync(files);
  }, [createBatchJobMutation]);

  const handleCancelJob = useCallback((jobId: string) => {
    return cancelJobMutation.mutateAsync(jobId);
  }, [cancelJobMutation]);

  const handleClearCache = useCallback(() => {
    return clearCacheMutation.mutateAsync();
  }, [clearCacheMutation]);

  const handleUpdateProcessingOptions = useCallback((options: Partial<typeof processingOptions>) => {
    setProcessingOptions(prev => ({ ...prev, ...options }));
  }, []);

  const handleSelectWorkflow = useCallback((workflowName: string) => {
    setSelectedWorkflow(workflowName);
  }, []);

  // Utility functions
  const getWorkflowByName = useCallback((name: string) => {
    return workflows?.find(w => w.name === name);
  }, [workflows]);

  const getActiveJobs = useCallback(() => {
    return jobQueueStatus?.active_job_details || [];
  }, [jobQueueStatus]);

  const getQueuedJobs = useCallback(() => {
    return jobQueueStatus?.queued_jobs || [];
  }, [jobQueueStatus]);

  const getJobById = useCallback((jobId: string) => {
    const allJobs = [...(jobQueueStatus?.active_job_details || []), ...(jobQueueStatus?.queued_jobs || [])];
    return allJobs.find(job => job.job_id === jobId);
  }, [jobQueueStatus]);

  return {
    // State
    selectedWorkflow,
    processingOptions,
    
    // Data
    workflows,
    jobQueueStatus,
    storageStats,
    performanceSummary,
    
    // Loading states
    workflowsLoading,
    queueLoading,
    storageLoading,
    performanceLoading,
    
    // Mutations
    createBatchJob: handleCreateBatchJob,
    cancelJob: handleCancelJob,
    clearCache: handleClearCache,
    
    // Handlers
    updateProcessingOptions: handleUpdateProcessingOptions,
    selectWorkflow: handleSelectWorkflow,
    
    // Utility functions
    getWorkflowByName,
    getActiveJobs,
    getQueuedJobs,
    getJobById,
    
    // Mutation states
    isCreatingJob: createBatchJobMutation.isPending,
    isCancellingJob: cancelJobMutation.isPending,
    isClearingCache: clearCacheMutation.isPending,
    
    // Errors
    createJobError: createBatchJobMutation.error,
    cancelJobError: cancelJobMutation.error,
    clearCacheError: clearCacheMutation.error
  };
} 