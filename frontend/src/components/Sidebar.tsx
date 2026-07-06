import React, { useEffect, useMemo } from 'react'
import BusinessIcon from '@mui/icons-material/Business'
import LogoutIcon from '@mui/icons-material/Logout'
import PaletteIcon from '@mui/icons-material/Palette'
import PersonIcon from '@mui/icons-material/Person'
import {
  Box,
  Button,
  IconButton,
  MenuItem,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import axios from 'axios'
import { useLocation, useNavigate } from 'react-router-dom'
import { useNotifications } from '../contexts/NotificationsContext'
import { useChatFocus } from '../contexts/ChatFocusContext'
import { useSidebarChat } from '../contexts/SidebarChatContext'
import { useAuthenticatedNav } from '../hooks/useAuthenticatedNav'
import { useBlockMenuState } from '../hooks/useBlockMenuState'
import { useOwnPresence } from '../hooks/useOwnPresence'
import { ownPresence } from '../utils/presence'
import { useEcosystem } from './EcosystemProvider'
import { BlockMenu } from './layout/BlockMenu'
import type { BlockMenuSectionConfig } from './layout/BlockMenu'
import { ChatWithAgentButton } from './layout/ChatWithAgentButton'
import { CollapsibleSidebar, SidebarProvider, useSidebarContext } from './layout/CollapsibleSidebar'
import { ConsoleReturnButton } from './layout/ConsoleReturnButton'
import { ConversationsQuickButton, NotificationQuickButton, SearchQuickButton } from './layout/QuickAccessButtons'
import { SidebarChatLauncher } from './layout/SidebarChatLauncher'
import { SidebarConversationsList } from './layout/SidebarConversationsList'
import { UpdatesPanel } from './updates/UpdatesPanel'
import { SidebarTextChat } from './layout/SidebarTextChat'
import { useSession } from './SessionManager'
import { useToast } from './ToastContext'
import { GameAvatarWithStatusDot, GameChip, GameMenu } from './game'
// frontend/src/components/Sidebar.tsx

// ← all these come from src/api/index.ts

interface SidebarProps {
  toggleTheme: () => void
}

/**
 * Theme toggle button that adapts to sidebar collapsed state
 */
const ThemeToggleButton: React.FC<{ toggleTheme: () => void }> = ({ toggleTheme }) => {
  const theme = useTheme();
  const { collapsed } = useSidebarContext();

  const handleClick = (e: React.MouseEvent) => {
    e.stopPropagation(); // Prevent sidebar auto-expand
    toggleTheme();
  };

  if (collapsed) {
    // Icon-only when collapsed - smaller than chat button
    return (
      <IconButton
        onClick={handleClick}
        aria-label="Toggle theme"
        sx={{
          width: '100%',
          borderRadius: 0,
          color: 'var(--game-text-secondary)',
          p: 1,
          '&:hover': {
            bgcolor: 'var(--game-surface-light)',
            color: 'var(--game-primary)',
          }
        }}
      >
        <PaletteIcon sx={{ fontSize: 20 }} />
      </IconButton>
    );
  }

  // Full button when expanded — kept for ecosystem theme picker placeholder
  return (
    <Button
      variant="outlined"
      fullWidth
      onClick={handleClick}
      sx={{
        borderColor: 'var(--game-border-medium)',
        color: 'var(--game-text-primary)',
        textTransform: 'none',
        height: 44,
        justifyContent: 'flex-start',
        px: 2,
        '&:hover': {
          color: 'var(--game-primary)',
          borderColor: 'var(--game-primary)',
          bgcolor: 'var(--game-surface-light)',
        }
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
        <PaletteIcon sx={{ fontSize: 24 }} />
        <Typography variant="body2" fontWeight={500}>
          Theme
        </Typography>
      </Box>
    </Button>
  );
};

/**
 * User profile button with logout that adapts to sidebar collapsed state
 */
const UserProfileButton: React.FC<{ handleLogout: () => void }> = ({ handleLogout }) => {
  const theme = useTheme();
  const navigate = useNavigate();
  const { collapsed } = useSidebarContext();
  const { user } = useSession();
  const { slug } = useEcosystem();
  const [anchorEl, setAnchorEl] = React.useState<null | HTMLElement>(null);

  // This is the one heartbeat driver for the authenticated shell: it keeps the
  // user's session "online" and surfaces their own status dot. Self-presence is
  // always visible to the user; the label notes whether others can see it.
  const presenceQuery = useOwnPresence({ heartbeat: true });
  const presence = ownPresence(
    presenceQuery.data?.online_state,
    Boolean(user?.privacy_settings?.show_online_status),
  );

  const handleClick = (e: React.MouseEvent<HTMLElement>) => {
    e.stopPropagation();
    setAnchorEl(e.currentTarget);
  };

  const handleClose = () => {
    setAnchorEl(null);
  };

  const handleAccountClick = () => {
    handleClose();
    navigate(`/ecosystem/${slug}/profile`);
  };

  const handleLogoutClick = () => {
    handleClose();
    handleLogout();
  };

  if (collapsed) {
    // Icon-only when collapsed - smaller than chat button
    return (
      <>
        <IconButton
          onClick={handleClick}
          aria-label="Account menu"
          sx={{
            width: '100%',
            borderRadius: 0,
            color: 'text.secondary',
            p: 1,
            '&:hover': {
              bgcolor: 'action.hover',
              color: 'text.primary',
            }
          }}
        >
          <GameAvatarWithStatusDot
            tone={presence?.tone}
            label={presence?.label}
            show={Boolean(presence)}
            size="xs"
          >
            <PersonIcon sx={{ fontSize: 20 }} />
          </GameAvatarWithStatusDot>
        </IconButton>
        <GameMenu
          anchorEl={anchorEl}
          open={Boolean(anchorEl)}
          onClose={handleClose}
          anchorOrigin={{ vertical: 'top', horizontal: 'right' }}
          transformOrigin={{ vertical: 'bottom', horizontal: 'left' }}
        >
          <MenuItem onClick={handleAccountClick}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <PersonIcon sx={{ fontSize: 16 }} />
              <Typography variant="body2">Account</Typography>
            </Box>
          </MenuItem>
          <MenuItem onClick={handleLogoutClick}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <LogoutIcon sx={{ fontSize: 16 }} />
              <Typography variant="body2">Logout</Typography>
            </Box>
          </MenuItem>
        </GameMenu>
      </>
    );
  }

  return (
    <>
      <Button
        variant="outlined"
        fullWidth
        onClick={handleClick}
        sx={{
          borderColor: 'divider',
          color: 'text.primary',
          textTransform: 'none',
          height: 44,
          justifyContent: 'flex-start',
          px: 2,
          '&:hover': {
            borderColor: 'primary.main',
            bgcolor: 'action.hover',
          }
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, width: '100%' }}>
          <GameAvatarWithStatusDot
            tone={presence?.tone}
            label={presence?.label}
            show={Boolean(presence)}
            size="xs"
          >
            <PersonIcon sx={{ color: 'text.secondary', fontSize: 24 }} />
          </GameAvatarWithStatusDot>
          <Box sx={{ flex: 1, textAlign: 'left', minWidth: 0 }}>
            <Typography variant="body2" fontWeight={500} sx={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {user?.email || 'User'}
            </Typography>
          </Box>
        </Box>
      </Button>
      <GameMenu
        anchorEl={anchorEl}
        open={Boolean(anchorEl)}
        onClose={handleClose}
        anchorOrigin={{ vertical: 'top', horizontal: 'center' }}
        transformOrigin={{ vertical: 'bottom', horizontal: 'center' }}
        PaperProps={{
          sx: { width: anchorEl?.offsetWidth || 250 }
        }}
      >
        <MenuItem onClick={handleAccountClick}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <PersonIcon sx={{ fontSize: 16 }} />
            <Typography variant="body2">Account</Typography>
          </Box>
        </MenuItem>
        <MenuItem onClick={handleLogoutClick}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <LogoutIcon sx={{ fontSize: 16 }} />
            <Typography variant="body2">Logout</Typography>
          </Box>
        </MenuItem>
      </GameMenu>
    </>
  );
};

/**
 * Ecosystem switcher that adapts to sidebar collapsed state
 */
const EcosystemSwitcherButton: React.FC = () => {
  const theme = useTheme();
  const navigate = useNavigate();
  const { slug: currentSlug, name: currentName } = useEcosystem();
  const { showToast } = useToast();
  const { collapsed } = useSidebarContext();
  const [ecosystems, setEcosystems] = React.useState<Array<{ id: number; name: string; slug: string; role: string }>>([]);
  const [anchorEl, setAnchorEl] = React.useState<null | HTMLElement>(null);

  React.useEffect(() => {
    const fetchEcosystems = async () => {
      try {
        const res = await axios.get('/api/user/ecosystems');
        setEcosystems(res.data || []);
      } catch (err) {
        showToast('Failed to load ecosystems', 'error');
      }
    };
    fetchEcosystems();
  }, [showToast]);

  const handleClick = (e: React.MouseEvent<HTMLElement>) => {
    e.stopPropagation(); // Prevent sidebar auto-expand
    setAnchorEl(e.currentTarget);
  };

  const handleClose = () => {
    setAnchorEl(null);
  };

  const handleSelectEcosystem = (slug: string) => {
    if (slug !== currentSlug) {
      navigate(`/ecosystem/${slug}/dashboard`, { replace: true });
    }
    handleClose();
  };

  if (collapsed) {
    // Icon-only when collapsed - smaller than chat button
    return (
      <>
        <IconButton
          onClick={handleClick}
          aria-label="Switch ecosystem"
          sx={{
            width: '100%',
            borderRadius: 0,
            color: 'text.secondary',
            p: 1,
            '&:hover': {
              bgcolor: 'action.hover',
              color: 'primary.main',
            }
          }}
        >
          <BusinessIcon sx={{ fontSize: 20 }} />
        </IconButton>
        <GameMenu
          anchorEl={anchorEl}
          open={Boolean(anchorEl)}
          onClose={handleClose}
          anchorOrigin={{ vertical: 'top', horizontal: 'right' }}
          transformOrigin={{ vertical: 'bottom', horizontal: 'left' }}
        >
          {ecosystems.map((ecosystem) => (
            <MenuItem
              key={ecosystem.slug}
              onClick={() => handleSelectEcosystem(ecosystem.slug)}
              selected={ecosystem.slug === currentSlug}
            >
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, width: '100%' }}>
                <BusinessIcon sx={{ fontSize: 16 }} />
                <Typography variant="body2" sx={{ flex: 1 }}>
                  {ecosystem.name}
                </Typography>
                <GameChip 
                  label={ecosystem.role} 
                  size="small" 
                  color={ecosystem.role === 'admin' ? 'primary' : 'default'}
                  sx={{ fontSize: '0.6rem', height: 16 }}
                />
              </Box>
            </MenuItem>
          ))}
        </GameMenu>
      </>
    );
  }

  return (
    <>
      <Button
        variant="outlined"
        fullWidth
        onClick={handleClick}
        sx={{
          borderColor: 'divider',
          color: 'text.primary',
          textTransform: 'none',
          height: 44,
          justifyContent: 'flex-start',
          px: 2,
          mb: 1,
          '&:hover': {
            borderColor: 'primary.main',
            bgcolor: 'action.hover',
          }
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, width: '100%' }}>
          <BusinessIcon sx={{ color: 'primary.main', fontSize: 24 }} />
          <Box sx={{ flex: 1, textAlign: 'left', minWidth: 0 }}>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', fontSize: '0.65rem' }}>
              Current Ecosystem
            </Typography>
            <Typography variant="body2" fontWeight={500} sx={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {currentName}
            </Typography>
          </Box>
        </Box>
      </Button>
      <GameMenu
        anchorEl={anchorEl}
        open={Boolean(anchorEl)}
        onClose={handleClose}
        anchorOrigin={{ vertical: 'top', horizontal: 'center' }}
        transformOrigin={{ vertical: 'bottom', horizontal: 'center' }}
        PaperProps={{
          sx: { width: anchorEl?.offsetWidth || 250 }
        }}
      >
        {ecosystems.map((ecosystem) => (
          <MenuItem
            key={ecosystem.slug}
            onClick={() => handleSelectEcosystem(ecosystem.slug)}
            selected={ecosystem.slug === currentSlug}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, width: '100%' }}>
              <BusinessIcon sx={{ fontSize: 16 }} />
              <Typography variant="body2" sx={{ flex: 1 }}>
                {ecosystem.name}
              </Typography>
              <GameChip 
                label={ecosystem.role} 
                size="small" 
                color={ecosystem.role === 'admin' ? 'primary' : 'default'}
                sx={{ fontSize: '0.6rem', height: 16 }}
              />
            </Box>
          </MenuItem>
        ))}
      </GameMenu>
    </>
  );
};

/**
 * Sidebar menu content that adapts to collapsed state
 */
const SidebarMenuContent: React.FC<{
  menuSections: BlockMenuSectionConfig[];
  menuState: ReturnType<typeof useBlockMenuState>;
}> = ({ menuSections, menuState }) => {
  const { collapsed } = useSidebarContext();

  return (
    <BlockMenu
      sections={menuSections}
      state={menuState}
      width={320}
      elevated={false}
      collapsed={collapsed}
    />
  );
};

// Panel types for sidebar content
type SidebarPanel = 'menu' | 'notifications' | 'messages';

export default function Sidebar({ toggleTheme }: SidebarProps) {
  const theme = useTheme()
  const { logout } = useSession();
  const location = useLocation();
  const { criticalEventTick } = useNotifications();
  const { state: sidebarChatState } = useSidebarChat();
  // Desktop immersive ("podcast / zen") chat mode collapses the sidebar to let
  // the conversation take over, without touching the user's saved preference.
  const { isImmersive } = useChatFocus();
  const isSidebarChatOpen = sidebarChatState.isOpen;
  const isSidebarLauncherOpen = (sidebarChatState as any).launcherOpen;

  // Hide sidebar on mobile (bottom nav will be shown instead)
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));

  // Track which panel is currently shown in the sidebar
  const [activePanel, setActivePanel] = React.useState<SidebarPanel>('menu');

  // Panel toggle handlers
  const openNotificationsPanel = React.useCallback(() => {
    setActivePanel('notifications');
  }, []);

  const openMessagesPanel = React.useCallback(() => {
    setActivePanel('messages');
  }, []);

  const closePanel = React.useCallback(() => {
    setActivePanel('menu');
  }, []);

  // Reset panel when chat opens or location changes
  React.useEffect(() => {
    if (isSidebarChatOpen || isSidebarLauncherOpen) {
      setActivePanel('menu');
    }
  }, [isSidebarChatOpen, isSidebarLauncherOpen]);

  // Auto-open notifications panel on critical-severity events.
  // Higher-severity events ('high') are handled by a bell pulse on the
  // quick-access button — not here. This ref-guarded effect skips the
  // initial mount so a nonzero counter on page load doesn't force the
  // panel open.
  const firstCriticalTickRef = React.useRef<number | null>(null);
  React.useEffect(() => {
    if (firstCriticalTickRef.current === null) {
      firstCriticalTickRef.current = criticalEventTick;
      return;
    }
    if (criticalEventTick > firstCriticalTickRef.current) {
      setActivePanel('notifications');
      firstCriticalTickRef.current = criticalEventTick;
    }
  }, [criticalEventTick]);

  // Check if any quick panel is open
  const isQuickPanelOpen = activePanel !== 'menu';

  // The sidebar must stay expanded while ANY panel owns its content — the chat
  // launcher, an open text chat, or a quick panel (notifications/messages).
  // Otherwise mousing off hover-collapses the rail while its panel is still
  // showing, shrinking the sidebar without changing what's displayed.
  const isPanelActive = isSidebarChatOpen || isSidebarLauncherOpen || isQuickPanelOpen;

  // Notifications (unread badge + realtime updates) are handled by NotificationsProvider.

  const handleLogout = () => {
    if (window.confirm('Are you sure you want to logout?')) {
      logout();
    }
  };

  // BlockMenu sections + live badges from the unified nav seam
  // (useAuthenticatedNav). Both this desktop sidebar and the mobile dock read
  // from the same config through that one hook — the dynamic-menu seam.
  const { desktopSections: menuSections } = useAuthenticatedNav();

  // Initialize menu state with URL sync and persistence
  const menuState = useBlockMenuState({
    syncWithUrl: false, // Don't pollute main app URLs
    autoOpenActive: true, // Auto-expand section containing current page
    persist: true, // Save user's preference
    storageKey: 'main-menu-state',
  });
  
  // Detect if we're on a page with a submenu (settings or workflows)
  // These pages render their own sidebar, so we should collapse the main sidebar
  const hasSubmenu = useMemo(() => {
    const path = location.pathname;
    return path.includes('/settings') || path.includes('/workflows');
  }, [location.pathname]);
  
  // Don't render on mobile
  if (isMobile) {
    return null;
  }

  return (
    <CollapsibleSidebar
      width={320}
      collapsedWidth={72}
      defaultCollapsed={true}
      forceCollapsed={isImmersive || (hasSubmenu && !isPanelActive)}
      forceExpanded={!isImmersive && isPanelActive}
      disableContentScroll={isSidebarChatOpen}
      persistState={true}
      storageKey="main-sidebar-collapsed"
      isMainSidebar={true}
      footer={
        <SidebarFooter
          compact={isPanelActive}
          onLogout={handleLogout}
          onOpenNotifications={openNotificationsPanel}
          onOpenMessages={openMessagesPanel}
        />
      }
    >
      {isSidebarChatOpen ? (
        <SidebarTextChat />
      ) : isSidebarLauncherOpen ? (
        <SidebarChatLauncher />
      ) : activePanel === 'notifications' ? (
        <UpdatesPanel onClose={closePanel} />
      ) : activePanel === 'messages' ? (
        <SidebarConversationsList onClose={closePanel} />
      ) : (
        <SidebarMenuContent menuSections={menuSections} menuState={menuState} />
      )}
    </CollapsibleSidebar>
  )
}

const SidebarFooter: React.FC<{
  onLogout: () => void
  onOpenNotifications?: () => void
  onOpenMessages?: () => void
  /**
   * Render the footer compact (icon-only) even when the sidebar is expanded —
   * set while a panel (chat / notifications / messages) owns the content area, so
   * the footer doesn't hold vertical space the focused panel needs. Driven by
   * panel focus, NOT a persistent user toggle.
   */
  compact?: boolean
}> = ({ onLogout, onOpenNotifications, onOpenMessages, compact = false }) => {
  const { collapsed, isHovering } = useSidebarContext()

  // Expanded sidebar + a focused panel → compact footer: the primary chat action
  // on top, the utilities in one icon row, so the footer stays short. A collapsed
  // context makes each child render its icon form inside the still-wide footer.
  if (compact && !collapsed) {
    return (
      <SidebarProvider
        value={{ collapsed: true, isHovering, setCollapsed: () => {}, setCollapsedTemporary: () => {} }}
      >
        <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.5 }}>
          <ConsoleReturnButton />
          <ChatWithAgentButton />
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(5, 1fr)', width: '100%' }}>
            <SearchQuickButton />
            <NotificationQuickButton onOpenPanel={onOpenNotifications} />
            <ConversationsQuickButton onOpenPanel={onOpenMessages} />
            <EcosystemSwitcherButton />
            <UserProfileButton handleLogout={onLogout} />
          </Box>
        </Box>
      </SidebarProvider>
    )
  }

  // Collapsed rail (icon stack) or expanded menu (labelled buttons) — each child
  // adapts to the real collapsed state. Fragment so they inherit the
  // CollapsibleSidebar footer's adaptive padding/gap.
  return (
    <>
      <ConsoleReturnButton />
      <ChatWithAgentButton />
      <SearchQuickButton />
      <NotificationQuickButton onOpenPanel={onOpenNotifications} />
      <ConversationsQuickButton onOpenPanel={onOpenMessages} />
      <EcosystemSwitcherButton />
      <UserProfileButton handleLogout={onLogout} />
    </>
  )
}
