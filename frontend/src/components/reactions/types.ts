import { ReactableSubjectType, ReactionTypeInfo } from '../../types/social'
/**
 * Types for the Reactions Component System
 */



// =============================================================================
// REACTION PICKER
// =============================================================================

export interface ReactionPickerProps {
  /** Current user's reaction (if any) */
  currentReaction?: string | null;
  /** Available reaction types (loaded from API or defaults) */
  reactionTypes?: ReactionTypeInfo[];
  /** Callback when a reaction is selected */
  onSelect: (reactionType: string) => void;
  /** Callback when reaction is removed (clicking current reaction) */
  onRemove?: () => void;
  /** Whether the picker is open */
  open: boolean;
  /** Callback to close the picker */
  onClose: () => void;
  /** Anchor element for positioning */
  anchorEl?: HTMLElement | null;
  /** Placement relative to anchor */
  placement?: 'top' | 'bottom' | 'left' | 'right';
  /** Whether reactions are being processed */
  loading?: boolean;
  /** Disable interaction */
  disabled?: boolean;
  /** Size variant */
  size?: 'sm' | 'md' | 'lg';
  /** Show labels below icons */
  showLabels?: boolean;
}

// =============================================================================
// REACTION BUTTON
// =============================================================================

export interface ReactionButtonProps {
  /** The reaction type info */
  reaction: ReactionTypeInfo;
  /** Count of this reaction */
  count: number;
  /** Whether this is the user's current reaction */
  isActive?: boolean;
  /** Click handler */
  onClick: () => void;
  /** Whether to show celebration animation on click */
  celebrateOnClick?: boolean;
  /** Size variant */
  size?: 'sm' | 'md' | 'lg';
  /** Disable interaction */
  disabled?: boolean;
  /** Show the count */
  showCount?: boolean;
  /** Show the label on hover */
  showTooltip?: boolean;
  /** Variant styling */
  variant?: 'default' | 'minimal' | 'outlined';
}

// =============================================================================
// REACTION DISPLAY
// =============================================================================

export interface ReactionDisplayProps {
  /** Reaction counts by type */
  reactionCounts: Record<string, number>;
  /** Current user's reaction */
  userReaction?: string | null;
  /** Available reaction types */
  reactionTypes?: ReactionTypeInfo[];
  /** Mode: react allows interaction, view is display only */
  mode?: 'react' | 'view';
  /** Compact mode for inline display */
  compact?: boolean;
  /** Callback when clicking a reaction */
  onReactionClick?: (reactionType: string) => void;
  /** Callback when removing a reaction */
  onReactionRemove?: () => void;
  /** Callback to view who reacted */
  onViewReactors?: (reactionType: string) => void;
  /** Whether reactions are loading */
  loading?: boolean;
  /** Disable all interactions */
  disabled?: boolean;
  /** Show "be first to react" prompt */
  showEmptyPrompt?: boolean;
  /** Custom empty prompt text */
  emptyPromptText?: string;
}

// =============================================================================
// REACTION PANEL (Full featured component)
// =============================================================================

export interface ReactionPanelProps {
  /** Subject type for polymorphic reactions */
  subjectType: ReactableSubjectType;
  /** Subject ID */
  subjectId: number;
  /** Initial reaction counts (optimistic) */
  initialCounts?: Record<string, number>;
  /** Initial user reaction */
  initialUserReaction?: string | null;
  /** Display mode */
  mode?: 'react' | 'view';
  /** Compact inline display */
  compact?: boolean;
  /** Show the picker trigger button */
  showPickerTrigger?: boolean;
  /** Callback after reaction changes */
  onReactionChange?: (newCounts: Record<string, number>, userReaction: string | null) => void;
  /** Custom reaction types (overrides API fetch) */
  reactionTypes?: ReactionTypeInfo[];
  /** Disable all interactions */
  disabled?: boolean;
  /** Size variant */
  size?: 'sm' | 'md' | 'lg';
}

// =============================================================================
// HOOKS
// =============================================================================

export interface UseReactionsOptions {
  /** Subject type */
  subjectType: ReactableSubjectType;
  /** Subject ID */
  subjectId: number;
  /** Initial counts for optimistic updates */
  initialCounts?: Record<string, number>;
  /** Initial user reaction */
  initialUserReaction?: string | null;
  /** Callback after successful reaction */
  onSuccess?: (reaction: string | null, counts: Record<string, number>) => void;
  /** Callback on error */
  onError?: (error: Error) => void;
}

export interface UseReactionsResult {
  /** Current reaction counts */
  counts: Record<string, number>;
  /** Current user reaction */
  userReaction: string | null;
  /** Add or update reaction */
  react: (reactionType: string) => Promise<void>;
  /** Remove current reaction */
  unreact: () => Promise<void>;
  /** Toggle a reaction (add if not active, remove if active) */
  toggle: (reactionType: string) => Promise<void>;
  /** Whether a reaction operation is in progress */
  isLoading: boolean;
  /** Last error */
  error: Error | null;
  /** Refetch reactions from server */
  refetch: () => Promise<void>;
}

export interface UseReactionTypesResult {
  /** Available reaction types */
  reactionTypes: ReactionTypeInfo[];
  /** Category metadata */
  categories: Record<string, { label: string; description: string; color: string }>;
  /** Whether custom reactions are allowed */
  allowCustom: boolean;
  /** Max custom reactions */
  maxCustom: number;
  /** Loading state */
  isLoading: boolean;
  /** Error state */
  error: Error | null;
  /** Refetch from server */
  refetch: () => Promise<void>;
}
