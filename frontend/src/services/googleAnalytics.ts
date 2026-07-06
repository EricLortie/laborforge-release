import axios from 'axios'
/**
 * Google Analytics 4 (GA4) Tracking Service
 *
 * Provides dual-tagging support:
 * - System-wide tracking: Platform-level GA property (from admin ecosystem)
 * - Ecosystem-specific tracking: Tenant GA property (per-ecosystem)
 *
 * Usage:
 *   import { initGA, trackPageView, trackEvent } from '@/services/googleAnalytics';
 *
 *   // Initialize (called once on app load)
 *   await initGA();
 *
 *   // Track page views (called on route change)
 *   trackPageView('/ecosystem/my-eco/chat');
 *
 *   // Track custom events
 *   trackEvent('button_click', { button_name: 'send_message' });
 */



// GA4 gtag function type
declare global {
  interface Window {
    dataLayer: unknown[];
    gtag: (...args: unknown[]) => void;
  }
}

// Configuration state
interface GAPrivacySettings {
  anonymize_ip?: boolean;
  respect_dnt?: boolean;
  allow_opt_out?: boolean;
  consent_mode?: string;
}

interface GAConfig {
  systemMeasurementId: string | null;
  ecosystemMeasurementId: string | null;
  initialized: boolean;
  ecosystemSlug: string | null;
  privacy: GAPrivacySettings;
  debugMode: boolean;
}

const gaConfig: GAConfig = {
  systemMeasurementId: null,
  ecosystemMeasurementId: null,
  initialized: false,
  ecosystemSlug: null,
  privacy: {},
  debugMode: false,
};

/** Page views requested before gtag finished loading — flushed once init completes. */
let pendingPageView: { pagePath: string; pageTitle?: string } | null = null;

function isDoNotTrackEnabled(): boolean {
  if (typeof navigator === 'undefined') return false;
  const dnt = navigator.doNotTrack;
  return dnt === '1' || dnt === 'yes';
}

function shouldSkipTrackingForPrivacy(privacy: GAPrivacySettings): boolean {
  if (privacy.respect_dnt && isDoNotTrackEnabled()) {
    return true;
  }
  return false;
}

function isLocalDevHost(): boolean {
  if (typeof window === 'undefined') return false;
  const host = window.location.hostname.toLowerCase();
  return host === 'localhost' || host === '127.0.0.1' || host.endsWith('.local');
}

/**
 * Load the GA4 gtag.js script dynamically
 */
function loadGtagScript(measurementId: string): Promise<void> {
  return new Promise((resolve, reject) => {
    // Check if script already loaded
    if (document.querySelector(`script[src*="googletagmanager.com/gtag/js?id=${measurementId}"]`)) {
      resolve();
      return;
    }

    const script = document.createElement('script');
    script.async = true;
    script.src = `https://www.googletagmanager.com/gtag/js?id=${measurementId}`;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error(`Failed to load GA script for ${measurementId}`));
    document.head.appendChild(script);
  });
}

/**
 * Initialize the gtag function and dataLayer
 */
function initGtag(): void {
  window.dataLayer = window.dataLayer || [];
  // gtag.js only processes dataLayer entries that are the literal `arguments`
  // object from the call site. Pushing a rest-parameter array (`...args`)
  // instead means gtag.js silently ignores every `config`/`event`/`get`
  // command: the library still loads and fires its GTM lifecycle pings, but the
  // GA4 property is never activated, so no `/g/collect` hit is ever sent and the
  // dashboards stay empty. Push `arguments` verbatim — the canonical snippet.
  window.gtag = function gtag() {
    // eslint-disable-next-line prefer-rest-params
    window.dataLayer.push(arguments);
  };
  window.gtag('js', new Date());
}

/**
 * Configure a GA4 property
 */
function configureProperty(measurementId: string, options: Record<string, unknown> = {}): void {
  if (!window.gtag) return;

  window.gtag('config', measurementId, {
    send_page_view: false, // We'll manually track page views
    ...options,
  });
}

/**
 * Fetch GA configuration from the API
 */
async function fetchGAConfig(ecosystemSlug?: string): Promise<{
  system_ga_measurement_id: string | null;
  ecosystem_ga_measurement_id: string | null;
  tracking?: Record<string, boolean>;
  privacy?: GAPrivacySettings;
  debug_mode?: boolean;
  browser_tracking_enabled?: boolean;
}> {
  try {
    const params = ecosystemSlug ? { ecosystem_slug: ecosystemSlug } : {};
    const response = await axios.get('/api/public/analytics-config', { params });
    return response.data;
  } catch (error) {
    console.warn('[GA] Failed to fetch analytics config:', error);
    return {
      system_ga_measurement_id: null,
      ecosystem_ga_measurement_id: null,
    };
  }
}

/**
 * Initialize Google Analytics
 *
 * @param ecosystemSlug - Optional ecosystem slug for ecosystem-specific tracking
 */
export async function initGA(ecosystemSlug?: string): Promise<void> {
  const allowLocal =
    import.meta.env.VITE_GA_ENABLE_LOCAL === 'true' ||
    Boolean(import.meta.env.VITE_GA_MEASUREMENT_ID);

  // Local stacks skip third-party scripts unless explicitly enabled for GA testing.
  if (isLocalDevHost() && !allowLocal) {
    gaConfig.initialized = false;
    gaConfig.systemMeasurementId = null;
    gaConfig.ecosystemMeasurementId = null;
    gaConfig.ecosystemSlug = ecosystemSlug || null;
    gaConfig.privacy = {};
    gaConfig.debugMode = false;
    return;
  }

  // Skip if already initialized with the same ecosystem
  if (gaConfig.initialized && gaConfig.ecosystemSlug === (ecosystemSlug || null)) {
    return;
  }

  try {
    // Fetch configuration from API
    const config = await fetchGAConfig(ecosystemSlug);
    gaConfig.systemMeasurementId = config.system_ga_measurement_id;
    gaConfig.ecosystemMeasurementId = config.ecosystem_ga_measurement_id;
    gaConfig.ecosystemSlug = ecosystemSlug || null;
    gaConfig.privacy = config.privacy || {};
    gaConfig.debugMode = Boolean(config.debug_mode);

    // Dev override: force a local measurement ID without re-seeding
    if (isLocalDevHost() && import.meta.env.VITE_GA_MEASUREMENT_ID) {
      gaConfig.systemMeasurementId = import.meta.env.VITE_GA_MEASUREMENT_ID;
    }

    if (shouldSkipTrackingForPrivacy(gaConfig.privacy)) {
      console.debug('[GA] Do Not Track enabled — skipping initialization');
      gaConfig.initialized = false;
      return;
    }

    // Skip if no measurement IDs configured
    if (!gaConfig.systemMeasurementId && !gaConfig.ecosystemMeasurementId) {
      console.debug('[GA] No measurement IDs configured, skipping initialization');
      return;
    }

    // Initialize gtag
    initGtag();

    const gtagOptions: Record<string, unknown> = {};
    if (gaConfig.privacy.anonymize_ip) {
      gtagOptions.anonymize_ip = true;
    }
    if (gaConfig.debugMode) {
      gtagOptions.debug_mode = true;
    }
    // Tag every event with the ecosystem custom dimension (multi-tenant model A —
    // one property sliced per tenant; read server-side as customEvent:ecosystem).
    gtagOptions.ecosystem = gaConfig.ecosystemSlug || 'platform';

    // Load and configure system-wide GA (primary)
    if (gaConfig.systemMeasurementId) {
      await loadGtagScript(gaConfig.systemMeasurementId);
      configureProperty(gaConfig.systemMeasurementId, gtagOptions);
      console.debug('[GA] System GA initialized:', gaConfig.systemMeasurementId);
    }

    // Load and configure ecosystem-specific GA (secondary)
    if (gaConfig.ecosystemMeasurementId && gaConfig.ecosystemMeasurementId !== gaConfig.systemMeasurementId) {
      await loadGtagScript(gaConfig.ecosystemMeasurementId);
      configureProperty(gaConfig.ecosystemMeasurementId, gtagOptions);
      console.debug('[GA] Ecosystem GA initialized:', gaConfig.ecosystemMeasurementId);
    }

    gaConfig.initialized = true;
    console.debug('[GA] Google Analytics initialized successfully');
    flushPendingPageView();
  } catch (error) {
    console.error('[GA] Failed to initialize Google Analytics:', error);
  }
}

function flushPendingPageView(): void {
  if (!pendingPageView) return;
  const { pagePath, pageTitle } = pendingPageView;
  pendingPageView = null;
  trackPageView(pagePath, pageTitle);
}

/**
 * Update ecosystem context (when user navigates to a different ecosystem)
 */
export async function updateEcosystemContext(ecosystemSlug?: string): Promise<void> {
  if (gaConfig.ecosystemSlug === (ecosystemSlug || null)) {
    return; // No change needed
  }

  // Re-initialize with new ecosystem context
  gaConfig.initialized = false;
  await initGA(ecosystemSlug);
}

/**
 * Track a page view
 *
 * @param pagePath - The page path (e.g., '/ecosystem/my-eco/chat')
 * @param pageTitle - Optional page title
 */
export function trackPageView(pagePath: string, pageTitle?: string): void {
  if (!gaConfig.initialized || !window.gtag) {
    // initGA is async (config fetch + script load). The provider schedules
    // trackPageView after 100ms, which often fires before we are ready — queue
    // the latest path so the first real page view is not lost.
    pendingPageView = { pagePath, pageTitle };
    console.debug('[GA] Queued page view until initialization:', pagePath);
    return;
  }

  const eventParams: Record<string, string> = {
    page_path: pagePath,
    page_location: typeof window !== 'undefined' ? window.location.href : pagePath,
    // Ecosystem custom dimension (model A) — also set at config level; included
    // here so page_view (the primary audience metric) always carries it.
    ecosystem: gaConfig.ecosystemSlug || 'platform',
  };

  if (pageTitle) {
    eventParams.page_title = pageTitle;
  }

  // Track to system GA
  if (gaConfig.systemMeasurementId) {
    window.gtag('event', 'page_view', {
      ...eventParams,
      send_to: gaConfig.systemMeasurementId,
    });
  }

  // Track to ecosystem GA
  if (gaConfig.ecosystemMeasurementId && gaConfig.ecosystemMeasurementId !== gaConfig.systemMeasurementId) {
    window.gtag('event', 'page_view', {
      ...eventParams,
      send_to: gaConfig.ecosystemMeasurementId,
    });
  }

  console.debug('[GA] Page view tracked:', pagePath);
}

/**
 * Track a custom event
 *
 * @param eventName - GA4 event name (e.g., 'button_click', 'form_submit')
 * @param eventParams - Event parameters
 * @param options - Tracking options
 */
export function trackEvent(
  eventName: string,
  eventParams: Record<string, unknown> = {},
  options: {
    systemOnly?: boolean; // Only send to system GA
    ecosystemOnly?: boolean; // Only send to ecosystem GA
  } = {}
): void {
  if (!gaConfig.initialized || !window.gtag) {
    console.debug('[GA] Not initialized, skipping event:', eventName);
    return;
  }

  // Add ecosystem context to event params
  const enrichedParams = {
    ...eventParams,
    ecosystem_slug: gaConfig.ecosystemSlug || 'platform',
    // Canonical custom-dimension param (read server-side as customEvent:ecosystem).
    ecosystem: gaConfig.ecosystemSlug || 'platform',
  };

  // Track to system GA
  if (gaConfig.systemMeasurementId && !options.ecosystemOnly) {
    window.gtag('event', eventName, {
      ...enrichedParams,
      send_to: gaConfig.systemMeasurementId,
    });
  }

  // Track to ecosystem GA
  if (
    gaConfig.ecosystemMeasurementId &&
    gaConfig.ecosystemMeasurementId !== gaConfig.systemMeasurementId &&
    !options.systemOnly
  ) {
    window.gtag('event', eventName, {
      ...enrichedParams,
      send_to: gaConfig.ecosystemMeasurementId,
    });
  }

  console.debug('[GA] Event tracked:', eventName, enrichedParams);
}

/**
 * Track user engagement events
 */
export const GAEvents = {
  // Chat events
  chatStarted: (agentSlug: string) =>
    trackEvent('chat_started', { agent_slug: agentSlug }),
  messageSent: (agentSlug: string, messageLength: number) =>
    trackEvent('message_sent', { agent_slug: agentSlug, message_length: messageLength }),
  messageReceived: (agentSlug: string) =>
    trackEvent('message_received', { agent_slug: agentSlug }),

  // Content events
  contentViewed: (contentId: number, contentType: string) =>
    trackEvent('content_viewed', { content_id: contentId, content_type: contentType }),
  contentDownloaded: (contentId: number, contentType: string) =>
    trackEvent('content_downloaded', { content_id: contentId, content_type: contentType }),

  // Navigation events
  ecosystemVisited: (ecosystemSlug: string) =>
    trackEvent('ecosystem_visited', { visited_ecosystem: ecosystemSlug }),
  agentViewed: (agentSlug: string) =>
    trackEvent('agent_viewed', { viewed_agent: agentSlug }),

  // Auth events (system-only for privacy)
  userSignedUp: () =>
    trackEvent('sign_up', {}, { systemOnly: true }),
  userLoggedIn: () =>
    trackEvent('login', {}, { systemOnly: true }),
  userLoggedOut: () =>
    trackEvent('logout', {}, { systemOnly: true }),

  // Engagement events
  toolUsed: (toolName: string) =>
    trackEvent('tool_used', { tool_name: toolName }),
  searchPerformed: (query: string) =>
    trackEvent('search', { search_term: query }),
};

/**
 * Check if GA is initialized
 */
export function isGAInitialized(): boolean {
  return gaConfig.initialized;
}

/**
 * Get current GA configuration (for debugging)
 */
export function getGAConfig(): Readonly<GAConfig> {
  return { ...gaConfig };
}
