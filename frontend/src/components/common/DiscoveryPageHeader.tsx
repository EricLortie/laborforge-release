import React from 'react'
import NavigateNextIcon from '@mui/icons-material/NavigateNext'
import {
  Box,
  Breadcrumbs,
  Link,
  SxProps,
  Theme,
  Typography
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
/**
 * DiscoveryPageHeader
 *
 * Standardized header component for discovery pages.
 * Provides consistent styling for page titles, descriptions, and breadcrumbs.
 *
 * Features:
 * - Game-themed title with glow effect
 * - Optional icon
 * - Description text
 * - Breadcrumb navigation
 * - Action buttons slot
 * - Responsive layout
 */



// =============================================================================
// TYPES
// =============================================================================

export interface BreadcrumbItem {
  /** Display label */
  label: string
  /** Navigation href (optional for current page) */
  href?: string
  /** Icon to show before label */
  icon?: React.ReactNode
}

export interface DiscoveryPageHeaderProps {
  /** Page title */
  title: string
  /** Description text */
  description?: string
  /** Icon to display next to title */
  icon?: React.ReactNode
  /** Breadcrumb items */
  breadcrumbs?: BreadcrumbItem[]
  /** Action buttons or controls */
  actions?: React.ReactNode
  /** Subtitle or eyebrow text */
  subtitle?: string
  /** Additional content below description */
  children?: React.ReactNode
  /** Title size variant */
  size?: 'sm' | 'md' | 'lg'
  /** Center align content */
  centered?: boolean
  /** Bottom margin */
  marginBottom?: number
  /** Additional styling */
  sx?: SxProps<Theme>
  /** Data attributes for analytics/testing */
  dataAttributes?: Record<string, string>
  /**
   * Semantic element for the title. Defaults to `h1` because most consumers
   * use this as a page-level header. Pass `h2` / `h3` when the header lives
   * inside a tab body or other surface that already owns the page h1 — this
   * avoids duplicate-h1 a11y failures (e.g. the Settings shell uses h1
   * "Settings" so the EcosystemSettings tab header must be h2).
   */
  titleComponent?: 'h1' | 'h2' | 'h3'
}

// =============================================================================
// CONSTANTS
// =============================================================================

const SIZE_STYLES = {
  sm: {
    title: 'h5',
    titleFontSize: '1.5rem',
    descFontSize: '0.9rem',
    iconSize: 28,
    mb: 3,
  },
  md: {
    title: 'h4',
    titleFontSize: '2rem',
    descFontSize: '1rem',
    iconSize: 36,
    mb: 4,
  },
  lg: {
    title: 'h3',
    titleFontSize: '2.5rem',
    descFontSize: '1.1rem',
    iconSize: 44,
    mb: 5,
  },
} as const

// =============================================================================
// COMPONENT
// =============================================================================

export function DiscoveryPageHeader({
  title,
  description,
  icon,
  breadcrumbs,
  actions,
  subtitle,
  children,
  size = 'md',
  centered = false,
  marginBottom,
  sx,
  dataAttributes = {},
  titleComponent = 'h1',
}: DiscoveryPageHeaderProps) {
  const styles = SIZE_STYLES[size]

  // Build data attributes
  const dataProps = Object.entries(dataAttributes).reduce(
    (acc, [key, value]) => ({
      ...acc,
      [`data-${key}`]: value,
    }),
    {}
  )

  return (
    <Box
      component="header"
      sx={{
        mb: marginBottom ?? styles.mb,
        textAlign: centered ? 'center' : 'left',
        ...sx,
      }}
      {...dataProps}
    >
      {/* Breadcrumbs */}
      {breadcrumbs && breadcrumbs.length > 0 && (
        <Breadcrumbs
          separator={<NavigateNextIcon fontSize="small" sx={{ color: 'var(--game-text-muted)' }} />}
          aria-label="breadcrumb"
          sx={{ mb: 2 }}
        >
          {breadcrumbs.map((crumb, index) => {
            const isLast = index === breadcrumbs.length - 1

            if (isLast || !crumb.href) {
              return (
                <Typography
                  key={index}
                  variant="body2"
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 0.5,
                    color: isLast ? 'var(--game-text-primary)' : 'var(--game-text-muted)',
                  }}
                  aria-current={isLast ? 'page' : undefined}
                >
                  {crumb.icon}
                  {crumb.label}
                </Typography>
              )
            }

            return (
              <Link
                key={index}
                component={RouterLink}
                to={crumb.href}
                underline="hover"
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 0.5,
                  color: 'var(--game-text-muted)',
                  '&:hover': {
                    color: 'var(--game-primary)',
                  },
                }}
              >
                {crumb.icon}
                {crumb.label}
              </Link>
            )
          })}
        </Breadcrumbs>
      )}

      {/* Subtitle/Eyebrow */}
      {subtitle && (
        <Typography
          variant="overline"
          sx={{
            display: 'block',
            color: 'var(--game-primary)',
            fontWeight: 600,
            letterSpacing: '0.1em',
            mb: 0.5,
          }}
        >
          {subtitle}
        </Typography>
      )}

      {/* Title Row */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'flex-start',
          justifyContent: centered ? 'center' : 'space-between',
          flexWrap: 'wrap',
          gap: 2,
          mb: description ? 1 : 0,
        }}
      >
        {/* Title with optional icon */}
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 1.5,
          }}
        >
          {icon && (
            <Box
              sx={{
                color: 'var(--game-primary)',
                display: 'flex',
                alignItems: 'center',
                '& > svg': {
                  fontSize: styles.iconSize,
                  filter: 'drop-shadow(0 0 8px var(--game-primary-glow))',
                },
              }}
            >
              {icon}
            </Box>
          )}
          <Typography
            variant={styles.title as 'h3' | 'h4' | 'h5'}
            component={titleComponent}
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontWeight: 700,
              fontSize: styles.titleFontSize,
              letterSpacing: '0.05em',
              textTransform: 'uppercase',
              color: 'var(--game-text-primary)',
              textShadow: '0 0 30px var(--game-primary-glow)',
              lineHeight: 1.2,
            }}
          >
            {title}
          </Typography>
        </Box>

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
      </Box>

      {/* Description */}
      {description && (
        <Typography
          variant="body1"
          sx={{
            color: 'var(--game-text-secondary)',
            fontSize: styles.descFontSize,
            maxWidth: centered ? 600 : 800,
            mx: centered ? 'auto' : 0,
            lineHeight: 1.6,
          }}
        >
          {description}
        </Typography>
      )}

      {/* Additional content */}
      {children}
    </Box>
  )
}

export default DiscoveryPageHeader
