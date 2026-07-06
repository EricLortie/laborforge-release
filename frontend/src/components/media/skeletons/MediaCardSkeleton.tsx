import React from 'react'
import { Box, Skeleton, Stack } from '@mui/material'
import type { MediaType } from '../../../types/media'
/**
 * MediaCardSkeleton Component
 *
 * Loading skeleton for media cards that adapts to media type.
 */



export interface MediaCardSkeletonProps {
  mediaType: MediaType
  /** For images - random height for visual variety */
  randomHeight?: boolean
}

export function MediaCardSkeleton({ mediaType, randomHeight = true }: MediaCardSkeletonProps) {
  if (mediaType === 'images') {
    // Pinterest-style variable height
    const height = randomHeight ? 150 + Math.random() * 150 : 200
    return (
      <Skeleton
        variant="rectangular"
        sx={{
          height,
          borderRadius: 2,
          bgcolor: 'var(--game-surface-medium)',
        }}
      />
    )
  }

  if (mediaType === 'videos') {
    // YouTube-style 16:9 + info
    return (
      <Box
        sx={{
          borderRadius: 2,
          overflow: 'hidden',
          bgcolor: 'var(--game-surface-dark)',
        }}
      >
        <Skeleton
          variant="rectangular"
          sx={{
            width: '100%',
            paddingBottom: '56.25%',
            bgcolor: 'var(--game-surface-medium)',
          }}
        />
        <Box sx={{ p: 1.5 }}>
          <Skeleton
            variant="text"
            sx={{
              bgcolor: 'var(--game-surface-medium)',
              width: '90%',
            }}
          />
          <Skeleton
            variant="text"
            sx={{
              bgcolor: 'var(--game-surface-medium)',
              width: '60%',
            }}
          />
          <Skeleton
            variant="text"
            sx={{
              bgcolor: 'var(--game-surface-medium)',
              width: '40%',
              mt: 1,
            }}
          />
        </Box>
      </Box>
    )
  }

  if (mediaType === 'audio') {
    // SoundCloud-style horizontal card
    return (
      <Box
        sx={{
          borderRadius: 2,
          bgcolor: 'var(--game-surface-dark)',
          border: '1px solid var(--game-border-subtle)',
          p: 2,
        }}
      >
        <Stack direction="row" spacing={2} alignItems="center">
          <Skeleton
            variant="circular"
            width={48}
            height={48}
            sx={{ bgcolor: 'var(--game-surface-medium)' }}
          />
          <Box sx={{ flex: 1 }}>
            <Skeleton
              variant="text"
              sx={{
                bgcolor: 'var(--game-surface-medium)',
                width: '70%',
                mb: 0.5,
              }}
            />
            <Skeleton
              variant="rectangular"
              height={24}
              sx={{
                bgcolor: 'var(--game-surface-medium)',
                borderRadius: 1,
                mb: 0.5,
              }}
            />
            <Skeleton
              variant="text"
              sx={{
                bgcolor: 'var(--game-surface-medium)',
                width: '40%',
              }}
            />
          </Box>
          <Skeleton
            variant="rectangular"
            width={40}
            height={40}
            sx={{
              bgcolor: 'var(--game-surface-medium)',
              borderRadius: 1,
            }}
          />
        </Stack>
      </Box>
    )
  }

  return null
}

export default MediaCardSkeleton
