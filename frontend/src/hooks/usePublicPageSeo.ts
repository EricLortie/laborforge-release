import { useEffect, useMemo } from 'react'
import { useLocation } from 'react-router-dom'
import {
  buildPublicUrl,
  clearPageMeta,
  normalizePublicPath,
  setPageMeta,
  type SEOMetaTags,
} from '../utils/seo'

function enrichMeta(meta: SEOMetaTags, pathname: string): SEOMetaTags {
  if (meta.url) return meta
  return {
    ...meta,
    url: buildPublicUrl(pathname),
  }
}

function metaSignature(meta: SEOMetaTags, pathname: string): string {
  const effective = enrichMeta(meta, pathname)
  return JSON.stringify(effective)
}

/**
 * WordPress-style shared head hook for public/discover pages.
 * Pass builder output when data is ready; null while loading skips updates.
 *
 * When builders omit `url`, the current route pathname is used (stable:
 * no query string or hash).
 */
export function usePublicPageSeo(meta: SEOMetaTags | null | undefined): void {
  const { pathname } = useLocation()
  const stablePath = normalizePublicPath(pathname)

  const signature = useMemo(() => {
    if (!meta) return null
    return metaSignature(meta, stablePath)
  }, [meta, stablePath])

  useEffect(() => {
    if (!signature) return
    setPageMeta(JSON.parse(signature) as SEOMetaTags)
    return () => {
      clearPageMeta()
    }
  }, [signature])
}
