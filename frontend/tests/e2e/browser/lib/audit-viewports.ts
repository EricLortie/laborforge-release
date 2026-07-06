/**
 * Viewport configurations aligned with PUBLIC_DISCOVER_UX_AUDIT.md
 *
 * These viewport definitions match the audit document's responsive testing tiers.
 * Use these for consistent responsive testing across all E2E test files.
 *
 * @see docs/development/PUBLIC_DISCOVER_UX_AUDIT.md - Part 1.3 Responsive & resolution audit
 */

export interface ViewportConfig {
  name: string
  width: number
  height: number
  isMobile: boolean
  description: string
}

/**
 * Full viewport tier set from audit document
 */
export const AUDIT_VIEWPORTS: Record<string, ViewportConfig> = {
  // Mobile viewports
  MOBILE_NARROW: {
    name: 'mobile-narrow',
    width: 360,
    height: 800,
    isMobile: true,
    description: 'Small Android; catches overflow/wrap bugs',
  },
  MOBILE_PRIMARY: {
    name: 'mobile-primary',
    width: 390,
    height: 844,
    isMobile: true,
    description: 'iPhone-class; default mobile audit',
  },
  MOBILE_LARGE: {
    name: 'mobile-large',
    width: 430,
    height: 932,
    isMobile: true,
    description: 'Large phone; ensures tap targets still OK',
  },

  // Tablet viewports
  TABLET_PORTRAIT: {
    name: 'tablet-portrait',
    width: 768,
    height: 1024,
    isMobile: false,
    description: 'iPad-class; sidebar vs drawer transitions',
  },
  TABLET_LANDSCAPE: {
    name: 'tablet-landscape',
    width: 1024,
    height: 768,
    isMobile: false,
    description: 'Between md/lg; filters + grid columns',
  },

  // Desktop viewports
  LAPTOP: {
    name: 'laptop',
    width: 1280,
    height: 800,
    isMobile: false,
    description: 'Common notebook; sidebar expanded',
  },
  DESKTOP: {
    name: 'desktop',
    width: 1440,
    height: 900,
    isMobile: false,
    description: 'Primary desktop reference',
  },
  WIDE: {
    name: 'wide',
    width: 1920,
    height: 1080,
    isMobile: false,
    description: 'Max-width gutters, chart/dashboard stretch',
  },
}

/**
 * Minimum set for "done" per audit doc:
 * - 390×844 (mobile)
 * - 768×1024 (tablet)
 * - 1440×900 (desktop)
 */
export const MINIMUM_VIEWPORT_SET: ViewportConfig[] = [
  AUDIT_VIEWPORTS.MOBILE_PRIMARY,
  AUDIT_VIEWPORTS.TABLET_PORTRAIT,
  AUDIT_VIEWPORTS.DESKTOP,
]

/**
 * Breakpoint boundary test widths
 * For detecting layout jump issues at MUI breakpoints
 */
export const BREAKPOINT_BOUNDARIES = {
  // xs → sm boundary (600px)
  XS_SM: { below: 599, above: 600, risk: 'Wrapping, font scale' },
  // sm → md boundary (900px) - PUBLIC MOBILE NAV APPEARS/DISAPPEARS
  SM_MD: { below: 899, above: 900, risk: 'Public mobile bottom nav; sidebar collapse' },
  // md → lg boundary (1200px)
  MD_LG: { below: 1199, above: 1200, risk: 'Multi-column grids, filter bar layout' },
}

/**
 * Critical breakpoint for public shell: 900px
 * Below this: mobile bottom nav visible
 * Above this: sidebar visible
 */
export const PUBLIC_SHELL_MOBILE_BREAKPOINT = 900

/**
 * Get Playwright viewport settings from config
 */
export function toPlaywrightViewport(config: ViewportConfig) {
  return {
    width: config.width,
    height: config.height,
  }
}

/**
 * Common timeouts aligned with playwright.config.ts
 */
export const TIMEOUTS = {
  PAGE_LOAD: 60_000,
  ELEMENT_VISIBLE: 20_000,
  NETWORK_IDLE: 15_000,
  ACTION: 10_000,
}
