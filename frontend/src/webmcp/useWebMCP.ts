import { useEffect, useRef } from 'react'
import { useLocation, useParams } from 'react-router-dom'
import { useSession } from '../components/SessionManager'
import { WebMCPBridge, WebMCPContext } from './WebMCPBridge'
/**
 * React Hook for WebMCP Integration
 *
 * Registers appropriate tools based on current page context.
 * Automatically handles cleanup on unmount or context change.
 *
 * Usage:
 *   function DiscoverPage() {
 *     useWebMCP('discover');
 *     // ... rest of component
 *   }
 */



/**
 * Page types that can have WebMCP tools registered
 */
export type WebMCPPage =
  | 'landing'
  | 'discover'
  | 'discover-ecosystems'
  | 'discover-agents'
  | 'discover-content'
  | 'discover-conversations'
  | 'discover-workflows'
  | 'discover-media'
  | 'discover-social'
  | 'discover-skills'
  | 'discover-projects'
  | 'discover-jobs'
  | 'ecosystem-detail'
  | 'agent-detail'
  | 'content-detail'
  | 'workflow-detail'
  | 'project-detail'
  | 'room-detail'
  | 'social-post-detail'
  | 'conversation-detail'

export interface UseWebMCPOptions {
  ecosystemSlug?: string
  pathname?: string
}

/**
 * React hook for WebMCP integration.
 * Registers appropriate tools based on current page context.
 *
 * @param page - The type of discover page being rendered
 *
 * @example
 * ```tsx
 * function DiscoverPage() {
 *   useWebMCP('discover');
 *   return <div>...</div>;
 * }
 * ```
 */
export function useWebMCP(page: WebMCPPage, options?: UseWebMCPOptions): void {
  const location = useLocation()
  const params = useParams<{
    slug?: string
    ecosystemSlug?: string
    agentSlug?: string
  }>()
  const { isAuthenticated } = useSession()
  const bridgeRef = useRef<WebMCPBridge | null>(null)

  useEffect(() => {
    // Skip if browser doesn't support WebMCP
    if (!('modelContext' in navigator)) {
      return
    }

    // Get or create bridge instance
    if (!bridgeRef.current) {
      bridgeRef.current = WebMCPBridge.getInstance()
    }

    const bridge = bridgeRef.current

    // Determine ecosystem slug from various param patterns
    const ecosystemSlug =
      options?.ecosystemSlug ||
      params.ecosystemSlug ||
      (page === 'ecosystem-detail' ? params.slug : undefined)

    const context: WebMCPContext = {
      page,
      ecosystemSlug,
      isAuthenticated,
      pathname: options?.pathname || location.pathname
    }

    // Register tools for this context
    bridge.registerForContext(context)

    // Cleanup on unmount or context change
    return () => {
      bridge.clearContext()
    }
  }, [
    page,
    params.slug,
    params.ecosystemSlug,
    params.agentSlug,
    isAuthenticated,
    location.pathname,
    options?.ecosystemSlug,
    options?.pathname
  ])
}

/**
 * Check if WebMCP is supported in current browser
 *
 * @returns true if navigator.modelContext is available
 *
 * @example
 * ```tsx
 * function MyComponent() {
 *   const webMCPSupported = useWebMCPSupported();
 *   if (webMCPSupported) {
 *     // Show WebMCP-related UI
 *   }
 * }
 * ```
 */
export function useWebMCPSupported(): boolean {
  return 'modelContext' in navigator && navigator.modelContext !== undefined
}

/**
 * Get current WebMCP tool count (for debugging/display)
 *
 * @returns Number of currently registered tools
 */
export function useWebMCPToolCount(): number {
  const bridgeRef = useRef<WebMCPBridge | null>(null)

  if (!bridgeRef.current && 'modelContext' in navigator) {
    bridgeRef.current = WebMCPBridge.getInstance()
  }

  return bridgeRef.current?.getToolCount() ?? 0
}

/**
 * Get debug info about current WebMCP state
 *
 * @returns Object with debugging information
 */
export function useWebMCPDebug(): {
  supported: boolean
  toolCount: number
  toolNames: string[]
  context: WebMCPContext | null
} {
  const bridgeRef = useRef<WebMCPBridge | null>(null)

  if (!bridgeRef.current && 'modelContext' in navigator) {
    bridgeRef.current = WebMCPBridge.getInstance()
  }

  const bridge = bridgeRef.current

  return {
    supported: bridge?.supported ?? false,
    toolCount: bridge?.getToolCount() ?? 0,
    toolNames: bridge?.getToolNames() ?? [],
    context: bridge?.context ?? null
  }
}
