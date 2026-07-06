import { AxiosResponse } from 'axios'
import type { Content, ContentListResponse, ContentUploadResponse, RAGTaskStatus } from '../types'
import { api } from './index'
// frontend/src/api/content.ts



export interface GetContentListParams {
  limit?: number
  offset?: number
  category?: string
  search?: string
}

// ─── Fetch paged content entries ──────────────────────────────────────────────
export const getContentList = async (params: GetContentListParams = {}): Promise<ContentListResponse> => {
  const resp = await api.get<ContentListResponse>('/api/content', { params })
  return resp.data
}

// ─── Fetch a single content entry by ID (optional) ───────────────────────────
export const getContent = async (id: number): Promise<AxiosResponse<Content>> => {
  return api.get<Content>(`/api/content/${id}`)
}

// ─── Upload a new file for a given agent ──────────────────────────────────────
export const uploadContent = async (
  formData: FormData
): Promise<AxiosResponse<ContentUploadResponse>> => {
  return api.post<ContentUploadResponse>(
    '/api/content',
    formData,
    {
      headers: { 'Content-Type': 'multipart/form-data' }
    }
  )
}

// ─── Batch upload multiple files ──────────────────────────────────────────────
export const batchUploadContent = async (
  files: File[],
  agentId?: number
): Promise<AxiosResponse<BatchUploadResponse[]>> => {
  const formData = new FormData()
  
  // Add all files to form data
  files.forEach(file => {
    formData.append('files', file)
  })
  
  // Add agent ID if provided
  if (agentId) {
    formData.append('agent_id', agentId.toString())
  }
  
  return api.post<BatchUploadResponse[]>(
    '/api/content/batch-upload',
    formData,
    {
      headers: { 'Content-Type': 'multipart/form-data' }
    }
  )
}

// ─── Programmatic batch upload with configurable limits ───────────────────────
export const batchUploadContentProgrammatic = async (
  files: File[],
  agentId?: number,
  maxFiles?: number,
  maxTotalSizeMB?: number
): Promise<AxiosResponse<BatchUploadResponse[]>> => {
  const formData = new FormData()
  
  // Add all files to form data
  files.forEach(file => {
    formData.append('files', file)
  })
  
  // Add agent ID if provided
  if (agentId) {
    formData.append('agent_id', agentId.toString())
  }
  
  // Build query parameters for configurable limits
  const params = new URLSearchParams()
  if (maxFiles) {
    params.append('max_files', maxFiles.toString())
  }
  if (maxTotalSizeMB) {
    params.append('max_total_size_mb', maxTotalSizeMB.toString())
  }
  
  return api.post<BatchUploadResponse[]>(
    `/api/content/batch-upload-programmatic?${params.toString()}`,
    formData,
    {
      headers: { 'Content-Type': 'multipart/form-data' }
    }
  )
}

// ─── Delete an existing content entry ─────────────────────────────────────────
export const deleteContent = async (id: number): Promise<AxiosResponse<void>> => {
  return api.delete<void>(`/api/content/${id}`)
}

// ─── Get RAG task status for content ────────────────────────────────────────
export const getRAGTaskStatus = async (contentId: number): Promise<AxiosResponse<RAGTaskStatus>> => {
  return api.get<RAGTaskStatus>(`/api/content/${contentId}/rag-task-status`)
}

// ─── Types for batch upload responses ─────────────────────────────────────────
export interface BatchUploadResponse {
  success: boolean
  filename: string
  content_id?: number
  rag_task_id?: string
  error?: string
  message: string
}
