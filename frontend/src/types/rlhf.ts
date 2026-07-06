
/**
 * RLHF Feedback Types
 *
 * TypeScript types for RLHF (Reinforcement Learning from Human Feedback)
 * on LLM message responses.
 */

// ============================================================================
// Reaction Types
// ============================================================================

/**
 * RLHF reaction type slugs.
 */
export type RLHFReactionType = 'helpful' | 'not_helpful' | 'accurate' | 'inaccurate';

/**
 * Check if a reaction type is positive (thumbs up).
 */
export const isPositiveReaction = (type: RLHFReactionType): boolean => {
  return type === 'helpful' || type === 'accurate';
};

/**
 * RLHF reaction type definition.
 */
export interface RLHFReactionTypeInfo {
  slug: RLHFReactionType;
  label: string;
  icon: string;
  is_positive: boolean;
  category: 'quality' | 'accuracy';
}

/**
 * RLHF issue category slugs.
 */
export type RLHFIssueCategory =
  | 'hallucination'
  | 'off_topic'
  | 'harmful'
  | 'verbose'
  | 'incomplete'
  | 'wrong_format'
  | 'outdated'
  | 'confused_context';

/**
 * Issue severity levels.
 */
export type IssueSeverity = 'low' | 'medium' | 'high' | 'critical';

/**
 * RLHF issue category definition.
 */
export interface RLHFIssueCategoryInfo {
  slug: RLHFIssueCategory;
  label: string;
  severity: IssueSeverity;
}

// ============================================================================
// API Types
// ============================================================================

/**
 * Response from GET /api/rlhf/types endpoint.
 */
export interface RLHFTypesResponse {
  reaction_types: RLHFReactionTypeInfo[];
  issue_categories: RLHFIssueCategoryInfo[];
}

/**
 * Request body for POST /api/rlhf endpoint.
 */
export interface RLHFFeedbackCreate {
  message_id: number;
  reaction_type: RLHFReactionType;
  issue_categories?: RLHFIssueCategory[];
  feedback_text?: string;
}

/**
 * Response from feedback operations.
 */
export interface RLHFFeedbackResponse {
  success: boolean;
  reaction_id?: number;
  message_id?: number;
  reaction_type?: RLHFReactionType;
  is_new: boolean;
  is_update: boolean;
  feedback_metadata?: RLHFFeedbackMetadata;
  reaction_counts?: Record<string, number>;
  error?: string;
}

/**
 * Feedback metadata stored in the reaction.
 */
export interface RLHFFeedbackMetadata {
  feedback_version: string;
  issue_categories?: RLHFIssueCategory[];
  issue_severities?: Record<RLHFIssueCategory, IssueSeverity>;
  feedback_text?: string;
  conversation_turn: number;
  model_used?: string;
  provider_used?: string;
}

/**
 * Feedback detail from GET /api/rlhf/message/:id endpoint.
 */
export interface RLHFFeedbackDetail {
  id: number;
  reaction_type: RLHFReactionType;
  is_positive: boolean;
  reactor_type: 'user' | 'agent' | 'remote';
  reactor_id?: number;
  feedback_metadata: RLHFFeedbackMetadata;
  created_at?: string;
}

/**
 * User's own feedback on a message.
 */
export interface RLHFUserFeedback {
  reaction_type: RLHFReactionType;
  is_positive: boolean;
  feedback_metadata: RLHFFeedbackMetadata;
  created_at?: string;
}

/**
 * Analytics response from GET /api/rlhf/analytics endpoint.
 */
export interface RLHFAnalyticsResponse {
  total_feedback: number;
  positive_count: number;
  negative_count: number;
  positive_rate: number;
  issue_distribution: Record<string, number>;
  model_performance: Record<string, { positive: number; negative: number }>;
  feedback_by_date: Record<string, number>;
}

/**
 * Request body for POST /api/rlhf/export endpoint.
 */
export interface RLHFExportRequest {
  start_date?: string;
  end_date?: string;
  include_negative_only?: boolean;
  model_filter?: string;
  limit?: number;
}

/**
 * Training example from export endpoint.
 */
export interface RLHFTrainingExample {
  message_id: number;
  conversation_id: number;
  ecosystem_id: number;
  prompt: string;
  response: string;
  feedback_type: RLHFReactionType;
  is_positive: boolean;
  issue_categories: RLHFIssueCategory[];
  feedback_text?: string;
  model_used?: string;
  provider_used?: string;
  reactor_type: 'user' | 'agent';
  reactor_id?: number;
  created_at?: string;
}

// ============================================================================
// Constants
// ============================================================================

/**
 * All RLHF reaction types.
 */
export const RLHF_REACTION_TYPES: RLHFReactionType[] = [
  'helpful',
  'not_helpful',
  'accurate',
  'inaccurate',
];

/**
 * All RLHF issue categories.
 */
export const RLHF_ISSUE_CATEGORIES: RLHFIssueCategory[] = [
  'hallucination',
  'off_topic',
  'harmful',
  'verbose',
  'incomplete',
  'wrong_format',
  'outdated',
  'confused_context',
];

/**
 * Default reaction type info for display.
 */
export const RLHF_REACTION_TYPE_INFO: Record<RLHFReactionType, RLHFReactionTypeInfo> = {
  helpful: {
    slug: 'helpful',
    label: 'Helpful',
    icon: '\uD83D\uDC4D', // 👍
    is_positive: true,
    category: 'quality',
  },
  not_helpful: {
    slug: 'not_helpful',
    label: 'Not Helpful',
    icon: '\uD83D\uDC4E', // 👎
    is_positive: false,
    category: 'quality',
  },
  accurate: {
    slug: 'accurate',
    label: 'Accurate',
    icon: '\u2705', // ✅
    is_positive: true,
    category: 'accuracy',
  },
  inaccurate: {
    slug: 'inaccurate',
    label: 'Inaccurate',
    icon: '\u274C', // ❌
    is_positive: false,
    category: 'accuracy',
  },
};

/**
 * Issue category info for display.
 */
export const RLHF_ISSUE_CATEGORY_INFO: Record<RLHFIssueCategory, RLHFIssueCategoryInfo> = {
  hallucination: { slug: 'hallucination', label: 'Made up facts', severity: 'high' },
  off_topic: { slug: 'off_topic', label: 'Off topic', severity: 'medium' },
  harmful: { slug: 'harmful', label: 'Harmful content', severity: 'critical' },
  verbose: { slug: 'verbose', label: 'Too verbose', severity: 'low' },
  incomplete: { slug: 'incomplete', label: 'Incomplete', severity: 'medium' },
  wrong_format: { slug: 'wrong_format', label: 'Wrong format', severity: 'low' },
  outdated: { slug: 'outdated', label: 'Outdated info', severity: 'medium' },
  confused_context: { slug: 'confused_context', label: 'Context confusion', severity: 'medium' },
};
