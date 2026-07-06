import React, { forwardRef, useCallback, useState } from 'react'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import {
  Box,
  BoxProps,
  IconButton,
  Skeleton,
  Typography,
  styled
} from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GamePanel Component
 *
 * A video game-styled panel container for page sections.
 * Features optional header bar, collapsible sections, and tabs.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GamePanelVariant = 'default' | 'elevated' | 'sunken' | 'bordered'

export interface GamePanelTab {
  id: string
  label: string
  icon?: React.ReactNode
  disabled?: boolean
}

export interface GamePanelProps extends Omit<BoxProps, 'title'> {
  /** Visual variant of the panel */
  variant?: GamePanelVariant
  /** Panel title */
  title?: React.ReactNode
  /** Subtitle or description */
  subtitle?: string
  /** Icon to show in header */
  icon?: React.ReactNode
  /** Actions to show in header (right side) */
  actions?: React.ReactNode
  /** Whether the panel is collapsible */
  collapsible?: boolean
  /** Default collapsed state */
  defaultCollapsed?: boolean
  /** Controlled collapsed state */
  collapsed?: boolean
  /** Callback when collapse state changes */
  onCollapsedChange?: (collapsed: boolean) => void
  /** Tabs configuration */
  tabs?: GamePanelTab[]
  /** Active tab ID */
  activeTab?: string
  /** Callback when tab changes */
  onTabChange?: (tabId: string) => void
  /** Whether the panel is in loading state */
  loading?: boolean
  /** Custom glow color for accents */
  glowColor?: string
  /** Whether to show the header section */
  showHeader?: boolean
  /** Footer content */
  footer?: React.ReactNode
  /** Whether to disable padding */
  noPadding?: boolean
  /** Maximum height (enables scroll) */
  maxHeight?: string | number
  /**
   * Semantic element for the panel title. Defaults to `h2` because GamePanel
   * is the platform's canonical "section card" — the visitor's eye reads it
   * as a heading, and document-outline tooling should too. Pass `h3` / `h4`
   * for nested panels under a deeper anchor. Pre-fix the title rendered as
   * a bare `<p>` (Typography default) so workspace surfaces like
   * AgentStatsPage / AgentViewPage had zero semantic headings despite
   * showing 3+ visible ones.
   */
  titleComponent?: 'h2' | 'h3' | 'h4' | 'h5' | 'h6'

  // Agent accessibility props
  /** Unique identifier for agent interaction */
  agentId?: string
  /** Human-readable name for agent interaction */
  agentName?: string
  /** Section/region type for agent context */
  agentSection?: string
  /** Additional agent context data */
  agentContext?: Record<string, string>
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledPanelProps {
  $variant: GamePanelVariant
  $glowColor: string
  $maxHeight?: string | number
}

const StyledPanel = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledPanelProps>(({ $variant, $glowColor, $maxHeight }) => {
  // Variant-based backgrounds using CSS variables
  const getBackground = () => {
    switch ($variant) {
      case 'elevated':
        return 'var(--game-surface-dark)'
      case 'sunken':
        return 'var(--game-surface-dark)'
      case 'bordered':
        return 'var(--game-surface-transparent)'
      default:
        return 'var(--game-surface-medium)'
    }
  }

  // Border styles using CSS variables
  const getBorder = () => {
    switch ($variant) {
      case 'bordered':
        return `1px solid ${$glowColor}30`
      default:
        return '1px solid var(--game-border-subtle)'
    }
  }

  return {
    position: 'relative',
    background: getBackground(),
    border: getBorder(),
    borderRadius: 'var(--game-radius-lg)',
    overflow: 'hidden',
    backdropFilter: 'blur(var(--game-blur-strong))',
    WebkitBackdropFilter: 'blur(var(--game-blur-strong))',
    boxShadow: 'var(--game-shadow-elevated)',

    // Max height with scroll
    ...($maxHeight && {
      maxHeight: typeof $maxHeight === 'number' ? `${$maxHeight}px` : $maxHeight,
      display: 'flex',
      flexDirection: 'column',
    }),
  }
})

const PanelHeader = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string; $hasSubtitle: boolean }>(({
  $glowColor,
  $hasSubtitle,
}) => ({
  display: 'flex',
  alignItems: $hasSubtitle ? 'flex-start' : 'center',
  justifyContent: 'space-between',
  padding: 'var(--game-space-lg) var(--game-space-xl)',
  borderBottom: '1px solid var(--game-border-subtle)',
  background: `linear-gradient(180deg, ${$glowColor}08 0%, transparent 100%)`,
}))

const HeaderLeft = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: 'var(--game-space-md)',
  flex: 1,
  minWidth: 0,
})

const HeaderIcon = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: '40px',
  height: '40px',
  borderRadius: 'var(--game-radius-sm)',
  background: `${$glowColor}15`,
  border: `1px solid ${$glowColor}30`,
  color: $glowColor,
  '& svg': {
    fontSize: '22px',
  },
}))

const HeaderTitleArea = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: '2px', // Intentionally tight for title/subtitle pairing
  minWidth: 0,
})

const HeaderTitle = styled(Typography)({
  fontFamily: 'var(--game-font-heading)',
  fontWeight: 600,
  fontSize: '1.125rem',
  letterSpacing: '0.02em',
  color: 'var(--game-text-primary)',
  whiteSpace: 'nowrap',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
})

const HeaderSubtitle = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.8rem',
  color: 'var(--game-text-muted)',
  whiteSpace: 'nowrap',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
})

const HeaderActions = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: 'var(--game-space-sm)',
  marginLeft: 'var(--game-space-lg)',
  flexShrink: 0,
})

const CollapseButton = styled(IconButton, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  color: 'var(--game-text-muted)',
  padding: 'var(--game-space-xs)',
  transition: [
    'color var(--game-transition-fast) ease',
    'background-color var(--game-transition-fast) ease',
  ].join(', '),
  '&:hover': {
    color: $glowColor,
    background: `${$glowColor}15`,
  },
}))

const TabsContainer = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: 'var(--game-space-xs)',
  padding: 'var(--game-space-sm) var(--game-space-xl)',
  borderBottom: '1px solid var(--game-border-subtle)',
  background: 'var(--game-surface-dark)',
  overflowX: 'auto',
  '&::-webkit-scrollbar': {
    height: '4px',
  },
  '&::-webkit-scrollbar-thumb': {
    background: `${$glowColor}40`,
    borderRadius: '2px',
  },
}))

const Tab = styled('button', {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $active: boolean; $disabled: boolean; $glowColor: string }>(({
  $active,
  $disabled,
  $glowColor,
}) => ({
  display: 'flex',
  alignItems: 'center',
  gap: 'var(--game-space-sm)',
  padding: 'var(--game-space-sm) var(--game-space-lg)',
  borderRadius: 'var(--game-radius-sm)',
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.875rem',
  fontWeight: 500,
  letterSpacing: '0.02em',
  color: $active ? $glowColor : 'var(--game-text-muted)',
  background: $active ? `${$glowColor}15` : 'transparent',
  border: $active ? `1px solid ${$glowColor}40` : '1px solid transparent',
  cursor: $disabled ? 'not-allowed' : 'pointer',
  opacity: $disabled ? 0.4 : 1,
  whiteSpace: 'nowrap',
  transition: [
    'color var(--game-transition-fast) ease',
    'background-color var(--game-transition-fast) ease',
    'border-color var(--game-transition-fast) ease',
  ].join(', '),
  touchAction: 'manipulation',

  '& svg': {
    fontSize: '18px',
  },

  '&:focus-visible': {
    outline: `2px solid ${$glowColor}`,
    outlineOffset: '2px',
  },

  '&:hover': !$disabled ? {
    background: `${$glowColor}10`,
    color: $glowColor,
  } : {},
}))

const PanelContent = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $noPadding: boolean; $hasScroll: boolean }>(({
  $noPadding,
  $hasScroll,
}) => ({
  padding: $noPadding ? 0 : 'var(--game-space-xl)',
  overflow: 'hidden',
  ...($hasScroll && {
    flex: 1,
    overflowY: 'auto',
    '&::-webkit-scrollbar': {
      width: '6px',
    },
    '&::-webkit-scrollbar-track': {
      background: 'var(--game-surface-dark)',
    },
    '&::-webkit-scrollbar-thumb': {
      background: 'var(--game-border-medium)',
      borderRadius: '3px',
      '&:hover': {
        background: 'var(--game-border-bright)',
      },
    },
  }),
}))

const PanelFooter = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  padding: 'var(--game-space-md) var(--game-space-xl)',
  borderTop: '1px solid var(--game-border-subtle)',
  background: `linear-gradient(0deg, ${$glowColor}05 0%, transparent 100%)`,
}))

const LoadingSkeleton = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: 'var(--game-space-md)',
  padding: 'var(--game-space-xl)',
})

// =============================================================================
// COMPONENT
// =============================================================================

export const GamePanel = forwardRef<HTMLDivElement, GamePanelProps>(function GamePanel(
  {
    variant = 'default',
    title,
    titleComponent = 'h2',
    subtitle,
    icon,
    actions,
    collapsible = false,
    defaultCollapsed = false,
    collapsed: controlledCollapsed,
    onCollapsedChange,
    tabs,
    activeTab,
    onTabChange,
    loading = false,
    glowColor = 'var(--game-primary)',
    showHeader = true,
    footer,
    noPadding = false,
    maxHeight,
    children,
    // Agent accessibility props
    agentId,
    agentName,
    agentSection,
    agentContext,
    ...props
  },
  ref
) {
  // Internal collapse state
  const [internalCollapsed, setInternalCollapsed] = useState(defaultCollapsed)

  // Use controlled or uncontrolled collapse
  const isCollapsed = controlledCollapsed !== undefined ? controlledCollapsed : internalCollapsed

  const handleToggleCollapse = useCallback(() => {
    const newValue = !isCollapsed
    setInternalCollapsed(newValue)
    onCollapsedChange?.(newValue)
  }, [isCollapsed, onCollapsedChange])

  const handleTabClick = useCallback((tabId: string, disabled?: boolean) => {
    if (!disabled && onTabChange) {
      onTabChange(tabId)
    }
  }, [onTabChange])

  const hasHeader = showHeader && (title || actions || collapsible)
  const hasTabs = tabs && tabs.length > 0

  // Build agent data attributes
  const agentDataAttrs: Record<string, string | undefined> = {
    'data-game-component': 'panel',
    'data-variant': variant,
    'data-collapsed': isCollapsed ? 'true' : 'false',
    'data-collapsible': collapsible ? 'true' : 'false',
    'data-loading': loading ? 'true' : 'false',
    'data-has-tabs': hasTabs ? 'true' : 'false',
    ...(activeTab && { 'data-active-tab': activeTab }),
    ...(agentId && { 'data-agent-id': agentId }),
    ...(agentName && { 'data-agent-name': agentName }),
    ...(agentSection && { 'data-agent-section': agentSection }),
    ...Object.fromEntries(
      Object.entries(agentContext || {}).map(([k, v]) => [`data-agent-${k}`, v])
    ),
  }

  // Extract title text for aria-label if it's a string
  const titleText = typeof title === 'string' ? title : undefined

  return (
    <StyledPanel
      ref={ref}
      $variant={variant}
      $glowColor={glowColor}
      $maxHeight={maxHeight}
      role="region"
      aria-label={titleText || agentName}
      aria-expanded={collapsible ? !isCollapsed : undefined}
      aria-busy={loading}
      {...agentDataAttrs}
      {...props}
    >
      {/* Header */}
      {hasHeader && (
        <PanelHeader $glowColor={glowColor} $hasSubtitle={!!subtitle}>
          <HeaderLeft>
            {icon && (
              <HeaderIcon $glowColor={glowColor}>
                {icon}
              </HeaderIcon>
            )}
            {(title || subtitle) && (
              <HeaderTitleArea>
                {title && (
                  <HeaderTitle component={titleComponent}>{title}</HeaderTitle>
                )}
                {subtitle && <HeaderSubtitle>{subtitle}</HeaderSubtitle>}
              </HeaderTitleArea>
            )}
          </HeaderLeft>

          <HeaderActions>
            {actions}
            {collapsible && (
              <CollapseButton
                $glowColor={glowColor}
                onClick={handleToggleCollapse}
                size="small"
              >
                {isCollapsed ? <ExpandMoreIcon /> : <ExpandLessIcon />}
              </CollapseButton>
            )}
          </HeaderActions>
        </PanelHeader>
      )}

      {/* Tabs */}
      {hasTabs && !isCollapsed && (
        <TabsContainer $glowColor={glowColor}>
          {tabs.map((tab) => (
            <Tab
              key={tab.id}
              $active={activeTab === tab.id}
              $disabled={!!tab.disabled}
              $glowColor={glowColor}
              onClick={() => handleTabClick(tab.id, tab.disabled)}
              type="button"
              disabled={tab.disabled}
              role="tab"
              aria-selected={activeTab === tab.id}
              aria-disabled={tab.disabled}
              data-game-component="tab"
              data-tab-id={tab.id}
              data-active={activeTab === tab.id ? 'true' : 'false'}
              data-disabled={tab.disabled ? 'true' : 'false'}
            >
              {tab.icon}
              {tab.label}
            </Tab>
          ))}
        </TabsContainer>
      )}

      {/* Content */}
      {!isCollapsed && (
        <PanelContent $noPadding={noPadding} $hasScroll={!!maxHeight}>
          {loading ? (
            <LoadingSkeleton>
              <Skeleton
                variant="rectangular"
                height={40}
                sx={{ bgcolor: 'var(--game-border-subtle)', borderRadius: 'var(--game-radius-sm)' }}
              />
              <Skeleton
                variant="rectangular"
                height={80}
                sx={{ bgcolor: 'var(--game-border-subtle)', borderRadius: 'var(--game-radius-sm)' }}
              />
              <Skeleton
                variant="rectangular"
                height={60}
                sx={{ bgcolor: 'var(--game-border-subtle)', borderRadius: 'var(--game-radius-sm)' }}
              />
            </LoadingSkeleton>
          ) : (
            children
          )}
        </PanelContent>
      )}

      {/* Footer */}
      {footer && !isCollapsed && (
        <PanelFooter $glowColor={glowColor}>
          {footer}
        </PanelFooter>
      )}
    </StyledPanel>
  )
})

export default GamePanel
