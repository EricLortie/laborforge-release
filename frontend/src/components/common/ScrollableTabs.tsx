import React, { useCallback, useEffect, useRef, useState } from 'react'
import ChevronLeft from '@mui/icons-material/ChevronLeft'
import ChevronRight from '@mui/icons-material/ChevronRight'
import {
  Box,
  Tabs,
  TabsProps,
  useMediaQuery,
  useTheme
} from '@mui/material'
/**
 * ScrollableTabs Component
 *
 * A wrapper around MUI Tabs that adds visual overflow indicators on mobile.
 * Shows gradient fades and chevron icons to hint at more content when tabs overflow.
 */



interface ScrollableTabsProps extends Omit<TabsProps, 'variant' | 'scrollButtons'> {
  /** Show scroll buttons on desktop (default: auto) */
  scrollButtons?: 'auto' | boolean;
  /** Custom gradient color (defaults to game theme surface) */
  gradientColor?: string;
  /** Disable overflow indicators */
  disableIndicators?: boolean;
}

export function ScrollableTabs({
  children,
  scrollButtons = 'auto',
  gradientColor,
  disableIndicators = false,
  sx,
  ...tabsProps
}: ScrollableTabsProps) {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'));
  const containerRef = useRef<HTMLDivElement>(null);
  const [canScrollLeft, setCanScrollLeft] = useState(false);
  const [canScrollRight, setCanScrollRight] = useState(false);

  // Default gradient color uses game theme surface
  const bgColor = gradientColor || 'var(--game-surface-dark, rgba(10, 25, 40, 1))';

  const checkScroll = useCallback(() => {
    const container = containerRef.current;
    if (!container) return;

    // Find the MUI scroller element inside
    const scroller = container.querySelector('.MuiTabs-scroller') as HTMLElement;
    if (!scroller) return;

    const { scrollLeft, scrollWidth, clientWidth } = scroller;
    setCanScrollLeft(scrollLeft > 5);
    setCanScrollRight(scrollLeft < scrollWidth - clientWidth - 5);
  }, []);

  useEffect(() => {
    checkScroll();

    const container = containerRef.current;
    if (!container) return;

    const scroller = container.querySelector('.MuiTabs-scroller') as HTMLElement;
    if (!scroller) return;

    scroller.addEventListener('scroll', checkScroll);
    window.addEventListener('resize', checkScroll);

    // Use ResizeObserver for dynamic content changes
    const resizeObserver = new ResizeObserver(checkScroll);
    resizeObserver.observe(scroller);

    return () => {
      scroller.removeEventListener('scroll', checkScroll);
      window.removeEventListener('resize', checkScroll);
      resizeObserver.disconnect();
    };
  }, [checkScroll, children]);

  const showIndicators = isMobile && !disableIndicators;

  return (
    <Box
      ref={containerRef}
      sx={{
        position: 'relative',
        width: '100%',
      }}
    >
      <Tabs
        variant="scrollable"
        scrollButtons={scrollButtons}
        sx={{
          // Override global MuiTabs `background.paper` so tabs sit on GameCard / game surfaces.
          bgcolor: 'transparent',
          backgroundColor: 'transparent',
          '& .MuiTabs-flexContainer': { bgcolor: 'transparent' },
          '& .MuiTabs-scroller': { bgcolor: 'transparent' },
          borderBottom: '1px solid var(--game-border-subtle, rgba(255, 255, 255, 0.08))',
          // Base game-themed tab styling
          '& .MuiTabs-indicator': {
            bgcolor: 'var(--game-primary)',
            boxShadow: '0 0 10px var(--game-primary-glow)',
          },
          '& .MuiTab-root': {
            color: 'var(--game-text-muted, rgba(255, 255, 255, 0.6))',
            fontFamily: 'var(--game-font-heading, "Inter", sans-serif)',
            fontWeight: 600,
            letterSpacing: '0.05em',
            textTransform: 'uppercase',
            minHeight: 48,
            '&:hover': {
              color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.8))',
              bgcolor: 'color-mix(in srgb, var(--game-primary) 10%, transparent)',
            },
            '&.Mui-selected': {
              color: 'var(--game-primary, #00f0ff)',
            },
          },
          // Hide scroll buttons on mobile (we use gradient indicators instead)
          '& .MuiTabs-scrollButtons': {
            display: isMobile ? 'none' : 'flex',
            color: 'var(--game-primary)',
            backgroundColor: 'transparent',
          },
          ...sx,
        }}
        {...tabsProps}
      >
        {children}
      </Tabs>

      {/* Left gradient fade + chevron */}
      {showIndicators && canScrollLeft && (
        <Box
          sx={{
            position: 'absolute',
            left: 0,
            top: 0,
            bottom: 0,
            width: 40,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'flex-start',
            pl: 0.5,
            background: `linear-gradient(to right, ${bgColor} 0%, ${bgColor}ee 40%, transparent 100%)`,
            pointerEvents: 'none',
            zIndex: 2,
          }}
        >
          <ChevronLeft
            sx={{
              color: 'var(--game-primary)',
              fontSize: 20,
              opacity: 0.8,
              filter: 'drop-shadow(0 0 4px var(--game-primary-glow))',
              animation: 'pulseLeft 1.5s ease-in-out infinite',
              '@keyframes pulseLeft': {
                '0%, 100%': { transform: 'translateX(0)', opacity: 0.6 },
                '50%': { transform: 'translateX(-3px)', opacity: 1 },
              },
            }}
          />
        </Box>
      )}

      {/* Right gradient fade + chevron */}
      {showIndicators && canScrollRight && (
        <Box
          sx={{
            position: 'absolute',
            right: 0,
            top: 0,
            bottom: 0,
            width: 40,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'flex-end',
            pr: 0.5,
            background: `linear-gradient(to left, ${bgColor} 0%, ${bgColor}ee 40%, transparent 100%)`,
            pointerEvents: 'none',
            zIndex: 2,
          }}
        >
          <ChevronRight
            sx={{
              color: 'var(--game-primary)',
              fontSize: 20,
              opacity: 0.8,
              filter: 'drop-shadow(0 0 4px var(--game-primary-glow))',
              animation: 'pulseRight 1.5s ease-in-out infinite',
              '@keyframes pulseRight': {
                '0%, 100%': { transform: 'translateX(0)', opacity: 0.6 },
                '50%': { transform: 'translateX(3px)', opacity: 1 },
              },
            }}
          />
        </Box>
      )}
    </Box>
  );
}

export default ScrollableTabs;
