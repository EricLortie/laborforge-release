import { vectorDbApi } from '../api/vectorDb'


export interface VectorDBAnalytics {
  totalDocuments: number;
  completedDocuments: number;
  processingDocuments: number;
  failedDocuments: number;
  totalCollections: number;
  totalChunks: number;
  totalTokens: number;
  averageChunkSize: number;
  processingStatus: {
    completed: number;
    processing: number;
    failed: number;
    pending: number;
  };
  collectionStats: Array<{
    name: string;
    documentCount: number;
    chunkCount: number;
    totalTokens: number;
    isActive: boolean;
  }>;
  recentActivity: Array<{
    documentId: number;
    filename: string;
    action: string;
    timestamp: string;
    status: string;
  }>;
}

export interface ContentAnalytics {
  totalContent: number;
  processedContent: number;
  processingContent: number;
  failedContent: number;
  totalFileSize: number;
  averageFileSize: number;
  contentTypeBreakdown: Record<string, number>;
  uploadTrends: Array<{
    date: string;
    count: number;
    totalSize: number;
  }>;
}

export interface SystemAnalytics {
  vectorDBHealth: 'healthy' | 'warning' | 'error';
  providerHealth: Record<string, {
    status: 'healthy' | 'warning' | 'error';
    collectionsCount: number;
    error?: string;
  }>;
  processingQueue: {
    pending: number;
    processing: number;
    completed: number;
    failed: number;
  };
  storageUsage: {
    totalSize: number;
    usedSize: number;
    availableSize: number;
    usagePercentage: number;
  };
}

export class AnalyticsService {
  /**
   * Get comprehensive vector database analytics
   */
  static async getVectorDBAnalytics(): Promise<VectorDBAnalytics> {
    try {
      // Fetch all required data in parallel
      const [documents, collections, processingStatus] = await Promise.all([
        vectorDbApi.getDocuments(),
        vectorDbApi.getCollections(),
        vectorDbApi.getProcessingStatus()
      ]);

      const docs = documents?.documents || [];
      const cols = collections?.collections || [];
      const status = processingStatus || {};

      // Debug logging to understand the data structure
      console.log('Analytics Debug - Documents:', docs.slice(0, 3)); // Log first 3 docs
      console.log('Analytics Debug - Processing Status:', status);

      // Calculate document statistics with better status detection
      const totalDocuments = docs.length;
      
      // Look for various possible status field names and values
      const completedDocuments = docs.filter((d: any) => {
        const status = d.processing_status || d.vector_processing_status || d.status;
        return status === 'completed' || status === 'stored' || status === 'success';
      }).length;
      
      const processingDocuments = docs.filter((d: any) => {
        const status = d.processing_status || d.vector_processing_status || d.status;
        return status === 'processing' || status === 'queued' || status === 'pending';
      }).length;
      
      const failedDocuments = docs.filter((d: any) => {
        const status = d.processing_status || d.vector_processing_status || d.status;
        return status === 'failed' || status === 'error';
      }).length;

      console.log('Analytics Debug - Counts:', {
        total: totalDocuments,
        completed: completedDocuments,
        processing: processingDocuments,
        failed: failedDocuments
      });

      // Calculate collection statistics
      const totalCollections = cols.length;
      const totalChunks = docs.reduce((sum: number, doc: any) => sum + (doc.chunk_count || 0), 0);
      const totalTokens = docs.reduce((sum: number, doc: any) => sum + (doc.total_tokens || 0), 0);
      const averageChunkSize = totalChunks > 0 ? totalTokens / totalChunks : 0;

      // Process collection stats
      const collectionStats = cols.map((col: any) => ({
        name: col.collection_name,
        documentCount: col.documents_count || 0,
        chunkCount: col.chunks_count || 0,
        totalTokens: col.total_tokens || 0,
        isActive: col.is_active || false
      }));

      // Process recent activity (last 10 documents)
      const recentActivity = docs
        .sort((a: any, b: any) => new Date(b.uploaded_at).getTime() - new Date(a.uploaded_at).getTime())
        .slice(0, 10)
        .map((doc: any) => ({
          documentId: doc.id,
          filename: doc.filename,
          action: 'uploaded',
          timestamp: doc.uploaded_at,
          status: doc.processing_status || doc.vector_processing_status || doc.status || 'unknown'
        }));

      return {
        totalDocuments,
        completedDocuments,
        processingDocuments,
        failedDocuments,
        totalCollections,
        totalChunks,
        totalTokens,
        averageChunkSize,
        processingStatus: {
          completed: status.completed || 0,
          processing: status.processing || 0,
          failed: status.failed || 0,
          pending: status.pending || 0
        },
        collectionStats,
        recentActivity
      };
    } catch (error) {
      console.error('Failed to fetch vector DB analytics:', error);
      throw error;
    }
  }

  /**
   * Get content management analytics
   */
  static async getContentAnalytics(): Promise<ContentAnalytics> {
    try {
      // This would integrate with the content API when available
      // For now, return mock data structure
      return {
        totalContent: 0,
        processedContent: 0,
        processingContent: 0,
        failedContent: 0,
        totalFileSize: 0,
        averageFileSize: 0,
        contentTypeBreakdown: {},
        uploadTrends: []
      };
    } catch (error) {
      console.error('Failed to fetch content analytics:', error);
      throw error;
    }
  }

  /**
   * Get system health and performance analytics
   */
  static async getSystemAnalytics(): Promise<SystemAnalytics> {
    try {
      const [healthData, processingStatus] = await Promise.all([
        vectorDbApi.getHealth(),
        vectorDbApi.getProcessingStatus()
      ]);

      const providers = healthData?.providers || {};
      const status = processingStatus || {};

      // Determine overall vector DB health
      let vectorDBHealth: 'healthy' | 'warning' | 'error' = 'healthy';
      const providerStatuses = Object.values(providers);
      
      if (providerStatuses.some((p: any) => p.status === 'error')) {
        vectorDBHealth = 'error';
      } else if (providerStatuses.some((p: any) => p.status === 'warning')) {
        vectorDBHealth = 'warning';
      }

      // Process provider health
      const providerHealth: Record<string, any> = {};
      Object.entries(providers).forEach(([name, provider]: [string, any]) => {
        providerHealth[name] = {
          status: provider.status || 'unknown',
          collectionsCount: provider.collections_count || 0,
          error: provider.error
        };
      });

      // Calculate processing queue stats
      const processingQueue = {
        pending: status.pending || 0,
        processing: status.processing || 0,
        completed: status.completed || 0,
        failed: status.failed || 0
      };

      // Mock storage usage (would integrate with actual storage API)
      const storageUsage = {
        totalSize: 0,
        usedSize: 0,
        availableSize: 0,
        usagePercentage: 0
      };

      return {
        vectorDBHealth,
        providerHealth,
        processingQueue,
        storageUsage
      };
    } catch (error) {
      console.error('Failed to fetch system analytics:', error);
      throw error;
    }
  }

  /**
   * Get dashboard summary analytics (combines key metrics)
   */
  static async getDashboardSummary() {
    try {
      const [vectorDB, system] = await Promise.all([
        this.getVectorDBAnalytics(),
        this.getSystemAnalytics()
      ]);

      return {
        vectorDB: {
          totalDocuments: vectorDB.totalDocuments,
          completedDocuments: vectorDB.completedDocuments,
          processingDocuments: vectorDB.processingDocuments,
          failedDocuments: vectorDB.failedDocuments,
          totalCollections: vectorDB.totalCollections,
          health: system.vectorDBHealth
        },
        system: {
          health: system.vectorDBHealth,
          activeProviders: Object.keys(system.providerHealth).filter(
            name => system.providerHealth[name].status === 'healthy'
          ).length,
          totalProviders: Object.keys(system.providerHealth).length,
          processingQueue: system.processingQueue
        }
      };
    } catch (error) {
      console.error('Failed to fetch dashboard summary:', error);
      throw error;
    }
  }
}

export default AnalyticsService; 