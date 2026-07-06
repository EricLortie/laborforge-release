import { api } from './index'


export interface VectorProvider {
  name: string;
  display_name: string;
  description: string;
  type: 'local' | 'cloud' | 'both';
  features: string[];
  complexity: string;
  performance: string;
  cost: string;
}

export interface ConfiguredProvider {
  id: number;
  provider_name: string;
  is_active: boolean;
  is_default: boolean;
  is_public: boolean;  // NEW: Public provider flag
  embedding_model: string;
  chunk_size: number;
  chunk_overlap: number;
}

export interface VectorCollection {
  id: number;
  name: string;
  description?: string;
  document_count: number;
  total_tokens: number;
  storage_size_bytes: number;
  
  // NEW FIELDS for dynamic collection management
  embedding_dimension: number;
  auto_created: boolean;
  created_for_model?: string;
  created_for_provider?: string;
  collection_metadata?: Record<string, any>;
}

export interface VectorDocument {
  id: number;
  filename: string;
  title?: string;
  author?: string;
  file_size_bytes: number;
  processing_status: string;
  chunk_count: number;
  total_tokens: number;
  uploaded_at?: string;
  processed_at?: string;
  // Collection information
  collection_name?: string;
  collection_id?: number;
  embedding_model_used?: string;
  embedding_dimension?: number;
  // Agent information
  agent_id?: number;
  is_agent_specific?: boolean;
}

export interface VectorAnalytics {
  total_queries: number;
  total_documents: number;
  total_tokens: number;
  total_cost: number;
  avg_response_time_ms: number;
  daily_stats: Array<{
    date: string;
    queries: number;
    tokens: number;
    cost: number;
  }>;
}

export interface VectorHealthStatus {
  providers: Record<string, {
    status: string;
    provider: string;
    ecosystem_id: number;
    collections_count?: number;
    collections?: string[];
    error?: string;
  }>;
}

// Phase 3: New interfaces for document management and search
export interface SearchResult {
  document_id: number;
  chunk_id: number;
  content: string;
  similarity_score: number;
  metadata: Record<string, any>;
  source_document?: {
    id: number;
    filename: string;
    title?: string;
    author?: string;
    uploaded_at?: string;
  };
}

export interface SearchResponse {
  query: string;
  results: SearchResult[];
  total_results: number;
  search_time_ms: number;
  collection_name: string;
  filters_applied: Record<string, any>;
}

export interface DocumentChunk {
  id: number;
  chunk_index: number;
  content: string;
  content_hash: string;
  vector_id?: string;
  embedding_dimension: number;
  start_token?: number;
  end_token?: number;
  chunk_type: string;
  tokens_used: number;
  embedding_cost: number;
  created_at?: string;
}

export interface CollectionStats {
  collection_name: string;
  document_count: number;
  chunk_count: number;
  total_tokens: number;
  storage_size_bytes: number;
  embedding_dimension: number;
  distance_metric: string;
  index_type: string;
}

export interface ProcessingStatus {
  pending: number;
  processing: number;
  completed: number;
  failed: number;
  total: number;
}

// Vector DB API functions
export const vectorDbApi = {
  // Get available providers
  getAvailableProviders: async (): Promise<{ providers: Record<string, VectorProvider> }> => {
    const response = await api.get('/api/vector-db/providers');
    return response.data;
  },

  // Get configured providers for ecosystem
  getConfiguredProviders: async (): Promise<{ providers: ConfiguredProvider[] }> => {
    const response = await api.get('/api/vector-db/providers/configured');
    return response.data;
  },

  // Configure a provider
  configureProvider: async (config: {
    provider_name: string;
    connection_config: Record<string, any>;
    embedding_model?: string;
    chunk_size?: number;
    chunk_overlap?: number;
    is_default?: boolean;
    is_public?: boolean;  // NEW: Public provider flag
  }): Promise<{ success: boolean; message: string }> => {
    const response = await api.post('/api/vector-db/providers', config);
    return response.data;
  },

  // Set provider as default
  setProviderAsDefault: async (providerId: number): Promise<{ success: boolean; message: string }> => {
    const response = await api.put(`/api/vector-db/providers/${providerId}/set-default`);
    return response.data;
  },

  // Toggle provider active status
  toggleProviderActive: async (providerId: number): Promise<{ success: boolean; message: string }> => {
    const response = await api.put(`/api/vector-db/providers/${providerId}/toggle-active`);
    return response.data;
  },

  // Toggle provider public status (only for Ecosystem 1)
  toggleProviderPublic: async (providerId: number): Promise<{ success: boolean; message: string }> => {
    const response = await api.put(`/api/vector-db/providers/${providerId}/toggle-public`);
    return response.data;
  },

  // Update provider configuration
  updateProviderConfig: async (providerId: number, config: {
    provider_name: string;
    connection_config: Record<string, any>;
    embedding_model?: string;
    chunk_size?: number;
    chunk_overlap?: number;
    is_default?: boolean;
  }): Promise<{ success: boolean; message: string }> => {
    const response = await api.put(`/api/vector-db/providers/${providerId}`, config);
    return response.data;
  },

  // Delete provider
  deleteProvider: async (providerId: number): Promise<{ success: boolean; message: string }> => {
    const response = await api.delete(`/api/vector-db/providers/${providerId}`);
    return response.data;
  },

  // Get collections
  getCollections: async (): Promise<{ collections: VectorCollection[] }> => {
    const response = await api.get('/api/vector-db/collections');
    return response.data;
  },

  // Refresh collection statistics
  refreshCollectionStatistics: async (collectionId: number): Promise<{ success: boolean; message: string }> => {
    const response = await api.post(`/api/vector-db/collections/${collectionId}/refresh-statistics`);
    return response.data;
  },

  // Create collection
  createCollection: async (data: {
    name: string;
    description?: string;
    embedding_dimension?: number;
    distance_metric?: string;
  }): Promise<{ success: boolean; message: string }> => {
    const response = await api.post('/api/vector-db/collections', data);
    return response.data;
  },

  // Get documents
  getDocuments: async (params?: {
    collection_name?: string;
    limit?: number;
    offset?: number;
    status?: string;
  }): Promise<{ documents: VectorDocument[]; total_count: number }> => {
    const response = await api.get('/api/vector-db/documents', { params });
    return response.data;
  },

  // Delete document
  deleteDocument: async (documentId: number): Promise<{ success: boolean; message: string }> => {
    const response = await api.delete(`/api/vector-db/documents/${documentId}`);
    return response.data;
  },

  // Delete document and original content completely
  deleteDocumentComplete: async (documentId: number): Promise<{ success: boolean; message: string }> => {
    const response = await api.delete(`/api/vector-db/documents/${documentId}/complete`);
    return response.data;
  },

  // Re-process document
  reprocessDocument: async (documentId: number, options?: {
    collection_name?: string;
    chunk_size?: number;
    chunk_overlap?: number;
  }): Promise<{
    success: boolean;
    message: string;
    rag_task_id?: string;
    vector_processing_status?: string;
    collection_name?: string;
    chunk_size?: number;
    chunk_overlap?: number;
  }> => {
    const formData = new FormData();
    formData.append('collection_name', options?.collection_name || 'default');
    formData.append('chunk_size', (options?.chunk_size || 1000).toString());
    formData.append('chunk_overlap', (options?.chunk_overlap || 200).toString());
    
    const response = await api.post(`/api/vector-db/documents/${documentId}/reprocess`, formData);
    return response.data;
  },

  // Get health status
  getHealth: async (): Promise<VectorHealthStatus> => {
    const response = await api.get('/api/vector-db/health');
    return response.data;
  },

  // Get analytics
  getAnalytics: async (): Promise<VectorAnalytics> => {
    const response = await api.get('/api/vector-db/analytics');
    return response.data;
  },

  // Phase 3: New endpoints for document management and search
  // Upload document
  uploadDocument: async (file: File, collectionName: string = 'default'): Promise<{
    success: boolean;
    message: string;
    document_id?: number;
    chunk_count?: number;
  }> => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('collection_name', collectionName);
    
    const response = await api.post('/api/vector-db/documents/upload', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    });
    return response.data;
  },

  // Search documents
  searchDocuments: async (request: {
    query: string;
    collection_name?: string;
    top_k?: number;
    similarity_threshold?: number;
    filters?: Record<string, any>;
    agent_id?: number;
  }): Promise<SearchResponse> => {
    const response = await api.post('/api/vector-db/search', request);
    return response.data;
  },

  // Get search guidance (similarity thresholds, etc.)
  getSearchGuidance: async (): Promise<{
    excellent: number;
    good: number;
    fair: number;
    poor: number;
    description: string;
    collections_searched: number;
    primary_collection: string;
    distance_metric: string;
    provider: string;
  }> => {
    const response = await api.get('/api/vector-db/search/guidance');
    return response.data;
  },

  // LLM Navigation APIs
  getDocumentChunks: async (documentId: number, params?: {
    limit?: number;
    offset?: number;
  }): Promise<{
    document_id: number;
    document_title: string;
    total_chunks: number;
    chunks: Array<{
      chunk_id: number;
      chunk_index: number;
      content: string;
      start_token?: number;
      end_token?: number;
      tokens_used: number;
      chunk_type: string;
      chunk_quality_score?: number;
      chunk_metadata: Record<string, any>;
      created_at?: string;
    }>;
    pagination: {
      limit: number;
      offset: number;
      has_more: boolean;
    };
  }> => {
    const response = await api.get(`/api/vector-db/documents/${documentId}/chunks`, { params });
    return response.data;
  },

  getChunkContext: async (chunkId: number, params?: {
    context_chunks?: number;
  }): Promise<{
    target_chunk: {
      chunk_id: number;
      chunk_index: number;
      content: string;
      start_token?: number;
      end_token?: number;
      tokens_used: number;
      chunk_type: string;
      chunk_quality_score?: number;
    };
    document_context: {
      document_id: number;
      title: string;
      author?: string;
      total_chunks: number;
      total_tokens?: number;
      uploaded_at?: string;
    };
    context_chunks: Array<{
      chunk_id: number;
      chunk_index: number;
      content: string;
      is_target: boolean;
      tokens_used: number;
      chunk_type: string;
    }>;
    context_range: {
      start_index: number;
      end_index: number;
      context_size: number;
    };
  }> => {
    const response = await api.get(`/api/vector-db/chunks/${chunkId}/context`, { params });
    return response.data;
  },

  getSimilarChunks: async (chunkId: number, params?: {
    top_k?: number;
    similarity_threshold?: number;
  }): Promise<{
    query_chunk: {
      chunk_id: number;
      chunk_index: number;
      content: string;
    };
    similar_chunks: Array<{
      chunk_id: number;
      document_id: number;
      similarity_score: number;
      content: string;
      metadata: Record<string, any>;
    }>;
    search_parameters: {
      top_k: number;
      similarity_threshold: number;
    };
  }> => {
    const response = await api.get(`/api/vector-db/chunks/${chunkId}/similar`, { params });
    return response.data;
  },

  // Search across multiple collections
  searchMultipleCollections: async (request: {
    query: string;
    collection_names?: string[];
    top_k?: number;
    similarity_threshold?: number;
    filters?: Record<string, any>;
    agent_id?: number;
  }): Promise<{
    query: string;
    results: Array<{
      collection_name: string;
      results: SearchResult[];
      total_results: number;
      search_time_ms: number;
    }>;
  }> => {
    const response = await api.post('/api/vector-db/search/multi-collection', request);
    return response.data;
  },

  // Get similar documents
  getSimilarDocuments: async (documentId: number, params?: {
    top_k?: number;
    similarity_threshold?: number;
  }): Promise<{
    document_id: number;
    similar_documents: SearchResult[];
    total_results: number;
  }> => {
    const response = await api.get(`/api/vector-db/documents/${documentId}/similar`, { params });
    return response.data;
  },

  // Get collection statistics
  getCollectionStats: async (collectionName: string): Promise<CollectionStats> => {
    const response = await api.get(`/api/vector-db/collections/${collectionName}/stats`);
    return response.data;
  },

  // Get processing status
  getProcessingStatus: async (): Promise<ProcessingStatus> => {
    const response = await api.get('/api/vector-db/processing/status');
    return response.data;
  },
}; 