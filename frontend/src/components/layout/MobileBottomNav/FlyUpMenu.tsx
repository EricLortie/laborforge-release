import React from 'react'
import CloseIcon from '@mui/icons-material/Close'
import {
  Box,
  Drawer,
  Grid,
  IconButton,
  Typography,
  useTheme
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { navigateWithIntent } from '../../../utils/navigationLoading'
import { BlockMenuItem } from '../BlockMenu/BlockMenuItem'
import type { FlyUpMenuProps } from './types'
/**
 * FlyUpMenu Component
 * 
 * Fly-up submenu for mobile bottom navigation
 * Uses BlockMenu grid for touch-friendly navigation
 * Appears from bottom with smooth animation
 */



export const FlyUpMenu: React.FC<FlyUpMenuProps> = ({
  open,
  onClose,
  title,
  icon,
  items,
  activePath,
  userRole,
}) => {
  const theme = useTheme();
  const navigate = useNavigate();
  // IMPORTANT:
  // This component is used by both the authenticated app shell and the public discovery shell.
  // The public shell is NOT wrapped in EcosystemProvider, so we must not render the
  // Notifications flyout here (it uses useEcosystem).
  // If we want notifications on mobile, we should mount them only in the authenticated shell.
  
  // Filter items based on user role
  const visibleItems = items.filter(item => {
    if (item.adminOnly && userRole !== 'admin' && userRole !== 'superadmin') return false;
    if (item.superadminOnly && userRole !== 'superadmin') return false;
    return true;
  });
  
  // Handle click for navigation items
  const handleItemClick = (item: any) => {
    // If item has a path, navigate to it
    if (item.path && item.path !== '#') {
      navigateWithIntent(navigate, item.path);
    }
    // If item has custom onClick, call it
    if (item.onClick) {
      item.onClick();
    }
    // Always close the menu after action
    onClose();
  };
  
  // Convert to BlockMenuItem format
  const blockMenuItems = visibleItems.map((item, index) => ({
    itemKey: item.text?.toLowerCase().replace(/[^a-z]/g, '-') || `item-${index}`,
    label: item.text || '',
    description: item.description,
    icon: item.icon,
    // Don't pass path to BlockMenuItem - we handle navigation in onClick
    onClick: () => handleItemClick(item),
    active: activePath === item.path,
    disabled: item.disabled,
    comingSoon: item.comingSoon,
    badge: item.badge,
  }));
  
  return (
    <>
      {/*
        Plain Drawer, NOT SwipeableDrawer.

        SwipeableDrawer keeps the modal mounted while closed so it can
        listen for edge-swipe-to-open gestures. We use
        `disableSwipeToOpen`, so we don't need that machinery — and
        keeping the modal mounted leaks 5 transparent-but-clickable
        backdrops onto the page at all times. Each backdrop sits at
        z-index 1199 with `pointer-events: auto` and `opacity: 0`,
        so they're invisible but intercept every tap on the page,
        including dock taps. Net effect: every fly-up looks broken
        because nothing in the dock can be tapped.

        Plain Drawer mounts the modal only when `open` is true, so
        the backdrop is gone whenever no fly-up is open. Tap-outside-
        to-close still works via the rendered backdrop while the
        drawer is up; swipe-down-to-close is the only gesture we
        lose, which we weren't relying on for navigation anyway.
      */}
      <Drawer
        anchor="bottom"
        open={open}
        onClose={onClose}
        // Backdrop tint — same as before. The drawer rendering this
        // now only mounts while open, so these styles apply only to
        // the visible scrim.
        ModalProps={{
          BackdropProps: {
            sx: {
              backgroundColor: 'color-mix(in srgb, var(--game-surface-dark, #0a1929) 70%, transparent)',
              backdropFilter: 'blur(2px)',
            },
            'aria-label': `Close ${title}`,
          },
        }}
        sx={{
          // Lift the drawer + its modal backdrop above the bottom dock.
          // MobileBottomNav's Paper sits at `theme.zIndex.drawer + 2`
          // (deliberate — the protruding chat button stays clickable),
          // but SwipeableDrawer defaults to drawer (drawer + 0), so the
          // dock visually covered the bottom 64px of the fly-up.
          zIndex: theme.zIndex.drawer + 3,
          '& .MuiDrawer-paper': {
            // Height excludes the dock so the fly-up's bottom edge sits
            // FLUSH with the top of the dock instead of disappearing
            // behind it. `--lf-public-mobile-dock-height` defaults to
            // 64px in PublicLayout; safe-area-inset adds the iOS home-
            // bar tail. Same calc on the spacer in MobileBottomNav.
            height: {
              xs: 'calc(100dvh - var(--lf-public-mobile-dock-height, 64px) - max(0px, var(--safe-area-inset-bottom)))',
              sm: '70vh',
            },
            maxHeight: '100dvh',
            borderTopLeftRadius: 16,
            borderTopRightRadius: 16,
            bgcolor: 'var(--game-surface-dark, #0a1929)',
            backgroundImage: 'linear-gradient(180deg, rgba(0, 240, 255, 0.03) 0%, transparent 100%)',
            borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
            // Safe-area support — only applies inside the drawer body.
            // The drawer paper itself already excludes the safe-area zone
            // via the height calc above.
            pb: 'max(16px, var(--safe-area-inset-bottom))',
          },
        }}
      >
        {/* Swipe indicator */}
        <Box
          sx={{
            position: 'absolute',
            top: 8,
            left: '50%',
            transform: 'translateX(-50%)',
            width: 40,
            height: 4,
            bgcolor: 'var(--game-border-medium, rgba(0, 240, 255, 0.2))',
            borderRadius: 2,
            zIndex: 1,
          }}
        />
        
        {/* Header */}
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            p: 2,
            borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
            <Box sx={{
              color: 'var(--game-primary, #00f0ff)',
              display: 'flex',
              alignItems: 'center',
              filter: 'drop-shadow(0 0 4px var(--game-primary-glow, rgba(0, 240, 255, 0.4)))',
            }}>
              {icon}
            </Box>
            <Typography
              variant="h6"
              fontWeight={600}
              sx={{
                color: 'var(--game-text-primary, #fff)',
                fontFamily: 'var(--game-font-heading)',
              }}
            >
              {title}
            </Typography>
          </Box>
          <IconButton
            onClick={onClose}
            size="small"
            sx={{
              color: 'var(--game-text-muted, rgba(255,255,255,0.5))',
              '&:hover': {
                color: 'var(--game-text-primary, #fff)',
                bgcolor: 'rgba(0, 240, 255, 0.1)',
              },
            }}
          >
            <CloseIcon />
          </IconButton>
        </Box>
        
        {/* Grid of BlockMenuItem buttons */}
        <Box sx={{ p: 2, overflow: 'auto', flex: 1 }}>
          <Grid container spacing={2}>
            {blockMenuItems.map((item) => (
              <Grid item xs={12} sm={6} md={4} key={item.itemKey}>
                <BlockMenuItem
                  {...item}
                  size="normal"
                />
              </Grid>
            ))}
          </Grid>
        </Box>
      </Drawer>
    </>
  );
};
