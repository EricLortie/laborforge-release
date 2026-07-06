
/**
 * TypeScript types for media discovery system.
 *
 * Supports three media types: images, videos, audio
 * across three contexts: platform, ecosystem, agent
 */

export interface MediaSummary {
  title: string
  description?: string | null
  tags: string[]
  key_points?: string[] | null
}

export interface MediaItem {
  id: number
  filename: string
  canonical_key: string
  content_type: string
  size_bytes: number
  created_at: string

  // Ecosystem context
  ecosystem_id: number
  ecosystem_slug?: string | null
  ecosystem_name?: string | null

  // Agent context (if applicable)
  agent_id?: number | null
  agent_slug?: string | null
  agent_name?: string | null

  // Media metadata
  lf_kind: string
  dimensions?: { width: number; height: number } | null
  duration_seconds?: number | null

  // Summary (if available)
  summary?: MediaSummary | null

  // Thumbnail URL for display
  thumbnail_url?: string | null
}

export interface MediaDiscoveryResponse {
  total: number
  skip: number
  limit: number
  results: MediaItem[]
}

export interface MediaFilters {
  kinds: string[]
  ecosystems: Array<{
    id: number
    slug: string
    name: string
    count: number
  }>
}

export type MediaType = 'images' | 'videos' | 'audio'

export interface MediaDiscoveryParams {
  mediaType: MediaType
  ecosystemSlug?: string | null
  agentSlug?: string | null
  search?: string | null
  lf_kind?: string | null
  sort_by?: 'recent' | 'alphabetical' | 'size'
  skip?: number
  limit?: number
}

export interface MediaDiscoveryIndexProps {
  /** The type of media to display */
  mediaType: MediaType
  /** Optional ecosystem slug for scoping */
  ecosystemSlug?: string | null
  /** Optional agent slug for scoping */
  agentSlug?: string | null
  /** Whether to show header/title */
  showHeader?: boolean
  /** Whether to show the ecosystem filter dropdown */
  showEcosystemFilter?: boolean
  /** Whether to show the agent filter */
  showAgentFilter?: boolean
  /** Grid columns configuration for different breakpoints */
  gridColumns?: {
    xs?: number
    sm?: number
    md?: number
    lg?: number
    xl?: number
  }
  /** Enable per-page selector control */
  enablePerPageControl?: boolean
  /** Enable image-specific display controls (thumbnail size) */
  enableImageDisplayControls?: boolean
}
