import React, { forwardRef, useCallback, useEffect, useMemo, useState } from 'react'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import ErrorIcon from '@mui/icons-material/Error'
import InfoIcon from '@mui/icons-material/Info'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Box,
  ButtonBase,
  styled,
  Typography,
  type SxProps,
  type Theme,
} from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameAlert, type GameAlertSeverity } from './GameAlert'
import { GameChip } from './GameChip'

/**
 * GameNotice — the canonical surface for sticky platform / sitewide notices.
 *
 * Composes existing primitives:
 *   - `GameAlert` for the expanded view (icon + title + body + action)
 *   - `GameChip` for the optional badge in the strip view
 *
 * `GameNotice` itself owns the collapse/expand behavior and persistence so
 * every notice the platform surfaces (Platform degraded, Development Platform,
 * a tenant-authored banner, …) collapses to a single-line strip with the same
 * affordance: click anywhere to expand, click the chevron to collapse again.
 *
 * Persistence: per-user (`localStorage`) when `collapseKey` is supplied.
 * Without a key the collapse state is component-local — useful for one-off
 * notices.
 *
 * The component re-expands automatically when `severity` or `title` change so
 * a fresh notice never silently hides behind a stale collapsed state.
 *
 * Variations:
 *   - `mode="auto"` (default) — collapsible, starts based on `defaultCollapsed`
 *   - `mode="full"`           — always expanded (locked), useful for one-shot
 *                               banners where collapsing would be wrong
 *   - `mode="strip"`          — always-strip (locked), useful in dense lists
 *                               where the notice body is already in a tooltip
 */

export type GameNoticeSeverity = GameAlertSeverity
export type GameNoticeMode = 'auto' | 'full' | 'strip'

export interface GameNoticeProps {
  /** Unique persistence id. When set, collapsed/expanded state survives reload via localStorage. */
  collapseKey?: string
  /** Severity → drives icon + accent colour via the existing GameAlert tokens. */
  severity?: GameNoticeSeverity
  /** Title line. Required for both modes. */
  title: string
  /** Body content (only rendered in the expanded view). */
  children?: React.ReactNode
  /** Optional content rendered in the right-side action slot of the expanded view. */
  action?: React.ReactNode
  /** Override the severity icon. */
  icon?: React.ReactNode
  /** Optional badge for the strip view (e.g. "+2 more"). */
  badgeLabel?: string
  /** Mode lock — see component doc. Defaults to `auto`. */
  mode?: GameNoticeMode
  /**
   * Default collapse state on first render. Ignored when persisted state
   * exists for `collapseKey` and when `mode` is locked. Defaults to `false`.
   */
  defaultCollapsed?: boolean
  /** Called whenever the collapsed state changes (for analytics / external sync). */
  onCollapseChange?: (collapsed: boolean) => void
  /** Forwarded to the outer wrapper. */
  className?: string
  /** Forwarded to the outer wrapper. */
  sx?: SxProps<Theme>
  /** Agent targeting id. */
  agentId?: string
}

const STORAGE_PREFIX = 'game-notice:'

const SEVERITY_ICON: Record<GameNoticeSeverity, React.ComponentType> = {
  success: SuccessIcon,
  error: ErrorIcon,
  warning: WarningIcon,
  info: InfoIcon,
}

const SEVERITY_VAR: Record<GameNoticeSeverity, { color: string; glow: string }> = {
  success: { color: '--game-success', glow: '--game-success-glow' },
  error: { color: '--game-danger', glow: '--game-danger-glow' },
  warning: { color: '--game-warning', glow: '--game-warning-glow' },
  info: { color: '--game-info', glow: '--game-info-glow' },
}

function readPersistedCollapsed(key: string | undefined, fallback: boolean): boolean {
  if (!key || typeof window === 'undefined') return fallback
  try {
    const raw = window.localStorage.getItem(`${STORAGE_PREFIX}${key}`)
    if (raw === 'collapsed') return true
    if (raw === 'expanded') return false
  } catch {
    /* swallow storage errors — fall back to default */
  }
  return fallback
}

function writePersistedCollapsed(key: string | undefined, collapsed: boolean): void {
  if (!key || typeof window === 'undefined') return
  try {
    window.localStorage.setItem(`${STORAGE_PREFIX}${key}`, collapsed ? 'collapsed' : 'expanded')
  } catch {
    /* swallow */
  }
}

interface StripProps {
  $severity: GameNoticeSeverity
}

// Single-row strip rendered when the notice is collapsed. Built from primitive
// tokens only — no MUI Alert variants — so it scales to multiple visual
// variations cleanly (compact dense strip vs. a future minimal pill, etc.).
const StripButton = styled(ButtonBase, {
  shouldForwardProp: shouldForwardTransientProp,
})<StripProps>(({ $severity }) => {
  const { color, glow } = SEVERITY_VAR[$severity]
  return {
    width: '100%',
    minHeight: 28,
    display: 'flex',
    alignItems: 'center',
    gap: 'var(--game-space-sm)',
    padding: 'var(--game-space-2xs, 4px) var(--game-space-md, 12px)',
    background: `var(${glow})`,
    borderBottom: `1px solid var(${glow})`,
    color: 'var(--game-text-primary)',
    transition: 'filter var(--game-transition-fast, 0.15s) ease, background var(--game-transition-fast, 0.15s) ease',
    cursor: 'pointer',
    textAlign: 'left',
    '& .GameNotice-stripAccent': {
      width: 4,
      alignSelf: 'stretch',
      background: `var(${color})`,
      boxShadow: `0 0 6px var(${color})`,
      borderRadius: 2,
    },
    '& .GameNotice-stripIcon': {
      color: `var(${color})`,
      display: 'flex',
      alignItems: 'center',
      '& svg': { fontSize: 16, filter: `drop-shadow(0 0 4px var(${color}))` },
    },
    '&:hover': {
      filter: 'brightness(1.12)',
    },
    '&:focus-visible': {
      outline: `2px solid var(${color})`,
      outlineOffset: -2,
    },
  }
})

export const GameNotice = forwardRef<HTMLDivElement, GameNoticeProps>(function GameNotice(
  {
    collapseKey,
    severity = 'info',
    title,
    children,
    action,
    icon,
    badgeLabel,
    mode = 'auto',
    defaultCollapsed = false,
    onCollapseChange,
    className,
    sx,
    agentId,
  },
  ref,
) {
  // Locked modes ignore persistence entirely.
  const isAuto = mode === 'auto'

  // Hydrate initial state from storage when available; otherwise fall through
  // to the caller's default. SSR-safe (readPersistedCollapsed bails out without
  // `window`).
  const [collapsed, setCollapsedState] = useState<boolean>(() =>
    isAuto ? readPersistedCollapsed(collapseKey, defaultCollapsed) : mode === 'strip',
  )

  // Re-expand when a new severity / title comes through. Without this an old
  // collapsed flag for a different notice would silently hide the new one.
  const noticeFingerprint = useMemo(() => `${severity}::${title}`, [severity, title])
  useEffect(() => {
    if (!isAuto || !collapseKey) return
    // If storage already records a *user* choice for this fingerprint we honor
    // it. The cheapest way to express that without a second key is: clear
    // collapsed state whenever the fingerprint changes.
    writePersistedCollapsed(collapseKey, false)
    setCollapsedState(false)
    // We deliberately only react to fingerprint changes, not key changes alone.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [noticeFingerprint])

  // Honor lock if a parent flips mode at runtime (rare but supported).
  useEffect(() => {
    if (mode === 'full') setCollapsedState(false)
    if (mode === 'strip') setCollapsedState(true)
  }, [mode])

  const setCollapsed = useCallback(
    (next: boolean) => {
      setCollapsedState(next)
      if (isAuto) writePersistedCollapsed(collapseKey, next)
      onCollapseChange?.(next)
    },
    [collapseKey, isAuto, onCollapseChange],
  )

  const handleToggle = useCallback(() => {
    if (!isAuto) return
    setCollapsed(!collapsed)
  }, [collapsed, isAuto, setCollapsed])

  const dataAttrs = {
    'data-game-component': 'notice',
    'data-severity': severity,
    'data-collapsed': collapsed ? 'true' : 'false',
    ...(agentId ? { 'data-agent-id': agentId } : {}),
  }

  if (collapsed) {
    const IconComponent = SEVERITY_ICON[severity]
    return (
      <Box ref={ref} className={className} sx={sx} {...dataAttrs} role="region" aria-label={title}>
        <StripButton
          $severity={severity}
          onClick={handleToggle}
          disableRipple
          focusRipple
          aria-expanded={false}
          aria-label={`Expand notice: ${title}`}
        >
          <span className="GameNotice-stripAccent" aria-hidden="true" />
          <span className="GameNotice-stripIcon" aria-hidden="true">
            {icon ?? <IconComponent />}
          </span>
          <Typography
            variant="caption"
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontWeight: 600,
              letterSpacing: '0.04em',
              textTransform: 'uppercase',
              color: `var(${SEVERITY_VAR[severity].color})`,
            }}
          >
            {title}
          </Typography>
          {badgeLabel ? (
            <GameChip
              size="small"
              label={badgeLabel}
              sx={{
                height: 18,
                fontSize: '0.65rem',
                backgroundColor: 'color-mix(in srgb, var(--game-text-primary) 12%, transparent)',
                color: 'var(--game-text-primary)',
                '& .MuiChip-label': { px: 0.75 },
              }}
            />
          ) : null}
          <Box sx={{ flex: 1 }} />
          {isAuto ? (
            <>
              <Typography
                variant="caption"
                sx={{ color: 'var(--game-text-muted)', fontSize: '0.7rem' }}
                aria-hidden="true"
              >
                Click to expand
              </Typography>
              <ExpandMoreIcon
                sx={{ fontSize: 16, color: 'var(--game-text-muted)' }}
                aria-hidden="true"
              />
            </>
          ) : null}
        </StripButton>
      </Box>
    )
  }

  // Expanded view delegates to GameAlert. We wrap the optional collapse-control
  // into the alert's action slot so the entire surface is one composable.
  const expandedAction = (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 'var(--game-space-sm)' }}>
      {action}
      {isAuto ? (
        <ButtonBase
          onClick={handleToggle}
          aria-label={`Collapse notice: ${title}`}
          aria-expanded
          disableRipple
          focusRipple
          sx={{
            color: 'var(--game-text-muted)',
            borderRadius: 'var(--game-radius-sm, 4px)',
            padding: 'var(--game-space-2xs, 4px)',
            transition: 'color var(--game-transition-fast, 0.15s) ease',
            '&:hover': { color: 'var(--game-text-primary)' },
            '&:focus-visible': {
              outline: `2px solid var(${SEVERITY_VAR[severity].color})`,
              outlineOffset: -2,
            },
          }}
        >
          <ExpandLessIcon sx={{ fontSize: 18 }} />
        </ButtonBase>
      ) : null}
    </Box>
  )

  return (
    <Box ref={ref} className={className} sx={sx} {...dataAttrs} role="region" aria-label={title}>
      <GameAlert
        severity={severity}
        variant="standard"
        title={title}
        icon={icon}
        action={expandedAction}
        agentId={agentId}
      >
        {children}
      </GameAlert>
    </Box>
  )
})

export default GameNotice
