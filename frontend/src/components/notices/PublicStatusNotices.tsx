import React, { useMemo } from 'react'
import CampaignIcon from '@mui/icons-material/Campaign'
import ErrorIcon from '@mui/icons-material/ErrorOutline'
import InfoIcon from '@mui/icons-material/InfoOutlined'
import WarningIcon from '@mui/icons-material/WarningAmber'
import {
  Box,
  Stack,
  Typography
} from '@mui/material'
import type { CapabilityHintsSummary, SitewideNotice } from '../../api'
import { GameAlert, GameButton, GameCard, GameChip } from '../game'
import { useNotices } from '../../hooks/useNotices'

type PublicStatusNoticesScope = 'platform' | 'tenant'

interface PublicStatusNoticesProps {
  ecosystemId?: number | null
  /** platform = /status and other global surfaces; tenant = public ecosystem pages */
  scope?: PublicStatusNoticesScope
  title?: string
  subtitle?: string
  maxVisible?: number
}

function isTenantScopedNotice(notice: SitewideNotice, ecosystemId: number): boolean {
  return notice.ecosystem_id === ecosystemId
}

function filterNoticesForScope(
  notices: SitewideNotice[],
  scope: PublicStatusNoticesScope,
  ecosystemId?: number | null,
): SitewideNotice[] {
  if (scope === 'platform' || ecosystemId == null) {
    return notices
  }
  // Tenant profiles only surface ecosystem-scoped notices. Platform-wide
  // operational warnings belong in global chrome (/status, top banner).
  return notices.filter((notice) => isTenantScopedNotice(notice, ecosystemId))
}

function shouldShowCapabilitySummaryOnTenant(
  summary: CapabilityHintsSummary,
  ecosystemId: number,
): boolean {
  const degradation = summary.degradation
  if (degradation?.active) {
    // Only THIS ecosystem's own degradation is tenant-relevant here. Platform-wide
    // provider degradation already shows in the global banner (PublicLayout) and is
    // suppressed on agent cards (composeAgentCard `platformDegraded`) — repeating it on
    // every tenant profile is the duplicate-notice redundancy the audit flagged (§11).
    if (degradation.scope === 'ecosystem' && degradation.entity_id === ecosystemId) return true
    return false
  }

  if (summary.active && summary.impact_level !== 'none') {
    const hasTenantLoadState = (summary.states || []).some(
      (state) => state.scope === 'ecosystem' && state.entity_id === ecosystemId,
    )
    if (hasTenantLoadState) return true
  }

  return false
}

function resolveCapabilityAlert(summary: CapabilityHintsSummary | null): {
  title: string
  message: string
  severity: 'error' | 'warning'
  hints: string[]
} | null {
  if (!summary) return null

  const degradation = summary.degradation
  if (degradation?.active) {
    return {
      title: degradation.title,
      message: degradation.message,
      severity:
        degradation.provider_budget_active || degradation.status === 'disabled' || degradation.status === 'maintenance'
          ? 'error'
          : 'warning',
      hints: summary.capability_hints || [],
    }
  }

  if (summary.active) {
    return {
      title: summary.display.title,
      message: summary.display.message,
      severity: summary.impact_level === 'hard' ? 'error' : 'warning',
      hints: summary.capability_hints || [],
    }
  }

  return null
}

function getAlertSeverity(severity: string): 'error' | 'warning' | 'info' {
  switch (severity) {
    case 'critical':
    case 'error':
      return 'error'
    case 'warning':
      return 'warning'
    case 'info':
    default:
      return 'info'
  }
}

function getNoticeIcon(severity: string) {
  switch (severity) {
    case 'critical':
    case 'error':
      return <ErrorIcon />
    case 'warning':
      return <WarningIcon />
    case 'info':
    default:
      return <InfoIcon />
  }
}

function NoticeAlert({ notice }: { notice: SitewideNotice }) {
  const handleActionClick = (url: string) => {
    if (url.startsWith('http://') || url.startsWith('https://')) {
      window.open(url, '_blank', 'noopener,noreferrer')
      return
    }
    window.location.href = url
  }

  const actionButtons =
    notice.action_url || notice.action_buttons?.length ? (
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
        {notice.action_url && notice.action_label ? (
          <GameButton
            size="sm"
            variant="secondary"
            onClick={() => handleActionClick(notice.action_url!)}
          >
            {notice.action_label}
          </GameButton>
        ) : null}
        {notice.action_buttons?.map((button, index) => (
          <GameButton
            key={`${notice.id}-${index}`}
            size="sm"
            variant={button.variant === 'outlined' ? 'secondary' : 'ghost'}
            onClick={() => handleActionClick(button.url)}
          >
            {button.label}
          </GameButton>
        ))}
      </Stack>
    ) : undefined

  return (
    <GameAlert
      severity={getAlertSeverity(notice.severity)}
      icon={getNoticeIcon(notice.severity)}
      title={notice.title}
      action={actionButtons}
    >
      <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
        {notice.message}
      </Typography>
    </GameAlert>
  )
}

export default function PublicStatusNotices({
  ecosystemId,
  scope = 'platform',
  title = 'Live Notices',
  subtitle = 'Platform and ecosystem agents can update this public status stream.',
  maxVisible = 3,
}: PublicStatusNoticesProps) {
  const { notices, capabilitySummary } = useNotices({
    ecosystemId,
    refetchInterval: 60_000,
  })

  const capabilityAlert = useMemo(() => {
    const alert = resolveCapabilityAlert(capabilitySummary)
    if (!alert) return null
    if (scope === 'tenant' && ecosystemId != null) {
      return shouldShowCapabilitySummaryOnTenant(capabilitySummary!, ecosystemId) ? alert : null
    }
    return alert
  }, [capabilitySummary, ecosystemId, scope])

  const visibleNotices = useMemo(() => {
    const scopedNotices = filterNoticesForScope(notices, scope, ecosystemId)
    const sorted = [...scopedNotices].sort((a, b) => {
      if (a.severity === 'critical' && b.severity !== 'critical') return -1
      if (b.severity === 'critical' && a.severity !== 'critical') return 1
      return b.priority - a.priority
    })

    const hideOperationalNotices = Boolean(capabilityAlert)
    const filtered = hideOperationalNotices
      ? sorted.filter((notice) => notice.notice_type !== 'load_state' && notice.notice_type !== 'llm_provider_health')
      : sorted

    return filtered.slice(0, maxVisible)
  }, [capabilityAlert, ecosystemId, maxVisible, notices, scope])

  if (!capabilityAlert && visibleNotices.length === 0) {
    return null
  }

  const scopeLabel =
    scope === 'tenant'
      ? 'Ecosystem scope'
      : ecosystemId == null
        ? 'Platform scope'
        : 'Platform + ecosystem scope'

  return (
    <GameCard
      variant="default"
      size="lg"
      sx={{ p: { xs: 2, sm: 2.5 }, mb: { xs: 2.5, sm: 3 } }}
      data-agent-section="public-status-notices"
    >
      <Stack spacing={1.5}>
        <Stack
          direction={{ xs: 'column', sm: 'row' }}
          spacing={1}
          alignItems={{ xs: 'flex-start', sm: 'center' }}
          justifyContent="space-between"
        >
          <Box>
            <Stack direction="row" spacing={1} alignItems="center">
              <CampaignIcon sx={{ fontSize: 18, color: 'var(--game-primary)' }} />
              <Typography
                variant="subtitle1"
                sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', fontWeight: 700 }}
              >
                {title}
              </Typography>
            </Stack>
            <Typography variant="body2" sx={{ mt: 0.5, color: 'var(--game-text-secondary)' }}>
              {subtitle}
            </Typography>
          </Box>
          <GameChip
            size="small"
            label={scopeLabel}
            sx={{
              border: '1px solid var(--game-border-medium)',
              color: 'var(--game-text-secondary)',
              bgcolor: 'rgba(255, 255, 255, 0.02)',
            }}
          />
        </Stack>

        {capabilityAlert ? (
          <GameAlert
            severity={capabilityAlert.severity}
            icon={capabilityAlert.severity === 'error' ? <ErrorIcon /> : <WarningIcon />}
            title={capabilityAlert.title}
            action={
              capabilityAlert.hints.length ? (
                <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
                  {capabilityAlert.hints.slice(0, 4).map((hint) => (
                    <GameChip
                      key={hint}
                      size="small"
                      label={hint.replace(/_/g, ' ')}
                      sx={{
                        border: '1px solid var(--game-border-medium)',
                        color: 'var(--game-text-secondary)',
                        bgcolor: 'rgba(255, 255, 255, 0.02)',
                      }}
                    />
                  ))}
                </Stack>
              ) : undefined
            }
          >
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
              {capabilityAlert.message}
            </Typography>
          </GameAlert>
        ) : null}

        {visibleNotices.map((notice) => (
          <NoticeAlert key={notice.id} notice={notice} />
        ))}
      </Stack>
    </GameCard>
  )
}
