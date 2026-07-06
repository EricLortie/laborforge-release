import React from 'react'
import LoginIcon from '@mui/icons-material/Login'
import LogoutIcon from '@mui/icons-material/Logout'
import PersonIcon from '@mui/icons-material/Person'
import {
  Box,
  Button,
  IconButton,
  MenuItem,
  Stack,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { GameMenu } from '../game'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'
import { usePublicSidebarChat } from '../../contexts/PublicSidebarChatContext'
import { PublicAlphaBanner, PUBLIC_ALPHA_BANNER_STORAGE_KEY } from '../landing/PublicAlphaBanner'
import { deriveBannerStatement } from '../landing/platformCopy'
import { usePlatformGuidance } from '../../hooks/usePlatformGuidance'
import { CollapsibleSidebar, useSidebarContext } from '../layout/CollapsibleSidebar'
import { MobileBottomNav, PublicMobileChatLauncher } from '../layout/MobileBottomNav'
import { useSession } from '../SessionManager'
import { useToast } from '../ToastContext'
import { PersistentVoiceBar } from '../voice/PersistentVoiceBar'
import PublicChatWithAgentButton from './PublicChatWithAgentButton'
import { PublicHeartbeatFooter } from './PublicHeartbeatFooter'
import { PublicHeader } from './PublicHeader'
import { usePublicMobileNavItems } from './publicMobileNavItems'
import { PublicMenu } from './PublicNavigationMenu'
import { ReportBugButton } from './ReportBugButton'
import { PublicSessionPageSidebarChatNotice } from './PublicSessionPageSidebarChatNotice'
import { PublicSidebarChatLauncher } from './PublicSidebarChatLauncher'
import { PublicSidebarTextChat } from './PublicSidebarTextChat'
import { isPublicAgentSessionPath } from '../../utils/publicChatRoutes'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { SitewideNoticeBanner } from '../notices'
import {
  inferUIControlEcosystemSlug,
  inferUIControlPageType,
  useUIControl,
  useUIControlCallbacks
} from '../../webmcp/useUIControl'
import { useVoiceSession } from '../../contexts/VoiceSessionContext'
import { useChatFocus } from '../../contexts/ChatFocusContext'

const PUBLIC_MOBILE_DOCK_HEIGHT = '64px'
const PUBLIC_MOBILE_DOCK_INTERACTION_RESERVE = '136px'



export function PublicLayout(props: { toggleTheme?: () => void }) {
  const { toggleTheme } = props
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const location = useLocation()
  const mobileNavItems = usePublicMobileNavItems()

  // Track whether we're on a full-page public chat route so children (like the
  // sidebar footer) can swap their content. We do NOT force the sidebar
  // expanded on these routes — that wasted ~250px of horizontal space the
  // chat surface needs (curator panel + voice visualizer + message body).
  // Hover-peek still lets users open the nav without navigating away.
  const isPublicChatRoute = isPublicAgentSessionPath(location.pathname)

  const showPublicBottomNav =
    isMobile &&
    (location.pathname.startsWith('/discover') || location.pathname.startsWith('/share/') || location.pathname === '/status' || location.pathname === '/stats' || location.pathname === '/dashboard')

  return (
    <PublicLayoutShell
      isMobile={isMobile}
      isPublicChatRoute={isPublicChatRoute}
      showPublicBottomNav={showPublicBottomNav}
      mobileNavItems={mobileNavItems}
      toggleTheme={toggleTheme}
    />
  )
}

function PublicLayoutShell(props: {
  isMobile: boolean
  isPublicChatRoute: boolean
  showPublicBottomNav: boolean
  mobileNavItems: any
  toggleTheme?: () => void
}) {
  const { isMobile, isPublicChatRoute, showPublicBottomNav, mobileNavItems, toggleTheme } = props
  const { state, closeChat, closeLauncher } = usePublicSidebarChat()
  const isSidebarChatOpen = state.isOpen
  const isLauncherOpen = state.launcherOpen
  // Desktop immersive ("podcast / zen") chat collapses the public nav so the
  // conversation owns the surface; mobile composing slides the dock out. Mirrors
  // the authenticated shell (Sidebar + MobileBottomNav) so both behave the same.
  const { isImmersive, isComposing } = useChatFocus()
  const location = useLocation()

  // Full-page public agent chat (main column) and sidebar "chat open" are mutually
  // exclusive. Leaving isOpen/launcher up while navigating (especially from the mobile
  // SwipeableDrawer) can leave a MUI modal backdrop in the stack and block the composer.
  React.useEffect(() => {
    if (isPublicAgentSessionPath(location.pathname)) {
      closeChat()
      closeLauncher()
    }
  }, [location.pathname, closeChat, closeLauncher])
  const useInlinePublicNotices =
    /^\/status(\/|$)/.test(location.pathname) ||
    /^\/dashboard(\/|$)/.test(location.pathname) ||
    location.pathname.startsWith('/discover/ecosystem/')
  const { showToast } = useToast()
  const voiceSession = useVoiceSession()
  const { data: platformGuidance } = usePlatformGuidance()
  const platformBannerStatement = deriveBannerStatement(platformGuidance)

  // The Report-bug button lives INSIDE PublicAlphaBanner while the banner is
  // visible (so the two stay aware of each other). When the banner is
  // dismissed, we render a floating fallback in the top-right slot.
  const [bannerDismissed, setBannerDismissed] = React.useState<boolean>(() => {
    try {
      return localStorage.getItem(PUBLIC_ALPHA_BANNER_STORAGE_KEY) === 'true'
    } catch {
      return false
    }
  })
  React.useEffect(() => {
    const onDismiss = () => setBannerDismissed(true)
    window.addEventListener('public-alpha-banner-dismissed', onDismiss)
    return () => window.removeEventListener('public-alpha-banner-dismissed', onDismiss)
  }, [])

  // Measure the full-width alpha banner so the fixed sidebar can start BELOW it
  // instead of overlapping (and clipping) its centered text. Falls to 0 when the
  // banner is dismissed/hidden. ResizeObserver tracks responsive height changes.
  const bannerRef = React.useRef<HTMLDivElement>(null)
  const [bannerHeight, setBannerHeight] = React.useState(0)
  React.useLayoutEffect(() => {
    const el = bannerRef.current
    if (!el) return
    const update = () => setBannerHeight(el.offsetHeight)
    update()
    const ro = new ResizeObserver(update)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  useUIControl({
    pageType: inferUIControlPageType(location.pathname),
    ecosystemSlug: inferUIControlEcosystemSlug(location.pathname),
    voiceSession: voiceSession.pageStateSummary,
  })

  useUIControlCallbacks({
    onToast: (message, severity) => {
      const normalizedSeverity =
        severity === 'success' || severity === 'error' || severity === 'warning'
          ? severity
          : 'info'
      showToast(message, normalizedSeverity)
    },
    onToggleSidebar: (open) => {
      window.dispatchEvent(new CustomEvent('agent-toggle-sidebar', { detail: { open } }))
    },
    onOpenModal: (type, entityId, entitySlug) => {
      window.dispatchEvent(new CustomEvent('agent-open-modal', {
        detail: { modal_type: type, entity_id: entityId, entity_slug: entitySlug }
      }))
    },
    onCloseModal: () => {
      window.dispatchEvent(new CustomEvent('agent-close-modal'))
    },
  })


  return (
    <Box
      sx={{
        // IMPORTANT: use `height` (not just minHeight) so child % heights work.
        height: '100vh',
        minHeight: '100vh',
        display: 'flex',
        flexDirection: 'column',
        backgroundColor: 'var(--game-surface-dark)',
        backgroundImage: `
          radial-gradient(circle at top center, color-mix(in srgb, var(--game-primary) 14%, transparent) 0%, transparent 42%),
          radial-gradient(circle at 20% 18%, color-mix(in srgb, var(--game-secondary) 10%, transparent) 0%, transparent 32%),
          linear-gradient(180deg, color-mix(in srgb, var(--game-surface-dark) 88%, transparent) 0%, var(--game-surface-dark) 100%)
        `,
        '--lf-public-mobile-dock-height': PUBLIC_MOBILE_DOCK_HEIGHT,
        '--lf-public-mobile-dock-reserve': PUBLIC_MOBILE_DOCK_INTERACTION_RESERVE,
      }}
    >
      {/* Public alpha banner - full width at the very top. Wrapped so we can
          measure its height and offset the fixed sidebar below it. */}
      <Box ref={bannerRef} sx={{ flexShrink: 0 }}>
        <PublicAlphaBanner
          statement={platformBannerStatement}
          fullStatement={platformGuidance}
        />
      </Box>

      {/* Floating fallback Report-issue FAB. Only shown when the alpha banner
          has been dismissed — while the banner is visible, the button lives
          inside the banner's right-edge stack. */}
      {bannerDismissed && (
        <Box
          sx={{
            position: 'fixed',
            bottom: showPublicBottomNav
              ? 'calc(var(--lf-public-mobile-dock-height) + max(0px, var(--safe-area-inset-bottom)) + 12px)'
              : 'calc(max(0px, var(--safe-area-inset-bottom)) + 12px)',
            right: { xs: 12, sm: 16 },
            zIndex: (t) => t.zIndex.appBar + 2,
            pointerEvents: 'auto',
          }}
        >
          <ReportBugButton placement="header" />
        </Box>
      )}

      {/* Mobile header hidden - just showed branding + logout, not useful. May reuse later.
      {isMobile && <PublicHeader showMenuButton={false} toggleTheme={toggleTheme} />}
      */}

      {/* Desktop should match the internal shell: sidebar is fixed; main content is the scroll container. */}
      <Box sx={{ flex: 1, display: 'flex', minHeight: 0, height: '100%', overflow: 'hidden' }}>
        {/* Desktop: default-visible left navigation */}
        {!isMobile && (
          <CollapsibleSidebar
            width={320}
            collapsedWidth={72}
            // Start the fixed sidebar below the full-width alpha banner so it
            // never overlaps/clips the banner's centered text.
            topOffset={bannerHeight}
            // Match internal shell behavior: default collapsed, hover-peek expand.
            defaultCollapsed={true}
            persistState={true}
            storageKey="public-sidebar-collapsed"
            // Treat this as the main sidebar so the app reserves ONLY the collapsed rail width
            // and hover-peek expanded state overlays content (no layout reflow).
            isMainSidebar={true}
            elevation={0}
            // Match internal: expand on hover when collapsed (temporary), and expand on interaction (temporary).
            hoverPeek={!isImmersive}
            autoExpandOnInteraction={!isImmersive}
            forceCollapsed={isImmersive}
            forceExpanded={!isImmersive && (isSidebarChatOpen || isLauncherOpen)}
            disableContentScroll={isSidebarChatOpen}
            // Use the default `positioning="fixed"` so the sidebar stays pinned during scroll.
            sx={{
              borderRight: 1,
              borderColor: 'var(--game-border-subtle)',
              // Set CSS variables for BlockMenu components to pick up game UI styling
              '--sidebar-bg': 'transparent',
              '--sidebar-border': 'var(--game-border-subtle)',
              '--sidebar-text': 'var(--game-text-primary)',
              '--sidebar-text-muted': 'var(--game-text-muted)',
              '--sidebar-badge-bg': 'var(--game-warning)',
              '--sidebar-badge-text': 'var(--game-surface-dark)',
              '--sidebar-warning-bg': 'var(--game-warning)',
              '--sidebar-warning-text': 'var(--game-surface-dark)',
              '--sidebar-item-active-bg': 'color-mix(in srgb, var(--game-primary) 14%, transparent)',
              '--sidebar-item-active-text': 'var(--game-primary)',
              '--sidebar-item-active-border': 'var(--game-primary)',
              '--sidebar-item-hover-bg': 'color-mix(in srgb, var(--game-primary) 20%, transparent)',
            }}
            footer={
              <PublicSidebarFooter
                toggleTheme={toggleTheme}
                // Hide the chat launcher when the user is already inside a chat
                // surface — either the sidebar text chat OR the full-page agent
                // session. The mobile bottom nav swaps in PublicSessionPageSidebarChatNotice
                // for the same reason; matching that here keeps the launcher
                // button from advertising "open chat" while you're chatting.
                hideChatLauncher={isSidebarChatOpen || isPublicChatRoute}
              />
            }
          >
            {isSidebarChatOpen ? (
              <PublicSidebarTextChat />
            ) : isLauncherOpen ? (
              <PublicSidebarChatLauncher />
            ) : (
              <PublicMenu />
            )}
          </CollapsibleSidebar>
        )}

        <Box
          component="main"
          sx={{
            flex: 1,
            minWidth: 0,
            minHeight: 0, // Allow flex to constrain height for child percentage heights
            overflow: 'auto',
            // Reserve space for the fixed mobile bottom nav when present. While
            // composing, the dock slides out, so reclaim that space for the chat.
            pb: showPublicBottomNav && !isComposing
              ? 'calc(var(--lf-public-mobile-dock-reserve) + max(0px, var(--safe-area-inset-bottom)) + var(--superuser-debug-bar-offset, 0px))'
              : 'var(--superuser-debug-bar-offset, 0px)',
            transition: 'padding-bottom 0.28s ease',
            scrollPaddingBottom: showPublicBottomNav
              ? 'calc(var(--lf-public-mobile-dock-reserve) + 24px + max(0px, var(--safe-area-inset-bottom)) + var(--superuser-debug-bar-offset, 0px))'
              : 'var(--superuser-debug-bar-offset, 0px)',
            ...(showPublicBottomNav
              ? {
                  '& button, & [role="button"], & a, & input, & textarea, & [tabindex]:not([tabindex="-1"])': {
                    scrollMarginBottom: 'calc(var(--lf-public-mobile-dock-reserve) + 24px + max(0px, var(--safe-area-inset-bottom)))',
                  },
                }
              : {}),
          }}
        >
          {!useInlinePublicNotices && (
            <SitewideNoticeBanner
              maxVisible={1}
              compact={isMobile}
              ecosystemId={null}
              defaultCollapsed={true}
            />
          )}
          <Outlet />
          <PublicHeartbeatFooter />
        </Box>
      </Box>

      {/* Mobile: fixed bottom nav for /discover (matches internal app pattern) */}
      {showPublicBottomNav && (
        <MobileBottomNav
          items={mobileNavItems}
          includeSpacer={false}
          primaryActionContent={
            isPublicChatRoute ? (
              <PublicSessionPageSidebarChatNotice />
            ) : (
              <PublicMobileChatLauncher onClose={() => {}} />
            )
          }
        />
      )}

      <PersistentVoiceBar
        bottomOffset={
          showPublicBottomNav
            ? 'calc(var(--lf-public-mobile-dock-height) + max(0px, var(--safe-area-inset-bottom)) + 16px)'
            : 24
        }
      />
    </Box>
  )
}

function PublicSidebarFooter(props: { toggleTheme?: () => void; hideChatLauncher?: boolean }) {
  const { hideChatLauncher } = props
  const { collapsed } = useSidebarContext()
  const navigate = useNavigate()
  const { isAuthenticated, user, logout } = useSession()

  const [anchorEl, setAnchorEl] = React.useState<null | HTMLElement>(null)
  const open = Boolean(anchorEl)

  const handleProfileClick = (e: React.MouseEvent<HTMLElement>) => {
    e.stopPropagation()
    if (!isAuthenticated) {
      navigateWithIntent(navigate, '/login')
      return
    }
    setAnchorEl(e.currentTarget)
  }

  const handleClose = () => setAnchorEl(null)

  const handleMyEcosystems = () => {
    handleClose()
    navigateWithIntent(navigate, '/my/ecosystems')
  }

  const handleMyProfile = () => {
    handleClose()
    if (user?.username) {
      navigateWithIntent(navigate, `/discover/user/${user.username}`)
      return
    }
    navigateWithIntent(navigate, '/my/ecosystems')
  }

  const handleLogout = () => {
    handleClose()
    logout()
  }

  return (
    <Box
      sx={{
        p: 1,
        display: 'flex',
        alignItems: 'stretch',
        justifyContent: 'center',
        bgcolor: 'color-mix(in srgb, var(--game-surface-medium) 86%, transparent)',
        borderTop: '1px solid var(--game-border-subtle)',
        // Ensure the launcher never feels clipped in collapsed mode
        '& .MuiIconButton-root': {
          boxShadow: '0 0 18px color-mix(in srgb, var(--game-primary) 14%, transparent)',
        },
      }}
    >
      <Stack spacing={1} sx={{ width: '100%' }}>
        {!hideChatLauncher && <PublicChatWithAgentButton />}

        {/* Profile / auth */}
        {collapsed ? (
          <>
            <IconButton
              onClick={handleProfileClick}
              sx={{
                width: '100%',
                borderRadius: 'var(--game-radius-sm)',
                color: 'var(--game-text-secondary)',
                p: 1,
                border: '1px solid var(--game-border-subtle)',
                backgroundColor: 'color-mix(in srgb, var(--game-surface-medium) 88%, transparent)',
                '&:hover': {
                  bgcolor: 'color-mix(in srgb, var(--game-primary) 10%, transparent)',
                  color: 'var(--game-text-primary)',
                  borderColor: 'var(--game-border-bright)',
                },
              }}
              aria-label={isAuthenticated ? 'Profile menu' : 'Login'}
            >
              {isAuthenticated ? <PersonIcon sx={{ fontSize: 20 }} /> : <LoginIcon sx={{ fontSize: 20 }} />}
            </IconButton>
            <GameMenu
              anchorEl={anchorEl}
              open={open}
              onClose={handleClose}
              anchorOrigin={{ vertical: 'top', horizontal: 'right' }}
              transformOrigin={{ vertical: 'bottom', horizontal: 'left' }}
              PaperProps={{
                sx: {
                  bgcolor: 'color-mix(in srgb, var(--game-surface-medium) 96%, transparent)',
                  color: 'var(--game-text-primary)',
                  border: '1px solid var(--game-border-subtle)',
                  backdropFilter: 'blur(16px)',
                  '& .MuiMenuItem-root:hover': {
                    bgcolor: 'color-mix(in srgb, var(--game-primary) 10%, transparent)',
                  },
                },
              }}
            >
              <MenuItem onClick={handleMyProfile}>
                <Stack direction="row" spacing={1} alignItems="center">
                  <PersonIcon sx={{ fontSize: 16 }} />
                  <Typography variant="body2">My Profile</Typography>
                </Stack>
              </MenuItem>
              <MenuItem onClick={handleMyEcosystems}>
                <Stack direction="row" spacing={1} alignItems="center">
                  <PersonIcon sx={{ fontSize: 16 }} />
                  <Typography variant="body2">My Ecosystems</Typography>
                </Stack>
              </MenuItem>
              <MenuItem onClick={handleLogout}>
                <Stack direction="row" spacing={1} alignItems="center">
                  <LogoutIcon sx={{ fontSize: 16 }} />
                  <Typography variant="body2">Logout</Typography>
                </Stack>
              </MenuItem>
            </GameMenu>
          </>
        ) : (
          <>
            <Button
              variant="outlined"
              fullWidth
              onClick={handleProfileClick}
              startIcon={isAuthenticated ? <PersonIcon /> : <LoginIcon />}
              sx={{
                borderColor: 'var(--game-border-medium)',
                color: 'var(--game-text-primary)',
                textTransform: 'uppercase',
                letterSpacing: '0.08em',
                fontFamily: 'var(--game-font-heading)',
                height: 44,
                justifyContent: 'flex-start',
                px: 2,
                bgcolor: 'color-mix(in srgb, var(--game-surface-light) 72%, transparent)',
                '&:hover': {
                  borderColor: 'var(--game-border-bright)',
                  bgcolor: 'color-mix(in srgb, var(--game-primary) 10%, transparent)',
                },
              }}
            >
              {isAuthenticated ? (user?.email || 'Account') : 'Login'}
            </Button>
            <GameMenu
              anchorEl={anchorEl}
              open={open}
              onClose={handleClose}
              anchorOrigin={{ vertical: 'top', horizontal: 'center' }}
              transformOrigin={{ vertical: 'bottom', horizontal: 'center' }}
              PaperProps={{
                sx: {
                  width: anchorEl?.offsetWidth || 250,
                  bgcolor: 'color-mix(in srgb, var(--game-surface-medium) 96%, transparent)',
                  color: 'var(--game-text-primary)',
                  border: '1px solid var(--game-border-subtle)',
                  backdropFilter: 'blur(16px)',
                  '& .MuiMenuItem-root:hover': {
                    bgcolor: 'color-mix(in srgb, var(--game-primary) 10%, transparent)',
                  },
                },
              }}
            >
              <MenuItem onClick={handleMyProfile}>
                <Stack direction="row" spacing={1} alignItems="center">
                  <PersonIcon sx={{ fontSize: 16 }} />
                  <Typography variant="body2">My Profile</Typography>
                </Stack>
              </MenuItem>
              <MenuItem onClick={handleMyEcosystems}>
                <Stack direction="row" spacing={1} alignItems="center">
                  <PersonIcon sx={{ fontSize: 16 }} />
                  <Typography variant="body2">My Ecosystems</Typography>
                </Stack>
              </MenuItem>
              <MenuItem onClick={handleLogout}>
                <Stack direction="row" spacing={1} alignItems="center">
                  <LogoutIcon sx={{ fontSize: 16 }} />
                  <Typography variant="body2">Logout</Typography>
                </Stack>
              </MenuItem>
            </GameMenu>
          </>
        )}

        {/* Theme toggle has been retired — GameTheme is always-on; preset
            switching happens via GameThemeProvider per ecosystem instead.
            The unused dark/light icons + handler stay imported for the
            sidebar profile menu only. */}
      </Stack>
    </Box>
  )
}


