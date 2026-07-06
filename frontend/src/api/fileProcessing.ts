import { api } from './index'


// File Processing Types
export interface FileProcessingJob {
  id: number;
  file_id: number;
  pipeline_name: string;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'retrying' | 'timeout' | 'cancelled';
  progress: number;
  error_message?: string;
  metadata?: Record<string, any>;
  retry_count: number;
  last_retry_at?: string;
  retry_after?: string;
  started_at?: string;
  completed_at?: string;
  created_at: string;
  updated_at: string;
  idempotency_key: string;
}

export interface FileRecord {
  id: number;
  ecosystem_id: number;
  storage_provider_id: number;
  agent_id?: number;
  user_id?: number;  // Nullable for agent-generated files
  canonical_key: string;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  sha256_hash: string;
  lf_ecosystem_id: number;
  lf_agent_id?: number;
  lf_user_id?: number;  // Nullable for agent-generated files
  lf_kind: string;
  lf_content_type_normalized: string;
  provider_object_key: string;
  provider_version_id?: string;
  provider_etag?: string;
  processing_status: string;
  processing_error?: string;
  processing_metadata?: Record<string, any>;
  created_at: string;
  updated_at: string;
}

export interface ContentExtractionResult {
  success: boolean;
  extractor: string;
  mime_type: string;
  file_path: string;
  extraction_methods: string[];
  text_content: string;
  metadata: Record<string, any>;
  structure?: Record<string, any>;
  extraction_time: number;
  error?: string;
}

export interface VectorEmbeddingResult {
  success: boolean;
  file_path: string;
  mime_type: string;
  chunking_strategy: string;
  total_chunks: number;
  chunks: Array<{
    text: string;
    start: number;
    end: number;
    length: number;
    chunk_id: number;
    chunk_type?: string;
  }>;
  embeddings: Array<{
    chunk_id: number;
    chunk_text: string;
    chunk_metadata: Record<string, any>;
    embedding_vector: number[];
    embedding_dimensions: number;
    file_path: string;
    mime_type: string;
    metadata: Record<string, any>;
    generated_at: string;
  }>;
  processing_time: number;
  extraction_result: ContentExtractionResult;
  metadata: Record<string, any>;
}

export interface FileTransformationResult {
  success: boolean;
  transformer: string;
  input_path: string;
  output_path: string;
  input_mime_type: string;
  output_mime_type: string;
  options: Record<string, any>;
  transformation_time: number;
  error?: string;
  input_stats: Record<string, any>;
  output_stats: Record<string, any>;
  transformations_applied: string[];
}

export interface ProcessingWorkflow {
  name: string;
  display_name: string;
  description: string;
  total_stages: number;
  stages: Array<{
    name: string;
    service: string;
    description: string;
    timeout: number;
    retry_on_failure: boolean;
  }>;
}

export interface BatchProcessingJob {
  job_id: string;
  workflow_name: string;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  current_stage: number;
  total_stages: number;
  overall_progress: number;
  files_count: number;
  error_message?: string;
  start_time?: string;
  end_time?: string;
  created_at: string;
  updated_at: string;
  ecosystem_id: number;
  user_id: number;
}

export interface FileProcessingStats {
  ecosystem_id: number;
  total_files: number;
  total_size_bytes: number;
  total_size_mb: number;
  total_size_gb: number;
  kind_counts: Record<string, number>;
  content_type_counts: Record<string, number>;
  calculated_at: string;
}

export interface StorageProviderInfo {
  provider_name: string;
  is_default: boolean;
  is_public: boolean;
  is_active: boolean;
  capabilities: {
    supports_multipart: boolean;
    supports_versioning: boolean;
    max_file_size: number;
    name: string;
  };
  ecosystem_id: number;
}

// File Processing API Client
export const fileProcessingApi = {
  // Content Extraction
  async extractContent(filePath: string, mimeType: string, metadata?: Record<string, any>): Promise<ContentExtractionResult> {
    const response = await api.post('/file-processing/extract-content', {
      file_path: filePath,
      mime_type: mimeType,
      metadata
    });
    return response.data;
  },

  async batchExtractContent(files: Array<{ file_path: string; mime_type: string; metadata?: Record<string, any> }>): Promise<ContentExtractionResult[]> {
    const response = await api.post('/file-processing/batch-extract-content', { files });
    return response.data;
  },

  // Vector Embedding
  async generateEmbeddings(filePath: string, mimeType: string, chunkingStrategy: string = 'semantic', metadata?: Record<string, any>): Promise<VectorEmbeddingResult> {
    const response = await api.post('/file-processing/generate-embeddings', {
      file_path: filePath,
      mime_type: mimeType,
      chunking_strategy: chunkingStrategy,
      metadata
    });
    return response.data;
  },

  async batchGenerateEmbeddings(files: Array<{ file_path: string; mime_type: string; chunking_strategy: string; metadata?: Record<string, any> }>): Promise<VectorEmbeddingResult[]> {
    const response = await api.post('/file-processing/batch-generate-embeddings', { files });
    return response.data;
  },

  async searchSimilarChunks(queryText: string, topK: number = 10, filters?: Record<string, any>): Promise<Array<{
    chunk_id: string;
    chunk_text: string;
    similarity_score: number;
    file_path: string;
    mime_type: string;
    metadata: Record<string, any>;
  }>> {
    const response = await api.post('/file-processing/search-similar', {
      query_text: queryText,
      top_k: topK,
      filters
    });
    return response.data;
  },

  async storeEmbeddingsInVectorDb(embeddingsResult: VectorEmbeddingResult, vectorDbName: string = 'chroma'): Promise<boolean> {
    const response = await api.post('/file-processing/store-embeddings', {
      embeddings_result: embeddingsResult,
      vector_db_name: vectorDbName
    });
    return response.data.success;
  },

  // File Transformation
  async transformFile(inputPath: string, outputPath: string, inputMimeType: string, outputMimeType: string, options?: Record<string, any>): Promise<FileTransformationResult> {
    const response = await api.post('/file-processing/transform-file', {
      input_path: inputPath,
      output_path: outputPath,
      input_mime_type: inputMimeType,
      output_mime_type: outputMimeType,
      options
    });
    return response.data;
  },

  async batchTransformFiles(transformations: Array<{
    input_path: string;
    output_path: string;
    input_mime_type: string;
    output_mime_type: string;
    options?: Record<string, any>;
  }>): Promise<FileTransformationResult[]> {
    const response = await api.post('/file-processing/batch-transform-files', { transformations });
    return response.data;
  },

  // Batch Processing
  async createBatchJob(workflowName: string, files: Array<{
    file_path: string;
    mime_type: string;
    metadata?: Record<string, any>;
    output_mime_type?: string;
    transformation_options?: Record<string, any>;
  }>, options?: Record<string, any>): Promise<{ job_id: string }> {
    const response = await api.post('/file-processing/create-batch-job', {
      workflow_name: workflowName,
      files,
      options
    });
    return response.data;
  },

  async getBatchJobStatus(jobId: string): Promise<BatchProcessingJob> {
    const response = await api.get(`/file-processing/batch-job/${jobId}`);
    return response.data;
  },

  async cancelBatchJob(jobId: string): Promise<boolean> {
    const response = await api.post(`/file-processing/batch-job/${jobId}/cancel`);
    return response.data.success;
  },

  async getAvailableWorkflows(): Promise<ProcessingWorkflow[]> {
    const response = await api.get('/file-processing/workflows');
    return response.data;
  },

  async getJobQueueStatus(): Promise<{
    queue_length: number;
    active_jobs: number;
    max_concurrent_jobs: number;
    available_slots: number;
    queued_jobs: Array<Partial<BatchProcessingJob>>;
    active_job_details: Array<BatchProcessingJob>;
  }> {
    const response = await api.get('/file-processing/job-queue-status');
    return response.data;
  },

  // File Management
  async getFileRecord(fileId: number): Promise<FileRecord> {
    const response = await api.get(`/file-processing/files/${fileId}`);
    return response.data;
  },

  async listFiles(agentId?: number, kind?: string, limit: number = 100, offset: number = 0): Promise<FileRecord[]> {
    const params = new URLSearchParams();
    if (agentId) params.append('agent_id', agentId.toString());
    if (kind) params.append('kind', kind);
    params.append('limit', limit.toString());
    params.append('offset', offset.toString());

    const response = await api.get(`/file-processing/files?${params.toString()}`);
    return response.data;
  },

  async deleteFile(fileId: number): Promise<boolean> {
    const response = await api.delete(`/file-processing/files/${fileId}`);
    return response.data.success;
  },

  async getFileUrl(fileId: number, expiresIn: number = 3600, operation: string = 'GET'): Promise<string> {
    const response = await api.post(`/file-processing/files/${fileId}/url`, {
      expires_in: expiresIn,
      operation
    });
    return response.data.url;
  },

  async copyFile(srcFileId: number, destFilename: string, destAgentId?: number, destKind: string = 'vector_source'): Promise<FileRecord> {
    const response = await api.post(`/file-processing/files/${srcFileId}/copy`, {
      dest_filename: destFilename,
      dest_agent_id: destAgentId,
      dest_kind: destKind
    });
    return response.data;
  },

  async getFileProcessingStatus(fileId: number): Promise<{
    file_id: number;
    processing_status: string;
    processing_error?: string;
    processing_metadata?: Record<string, any>;
    created_at: string;
    updated_at: string;
  }> {
    const response = await api.get(`/file-processing/files/${fileId}/processing-status`);
    return response.data;
  },

  async updateFileProcessingStatus(fileId: number, status: string, errorMessage?: string, metadata?: Record<string, any>): Promise<boolean> {
    const response = await api.post(`/file-processing/files/${fileId}/processing-status`, {
      status,
      error_message: errorMessage,
      metadata
    });
    return response.data.success;
  },

  // Storage Provider Management
  async getStorageProviderInfo(): Promise<StorageProviderInfo> {
    const response = await api.get('/file-processing/storage-provider-info');
    return response.data;
  },

  async getStorageUsageStats(): Promise<FileProcessingStats> {
    const response = await api.get('/file-processing/storage-usage-stats');
    return response.data;
  },

  // Cache Management
  async getCacheStats(): Promise<{
    ecosystem_id: number;
    cache_prefixes: Record<string, string>;
    key_counts: Record<string, number>;
    memory_usage: Record<string, number>;
    ttl_settings: Record<string, number>;
  }> {
    const response = await api.get('/file-processing/cache-stats');
    return response.data;
  },

  async clearEcosystemCache(): Promise<boolean> {
    const response = await api.post('/file-processing/clear-cache');
    return response.data.success;
  },

  // Performance Monitoring
  async getPerformanceSummary(): Promise<{
    total_operations: number;
    success_rate: number;
    average_duration_ms: number;
    operations_by_type: Record<string, number>;
    operations_by_provider: Record<string, number>;
  }> {
    const response = await api.get('/file-processing/performance-summary');
    return response.data;
  },

  // Service Capabilities
  async getSupportedMimeTypes(): Promise<string[]> {
    const response = await api.get('/file-processing/supported-mime-types');
    return response.data;
  },

  async getSupportedTransformations(): Promise<Record<string, string[]>> {
    const response = await api.get('/file-processing/supported-transformations');
    return response.data;
  },

  async getContentExtractionStats(): Promise<{
    ecosystem_id: number;
    total_extractors: number;
    supported_mime_types: string[];
    extractor_details: Array<{
      extractor_name: string;
      supported_mime_types: string[];
      ecosystem_id: number;
    }>;
  }> {
    const response = await api.get('/file-processing/extraction-stats');
    return response.data;
  },

  async getVectorEmbeddingStats(): Promise<{
    ecosystem_id: number;
    embedding_model: Record<string, any>;
    vector_db_config: Record<string, any>;
    text_chunker_config: {
      chunk_size: number;
      chunk_overlap: number;
    };
    supported_chunking_strategies: string[];
  }> {
    const response = await api.get('/file-processing/embedding-stats');
    return response.data;
  },

  async getTransformationStats(): Promise<{
    ecosystem_id: number;
    total_transformers: number;
    supported_transformations: Record<string, string[]>;
    transformer_details: Array<{
      transformer_name: string;
      supported_input_types: string[];
      supported_output_types: string[];
      ecosystem_id: number;
    }>;
  }> {
    const response = await api.get('/file-processing/transformation-stats');
    return response.data;
  }
}; 