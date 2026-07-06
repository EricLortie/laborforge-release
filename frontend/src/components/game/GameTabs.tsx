import React, { forwardRef, useCallback, useId, useMemo, useRef } from 'react'
import { Box, styled } from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameTabs Component
 *
 * A video game-styled tabbed navigation component.
 * Features glow effects, smooth animations, and game-themed styling.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameTabsSize = 'sm' | 'md' | 'lg'
export type GameTabsVariant = 'standard' | 'contained' | 'pills'

export interface GameTab {
  /** Unique tab value */
  value: string
  /** Tab label */
  label: string
  /** Optional icon */
  icon?: React.ReactNode
  /** Disabled state */
  disabled?: boolean
  /** Badge count */
  badge?: number
}

export interface GameTabsProps {
  /** Available tabs */
  tabs: GameTab[]
  /** Currently selected tab value */
  value: string
  /** Tab change handler */
  onChange: (value: string) => void
  /** Size variant */
  size?: GameTabsSize
  /** Visual variant */
  variant?: GameTabsVariant
  /** Full width tabs */
  fullWidth?: boolean
  /** Custom glow color */
  glowColor?: string
  /** Additional className */
  className?: string

  // Agent accessibility props
  agentId?: string
  agentName?: string
}

export interface GameTabPanelProps {
  /** Panel value (matches tab value) */
  value: string
  /** Currently selected tab value */
  selectedValue: string
  /** Panel content */
  children?: React.ReactNode
  /** Keep panel mounted when hidden */
  keepMounted?: boolean
  /** Additional className */
  className?: string
  /** Shared group id from the corresponding GameTabs */
  groupId?: string
}

// =============================================================================
// SIZE CONFIG
// =============================================================================

const sizeConfig = {
  sm: {
    padding: '8px 14px',
    fontSize: '0.8rem',
    iconSize: 16,
    gap: '6px',
    badgeSize: '0.65rem',
  },
  md: {
    padding: '10px 18px',
    fontSize: '0.9rem',
    iconSize: 18,
    gap: '8px',
    badgeSize: '0.7rem',
  },
  lg: {
    padding: '14px 24px',
    fontSize: '1rem',
    iconSize: 22,
    gap: '10px',
    badgeSize: '0.75rem',
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledTabsContainerProps {
  $variant: GameTabsVariant
  $fullWidth: boolean
}

const TabsContainer = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledTabsContainerProps>(({ $variant, $fullWidth }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: $variant === 'pills' ? '8px' : '0',
  width: $fullWidth ? '100%' : 'auto',

  ...($variant === 'contained' && {
    background: 'rgba(0, 0, 0, 0.3)',
    padding: '4px',
    borderRadius: 'var(--game-radius-md)',
    border: '1px solid rgba(255, 255, 255, 0.08)',
  }),

  ...($variant === 'standard' && {
    borderBottom: '1px solid rgba(255, 255, 255, 0.1)',
  }),
}))

interface StyledTabProps {
  $size: GameTabsSize
  $variant: GameTabsVariant
  $selected: boolean
  $disabled: boolean
  $glowColor: string
  $fullWidth: boolean
}

const StyledTab = styled(motion.button, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledTabProps>(({ $size, $variant, $selected, $disabled, $glowColor, $fullWidth }) => {
  const config = sizeConfig[$size]

  const baseStyles = {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    gap: config.gap,
    padding: config.padding,
    fontFamily: '"Rajdhani", var(--game-font-heading)',
    fontSize: config.fontSize,
    fontWeight: 600,
    letterSpacing: '0.02em',
    border: 'none',
    background: 'transparent',
    cursor: $disabled ? 'not-allowed' : 'pointer',
    outline: 'none',
    transition: [
      'color var(--game-transition-fast) ease',
      'background-color var(--game-transition-fast) ease',
      'border-color var(--game-transition-fast) ease',
      'box-shadow var(--game-transition-fast) ease',
    ].join(', '),
    position: 'relative' as const,
    flex: $fullWidth ? 1 : 'none',
    opacity: $disabled ? 0.5 : 1,
    touchAction: 'manipulation',

    '& svg': {
      fontSize: config.iconSize,
    },

    '&:focus-visible': {
      outline: `2px solid ${$glowColor}`,
      outlineOffset: '2px',
    },
  }

  const getVariantStyles = () => {
    switch ($variant) {
      case 'pills':
        return {
          borderRadius: 'var(--game-radius-sm)',
          background: $selected
            ? $glowColor
            : 'color-mix(in srgb, var(--game-text-primary) 5%, transparent)',
          color: $selected ? 'var(--game-text-on-primary, #0a0e1a)' : 'var(--game-text-muted)',
          boxShadow: $selected ? `0 4px 12px ${$glowColor}40` : 'none',

          '&:hover:not(:disabled)': {
            background: $selected
              ? $glowColor
              : 'color-mix(in srgb, var(--game-text-primary) 10%, transparent)',
            color: $selected
              ? 'var(--game-text-on-primary, #0a0e1a)'
              : 'var(--game-text-primary)',
          },
        }

      case 'contained':
        return {
          borderRadius: 'var(--game-radius-sm)',
          background: $selected ? `${$glowColor}25` : 'transparent',
          color: $selected ? $glowColor : 'var(--game-text-muted)',
          border: $selected ? `1px solid ${$glowColor}40` : '1px solid transparent',

          '&:hover:not(:disabled)': {
            background: $selected
              ? `${$glowColor}25`
              : 'color-mix(in srgb, var(--game-text-primary) 5%, transparent)',
            color: $selected ? $glowColor : 'var(--game-text-primary)',
          },
        }

      case 'standard':
      default:
        return {
          background: 'transparent',
          borderRadius: 0,
          color: $selected ? $glowColor : 'var(--game-text-muted)',
          borderBottom: $selected ? `2px solid ${$glowColor}` : '2px solid transparent',
          marginBottom: '-1px',

          '&:hover:not(:disabled)': {
            color: $selected ? $glowColor : 'var(--game-text-primary)',
            background: 'color-mix(in srgb, var(--game-text-primary) 5%, transparent)',
          },
        }
    }
  }

  return {
    ...baseStyles,
    ...getVariantStyles(),
  }
})

const Badge = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameTabsSize; $glowColor: string }>(({ $size, $glowColor }) => {
  const config = sizeConfig[$size]
  return {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    minWidth: '18px',
    height: '18px',
    padding: '0 5px',
    borderRadius: '9px',
    background: $glowColor,
    color: 'var(--game-text-on-primary, #0a0e1a)',
    fontSize: config.badgeSize,
    fontWeight: 600,
    fontFamily: '"Rajdhani", var(--game-font-heading)',
  }
})

const TabPanelWrapper = styled(motion.div)({
  width: '100%',
})

// =============================================================================
// TAB PANEL COMPONENT
// =============================================================================

export const GameTabPanel = forwardRef<HTMLDivElement, GameTabPanelProps>(
  function GameTabPanel(
    {
      value,
      selectedValue,
      children,
      keepMounted = false,
      className,
      groupId,
    },
    ref
  ) {
    const isSelected = value === selectedValue
    const panelId = groupId ? `${groupId}-panel-${value}` : undefined
    const tabId = groupId ? `${groupId}-tab-${value}` : undefined

    if (!isSelected && !keepMounted) {
      return null
    }

    return (
      <AnimatePresence mode="wait">
        {isSelected && (
          <TabPanelWrapper
            ref={ref}
            className={className}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -10 }}
            transition={{ duration: 0.2 }}
            role="tabpanel"
            id={panelId}
            aria-labelledby={tabId}
            aria-hidden={!isSelected}
            style={{ display: isSelected ? 'block' : 'none' }}
          >
            {children}
          </TabPanelWrapper>
        )}
      </AnimatePresence>
    )
  }
)

// =============================================================================
// TABS COMPONENT
// =============================================================================

export const GameTabs = forwardRef<HTMLDivElement, GameTabsProps>(
  function GameTabs(
    {
      tabs,
      value,
      onChange,
      size = 'md',
      variant = 'standard',
      fullWidth = false,
      glowColor = 'var(--game-primary)',
      className,
      agentId,
      agentName,
    },
    ref
  ) {
    const generatedId = useId().replace(/:/g, '')
    const groupId = agentId || `game-tabs-${generatedId}`
    const tabRefs = useRef<Array<HTMLButtonElement | null>>([])
    const enabledTabs = useMemo(
      () => tabs.map((tab, index) => ({ tab, index })).filter(({ tab }) => !tab.disabled),
      [tabs]
    )

    const focusAndSelectTab = useCallback((nextIndex: number) => {
      const nextTab = tabs[nextIndex]
      if (!nextTab || nextTab.disabled) {
        return
      }
      tabRefs.current[nextIndex]?.focus()
      onChange(nextTab.value)
    }, [onChange, tabs])

    const handleTabKeyDown = useCallback((event: React.KeyboardEvent<HTMLButtonElement>, index: number) => {
      if (!enabledTabs.length) {
        return
      }

      const currentEnabledIndex = enabledTabs.findIndex(({ index: enabledIndex }) => enabledIndex === index)
      if (currentEnabledIndex === -1) {
        return
      }

      if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
        event.preventDefault()
        const next = enabledTabs[(currentEnabledIndex + 1) % enabledTabs.length]
        focusAndSelectTab(next.index)
        return
      }

      if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
        event.preventDefault()
        const next = enabledTabs[(currentEnabledIndex - 1 + enabledTabs.length) % enabledTabs.length]
        focusAndSelectTab(next.index)
        return
      }

      if (event.key === 'Home') {
        event.preventDefault()
        focusAndSelectTab(enabledTabs[0].index)
        return
      }

      if (event.key === 'End') {
        event.preventDefault()
        focusAndSelectTab(enabledTabs[enabledTabs.length - 1].index)
      }
    }, [enabledTabs, focusAndSelectTab])

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'tabs',
      'data-size': size,
      'data-variant': variant,
      'data-value': value,
      'data-group-id': groupId,
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
    }

    return (
      <TabsContainer
        ref={ref}
        $variant={variant}
        $fullWidth={fullWidth}
        className={className}
        role="tablist"
        {...agentDataAttrs}
      >
        {tabs.map((tab, index) => (
          <StyledTab
            key={tab.value}
            ref={(element: HTMLButtonElement | null) => {
              tabRefs.current[index] = element
            }}
            $size={size}
            $variant={variant}
            $selected={tab.value === value}
            $disabled={!!tab.disabled}
            $glowColor={glowColor}
            $fullWidth={fullWidth}
            onClick={() => !tab.disabled && onChange(tab.value)}
            onKeyDown={(event) => handleTabKeyDown(event, index)}
            type="button"
            disabled={tab.disabled}
            id={`${groupId}-tab-${tab.value}`}
            role="tab"
            aria-selected={tab.value === value}
            aria-controls={`${groupId}-panel-${tab.value}`}
            aria-disabled={tab.disabled}
            tabIndex={tab.value === value ? 0 : -1}
            whileHover={!tab.disabled ? { scale: 1.02 } : undefined}
            whileTap={!tab.disabled ? { scale: 0.98 } : undefined}
          >
            {tab.icon}
            {tab.label}
            {tab.badge !== undefined && tab.badge > 0 && (
              <Badge $size={size} $glowColor={glowColor}>
                {tab.badge > 99 ? '99+' : tab.badge}
              </Badge>
            )}
          </StyledTab>
        ))}
      </TabsContainer>
    )
  }
)

export default GameTabs
