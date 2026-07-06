import {
  RLHFAnalyticsResponse,
  RLHFExportRequest,
  RLHFFeedbackCreate,
  RLHFFeedbackDetail,
  RLHFFeedbackResponse,
  RLHFTrainingExample,
  RLHFTypesResponse,
  RLHFUserFeedback
} from '../types/rlhf'
import { api } from './index'
/**
 * RLHF Feedback API Client
 *
 * Handles all API calls for RLHF feedback on LLM message responses:
 * - Add/remove feedback
 * - Get feedback for messages
 * - Analytics
 * - Training data export
 */



// =============================================================================
// FEEDBACK TYPES
// =============================================================================

/**
 * Get available RLHF reaction types and issue categories.
 */
export const getRLHFTypes = async (): Promise<RLHFTypesResponse> => {
  const response = await api.get<RLHFTypesResponse>('/api/rlhf/types');
  return response.data;
};

// =============================================================================
// FEEDBACK OPERATIONS
// =============================================================================

/**
 * Add RLHF feedback to a message.
 *
 * @param data - Feedback data including message_id, reaction_type, and optional issue_categories
 */
export const addFeedback = async (
  data: RLHFFeedbackCreate
): Promise<RLHFFeedbackResponse> => {
  const response = await api.post<RLHFFeedbackResponse>('/api/rlhf', data);
  return response.data;
};

/**
 * Remove RLHF feedback from a message.
 *
 * @param messageId - ID of the message to remove feedback from
 */
export const removeFeedback = async (
  messageId: number
): Promise<RLHFFeedbackResponse> => {
  const response = await api.delete<RLHFFeedbackResponse>(
    `/api/rlhf/message/${messageId}`
  );
  return response.data;
};

/**
 * Get all feedback for a message.
 *
 * @param messageId - ID of the message
 */
export const getMessageFeedback = async (
  messageId: number
): Promise<RLHFFeedbackDetail[]> => {
  const response = await api.get<RLHFFeedbackDetail[]>(
    `/api/rlhf/message/${messageId}`
  );
  return response.data;
};

/**
 * Get the current user's feedback on a message.
 *
 * @param messageId - ID of the message
 * @returns User's feedback or null if none
 */
export const getMyFeedback = async (
  messageId: number
): Promise<RLHFUserFeedback | null> => {
  const response = await api.get<RLHFUserFeedback | null>(
    `/api/rlhf/message/${messageId}/mine`
  );
  return response.data;
};

// =============================================================================
// ANALYTICS
// =============================================================================

/**
 * Get aggregated RLHF feedback analytics.
 *
 * @param startDate - Optional start date filter (ISO string)
 * @param endDate - Optional end date filter (ISO string)
 */
export const getAnalytics = async (
  startDate?: string,
  endDate?: string
): Promise<RLHFAnalyticsResponse> => {
  const params = new URLSearchParams();
  if (startDate) params.append('start_date', startDate);
  if (endDate) params.append('end_date', endDate);

  const queryString = params.toString();
  const url = queryString ? `/api/rlhf/analytics?${queryString}` : '/api/rlhf/analytics';

  const response = await api.get<RLHFAnalyticsResponse>(url);
  return response.data;
};

// =============================================================================
// EXPORT (SUPERUSER ONLY)
// =============================================================================

/**
 * Export RLHF feedback data for model training.
 *
 * Requires superuser access.
 *
 * @param options - Export options
 */
export const exportTrainingData = async (
  options: RLHFExportRequest = {}
): Promise<RLHFTrainingExample[]> => {
  const response = await api.post<RLHFTrainingExample[]>('/api/rlhf/export', options);
  return response.data;
};

// =============================================================================
// CONVENIENCE FUNCTIONS
// =============================================================================

/**
 * Add "helpful" feedback (thumbs up).
 */
export const markHelpful = async (messageId: number): Promise<RLHFFeedbackResponse> => {
  return addFeedback({ message_id: messageId, reaction_type: 'helpful' });
};

/**
 * Add "not helpful" feedback (thumbs down) with optional issue categories.
 */
export const markNotHelpful = async (
  messageId: number,
  issueCategories?: string[],
  feedbackText?: string
): Promise<RLHFFeedbackResponse> => {
  return addFeedback({
    message_id: messageId,
    reaction_type: 'not_helpful',
    issue_categories: issueCategories as any,
    feedback_text: feedbackText,
  });
};

/**
 * Add "accurate" feedback.
 */
export const markAccurate = async (messageId: number): Promise<RLHFFeedbackResponse> => {
  return addFeedback({ message_id: messageId, reaction_type: 'accurate' });
};

/**
 * Add "inaccurate" feedback with optional issue categories.
 */
export const markInaccurate = async (
  messageId: number,
  issueCategories?: string[],
  feedbackText?: string
): Promise<RLHFFeedbackResponse> => {
  return addFeedback({
    message_id: messageId,
    reaction_type: 'inaccurate',
    issue_categories: issueCategories as any,
    feedback_text: feedbackText,
  });
};
