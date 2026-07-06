
// frontend/src/types/streaming.ts
// Normalized streaming event types for tool calling integration

export interface ToolCallState {
  id: string;
  name: string;
  input: unknown;
  status: 'pending' | 'running' | 'completed' | 'error';
  output?: unknown;
  error?: string;
  startedAt?: number;
  endedAt?: number;
  duration?: number;
}

/**
 * Error category enum matching backend ErrorCategory.
 * Used for frontend error classification and UX decisions.
 */
export type StreamErrorCategory =
  | 'network'
  | 'parsing'
  | 'provider'
  | 'validation'
  | 'authentication'
  | 'rate_limit'
  | 'quota_exceeded'
  | 'model_not_found'
  | 'invalid_request'
  | 'timeout'
  | 'unknown';

/**
 * Error type distinguishing system vs agent errors.
 */
export type StreamErrorType = 'system' | 'agent';

/**
 * Enhanced error metadata for better UX handling.
 * Enables auto-retry, inline messages, and user-friendly actions.
 */
export interface StreamErrorMetadata {
  /** Error category for classification */
  category: StreamErrorCategory;
  /** Whether this is a system or agent error */
  error_type: StreamErrorType;
  /** Whether the error can be retried */
  retryable: boolean;
  /** Suggested retry delay in seconds (if retryable) */
  retry_after?: number;
  /** User-friendly action suggestion */
  user_action?: string;
}

/**
 * Session end reason types from backend SessionManager.
 */
export type SessionEndReason =
  | 'resolved'
  | 'user_ended'
  | 'agent_ended'
  | 'timeout'
  | 'max_turns'
  | 'max_duration'
  | 'error'
  | 'transferred'
  | 'policy_violation'
  | 'system_shutdown';

/**
 * Session status types from backend SessionManager.
 */
export type SessionStatus =
  | 'active'
  | 'completed'
  | 'terminated'
  | 'transferred'
  | 'expired'
  | 'paused';

export interface StreamEvent {
  type: 'assistant_message_delta' | 'assistant_tool_calls' | 'tool_result' | 'reasoning' | 'end' | 'error' | 'session_ended';
  conversation_id?: string;
  message_id?: string;
  delta?: string;
  tool_calls?: Array<{ id: string; name: string; arguments: unknown }>;
  result?: {
    tool_call_id: string;
    status: 'running' | 'completed' | 'error';
    output?: unknown;
    error?: string;
    started_at?: string;
    ended_at?: string;
  };
  reasoning?: string;
  error?: string;
  // Enhanced error metadata (present when type === 'error')
  category?: StreamErrorCategory;
  error_type?: StreamErrorType;
  retryable?: boolean;
  retry_after?: number;
  user_action?: string;
  // Session lifecycle fields (present when type === 'session_ended')
  reason?: SessionEndReason;
  message?: string;  // User-friendly message about why session ended
  code?: string;     // Error code like 'SESSION_LIMIT_EXCEEDED'
  session_status?: string;
}

export interface ReasoningState {
  preview?: string;
  full?: string;
  expanded?: boolean;
}
