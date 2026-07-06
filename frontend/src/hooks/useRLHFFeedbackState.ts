import { useMutationState } from '@tanstack/react-query'
import { RLHFFeedbackCreate, RLHFReactionType } from '../types/rlhf'
/**
 * useRLHFFeedbackState - React Query v5 useMutationState for RLHF feedback
 *
 * Provides cross-component visibility into RLHF feedback mutations.
 * Use this to show saving indicators, track pending submissions,
 * or display feedback status at the chat window level.
 *
 * @example
 * ```tsx
 * function ChatWindow() {
 *   const { pendingFeedback, hasPendingFeedback } = useRLHFFeedbackState();
 *
 *   return (
 *     <div>
 *       {hasPendingFeedback && <span>Saving feedback...</span>}
 *       {pendingFeedback.map(f => (
 *         <span key={f.messageId}>Saving feedback for message {f.messageId}</span>
 *       ))}
 *     </div>
 *   );
 * }
 * ```
 */



interface PendingFeedback {
  messageId: number;
  reactionType: RLHFReactionType;
  isPending: boolean;
  isError: boolean;
  isSuccess: boolean;
  submittedAt?: Date;
}

/**
 * Track all RLHF feedback mutations across the application.
 *
 * Uses React Query v5's useMutationState for cross-component visibility.
 */
export function useRLHFFeedbackState() {
  // Track all pending feedback additions
  const pendingAdditions = useMutationState({
    filters: {
      mutationKey: ['rlhf-feedback-add'],
      status: 'pending',
    },
    select: (mutation) => {
      const variables = mutation.state.variables as RLHFFeedbackCreate | undefined;
      return variables
        ? {
            messageId: variables.message_id,
            reactionType: variables.reaction_type,
            isPending: true,
            isError: false,
            isSuccess: false,
            submittedAt: mutation.state.submittedAt
              ? new Date(mutation.state.submittedAt)
              : undefined,
          }
        : null;
    },
  });

  // Track pending feedback removals
  const pendingRemovals = useMutationState({
    filters: {
      mutationKey: ['rlhf-feedback-remove'],
      status: 'pending',
    },
    select: (mutation) => {
      const messageId = mutation.state.variables as number | undefined;
      return messageId
        ? {
            messageId,
            reactionType: 'removal' as const,
            isPending: true,
            isError: false,
            isSuccess: false,
            submittedAt: mutation.state.submittedAt
              ? new Date(mutation.state.submittedAt)
              : undefined,
          }
        : null;
    },
  });

  // Track recent errors (last 10 seconds)
  const recentErrors = useMutationState({
    filters: {
      mutationKey: ['rlhf-feedback-add'],
      status: 'error',
    },
    select: (mutation) => {
      const variables = mutation.state.variables as RLHFFeedbackCreate | undefined;
      return variables
        ? {
            messageId: variables.message_id,
            reactionType: variables.reaction_type,
            isPending: false,
            isError: true,
            isSuccess: false,
            error: mutation.state.error,
          }
        : null;
    },
  });

  // Filter out null values and combine
  const pendingFeedback = [
    ...pendingAdditions.filter(Boolean),
    ...pendingRemovals.filter(Boolean),
  ] as PendingFeedback[];

  const errorFeedback = recentErrors.filter(Boolean) as (PendingFeedback & {
    error: Error;
  })[];

  return {
    /** List of all pending feedback submissions */
    pendingFeedback,
    /** Whether any feedback is currently being submitted */
    hasPendingFeedback: pendingFeedback.length > 0,
    /** Number of pending feedback submissions */
    pendingCount: pendingFeedback.length,
    /** Recent errors (for retry UI) */
    errorFeedback,
    /** Whether there are any recent errors */
    hasErrors: errorFeedback.length > 0,
    /** Check if a specific message has pending feedback */
    isMessagePending: (messageId: number) =>
      pendingFeedback.some((f) => f.messageId === messageId),
  };
}

/**
 * Get feedback state for a specific message.
 *
 * More efficient than useRLHFFeedbackState when you only care about one message.
 */
export function useMessageFeedbackState(messageId: number) {
  const pendingAddition = useMutationState({
    filters: {
      mutationKey: ['rlhf-feedback-add'],
      status: 'pending',
      predicate: (mutation) => {
        const vars = mutation.state.variables as RLHFFeedbackCreate | undefined;
        return vars?.message_id === messageId;
      },
    },
    select: (mutation) => ({
      reactionType: (mutation.state.variables as RLHFFeedbackCreate)?.reaction_type,
      isPending: true,
    }),
  });

  const pendingRemoval = useMutationState({
    filters: {
      mutationKey: ['rlhf-feedback-remove'],
      status: 'pending',
      predicate: (mutation) => {
        return mutation.state.variables === messageId;
      },
    },
    select: () => ({
      reactionType: 'removal' as const,
      isPending: true,
    }),
  });

  const isPending = pendingAddition.length > 0 || pendingRemoval.length > 0;
  const pendingReactionType = pendingAddition[0]?.reactionType ?? pendingRemoval[0]?.reactionType;

  return {
    isPending,
    pendingReactionType,
    isAddingFeedback: pendingAddition.length > 0,
    isRemovingFeedback: pendingRemoval.length > 0,
  };
}

export default useRLHFFeedbackState;
