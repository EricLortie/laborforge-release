import React from 'react'
import { Avatar, type AvatarProps } from '@mui/material'
import { getImageVariantUrl, getVariantForDisplaySize, type ImageVariantSize } from '../../utils/imageSrcSet'


export type SafeAvatarProps = Omit<AvatarProps, 'src' | 'children'> & {
  /**
   * Optional image URL. If it fails to load, we fall back to the children/fallbackText.
   */
  src?: string | null
  /**
   * Optional alt text. Used for the underlying <img>.
   */
  alt?: string
  /**
   * Fallback letter(s) when image is missing/broken and no children provided.
   */
  fallbackText?: string
  /**
   * Optional fallback content (e.g., icon).
   */
  children?: React.ReactNode
  /**
   * Image variant size to request. If not specified, will auto-detect based on
   * the avatar's display size (from sx.width or default MUI avatar size).
   *
   * Options: 'thumb' (80px), 'small' (200px), 'medium' (400px), 'large' (800px), 'xl' (1200px), 'full'
   *
   * Recommended sizes:
   * - Message bubbles (36-40px): 'thumb'
   * - Card headers (48-56px): 'small'
   * - Profile pages (64-96px): 'small'
   * - Large displays (128-200px): 'medium'
   */
  variant_size?: ImageVariantSize
}

/**
 * SafeAvatar
 *
 * MUI Avatar wrapper that never renders a broken-image icon:
 * - If src is falsy or the image fails to load, it shows children/fallbackText instead.
 * - Keeps avatar layout stable across cards and pages.
 * - Automatically requests web-optimized image variants based on display size.
 *
 * Image variants are WebP format and significantly smaller than full-size images,
 * improving load times and reducing bandwidth usage.
 */
export function SafeAvatar({
  src,
  alt,
  fallbackText,
  children,
  imgProps,
  variant_size,
  sx,
  ...rest
}: SafeAvatarProps) {
  const [failed, setFailed] = React.useState(false)

  // Determine the appropriate variant size
  const variantSize = React.useMemo(() => {
    if (variant_size) return variant_size

    // Try to infer from sx.width
    const sxObj = sx as Record<string, unknown> | undefined
    const width = sxObj?.width
    if (typeof width === 'number') {
      return getVariantForDisplaySize(width)
    }

    // Default to 'small' for typical avatar sizes (40px default MUI avatar)
    return 'small'
  }, [variant_size, sx])

  // Get the optimized variant URL
  const optimizedSrc = React.useMemo(() => {
    if (!src || failed) return undefined
    return getImageVariantUrl(src, variantSize) ?? undefined
  }, [src, failed, variantSize])

  return (
    <Avatar
      {...rest}
      sx={sx}
      src={optimizedSrc}
      imgProps={{
        ...imgProps,
        alt,
        onError: (e) => {
          setFailed(true)
          imgProps?.onError?.(e as any)
        },
      }}
    >
      {children ?? (fallbackText ? String(fallbackText).trim().slice(0, 1).toUpperCase() : null)}
    </Avatar>
  )
}


