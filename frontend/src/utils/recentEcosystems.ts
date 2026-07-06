/**
 * Remembers which ecosystems a visitor has recently signed into (or picked at
 * the sign-in screen), so the login page can surface them first. Client-only
 * convenience stored in localStorage — no PII, just slug/name/logo + a
 * timestamp. Fails soft when storage is unavailable (private mode, etc.).
 */

const STORAGE_KEY = 'lf.recentEcosystems.v1'
const MAX_RECENTS = 6

export interface RecentEcosystem {
  slug: string
  name: string
  logo_url?: string | null
  lastUsedAt: number
}

function isValid(entry: unknown): entry is RecentEcosystem {
  return (
    !!entry &&
    typeof (entry as RecentEcosystem).slug === 'string' &&
    typeof (entry as RecentEcosystem).name === 'string'
  )
}

export function getRecentEcosystems(): RecentEcosystem[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter(isValid)
      .sort((a, b) => (b.lastUsedAt || 0) - (a.lastUsedAt || 0))
      .slice(0, MAX_RECENTS)
  } catch {
    return []
  }
}

export function recordRecentEcosystem(eco: {
  slug: string
  name: string
  logo_url?: string | null
}): void {
  try {
    if (!eco?.slug) return
    const rest = getRecentEcosystems().filter((e) => e.slug !== eco.slug)
    const next: RecentEcosystem[] = [
      { slug: eco.slug, name: eco.name, logo_url: eco.logo_url ?? null, lastUsedAt: Date.now() },
      ...rest,
    ].slice(0, MAX_RECENTS)
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
  } catch {
    // ignore — storage disabled/unavailable
  }
}

export function clearRecentEcosystems(): void {
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    // ignore
  }
}
