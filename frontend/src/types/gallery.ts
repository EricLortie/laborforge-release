
/**
 * TypeScript types for gallery/image management.
 */

export interface GalleryImage {
  id: number
  filename: string
  canonical_key: string
  content_type: string
  size_bytes: number
  created_at: string
  agent_id?: number | null
  agent_name?: string | null
  lf_kind: string
  dimensions?: {
    width: number
    height: number
  } | null
  generation_prompt?: string | null
  title?: string | null
  description?: string | null
  tags?: string[] | null
  category?: string | null
}

export interface GalleryImageUploadResponse {
  id: number
  filename: string
  canonical_key: string
  content_type: string
  size_bytes: number
  dimensions?: {
    width: number
    height: number
  } | null
  message: string
}

export interface GalleryImageUpdateRequest {
  title?: string | null
  description?: string | null
  tags?: string[] | null
  category?: string | null
  agent_id?: number | null
}

export interface GalleryListParams {
  agent_id?: number | null
  lf_kind?: string | null
  search?: string | null
  category?: string | null
  limit?: number
  offset?: number
}





















