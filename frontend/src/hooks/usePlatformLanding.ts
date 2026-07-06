import { useQuery } from '@tanstack/react-query'

import { api } from '../api'
import type { PageComposition } from '../lib/pages/types'

export interface PlatformLandingResponse {
  /** The platform ecosystem whose landing serves the apex (default: brand). */
  ecosystem_slug: string | null
  /** The resolved page composition, or null when none is seeded. */
  composition: PageComposition | null
}

/**
 * The apex landing composition — the operator-selected platform ecosystem's
 * seeded `settings.landing` (see DYNAMIC_PAGES.md). Null `composition` means
 * nothing is seeded yet, so the caller falls back to the built-in code default.
 * A failed fetch is treated the same way (the landing must never blank).
 */
export function usePlatformLanding() {
  return useQuery({
    queryKey: ['platform-landing'],
    queryFn: async (): Promise<PlatformLandingResponse> => {
      try {
        const res = await api.get('/api/public/platform/landing')
        return {
          ecosystem_slug: res.data?.ecosystem_slug ?? null,
          composition: res.data?.composition ?? null,
        }
      } catch {
        return { ecosystem_slug: null, composition: null }
      }
    },
  })
}

export type EcosystemViewMode = 'standard' | 'landing'

export interface EcosystemLandingResponse {
  ecosystem_slug: string | null
  /** What the ecosystem's view page serves. */
  view_mode: EcosystemViewMode
  /** The composition to render when view_mode === 'landing'. */
  composition: PageComposition | null
}

/**
 * What an ecosystem's in-app view page (`/ecosystem/<slug>`) should serve:
 * the standard GameTheme tabbed view, or the ecosystem's own seeded landing
 * composition. Fails safe to 'standard' on error.
 */
export function useEcosystemLanding(slug?: string) {
  return useQuery({
    queryKey: ['ecosystem-landing', slug],
    enabled: !!slug,
    queryFn: async (): Promise<EcosystemLandingResponse> => {
      try {
        const res = await api.get(`/api/public/ecosystems/${slug}/landing`)
        return {
          ecosystem_slug: res.data?.ecosystem_slug ?? null,
          view_mode: res.data?.view_mode === 'landing' ? 'landing' : 'standard',
          composition: res.data?.composition ?? null,
        }
      } catch {
        return { ecosystem_slug: slug ?? null, view_mode: 'standard', composition: null }
      }
    },
  })
}
