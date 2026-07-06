/**
 * Ecosystem Routing Configuration
 *
 * This module handles ecosystem context resolution and URL building with support for
 * multiple routing strategies. It's designed to work across different deployment scenarios:
 *
 * ## Routing Modes (VITE_ROUTING_MODE)
 *
 * - `auto` (default): Detect routing mode from hostname
 *   - localhost, 127.0.0.1 → path routing
 *   - laborforge.localhost (apex) → path routing
 *   - *.laborforge.localhost → subdomain routing
 *   - *.laborforge.io → subdomain routing
 *   - Custom domains → subdomain routing (resolved via API)
 *
 * - `path`: Always use path-based routing (/ecosystem/{slug}/*)
 *   - Best for: Simple local installs, single-tenant deployments
 *   - No DNS/hosts configuration required
 *
 * - `subdomain`: Always use subdomain routing ({slug}.domain/*)
 *   - Best for: Production multi-tenant, testing production-like behavior
 *   - Requires wildcard DNS or hosts file entries
 *
 * ## Configuration
 *
 * Environment variables:
 * - VITE_ROUTING_MODE: 'auto' | 'path' | 'subdomain' (default: 'auto')
 * - VITE_PLATFORM_DOMAIN: Base domain for subdomain routing (default: 'laborforge.io')
 * - VITE_LOCAL_DOMAIN: Local development domain (default: 'laborforge.localhost')
 *
 * ## Examples
 *
 * Simple local install (zero config):
 *   localhost:3000/ecosystem/admin/dashboard
 *
 * Local subdomain testing (hosts file configured):
 *   admin.laborforge.localhost/dashboard
 *
 * Production:
 *   admin.laborforge.io/dashboard
 *
 * Custom domain (enterprise):
 *   app.acme.com/dashboard → resolves to acme ecosystem via API
 */

// =============================================================================
// Configuration
// =============================================================================

export type RoutingMode = 'auto' | 'path' | 'subdomain';

interface RoutingConfig {
  /** Routing mode: auto-detect, force path, or force subdomain */
  mode: RoutingMode;
  /** Platform domain for production subdomains (e.g., 'laborforge.io') */
  platformDomain: string;
  /** Local development domain (e.g., 'laborforge.localhost') */
  localDomain: string;
}

/**
 * Get routing configuration from environment variables.
 * Cached after first call for performance.
 */
let _configCache: RoutingConfig | null = null;

export function getRoutingConfig(): RoutingConfig {
  if (_configCache) return _configCache;

  const mode = (import.meta.env.VITE_ROUTING_MODE || 'auto') as RoutingMode;
  const platformDomain = import.meta.env.VITE_PLATFORM_DOMAIN || 'laborforge.io';
  const localDomain = import.meta.env.VITE_LOCAL_DOMAIN || 'laborforge.localhost';

  // Validate mode
  if (!['auto', 'path', 'subdomain'].includes(mode)) {
    console.warn(`Invalid VITE_ROUTING_MODE "${mode}", falling back to "auto"`);
    _configCache = { mode: 'auto', platformDomain, localDomain };
  } else {
    _configCache = { mode, platformDomain, localDomain };
  }

  return _configCache;
}

/**
 * Clear config cache (useful for testing).
 */
export function clearRoutingConfigCache(): void {
  _configCache = null;
}

// =============================================================================
// Types
// =============================================================================

export interface EcosystemFromHostResult {
  /** Ecosystem slug extracted from subdomain (e.g., "admin" from admin.laborforge.io) */
  slug: string | null;

  /** True if this is the apex domain (laborforge.io, no subdomain) */
  isApex: boolean;

  /** True if path-based routing should be used */
  usePathRouting: boolean;

  /** Custom domain if detected (not a platform subdomain) */
  customDomain: string | null;

  /** The routing mode that was applied */
  routingMode: RoutingMode;
}

// =============================================================================
// Hostname Patterns
// =============================================================================

/**
 * Hostnames that always use path-based routing (regardless of config).
 * These don't support subdomains at the DNS level.
 */
const PATH_ONLY_HOSTNAMES = new Set([
  'localhost',
  '127.0.0.1',
]);

/**
 * Build regex pattern for subdomain extraction.
 * Matches: {slug}.{domain} where slug is alphanumeric with hyphens.
 */
function buildSubdomainPattern(domain: string): RegExp {
  const escapedDomain = domain.replace(/\./g, '\\.');
  return new RegExp(`^([a-z0-9][a-z0-9-]*[a-z0-9]|[a-z0-9])\\.${escapedDomain}$`, 'i');
}

/**
 * Check if hostname is the apex of a domain.
 */
function isApexOf(hostname: string, domain: string): boolean {
  const lower = hostname.toLowerCase();
  return lower === domain || lower === `www.${domain}`;
}

// =============================================================================
// Core Functions
// =============================================================================

/**
 * Extract ecosystem context from hostname.
 *
 * This is the primary function for determining routing behavior.
 * It respects the VITE_ROUTING_MODE configuration:
 *
 * - 'path': Always returns usePathRouting=true
 * - 'subdomain': Attempts subdomain extraction, falls back if impossible
 * - 'auto': Detects based on hostname (default)
 *
 * @param hostname - Optional hostname to parse (defaults to window.location.hostname)
 * @returns Routing information including slug, routing mode, and domain context
 */
export function getEcosystemFromHost(hostname?: string): EcosystemFromHostResult {
  const config = getRoutingConfig();
  const host = (hostname ?? window.location.hostname).toLowerCase();

  // Mode: path - always use path routing
  if (config.mode === 'path') {
    return {
      slug: null,
      isApex: false,
      usePathRouting: true,
      customDomain: null,
      routingMode: 'path',
    };
  }

  // Hostnames that can only use path routing (no subdomain support)
  if (PATH_ONLY_HOSTNAMES.has(host)) {
    return {
      slug: null,
      isApex: false,
      usePathRouting: true,
      customDomain: null,
      routingMode: config.mode,
    };
  }

  // Check local domain (e.g., laborforge.localhost)
  const localPattern = buildSubdomainPattern(config.localDomain);
  const localSubdomainMatch = host.match(localPattern);

  if (localSubdomainMatch) {
    // Local subdomain: admin.laborforge.localhost
    return {
      slug: localSubdomainMatch[1].toLowerCase(),
      isApex: false,
      usePathRouting: false,
      customDomain: null,
      routingMode: config.mode,
    };
  }

  if (host === config.localDomain) {
    // Local apex: laborforge.localhost (no subdomain)
    // In 'subdomain' mode, this is treated as apex (like production)
    // In 'auto' mode, this uses path routing for convenience
    return {
      slug: null,
      isApex: config.mode === 'subdomain',
      usePathRouting: config.mode !== 'subdomain',
      customDomain: null,
      routingMode: config.mode,
    };
  }

  // Check platform domain (e.g., laborforge.io)
  if (isApexOf(host, config.platformDomain)) {
    // Platform apex: laborforge.io or www.laborforge.io
    return {
      slug: null,
      isApex: true,
      usePathRouting: false,
      customDomain: null,
      routingMode: config.mode,
    };
  }

  const platformPattern = buildSubdomainPattern(config.platformDomain);
  const platformSubdomainMatch = host.match(platformPattern);

  if (platformSubdomainMatch) {
    // Platform subdomain: admin.laborforge.io
    return {
      slug: platformSubdomainMatch[1].toLowerCase(),
      isApex: false,
      usePathRouting: false,
      customDomain: null,
      routingMode: config.mode,
    };
  }

  // Custom domain (enterprise tenants with their own domains)
  // Not a known platform domain - will be resolved via API
  return {
    slug: null,
    isApex: false,
    usePathRouting: false,
    customDomain: host,
    routingMode: config.mode,
  };
}

// =============================================================================
// Helper Functions
// =============================================================================

/**
 * Check if subdomain routing is currently active.
 *
 * @returns True if using subdomain routing, false if using path routing
 */
export function isSubdomainRoutingActive(): boolean {
  const result = getEcosystemFromHost();
  return !result.usePathRouting;
}

/**
 * Check if we're on the apex domain (no ecosystem context).
 *
 * @returns True if on apex domain (e.g., laborforge.io)
 */
export function isApexDomain(): boolean {
  return getEcosystemFromHost().isApex;
}

/**
 * Check if using path-based routing.
 *
 * @returns True if using path-based routing
 */
export function isPathRouting(): boolean {
  return getEcosystemFromHost().usePathRouting;
}

/**
 * @deprecated Use isPathRouting() instead. Kept for backward compatibility.
 */
export function isDevEnvironment(): boolean {
  return isPathRouting();
}

/**
 * Get the current routing mode from configuration.
 *
 * @returns The configured routing mode
 */
export function getRoutingMode(): RoutingMode {
  return getRoutingConfig().mode;
}

/**
 * Get the base URL for API calls based on the current environment.
 *
 * @returns Base URL for API calls
 */
export function getApiBaseUrl(): string {
  // Explicit environment variable takes priority
  const envApiUrl = import.meta.env.VITE_API_URL;
  if (envApiUrl) {
    return envApiUrl;
  }

  // In subdomain routing, API is at the same origin
  if (isSubdomainRoutingActive()) {
    return window.location.origin;
  }

  // In path routing, use localhost (or configured port)
  return `http://localhost:${import.meta.env.VITE_API_PORT || '8000'}`;
}

// =============================================================================
// URL Building
// =============================================================================

/**
 * Build a URL for navigating to an ecosystem.
 *
 * Respects the current routing mode:
 * - Path routing: /ecosystem/{slug}/{path}
 * - Subdomain routing: {protocol}://{slug}.{domain}/{path}
 *
 * @param ecosystemSlug - Target ecosystem slug
 * @param path - Path within the ecosystem (default: "/")
 * @returns URL to navigate to
 *
 * @example
 * // Path routing (localhost):
 * buildEcosystemUrl("admin", "/dashboard")
 * // Returns: "/ecosystem/admin/dashboard"
 *
 * @example
 * // Subdomain routing (admin.laborforge.localhost):
 * buildEcosystemUrl("brand", "/agents")
 * // Returns: "https://brand.laborforge.localhost/agents"
 *
 * @example
 * // Production (admin.laborforge.io):
 * buildEcosystemUrl("brand", "/agents")
 * // Returns: "https://brand.laborforge.io/agents"
 */
export function buildEcosystemUrl(ecosystemSlug: string, path: string = '/'): string {
  const hostInfo = getEcosystemFromHost();
  const config = getRoutingConfig();
  const cleanPath = path.startsWith('/') ? path : `/${path}`;

  // Path routing: simple path-based URL
  if (hostInfo.usePathRouting) {
    return `/ecosystem/${ecosystemSlug}${cleanPath}`;
  }

  // Subdomain routing: build full URL with subdomain
  const currentHost = window.location.hostname.toLowerCase();
  const protocol = window.location.protocol;
  const port = window.location.port;

  // Determine which domain to use
  let targetDomain: string;

  if (currentHost.endsWith(`.${config.localDomain}`) || currentHost === config.localDomain) {
    // Local development subdomain routing
    targetDomain = config.localDomain;
  } else if (currentHost.endsWith(`.${config.platformDomain}`) || isApexOf(currentHost, config.platformDomain)) {
    // Production subdomain routing
    targetDomain = config.platformDomain;
  } else if (hostInfo.customDomain) {
    // Custom domain - stay on same domain or redirect to platform
    // For cross-ecosystem navigation from custom domain, redirect to platform subdomain
    targetDomain = config.platformDomain;
  } else {
    // Fallback to platform domain
    targetDomain = config.platformDomain;
  }

  // Build port suffix (only for non-standard ports)
  const portSuffix = port && port !== '80' && port !== '443' ? `:${port}` : '';

  return `${protocol}//${ecosystemSlug}.${targetDomain}${portSuffix}${cleanPath}`;
}

/**
 * Navigate to a different ecosystem.
 *
 * @param ecosystemSlug - Target ecosystem slug
 * @param path - Path within the ecosystem (default: "/")
 */
export function navigateToEcosystem(ecosystemSlug: string, path: string = '/'): void {
  window.location.href = buildEcosystemUrl(ecosystemSlug, path);
}

/**
 * Build a URL for the apex/platform domain.
 *
 * Use this when navigating from a subdomain back to platform-level pages
 * like /discover, /login, /status, etc.
 *
 * @param path - Path on the apex domain (e.g., "/discover", "/login")
 * @returns Full URL to the apex domain, or just the path if already on apex/path routing
 *
 * @example
 * // On subdomain admin.laborforge.localhost:
 * buildApexUrl("/discover")
 * // Returns: "http://laborforge.localhost/discover"
 *
 * @example
 * // On localhost (path routing):
 * buildApexUrl("/discover")
 * // Returns: "/discover" (no domain switch needed)
 */
export function buildApexUrl(path: string): string {
  const hostInfo = getEcosystemFromHost();
  const config = getRoutingConfig();
  const cleanPath = path.startsWith('/') ? path : `/${path}`;

  // If using path routing, just return the path (no domain switch needed)
  if (hostInfo.usePathRouting) {
    return cleanPath;
  }

  // Subdomain routing: build full URL to apex domain
  const protocol = window.location.protocol;
  const port = window.location.port;
  const currentHost = window.location.hostname.toLowerCase();

  // Determine which apex domain to use
  let apexDomain: string;

  if (currentHost.endsWith(`.${config.localDomain}`) || currentHost === config.localDomain) {
    apexDomain = config.localDomain;
  } else if (currentHost.endsWith(`.${config.platformDomain}`) || currentHost === config.platformDomain) {
    apexDomain = config.platformDomain;
  } else {
    // Custom domain - redirect to platform apex
    apexDomain = config.platformDomain;
  }

  // Build port suffix (only for non-standard ports)
  const portSuffix = port && port !== '80' && port !== '443' ? `:${port}` : '';

  return `${protocol}//${apexDomain}${portSuffix}${cleanPath}`;
}

/**
 * Navigate to the apex/platform domain.
 *
 * @param path - Path on the apex domain (e.g., "/discover")
 */
export function navigateToApex(path: string): void {
  const url = buildApexUrl(path);
  if (url.startsWith('http')) {
    window.location.href = url;
  } else {
    // Path routing - can use history API
    window.location.pathname = url;
  }
}

/**
 * Build an internal path that works with the current routing mode.
 *
 * Unlike buildEcosystemUrl(), this returns a path suitable for React Router
 * navigation within the same ecosystem.
 *
 * @param path - The path within the ecosystem
 * @param ecosystemSlug - Optional ecosystem slug (for cross-ecosystem in path mode)
 * @returns Path for use with <Link> or navigate()
 */
export function buildInternalPath(path: string, ecosystemSlug?: string): string {
  const hostInfo = getEcosystemFromHost();
  const cleanPath = path.startsWith('/') ? path : `/${path}`;

  if (hostInfo.usePathRouting) {
    // Path routing: include ecosystem prefix
    const slug = ecosystemSlug ?? hostInfo.slug;
    if (slug) {
      return `/ecosystem/${slug}${cleanPath}`;
    }
    return cleanPath;
  }

  // Subdomain routing: root-relative path
  // Cross-ecosystem navigation requires buildEcosystemUrl() instead
  if (ecosystemSlug && ecosystemSlug !== hostInfo.slug) {
    return buildEcosystemUrl(ecosystemSlug, cleanPath);
  }

  return cleanPath;
}

// =============================================================================
// Debugging
// =============================================================================

/**
 * Get debugging information about the current routing state.
 * Useful for troubleshooting routing issues.
 */
export function getRoutingDebugInfo(): Record<string, unknown> {
  const config = getRoutingConfig();
  const hostInfo = getEcosystemFromHost();

  return {
    config: {
      mode: config.mode,
      platformDomain: config.platformDomain,
      localDomain: config.localDomain,
    },
    resolved: {
      hostname: window.location.hostname,
      slug: hostInfo.slug,
      isApex: hostInfo.isApex,
      usePathRouting: hostInfo.usePathRouting,
      customDomain: hostInfo.customDomain,
      routingMode: hostInfo.routingMode,
    },
    environment: {
      VITE_ROUTING_MODE: import.meta.env.VITE_ROUTING_MODE,
      VITE_PLATFORM_DOMAIN: import.meta.env.VITE_PLATFORM_DOMAIN,
      VITE_LOCAL_DOMAIN: import.meta.env.VITE_LOCAL_DOMAIN,
      VITE_API_URL: import.meta.env.VITE_API_URL,
    },
  };
}
