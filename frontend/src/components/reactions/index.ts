
/**
 * Reactions Component System
 *
 * A comprehensive, reusable reaction system with:
 * - Dynamic reaction types from API
 * - Game-themed UI with delight animations
 * - Polymorphic support for any entity type
 * - Celebration effects on interaction
 */

export { default as ReactionPicker } from './ReactionPicker';
export { default as ReactionButton } from './ReactionButton';
export { default as ReactionDisplay } from './ReactionDisplay';
export { default as ReactionPanel } from './ReactionPanel';
export { useReactions } from './useReactions';
export { useReactionTypes, getReactionIcon, getReactionLabel } from './useReactionTypes';

// Types
export type {
  ReactionPickerProps,
  ReactionButtonProps,
  ReactionDisplayProps,
  ReactionPanelProps,
  UseReactionsOptions,
  UseReactionsResult,
} from './types';
