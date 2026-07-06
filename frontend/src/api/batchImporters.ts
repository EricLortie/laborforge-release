import { api } from './index'


// Types
export interface BatchImporterInfo {
  name: string;
  display_name: string;
  description: string;
  type: string;
  features: string[];
  complexity: string;
  performance: string;
  supported_formats: string[];
}

export interface BatchImporterConfig {
  importer_name: string;
  config: Record<string, any>;
  required_fields: boolean;
}

export interface BatchImportRequest {
  importer_name: string;
  sources: string[];
  collection_name?: string;
  config?: Record<string, any>;
}

export interface BatchImportResponse {
  batch_id: string;
  importer_name: string;
  collection_name: string;
  total_sources: number;
  success_count: number;
  error_count: number;
  total_documents: number;
  total_chunks: number;
  processing_time_ms: number;
  results: Array<{
    success: boolean;
    source: string;
    message?: string;
    error?: string;
    processing_time_ms: number;
  }>;
  errors: Array<{
    source: string;
    error: string;
  }>;
}

export interface SourceInfo {
  filename: string;
  file_path: string;
  file_size_bytes: number;
  file_size_mb: number;
  extension: string;
  mime_type?: string;
  is_valid: boolean;
  error?: string;
}

export interface ValidationResponse {
  source: string;
  importer_name: string;
  is_valid: boolean;
  source_info: SourceInfo;
}

export interface DirectoryScanResponse {
  directory: string;
  importer_name: string;
  sources: string[];
  sources_info: SourceInfo[];
  total_sources: number;
}

export interface ImporterSuggestionResponse {
  source: string;
  suitable_importers: string[];
  importers_info: BatchImporterInfo[];
}

export interface BatchStatusResponse {
  batch_id: string;
  status: 'processing' | 'completed' | 'failed';
  progress: number;
  message: string;
}

// API functions
export const batchImportersApi = {
  // Get available importers
  getAvailableImporters: async (): Promise<{ importers: Record<string, BatchImporterInfo> }> => {
    const response = await api.get('/batch-importers/importers');
    return response.data;
  },

  // Get importer configuration
  getImporterConfig: async (importerName: string, ecosystemId: number): Promise<BatchImporterConfig> => {
    const response = await api.get(`/batch-importers/importers/${importerName}/config`, {
      params: { ecosystem_id: ecosystemId }
    });
    return response.data;
  },

  // Validate source
  validateSource: async (
    source: string,
    importerName: string,
    ecosystemId: number,
    config?: Record<string, any>
  ): Promise<ValidationResponse> => {
    const response = await api.post('/batch-importers/validate-source', {
      source,
      importer_name: importerName,
      ecosystem_id: ecosystemId,
      config
    });
    return response.data;
  },

  // Perform batch import
  batchImport: async (
    request: BatchImportRequest,
    ecosystemId: number
  ): Promise<BatchImportResponse> => {
    const response = await api.post('/batch-importers/import', {
      ...request,
      ecosystem_id: ecosystemId
    });
    return response.data;
  },

  // Scan directory
  scanDirectory: async (
    directory: string,
    importerName: string,
    ecosystemId: number,
    config?: Record<string, any>
  ): Promise<DirectoryScanResponse> => {
    const response = await api.post('/batch-importers/scan-directory', {
      directory,
      importer_name: importerName,
      ecosystem_id: ecosystemId,
      config
    });
    return response.data;
  },

  // Suggest importer
  suggestImporter: async (
    source: string,
    ecosystemId: number
  ): Promise<ImporterSuggestionResponse> => {
    const response = await api.get('/batch-importers/suggest-importer', {
      params: { source, ecosystem_id: ecosystemId }
    });
    return response.data;
  },

  // Upload and import files
  uploadAndImport: async (
    files: File[],
    importerName: string,
    collectionName: string,
    ecosystemId: number,
    config?: Record<string, any>
  ): Promise<BatchImportResponse> => {
    const formData = new FormData();
    
    files.forEach(file => {
      formData.append('files', file);
    });
    
    formData.append('importer_name', importerName);
    formData.append('collection_name', collectionName);
    formData.append('ecosystem_id', ecosystemId.toString());
    
    if (config) {
      formData.append('config', JSON.stringify(config));
    }
    
    const response = await api.post('/batch-importers/upload-and-import', formData, {
      headers: {
        'Content-Type': 'multipart/form-data'
      }
    });
    return response.data;
  },

  // Get batch status
  getBatchStatus: async (batchId: string): Promise<BatchStatusResponse> => {
    const response = await api.get(`/batch-importers/status/${batchId}`);
    return response.data;
  }
}; 