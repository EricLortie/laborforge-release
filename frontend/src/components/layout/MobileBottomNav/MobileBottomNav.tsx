import React, { useState } from 'react'
import {
  Badge,
  BottomNavigation,
  BottomNavigationAction,
  Box,
  Paper,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { useLocation } from 'react-router-dom'
import { useReducedMotion } from 'framer-motion'
import { useChatFocus } from '../../../contexts/ChatFocusContext'
import { ChatLauncherFlyUp } from './ChatLauncherFlyUp'
import { FlyUpMenu } from './FlyUpMenu'
import type { MobileBottomNavProps } from './types'
/**
 * MobileBottomNav Component
 * 
 * Mobile-first bottom navigation with fly-up submenus
 * Follows Material Design guidelines for mobile navigation
 */



export const MobileBottomNav: React.FC<MobileBottomNavProps> = ({
  items,
  activePath,
  userRole,
  sx = {},
  includeSpacer = true,
  primaryActionContent,
  onPrimaryActionClose,
  primaryActionOpen,
}) => {
  const theme = useTheme();
  const location = useLocation();
  const currentPath = activePath || location.pathname;
  const reduceMotion = useReducedMotion();
  // When the chat composer takes focus, the dock slides out of the way so the
  // keyboard + conversation own the viewport.
  const { isComposing } = useChatFocus();
  
  // Only show on mobile/tablet
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  
  // Track which submenu is open (for non-primary actions)
  const [openMenu, setOpenMenu] = useState<string | null>(null);

  // Find the primary action item
  const primaryItem = items.find(item => item.isPrimaryAction);

  // Determine active group based on current path
  const activeGroup = items.find(item =>
    item.items.some(subItem =>
      currentPath === subItem.path || currentPath.startsWith(`${subItem.path}/`)
    )
  )?.groupKey || null;

  // Calculate badge count for each group
  const getGroupBadgeCount = (groupKey: string) => {
    const group = items.find(item => item.groupKey === groupKey);
    if (!group) return 0;

    return group.items.reduce((count, item) => {
      if (item.badge) return count + item.badge;
      return count;
    }, 0);
  };

  // Handle navigation action click
  const handleClick = (groupKey: string) => {
    // For primary action with custom content, handled externally via controlled state
    // Just open the menu for the given group
    setOpenMenu(groupKey);
  };

  // Close menu
  const handleClose = () => {
    setOpenMenu(null);
  };

  // Check if primary action drawer should be open
  // Use controlled state if provided, otherwise use internal state
  const isPrimaryActionOpen = primaryActionContent
    ? (primaryActionOpen ?? openMenu === primaryItem?.groupKey)
    : false;

  // Handle closing primary action drawer
  const handlePrimaryActionClose = () => {
    if (onPrimaryActionClose) {
      onPrimaryActionClose();
    }
    setOpenMenu(null);
  };
  
  // Don't render on desktop
  if (!isMobile) {
    return null;
  }

  const renderAction = (item: any) => {
    const badgeCount = getGroupBadgeCount(item.groupKey);
    const isPrimary = Boolean(item.isPrimaryAction);

    const iconNode = isPrimary ? (
      <Box
        sx={{
          width: 68,
          height: 68,
          mt: '-26px', // protrude above the dock border
          borderRadius: '999px',
          background: 'linear-gradient(135deg, var(--game-primary-light, var(--game-primary)) 0%, var(--game-secondary, var(--game-primary)) 100%)',
          color: 'var(--game-surface-dark)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          boxShadow: '0 0 18px var(--game-primary-glow), 0 0 32px color-mix(in srgb, var(--game-primary) 22%, transparent), 0 8px 24px rgba(0,0,0,0.45)',
          border: '4px solid color-mix(in srgb, var(--game-surface-dark) 88%, transparent)',
          transition: theme.transitions.create(['transform', 'box-shadow'], { duration: 200 }),
          '&:hover': {
            boxShadow: '0 0 24px var(--game-primary-glow), 0 0 40px color-mix(in srgb, var(--game-primary) 28%, transparent), 0 8px 24px rgba(0,0,0,0.45)',
          },
        }}
      >
        <Box sx={{ '& svg': { fontSize: 34 } }}>{item.icon}</Box>
      </Box>
    ) : (
      (badgeCount > 0 ? (
        <Badge
          badgeContent={badgeCount > 99 ? '99+' : badgeCount}
          color="error"
          sx={{
            '& .MuiBadge-badge': {
              fontSize: '0.65rem',
              height: 18,
              minWidth: 18,
            },
          }}
        >
          {item.icon}
        </Badge>
      ) : (
        item.icon
      ))
    );

    return (
      <BottomNavigationAction
        key={item.groupKey}
        label={isPrimary ? '' : item.label}
        value={item.groupKey}
        data-lf-dock={item.groupKey} // Agent-friendly selector
        icon={iconNode}
        sx={{
          color: 'var(--game-text-muted)',
          ...(isPrimary
            ? {
                flex: '0 0 92px',
                minWidth: 92,
                maxWidth: 92,
                paddingTop: 0,
                '& .MuiBottomNavigationAction-label': {
                  display: 'none',
                },
              }
            : {}),
          '&.Mui-selected': {
            color: 'var(--game-primary)',
          },
        }}
      />
    );
  };
  
  return (
    <>
      {/* Bottom Navigation Bar with safe-area support */}
      <Paper
        sx={{
          position: 'fixed',
          bottom: 0,
          left: 0,
          right: 0,
          // Ensure the dock (especially the center Chat action) stays visually above the fly-up drawer.
          zIndex: theme.zIndex.drawer + 2,
          borderTop: 1,
          borderColor: 'var(--game-border-subtle)',
          bgcolor: 'color-mix(in srgb, var(--game-surface-medium) 88%, transparent)',
          backdropFilter: 'blur(18px)',
          overflow: 'visible',
          // Safe-area support for notch/home bar
          pb: 'max(0px, var(--safe-area-inset-bottom))',
          // Slide the dock out while composing so the chat reclaims the space.
          transform: isComposing ? 'translateY(120%)' : 'translateY(0)',
          opacity: isComposing ? 0 : 1,
          pointerEvents: isComposing ? 'none' : 'auto',
          transition: reduceMotion
            ? 'none'
            : 'transform 0.28s ease, opacity 0.28s ease',
          ...sx,
        }}
        elevation={8}
      >
        <BottomNavigation
          value={activeGroup}
          onChange={(event, newValue) => {
            handleClick(newValue);
          }}
          showLabels
          sx={{
            height: 'calc(var(--lf-public-mobile-dock-height, 64px) + max(0px, var(--safe-area-inset-bottom)))',
            minHeight: 64,
            overflow: 'visible',
            bgcolor: 'transparent',
            backdropFilter: 'saturate(180%) blur(12px)', // iOS-style translucency
            '& .MuiBottomNavigationAction-root': {
              flex: '1 1 0',
              minWidth: 0,
              maxWidth: 'none',
              padding: '6px 12px 8px',
              transition: theme.transitions.create(['color', 'padding'], {
                duration: theme.transitions.duration.short,
              }),
            },
            '& .MuiBottomNavigationAction-label': {
              fontSize: '0.75rem',
              fontWeight: 500,
              color: 'inherit',
              transition: theme.transitions.create(['font-size', 'opacity'], {
                duration: theme.transitions.duration.short,
              }),
              '&.Mui-selected': {
                fontSize: '0.75rem',
              },
            },
          }}
        >
          {items.map(renderAction)}
        </BottomNavigation>
      </Paper>
      
      {/* Fly-up Submenus with BlockMenu (non-primary actions) */}
      {items
        .filter(item => !item.isPrimaryAction || !primaryActionContent)
        .map((item) => (
          <FlyUpMenu
            key={item.groupKey}
            open={openMenu === item.groupKey}
            onClose={handleClose}
            title={item.label}
            icon={item.icon}
            items={item.items}
            activePath={currentPath}
            userRole={userRole}
          />
        ))}

      {/* Chat Launcher Fly-up (primary action with custom content) */}
      {primaryActionContent && primaryItem && (
        <ChatLauncherFlyUp
          open={isPrimaryActionOpen}
          onClose={handlePrimaryActionClose}
        >
          {/* Clone the content and inject the close handler if it accepts onClose */}
          {React.isValidElement(primaryActionContent)
            ? React.cloneElement(primaryActionContent as React.ReactElement<any>, {
                onClose: handlePrimaryActionClose,
              })
            : primaryActionContent}
        </ChatLauncherFlyUp>
      )}
      
      {/* Spacer to prevent content from being hidden behind nav */}
      {includeSpacer && (
        <Box sx={{ height: 'calc(var(--lf-public-mobile-dock-reserve, var(--lf-public-mobile-dock-height, 64px)) + max(0px, var(--safe-area-inset-bottom)))' }} />
      )}
    </>
  );
};
