/// <reference types="vite/client" />

/**
 * Type definitions for Vite environment variables.
 *
 * All VITE_* prefixed variables are exposed to the frontend.
 * See .env.example for documentation on each variable.
 */
interface ImportMetaEnv {
  // API Configuration
  readonly VITE_API_URL?: string;
  readonly VITE_API_PORT?: string;

  // Routing Configuration
  /**
   * Routing mode: 'auto' | 'path' | 'subdomain'
   * - auto: Detect from hostname (default)
   * - path: Always use /ecosystem/{slug}/* paths
   * - subdomain: Always use {slug}.domain/* subdomains
   */
  readonly VITE_ROUTING_MODE?: 'auto' | 'path' | 'subdomain';

  /**
   * Platform domain for production subdomains.
   * Default: 'laborforge.io'
   */
  readonly VITE_PLATFORM_DOMAIN?: string;

  /**
   * Local development domain for subdomain testing.
   * Default: 'laborforge.localhost'
   */
  readonly VITE_LOCAL_DOMAIN?: string;

  // Analytics
  readonly VITE_GA_MEASUREMENT_ID?: string;
  /** Set to "true" to load GA on localhost (otherwise skipped to avoid prod pollution) */
  readonly VITE_GA_ENABLE_LOCAL?: string;

  // Feature Flags
  readonly VITE_ROUTING_DEBUG?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
