import React from 'react'
import {
  Box,
  Card,
  Grid,
  Paper,
  Skeleton,
  SxProps,
  Theme
} from '@mui/material'


/**
 * Card skeleton variant types
 */
export type CardSkeletonVariant = 'ecosystem' | 'agent' | 'content' | 'post' | 'room' | 'detail' | 'simple';

/**
 * CardSkeleton component props
 */
export interface CardSkeletonProps {
  /** Skeleton variant (default: 'simple') */
  variant?: CardSkeletonVariant;
  /** Fixed height (optional) */
  height?: number | string;
  /** Use Paper instead of Card */
  paper?: boolean;
  /** Custom sx */
  sx?: SxProps<Theme>;
}

/**
 * Reusable card skeleton component for loading states
 *
 * Provides consistent skeleton patterns for different card types.
 *
 * @example Ecosystem card skeleton
 * ```tsx
 * <CardSkeleton variant="ecosystem" />
 * ```
 *
 * @example Grid of content skeletons
 * ```tsx
 * <SkeletonGrid count={6} variant="content" columns={{ xs: 12, sm: 6, md: 4 }} />
 * ```
 */
export function CardSkeleton({
  variant = 'simple',
  height,
  paper = false,
  sx,
}: CardSkeletonProps) {
  const Wrapper = paper ? Paper : Card;
  // MUI Card defaults elevation to 1; combining it with variant="outlined"
  // fires a warning on every render. Force elevation=0 when we go outlined.
  const wrapperProps = paper ? {} : { variant: 'outlined' as const, elevation: 0 };

  const content = (() => {
    switch (variant) {
      case 'ecosystem':
        return (
          <>
            {/* Badge area */}
            <Box sx={{ p: 1.5 }}>
              <Skeleton variant="rectangular" width={80} height={20} sx={{ borderRadius: 1 }} />
            </Box>
            {/* Avatar + Title */}
            <Box sx={{ px: 1.5 }}>
              <Skeleton variant="circular" width={36} height={36} sx={{ mb: 1 }} />
              <Skeleton variant="text" width="70%" height={28} />
              <Skeleton variant="text" width="100%" />
              <Skeleton variant="text" width="90%" />
            </Box>
            {/* Stats area */}
            <Box sx={{ px: 1.5, mt: 2 }}>
              <Skeleton variant="rectangular" height={60} sx={{ borderRadius: 1 }} />
            </Box>
            {/* Actions */}
            <Box sx={{ p: 1.5, mt: 'auto' }}>
              <Skeleton variant="rectangular" height={36} sx={{ borderRadius: 1 }} />
            </Box>
          </>
        );

      case 'agent':
        return (
          <>
            {/* Avatar + Title */}
            <Box sx={{ p: 2, display: 'flex', gap: 1.5, alignItems: 'flex-start' }}>
              <Skeleton variant="circular" width={48} height={48} />
              <Box sx={{ flex: 1 }}>
                <Skeleton variant="text" width="60%" height={24} />
                <Skeleton variant="text" width="40%" height={16} />
              </Box>
            </Box>
            {/* Description */}
            <Box sx={{ px: 2 }}>
              <Skeleton variant="text" width="100%" />
              <Skeleton variant="text" width="90%" />
              <Skeleton variant="text" width="70%" />
            </Box>
            {/* Tags/Chips */}
            <Box sx={{ px: 2, mt: 1.5, display: 'flex', gap: 0.5 }}>
              <Skeleton variant="rectangular" width={60} height={24} sx={{ borderRadius: 1 }} />
              <Skeleton variant="rectangular" width={80} height={24} sx={{ borderRadius: 1 }} />
              <Skeleton variant="rectangular" width={50} height={24} sx={{ borderRadius: 1 }} />
            </Box>
            {/* Actions */}
            <Box sx={{ p: 2, mt: 'auto' }}>
              <Skeleton variant="rectangular" height={36} sx={{ borderRadius: 1 }} />
            </Box>
          </>
        );

      case 'content':
        return (
          <>
            {/* Hero image */}
            <Skeleton variant="rectangular" height={140} />
            {/* Title + meta */}
            <Box sx={{ p: 2 }}>
              <Skeleton variant="text" width="80%" height={24} />
              <Skeleton variant="text" width="60%" height={16} sx={{ mt: 0.5 }} />
              <Skeleton variant="text" width="100%" sx={{ mt: 1.5 }} />
              <Skeleton variant="text" width="90%" />
            </Box>
          </>
        );

      case 'post':
        return (
          <Box sx={{ p: 2 }}>
            {/* Author row */}
            <Box sx={{ display: 'flex', gap: 1.5, mb: 2 }}>
              <Skeleton variant="circular" width={44} height={44} />
              <Box sx={{ flex: 1 }}>
                <Skeleton variant="text" width={120} />
                <Skeleton variant="text" width={80} height={16} />
              </Box>
            </Box>
            {/* Content */}
            <Skeleton variant="text" />
            <Skeleton variant="text" />
            <Skeleton variant="text" width="60%" />
          </Box>
        );

      case 'room':
        return (
          <Box sx={{ p: 2 }}>
            <Skeleton variant="text" width="60%" height={24} />
            <Skeleton variant="text" width="90%" />
            <Skeleton variant="text" width="40%" height={16} sx={{ mt: 1 }} />
          </Box>
        );

      case 'detail':
        return (
          <Box sx={{ p: { xs: 1.5, sm: 2 } }}>
            <Skeleton variant="text" width="40%" height={24} sx={{ mb: 2 }} />
            <Skeleton variant="text" width="55%" height={36} sx={{ mb: 1 }} />
            <Skeleton variant="text" width="35%" height={20} sx={{ mb: 3 }} />
            <Skeleton variant="rectangular" width="100%" height={400} sx={{ borderRadius: 1 }} />
          </Box>
        );

      case 'simple':
      default:
        return (
          <Box sx={{ p: 2 }}>
            <Skeleton variant="text" width="70%" height={24} />
            <Skeleton variant="text" width="100%" />
            <Skeleton variant="text" width="80%" />
          </Box>
        );
    }
  })();

  const defaultHeight = (() => {
    switch (variant) {
      case 'ecosystem': return 380;
      case 'agent': return 280;
      case 'content': return 260;
      case 'post': return 160;
      case 'room': return 120;
      case 'detail': return 520;
      default: return undefined;
    }
  })();

  return (
    <Wrapper
      {...wrapperProps}
      sx={{
        height: height ?? defaultHeight,
        display: 'flex',
        flexDirection: 'column',
        ...sx,
      }}
    >
      {content}
    </Wrapper>
  );
}

/**
 * SkeletonGrid props
 */
export interface SkeletonGridProps {
  /** Number of skeleton cards to show */
  count?: number;
  /** Card skeleton variant */
  variant?: CardSkeletonVariant;
  /** Grid column configuration */
  columns?: {
    xs?: number;
    sm?: number;
    md?: number;
    lg?: number;
  };
  /** Grid spacing (default: 2) */
  spacing?: number;
  /** Custom sx for the grid container */
  sx?: SxProps<Theme>;
}

/**
 * Grid of skeleton cards for loading states
 *
 * @example
 * ```tsx
 * <SkeletonGrid count={6} variant="ecosystem" columns={{ xs: 12, sm: 6, md: 4 }} />
 * ```
 */
export function SkeletonGrid({
  count = 6,
  variant = 'simple',
  columns = { xs: 12, sm: 6, md: 4 },
  spacing = 2,
  sx,
}: SkeletonGridProps) {
  return (
    <Grid container spacing={spacing} sx={sx}>
      {Array.from({ length: count }).map((_, index) => (
        <Grid item key={index} {...columns}>
          <CardSkeleton variant={variant} />
        </Grid>
      ))}
    </Grid>
  );
}

export default CardSkeleton;
