import { useEffect, useRef } from 'react'
import SearchIcon from '@mui/icons-material/Search'
import NotificationsIcon from '@mui/icons-material/Notifications'
import CloseIcon from '@mui/icons-material/Close'
import {
  Badge,
  Box,
  Drawer,
  IconButton,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material'

import { useGlobalSearchStore } from '../../stores/globalSearchStore'
import { useUpdatesStore } from '../../stores/updatesStore'
import { useOptionalEcosystem } from '../EcosystemProvider'
import { useNotifications } from '../../contexts/NotificationsContext'
import { useNotices } from '../../hooks/useNotices'
import { useCrossEcosystemUnreadCount } from '../../hooks/useCrossEcosystemNotifications'
import { UpdatesPanel } from '../updates/UpdatesPanel'

/**
 * Mobile-only top bar: the two context actions — Search and Updates — pinned at
 * the top of the content scroll area, matching the universal mobile pattern
 * (search + bell, top-right). Desktop surfaces these in the sidebar instead, so
 * this returns null above the `md` breakpoint.
 *
 * Search opens the command palette (also ⌘K). Updates opens a bottom sheet that
 * renders the same context-aware `UpdatesPanel` (notices + notifications), and
 * carries a badge for what's unacknowledged at the current level. Critical
 * notifications proactively open the sheet, mirroring the desktop sidebar.
 */
const badgeSx = {
  '& .MuiBadge-badge': {
    bgcolor: 'var(--game-warning, #FFD700)',
    color: '#000',
    fontWeight: 600,
    fontSize: '0.62rem',
    height: 16,
    minWidth: 16,
  },
}

function MobileUpdatesSheet() {
  const isOpen = useUpdatesStore((s) => s.isOpen)
  const close = useUpdatesStore((s) => s.close)

  return (
    <Drawer
      anchor="bottom"
      open={isOpen}
      onClose={close}
      PaperProps={{
        sx: {
          height: '80dvh',
          backgroundColor: 'var(--game-surface-medium)',
          borderTopLeftRadius: 'var(--game-radius-lg)',
          borderTopRightRadius: 'var(--game-radius-lg)',
          display: 'flex',
          flexDirection: 'column',
        },
      }}
    >
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          px: 1.5,
          py: 1,
          borderBottom: '1px solid var(--game-border-subtle)',
        }}
      >
        <Typography sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}>Updates</Typography>
        <IconButton onClick={close} aria-label="Close updates" sx={{ color: 'var(--game-text-muted)' }}>
          <CloseIcon />
        </IconButton>
      </Box>
      <Box sx={{ flex: 1, minHeight: 0, overflowY: 'auto' }}>
        <UpdatesPanel onClose={close} />
      </Box>
    </Drawer>
  )
}

export function MobileTopBar() {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const ecosystem = useOptionalEcosystem()
  const isPlatform = !ecosystem

  // Badge = unacknowledged notices + unread notifications at the current level
  // (kept consistent with UpdatesPanel's level logic).
  const { activeCount: noticeCount } = useNotices({
    ecosystemId: ecosystem ? ecosystem.id : null,
    refetchInterval: 60_000,
  })
  const { unreadCount: ecoUnread, criticalEventTick } = useNotifications()
  const { data: crossCount } = useCrossEcosystemUnreadCount({}, isPlatform)
  const notifUnread = isPlatform ? crossCount?.total ?? 0 : ecoUnread
  const badge = noticeCount + notifUnread

  // Critical notifications proactively surface the sheet (mirrors the desktop
  // sidebar's critical auto-open). Skips the initial mount.
  const firstTick = useRef<number | null>(null)
  useEffect(() => {
    if (firstTick.current === null) {
      firstTick.current = criticalEventTick
      return
    }
    if (criticalEventTick > firstTick.current) {
      firstTick.current = criticalEventTick
      useUpdatesStore.getState().open()
    }
  }, [criticalEventTick])

  if (!isMobile) return null

  return (
    <>
      <Box
        sx={{
          position: 'sticky',
          top: 0,
          zIndex: theme.zIndex.appBar,
          display: 'flex',
          alignItems: 'center',
          gap: 0.5,
          px: 1,
          minHeight: 48,
          backgroundColor: 'var(--game-surface-dark)',
          borderBottom: '1px solid var(--game-border-subtle)',
          backdropFilter: 'blur(var(--game-blur-subtle, 8px))',
        }}
      >
        <Typography
          sx={{
            flex: 1,
            fontSize: '0.72rem',
            textTransform: 'uppercase',
            letterSpacing: '0.06em',
            color: 'var(--game-text-muted)',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {isPlatform ? 'Platform' : ecosystem?.name ?? ecosystem?.slug}
        </Typography>

        <IconButton
          aria-label="Search"
          onClick={() => useGlobalSearchStore.getState().open()}
          sx={{ color: 'var(--game-text-secondary)' }}
        >
          <SearchIcon />
        </IconButton>

        <IconButton
          aria-label="Updates"
          onClick={() => useUpdatesStore.getState().open()}
          sx={{ color: 'var(--game-text-secondary)' }}
        >
          <Badge badgeContent={badge} max={99} sx={badgeSx}>
            <NotificationsIcon />
          </Badge>
        </IconButton>
      </Box>

      <MobileUpdatesSheet />
    </>
  )
}

export default MobileTopBar
