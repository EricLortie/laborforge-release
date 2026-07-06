import React, { useEffect, useState } from 'react'
import AnnouncementIcon from '@mui/icons-material/Announcement'
import CloseIcon from '@mui/icons-material/Close'
import ErrorIcon from '@mui/icons-material/Error'
import FavoriteIcon from '@mui/icons-material/Favorite'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import InfoIcon from '@mui/icons-material/Info'
import MinimizeIcon from '@mui/icons-material/KeyboardArrowUp'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  AlertTitle,
  Box,
  Button,
  Collapse,
  IconButton,
  Link as MuiLink,
  Stack,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import type { SitewideNotice } from '../../api'
import { useNotices } from '../../hooks/useNotices'
import { useOptionalEcosystem } from '../EcosystemProvider'
import { GameChip, GameLearnMoreLink } from '../game'
import { ABOUT_PROJECT_URL } from '../../constants/aboutProject'

/**
 * Where the "Donate" CTA on a money-reason degradation banner should point.
 *
 * - An ECOSYSTEM-scoped budget degradation routes to that ecosystem's own
 *   public donation page (its pool is what needs refilling).
 * - Anything else (platform-scope, or no resolvable slug) routes to the
 *   platform donation page — refilling the platform pool, which is what serves
 *   the platform's own ecosystems.
 */
export function donateHrefForDegradation(scope?: string, ecosystemSlug?: string | null): string {
  if (scope === 'ecosystem' && ecosystemSlug) {
    return `/discover/${ecosystemSlug}/insert-tokens`
  }
  return '/insert-tokens-to-continue'
}
/**
 * SitewideNoticeBanner Component
 * 
 * Displays sitewide notices as a prominent banner at the top of the application.
 * Supports multiple severity levels with distinct styling.
 * 
 * Features:
 * - Dismissable notices with persistence
 * - Priority-based ordering
 * - Action buttons and links
 * - Responsive design for mobile
 * - Accessibility support
 */

interface SitewideNoticeBannerProps {
  /** Maximum number of notices to show at once */
  maxVisible?: number
  /** Whether to show in compact mode */
  compact?: boolean
  /** Custom class name */
  className?: string
  /** Optional explicit ecosystem scope. Use null for platform/public only. */
  ecosystemId?: number | null
  /** Render synthesized degradation summary banner from capability API. */
  showDegradationSummary?: boolean
  /**
   * When true, the banner strip renders collapsed by default as a single-line
   * summary. User can click to expand to the full stack of notices. Collapsed
   * state is remembered in sessionStorage. Intended for public/discover pages
   * where the stacked banners would eat above-the-fold space on every route.
   */
  defaultCollapsed?: boolean
}

const COLLAPSED_STATE_KEY = 'sitewide-notice-banner-expanded'

function readCollapsedState(defaultCollapsed: boolean): boolean {
  if (typeof window === 'undefined') return defaultCollapsed
  try {
    const raw = sessionStorage.getItem(COLLAPSED_STATE_KEY)
    if (raw === 'collapsed') return true
    if (raw === 'expanded') return false
  } catch {}
  return defaultCollapsed
}

function writeCollapsedState(collapsed: boolean) {
  if (typeof window === 'undefined') return
  try {
    sessionStorage.setItem(COLLAPSED_STATE_KEY, collapsed ? 'collapsed' : 'expanded')
  } catch {}
}

/**
 * Get the icon for a severity level
 */
function getSeverityIcon(severity: string): React.ReactNode {
  switch (severity) {
    case 'critical':
      return <ErrorIcon />
    case 'error':
      return <ErrorIcon />
    case 'warning':
      return <WarningIcon />
    case 'info':
    default:
      return <InfoIcon />
  }
}

/**
 * Get MUI alert severity from notice severity
 */
function getAlertSeverity(severity: string): 'error' | 'warning' | 'info' | 'success' {
  switch (severity) {
    case 'critical':
      return 'error'
    case 'error':
      return 'error'
    case 'warning':
      return 'warning'
    case 'info':
    default:
      return 'info'
  }
}

function getGameBannerStyles(kind: 'error' | 'warning' | 'info') {
  if (kind === 'error') {
    return {
      borderColor: 'color-mix(in srgb, var(--game-danger) 28%, var(--game-border-subtle))',
      backgroundColor: 'color-mix(in srgb, var(--game-danger) 10%, var(--game-surface-medium))',
      iconColor: 'var(--game-error)',
    }
  }
  if (kind === 'warning') {
    return {
      borderColor: 'color-mix(in srgb, var(--game-warning) 22%, var(--game-border-subtle))',
      backgroundColor: 'color-mix(in srgb, var(--game-warning) 8%, var(--game-surface-medium))',
      iconColor: 'var(--game-warning)',
    }
  }
  return {
    borderColor: 'color-mix(in srgb, var(--game-primary) 18%, var(--game-border-subtle))',
    backgroundColor: 'color-mix(in srgb, var(--game-primary) 7%, var(--game-surface-medium))',
    iconColor: 'var(--game-primary)',
  }
}

/**
 * Individual notice item component
 */
interface NoticeItemProps {
  notice: SitewideNotice
  onDismiss: (id: number, notice: SitewideNotice) => void
  compact?: boolean
}

const NoticeItem: React.FC<NoticeItemProps> = ({ notice, onDismiss, compact }) => {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'))
  const bannerStyles = getGameBannerStyles(getAlertSeverity(notice.severity) === 'error' ? 'error' : getAlertSeverity(notice.severity) === 'warning' ? 'warning' : 'info')

  const handleDismiss = () => {
    // Allow dismissing for dismissable notices or non-critical notices
    if (notice.is_dismissable || notice.severity !== 'critical') {
      onDismiss(notice.id, notice)
    }
  }

  const handleActionClick = (url: string) => {
    if (url.startsWith('http://') || url.startsWith('https://')) {
      window.open(url, '_blank', 'noopener,noreferrer')
    } else {
      window.location.href = url
    }
  }

  return (
    <Alert
      severity={getAlertSeverity(notice.severity)}
      icon={getSeverityIcon(notice.severity)}
      sx={{
        width: '100%',
        borderRadius: 0,
        bgcolor: bannerStyles.backgroundColor,
        borderBottom: '1px solid',
        borderColor: bannerStyles.borderColor,
        color: 'var(--game-text-primary)',
        '& .MuiAlert-message': {
          width: '100%',
          py: compact ? 0.5 : 1
        },
        '& .MuiAlert-action': {
          pt: compact ? 0 : 0.5
        },
        '& .MuiAlert-icon': {
          color: bannerStyles.iconColor,
        },
      }}
      action={
        // Allow dismissing for dismissable notices OR non-critical notices (session-only)
        (notice.is_dismissable || notice.severity !== 'critical') ? (
          <IconButton
            aria-label={notice.is_dismissable ? "dismiss notice" : "hide for this session"}
            color="inherit"
            size="small"
            onClick={handleDismiss}
            title={notice.is_dismissable ? "Dismiss notice" : "Hide for this session"}
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        ) : undefined
      }
    >
      <Box sx={{ width: '100%' }}>
        {!compact && (
          <AlertTitle sx={{ fontWeight: 600, mb: 0.5 }}>
            {notice.title}
          </AlertTitle>
        )}
        
        <Typography 
          variant={compact ? 'body2' : 'body1'} 
          component="div"
          sx={{ 
            display: 'flex',
            alignItems: compact ? 'center' : 'flex-start',
            gap: 1,
            flexWrap: 'wrap'
          }}
        >
          {compact && <strong>{notice.title}</strong>}
          {compact && ' — '}
          {notice.message}
        </Typography>

        {/* Action buttons */}
        {(notice.action_url || (notice.action_buttons && notice.action_buttons.length > 0)) && (
          <Stack 
            direction={isMobile ? 'column' : 'row'} 
            spacing={1} 
            sx={{ mt: 1.5 }}
          >
            {notice.action_url && notice.action_label && (
              <Button
                variant="contained"
                size="small"
                onClick={() => handleActionClick(notice.action_url!)}
                sx={{
                  bgcolor: 'color-mix(in srgb, var(--game-primary) 10%, transparent)',
                  color: 'var(--game-text-primary)',
                  border: '1px solid color-mix(in srgb, var(--game-primary) 26%, var(--game-border-medium))',
                  '&:hover': {
                    bgcolor: 'color-mix(in srgb, var(--game-primary) 16%, transparent)',
                  }
                }}
              >
                {notice.action_label}
              </Button>
            )}
            
            {notice.action_buttons?.map((btn, idx) => (
              <Button
                key={idx}
                variant={btn.variant === 'outlined' ? 'outlined' : 'text'}
                size="small"
                onClick={() => handleActionClick(btn.url)}
                sx={{
                  color: 'var(--game-text-secondary)',
                  borderColor: 'var(--game-border-medium)',
                  '&:hover': {
                    borderColor: 'var(--game-border-bright)',
                    bgcolor: 'color-mix(in srgb, var(--game-primary) 8%, transparent)',
                  },
                }}
              >
                {btn.label}
              </Button>
            ))}
          </Stack>
        )}
        
        {/* Platform-wide indicator */}
        {notice.is_platform_wide && !compact && (
          <Typography 
            variant="caption" 
            sx={{ 
              display: 'block', 
              mt: 1, 
              opacity: 0.8,
              color: 'var(--game-text-muted)',
              fontStyle: 'italic'
            }}
          >
            <AnnouncementIcon sx={{ fontSize: 12, mr: 0.5, verticalAlign: 'middle' }} />
            Platform-wide notice
          </Typography>
        )}
      </Box>
    </Alert>
  )
}

/**
 * Main SitewideNoticeBanner component
 */
// Session storage key for temporarily dismissed notices
const SESSION_DISMISSED_KEY = 'dismissed-notices-session'

const getSessionDismissed = (): number[] => {
  try {
    const stored = sessionStorage.getItem(SESSION_DISMISSED_KEY)
    return stored ? JSON.parse(stored) : []
  } catch {
    return []
  }
}

const setSessionDismissed = (ids: number[]) => {
  try {
    sessionStorage.setItem(SESSION_DISMISSED_KEY, JSON.stringify(ids))
  } catch {
    // Ignore storage errors
  }
}

export const SitewideNoticeBanner: React.FC<SitewideNoticeBannerProps> = ({
  maxVisible = 3,
  compact = false,
  className,
  ecosystemId,
  showDegradationSummary = true,
  defaultCollapsed = false
}) => {
  const { notices, dismissNotice, capabilitySummary } = useNotices({
    refetchInterval: 60000, // Refetch every minute
    ecosystemId
  })
  // Null-safe: undefined on public/platform surfaces with no EcosystemProvider.
  const ecosystem = useOptionalEcosystem()
  const [expanded, setExpanded] = useState(false)
  const [sessionDismissed, setSessionDismissedState] = useState<number[]>(getSessionDismissed)
  const [stripCollapsed, setStripCollapsed] = useState<boolean>(() => readCollapsedState(defaultCollapsed))
  useEffect(() => {
    // If the page changes its collapse preference (e.g. user signs in and moves
    // from public to an authenticated surface) honor the new default unless the
    // user has already made a choice this session.
    if (typeof window === 'undefined') return
    try {
      if (!sessionStorage.getItem(COLLAPSED_STATE_KEY)) {
        setStripCollapsed(defaultCollapsed)
      }
    } catch {}
  }, [defaultCollapsed])
  const handleToggleStrip = () => {
    setStripCollapsed((prev) => {
      const next = !prev
      writeCollapsedState(next)
      return next
    })
  }
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'))
  const degradationSummary = showDegradationSummary ? capabilitySummary?.degradation ?? null : null

  // Filter out session-dismissed notices
  const visibleNotices = notices?.filter(n => !sessionDismissed.includes(n.id)) || []
  const hasPersistedLoadNotice = visibleNotices.some(notice => notice.notice_type === 'load_state')
  const syntheticDegradationBanner = degradationSummary?.active ? degradationSummary : null
  // Degraded for MONEY reasons (provider budget/credits exhausted) → offer a one-
  // click path to refill, pointed at the right pool (platform vs ecosystem).
  const moneyDegradation = !!syntheticDegradationBanner?.provider_budget_active
  const donateHref = donateHrefForDegradation(syntheticDegradationBanner?.scope, ecosystem?.slug)
  const dedupedVisibleNotices = visibleNotices.filter((notice) => {
    if ((syntheticDegradationBanner || capabilitySummary?.active) && notice.notice_type === 'load_state') {
      return false
    }
    if (syntheticDegradationBanner && notice.notice_type === 'llm_provider_health') {
      return false
    }
    return true
  })
  const syntheticLoadBanner = capabilitySummary?.active && !syntheticDegradationBanner && !hasPersistedLoadNotice
    ? capabilitySummary
    : null

  // Don't render anything if no notices or synthetic banners
  if ((!dedupedVisibleNotices || dedupedVisibleNotices.length === 0) && !syntheticLoadBanner && !syntheticDegradationBanner) {
    return null
  }

  // Collapsed strip: a single thin row summarizing active banners. Keeps
  // above-the-fold space on every route without hiding the state entirely.
  if (stripCollapsed) {
    const totalCount =
      (dedupedVisibleNotices?.length || 0) +
      (syntheticDegradationBanner ? 1 : 0) +
      (syntheticLoadBanner ? 1 : 0)
    const stripSeverity: 'error' | 'warning' | 'info' = (() => {
      if (syntheticDegradationBanner) {
        if (
          syntheticDegradationBanner.status === 'maintenance' ||
          syntheticDegradationBanner.status === 'disabled' ||
          syntheticDegradationBanner.provider_budget_active
        ) return 'error'
        return 'warning'
      }
      if (syntheticLoadBanner) {
        return syntheticLoadBanner.impact_level === 'hard' ? 'error' : 'warning'
      }
      const anyCritical = dedupedVisibleNotices.some((n) => n.severity === 'critical' || n.severity === 'error')
      if (anyCritical) return 'error'
      const anyWarning = dedupedVisibleNotices.some((n) => n.severity === 'warning')
      return anyWarning ? 'warning' : 'info'
    })()
    const stripColors = getGameBannerStyles(stripSeverity)
    const stripLabel = syntheticDegradationBanner
      ? syntheticDegradationBanner.title
      : syntheticLoadBanner
        ? syntheticLoadBanner.display.title
        : dedupedVisibleNotices[0]?.title || 'Platform notices'
    const extraCount = totalCount - 1
    return (
      <Box
        className={className}
        role="button"
        tabIndex={0}
        onClick={handleToggleStrip}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            handleToggleStrip()
          }
        }}
        aria-label={`Expand ${totalCount} platform ${totalCount === 1 ? 'notice' : 'notices'}`}
        aria-expanded={false}
        sx={{
          position: 'sticky',
          top: 0,
          zIndex: theme.zIndex.drawer - 1,
          width: '100%',
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          px: 2,
          py: 0.25,
          minHeight: 28,
          cursor: 'pointer',
          userSelect: 'none',
          // Opaque base under the tinted strip color so page content scrolling
          // beneath this sticky bar can't ghost through.
          backgroundColor: 'var(--game-surface-dark)',
          backgroundImage: `linear-gradient(0deg, ${stripColors.backgroundColor}, ${stripColors.backgroundColor})`,
          borderBottom: `1px solid ${stripColors.borderColor}`,
          color: 'var(--game-text-primary)',
          transition: 'filter 0.15s ease',
          '&:hover': { filter: 'brightness(1.15)' },
          '&:focus-visible': {
            outline: `2px solid ${stripColors.iconColor}`,
            outlineOffset: '-2px',
          },
        }}
      >
        {stripSeverity === 'error' ? (
          <ErrorIcon sx={{ fontSize: 16, color: stripColors.iconColor }} />
        ) : stripSeverity === 'warning' ? (
          <WarningIcon sx={{ fontSize: 16, color: stripColors.iconColor }} />
        ) : (
          <InfoIcon sx={{ fontSize: 16, color: stripColors.iconColor }} />
        )}
        <Typography
          variant="caption"
          sx={{
            fontWeight: 600,
            color: stripColors.iconColor,
            letterSpacing: '0.04em',
            textTransform: 'uppercase',
          }}
        >
          {stripLabel}
        </Typography>
        {extraCount > 0 && (
          <GameChip
            size="small"
            label={`+${extraCount}`}
            sx={{
              height: 18,
              fontSize: '0.65rem',
              backgroundColor: 'color-mix(in srgb, var(--game-text-primary) 12%, transparent)',
              color: 'var(--game-text-primary)',
              '& .MuiChip-label': { px: 0.75 },
            }}
          />
        )}
        <Box sx={{ flex: 1 }} />
        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.7rem' }}>
          Click to expand
        </Typography>
        <ExpandMoreIcon sx={{ fontSize: 16, color: 'var(--game-text-muted)' }} />
      </Box>
    )
  }

  // Sort notices by priority (highest first), then by severity
  const sortedNotices = [...dedupedVisibleNotices].sort((a, b) => {
    // Critical always first
    if (a.severity === 'critical' && b.severity !== 'critical') return -1
    if (b.severity === 'critical' && a.severity !== 'critical') return 1
    // Then by priority
    return b.priority - a.priority
  })

  const displayNotices = expanded
    ? sortedNotices
    : sortedNotices.slice(0, maxVisible)

  const hasMore = sortedNotices.length > maxVisible

  const handleDismiss = async (noticeId: number, notice: SitewideNotice) => {
    // For backend-dismissable notices, call the API
    if (notice.is_dismissable) {
      try {
        await dismissNotice(noticeId)
      } catch (error) {
        console.error('Failed to dismiss notice:', error)
      }
    } else if (notice.severity !== 'critical') {
      // For non-critical, non-dismissable notices, dismiss for this session only
      const newDismissed = [...sessionDismissed, noticeId]
      setSessionDismissed(newDismissed)
      setSessionDismissedState(newDismissed)
    }
    // Critical notices cannot be dismissed
  }

  return (
    <Box
      className={className}
      sx={{
        position: 'sticky',
        top: 0,
        // Keep notices attached to the content pane, not "above" flyout drawers.
        // Drawers (sidebar flyout, settings sidebars) should be able to overlay notices.
        zIndex: theme.zIndex.drawer - 1,
        width: '100%',
        // Opaque base: individual notice alerts use slightly translucent
        // backgrounds (e.g. rgba(...,0.94)); without a solid backing, content
        // scrolling under this sticky banner ghosts through it.
        backgroundColor: 'var(--game-surface-dark)',
        borderBottom: (dedupedVisibleNotices.length > 0 || syntheticLoadBanner || syntheticDegradationBanner)
          ? '1px solid var(--game-border-subtle)'
          : 'none'
      }}
    >
      <IconButton
        size="small"
        onClick={handleToggleStrip}
        aria-label="Collapse platform notices"
        sx={{
          position: 'absolute',
          top: 4,
          right: 4,
          zIndex: 2,
          color: 'var(--game-text-secondary)',
          bgcolor: 'color-mix(in srgb, var(--game-surface-dark) 60%, transparent)',
          backdropFilter: 'blur(4px)',
          '&:hover': {
            color: 'var(--game-text-primary)',
            bgcolor: 'color-mix(in srgb, var(--game-surface-dark) 80%, transparent)',
          },
        }}
      >
        <MinimizeIcon sx={{ fontSize: 16 }} />
      </IconButton>
      <Stack spacing={0}>
        {syntheticDegradationBanner && (
          <Alert
            severity={
              syntheticDegradationBanner.status === 'maintenance' || syntheticDegradationBanner.status === 'disabled'
                ? 'error'
                : syntheticDegradationBanner.provider_budget_active
                  ? 'error'
                  : 'warning'
            }
            icon={
              syntheticDegradationBanner.status === 'maintenance' || syntheticDegradationBanner.status === 'disabled' || syntheticDegradationBanner.provider_budget_active
                ? <ErrorIcon />
                : <WarningIcon />
            }
            sx={{
              width: '100%',
              borderRadius: 0,
              bgcolor:
                syntheticDegradationBanner.status === 'maintenance' || syntheticDegradationBanner.status === 'disabled' || syntheticDegradationBanner.provider_budget_active
                  ? 'rgba(24, 10, 14, 0.94)'
                  : 'rgba(24, 18, 8, 0.94)',
              borderBottom: '1px solid',
              borderColor:
                syntheticDegradationBanner.status === 'maintenance' || syntheticDegradationBanner.status === 'disabled' || syntheticDegradationBanner.provider_budget_active
                  ? 'rgba(255, 107, 107, 0.35)'
                  : 'rgba(255, 193, 7, 0.28)',
              color: 'var(--game-text-primary)',
              '& .MuiAlert-message': {
                width: '100%',
                py: compact ? 0.5 : 1
              },
              '& .MuiAlert-icon': {
                color:
                  syntheticDegradationBanner.status === 'maintenance' || syntheticDegradationBanner.status === 'disabled' || syntheticDegradationBanner.provider_budget_active
                    ? 'var(--game-error)'
                    : 'var(--game-warning)',
              }
            }}
          >
            <Box sx={{ width: '100%' }}>
              {!compact && (
                <AlertTitle sx={{ fontWeight: 600, mb: 0.5 }}>
                  {syntheticDegradationBanner.title}
                </AlertTitle>
              )}
              <Typography variant={compact ? 'body2' : 'body1'} component="div">
                {compact && <strong>{syntheticDegradationBanner.title}</strong>}
                {compact && ' - '}
                {syntheticDegradationBanner.message}
                {' '}
                <GameLearnMoreLink to={ABOUT_PROJECT_URL} agentAction="about-project">
                  Learn more
                </GameLearnMoreLink>
              </Typography>
              {!!syntheticDegradationBanner.blocked_capabilities?.length && (
                <Stack direction="row" spacing={1} sx={{ mt: 1.5, flexWrap: 'wrap' }}>
                  {syntheticDegradationBanner.blocked_capabilities.slice(0, 4).map((capability) => (
                    <GameChip
                      key={capability}
                      size="small"
                      label={capability.replace(/_/g, ' ')}
                      variant="outlined"
                      sx={{
                        borderColor: syntheticDegradationBanner.provider_budget_active ? 'var(--game-error)' : 'var(--game-warning)',
                        color: syntheticDegradationBanner.provider_budget_active ? 'var(--game-error)' : 'var(--game-warning)',
                      }}
                    />
                  ))}
                </Stack>
              )}
              {moneyDegradation && (
                <Stack direction="row" sx={{ mt: 1.5 }}>
                  <Button
                    variant="contained"
                    size="small"
                    startIcon={<FavoriteIcon />}
                    onClick={() => window.location.assign(donateHref)}
                    aria-label="Donate to restore service"
                    sx={{
                      bgcolor: 'color-mix(in srgb, var(--game-primary) 16%, transparent)',
                      color: 'var(--game-text-primary)',
                      border: '1px solid color-mix(in srgb, var(--game-primary) 34%, var(--game-border-medium))',
                      '&:hover': {
                        bgcolor: 'color-mix(in srgb, var(--game-primary) 24%, transparent)',
                      },
                    }}
                  >
                    Donate to restore service
                  </Button>
                </Stack>
              )}
            </Box>
          </Alert>
        )}
        {syntheticLoadBanner && (
          <Alert
            severity={syntheticLoadBanner.impact_level === 'hard' ? 'error' : 'warning'}
            icon={syntheticLoadBanner.impact_level === 'hard' ? <ErrorIcon /> : <WarningIcon />}
            sx={{
              width: '100%',
              borderRadius: 0,
              bgcolor: syntheticLoadBanner.impact_level === 'hard' ? 'rgba(24, 10, 14, 0.94)' : 'rgba(24, 18, 8, 0.94)',
              borderBottom: '1px solid',
              borderColor: syntheticLoadBanner.impact_level === 'hard' ? 'rgba(255, 107, 107, 0.35)' : 'rgba(255, 193, 7, 0.28)',
              color: 'var(--game-text-primary)',
              '& .MuiAlert-message': {
                width: '100%',
                py: compact ? 0.5 : 1
              },
              '& .MuiAlert-icon': {
                color: syntheticLoadBanner.impact_level === 'hard' ? 'var(--game-error)' : 'var(--game-warning)',
              }
            }}
          >
            <Box sx={{ width: '100%' }}>
              {!compact && (
                <AlertTitle sx={{ fontWeight: 600, mb: 0.5 }}>
                  {syntheticLoadBanner.display.title}
                </AlertTitle>
              )}
              <Typography variant={compact ? 'body2' : 'body1'} component="div">
                {compact && <strong>{syntheticLoadBanner.display.title}</strong>}
                {compact && ' - '}
                {syntheticLoadBanner.display.message}
              </Typography>
              {!!syntheticLoadBanner.capability_hints?.length && (
                <Stack direction="row" spacing={1} sx={{ mt: 1.5, flexWrap: 'wrap' }}>
                  {syntheticLoadBanner.capability_hints.slice(0, 4).map((hint) => (
                    <GameChip
                      key={hint}
                      size="small"
                      label={hint.replace(/_/g, ' ')}
                      variant="outlined"
                      sx={{
                        borderColor: 'var(--game-border-medium)',
                        color: 'var(--game-text-secondary)',
                      }}
                    />
                  ))}
                </Stack>
              )}
            </Box>
          </Alert>
        )}
        {displayNotices.map((notice) => (
          <NoticeItem
            key={notice.id}
            notice={notice}
            onDismiss={handleDismiss}
            compact={compact || isMobile}
          />
        ))}
        
        {/* Show more/less button */}
        {hasMore && (
          <Box
            sx={{
              display: 'flex',
              justifyContent: 'center',
              bgcolor: 'action.hover',
              py: 0.5
            }}
          >
            <Button
              size="small"
              color="inherit"
              onClick={() => setExpanded(!expanded)}
              startIcon={expanded ? <ExpandLessIcon /> : <ExpandMoreIcon />}
              sx={{ textTransform: 'none' }}
            >
              {expanded 
                ? 'Show less' 
                : `Show ${sortedNotices.length - maxVisible} more notice${sortedNotices.length - maxVisible > 1 ? 's' : ''}`
              }
            </Button>
          </Box>
        )}
      </Stack>
    </Box>
  )
}

export default SitewideNoticeBanner
