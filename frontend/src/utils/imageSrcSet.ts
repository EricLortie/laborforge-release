
/**
 * Image Variant URL Utilities
 *
 * Utilities for working with web-optimized image variants. The backend
 * generates multiple size variants for uploaded images (WebP; originals are
 * preserved at full resolution) and serves them via
 * `/api/images/{key}?size={variant}`.
 */

export type ImageVariantSize = 'thumb' | 'small' | 'medium' | 'large' | 'xl' | 'full'

const VARIANT_WIDTHS: Record<Exclude<ImageVariantSize, 'full'>, number> = {
  thumb: 80,
  small: 200,
  medium: 400,
  large: 800,
  xl: 1200,
}

/**
 * Size presets in pixels (matching backend IMAGE_SIZE_PRESETS).
 * 'full' means the untransformed original.
 */
export const IMAGE_SIZE_PRESETS: Record<ImageVariantSize, number> = {
  ...VARIANT_WIDTHS,
  full: Infinity,
}

function isLocalImagesApiUrl(url: string): boolean {
  return typeof url === 'string' && url.startsWith('/api/images/')
}

/**
 * Check if a URL is an internal /api/images/ URL that supports variants
 * (relative or absolute).
 */
export function isInternalImageUrl(url: string | null | undefined): boolean {
  if (!url) return false
  return /^(https?:\/\/[^/]+)?\/api\/images\//.test(url)
}

/**
 * Set a query parameter on a URL, preserving existing params and hash
 */
function setQueryParam(url: string, key: string, value: string): string {
  const [base, hash = ''] = url.split('#')
  const [path, query = ''] = base.split('?')
  const params = new URLSearchParams(query)
  params.set(key, value)
  const next = `${path}?${params.toString()}`
  return hash ? `${next}#${hash}` : next
}

export function buildSizedImageUrl(url: string, size: ImageVariantSize): string {
  if (!url || typeof url !== 'string') return url
  if (!isLocalImagesApiUrl(url)) return url
  return setQueryParam(url, 'size', size)
}

/**
 * Get the variant URL for an image (null-tolerant variant of
 * buildSizedImageUrl that also handles absolute URLs and 'full').
 *
 * @param url - Original image URL (from avatar_url, logo_url, etc.)
 * @param size - Desired variant size
 * @returns URL for the appropriately sized variant, or original URL if not applicable
 *
 * @example
 * const thumbUrl = getImageVariantUrl(agent.avatar_url, 'thumb')
 * // Returns: /api/images/avatar_123.png?size=thumb
 */
export function getImageVariantUrl(
  url: string | null | undefined,
  size: ImageVariantSize = 'medium'
): string | null {
  // Return null for null/undefined
  if (!url) return null

  // Return original for 'full' size (no variant needed)
  if (size === 'full') return url

  // Only transform internal image URLs
  if (!isInternalImageUrl(url)) return url

  // Use query parameter approach (preferred by backend)
  return setQueryParam(url, 'size', size)
}

/**
 * Get the best variant size for a given display dimension
 *
 * @param displaySize - The size in pixels the image will be displayed at
 * @param multiplier - DPR multiplier for retina displays (default 2x)
 * @returns The recommended variant size
 *
 * @example
 * // For a 40px avatar on retina display
 * const size = getVariantForDisplaySize(40, 2) // 'thumb' (80px)
 */
export function getVariantForDisplaySize(
  displaySize: number,
  multiplier: number = 2
): ImageVariantSize {
  const targetSize = displaySize * multiplier

  // Find smallest variant that covers the target
  const sizes: ImageVariantSize[] = ['thumb', 'small', 'medium', 'large', 'xl']
  for (const size of sizes) {
    if (IMAGE_SIZE_PRESETS[size] >= targetSize) {
      return size
    }
  }

  return 'xl'
}

export function buildImageSrcSet(
  url: string,
  sizes: Array<Exclude<ImageVariantSize, 'full'>> = ['small', 'medium', 'large', 'xl']
): string | undefined {
  if (!url || typeof url !== 'string') return undefined
  if (!isLocalImagesApiUrl(url)) return undefined

  const unique = Array.from(new Set(sizes)).filter((s) => Boolean(VARIANT_WIDTHS[s]))
  if (unique.length === 0) return undefined

  return unique
    .map((s) => `${buildSizedImageUrl(url, s)} ${VARIANT_WIDTHS[s]}w`)
    .join(', ')
}

/**
 * Preload an image variant
 *
 * @param url - Original image URL
 * @param size - Variant size to preload
 */
export function preloadImageVariant(
  url: string | null | undefined,
  size: ImageVariantSize
): void {
  const variantUrl = getImageVariantUrl(url, size)
  if (!variantUrl) return

  const link = document.createElement('link')
  link.rel = 'preload'
  link.as = 'image'
  link.href = variantUrl
  document.head.appendChild(link)
}

export const IMAGE_SIZES = {
  // Full-width-ish image blocks that become narrower on desktop.
  card16x9: '(max-width: 600px) 100vw, (max-width: 1200px) 50vw, 33vw',
  // Fixed-size avatar/logo areas. Browsers can pick the closest resource.
  avatar36: '36px',
  avatar120: '120px',
} as const
