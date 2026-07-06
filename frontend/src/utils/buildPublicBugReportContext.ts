import type { PublicConversationCreateRequest } from '../api'
import {
  captureRecentConsoleErrors,
  newBugReportCorrelationId,
} from './bugReportCapture'

export { installConsoleErrorCapture } from './bugReportCapture'

export interface BuildPublicBugReportContextOptions {
  pagePath: string
  ecosystemSlug?: string
  entityHint?: string
  buildId?: string
  bugReportId?: number
  whatHappened?: string
  expectedBehavior?: string
}

/**
 * Build the payload for POST /api/public/agents/{id}/chat for a bug report.
 */
export function buildPublicBugReportContext(
  opts: BuildPublicBugReportContextOptions
): PublicConversationCreateRequest {
  const userAgent = typeof navigator !== 'undefined' ? navigator.userAgent : ''
  const viewport = typeof window !== 'undefined' ? `${window.innerWidth}x${window.innerHeight}` : ''
  const buildId =
    opts.buildId || ((import.meta as any).env && (import.meta as any).env.VITE_BUILD_ID) || undefined

  const extra: Record<string, unknown> = {
    mode: 'bug_report',
    page_path: opts.pagePath.slice(0, 256),
    ecosystem_slug: opts.ecosystemSlug?.slice(0, 64),
    entity_hint: opts.entityHint?.slice(0, 128),
    build_id: buildId ? String(buildId).slice(0, 64) : undefined,
    user_agent: userAgent.slice(0, 256),
    viewport,
    client_correlation_id: newBugReportCorrelationId(),
    console_errors: captureRecentConsoleErrors(),
  }

  if (opts.bugReportId != null) {
    extra.bug_report_id = opts.bugReportId
  }
  if (opts.whatHappened?.trim()) {
    extra.what_happened = opts.whatHappened.trim().slice(0, 4000)
  }
  if (opts.expectedBehavior?.trim()) {
    extra.expected_behavior = opts.expectedBehavior.trim().slice(0, 2000)
  }

  return {
    source: 'public_bug_report',
    source_component: 'ReportIssueDrawer',
    source_description: 'User submitted a bug report from a public surface.',
    origin: 'user_initiated',
    modality: 'text',
    surface: 'public_bug_report',
    audience: 'public',
    transport: 'http+sse',
    guest_visibility: 'private',
    extra,
    opening: 'assistant_first',
  } as PublicConversationCreateRequest & { opening: 'assistant_first' }
}
