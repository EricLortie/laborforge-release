/**
 * Pure composition logic for public agent cards: profile inference, section ordering,
 * signal line, and engagement deduplication. UI-agnostic — safe to unit test.
 *
 * Other discovery entities (ecosystem, skill, room) can mirror this pattern:
 * `composeEcosystemCard`, etc., reusing `DiscoveryCardComposeContext`.
 */

import { getAccessLevelColor } from '../../common'
import { formatAgentViewerContextLine } from './agentViewerContext'
import { dedupeEngagementFooter } from './shared/dedupeEngagementFooter'
import type { DiscoveryCardComposeContext } from './types'

export type AgentCardProfile = 'platform' | 'operator' | 'creator' | 'community' | 'standard'

/** Blocks inside the scrollable body (below header), after description. */
export type AgentCardBodySection = 'metrics' | 'capabilities' | 'focus' | 'jobs'

/** Which stats appear first in the metrics inset (maps to StatItem[] in the component). */
export type AgentMetricsStatKey = 'tools' | 'capabilities' | 'jobs'

export interface AgentCardComposeAgent {
  id: number
  slug: string
  name: string
  is_platform_agent?: boolean
  is_primary_agent?: boolean
  focus_status?: string
  access_level?: string
  featured?: boolean
  chat_policy?: string
  chat_enabled?: boolean
  can_chat?: boolean
  rate_limited?: boolean
  capabilities?: string[]
  tools?: string[]
  tool_count?: number
  model?: string
  provider?: string
  chat_count?: number
  view_count?: number
  content_authored_count?: number
  job_stack?: Array<{ job_install_id: number; job_display_name: string }>
  scheduled_tasks_enabled_count?: number
  health_status?: 'healthy' | 'degraded' | 'disabled'
  is_ecosystem_member?: boolean
  viewer_ecosystem_membership?: string | null
}

export interface ComposeAgentCardInput extends DiscoveryCardComposeContext {
  agent: AgentCardComposeAgent
  ecosystemCanInteract: boolean
  /**
   * When true, the platform is advertising a site-wide degradation banner.
   * Individual agents are almost certainly flagged `rate_limited` as a
   * downstream effect — so the per-card "Throttled" chip becomes redundant
   * noise. Suppress it and let the platform strip carry the signal.
   */
  platformDegraded?: boolean
  /** Hides membership context when the visitor is not logged in. */
  isAuthenticated?: boolean
}

export interface AgentCardComposition {
  profile: AgentCardProfile
  statusLine: { text: string; tone: 'muted' | 'warning' | 'danger' } | null
  /** One high-signal line: job teaser and/or activity summary */
  signalLine: string | null
  /** Logged-in viewer’s relationship to the agent’s ecosystem (when API provides it). */
  viewerContextLine: string | null
  accessChipLabel: string | null
  showThrottleChip: boolean
  metricsStatOrder: AgentMetricsStatKey[]
  /**
   * When true, include a Jobs count row in the metrics bar.
   * When false, job story is only the job stack block (if present).
   */
  includeJobsInMetricsBar: boolean
  bodySectionOrder: AgentCardBodySection[]
  showCapabilityStrip: boolean
  showEngagementFooter: boolean
  /** Grid mode: show muted metrics placeholder when no stats/runtime line */
  showMetricsPlaceholder: boolean
  metricsEmptyLabel?: string
}

const ACCESS_HIDE = new Set(['inherit', 'public', ''])

function normalizeAccess(raw: string | undefined): string {
  return (raw || '')
    .toLowerCase()
    .trim()
    .replace(/-/g, '_')
}

function inferProfile(agent: AgentCardComposeAgent): AgentCardProfile {
  if (agent.is_platform_agent) {
    return 'platform'
  }
  const jobs = agent.job_stack?.length ?? 0
  const st = agent.scheduled_tasks_enabled_count ?? 0
  const content = agent.content_authored_count ?? 0
  const chats = agent.chat_count ?? 0
  const caps = agent.capabilities?.length ?? 0

  if (jobs > 0 || st > 0) {
    if (content > 0 && content >= chats && content >= (agent.view_count ?? 0)) {
      return 'creator'
    }
    return 'operator'
  }
  if (content > 0 && (content >= chats || caps >= 4)) {
    return 'creator'
  }
  return 'standard'
}

function statusFromAgent(
  agent: AgentCardComposeAgent,
  ecosystemCanInteract: boolean
): AgentCardComposition['statusLine'] {
  const chatPolicy = agent.chat_policy || (agent.chat_enabled === false ? 'disabled' : 'rate_limited')
  const chatEnabled = chatPolicy !== 'disabled' && agent.chat_enabled !== false
  const canChatNow = agent.can_chat !== false
  const showChatPath = chatEnabled && ecosystemCanInteract

  if (agent.health_status === 'disabled') {
    return { text: 'Offline', tone: 'danger' }
  }
  if (agent.health_status === 'degraded') {
    return {
      text: canChatNow ? 'Limited availability' : 'Chat paused',
      tone: 'warning',
    }
  }
  if (showChatPath && !canChatNow) {
    return { text: 'View only', tone: 'muted' }
  }
  return null
}

function engagementSummary(agent: AgentCardComposeAgent): string | null {
  const c = agent.content_authored_count ?? 0
  const h = agent.chat_count ?? 0
  const v = agent.view_count ?? 0
  const parts: string[] = []
  if (c > 0) parts.push(`${c} content`)
  if (h > 0) parts.push(`${h} chats`)
  if (v > 0) parts.push(`${v} views`)
  return parts.length ? parts.join(' · ') : null
}

function jobSignal(agent: AgentCardComposeAgent): string | null {
  const stack = agent.job_stack
  if (!stack?.length) return null
  const n = stack.length
  const preview = stack
    .slice(0, 2)
    .map((j) => j.job_display_name)
    .join(', ')
  const more = n > 2 ? ` +${n - 2} more` : ''
  return `${n} job${n === 1 ? '' : 's'} · ${preview}${more}`
}

function defaultBodyOrder(profile: AgentCardProfile): AgentCardBodySection[] {
  switch (profile) {
    case 'platform':
      return ['focus', 'metrics', 'capabilities', 'jobs']
    case 'operator':
      return ['jobs', 'metrics', 'capabilities', 'focus']
    case 'creator':
      return ['capabilities', 'metrics', 'focus', 'jobs']
    case 'community':
    case 'standard':
    default:
      return ['metrics', 'capabilities', 'focus', 'jobs']
  }
}

function filterBodySections(
  order: AgentCardBodySection[],
  hasMetrics: boolean,
  hasCapsStrip: boolean,
  hasFocus: boolean,
  hasJobs: boolean,
  metricsPlaceholder: boolean
): AgentCardBodySection[] {
  return order.filter((s) => {
    if (s === 'metrics') return hasMetrics || metricsPlaceholder
    if (s === 'capabilities') return hasCapsStrip
    if (s === 'focus') return hasFocus
    if (s === 'jobs') return hasJobs
    return false
  })
}

export function composeAgentCard(input: ComposeAgentCardInput): AgentCardComposition {
  const { agent, compact, surface, layoutMode = 'comfortable', isAuthenticated = false } = input
  const profile = inferProfile(agent)

  const accessKey = normalizeAccess(agent.access_level)
  const accessChipLabel =
    accessKey && !ACCESS_HIDE.has(accessKey)
      ? getAccessLevelColor(agent.access_level).label
      : null

  const statusLine = statusFromAgent(agent, input.ecosystemCanInteract)

  const jobCount = agent.job_stack?.length ?? 0
  const hasJobStack = jobCount > 0
  const toolCount = agent.tool_count ?? agent.tools?.length ?? 0
  const capCount = agent.capabilities?.length ?? 0
  const hasFocus = Boolean(agent.focus_status?.trim())
  const eng = engagementSummary(agent)
  const jobSig = jobSignal(agent)

  const includeJobsInMetricsBar = !hasJobStack

  let metricsStatOrder: AgentMetricsStatKey[] = ['tools', 'capabilities', 'jobs']
  if (profile === 'creator') {
    metricsStatOrder = ['capabilities', 'tools', 'jobs']
  }

  const hasEngagementNumbers =
    (agent.content_authored_count ?? 0) > 0 ||
    (agent.chat_count ?? 0) > 0 ||
    (agent.view_count ?? 0) > 0

  const metaHasVisibleStat =
    toolCount > 0 ||
    capCount > 0 ||
    (includeJobsInMetricsBar && jobCount > 0) ||
    (includeJobsInMetricsBar && (agent.scheduled_tasks_enabled_count ?? 0) > 0)

  const hasRuntimeLine = !compact && Boolean(agent.provider?.trim() || agent.model?.trim())
  const hasMetricsPanel = metaHasVisibleStat || hasRuntimeLine
  const showMetricsPlaceholder = layoutMode === 'grid' && !hasMetricsPanel && !compact
  const metricsEmptyLabel = 'No activity metrics yet'

  const showCapabilityStrip = !compact && capCount > 0

  // One signal line: operator → jobs first; otherwise prefer engagement when strong
  let signalLine: string | null = null
  if (profile === 'operator' && jobSig) {
    signalLine = jobSig
  } else if (eng && (profile === 'creator' || profile === 'standard' || profile === 'platform')) {
    signalLine = eng
  } else if (jobSig) {
    signalLine = jobSig
  } else if (eng) {
    signalLine = eng
  }

  const viewerContextLine = formatAgentViewerContextLine(
    {
      is_ecosystem_member: agent.is_ecosystem_member,
      viewer_ecosystem_membership: agent.viewer_ecosystem_membership,
    },
    isAuthenticated
  )

  const showEngagementFooter = dedupeEngagementFooter({
    compact,
    surface,
    signalLine,
    engagementLine: eng,
    hasEngagementNumbers,
  })

  let bodyOrder = defaultBodyOrder(profile)
  if (profile === 'platform' && !hasFocus) {
    bodyOrder = ['metrics', 'capabilities', 'jobs']
  }

  const bodySectionOrder = filterBodySections(
    bodyOrder,
    hasMetricsPanel,
    showCapabilityStrip,
    hasFocus,
    hasJobStack,
    showMetricsPlaceholder
  )

  return {
    profile,
    statusLine,
    signalLine,
    viewerContextLine,
    accessChipLabel,
    showThrottleChip: Boolean((agent as { rate_limit_depleted?: boolean }).rate_limit_depleted ?? agent.rate_limited) && !input.platformDegraded,
    metricsStatOrder,
    includeJobsInMetricsBar,
    bodySectionOrder,
    showCapabilityStrip,
    showEngagementFooter,
    showMetricsPlaceholder,
    metricsEmptyLabel,
  }
}
