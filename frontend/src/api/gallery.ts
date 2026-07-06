import type { AxiosResponse } from 'axios'
import type { GalleryImage, GalleryImageUpdateRequest, GalleryImageUploadResponse, GalleryListParams } from '../types/gallery'
import { api } from './index'
/**
 * Gallery API client for image management.
 */



/**
 * Get list of gallery images with optional filters.
 */
export const getGalleryImages = async (
  params?: GalleryListParams
): Promise<GalleryImage[]> => {
  const response = await api.get<GalleryImage[]>('/api/gallery', {
    params: {
      ...params,
      // Convert null to undefined for query params
      agent_id: params?.agent_id ?? undefined,
      lf_kind: params?.lf_kind ?? undefined,
      search: params?.search ?? undefined,
      category: params?.category ?? undefined,
    }
  })
  return response.data
}

/**
 * Upload an image file to the gallery.
 */
export const uploadGalleryImage = async (
  file: File,
  options?: {
    agent_id?: number | null
    category?: string | null
    title?: string | null
    description?: string | null
    tags?: string[] | null
  }
): Promise<GalleryImageUploadResponse> => {
  const formData = new FormData()
  formData.append('file', file)
  
  if (options?.agent_id !== undefined && options.agent_id !== null) {
    formData.append('agent_id', options.agent_id.toString())
  }
  if (options?.category) {
    formData.append('category', options.category)
  }
  if (options?.title) {
    formData.append('title', options.title)
  }
  if (options?.description) {
    formData.append('description', options.description)
  }
  if (options?.tags && options.tags.length > 0) {
    formData.append('tags', options.tags.join(','))
  }
  
  const response = await api.post<GalleryImageUploadResponse>(
    '/api/gallery',
    formData,
    {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    }
  )
  return response.data
}

/**
 * Get details for a single gallery image.
 */
export const getGalleryImage = async (
  fileId: number
): Promise<GalleryImage> => {
  const response = await api.get<GalleryImage>(`/api/gallery/${fileId}`)
  return response.data
}

/**
 * Update image metadata.
 */
export const updateGalleryImage = async (
  fileId: number,
  updateData: GalleryImageUpdateRequest
): Promise<GalleryImage> => {
  const response = await api.put<GalleryImage>(
    `/api/gallery/${fileId}`,
    updateData
  )
  return response.data
}

/**
 * Delete an image from the gallery.
 */
export const deleteGalleryImage = async (
  fileId: number
): Promise<void> => {
  await api.delete(`/api/gallery/${fileId}`)
}

/**
 * Download an image file.
 */
export const downloadGalleryImage = async (
  fileId: number
): Promise<Blob> => {
  const response = await api.get(`/api/gallery/${fileId}/download`, {
    responseType: 'blob',
  })
  return response.data
}

/**
 * Get image URL for display (uses existing /api/images endpoint).
 */
export const getGalleryImageUrl = (canonicalKey: string): string => {
  // Remove leading slash if present
  const key = canonicalKey.startsWith('/') ? canonicalKey.slice(1) : canonicalKey
  return `/api/images/${key}`
}





















