import { describe, expect, it, beforeEach, afterEach, vi } from 'vitest'
import {
  getRoutingConfig,
  clearRoutingConfigCache,
  getEcosystemFromHost,
  buildEcosystemUrl,
  buildApexUrl,
  buildInternalPath,
  isPathRouting,
  isSubdomainRoutingActive,
  isApexDomain,
} from './ecosystemFromHost'

/**
 * Tests for ecosystem routing utilities.
 *
 * These tests verify the subdomain-based multi-tenancy routing logic:
 * - Hostname detection (localhost vs subdomain vs apex)
 * - URL building for cross-domain navigation
 * - Routing mode configuration
 *
 * Run with: npm test or npx vitest
 */

// Mock window.location
const mockLocation = (hostname: string, protocol = 'https:', port = '') => {
  Object.defineProperty(window, 'location', {
    value: {
      hostname,
      protocol,
      port,
      origin: `${protocol}//${hostname}${port ? ':' + port : ''}`,
    },
    writable: true,
  })
}

// Mock import.meta.env
const mockEnv = (env: Record<string, string>) => {
  vi.stubGlobal('import', {
    meta: {
      env: {
        ...env,
      },
    },
  })
}

describe('ecosystemFromHost', () => {
  beforeEach(() => {
    clearRoutingConfigCache()
    // Reset to default env
    vi.stubEnv('VITE_ROUTING_MODE', undefined)
    vi.stubEnv('VITE_PLATFORM_DOMAIN', undefined)
    vi.stubEnv('VITE_LOCAL_DOMAIN', undefined)
  })

  afterEach(() => {
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
  })

  describe('getRoutingConfig', () => {
    it('returns default config when no env vars set', () => {
      const config = getRoutingConfig()
      expect(config.mode).toBe('auto')
      expect(config.platformDomain).toBe('laborforge.io')
      expect(config.localDomain).toBe('laborforge.localhost')
    })

    it('respects VITE_ROUTING_MODE=path', () => {
      vi.stubEnv('VITE_ROUTING_MODE', 'path')
      clearRoutingConfigCache()
      const config = getRoutingConfig()
      expect(config.mode).toBe('path')
    })

    it('respects VITE_ROUTING_MODE=subdomain', () => {
      vi.stubEnv('VITE_ROUTING_MODE', 'subdomain')
      clearRoutingConfigCache()
      const config = getRoutingConfig()
      expect(config.mode).toBe('subdomain')
    })

    it('caches config after first call', () => {
      const config1 = getRoutingConfig()
      vi.stubEnv('VITE_ROUTING_MODE', 'subdomain')
      const config2 = getRoutingConfig()
      // Should still be 'auto' because cached
      expect(config2.mode).toBe(config1.mode)
    })
  })

  describe('getEcosystemFromHost', () => {
    describe('path routing mode', () => {
      beforeEach(() => {
        vi.stubEnv('VITE_ROUTING_MODE', 'path')
        clearRoutingConfigCache()
      })

      it('always returns usePathRouting=true', () => {
        const result = getEcosystemFromHost('admin.laborforge.localhost')
        expect(result.usePathRouting).toBe(true)
        expect(result.slug).toBeNull()
        expect(result.routingMode).toBe('path')
      })
    })

    describe('auto routing mode (default)', () => {
      beforeEach(() => {
        vi.stubEnv('VITE_ROUTING_MODE', 'auto')
        clearRoutingConfigCache()
      })

      it('returns path routing for localhost', () => {
        const result = getEcosystemFromHost('localhost')
        expect(result.usePathRouting).toBe(true)
        expect(result.slug).toBeNull()
      })

      it('returns path routing for 127.0.0.1', () => {
        const result = getEcosystemFromHost('127.0.0.1')
        expect(result.usePathRouting).toBe(true)
        expect(result.slug).toBeNull()
      })

      it('extracts slug from local subdomain', () => {
        const result = getEcosystemFromHost('admin.laborforge.localhost')
        expect(result.usePathRouting).toBe(false)
        expect(result.slug).toBe('admin')
        expect(result.isApex).toBe(false)
      })

      it('extracts slug from platform subdomain', () => {
        const result = getEcosystemFromHost('brand.laborforge.io')
        expect(result.usePathRouting).toBe(false)
        expect(result.slug).toBe('brand')
        expect(result.isApex).toBe(false)
      })

      it('detects local apex domain', () => {
        const result = getEcosystemFromHost('laborforge.localhost')
        expect(result.usePathRouting).toBe(true) // In auto mode, local apex uses path routing
        expect(result.slug).toBeNull()
        expect(result.isApex).toBe(false) // isApex only true in subdomain mode
      })

      it('detects platform apex domain', () => {
        const result = getEcosystemFromHost('laborforge.io')
        expect(result.usePathRouting).toBe(false)
        expect(result.slug).toBeNull()
        expect(result.isApex).toBe(true)
      })

      it('detects www platform apex', () => {
        const result = getEcosystemFromHost('www.laborforge.io')
        expect(result.usePathRouting).toBe(false)
        expect(result.slug).toBeNull()
        expect(result.isApex).toBe(true)
      })

      it('handles hyphenated ecosystem slugs', () => {
        const result = getEcosystemFromHost('my-ecosystem.laborforge.localhost')
        expect(result.slug).toBe('my-ecosystem')
        expect(result.usePathRouting).toBe(false)
      })

      it('handles single-character slugs', () => {
        const result = getEcosystemFromHost('a.laborforge.localhost')
        expect(result.slug).toBe('a')
      })

      it('returns custom domain for unknown hosts', () => {
        const result = getEcosystemFromHost('app.acme.com')
        expect(result.usePathRouting).toBe(false)
        expect(result.slug).toBeNull()
        expect(result.customDomain).toBe('app.acme.com')
      })
    })

    describe('subdomain routing mode', () => {
      beforeEach(() => {
        vi.stubEnv('VITE_ROUTING_MODE', 'subdomain')
        clearRoutingConfigCache()
      })

      it('local apex is treated as apex in subdomain mode', () => {
        const result = getEcosystemFromHost('laborforge.localhost')
        expect(result.isApex).toBe(true)
        expect(result.usePathRouting).toBe(false)
      })
    })
  })

  describe('buildEcosystemUrl', () => {
    beforeEach(() => {
      vi.stubEnv('VITE_ROUTING_MODE', 'auto')
      clearRoutingConfigCache()
    })

    it('returns path-based URL when on localhost', () => {
      mockLocation('localhost', 'http:', '3000')
      const url = buildEcosystemUrl('admin', '/dashboard')
      expect(url).toBe('/ecosystem/admin/dashboard')
    })

    it('returns subdomain URL when on local subdomain', () => {
      mockLocation('brand.laborforge.localhost', 'http:', '3000')
      const url = buildEcosystemUrl('admin', '/dashboard')
      expect(url).toBe('http://admin.laborforge.localhost:3000/dashboard')
    })

    it('returns subdomain URL when on platform subdomain', () => {
      mockLocation('brand.laborforge.io', 'https:', '')
      const url = buildEcosystemUrl('admin', '/dashboard')
      expect(url).toBe('https://admin.laborforge.io/dashboard')
    })

    it('handles path without leading slash', () => {
      mockLocation('localhost', 'http:', '3000')
      const url = buildEcosystemUrl('admin', 'dashboard')
      expect(url).toBe('/ecosystem/admin/dashboard')
    })

    it('handles root path', () => {
      mockLocation('localhost', 'http:', '3000')
      const url = buildEcosystemUrl('admin', '/')
      expect(url).toBe('/ecosystem/admin/')
    })

    it('includes port for non-standard ports', () => {
      mockLocation('brand.laborforge.localhost', 'http:', '8080')
      const url = buildEcosystemUrl('admin', '/dashboard')
      expect(url).toBe('http://admin.laborforge.localhost:8080/dashboard')
    })

    it('omits port 80 and 443', () => {
      mockLocation('brand.laborforge.io', 'https:', '443')
      const url = buildEcosystemUrl('admin', '/dashboard')
      expect(url).toBe('https://admin.laborforge.io/dashboard')
    })
  })

  describe('buildApexUrl', () => {
    beforeEach(() => {
      vi.stubEnv('VITE_ROUTING_MODE', 'auto')
      clearRoutingConfigCache()
    })

    it('returns path when on localhost (path routing)', () => {
      mockLocation('localhost', 'http:', '3000')
      const url = buildApexUrl('/discover')
      expect(url).toBe('/discover')
    })

    it('returns full apex URL when on local subdomain', () => {
      mockLocation('admin.laborforge.localhost', 'http:', '3000')
      const url = buildApexUrl('/discover')
      expect(url).toBe('http://laborforge.localhost:3000/discover')
    })

    it('returns full apex URL when on platform subdomain', () => {
      mockLocation('admin.laborforge.io', 'https:', '')
      const url = buildApexUrl('/discover')
      expect(url).toBe('https://laborforge.io/discover')
    })

    it('handles path without leading slash', () => {
      mockLocation('admin.laborforge.localhost', 'http:', '3000')
      const url = buildApexUrl('discover')
      expect(url).toBe('http://laborforge.localhost:3000/discover')
    })
  })

  describe('buildInternalPath', () => {
    beforeEach(() => {
      vi.stubEnv('VITE_ROUTING_MODE', 'auto')
      clearRoutingConfigCache()
    })

    it('includes ecosystem prefix in path routing', () => {
      mockLocation('localhost', 'http:', '3000')
      const path = buildInternalPath('/dashboard', 'admin')
      expect(path).toBe('/ecosystem/admin/dashboard')
    })

    it('returns root-relative path in subdomain routing', () => {
      mockLocation('admin.laborforge.localhost', 'http:', '3000')
      const path = buildInternalPath('/dashboard')
      expect(path).toBe('/dashboard')
    })

    it('returns ecosystem URL for cross-ecosystem in subdomain mode', () => {
      mockLocation('admin.laborforge.localhost', 'http:', '3000')
      const path = buildInternalPath('/dashboard', 'brand')
      // Should return full URL since different ecosystem
      expect(path).toBe('http://brand.laborforge.localhost:3000/dashboard')
    })
  })

  describe('helper functions', () => {
    it('isPathRouting returns true for localhost', () => {
      mockLocation('localhost', 'http:', '3000')
      clearRoutingConfigCache()
      expect(isPathRouting()).toBe(true)
    })

    it('isPathRouting returns false for subdomain', () => {
      mockLocation('admin.laborforge.localhost', 'http:', '3000')
      clearRoutingConfigCache()
      expect(isPathRouting()).toBe(false)
    })

    it('isSubdomainRoutingActive returns true for subdomain', () => {
      mockLocation('admin.laborforge.localhost', 'http:', '3000')
      clearRoutingConfigCache()
      expect(isSubdomainRoutingActive()).toBe(true)
    })

    it('isApexDomain returns true for platform apex', () => {
      mockLocation('laborforge.io', 'https:', '')
      clearRoutingConfigCache()
      expect(isApexDomain()).toBe(true)
    })

    it('isApexDomain returns false for subdomain', () => {
      mockLocation('admin.laborforge.io', 'https:', '')
      clearRoutingConfigCache()
      expect(isApexDomain()).toBe(false)
    })
  })
})
