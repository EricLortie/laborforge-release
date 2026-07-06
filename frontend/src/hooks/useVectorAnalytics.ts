import { useQuery } from '@tanstack/react-query'
import AnalyticsService from '../services/analyticsService'


/**
 * Custom hook for accessing vector database analytics data
 * Can be used by any component that needs analytics information
 */
export const useVectorAnalytics = () => {
  const {
    data: analytics,
    isLoading,
    error,
    refetch
  } = useQuery({
    queryKey: ['vector-analytics'],
    queryFn: AnalyticsService.getVectorDBAnalytics,
    staleTime: 5 * 60 * 1000, // 5 minutes
    refetchOnWindowFocus: false
  });

  return {
    analytics,
    isLoading,
    error,
    refetch,
    
    // Convenience getters for common metrics
    totalDocuments: analytics?.totalDocuments || 0,
    completedDocuments: analytics?.completedDocuments || 0,
    processingDocuments: analytics?.processingDocuments || 0,
    failedDocuments: analytics?.failedDocuments || 0,
    totalCollections: analytics?.totalCollections || 0,
    totalChunks: analytics?.totalChunks || 0,
    totalTokens: analytics?.totalTokens || 0,
    
    // Processing status
    processingStatus: analytics?.processingStatus || {
      completed: 0,
      processing: 0,
      failed: 0,
      pending: 0
    },
    
    // Collection stats
    collectionStats: analytics?.collectionStats || [],
    
    // Recent activity
    recentActivity: analytics?.recentActivity || []
  };
};

/**
 * Hook for getting system health and performance analytics
 */
export const useSystemAnalytics = () => {
  const {
    data: systemAnalytics,
    isLoading,
    error,
    refetch
  } = useQuery({
    queryKey: ['system-analytics'],
    queryFn: AnalyticsService.getSystemAnalytics,
    staleTime: 2 * 60 * 1000, // 2 minutes
    refetchOnWindowFocus: false
  });

  return {
    systemAnalytics,
    isLoading,
    error,
    refetch,
    
    // Convenience getters
    vectorDBHealth: systemAnalytics?.vectorDBHealth || 'unknown',
    providerHealth: systemAnalytics?.providerHealth || {},
    processingQueue: systemAnalytics?.processingQueue || {
      pending: 0,
      processing: 0,
      completed: 0,
      failed: 0
    }
  };
};

/**
 * Hook for getting dashboard summary (combines key metrics)
 */
export const useDashboardSummary = () => {
  const {
    data: summary,
    isLoading,
    error,
    refetch
  } = useQuery({
    queryKey: ['dashboard-summary'],
    queryFn: AnalyticsService.getDashboardSummary,
    staleTime: 5 * 60 * 1000, // 5 minutes
    refetchOnWindowFocus: false
  });

  return {
    summary,
    isLoading,
    error,
    refetch
  };
};

export default useVectorAnalytics; 