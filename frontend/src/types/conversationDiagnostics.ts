
/**
 * Conversation Diagnostics Types
 *
 * Types for the conversation diagnostic analysis system.
 * Used by the diagnostics dashboard to display issue detection results.
 */

export type IssueSeverity = 'critical' | 'warning' | 'info';

export type IssueCategory =
  | 'tool_loop'
  | 'tool_call_id_missing'
  | 'no_text_output'
  | 'execution_error'
  | 'tool_failure'
  | 'high_latency'
  | 'empty_conversation'
  | 'provider_rate_limited'
  | 'provider_auth'
  | 'provider_timeout'
  | 'tool_surface_mismatch';

export interface DiagnosticIssue {
  severity: IssueSeverity;
  category: IssueCategory;
  message: string;
  details: Record<string, unknown>;
}

export interface ConversationDiagnostic {
  conversation_id: number;
  agent_id: number | null;
  agent_name: string | null;
  conversation_type: string;
  title: string;
  created_at: string | null;
  message_count: number;
  tool_call_count: number;
  unique_tools: string[];
  tool_error_count: number;
  turns_with_tools_only: number;
  max_severity: IssueSeverity | 'none';
  issues: DiagnosticIssue[];
}

export interface DiagnosticSummary {
  total_conversations: number;
  conversations_with_issues: number;
  critical_count: number;
  warning_count: number;
  info_count: number;
  issues_by_category: Record<string, number>;
  issues_by_agent: Record<string, Record<string, number>>;
  top_repeated_tools: Array<[string, number]>;
  date_range: {
    earliest: string | null;
    latest: string | null;
  };
}

export interface DiagnosticReport {
  generated_at: string;
  summary: DiagnosticSummary;
  conversations: ConversationDiagnostic[];
}

// Severity metadata for UI rendering
export const SEVERITY_CONFIG: Record<
  IssueSeverity | 'none',
  { label: string; color: string; icon: string; bgColor: string }
> = {
  critical: {
    label: 'Critical',
    color: '#f44336',
    icon: '🔴',
    bgColor: 'rgba(244, 67, 54, 0.1)',
  },
  warning: {
    label: 'Warning',
    color: '#ff9800',
    icon: '🟠',
    bgColor: 'rgba(255, 152, 0, 0.1)',
  },
  info: {
    label: 'Info',
    color: '#2196f3',
    icon: '🟡',
    bgColor: 'rgba(33, 150, 243, 0.1)',
  },
  none: {
    label: 'Healthy',
    color: '#4caf50',
    icon: '✅',
    bgColor: 'rgba(76, 175, 80, 0.1)',
  },
};

// Category metadata for UI rendering
export const CATEGORY_CONFIG: Record<
  IssueCategory,
  { label: string; description: string; icon: string }
> = {
  tool_loop: {
    label: 'Tool Loop',
    description: 'Agent repeatedly calling the same tool',
    icon: '🔄',
  },
  tool_call_id_missing: {
    label: 'Missing Tool ID',
    description: 'Tool call returned without proper ID',
    icon: '🔗',
  },
  no_text_output: {
    label: 'No Text Output',
    description: 'Agent executed tools but produced no summary',
    icon: '📝',
  },
  execution_error: {
    label: 'Execution Error',
    description: 'Agent encountered an error during execution',
    icon: '❌',
  },
  tool_failure: {
    label: 'Tool Failure',
    description: 'Tool execution failed',
    icon: '🔧',
  },
  high_latency: {
    label: 'High Latency',
    description: 'Response took longer than expected',
    icon: '⏱️',
  },
  empty_conversation: {
    label: 'Empty Conversation',
    description: 'No messages were persisted',
    icon: '📭',
  },
  provider_rate_limited: {
    label: 'Rate Limited',
    description: 'Provider rate limit was hit',
    icon: '🚫',
  },
  provider_auth: {
    label: 'Auth Error',
    description: 'Provider authentication failed',
    icon: '🔐',
  },
  provider_timeout: {
    label: 'Timeout',
    description: 'Provider request timed out',
    icon: '⏰',
  },
  tool_surface_mismatch: {
    label: 'Tool Mismatch',
    description: 'Tool called was not in available tools',
    icon: '⚠️',
  },
};

// Helper to get issue count by severity
export function countBySeverity(
  issues: DiagnosticIssue[]
): Record<IssueSeverity, number> {
  return issues.reduce(
    (acc, issue) => {
      acc[issue.severity] = (acc[issue.severity] || 0) + 1;
      return acc;
    },
    { critical: 0, warning: 0, info: 0 } as Record<IssueSeverity, number>
  );
}

// Helper to calculate health score (0-100)
export function calculateHealthScore(summary: DiagnosticSummary): number {
  if (summary.total_conversations === 0) return 100;

  const healthyCount =
    summary.total_conversations - summary.conversations_with_issues;
  const baseScore = (healthyCount / summary.total_conversations) * 100;

  // Penalize based on severity
  const criticalPenalty = summary.critical_count * 5;
  const warningPenalty = summary.warning_count * 2;

  return Math.max(0, Math.min(100, baseScore - criticalPenalty - warningPenalty));
}

// Helper to get severity badge color for MUI
export function getSeverityColor(
  severity: IssueSeverity | 'none'
): 'error' | 'warning' | 'info' | 'success' {
  switch (severity) {
    case 'critical':
      return 'error';
    case 'warning':
      return 'warning';
    case 'info':
      return 'info';
    default:
      return 'success';
  }
}
