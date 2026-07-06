import React from 'react'
import { Box, Drawer, useTheme } from '@mui/material'
/**
 * ChatLauncherFlyUp Component
 *
 * A fly-up drawer specifically for rendering chat launcher content on mobile.
 * Similar to FlyUpMenu but accepts custom React content instead of nav items.
 */



export interface ChatLauncherFlyUpProps {
  /**
   * Whether the drawer is open
   */
  open: boolean

  /**
   * Close handler
   */
  onClose: () => void

  /**
   * Custom content to render inside the drawer
   */
  children: React.ReactNode
}

export const ChatLauncherFlyUp: React.FC<ChatLauncherFlyUpProps> = ({
  open,
  onClose,
  children,
}) => {
  const theme = useTheme()
  return (
    // Plain Drawer — see comment in FlyUpMenu for why we don't use
    // SwipeableDrawer here. tldr: SwipeableDrawer keeps the modal
    // mounted while closed, and the resulting transparent backdrop
    // intercepts every tap on the page (including the dock).
    <Drawer
      anchor="bottom"
      open={open}
      onClose={onClose}
      // Backdrop tint — same as before. Applies only while open.
      ModalProps={{
        BackdropProps: {
          sx: {
            backgroundColor: 'color-mix(in srgb, var(--game-surface-dark, #0a1929) 70%, transparent)',
            backdropFilter: 'blur(2px)',
          },
          'aria-label': 'Close chat launcher',
        },
      }}
      sx={{
        // Sit above MobileBottomNav's dock (zIndex: drawer + 2).
        // Drawer's default modal z-index is drawer (drawer + 0), so the
        // dock's Paper would visually cover the bottom 64px of the
        // launcher content without this bump.
        zIndex: theme.zIndex.drawer + 3,
        '& .MuiDrawer-paper': {
          // Cap the launcher height so its bottom edge sits FLUSH with
          // the top of the dock rather than spanning the whole viewport
          // and getting visually clipped at the bottom. The 85dvh on xs
          // was already a "leave room at top" hint; now we also subtract
          // the dock + iOS safe-area at the bottom for symmetry.
          height: {
            xs: 'min(85dvh, calc(100dvh - var(--lf-public-mobile-dock-height, 64px) - max(0px, var(--safe-area-inset-bottom))))',
            sm: '70vh',
          },
          maxHeight: '100dvh',
          borderTopLeftRadius: 16,
          borderTopRightRadius: 16,
          // Game UI styling - dark background
          bgcolor: 'var(--game-surface-dark, #0a1929)',
          backgroundImage: 'linear-gradient(180deg, rgba(0, 240, 255, 0.03) 0%, transparent 100%)',
          color: 'var(--game-text-primary, #fff)',
          borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
          // Safe-area inset inside the drawer body (the paper height
          // calc above already excludes the safe-area zone from the
          // total height).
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
          bgcolor: 'var(--game-border-medium, divider)',
          borderRadius: 2,
          zIndex: 1,
        }}
      />

      {/* Content wrapper */}
      <Box
        sx={{
          height: '100%',
          pt: 2, // Space for swipe indicator
          px: { xs: 1.5, sm: 2 }, // Horizontal padding so content doesn't touch edges
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
        }}
      >
        {children}
      </Box>
    </Drawer>
  )
}

export default ChatLauncherFlyUp
