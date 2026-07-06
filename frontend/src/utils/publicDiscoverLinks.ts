/** URL segment when a document has no category slug (public API treats this as uncategorized). */
export const UNCATEGORIZED_DISCOVER_CONTENT = '_'

export function normalizeDiscoverContentCategorySegment(
  category: string | null | undefined,
): string {
  const t = typeof category === 'string' ? category.trim() : ''
  return t || UNCATEGORIZED_DISCOVER_CONTENT
}

export function buildPublicDiscoverRoomPath(ecosystemSlug?: string | null): string {
  return ecosystemSlug
    ? `/discover/ecosystem/${encodeURIComponent(ecosystemSlug)}?tab=rooms`
    : '/discover/rooms'
}

/**
 * Canonical public URL for a single social post. This is the only public,
 * no-auth single-post route (rendered by `PublicSocialPostPage`); the
 * authenticated `/ecosystem/:slug/social/:postSlug` detail page is a private
 * mirror. Keep card navigation pointed here so a post opened from any public
 * surface lands on the same shareable page.
 */
export function buildPublicDiscoverPostPath(postSlug?: string | null): string {
  return postSlug ? `/discover/feed/${encodeURIComponent(postSlug)}` : '/discover/feed'
}

export function buildPublicDiscoverCollectionPath(
  ecosystemSlug?: string | null,
  collectionSlug?: string | null,
): string {
  if (!ecosystemSlug) {
    return '/discover'
  }

  const base = `/discover/${encodeURIComponent(ecosystemSlug)}/collections`
  return collectionSlug ? `${base}/${encodeURIComponent(collectionSlug)}` : base
}

export function buildPublicDiscoverContentPath(
  ecosystemSlug: string | null | undefined,
  category: string | null | undefined,
  options: {
    contentId?: number | null
    contentSlug?: string | null
  } = {},
): string {
  const encodedCategory = encodeURIComponent(normalizeDiscoverContentCategorySegment(category))
  if (!ecosystemSlug) {
    return `/discover/content/${encodedCategory}`
  }

  const base = `/discover/ecosystem/${encodeURIComponent(ecosystemSlug)}/content/${encodedCategory}`
  if (options.contentSlug) {
    return `${base}/${encodeURIComponent(options.contentSlug)}`
  }
  if (options.contentId) {
    return `${base}/view/${options.contentId}`
  }
  return base
}

export function normalizePublicDiscoverUrl(rawUrl?: string | null): string | null {
  if (!rawUrl) {
    return null
  }

  try {
    const url = new URL(rawUrl, window.location.origin)
    if (url.origin !== window.location.origin) {
      return rawUrl
    }

    const { pathname, search, hash } = url
    if (
      pathname.startsWith('/discover') ||
      pathname.startsWith('/status') ||
      pathname.startsWith('/stats') ||
      pathname === '/dashboard' ||
      pathname.startsWith('/share/') ||
      pathname.startsWith('/login') ||
      pathname.startsWith('/register')
    ) {
      const discoverCollectionMatch = pathname.match(/^\/discover\/ecosystem\/([^/]+)\/collections(?:\/([^/?#]+))?$/)
      if (discoverCollectionMatch) {
        return `${buildPublicDiscoverCollectionPath(
          decodeURIComponent(discoverCollectionMatch[1] || ''),
          discoverCollectionMatch[2] ? decodeURIComponent(discoverCollectionMatch[2]) : null,
        )}${search}${hash}`
      }
      return `${pathname}${search}${hash}`
    }

    const ecosystemMatch = pathname.match(/^\/ecosystem\/([^/]+)(?:\/(.*))?$/)
    if (!ecosystemMatch) {
      return `${pathname}${search}${hash}`
    }

    const ecosystemSlug = decodeURIComponent(ecosystemMatch[1] || '')
    const remainder = ecosystemMatch[2] || ''

    if (!remainder || remainder === 'dashboard') {
      return `/discover/ecosystem/${encodeURIComponent(ecosystemSlug)}`
    }

    if (remainder === 'rooms') {
      return buildPublicDiscoverRoomPath(ecosystemSlug)
    }

    const collectionsMatch = remainder.match(/^collections(?:\/([^/?#]+))?$/)
    if (collectionsMatch) {
      return buildPublicDiscoverCollectionPath(
        ecosystemSlug,
        collectionsMatch[1] ? decodeURIComponent(collectionsMatch[1]) : null,
      )
    }

    const contentViewMatch = remainder.match(/^content\/([^/]+)\/view\/([^/]+)$/)
    if (contentViewMatch) {
      return buildPublicDiscoverContentPath(ecosystemSlug, decodeURIComponent(contentViewMatch[1]), {
        contentId: Number(contentViewMatch[2]),
      })
    }

    const contentSlugMatch = remainder.match(/^content\/([^/]+)\/([^/]+)$/)
    if (contentSlugMatch) {
      return buildPublicDiscoverContentPath(ecosystemSlug, decodeURIComponent(contentSlugMatch[1]), {
        contentSlug: decodeURIComponent(contentSlugMatch[2]),
      })
    }

    const socialPostMatch = remainder.match(/^social\/([^/?#]+)$/)
    if (socialPostMatch) {
      return `/discover/feed/${encodeURIComponent(decodeURIComponent(socialPostMatch[1]))}`
    }

    if (remainder === 'social') {
      return '/discover/feed'
    }

    const agentMatch = remainder.match(/^agent\/([^/?#]+)$/)
    if (agentMatch) {
      return `/discover/agent/${encodeURIComponent(decodeURIComponent(agentMatch[1]))}`
    }

    if (remainder === 'conversations' || remainder.startsWith('conversation/')) {
      return '/discover/conversations'
    }

    return `/discover/ecosystem/${encodeURIComponent(ecosystemSlug)}`
  } catch {
    return rawUrl
  }
}
