import type { GameChipColor } from '../game/GameChip'
import type { GameStatusDotTone } from '../game/GameStatusDot'
/**
 * Activity display metadata
 *
 * Maps the raw `AgentEvent` vocabulary (categories, statuses, event_types) onto
 * GameTheme primitives — chip colors, status-dot tones, and human labels. Kept
 * separate from `types/activity.ts` (pure data shapes) so the type layer carries
 * no dependency on the component layer. Shared by ActivityPage + TraceDrawer.
 */

/** Title-case a snake_case identifier (e.g. `tool_completed` → `Tool Completed`). */
export function humanize(value: string): string {
  return value.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

/**
 * Category → { label, chip color }. Categories come from `AgentEvent.category`
 * (see the model docstring): conversation, task, tool, memory, action, workflow,
 * state, system — plus the degradation/lifecycle signals and the social/content
 * aggregation sources. Unknown categories fall back to a neutral chip.
 */
export const ACTIVITY_CATEGORY_META: Record<string, { label: string; color: GameChipColor }> = {
  conversation: { label: 'Conversation', color: 'primary' },
  message: { label: 'Message', color: 'primary' },
  task: { label: 'Task', color: 'info' },
  tool: { label: 'Tool', color: 'secondary' },
  memory: { label: 'Memory', color: 'success' },
  action: { label: 'Action', color: 'warning' },
  workflow: { label: 'Workflow', color: 'info' },
  state: { label: 'State', color: 'default' },
  system: { label: 'System', color: 'default' },
  degradation: { label: 'Degradation', color: 'danger' },
  lifecycle: { label: 'Lifecycle', color: 'warning' },
  error: { label: 'Error', color: 'danger' },
  social: { label: 'Social', color: 'secondary' },
  content: { label: 'Content', color: 'primary' },
  document: { label: 'Document', color: 'success' },
  summary: { label: 'Summary', color: 'warning' },
  avatar: { label: 'Avatar', color: 'primary' },
}

export function activityCategoryColor(category: string): GameChipColor {
  return ACTIVITY_CATEGORY_META[category]?.color ?? 'default'
}

export function activityCategoryLabel(category: string): string {
  return ACTIVITY_CATEGORY_META[category]?.label ?? humanize(category)
}

/** Curated category options for the filter dropdown (canonical set, deduped). */
export const ACTIVITY_CATEGORY_OPTIONS: { value: string; label: string }[] = [
  'conversation',
  'task',
  'tool',
  'memory',
  'action',
  'workflow',
  'state',
  'system',
  'degradation',
  'lifecycle',
].map((value) => ({ value, label: ACTIVITY_CATEGORY_META[value]?.label ?? humanize(value) }))

/**
 * Status → status-dot tone. `AgentEvent.status` is pending | running | completed
 * | failed (with a few synonyms); maps onto GameBadge/GameStatusDot severities.
 */
const STATUS_TONE: Record<string, GameStatusDotTone> = {
  completed: 'success',
  success: 'success',
  succeeded: 'success',
  failed: 'error',
  error: 'error',
  running: 'info',
  in_progress: 'info',
  pending: 'warning',
  queued: 'warning',
  cancelled: 'neutral',
  skipped: 'neutral',
}

export function activityStatusTone(status?: string | null): GameStatusDotTone {
  if (!status) return 'neutral'
  return STATUS_TONE[status.toLowerCase()] ?? 'neutral'
}

/** Time-window options (→ `since_hours`) for the filter dropdown. */
export const ACTIVITY_WINDOW_OPTIONS: { value: string; label: string }[] = [
  { value: 'all', label: 'All time' },
  { value: '1', label: 'Last hour' },
  { value: '24', label: 'Last 24 hours' },
  { value: '168', label: 'Last 7 days' },
  { value: '720', label: 'Last 30 days' },
]
