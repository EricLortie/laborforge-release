import React, { useEffect, useRef } from 'react'
import { useLocation } from 'react-router-dom'
import { initGA, isGAInitialized, trackPageView } from '../services/googleAnalytics'
/**
 * Google Analytics Provider Component
 *
 * Wraps the application to provide GA tracking functionality.
 * This component:
 * - Initializes GA on mount
 * - Tracks page views on route changes
 * - Updates ecosystem context when navigating between ecosystems
 */



interface GoogleAnalyticsProviderProps {
  children: React.ReactNode;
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

export const GoogleAnalyticsProvider: React.FC<GoogleAnalyticsProviderProps> = ({ children }) => {
  const location = useLocation();
  const previousPathRef = useRef<string>('');
  const previousEcosystemRef = useRef<string | undefined>(undefined);
  const initializingRef = useRef<boolean>(false);

  // Extract ecosystem slug from path
  const ecosystemSlug = extractEcosystemFromPath(location.pathname);

  // Initialize GA and update ecosystem context
  useEffect(() => {
    const initialize = async () => {
      // Prevent concurrent initialization
      if (initializingRef.current) return;

      // Skip if already initialized with same ecosystem
      if (isGAInitialized() && previousEcosystemRef.current === ecosystemSlug) {
        return;
      }

      initializingRef.current = true;
      try {
        await initGA(ecosystemSlug);
        previousEcosystemRef.current = ecosystemSlug;
      } finally {
        initializingRef.current = false;
      }
    };

    initialize();
  }, [ecosystemSlug]);

  // Track page views on route change
  useEffect(() => {
    const currentPath = location.pathname + location.search;

    // Only track if path actually changed
    if (currentPath !== previousPathRef.current) {
      previousPathRef.current = currentPath;

      // Small delay to ensure GA is initialized and page title is updated
      const timeoutId = setTimeout(() => {
        trackPageView(currentPath, document.title);
      }, 100);

      return () => clearTimeout(timeoutId);
    }
  }, [location.pathname, location.search]);

  return <>{children}</>;
};

export default GoogleAnalyticsProvider;
