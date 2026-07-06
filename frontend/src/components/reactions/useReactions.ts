import { useCallback, useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { addPolymorphicReaction, getMyReactionOnEntity, removePolymorphicReaction } from '../../api/social'
import type { ReactableSubjectType } from '../../types/social'
import type { UseReactionsOptions, UseReactionsResult } from './types'
/**
 * useReactions Hook
 *
 * Manages reaction state and API calls for any entity type.
 * Supports optimistic updates for instant feedback.
 */



export function useReactions({
  subjectType,
  subjectId,
  initialCounts = {},
  initialUserReaction = null,
  onSuccess,
  onError,
}: UseReactionsOptions): UseReactionsResult {
  const queryClient = useQueryClient();

  // Local state for optimistic updates
  const [counts, setCounts] = useState<Record<string, number>>(initialCounts);
  const [userReaction, setUserReaction] = useState<string | null>(initialUserReaction);
  const [error, setError] = useState<Error | null>(null);

  // Mutation for adding/updating reactions
  const addMutation = useMutation({
    mutationFn: async (reactionType: string) => {
      return addPolymorphicReaction(subjectType, subjectId, reactionType);
    },
    onMutate: async (reactionType: string) => {
      // Optimistic update
      const previousCounts = { ...counts };
      const previousReaction = userReaction;

      // Update counts
      const newCounts = { ...counts };

      // Remove old reaction count if exists
      if (userReaction && userReaction !== reactionType) {
        newCounts[userReaction] = Math.max(0, (newCounts[userReaction] || 0) - 1);
        if (newCounts[userReaction] === 0) {
          delete newCounts[userReaction];
        }
      }

      // Add new reaction count (only if it's actually new)
      if (userReaction !== reactionType) {
        newCounts[reactionType] = (newCounts[reactionType] || 0) + 1;
      }

      setCounts(newCounts);
      setUserReaction(reactionType);
      setError(null);

      return { previousCounts, previousReaction };
    },
    onSuccess: (data, reactionType) => {
      // Update with server response
      if (data.reaction_counts) {
        setCounts(data.reaction_counts);
      }
      onSuccess?.(reactionType, data.reaction_counts || counts);
    },
    onError: (err, _reactionType, context) => {
      // Rollback on error
      if (context) {
        setCounts(context.previousCounts);
        setUserReaction(context.previousReaction);
      }
      const error = err instanceof Error ? err : new Error(String(err));
      setError(error);
      onError?.(error);
    },
  });

  // Mutation for removing reactions
  const removeMutation = useMutation({
    mutationFn: async () => {
      return removePolymorphicReaction(subjectType, subjectId);
    },
    onMutate: async () => {
      // Optimistic update
      const previousCounts = { ...counts };
      const previousReaction = userReaction;

      if (userReaction) {
        const newCounts = { ...counts };
        newCounts[userReaction] = Math.max(0, (newCounts[userReaction] || 0) - 1);
        if (newCounts[userReaction] === 0) {
          delete newCounts[userReaction];
        }
        setCounts(newCounts);
      }
      setUserReaction(null);
      setError(null);

      return { previousCounts, previousReaction };
    },
    onSuccess: (data) => {
      // Update with server response
      if (data.reaction_counts) {
        setCounts(data.reaction_counts);
      }
      onSuccess?.(null, data.reaction_counts || counts);
    },
    onError: (err, _vars, context) => {
      // Rollback on error
      if (context) {
        setCounts(context.previousCounts);
        setUserReaction(context.previousReaction);
      }
      const error = err instanceof Error ? err : new Error(String(err));
      setError(error);
      onError?.(error);
    },
  });

  // React function
  const react = useCallback(async (reactionType: string) => {
    await addMutation.mutateAsync(reactionType);
  }, [addMutation]);

  // Unreact function
  const unreact = useCallback(async () => {
    if (userReaction) {
      await removeMutation.mutateAsync();
    }
  }, [removeMutation, userReaction]);

  // Toggle function (convenience)
  const toggle = useCallback(async (reactionType: string) => {
    if (userReaction === reactionType) {
      await unreact();
    } else {
      await react(reactionType);
    }
  }, [userReaction, react, unreact]);

  // Refetch from server
  const refetch = useCallback(async () => {
    try {
      const response = await getMyReactionOnEntity(subjectType, subjectId);
      setUserReaction(response.reaction_type);
      // Note: To get counts, we'd need a separate API call or include in my-reaction response
    } catch (err) {
      const error = err instanceof Error ? err : new Error(String(err));
      setError(error);
    }
  }, [subjectType, subjectId]);

  const isLoading = addMutation.isPending || removeMutation.isPending;

  return {
    counts,
    userReaction,
    react,
    unreact,
    toggle,
    isLoading,
    error,
    refetch,
  };
}

export default useReactions;
