import React, { forwardRef } from 'react'
import {
  Divider,
  ListItemIcon,
  ListItemText,
  Menu,
  MenuItem,
  MenuItemProps as MuiMenuItemProps,
  MenuProps as MuiMenuProps,
  Popover,
  PopoverProps as MuiPopoverProps,
  Typography,
  styled,
} from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'

// =============================================================================
// SHARED PAPER STYLE
// =============================================================================

/**
 * The styling that turns MUI's Paper-backed surface into a Game-themed
 * floating panel. Used by both GameMenu and GamePopover so they look
 * identical when stacked.
 */
const gamePaperStyle = {
  background: 'var(--game-surface-medium)',
  backdropFilter: 'blur(var(--game-blur-medium, 12px))',
  WebkitBackdropFilter: 'blur(var(--game-blur-medium, 12px))',
  border: '1px solid var(--game-border-medium)',
  borderRadius: 'var(--game-radius-md)',
  boxShadow:
    '0 8px 32px rgba(0, 0, 0, 0.4), 0 0 16px var(--game-primary-glow, rgba(0, 240, 255, 0.2))',
  color: 'var(--game-text-primary)',
  fontFamily: 'var(--game-font-body)',
  overflow: 'hidden',
}

// =============================================================================
// GAME MENU
// =============================================================================

export interface GameMenuProps extends MuiMenuProps {
  /** Optional accent color for selected/hovered items */
  accentColor?: string
  agentId?: string
  agentContext?: Record<string, string>
}

const StyledMenu = styled(Menu, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $accent: string }>(({ $accent }) => ({
  '& .MuiPaper-root': {
    ...gamePaperStyle,
    minWidth: 180,
  },
  '& .MuiList-root': {
    padding: '4px',
  },
  '& .MuiMenuItem-root': {
    fontSize: '0.875rem',
    fontFamily: 'var(--game-font-body)',
    color: 'var(--game-text-primary)',
    borderRadius: 'var(--game-radius-sm)',
    padding: '8px 12px',
    transition: 'background var(--game-transition-fast) ease',
    minHeight: 'auto',

    '&:hover': {
      background: 'var(--game-surface-light)',
      color: $accent,
      '& .MuiListItemIcon-root': {
        color: $accent,
      },
    },

    '&.Mui-selected': {
      background: `${$accent}15`,
      color: $accent,
      borderLeft: `2px solid ${$accent}`,
      paddingLeft: '10px',
      '&:hover': {
        background: `${$accent}25`,
      },
    },

    // Keyboard focus ring — Mui's default outline is removed by the
    // theme, so we restore an accent outline for sighted keyboard users
    // navigating the menu with Arrow keys.
    '&:focus-visible': {
      outline: `2px solid ${$accent}`,
      outlineOffset: '-2px',
      background: `${$accent}1f`,
    },

    '&.Mui-disabled': {
      opacity: 0.4,
    },
  },
  '& .MuiListItemIcon-root': {
    color: 'var(--game-text-muted)',
    minWidth: '32px',
    transition: 'color var(--game-transition-fast) ease',
  },
  '& .MuiListItemText-primary': {
    fontFamily: 'inherit',
    fontSize: 'inherit',
    color: 'inherit',
  },
  '& .MuiListItemText-secondary': {
    fontFamily: 'var(--game-font-body)',
    fontSize: '0.7rem',
    color: 'var(--game-text-muted)',
  },
  '& .MuiDivider-root': {
    borderColor: 'var(--game-border-subtle)',
    margin: '4px 0',
  },
}))

/**
 * GameMenu — themed dropdown menu (anchor-positioned).
 *
 * Use `<GameMenuItem>` children. Supports start icons, secondary text,
 * dividers, and selected state with accent border.
 */
export const GameMenu = forwardRef<HTMLDivElement, GameMenuProps>(
  function GameMenu(
    { accentColor, agentId, agentContext, children, ...props },
    ref,
  ) {
    const accent = accentColor || 'var(--game-primary, #00f0ff)'

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'menu',
      ...(agentId && { 'data-agent-id': agentId }),
      ...Object.fromEntries(
        Object.entries(agentContext || {}).map(([k, v]) => [
          `data-agent-${k}`,
          v,
        ]),
      ),
    }

    return (
      <StyledMenu ref={ref} $accent={accent} {...agentDataAttrs} {...props}>
        {children}
      </StyledMenu>
    )
  },
)

// =============================================================================
// GAME MENU ITEM
// =============================================================================

export interface GameMenuItemProps extends MuiMenuItemProps {
  /** Icon shown at the start of the row */
  startIcon?: React.ReactNode
  /** Secondary line under the label */
  secondary?: React.ReactNode
  /** Item label (defaults to children) */
  label?: React.ReactNode

  agentId?: string
  agentAction?: string
}

export const GameMenuItem = forwardRef<HTMLLIElement, GameMenuItemProps>(
  function GameMenuItem(
    { startIcon, secondary, label, children, agentId, agentAction, ...props },
    ref,
  ) {
    const content = label ?? children

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'menu-item',
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentAction && { 'data-agent-action': agentAction }),
    }

    if (!startIcon && !secondary) {
      return (
        <MenuItem ref={ref} {...agentDataAttrs} {...props}>
          {content}
        </MenuItem>
      )
    }

    return (
      <MenuItem ref={ref} {...agentDataAttrs} {...props}>
        {startIcon && <ListItemIcon>{startIcon}</ListItemIcon>}
        <ListItemText
          primary={content}
          secondary={secondary}
          primaryTypographyProps={{ component: 'span' }}
          secondaryTypographyProps={{ component: 'span' }}
        />
      </MenuItem>
    )
  },
)

// =============================================================================
// GAME MENU DIVIDER & SECTION HEADER
// =============================================================================

export const GameMenuDivider = styled(Divider)({
  borderColor: 'var(--game-border-subtle)',
  margin: '4px 0',
})

export const GameMenuSectionHeader: React.FC<{
  children: React.ReactNode
}> = ({ children }) => (
  <Typography
    component="li"
    sx={{
      px: '12px',
      py: '6px',
      fontFamily: 'var(--game-font-heading)',
      fontSize: '0.65rem',
      fontWeight: 700,
      letterSpacing: '0.08em',
      textTransform: 'uppercase',
      color: 'var(--game-text-muted)',
      pointerEvents: 'none',
      userSelect: 'none',
    }}
  >
    {children}
  </Typography>
)

// =============================================================================
// GAME POPOVER
// =============================================================================

export interface GamePopoverProps extends MuiPopoverProps {
  agentId?: string
  agentContext?: Record<string, string>
}

const StyledPopover = styled(Popover)({
  '& .MuiPaper-root': {
    ...gamePaperStyle,
  },
})

/**
 * GamePopover — themed popover surface.
 *
 * Lower-level than GameMenu; pass any content. Useful for filter
 * panels, tooltips with rich layouts, mini-forms, etc.
 */
export const GamePopover = forwardRef<HTMLDivElement, GamePopoverProps>(
  function GamePopover(
    { agentId, agentContext, children, ...props },
    ref,
  ) {
    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'popover',
      ...(agentId && { 'data-agent-id': agentId }),
      ...Object.fromEntries(
        Object.entries(agentContext || {}).map(([k, v]) => [
          `data-agent-${k}`,
          v,
        ]),
      ),
    }

    return (
      <StyledPopover ref={ref} {...agentDataAttrs} {...props}>
        {children}
      </StyledPopover>
    )
  },
)

export default GameMenu
