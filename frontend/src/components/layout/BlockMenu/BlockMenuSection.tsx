import React, { memo, useEffect, useRef } from 'react'
import ChevronRightIcon from '@mui/icons-material/ChevronRight'
import {
  Box,
  Button,
  Collapse,
  Grid,
  IconButton,
  Typography,
  alpha,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { navigateWithIntent } from '../../../utils/navigationLoading'
import { BlockMenuItem } from './BlockMenuItem'
import type { BlockMenuItemProps } from './BlockMenuItem'
import { GameChip, GameTooltip } from '../../game'
/**
 * BlockMenuSection Component
 * 
 * Collapsible section with header button and grid of menu items
 * Expander at TOP (not right), colored left border, one-at-a-time expand
 */

export interface BlockMenuSectionProps {
  /**
   * Unique section ID (used for data attributes and state)
   */
  sectionId: string;
  
  /**
   * Section title
   */
  title: string;
  
  /**
   * Section icon
   */
  icon: React.ReactNode;
  
  /**
   * Array of menu items
   */
  items: Omit<BlockMenuItemProps, 'size'>[];
  
  /**
   * Section accent color (for left border and highlights)
   */
  color: string;
  
  /**
   * Whether this section is expanded
   */
  expanded: boolean;
  
  /**
   * Toggle handler
   */
  onToggle: () => void;
  
  /**
   * Whether this section contains the active route
   */
  active?: boolean;
  
  /**
   * Grid columns for items (responsive)
   */
  gridColumns?: {
    xs?: number;
    sm?: number;
    md?: number;
    lg?: number;
    xl?: number;
  };
  
  /**
   * Size mode (normal or large for VR)
   */
  size?: 'normal' | 'large';
  
  /**
   * Whether the parent sidebar is collapsed (icon-only mode)
   */
  collapsed?: boolean;
  
  /**
   * Optional badge count (e.g., unread notifications)
   * If provided, shows badge instead of item count
   */
  badge?: number;

  /**
   * Optional navigation path for the section header (link section mode).
   */
  path?: string;

  /**
   * Optional description text for the section header (link section mode).
   */
  description?: string;

  /**
   * Whether this section is collapsible (default true).
   * If false, the header behaves as a navigation item and the grid is not rendered.
   */
  collapsible?: boolean;
}

/**
 * BlockMenuSection - Collapsible section with grid of items
 * 
 * Features:
 * - Expander button AT TOP of section (full-width)
 * - Chevron rotates 90° when expanded
 * - Colored left border (4px) for visual identity
 * - ARIA-correct (aria-expanded, aria-controls, role="region")
 * - Grid of BlockMenuItem components when expanded
 * - NO MARGINS between sections (only internal padding)
 * - One section open at a time (controlled by parent)
 * - Keyboard navigation support
 * - Reduced motion support
 * 
 * @example
 * ```tsx
 * <BlockMenuSection
 *   sectionId="people"
 *   title="People"
 *   icon={<PeopleIcon />}
 *   items={[...]}
 *   color="#4CAF50"
 *   expanded={true}
 *   onToggle={() => toggle('people')}
 *   active={true}
 * />
 * ```
 */
export const BlockMenuSection = memo<BlockMenuSectionProps>(({
  sectionId,
  title,
  icon,
  items,
  color,
  expanded,
  onToggle,
  active = false,
  gridColumns = { xs: 12, sm: 12, md: 12, lg: 12, xl: 12 }, // Full width (12/12 = 1 per row)
  size = 'normal',
  collapsed = false,
  badge,
  path,
  description,
  collapsible = true,
}) => {
  const theme = useTheme();
  const navigate = useNavigate();
  const headerRef = useRef<HTMLButtonElement>(null);
  
  // Detect large UI mode
  const isLargeUI = useMediaQuery(theme.breakpoints.up('xl'));
  const shouldUseLargeMode = size === 'large' || isLargeUI;

  // IDs for ARIA
  const headerId = `block-menu-header-${sectionId}`;
  const panelId = `block-menu-panel-${sectionId}`;

  // Filter visible items
  const visibleItems = items.filter(item => !item.disabled || item.active);
  const itemCount = visibleItems.length;
  
  // Only show badge if explicitly provided (e.g., notification count)
  const showBadge = badge !== undefined && badge !== null && badge > 0;

  // Auto-focus when expanded (for keyboard navigation)
  useEffect(() => {
    if (expanded && headerRef.current) {
      // Focus first item in grid when expanded
      // (Handled by parent focus manager)
    }
  }, [expanded]);

  // Handle keyboard navigation
  const handleKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      if (!collapsible && path) {
        navigateWithIntent(navigate, path);
        return;
      }
      onToggle();
    } else if (event.key === 'Escape' && expanded) {
      event.preventDefault();
      onToggle();
    }
  };

  // Icon-only mode when sidebar is collapsed
  if (collapsed) {
    return (
      <GameTooltip
        title={title}
        placement="right"
        arrow
        enterDelay={300}
        leaveDelay={0}
      >
        <Box
          sx={{
            m: 0,
            borderRadius: 0,
            position: 'relative',
          }}
        >
          <IconButton
            onClick={() => {
              if (!collapsible && path) {
                navigateWithIntent(navigate, path);
                return;
              }
              onToggle();
            }}
            data-lf-section={sectionId}
            aria-label={title}
            sx={{
              width: '100%',
              borderRadius: 0,
              borderLeft: `4px solid ${color}`,
              bgcolor: active ? 'rgba(0, 240, 255, 0.1)' : 'transparent',
              color: active ? 'var(--game-primary, #00F0FF)' : color,
              p: 2,
              transition: 'all 0.2s ease',
              '&:hover': {
                bgcolor: 'rgba(0, 240, 255, 0.15)',
                color: 'var(--game-primary, #00F0FF)',
              },
              '& > svg': {
                fontSize: 28,
                filter: active ? 'drop-shadow(0 0 4px var(--game-primary-glow, rgba(0, 240, 255, 0.4)))' : 'none',
              },
            }}
          >
            {icon}
          </IconButton>

          {/* Badge indicator (collapsed mode) */}
          {showBadge && (
            <Box
              sx={{
                position: 'absolute',
                top: 8,
                right: 8,
                width: 20,
                height: 20,
                borderRadius: '50%',
                bgcolor: 'var(--game-warning, #FFD700)',
                color: 'var(--game-surface-dark, #0A0F14)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontSize: '0.7rem',
                fontWeight: 700,
                fontFamily: 'var(--game-font-body, inherit)',
                border: '2px solid var(--game-surface-dark, #0A0F14)',
              }}
            >
              {badge}
            </Box>
          )}
        </Box>
      </GameTooltip>
    );
  }

  // Link section mode: section header navigates, no expandable panel/grid.
  if (!collapsible) {
    return (
      <Box
        sx={{
          m: 0,
          borderRadius: 0,
        }}
      >
        <Button
          ref={headerRef}
          fullWidth
          onClick={() => {
            if (path) navigateWithIntent(navigate, path);
          }}
          onKeyDown={handleKeyDown}
          id={headerId}
          data-lf-section={sectionId}
          aria-current={active ? 'page' : undefined}
          sx={{
            // Game UI styling for section headers
            p: shouldUseLargeMode ? 2.5 : 2,
            m: 0,
            minHeight: shouldUseLargeMode ? 64 : 56,
            borderRadius: 0,
            justifyContent: 'flex-start',
            textTransform: 'none',
            borderLeft: active ? '4px solid var(--game-primary, #00F0FF)' : `4px solid ${color}`,
            bgcolor: active ? 'rgba(0, 240, 255, 0.08)' : 'transparent',
            color: 'var(--game-text-primary, inherit)',
            transition: 'all 0.2s ease',
            '&:hover': {
              bgcolor: 'rgba(0, 240, 255, 0.12)',
              borderLeftColor: 'var(--game-primary, #00F0FF)',
            },
            '&:focus-visible': {
              outline: '2px solid var(--game-primary, #00F0FF)',
              outlineOffset: '-2px',
              zIndex: 1,
            },
            '@media (prefers-reduced-motion: reduce)': {
              transition: 'none',
            },
          }}
        >
          {/* Match internal layout grid, but without the chevron expander */}
          <Box
            sx={{
              display: 'grid',
              gridTemplateColumns: shouldUseLargeMode ? '32px 1fr auto' : '28px 1fr auto',
              gap: shouldUseLargeMode ? 1.5 : 1.25,
              width: '100%',
              alignItems: 'center',
            }}
          >
            {/* Chevron placeholder for alignment (no expander) */}
            <Box />

            {/* Icon + Title + optional description */}
            <Box sx={{ display: 'flex', gap: shouldUseLargeMode ? 1.5 : 1.25, alignItems: 'center', minWidth: 0 }}>
              <Box
                sx={{
                  fontSize: shouldUseLargeMode ? 32 : 28,
                  lineHeight: 1,
                  display: 'flex',
                  alignItems: 'center',
                  color: active ? 'var(--game-primary, #00F0FF)' : color,
                  '& > svg': {
                    fontSize: shouldUseLargeMode ? 32 : 28,
                    filter: active ? 'drop-shadow(0 0 4px var(--game-primary-glow, rgba(0, 240, 255, 0.4)))' : 'none',
                  },
                }}
              >
                {icon}
              </Box>
              <Box sx={{ minWidth: 0, textAlign: 'left' }}>
                <Typography
                  variant={shouldUseLargeMode ? 'h6' : 'subtitle1'}
                  fontWeight={600}
                  sx={{
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    fontSize: shouldUseLargeMode ? '1.25rem' : '1.05rem',
                    letterSpacing: '0.01em',
                    fontFamily: 'var(--game-font-heading, inherit)',
                    color: active ? 'var(--game-primary, #00F0FF)' : 'var(--game-text-primary, inherit)',
                  }}
                >
                  {title}
                </Typography>
                {description && (
                  <Typography
                    variant="body2"
                    sx={{
                      lineHeight: 1.2,
                      mt: 0.25,
                      color: 'var(--game-text-muted, text.secondary)',
                      fontFamily: 'var(--game-font-body, inherit)',
                    }}
                  >
                    {description}
                  </Typography>
                )}
              </Box>
            </Box>

            {/* Badge Chip (only shown when badge prop is provided) */}
            {showBadge && (
              <GameChip
                label={badge}
                size={shouldUseLargeMode ? 'medium' : 'small'}
                sx={{
                  height: shouldUseLargeMode ? 28 : 24,
                  bgcolor: 'var(--game-warning, #FFD700)',
                  color: 'var(--game-surface-dark, #0A0F14)',
                  fontWeight: 'bold',
                  fontFamily: 'var(--game-font-body, inherit)',
                  fontSize: shouldUseLargeMode ? '0.875rem' : '0.75rem',
                }}
              />
            )}
          </Box>
        </Button>
      </Box>
    );
  }

  return (
    <Box
      sx={{
        m: 0, // NO MARGIN between sections
        borderRadius: 0, // Square edges for stacking
      }}
    >
      {/* Section Header (clickable to expand/collapse) */}
      <Button
        ref={headerRef}
        fullWidth
        onClick={onToggle}
        onKeyDown={handleKeyDown}
        id={headerId}
        data-lf-section={sectionId}
        aria-expanded={expanded}
        aria-controls={panelId}
        sx={{
          p: shouldUseLargeMode ? 2.5 : 2,
          m: 0,
          minHeight: shouldUseLargeMode ? 64 : 56,
          borderRadius: 0,
          justifyContent: 'flex-start',
          textTransform: 'none',
          // Game UI styling - accent border changes on expanded/active
          borderLeft: expanded || active
            ? '4px solid var(--game-primary, #00F0FF)'
            : `4px solid ${color}`,
          bgcolor: expanded
            ? 'rgba(0, 240, 255, 0.1)'
            : active
              ? 'rgba(0, 240, 255, 0.05)'
              : 'transparent',
          color: 'var(--game-text-primary, inherit)',
          transition: 'all 0.2s ease',
          '&:hover': {
            bgcolor: 'rgba(0, 240, 255, 0.15)',
            borderLeftColor: 'var(--game-primary, #00F0FF)',
          },
          '&:focus-visible': {
            outline: '2px solid var(--game-primary, #00F0FF)',
            outlineOffset: '-2px',
            zIndex: 1,
          },
          // Reduced motion
          '@media (prefers-reduced-motion: reduce)': {
            transition: 'none',
          },
        }}
      >
        <Box
          sx={{
            display: 'grid',
            gridTemplateColumns: shouldUseLargeMode ? '32px 1fr auto' : '28px 1fr auto',
            gap: shouldUseLargeMode ? 1.5 : 1.25,
            width: '100%',
            alignItems: 'center',
          }}
        >
          {/* Chevron (rotates when expanded) */}
          <ChevronRightIcon
            sx={{
              fontSize: shouldUseLargeMode ? 32 : 28,
              transition: 'transform 0.2s ease',
              transform: expanded ? 'rotate(90deg)' : 'rotate(0deg)',
              color: expanded
                ? 'var(--game-primary, #00F0FF)'
                : 'var(--game-text-muted, text.secondary)',
              // Reduced motion
              '@media (prefers-reduced-motion: reduce)': {
                transition: 'none',
              },
            }}
          />

          {/* Icon + Title */}
          <Box sx={{ display: 'flex', gap: shouldUseLargeMode ? 1.5 : 1.25, alignItems: 'center', minWidth: 0 }}>
            <Box
              sx={{
                fontSize: shouldUseLargeMode ? 32 : 28,
                lineHeight: 1,
                display: 'flex',
                alignItems: 'center',
                color: expanded || active ? 'var(--game-primary, #00F0FF)' : color,
                '& > svg': {
                  fontSize: shouldUseLargeMode ? 32 : 28,
                  filter: expanded || active
                    ? 'drop-shadow(0 0 4px var(--game-primary-glow, rgba(0, 240, 255, 0.4)))'
                    : 'none',
                  transition: 'filter 0.2s ease',
                },
              }}
            >
              {icon}
            </Box>
            <Typography
              variant={shouldUseLargeMode ? 'h6' : 'subtitle1'}
              fontWeight={600}
              sx={{
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                fontSize: shouldUseLargeMode ? '1.25rem' : '1.05rem',
                letterSpacing: '0.01em',
                fontFamily: 'var(--game-font-heading, inherit)',
                color: expanded || active
                  ? 'var(--game-primary, #00F0FF)'
                  : 'var(--game-text-primary, inherit)',
              }}
            >
              {title}
            </Typography>
          </Box>

          {/* Badge Chip (only shown when badge prop is provided) */}
          {showBadge && (
            <GameChip
              label={badge}
              size={shouldUseLargeMode ? 'medium' : 'small'}
              sx={{
                height: shouldUseLargeMode ? 28 : 24,
                bgcolor: 'var(--game-warning, #FFD700)',
                color: 'var(--game-surface-dark, #0A0F14)',
                fontWeight: 'bold',
                fontFamily: 'var(--game-font-body, inherit)',
                fontSize: shouldUseLargeMode ? '0.875rem' : '0.75rem',
              }}
            />
          )}
        </Box>
      </Button>

      {/* Section Content (Grid of Items) */}
      <Collapse
        in={expanded}
        timeout="auto"
        unmountOnExit
        // Reduced motion
        sx={{
          '@media (prefers-reduced-motion: reduce)': {
            transition: 'none !important',
          },
        }}
      >
        <Box
          id={panelId}
          role="region"
          aria-labelledby={headerId}
          sx={{
            p: shouldUseLargeMode ? 3 : 2,
            m: 0,
            bgcolor: 'rgba(0, 240, 255, 0.02)',
            borderLeft: '4px solid var(--game-primary-dim, rgba(0, 240, 255, 0.3))',
          }}
        >
          <Grid container spacing={shouldUseLargeMode ? 2 : 1.5}>
            {visibleItems.map((item) => (
              <Grid
                item
                xs={gridColumns.xs}
                sm={gridColumns.sm}
                md={gridColumns.md}
                lg={gridColumns.lg}
                xl={gridColumns.xl}
                key={item.itemKey}
              >
                <BlockMenuItem
                  {...item}
                  size={shouldUseLargeMode ? 'large' : 'normal'}
                  color={color}
                />
              </Grid>
            ))}
          </Grid>
        </Box>
      </Collapse>
    </Box>
  );
});

BlockMenuSection.displayName = 'BlockMenuSection';

export default BlockMenuSection;

