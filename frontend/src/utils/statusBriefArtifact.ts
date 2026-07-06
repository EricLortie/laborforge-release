import type { CapabilityHintsSummary, SitewideNotice } from '../api'
import type { StatusBriefArtifact } from '../types/artifacts'

type StatusTone = 'default' | 'success' | 'warning' | 'error'

interface StatusBriefMetric {
  label: string
  value: number | string
  tone?: StatusTone
}

interface StatusBriefAction {
  label: string
  url: string
  variant?: 'primary' | 'secondary' | 'text'
}

interface BuildStatusBriefArtifactOptions {
  artifactId: string
  title: string
  scope: 'platform' | 'ecosystem'
  scopeLabel: string
  status: 'ok' | 'warn' | 'fail'
  summary: string
  generatedAt?: string | null
  cacheTtlSeconds?: number | null
  notices?: SitewideNotice[]
  capabilitySummary?: CapabilityHintsSummary | null
  keyMetrics?: StatusBriefMetric[]
  highlights?: string[]
  actions?: StatusBriefAction[]
  awarenessLabel?: string
  description?: string
}

export function buildStatusBriefArtifact({
  artifactId,
  title,
  scope,
  scopeLabel,
  status,
  summary,
  generatedAt,
  cacheTtlSeconds,
  notices = [],
  capabilitySummary,
  keyMetrics = [],
  highlights = [],
  actions = [],
  awarenessLabel,
  description,
}: BuildStatusBriefArtifactOptions): StatusBriefArtifact {
  const visibleNotices = notices.slice(0, 3).map((notice) => ({
    id: notice.id,
    severity: notice.severity,
    title: notice.title,
    message: notice.message,
  }))

  const derivedHighlights = [...highlights]
  if (capabilitySummary?.active) {
    derivedHighlights.unshift(capabilitySummary.degradation?.title || capabilitySummary.display.title)
  }

  const dedupedHighlights = [...new Set(derivedHighlights.filter(Boolean))].slice(0, 4)

  return {
    artifact_id: artifactId,
    display_type: 'status_brief',
    title,
    description,
    data: {
      scope,
      scope_label: scopeLabel,
      status,
      summary,
      generated_at: generatedAt ?? undefined,
      cache_ttl_seconds: cacheTtlSeconds ?? undefined,
      capability_hints: capabilitySummary?.capability_hints?.slice(0, 4) ?? [],
      key_metrics: keyMetrics,
      highlights: dedupedHighlights,
      notices: visibleNotices,
      actions,
      awareness_label: awarenessLabel,
    },
    metadata: {
      source: 'status-brief-builder',
      capability_active: capabilitySummary?.active ?? false,
      impact_level: capabilitySummary?.impact_level ?? 'none',
      notice_count: notices.length,
    },
    priority: status === 'fail' ? 90 : status === 'warn' ? 70 : 50,
  }
}
