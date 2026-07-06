import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getPublicReactionTypes, getReactionTypes } from '../../api/social'
import { DEFAULT_REACTION_ICONS, DEFAULT_REACTION_LABELS, ReactionTypeInfo } from '../../types/social'
import { getCurrentEcosystemId } from '../EcosystemProvider'
import type { UseReactionTypesResult } from './types'
/**
 * useReactionTypes Hook
 *
 * Fetches and caches available reaction types from the API.
 * Supports both authenticated (ecosystem-specific) and public contexts.
 */



// Default fallback reaction types when API is unavailable
const DEFAULT_REACTION_TYPES: ReactionTypeInfo[] = [
  {
    slug: 'appreciate',
    icon: '👏',
    label: 'Appreciate',
    description: 'Show appreciation',
    category: 'positive',
    display_order: 1,
    is_system: true,
    analytics_weight: 1.0,
  },
  {
    slug: 'curious',
    icon: '🤔',
    label: 'Curious',
    description: 'Express curiosity',
    category: 'curious',
    display_order: 2,
    is_system: true,
    analytics_weight: 0.8,
  },
  {
    slug: 'insightful',
    icon: '💡',
    label: 'Insightful',
    description: 'Mark as insightful',
    category: 'insightful',
    display_order: 3,
    is_system: true,
    analytics_weight: 1.2,
  },
  {
    slug: 'inspiring',
    icon: '✨',
    label: 'Inspiring',
    description: 'Find inspiring',
    category: 'positive',
    display_order: 4,
    is_system: true,
    analytics_weight: 1.1,
  },
  {
    slug: 'playful',
    icon: '😄',
    label: 'Playful',
    description: 'React playfully',
    category: 'social',
    display_order: 5,
    is_system: true,
    analytics_weight: 0.6,
  },
];

const DEFAULT_CATEGORIES = {
  positive: { label: 'Positive', description: 'Positive reactions', color: '#4CAF50' },
  curious: { label: 'Curious', description: 'Curiosity reactions', color: '#FF9800' },
  insightful: { label: 'Insightful', description: 'Insight reactions', color: '#2196F3' },
  social: { label: 'Social', description: 'Social reactions', color: '#9C27B0' },
};

export interface UseReactionTypesOptions {
  /** Use public API (no auth required) */
  isPublic?: boolean;
  /** Ecosystem ID for ecosystem-specific reactions */
  ecosystemId?: number;
  /** Skip fetching (use defaults only) */
  skipFetch?: boolean;
}

export function useReactionTypes(options: UseReactionTypesOptions = {}): UseReactionTypesResult {
  const { isPublic, skipFetch = false } = options;

  // Auto-detect: if isPublic not explicitly set, check if ecosystem context exists
  // Fall back to public endpoint if no ecosystem ID is available
  const ecosystemId = getCurrentEcosystemId();
  const usePublicEndpoint = isPublic ?? !ecosystemId;

  const queryFn = usePublicEndpoint ? getPublicReactionTypes : getReactionTypes;
  const queryKey = usePublicEndpoint ? ['reaction-types', 'public'] : ['reaction-types', 'ecosystem', ecosystemId];

  const {
    data,
    isLoading,
    error,
    refetch,
  } = useQuery({
    queryKey,
    queryFn: async () => queryFn(),
    enabled: !skipFetch,
    staleTime: 5 * 60 * 1000, // Cache for 5 minutes
    gcTime: 30 * 60 * 1000, // Keep in cache for 30 minutes
    retry: 2,
  });

  const reactionTypes = useMemo(() => {
    if (data?.reaction_types && data.reaction_types.length > 0) {
      // Sort by display_order
      return [...data.reaction_types].sort((a, b) => a.display_order - b.display_order);
    }
    return DEFAULT_REACTION_TYPES;
  }, [data]);

  const categories = useMemo(() => {
    return data?.categories || DEFAULT_CATEGORIES;
  }, [data]);

  return {
    reactionTypes,
    categories,
    allowCustom: data?.allow_custom ?? false,
    maxCustom: data?.max_custom ?? 0,
    isLoading,
    error: error as Error | null,
    refetch: async () => { await refetch(); },
  };
}

/**
 * Get icon for a reaction type
 */
export function getReactionIcon(
  reactionType: string,
  reactionTypes?: ReactionTypeInfo[]
): string {
  const found = reactionTypes?.find((r) => r.slug === reactionType);
  if (found) return found.icon;
  return DEFAULT_REACTION_ICONS[reactionType as keyof typeof DEFAULT_REACTION_ICONS] || '👍';
}

/**
 * Get label for a reaction type
 */
export function getReactionLabel(
  reactionType: string,
  reactionTypes?: ReactionTypeInfo[]
): string {
  const found = reactionTypes?.find((r) => r.slug === reactionType);
  if (found) return found.label;
  return DEFAULT_REACTION_LABELS[reactionType as keyof typeof DEFAULT_REACTION_LABELS] || reactionType;
}

export default useReactionTypes;
