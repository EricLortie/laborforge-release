import type { MediaDiscoveryParams, MediaDiscoveryResponse, MediaFilters, MediaType } from '../types/media'
import { api } from './index'
/**
 * Media Discovery API client.
 *
 * Provides functions to fetch public media (images, videos, audio)
 * with multi-context support (platform, ecosystem, agent).
 */



/**
 * Fetch public media with optional filters.
 *
 * @param params - The discovery parameters
 * @returns Promise resolving to the media discovery response
 */
export const fetchPublicMedia = async (
  params: MediaDiscoveryParams
): Promise<MediaDiscoveryResponse> => {
  const { mediaType, ...queryParams } = params

  // Build query string, converting camelCase to snake_case
  const searchParams = new URLSearchParams()

  if (queryParams.ecosystemSlug) {
    searchParams.append('ecosystem_slug', queryParams.ecosystemSlug)
  }
  if (queryParams.agentSlug) {
    searchParams.append('agent_slug', queryParams.agentSlug)
  }
  if (queryParams.search) {
    searchParams.append('search', queryParams.search)
  }
  if (queryParams.lf_kind) {
    searchParams.append('lf_kind', queryParams.lf_kind)
  }
  if (queryParams.sort_by) {
    searchParams.append('sort_by', queryParams.sort_by)
  }
  if (queryParams.skip !== undefined) {
    searchParams.append('skip', queryParams.skip.toString())
  }
  if (queryParams.limit !== undefined) {
    searchParams.append('limit', queryParams.limit.toString())
  }

  const queryString = searchParams.toString()
  const url = `/api/public/media/${mediaType}${queryString ? `?${queryString}` : ''}`

  const response = await api.get<MediaDiscoveryResponse>(url)
  return response.data
}

/**
 * Fetch available filter options for media discovery.
 *
 * @param mediaType - The type of media to get filters for
 * @param ecosystemSlug - Optional ecosystem slug to scope filters
 * @param agentSlug - Optional agent slug to scope filters
 * @returns Promise resolving to the available filters
 */
export const fetchMediaFilters = async (
  mediaType: MediaType,
  ecosystemSlug?: string | null,
  agentSlug?: string | null
): Promise<MediaFilters> => {
  const searchParams = new URLSearchParams()

  if (ecosystemSlug) {
    searchParams.append('ecosystem_slug', ecosystemSlug)
  }
  if (agentSlug) {
    searchParams.append('agent_slug', agentSlug)
  }

  const queryString = searchParams.toString()
  const url = `/api/public/media/${mediaType}/filters${queryString ? `?${queryString}` : ''}`

  const response = await api.get<MediaFilters>(url)
  return response.data
}

/**
 * Get image URL for display.
 *
 * @param canonicalKey - The canonical storage key
 * @param size - Optional size parameter (thumb, small, medium, large)
 * @returns The URL for the image
 */
export const getMediaImageUrl = (
  canonicalKey: string,
  size?: 'thumb' | 'small' | 'medium' | 'large'
): string => {
  // Remove leading slash if present
  const key = canonicalKey.startsWith('/') ? canonicalKey.slice(1) : canonicalKey
  const sizeParam = size ? `?size=${size}` : ''
  return `/api/images/${key}${sizeParam}`
}

/**
 * Format file size for display.
 *
 * @param bytes - Size in bytes
 * @returns Human-readable size string
 */
export const formatFileSize = (bytes: number): string => {
  if (bytes === 0) return '0 B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(1))} ${sizes[i]}`
}

/**
 * Format duration for display.
 *
 * @param seconds - Duration in seconds
 * @returns Human-readable duration string (e.g., "3:45", "1:23:45")
 */
export const formatDuration = (seconds: number): string => {
  if (!seconds || seconds <= 0) return '0:00'

  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const secs = Math.floor(seconds % 60)

  if (hours > 0) {
    return `${hours}:${minutes.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`
  }
  return `${minutes}:${secs.toString().padStart(2, '0')}`
}

/**
 * Get media type icon name based on content type.
 *
 * @param contentType - MIME type
 * @returns Icon name to use
 */
export const getMediaTypeIcon = (contentType: string): string => {
  if (contentType.startsWith('image/')) return 'Image'
  if (contentType.startsWith('video/')) return 'VideoLibrary'
  if (contentType.startsWith('audio/')) return 'Audiotrack'
  return 'InsertDriveFile'
}
