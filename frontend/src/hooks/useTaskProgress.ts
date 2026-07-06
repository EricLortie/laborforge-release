import { useQuery } from '@tanstack/react-query'
import { getTaskStatus } from '../api'


export interface TaskProgress {
  status: string;
  progress: number;
  processing_stage?: string;
  stage_details?: string;
  error?: string;
  result_summary?: string;
}

export interface UseTaskProgressOptions {
  taskId?: string;
  enabled?: boolean;
  refetchInterval?: number;
}

export const useTaskProgress = ({ 
  taskId, 
  enabled = true, 
  refetchInterval = 2000 
}: UseTaskProgressOptions) => {
  return useQuery({
    queryKey: ['task-progress', taskId],
    queryFn: () => getTaskStatus(taskId!),
    enabled: enabled && !!taskId,
    refetchInterval: enabled ? refetchInterval : false,
    refetchIntervalInBackground: false,
    staleTime: 1000, // Consider data stale after 1 second
    gcTime: 5 * 60 * 1000, // Keep in cache for 5 minutes
    retry: false, // Don't retry on 404s
    retryOnMount: false,
  });
};

// Helper hook for content vector processing specifically
export const useContentVectorProgress = (contentId?: number, taskId?: string) => {
  return useQuery({
    queryKey: ['content-vector-progress', contentId, taskId],
    queryFn: async () => {
      try {
        // If we have a specific task ID, use it for precise polling
        if (taskId) {
          return await getTaskStatus(taskId);
        }

        // Otherwise, try to find the most recent RAG task for this content
        // This is a fallback for when we don't have the exact task ID
        const partialTaskId = `rag_doc_${contentId}_`;
        return await getTaskStatus(partialTaskId);
      } catch (error: any) {
        // If we get a 404, the task likely completed and was removed
        if (error.response?.status === 404) {
          return { status: 'completed', progress: 100 };
        }
        throw error;
      }
    },
    enabled: !!contentId,
    refetchInterval: (data) => {
      // Stop polling if task is completed, failed, or not found
      if (!data || data.status === 'completed' || data.status === 'failed') {
        return false;
      }
      return 2000;
    },
    refetchIntervalInBackground: false,
    staleTime: 1000,
    gcTime: 5 * 60 * 1000,
    retry: false, // Don't retry on 404s
    retryOnMount: false,
  });
}; 