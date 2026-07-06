import { useMemo } from 'react'
import { Box, IconButton, Tooltip, Typography } from '@mui/material'
import CloseIcon from '@mui/icons-material/Close'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'

import { useOptionalEcosystem } from '../EcosystemProvider'
import { useNotices } from '../../hooks/useNotices'
import { EcosystemGroupedNotifications } from '../notifications/EcosystemGroupedNotifications'
import { SidebarNotificationsList } from '../layout/SidebarNotificationsList'
import type { SitewideNotice } from '../../api'

/**
 * Context-aware "Updates" panel: operational notices + the user's notifications,
 * scoped by level. It composes existing data hooks and list components — no new
 * data plumbing.
 *
 * - **Platform level** (no ecosystem context): platform-wide notices +
 *   `EcosystemGroupedNotifications` (all notifications, grouped by ecosystem).
 * - **Ecosystem level**: platform + ecosystem notices (the `/api/notices`
 *   endpoint returns both in one call) + `SidebarNotificationsList` (that
 *   ecosystem's notifications).
 *
 * Rendered inside the desktop sidebar panel and the mobile Updates sheet — both
 * supply the frame; this is just the content.
 */
export interface UpdatesPanelProps {
  /** Close the containing panel/sheet (forwarded to the notification lists). */
  onClose?: () => void
}

const SEVERITY_COLOR: Record<SitewideNotice['severity'], string> = {
  info: 'var(--game-info, #00aaff)',
  warning: 'var(--game-warning, #ffaa00)',
  error: 'var(--game-danger, #ff3366)',
  critical: 'var(--game-danger, #ff3366)',
}

function NoticeRow({ notice, onDismiss }: { notice: SitewideNotice; onDismiss: (id: number) => void }) {
  const accent = SEVERITY_COLOR[notice.severity] ?? SEVERITY_COLOR.info
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'flex-start',
        gap: 1,
        px: 1.25,
        py: 1,
        borderLeft: `3px solid ${accent}`,
        borderRadius: 'var(--game-radius-sm)',
        backgroundColor: 'var(--game-surface-light)',
        mb: 0.75,
      }}
    >
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
          <Typography sx={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--game-text-primary)' }}>
            {notice.title}
          </Typography>
          {notice.is_platform_wide && (
            <Box
              component="span"
              sx={{
                fontSize: '0.6rem',
                textTransform: 'uppercase',
                letterSpacing: '0.06em',
                px: 0.6,
                py: 0.1,
                borderRadius: 'var(--game-radius-sm)',
                border: '1px solid var(--game-border-medium)',
                color: 'var(--game-text-muted)',
              }}
            >
              Platform
            </Box>
          )}
        </Box>
        <Typography sx={{ fontSize: '0.78rem', color: 'var(--game-text-secondary)', mt: 0.25 }}>
          {notice.message}
        </Typography>
        {notice.action_url && notice.action_label && (
          <Box
            component="a"
            href={notice.action_url}
            sx={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 0.5,
              mt: 0.5,
              fontSize: '0.75rem',
              color: 'var(--game-primary, #00f0ff)',
              textDecoration: 'none',
            }}
          >
            {notice.action_label}
            <OpenInNewIcon sx={{ fontSize: 13 }} />
          </Box>
        )}
      </Box>
      {notice.is_dismissable && (
        <Tooltip title="Dismiss">
          <IconButton
            size="small"
            onClick={() => onDismiss(notice.id)}
            sx={{ color: 'var(--game-text-muted)', mt: -0.25 }}
            aria-label="Dismiss notice"
          >
            <CloseIcon sx={{ fontSize: 16 }} />
          </IconButton>
        </Tooltip>
      )}
    </Box>
  )
}

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <Typography
      sx={{
        px: 1.25,
        py: 0.75,
        textTransform: 'uppercase',
        letterSpacing: '0.06em',
        fontSize: '0.68rem',
        color: 'var(--game-text-muted)',
      }}
    >
      {children}
    </Typography>
  )
}

export function UpdatesPanel({ onClose }: UpdatesPanelProps) {
  const ecosystem = useOptionalEcosystem()
  const isPlatform = !ecosystem

  // null = platform-only notices; a numeric id = platform + that ecosystem (the
  // endpoint returns both). undefined would auto-detect, but we key off the
  // resolved level explicitly.
  const { notices, dismissNotice } = useNotices({
    ecosystemId: ecosystem ? ecosystem.id : null,
    refetchInterval: 60_000,
  })

  // Platform-wide notices pinned above ecosystem-scoped ones.
  const sortedNotices = useMemo(
    () => [...notices].sort((a, b) => Number(b.is_platform_wide) - Number(a.is_platform_wide)),
    [notices],
  )

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%', overflowY: 'auto' }}>
      {sortedNotices.length > 0 && (
        <Box sx={{ pb: 1 }}>
          <SectionLabel>Notices</SectionLabel>
          <Box sx={{ px: 1 }}>
            {sortedNotices.map((notice) => (
              <NoticeRow key={notice.id} notice={notice} onDismiss={dismissNotice} />
            ))}
          </Box>
        </Box>
      )}

      <Box sx={{ flex: 1, minHeight: 0 }}>
        <SectionLabel>{isPlatform ? 'Notifications · all ecosystems' : 'Notifications'}</SectionLabel>
        {isPlatform ? (
          <EcosystemGroupedNotifications onCloseSidebar={onClose} />
        ) : (
          <SidebarNotificationsList onClose={onClose ?? (() => {})} />
        )}
      </Box>
    </Box>
  )
}

export default UpdatesPanel
