import React from 'react'
import type { BoxProps } from '@mui/material'
import { ResponsiveImage } from '../common/ResponsiveImage'

type ImageMode = 'preview' | 'full'

export interface GameOptimizedImageProps {
  src: string
  alt: string
  mode?: ImageMode
  className?: string
  loading?: 'eager' | 'lazy'
  sizes?: string
  onLoad?: React.ReactEventHandler<HTMLImageElement>
  onError?: React.ReactEventHandler<HTMLImageElement>
  boxProps?: Omit<BoxProps, 'component' | 'src' | 'alt'>
}

/**
 * GameOptimizedImage
 *
 * Unified image loading policy for game-themed UI:
 * - preview mode: thumb-first + responsive srcSet (thumb/small/medium)
 * - full mode: full source for detail/lightbox views
 */
export function GameOptimizedImage({
  src,
  alt,
  mode = 'preview',
  className,
  loading,
  sizes,
  onLoad,
  onError,
  boxProps,
}: GameOptimizedImageProps) {
  const isPreview = mode === 'preview'

  return (
    <ResponsiveImage
      src={src}
      alt={alt}
      defaultSize={isPreview ? 'thumb' : 'full'}
      srcSetSizes={isPreview ? ['thumb', 'small', 'medium'] : ['medium', 'large', 'xl']}
      sizes={sizes || (isPreview ? '(max-width: 600px) 50vw, (max-width: 900px) 33vw, 25vw' : '100vw')}
      loading={loading || (isPreview ? 'lazy' : 'eager')}
      onError={onError}
      boxProps={{
        className,
        onLoad,
        'data-game-component': 'image',
        ...boxProps,
      }}
    />
  )
}

export default GameOptimizedImage
