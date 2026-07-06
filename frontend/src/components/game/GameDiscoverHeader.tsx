/**
 * GameDiscoverHeader Component
 *
 * A reusable game-themed header with tab navigation for discovery/listing pages.
 * Features:
 * - Compact title row with icon
 * - Tab-based navigation
 * - Optional actions area
 * - Responsive design
 */

import React, { useMemo } from 'react'
import NavigateNextIcon from '@mui/icons-material/NavigateNext'
import { Box, Typography, useMediaQuery, useTheme, styled } from '@mui/material'
import { Breadcrumbs, Link } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { GameTabs } from './GameTabs'
import type { GameTab } from './GameTabs'
import { GameTextField } from './GameTextField'

// =============================================================================
// TYPES
// =============================================================================

export type GameDiscoverHeaderSize = 'sm' | 'md' | 'lg'

export interface GameDiscoverHeaderTab {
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
  /** Requires authentication (will be hidden for unauthenticated users) */
  requiresAuth?: boolean
}

export interface GameDiscoverHeaderProps {
  /** Page title */
  title: string
  /** Icon to display next to title */
  icon?: React.ReactNode
  /** Short subtitle/description */
  subtitle?: string
  /** Alias for subtitle to match common page APIs */
  description?: string
  /** Optional breadcrumbs for index pages */
  breadcrumbs?: Array<{
    label: string
    href?: string
    icon?: React.ReactNode
  }>
  /** Tab configuration */
  tabs?: GameDiscoverHeaderTab[]
  /** Currently active tab value */
  activeTab?: string
  /** Tab change handler */
  onTabChange?: (value: string) => void
  /** Whether user is authenticated (for filtering auth-required tabs) */
  isAuthenticated?: boolean
  /** Action buttons or controls */
  actions?: React.ReactNode
  /** Size variant */
  size?: GameDiscoverHeaderSize
  /** Custom glow color for tabs */
  tabGlowColor?: string
  /** Additional className */
  className?: string
  /** Agent accessibility ID */
  agentId?: string
  /**
   * Puts title, subtitle, tabs, and optional search in a denser layout (one row on md+).
   * Reduces vertical gap vs the default stacked header + separate search card.
   */
  compact?: boolean
  /**
   * Inline search field (intended for use with `compact` so the search is not a separate full-width card).
   */
  search?: {
    value: string
    onChange: (value: string) => void
    placeholder?: string
    ariaLabel?: string
  }
}

// =============================================================================
// SIZE CONFIG
// =============================================================================

const SIZE_CONFIG = {
  sm: {
    titleFontSize: { xs: '1rem', sm: '1.25rem' },
    iconSize: { xs: 24, sm: 28 },
    subtitleFontSize: '0.75rem',
    tabSize: 'sm' as const,
    gap: 1.5,
  },
  md: {
    titleFontSize: { xs: '1.25rem', sm: '1.5rem', md: '1.75rem' },
    iconSize: { xs: 28, sm: 36 },
    subtitleFontSize: '0.875rem',
    tabSize: 'md' as const,
    gap: 2,
  },
  lg: {
    titleFontSize: { xs: '1.5rem', sm: '1.75rem', md: '2rem' },
    iconSize: { xs: 32, sm: 40 },
    subtitleFontSize: '1rem',
    tabSize: 'md' as const,
    gap: 2.5,
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const HeaderContainer = styled(Box)({
  marginBottom: 'calc(var(--game-space-xl) + var(--game-space-xs))',
})

const TitleRow = styled(Box)({
  display: 'flex',
  alignItems: 'flex-start',
  justifyContent: 'space-between',
  flexWrap: 'wrap',
  gap: 'var(--game-space-md)',
  marginBottom: 'var(--game-space-lg)',
})

const TitleGroup = styled(Box)({
  display: 'flex',
  alignItems: 'flex-start',
  gap: 'var(--game-space-sm)',
  minWidth: 0,
  flex: 1,
})

const TabsContainer = styled(Box)({
  borderBottom: '1px solid var(--game-border-subtle)',
  paddingTop: 'var(--game-space-xs)',
})

// =============================================================================
// COMPONENT
// =============================================================================

export function GameDiscoverHeader({
  title,
  icon,
  subtitle,
  description,
  breadcrumbs,
  tabs,
  activeTab,
  onTabChange,
  isAuthenticated = false,
  actions,
  size = 'md',
  tabGlowColor,
  className,
  agentId,
  compact = false,
  search,
}: GameDiscoverHeaderProps) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'))
  const config = SIZE_CONFIG[compact ? 'sm' : size]

  // Filter tabs based on authentication
  const visibleTabs = useMemo(() => {
    if (!tabs) return []
    return tabs.filter(tab => !tab.requiresAuth || isAuthenticated)
  }, [tabs, isAuthenticated])

  // Convert to GameTab format
  const gameTabs: GameTab[] = useMemo(() => {
    return visibleTabs.map(tab => ({
      value: tab.value,
      label: tab.label,
      icon: tab.icon,
      disabled: tab.disabled,
      badge: tab.badge,
    }))
  }, [visibleTabs])

  const dataAttrs: Record<string, string | undefined> = {
    'data-game-component': 'discover-header',
    ...(agentId && { 'data-agent-id': agentId }),
  }

  const resolvedSubtitle = subtitle || description

  if (compact) {
    return (
      <Box
        className={className}
        {...dataAttrs}
        sx={{
          mb: 1.5,
          pb: 1.25,
          borderBottom: '1px solid var(--game-border-subtle)',
        }}
      >
        {breadcrumbs && breadcrumbs.length > 0 && (
        <Breadcrumbs
          separator={<NavigateNextIcon fontSize="small" sx={{ color: 'var(--game-text-muted)' }} />}
          aria-label="breadcrumb"
          sx={{ mb: 1.25 }}
        >
          {breadcrumbs.map((crumb, index) => {
            const isLast = index === breadcrumbs.length - 1
            if (isLast || !crumb.href) {
              return (
                <Typography
                  key={`${crumb.label}-${index}`}
                  variant="body2"
                  sx={{ display: 'flex', alignItems: 'center', gap: 0.5, color: isLast ? 'var(--game-text-primary)' : 'var(--game-text-muted)' }}
                  aria-current={isLast ? 'page' : undefined}
                >
                  {crumb.icon}
                  {crumb.label}
                </Typography>
              )
            }
            return (
              <Link
                key={`${crumb.label}-${index}`}
                component={RouterLink}
                to={crumb.href}
                underline="hover"
                sx={{ display: 'flex', alignItems: 'center', gap: 0.5, color: 'var(--game-text-muted)', '&:hover': { color: 'var(--game-primary)' } }}
              >
                {crumb.icon}
                {crumb.label}
              </Link>
            )
          })}
        </Breadcrumbs>
        )}

        <Box
          sx={{
            display: 'flex',
            flexDirection: { xs: 'column', md: 'row' },
            alignItems: { md: 'center' },
            gap: { xs: 1.25, md: 1.5 },
            flexWrap: 'wrap',
            rowGap: 1.25,
          }}
        >
          <Box
            sx={{
              display: 'flex',
              alignItems: 'flex-start',
              gap: 1,
              minWidth: 0,
              flex: { md: '0 1 auto' },
              maxWidth: { md: 'min(100%, 42%)' },
              order: { xs: 0, md: 0 },
            }}
          >
            {icon && (
              <Box
                sx={{
                  fontSize: config.iconSize,
                  color: 'var(--game-primary)',
                  filter: 'drop-shadow(0 0 10px var(--game-primary-glow))',
                  display: 'flex',
                  alignItems: 'center',
                  flexShrink: 0,
                  mt: 0.25,
                  '& > svg': { fontSize: 'inherit' },
                }}
              >
                {icon}
              </Box>
            )}
            <Box sx={{ minWidth: 0, flex: 1 }}>
              <Box
                sx={{
                  display: 'flex',
                  flexDirection: { xs: 'column', sm: 'row' },
                  flexWrap: 'wrap',
                  alignItems: { sm: 'baseline' },
                  columnGap: 1.25,
                  rowGap: 0.25,
                }}
              >
                <Typography
                  variant="h4"
                  component="h1"
                  sx={{
                    fontFamily: 'var(--game-font-heading)',
                    fontWeight: 700,
                    letterSpacing: '0.04em',
                    textTransform: 'uppercase',
                    color: 'var(--game-text-primary)',
                    textShadow: '0 0 12px var(--game-primary-glow)',
                    fontSize: config.titleFontSize,
                    lineHeight: 1.15,
                  }}
                >
                  {title}
                </Typography>
                {resolvedSubtitle && (
                  <Typography
                    component="p"
                    variant="body2"
                    sx={{
                      m: 0,
                      color: 'var(--game-text-secondary)',
                      fontSize: config.subtitleFontSize,
                      lineHeight: 1.35,
                    }}
                  >
                    {resolvedSubtitle}
                  </Typography>
                )}
              </Box>
            </Box>
          </Box>

          {gameTabs.length > 1 && activeTab && onTabChange && (
            <Box
              sx={{
                flex: { md: '1 1 0' },
                minWidth: 0,
                order: { xs: 2, md: 1 },
              }}
            >
              <Box
                sx={{
                  overflowX: { xs: 'auto', md: 'visible' },
                  pb: 0.5,
                  mx: { xs: -0.5, md: 0 },
                  px: { xs: 0.5, md: 0 },
                }}
              >
                <GameTabs
                  tabs={gameTabs}
                  value={activeTab}
                  onChange={onTabChange}
                  variant="standard"
                  size="sm"
                  fullWidth={isMobile}
                  glowColor={tabGlowColor}
                  agentId={agentId ? `${agentId}-tabs` : undefined}
                />
              </Box>
            </Box>
          )}

          {search && (
            <Box
              sx={{
                width: { xs: '100%', md: 300 },
                flexShrink: 0,
                order: { xs: 1, md: 2 },
              }}
            >
              <GameTextField
                fullWidth
                gameVariant="search"
                placeholder={search.placeholder || 'Search...'}
                value={search.value}
                onChange={(e) => search.onChange(e.target.value)}
                glowColor="var(--game-primary)"
                inputProps={{
                  'aria-label': search.ariaLabel || search.placeholder?.replace('...', '') || 'Search',
                }}
              />
            </Box>
          )}

          {actions && (
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                gap: 1,
                order: { xs: 3, md: 3 },
                width: { xs: '100%', md: 'auto' },
                justifyContent: { xs: 'flex-start', md: 'flex-end' },
                flex: { md: '0 0 auto' },
              }}
            >
              {actions}
            </Box>
          )}
        </Box>
      </Box>
    )
  }

  return (
    <HeaderContainer className={className} {...dataAttrs}>
      {/* Breadcrumbs */}
      {breadcrumbs && breadcrumbs.length > 0 && (
        <Breadcrumbs
          separator={<NavigateNextIcon fontSize="small" sx={{ color: 'var(--game-text-muted)' }} />}
          aria-label="breadcrumb"
          sx={{ mb: 1.5 }}
        >
          {breadcrumbs.map((crumb, index) => {
            const isLast = index === breadcrumbs.length - 1
            if (isLast || !crumb.href) {
              return (
                <Typography
                  key={`${crumb.label}-${index}`}
                  variant="body2"
                  sx={{ display: 'flex', alignItems: 'center', gap: 0.5, color: isLast ? 'var(--game-text-primary)' : 'var(--game-text-muted)' }}
                  aria-current={isLast ? 'page' : undefined}
                >
                  {crumb.icon}
                  {crumb.label}
                </Typography>
              )
            }
            return (
              <Link
                key={`${crumb.label}-${index}`}
                component={RouterLink}
                to={crumb.href}
                underline="hover"
                sx={{ display: 'flex', alignItems: 'center', gap: 0.5, color: 'var(--game-text-muted)', '&:hover': { color: 'var(--game-primary)' } }}
              >
                {crumb.icon}
                {crumb.label}
              </Link>
            )
          })}
        </Breadcrumbs>
      )}

      {/* Title Row */}
      <TitleRow>
        <TitleGroup>
          {icon && (
            <Box
              sx={{
                fontSize: config.iconSize,
                color: 'var(--game-primary)',
                filter: 'drop-shadow(0 0 10px var(--game-primary-glow))',
                display: 'flex',
                alignItems: 'center',
                '& > svg': {
                  fontSize: 'inherit',
                },
              }}
            >
              {icon}
            </Box>
          )}
          <Box sx={{ maxWidth: '72ch' }}>
            <Typography
              variant="h4"
              component="h1"
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontWeight: 700,
                letterSpacing: '0.03em',
                textTransform: 'uppercase',
                color: 'var(--game-text-primary)',
                textShadow: '0 0 20px var(--game-primary-glow)',
                fontSize: config.titleFontSize,
                lineHeight: 1.2,
              }}
            >
              {title}
            </Typography>
            {resolvedSubtitle && (
              <Typography
                variant="body2"
                sx={{
                  color: 'var(--game-text-secondary)',
                  fontSize: config.subtitleFontSize,
                  display: 'block',
                  mt: 0.25,
                  maxWidth: '72ch',
                }}
              >
                {resolvedSubtitle}
              </Typography>
            )}
          </Box>
        </TitleGroup>

        {/* Actions */}
        {actions && (
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 1,
            }}
          >
            {actions}
          </Box>
        )}
      </TitleRow>

      {/* Tab Navigation */}
      {gameTabs.length > 1 && activeTab && onTabChange && (
        <TabsContainer>
          <GameTabs
            tabs={gameTabs}
            value={activeTab}
            onChange={onTabChange}
            variant="standard"
            size={isMobile ? 'sm' : config.tabSize}
            glowColor={tabGlowColor}
            agentId={agentId ? `${agentId}-tabs` : undefined}
          />
        </TabsContainer>
      )}
    </HeaderContainer>
  )
}

export default GameDiscoverHeader
