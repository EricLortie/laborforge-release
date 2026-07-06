import React, { forwardRef } from 'react'
import AgentIcon from '@mui/icons-material/Person'
import EcosystemIcon from '@mui/icons-material/Business'
import PlatformIcon from '@mui/icons-material/Hub'
import { Box, Stack, Typography, styled } from '@mui/material'
import {
  GamePanel,
  RecoveryActionInline,
  StatusPill,
  StatusTimeline,
} from '.'
import type { RecoveryActionKey } from './RecoveryActionInline'
import type { StatusPillSeverity } from './StatusPill'
import type { StatusTimelineItem } from './StatusTimeline'
import { shouldForwardTransientProp } from '../../utils/styled'

/**
 * EntityHealthDetail — reusable detail composition for an entity's lifecycle
 * (Phase 6.6).
 *
 * Renders a single canonical health view for an entity at any of the three
 * scopes — platform, ecosystem, agent. The components composed here are the
 * sibling Phase 6.6 primitives; this container is the seam where Phase 6.7
 * drops live data in.
 *
 * Composition (top to bottom):
 * - Header: icon + title + subtitle + canonical ``StatusPill``
 * - Active issues list (free-form children — packs of recovery actions,
 *   issue summaries, integrity-check rows)
 * - Recovery action row: one or more ``RecoveryActionInline`` buttons
 * - Optional timeline of recent state transitions
 *
 * Scope mirrors ``DegradationBanner``'s scope axis (``platform | ecosystem |
 * agent``) — same vocabulary so operators don't have to translate between
 * dashboard surfaces.
 */

// =============================================================================
// TYPES
// =============================================================================

export type EntityHealthScope = 'platform' | 'ecosystem' | 'agent'

export interface EntityHealthIssue {
  /** Stable identifier (e.g. integrity-check id, breaker key) */
  id: string
  /** Human-readable summary — first line of the issue card */
  summary: string
  /** Severity tone for the issue row */
  severity: StatusPillSeverity
  /** Optional longer description */
  detail?: string
  /** Optional recovery action key — renders a button if provided */
  recoveryAction?: RecoveryActionKey
  /** Click handler for the recovery action */
  onRecoveryAction?: () => void | Promise<void>
  /** Loading state on the recovery action */
  recoveryLoading?: boolean
}

export interface EntityHealthDetailProps {
  /** Which scope this detail represents */
  scope: EntityHealthScope
  /** Entity title (e.g. agent display name, ecosystem name, "Platform") */
  title: string
  /** Optional subtitle (e.g. slug, role, region) */
  subtitle?: string
  /** Current overall severity for the entity */
  severity: StatusPillSeverity
  /** Optional label override on the header pill */
  severityLabel?: string
  /**
   * Active issues — degradation events, integrity check failures, open
   * breakers, etc. Each can carry its own recovery action.
   */
  issues?: EntityHealthIssue[]
  /**
   * Top-level recovery actions — actions that apply to the entity as a
   * whole (e.g. "resync catalog", "top up credits") rather than to one
   * specific issue.
   */
  topLevelActions?: Array<{
    action: RecoveryActionKey
    onClick?: () => void | Promise<void>
    label?: string
    loading?: boolean
    disabled?: boolean
  }>
  /** Optional state-transition history */
  timeline?: StatusTimelineItem[]
  /** Custom rendering slot below the issues, above the timeline */
  children?: React.ReactNode
  /** Hide the surrounding game panel chrome — useful when nesting */
  unwrapped?: boolean
  /** Empty-state label when there are no issues */
  emptyIssuesLabel?: string
  /** Additional className */
  className?: string
}

// =============================================================================
// SCOPE CONFIG
// =============================================================================

const scopeConfig: Record<
  EntityHealthScope,
  { icon: React.ComponentType<{ fontSize?: 'inherit' | 'small' | 'medium' | 'large' }>; label: string }
> = {
  platform: { icon: PlatformIcon, label: 'Platform' },
  ecosystem: { icon: EcosystemIcon, label: 'Ecosystem' },
  agent: { icon: AgentIcon, label: 'Agent' },
}

// =============================================================================
// STYLED
// =============================================================================

const HeaderRow = styled(Box)({
  display: 'flex',
  alignItems: 'flex-start',
  justifyContent: 'space-between',
  gap: 'var(--game-space-md)',
  flexWrap: 'wrap',
})

const HeaderLeft = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: 'var(--game-space-sm)',
  minWidth: 0,
  flex: 1,
})

const ScopeIconWrap = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})({
  width: 36,
  height: 36,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  borderRadius: 'var(--game-radius-sm)',
  background: 'var(--game-border-subtle)',
  color: 'var(--game-text-secondary)',
  flexShrink: 0,
  '& svg': { fontSize: 22 },
})

const TitleColumn = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  minWidth: 0,
})

const TitleText = styled(Typography)({
  fontFamily: 'var(--game-font-heading)',
  fontSize: '1.05rem',
  fontWeight: 600,
  color: 'var(--game-text-primary)',
  lineHeight: 1.2,
  textTransform: 'uppercase',
  letterSpacing: '0.04em',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  whiteSpace: 'nowrap',
})

const SubtitleText = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.75rem',
  color: 'var(--game-text-muted)',
  marginTop: 2,
})

const SectionLabel = styled(Typography)({
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.7rem',
  color: 'var(--game-text-muted)',
  textTransform: 'uppercase',
  letterSpacing: '0.08em',
  marginBottom: 'var(--game-space-sm)',
})

const IssueRow = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $color: string }>(({ $color }) => ({
  display: 'flex',
  flexDirection: 'column',
  gap: 'var(--game-space-xs)',
  padding: 'var(--game-space-sm) var(--game-space-md)',
  borderRadius: 'var(--game-radius-sm)',
  background: 'var(--game-surface-light)',
  borderLeft: `3px solid ${$color}`,
}))

const IssueHeader = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: 'var(--game-space-sm)',
  flexWrap: 'wrap',
})

const IssueSummary = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: 'var(--game-space-sm)',
  flex: 1,
  minWidth: 0,
})

const IssueText = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.85rem',
  color: 'var(--game-text-primary)',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
})

const IssueDetail = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.75rem',
  color: 'var(--game-text-secondary)',
})

const EmptyIssues = styled(Box)({
  padding: 'var(--game-space-md)',
  textAlign: 'center',
  color: 'var(--game-text-muted)',
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.8rem',
  fontStyle: 'italic',
  border: '1px dashed var(--game-border-subtle)',
  borderRadius: 'var(--game-radius-sm)',
})

// =============================================================================
// UTILITIES
// =============================================================================

function severityToColorVar(severity: StatusPillSeverity): string {
  switch (severity) {
    case 'healthy':
      return 'var(--game-success)'
    case 'degraded':
      return 'var(--game-degraded)'
    case 'blocked':
      return 'var(--game-danger)'
    case 'disabled':
      return 'var(--game-disabled)'
    case 'unknown':
    default:
      return 'var(--game-unknown)'
  }
}

// =============================================================================
// COMPONENT
// =============================================================================

export const EntityHealthDetail = forwardRef<HTMLDivElement, EntityHealthDetailProps>(
  function EntityHealthDetail(
    {
      scope,
      title,
      subtitle,
      severity,
      severityLabel,
      issues,
      topLevelActions,
      timeline,
      children,
      unwrapped = false,
      emptyIssuesLabel = 'No active issues',
      className,
    },
    ref,
  ) {
    const ScopeIcon = scopeConfig[scope].icon
    const hasIssues = !!issues && issues.length > 0
    const hasActions = !!topLevelActions && topLevelActions.length > 0
    const hasTimeline = !!timeline && timeline.length > 0

    const dataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'entity-health-detail',
      'data-scope': scope,
      'data-severity': severity,
    }

    const body = (
      <Stack spacing={2} sx={{ width: '100%' }}>
        <HeaderRow>
          <HeaderLeft>
            <ScopeIconWrap>
              <ScopeIcon />
            </ScopeIconWrap>
            <TitleColumn>
              <TitleText>{title}</TitleText>
              {subtitle && <SubtitleText>{subtitle}</SubtitleText>}
            </TitleColumn>
          </HeaderLeft>
          <StatusPill severity={severity} label={severityLabel} size="md" variant="soft" />
        </HeaderRow>

        <Box>
          <SectionLabel>Active issues</SectionLabel>
          {hasIssues ? (
            <Stack spacing={1}>
              {issues!.map((issue) => (
                <IssueRow key={issue.id} $color={severityToColorVar(issue.severity)}>
                  <IssueHeader>
                    <IssueSummary>
                      <StatusPill
                        severity={issue.severity}
                        size="xs"
                        variant="soft"
                        hideIcon={false}
                        disableTooltip
                      />
                      <IssueText>{issue.summary}</IssueText>
                    </IssueSummary>
                    {issue.recoveryAction && (
                      <RecoveryActionInline
                        action={issue.recoveryAction}
                        onClick={issue.onRecoveryAction}
                        loading={issue.recoveryLoading}
                        size="sm"
                      />
                    )}
                  </IssueHeader>
                  {issue.detail && <IssueDetail>{issue.detail}</IssueDetail>}
                </IssueRow>
              ))}
            </Stack>
          ) : (
            <EmptyIssues>{emptyIssuesLabel}</EmptyIssues>
          )}
        </Box>

        {hasActions && (
          <Box>
            <SectionLabel>Recovery actions</SectionLabel>
            <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
              {topLevelActions!.map((a, idx) => (
                <RecoveryActionInline
                  key={`${a.action}-${idx}`}
                  action={a.action}
                  onClick={a.onClick}
                  label={a.label}
                  loading={a.loading}
                  disabled={a.disabled}
                  size="sm"
                />
              ))}
            </Stack>
          </Box>
        )}

        {children}

        {hasTimeline && (
          <Box>
            <SectionLabel>State history</SectionLabel>
            <StatusTimeline items={timeline!} orientation="vertical" size="sm" />
          </Box>
        )}
      </Stack>
    )

    if (unwrapped) {
      return (
        <Box ref={ref} className={className} {...dataAttrs}>
          {body}
        </Box>
      )
    }

    return (
      <GamePanel
        ref={ref}
        className={className}
        variant="default"
        sx={{ p: 'var(--game-space-lg)' }}
        {...dataAttrs}
      >
        {body}
      </GamePanel>
    )
  },
)

export default EntityHealthDetail
