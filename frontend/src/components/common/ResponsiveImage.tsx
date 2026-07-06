import React from 'react'
import { Box, type BoxProps } from '@mui/material'
import { buildImageSrcSet, buildSizedImageUrl, type IMAGE_SIZES } from '../../utils/imageSrcSet'


type VariantSize = 'thumb' | 'small' | 'medium' | 'large' | 'xl' | 'full'

export interface ResponsiveImageProps {
  src: string
  alt: string
  /**
   * Which variant to request for the `src` attribute.
   * Browsers can still choose from srcSet if provided.
   */
  defaultSize?: VariantSize
  /**
   * Variant sizes to include in srcSet. Only applies to local `/api/images/...` URLs.
   */
  srcSetSizes?: Array<Exclude<VariantSize, 'full'>>
  /**
   * `sizes` attribute used with srcSet. Only applies to local `/api/images/...` URLs.
   */
  sizes?: string | typeof IMAGE_SIZES[keyof typeof IMAGE_SIZES]
  loading?: 'eager' | 'lazy'
  decoding?: 'async' | 'auto' | 'sync'
  onError?: React.ReactEventHandler<HTMLImageElement>
  boxProps?: Omit<BoxProps, 'component' | 'src' | 'alt'>
}

export function ResponsiveImage({
  src,
  alt,
  defaultSize = 'medium',
  srcSetSizes = ['small', 'medium', 'large', 'xl'],
  sizes,
  loading = 'lazy',
  decoding = 'async',
  onError,
  boxProps,
}: ResponsiveImageProps) {
  const sizedSrc = buildSizedImageUrl(src, defaultSize)
  const srcSet = buildImageSrcSet(src, srcSetSizes)

  return (
    <Box
      component="img"
      src={sizedSrc}
      srcSet={srcSet}
      sizes={srcSet ? sizes : undefined}
      alt={alt}
      loading={loading}
      decoding={decoding}
      onError={onError}
      {...boxProps}
    />
  )
}













