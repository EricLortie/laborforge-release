import type { VisualizerConfig } from '../types/audioVisualizer'
import { api } from './index'
/**
 * Visualizer Presets API Client
 *
 * API functions for managing audio visualizer presets.
 */



// =============================================================================
// Types
// =============================================================================

export interface VisualizerPreset {
  id: number;
  ecosystem_id: number | null;
  name: string;
  slug: string;
  description: string | null;
  category: string;
  visualizer_type: string;
  config: VisualizerConfig;
  is_default: boolean;
  is_system: boolean;
  is_featured: boolean;
  usage_count: number;
  thumbnail_url: string | null;
  tags: string[];
  created_at: string;
  updated_at: string;
}

export interface PresetListResponse {
  presets: VisualizerPreset[];
  total: number;
}

export interface VisualizerTypeInfo {
  id: string;
  name: string;
  description: string;
}

export interface CreatePresetRequest {
  name: string;
  description?: string;
  category?: string;
  config: VisualizerConfig;
  is_default?: boolean;
  tags?: string[];
}

export interface UpdatePresetRequest {
  name?: string;
  description?: string;
  category?: string;
  config?: VisualizerConfig;
  is_default?: boolean;
  tags?: string[];
}

export interface ListPresetsParams {
  category?: string;
  visualizer_type?: string;
  include_system?: boolean;
  featured_only?: boolean;
  search?: string;
  skip?: number;
  limit?: number;
}

// =============================================================================
// API Functions
// =============================================================================

/**
 * List all visualizer presets
 */
export async function listVisualizerPresets(
  params: ListPresetsParams = {}
): Promise<PresetListResponse> {
  const response = await api.get<PresetListResponse>('/api/visualizer-presets', {
    params: {
      category: params.category,
      visualizer_type: params.visualizer_type,
      include_system: params.include_system ?? true,
      featured_only: params.featured_only ?? false,
      search: params.search,
      skip: params.skip ?? 0,
      limit: params.limit ?? 50,
    },
  });
  return response.data;
}

/**
 * Get available visualizer types
 */
export async function getVisualizerTypes(): Promise<VisualizerTypeInfo[]> {
  const response = await api.get<{ types: VisualizerTypeInfo[] }>('/api/visualizer-presets/types');
  return response.data.types;
}

/**
 * Get preset categories
 */
export async function getPresetCategories(): Promise<string[]> {
  const response = await api.get<{ categories: string[] }>('/api/visualizer-presets/categories');
  return response.data.categories;
}

/**
 * Get a specific preset by ID
 */
export async function getVisualizerPreset(presetId: number): Promise<VisualizerPreset> {
  const response = await api.get<VisualizerPreset>(`/api/visualizer-presets/${presetId}`);
  return response.data;
}

/**
 * Get a specific preset by slug
 */
export async function getVisualizerPresetBySlug(slug: string): Promise<VisualizerPreset> {
  const response = await api.get<VisualizerPreset>(`/api/visualizer-presets/by-slug/${slug}`);
  return response.data;
}

/**
 * Create a new visualizer preset
 */
export async function createVisualizerPreset(
  request: CreatePresetRequest
): Promise<VisualizerPreset> {
  const response = await api.post<VisualizerPreset>('/api/visualizer-presets', request);
  return response.data;
}

/**
 * Update an existing preset
 */
export async function updateVisualizerPreset(
  presetId: number,
  request: UpdatePresetRequest
): Promise<VisualizerPreset> {
  const response = await api.put<VisualizerPreset>(`/api/visualizer-presets/${presetId}`, request);
  return response.data;
}

/**
 * Delete a preset
 */
export async function deleteVisualizerPreset(presetId: number): Promise<void> {
  await api.delete(`/api/visualizer-presets/${presetId}`);
}

/**
 * Duplicate a preset
 */
export async function duplicateVisualizerPreset(presetId: number): Promise<VisualizerPreset> {
  const response = await api.post<VisualizerPreset>(`/api/visualizer-presets/${presetId}/duplicate`);
  return response.data;
}
