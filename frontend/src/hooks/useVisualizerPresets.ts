import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createVisualizerPreset,
  deleteVisualizerPreset,
  duplicateVisualizerPreset,
  getPresetCategories,
  getVisualizerPreset,
  getVisualizerPresetBySlug,
  getVisualizerTypes,
  listVisualizerPresets,
  type CreatePresetRequest,
  type ListPresetsParams,
  type UpdatePresetRequest,
  type VisualizerPreset,
  updateVisualizerPreset
} from '../api/visualizerPresets'
/**
 * useVisualizerPresets Hook
 *
 * React Query hooks for managing visualizer presets.
 */



// Query keys
export const visualizerKeys = {
  all: ['visualizer-presets'] as const,
  lists: () => [...visualizerKeys.all, 'list'] as const,
  list: (params: ListPresetsParams) => [...visualizerKeys.lists(), params] as const,
  details: () => [...visualizerKeys.all, 'detail'] as const,
  detail: (id: number) => [...visualizerKeys.details(), id] as const,
  detailBySlug: (slug: string) => [...visualizerKeys.details(), 'slug', slug] as const,
  types: () => [...visualizerKeys.all, 'types'] as const,
  categories: () => [...visualizerKeys.all, 'categories'] as const,
};

/**
 * Hook to list visualizer presets
 */
export function useVisualizerPresets(params: ListPresetsParams = {}) {
  return useQuery({
    queryKey: visualizerKeys.list(params),
    queryFn: () => listVisualizerPresets(params),
  });
}

/**
 * Hook to get visualizer types
 */
export function useVisualizerTypes() {
  return useQuery({
    queryKey: visualizerKeys.types(),
    queryFn: getVisualizerTypes,
    staleTime: 1000 * 60 * 60, // Types rarely change
  });
}

/**
 * Hook to get preset categories
 */
export function usePresetCategories() {
  return useQuery({
    queryKey: visualizerKeys.categories(),
    queryFn: getPresetCategories,
    staleTime: 1000 * 60 * 5,
  });
}

/**
 * Hook to get a specific preset by ID
 */
export function useVisualizerPreset(presetId: number, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: visualizerKeys.detail(presetId),
    queryFn: () => getVisualizerPreset(presetId),
    enabled: options?.enabled ?? true,
  });
}

/**
 * Hook to get a specific preset by slug
 */
export function useVisualizerPresetBySlug(slug: string, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: visualizerKeys.detailBySlug(slug),
    queryFn: () => getVisualizerPresetBySlug(slug),
    enabled: (options?.enabled ?? true) && !!slug,
  });
}

/**
 * Hook to create a visualizer preset
 */
export function useCreateVisualizerPreset() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (request: CreatePresetRequest) => createVisualizerPreset(request),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: visualizerKeys.lists() });
      queryClient.invalidateQueries({ queryKey: visualizerKeys.categories() });
    },
  });
}

/**
 * Hook to update a visualizer preset
 */
export function useUpdateVisualizerPreset() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ presetId, request }: { presetId: number; request: UpdatePresetRequest }) =>
      updateVisualizerPreset(presetId, request),
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: visualizerKeys.lists() });
      queryClient.setQueryData(visualizerKeys.detail(data.id), data);
    },
  });
}

/**
 * Hook to delete a visualizer preset
 */
export function useDeleteVisualizerPreset() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (presetId: number) => deleteVisualizerPreset(presetId),
    onSuccess: (_, presetId) => {
      queryClient.invalidateQueries({ queryKey: visualizerKeys.lists() });
      queryClient.removeQueries({ queryKey: visualizerKeys.detail(presetId) });
    },
  });
}

/**
 * Hook to duplicate a visualizer preset
 */
export function useDuplicateVisualizerPreset() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (presetId: number) => duplicateVisualizerPreset(presetId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: visualizerKeys.lists() });
    },
  });
}

/**
 * Hook to get featured presets
 */
export function useFeaturedVisualizerPresets() {
  return useVisualizerPresets({ featured_only: true });
}

/**
 * Hook to get presets by type
 */
export function useVisualizerPresetsByType(visualizerType: string) {
  return useVisualizerPresets({ visualizer_type: visualizerType });
}

/**
 * Hook to get default preset for a type
 */
export function useDefaultVisualizerPreset(visualizerType: string) {
  const { data } = useVisualizerPresetsByType(visualizerType);

  // Return the default preset, or the first one if no default
  if (!data?.presets.length) return undefined;

  const defaultPreset = data.presets.find((p) => p.is_default);
  return defaultPreset || data.presets[0];
}
