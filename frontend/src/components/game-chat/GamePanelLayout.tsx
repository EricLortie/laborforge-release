import React, { useCallback, useMemo, useState } from 'react'
import CollapseLeftIcon from '@mui/icons-material/ChevronLeft'
import CollapseRightIcon from '@mui/icons-material/ChevronRight'
import DashboardIcon from '@mui/icons-material/Dashboard'
import FocusIcon from '@mui/icons-material/Fullscreen'
import SplitIcon from '@mui/icons-material/Splitscreen'
import SidebarIcon from '@mui/icons-material/ViewSidebar'
import {
  Box,
  Drawer,
  IconButton,
  alpha,
  styled,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameTooltip } from '../game'

/**
 * GamePanelLayout Component
 *
 * Flexible multi-panel layout for the game chat interface.
 * Supports dynamic panel configurations based on context, screen size,
 * and user preferences.
 */

// =============================================================================
// TYPES
// =============================================================================

export type LayoutMode = 'focus' | 'split' | 'dashboard' | 'sidebar-right' | 'sidebar-left'

export type PanelPosition = 'main' | 'left' | 'right' | 'top' | 'bottom'

export interface PanelConfig {
  /** Panel position */
  position: PanelPosition
  /** Content to render */
  content: React.ReactNode
  /** Panel width (for left/right) or height (for top/bottom) */
  size?: number | string
  /** Minimum size */
  minSize?: number
  /** Maximum size */
  maxSize?: number
  /** Whether panel is collapsible */
  collapsible?: boolean
  /** Whether panel is resizable */
  resizable?: boolean
  /** Default collapsed state */
  defaultCollapsed?: boolean
  /** Panel ID for state management */
  id?: string
  /** Whether to show on mobile */
  showOnMobile?: boolean
  /** Z-index for layering */
  zIndex?: number
}

export interface GamePanelLayoutProps {
  /** Main content */
  children: React.ReactNode
  /** Left panel config */
  leftPanel?: PanelConfig
  /** Right panel config */
  rightPanel?: PanelConfig
  /** Top panel config */
  topPanel?: PanelConfig
  /** Bottom panel config */
  bottomPanel?: PanelConfig
  /** Layout mode */
  mode?: LayoutMode
  /** Called when layout mode changes */
  onModeChange?: (mode: LayoutMode) => void
  /** Show layout mode toggle */
  showModeToggle?: boolean
  /** Additional panels (for dashboard mode) */
  additionalPanels?: PanelConfig[]
  /** Controlled panel collapse state */
  collapsedPanels?: Record<string, boolean>
  /** Called when a panel is collapsed/expanded */
  onPanelToggle?: (panelId: string, collapsed: boolean) => void
  /** Whether to use drawers on mobile */
  useMobileDrawers?: boolean
  /** Gap between panels */
  gap?: number
  /** Container padding */
  padding?: number
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const LayoutContainer = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  // Fill remaining column space under headers/banners — `height: 100%` here stacks
  // on top of sibling height and clips the chat input when the outer shell uses overflow: hidden.
  flex: 1,
  minHeight: 0,
  minWidth: 0,
  width: '100%',
  overflow: 'hidden',
  position: 'relative',
  background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
})

const HorizontalLayout = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $gap: number }>(({ $gap }) => ({
  display: 'flex',
  flex: 1,
  minHeight: 0,
  gap: `${$gap}px`,
}))

const PanelWrapper = styled(motion.div)<{
  $position: PanelPosition
  $size: number | string
  $collapsed: boolean
  $zIndex?: number
}>(({ $position, $size, $collapsed, $zIndex }) => {
  const isHorizontal = $position === 'left' || $position === 'right'
  const sizeValue = typeof $size === 'number' ? `${$size}px` : $size

  return {
    display: 'flex',
    flexDirection: 'column',
    position: 'relative',
    zIndex: $zIndex || 1,
    overflow: 'hidden',
    transition: 'width 0.3s ease, height 0.3s ease',

    ...(isHorizontal && {
      width: $collapsed ? '0px' : sizeValue,
      height: '100%',
      flexShrink: 0,
    }),

    ...(!isHorizontal && {
      width: '100%',
      height: $collapsed ? '0px' : sizeValue,
      flexShrink: 0,
    }),

    ...($position === 'main' && {
      flex: 1,
      minWidth: 0,
      minHeight: 0,
    }),
  }
})

const CollapseButton = styled(IconButton, { shouldForwardProp: shouldForwardTransientProp })<{ $position: 'left' | 'right' }>(({ $position }) => ({
  position: 'absolute',
  top: '50%',
  transform: 'translateY(-50%)',
  [$position === 'left' ? 'right' : 'left']: '-14px',
  width: '28px',
  height: '48px',
  borderRadius: $position === 'left' ? '0 6px 6px 0' : '6px 0 0 6px',
  background: 'var(--game-surface-medium, rgba(15, 30, 50, 0.95))',
  border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
  borderLeftWidth: $position === 'left' ? 0 : 1,
  borderRightWidth: $position === 'right' ? 0 : 1,
  color: 'var(--game-text-muted, #64748b)',
  zIndex: 10,
  transition: 'all 0.2s ease',

  '&:hover': {
    background: 'rgba(0, 240, 255, 0.1)',
    color: 'var(--game-primary, #00f0ff)',
    borderColor: 'var(--game-primary, #00f0ff)',
  },
}))

const ResizeHandle = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $position: 'left' | 'right' | 'top' | 'bottom' }>(
  ({ $position }) => {
    const isHorizontal = $position === 'left' || $position === 'right'
    return {
      position: 'absolute',
      [$position]: 0,
      [isHorizontal ? 'top' : 'left']: 0,
      [isHorizontal ? 'bottom' : 'right']: 0,
      [isHorizontal ? 'width' : 'height']: '4px',
      cursor: isHorizontal ? 'col-resize' : 'row-resize',
      background: 'transparent',
      transition: 'background 0.2s ease',
      zIndex: 5,

      '&:hover, &:active': {
        background: 'var(--game-primary, #00f0ff)',
      },
    }
  }
)

const ModeToggle = styled(Box)({
  position: 'absolute',
  top: '8px',
  right: '8px',
  display: 'flex',
  gap: '4px',
  padding: '4px',
  borderRadius: '8px',
  background: 'rgba(0, 0, 0, 0.4)',
  backdropFilter: 'blur(8px)',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  zIndex: 20,
})

const ModeButton = styled(IconButton, { shouldForwardProp: shouldForwardTransientProp })<{ $active?: boolean }>(({ $active }) => ({
  padding: '6px',
  borderRadius: '6px',
  color: $active ? 'var(--game-primary, #00f0ff)' : 'var(--game-text-muted, #64748b)',
  background: $active ? 'rgba(0, 240, 255, 0.15)' : 'transparent',
  transition: 'all 0.2s ease',

  '&:hover': {
    color: 'var(--game-primary, #00f0ff)',
    background: 'rgba(0, 240, 255, 0.1)',
  },
}))

const StyledDrawer = styled(Drawer)({
  '& .MuiDrawer-paper': {
    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.98))',
    borderRight: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
    borderLeft: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
  },
})

// =============================================================================
// COMPONENT
// =============================================================================

export function GamePanelLayout({
  children,
  leftPanel,
  rightPanel,
  topPanel,
  bottomPanel,
  mode = 'sidebar-right',
  onModeChange,
  showModeToggle = false,
  additionalPanels = [],
  collapsedPanels: controlledCollapsedPanels,
  onPanelToggle,
  useMobileDrawers = true,
  gap = 0,
  padding = 0,
}: GamePanelLayoutProps) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const isTablet = useMediaQuery(theme.breakpoints.down('lg'))

  // Internal collapsed state (used if not controlled)
  const [internalCollapsedPanels, setInternalCollapsedPanels] = useState<Record<string, boolean>>({
    left: leftPanel?.defaultCollapsed ?? false,
    right: rightPanel?.defaultCollapsed ?? false,
    top: topPanel?.defaultCollapsed ?? false,
    bottom: bottomPanel?.defaultCollapsed ?? false,
  })

  // Use controlled or internal state
  const collapsedPanels = controlledCollapsedPanels ?? internalCollapsedPanels

  // Toggle panel collapse
  const togglePanel = useCallback(
    (panelId: string) => {
      const newCollapsed = !collapsedPanels[panelId]

      if (onPanelToggle) {
        onPanelToggle(panelId, newCollapsed)
      } else {
        setInternalCollapsedPanels((prev) => ({
          ...prev,
          [panelId]: newCollapsed,
        }))
      }
    },
    [collapsedPanels, onPanelToggle]
  )

  // Mobile drawer state
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState<'left' | 'right' | null>(null)

  // Determine effective layout based on mode and screen size
  const effectiveMode = useMemo(() => {
    if (isMobile) return 'focus'
    if (isTablet && mode === 'dashboard') return 'split'
    return mode
  }, [mode, isMobile, isTablet])

  // Should show panel based on mode
  const shouldShowPanel = useCallback(
    (position: PanelPosition): boolean => {
      if (effectiveMode === 'focus') return position === 'main'
      if (effectiveMode === 'split') return position === 'main' || position === 'right'
      if (effectiveMode === 'sidebar-right') return position === 'main' || position === 'right'
      if (effectiveMode === 'sidebar-left') return position === 'main' || position === 'left'
      return true // dashboard mode shows all
    },
    [effectiveMode]
  )

  // Render a panel
  const renderPanel = (panel: PanelConfig | undefined, position: PanelPosition) => {
    if (!panel || !shouldShowPanel(position)) return null

    const panelId = panel.id || position
    const isCollapsed = collapsedPanels[panelId] ?? false
    const size = panel.size || (position === 'left' || position === 'right' ? 340 : 200)

    // Use drawer on mobile for side panels
    if (isMobile && useMobileDrawers && (position === 'left' || position === 'right')) {
      return (
        <StyledDrawer
          anchor={position}
          open={mobileDrawerOpen === position}
          onClose={() => setMobileDrawerOpen(null)}
          PaperProps={{ sx: { width: typeof size === 'number' ? size : 340, maxWidth: '90vw' } }}
        >
          {panel.content}
        </StyledDrawer>
      )
    }

    return (
      <PanelWrapper
        key={panelId}
        $position={position}
        $size={size}
        $collapsed={isCollapsed}
        $zIndex={panel.zIndex}
        initial={false}
        animate={{ opacity: isCollapsed ? 0 : 1 }}
        transition={{ duration: 0.2 }}
      >
        {!isCollapsed && panel.content}

        {/* Collapse button for side panels */}
        {panel.collapsible && (position === 'left' || position === 'right') && (
          <CollapseButton $position={position} onClick={() => togglePanel(panelId)} size="small">
            {position === 'left' ? (
              isCollapsed ? (
                <CollapseRightIcon fontSize="small" />
              ) : (
                <CollapseLeftIcon fontSize="small" />
              )
            ) : isCollapsed ? (
              <CollapseLeftIcon fontSize="small" />
            ) : (
              <CollapseRightIcon fontSize="small" />
            )}
          </CollapseButton>
        )}

        {/* Resize handle — `main` position has no edge to drag against, so
            we skip the handle entirely there rather than trying to coerce the
            type. */}
        {panel.resizable && !isCollapsed && position !== 'main' && (
          <ResizeHandle
            $position={position === 'left' ? 'right' : position === 'right' ? 'left' : position}
          />
        )}
      </PanelWrapper>
    )
  }

  return (
    <LayoutContainer sx={{ padding: `${padding}px` }}>
      {/* Mode toggle */}
      {showModeToggle && !isMobile && (
        <ModeToggle>
          <GameTooltip title="Focus mode">
            <ModeButton
              $active={effectiveMode === 'focus'}
              onClick={() => onModeChange?.('focus')}
              size="small"
            >
              <FocusIcon fontSize="small" />
            </ModeButton>
          </GameTooltip>
          <GameTooltip title="Split view">
            <ModeButton
              $active={effectiveMode === 'split' || effectiveMode === 'sidebar-right'}
              onClick={() => onModeChange?.('sidebar-right')}
              size="small"
            >
              <SplitIcon fontSize="small" />
            </ModeButton>
          </GameTooltip>
          <GameTooltip title="Dashboard">
            <ModeButton
              $active={effectiveMode === 'dashboard'}
              onClick={() => onModeChange?.('dashboard')}
              size="small"
            >
              <DashboardIcon fontSize="small" />
            </ModeButton>
          </GameTooltip>
        </ModeToggle>
      )}

      {/* Top panel */}
      {renderPanel(topPanel, 'top')}

      {/* Main horizontal layout */}
      <HorizontalLayout $gap={gap}>
        {/* Left panel */}
        {renderPanel(leftPanel, 'left')}

        {/* Main content */}
        <PanelWrapper $position="main" $size="auto" $collapsed={false}>
          {children}
        </PanelWrapper>

        {/* Right panel */}
        {renderPanel(rightPanel, 'right')}
      </HorizontalLayout>

      {/* Bottom panel */}
      {renderPanel(bottomPanel, 'bottom')}

      {/* Mobile panel toggle buttons */}
      {isMobile && useMobileDrawers && (
        <Box
          sx={{
            position: 'absolute',
            bottom: 16,
            left: '50%',
            transform: 'translateX(-50%)',
            display: 'flex',
            gap: 1,
            zIndex: 10,
          }}
        >
          {leftPanel && (
            <GameTooltip title="Open left panel">
              <ModeButton
                $active={mobileDrawerOpen === 'left'}
                onClick={() => setMobileDrawerOpen('left')}
              >
                <SidebarIcon fontSize="small" sx={{ transform: 'scaleX(-1)' }} />
              </ModeButton>
            </GameTooltip>
          )}
          {rightPanel && (
            <GameTooltip title="Open right panel">
              <ModeButton
                $active={mobileDrawerOpen === 'right'}
                onClick={() => setMobileDrawerOpen('right')}
              >
                <SidebarIcon fontSize="small" />
              </ModeButton>
            </GameTooltip>
          )}
        </Box>
      )}
    </LayoutContainer>
  )
}

export default GamePanelLayout
