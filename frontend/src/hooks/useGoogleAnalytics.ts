import { useEffect, useRef } from 'react'
import { useLocation, useParams } from 'react-router-dom'
import { initGA, isGAInitialized, trackPageView, updateEcosystemContext } from '../services/googleAnalytics'
/**
 * React hook for Google Analytics integration
 *
 * This hook:
 * - Initializes GA on mount
 * - Tracks page views on route changes
 * - Updates ecosystem context when navigating between ecosystems
 */



interface UseGoogleAnalyticsOptions {
  /**
   * Whether to track page views automatically on route change
   * @default true
   */
  trackPageViews?: boolean;
}

/**
 * Hook to integrate Google Analytics with React Router
 *
 * Usage:
 *   function App() {
 *     useGoogleAnalytics();
 *     return <RouterProvider router={router} />;
 *   }
 */
export function useGoogleAnalytics(options: UseGoogleAnalyticsOptions = {}): void {
  const { trackPageViews = true } = options;
  const location = useLocation();
  const params = useParams<{ slug?: string }>();
  const previousPathRef = useRef<string>('');
  const previousEcosystemRef = useRef<string | undefined>(undefined);

  // Extract ecosystem slug from URL params or path
  const ecosystemSlug = params.slug || extractEcosystemFromPath(location.pathname);

  // Initialize GA and update ecosystem context
  useEffect(() => {
    const initialize = async () => {
      if (!isGAInitialized() || previousEcosystemRef.current !== ecosystemSlug) {
        await initGA(ecosystemSlug);
        previousEcosystemRef.current = ecosystemSlug;
      }
    };

    initialize();
  }, [ecosystemSlug]);

  // Track page views on route change
  useEffect(() => {
    if (!trackPageViews) return;

    const currentPath = location.pathname + location.search;

    // Only track if path actually changed (avoid double-tracking)
    if (currentPath !== previousPathRef.current) {
      previousPathRef.current = currentPath;

      // Small delay to ensure GA is initialized
      const timeoutId = setTimeout(() => {
        trackPageView(currentPath, document.title);
      }, 100);

      return () => clearTimeout(timeoutId);
    }
  }, [location.pathname, location.search, trackPageViews]);
}

/**
 * Extract ecosystem slug from URL path
 */
function extractEcosystemFromPath(pathname: string): string | undefined {
  // Match patterns like /ecosystem/{slug}/... or /e/{slug}/...
  const ecosystemMatch = pathname.match(/^\/(?:ecosystem|e)\/([^/]+)/);
  if (ecosystemMatch) {
    return ecosystemMatch[1];
  }

  // Match patterns like /discover/ecosystem/{slug}
  const discoverMatch = pathname.match(/^\/discover\/ecosystem\/([^/]+)/);
  if (discoverMatch) {
    return discoverMatch[1];
  }

  return undefined;
}

/**
 * Hook to manually update ecosystem context
 * Use this when you know the ecosystem context outside of URL
 */
export function useUpdateGAEcosystemContext(ecosystemSlug?: string): void {
  useEffect(() => {
    if (ecosystemSlug) {
      updateEcosystemContext(ecosystemSlug);
    }
  }, [ecosystemSlug]);
}

export default useGoogleAnalytics;
