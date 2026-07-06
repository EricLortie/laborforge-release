import React, { useEffect, useRef, useState } from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import NotificationsIcon from '@mui/icons-material/Notifications'
import SearchIcon from '@mui/icons-material/Search'
import {
  Badge,
  Box,
  Button,
  IconButton,
  Typography,
  keyframes,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { useConversations } from '../../contexts/ConversationsContext'
import { useNotifications } from '../../contexts/NotificationsContext'
import { ConversationsFlyout } from '../conversations/ConversationsFlyout'
import { NotificationFlyout } from '../notifications/NotificationFlyout'
import { useSidebarContext } from './CollapsibleSidebar'
import { useGlobalSearchStore } from '../../stores/globalSearchStore'
import { GameTooltip } from '../game'

// Brief pulse applied to the bell on high-severity notification ticks.
const bellPulse = keyframes`
  0%   { transform: scale(1);   filter: drop-shadow(0 0 0 rgba(255, 215, 0, 0)); }
  30%  { transform: scale(1.15); filter: drop-shadow(0 0 6px rgba(255, 215, 0, 0.75)); }
  60%  { transform: scale(1);    filter: drop-shadow(0 0 3px rgba(255, 215, 0, 0.4)); }
  100% { transform: scale(1);    filter: drop-shadow(0 0 0 rgba(255, 215, 0, 0)); }
`

/**
 * Returns a boolean flag that flips to true for ~1.4s when `tick` changes,
 * then back to false. Ignores the initial mount (no pulse on page load even
 * if the context already had a nonzero counter).
 */
function usePulseOnTick(tick: number): boolean {
  const [pulsing, setPulsing] = useState(false)
  const firstRef = useRef<number | null>(null)
  useEffect(() => {
    if (firstRef.current === null) {
      firstRef.current = tick
      return
    }
    if (tick > firstRef.current) {
      firstRef.current = tick
      setPulsing(true)
      const t = window.setTimeout(() => setPulsing(false), 1400)
      return () => window.clearTimeout(t)
    }
  }, [tick])
  return pulsing
}
/**
 * QuickAccessButtons
 *
 * Quick access buttons for notifications and messages in the sidebar footer.
 * On desktop: Opens content panels within the sidebar.
 * On mobile: Uses flyout drawers.
 */

// Game theme badge styling
const badgeSx = {
  '& .MuiBadge-badge': {
    bgcolor: 'var(--game-warning, #FFD700)',
    color: '#000',
    fontWeight: 600,
    fontSize: '0.65rem',
    height: 18,
    minWidth: 18,
  },
};

/** MUI Badge renders a visible "0" chip unless badgeContent is undefined. */
const visibleBadge = (count: number) => (count > 0 ? count : undefined)

// Shared button styling for collapsed state
const collapsedButtonSx = {
  width: '100%',
  borderRadius: 0,
  color: 'text.secondary',
  p: 1,
  transition: 'all 0.2s ease',
  '&:hover': {
    bgcolor: 'action.hover',
    color: 'var(--game-primary, #00F0FF)',
  },
};

// Shared button styling for expanded state
const expandedButtonSx = {
  borderColor: 'divider',
  color: 'text.primary',
  textTransform: 'none',
  height: 44,
  justifyContent: 'flex-start',
  px: 2,
  '&:hover': {
    borderColor: 'var(--game-primary, #00F0FF)',
    bgcolor: 'action.hover',
    '& .MuiSvgIcon-root': {
      color: 'var(--game-primary, #00F0FF)',
    },
  },
};

interface QuickAccessButtonProps {
  onOpenPanel?: () => void;
}

/**
 * Search Quick Access Button — persistent sidebar affordance for global search.
 * Always opens the command palette (⌘K) regardless of collapsed/mobile state, so
 * search is reachable in one click instead of being buried in a menu section.
 */
export const SearchQuickButton: React.FC = () => {
  const { collapsed } = useSidebarContext();

  const handleClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    useGlobalSearchStore.getState().open();
  };

  if (collapsed) {
    return (
      <GameTooltip title="Search (⌘K)" placement="right">
        <IconButton onClick={handleClick} sx={collapsedButtonSx} aria-label="Search">
          <SearchIcon sx={{ fontSize: 20 }} />
        </IconButton>
      </GameTooltip>
    );
  }

  return (
    <Button variant="outlined" fullWidth onClick={handleClick} sx={expandedButtonSx}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, width: '100%' }}>
        <SearchIcon sx={{ color: 'text.secondary', fontSize: 24 }} />
        <Box sx={{ flex: 1, textAlign: 'left', minWidth: 0 }}>
          <Typography variant="body2" fontWeight={500}>
            Search
          </Typography>
        </Box>
        <Typography variant="caption" sx={{ color: 'text.secondary', opacity: 0.7 }}>
          ⌘K
        </Typography>
      </Box>
    </Button>
  );
};

/**
 * Notification Quick Access Button
 * Desktop: Opens panel in sidebar via onOpenPanel callback
 * Mobile: Opens flyout drawer
 */
export const NotificationQuickButton: React.FC<QuickAccessButtonProps> = ({ onOpenPanel }) => {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const { collapsed } = useSidebarContext();
  const { unreadCount, highEventTick } = useNotifications();
  const pulsing = usePulseOnTick(highEventTick);
  const [flyoutOpen, setFlyoutOpen] = useState(false);

  const bellSx = pulsing
    ? { animation: `${bellPulse} 1.4s ease-out` }
    : undefined;

  const handleClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (isMobile) {
      setFlyoutOpen(true);
    } else if (onOpenPanel) {
      onOpenPanel();
    }
  };

  if (collapsed) {
    return (
      <>
        <GameTooltip title="Notifications" placement="right">
          <IconButton onClick={handleClick} sx={collapsedButtonSx}>
            <Badge badgeContent={visibleBadge(unreadCount)} sx={badgeSx}>
              <NotificationsIcon sx={{ fontSize: 20, ...bellSx }} />
            </Badge>
          </IconButton>
        </GameTooltip>
        {isMobile && <NotificationFlyout open={flyoutOpen} onClose={() => setFlyoutOpen(false)} />}
      </>
    );
  }

  return (
    <>
      <Button variant="outlined" fullWidth onClick={handleClick} sx={expandedButtonSx}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, width: '100%' }}>
          <NotificationsIcon sx={{ color: 'text.secondary', fontSize: 24, ...bellSx }} />
          <Box sx={{ flex: 1, textAlign: 'left', minWidth: 0 }}>
            <Typography variant="body2" fontWeight={500}>
              Notifications
            </Typography>
          </Box>
          {unreadCount > 0 && (
            <Box
              sx={{
                bgcolor: 'var(--game-warning, #FFD700)',
                color: '#000',
                borderRadius: '10px',
                px: 0.75,
                py: 0.25,
                fontSize: '0.7rem',
                fontWeight: 600,
              }}
            >
              {unreadCount}
            </Box>
          )}
        </Box>
      </Button>
      {isMobile && <NotificationFlyout open={flyoutOpen} onClose={() => setFlyoutOpen(false)} />}
    </>
  );
};

/**
 * Conversations/Messages Quick Access Button
 * Desktop: Opens panel in sidebar via onOpenPanel callback
 * Mobile: Opens flyout drawer
 */
export const ConversationsQuickButton: React.FC<QuickAccessButtonProps> = ({ onOpenPanel }) => {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const { collapsed } = useSidebarContext();
  const { unreadCount } = useConversations();
  const [flyoutOpen, setFlyoutOpen] = useState(false);

  const handleClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (isMobile) {
      setFlyoutOpen(true);
    } else if (onOpenPanel) {
      onOpenPanel();
    }
  };

  if (collapsed) {
    return (
      <>
        <GameTooltip title="Messages" placement="right">
          <IconButton onClick={handleClick} sx={collapsedButtonSx}>
            <Badge badgeContent={visibleBadge(unreadCount)} sx={badgeSx}>
              <ChatIcon sx={{ fontSize: 20 }} />
            </Badge>
          </IconButton>
        </GameTooltip>
        {isMobile && <ConversationsFlyout open={flyoutOpen} onClose={() => setFlyoutOpen(false)} />}
      </>
    );
  }

  return (
    <>
      <Button variant="outlined" fullWidth onClick={handleClick} sx={expandedButtonSx}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, width: '100%' }}>
          <ChatIcon sx={{ color: 'text.secondary', fontSize: 24 }} />
          <Box sx={{ flex: 1, textAlign: 'left', minWidth: 0 }}>
            <Typography variant="body2" fontWeight={500}>
              Messages
            </Typography>
          </Box>
          {unreadCount > 0 && (
            <Box
              sx={{
                bgcolor: 'var(--game-warning, #FFD700)',
                color: '#000',
                borderRadius: '10px',
                px: 0.75,
                py: 0.25,
                fontSize: '0.7rem',
                fontWeight: 600,
              }}
            >
              {unreadCount}
            </Box>
          )}
        </Box>
      </Button>
      {isMobile && <ConversationsFlyout open={flyoutOpen} onClose={() => setFlyoutOpen(false)} />}
    </>
  );
};

/**
 * Combined Quick Access Row for compact sidebar footer
 * Shows both notification and messages icons in a horizontal row
 * Used when sidebar is expanded but bottom panel is collapsed
 */
interface QuickAccessRowProps {
  onOpenNotifications?: () => void;
  onOpenMessages?: () => void;
}

export const QuickAccessRow: React.FC<QuickAccessRowProps> = ({
  onOpenNotifications,
  onOpenMessages,
}) => {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const { unreadCount: notifCount, highEventTick } = useNotifications();
  const { unreadCount: msgCount } = useConversations();
  const pulsing = usePulseOnTick(highEventTick);
  const [notifFlyoutOpen, setNotifFlyoutOpen] = useState(false);
  const [msgFlyoutOpen, setMsgFlyoutOpen] = useState(false);

  const handleNotifClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (isMobile) {
      setNotifFlyoutOpen(true);
    } else if (onOpenNotifications) {
      onOpenNotifications();
    }
  };

  const handleMsgClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (isMobile) {
      setMsgFlyoutOpen(true);
    } else if (onOpenMessages) {
      onOpenMessages();
    }
  };

  return (
    <>
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: '1fr 1fr',
          width: '100%',
          borderTop: 1,
          borderColor: 'divider',
        }}
      >
        <GameTooltip title="Notifications" placement="top">
          <IconButton
            onClick={handleNotifClick}
            sx={{
              ...collapsedButtonSx,
              borderRight: 1,
              borderColor: 'divider',
            }}
          >
            <Badge badgeContent={visibleBadge(notifCount)} sx={badgeSx}>
              <NotificationsIcon
                sx={{
                  fontSize: 20,
                  ...(pulsing ? { animation: `${bellPulse} 1.4s ease-out` } : {}),
                }}
              />
            </Badge>
          </IconButton>
        </GameTooltip>
        <GameTooltip title="Messages" placement="top">
          <IconButton onClick={handleMsgClick} sx={collapsedButtonSx}>
            <Badge badgeContent={visibleBadge(msgCount)} sx={badgeSx}>
              <ChatIcon sx={{ fontSize: 20 }} />
            </Badge>
          </IconButton>
        </GameTooltip>
      </Box>
      {isMobile && (
        <>
          <NotificationFlyout open={notifFlyoutOpen} onClose={() => setNotifFlyoutOpen(false)} />
          <ConversationsFlyout open={msgFlyoutOpen} onClose={() => setMsgFlyoutOpen(false)} />
        </>
      )}
    </>
  );
};
