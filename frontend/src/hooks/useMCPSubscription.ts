import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { ResourceNotification, ResourceSubscription } from '../types/mcp'
/**
 * useMCPSubscription - Hook for MCP 2025-11-25 resource subscriptions
 *
 * Enables real-time updates for MCP resources via SSE (Server-Sent Events).
 * Integrates with the resource subscription system for push notifications.
 */



// =============================================================================
// Types
// =============================================================================

export interface UseMCPSubscriptionOptions {
  /** MCP server name (e.g., 'analytics', 'memory') */
  serverName: string
  /** Resource URI to subscribe to (e.g., 'ui://analytics/dashboard') */
  uri: string
  /** MCP session ID (required for subscriptions) */
  sessionId: string
  /** Whether subscription is enabled */
  enabled?: boolean
  /** Callback when resource changes */
  onChange?: (notification: ResourceNotification) => void
  /** Auto-invalidate react-query cache on change */
  invalidateQueries?: string[][]
}

export interface UseMCPSubscriptionResult {
  /** Whether currently subscribed */
  isSubscribed: boolean
  /** Whether connection is active */
  isConnected: boolean
  /** Last notification received */
  lastNotification: ResourceNotification | null
  /** Connection error */
  error: Error | null
  /** Manually subscribe */
  subscribe: () => Promise<boolean>
  /** Manually unsubscribe */
  unsubscribe: () => Promise<boolean>
  /** Reconnect after disconnect */
  reconnect: () => void
}

// =============================================================================
// API Functions
// =============================================================================

const API_BASE = '/api/mcp'

function buildMCPHeaders(sessionId: string): Record<string, string> {
  // SEC-008: Auth is now via httpOnly cookies (sent via credentials: 'include')
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    'MCP-Session-Id': sessionId,
  }
  // Note: No Authorization header needed - cookies handle auth
  const ecosystemId = localStorage.getItem('ecosystemId')
  if (ecosystemId) {
    headers['X-Ecosystem-ID'] = ecosystemId
  }
  return headers
}

async function subscribeToResource(
  serverName: string,
  uri: string,
  sessionId: string
): Promise<boolean> {
  const response = await fetch(`${API_BASE}/${serverName}/resources/subscribe`, {
    method: 'POST',
    headers: buildMCPHeaders(sessionId),
    credentials: 'include',
    body: JSON.stringify({ uri }),
  })
  return response.ok
}

async function unsubscribeFromResource(
  serverName: string,
  uri: string,
  sessionId: string
): Promise<boolean> {
  const response = await fetch(
    `${API_BASE}/${serverName}/resources/unsubscribe`,
    {
      method: 'POST',
      headers: {
        ...buildMCPHeaders(sessionId),
      },
      credentials: 'include',
      body: JSON.stringify({ uri }),
    }
  )
  return response.ok
}

// =============================================================================
// Main Hook
// =============================================================================

export function useMCPSubscription({
  serverName,
  uri,
  sessionId,
  enabled = true,
  onChange,
  invalidateQueries,
}: UseMCPSubscriptionOptions): UseMCPSubscriptionResult {
  const queryClient = useQueryClient()
  const [isSubscribed, setIsSubscribed] = useState(false)
  const [isConnected, setIsConnected] = useState(false)
  const [lastNotification, setLastNotification] =
    useState<ResourceNotification | null>(null)
  const [error, setError] = useState<Error | null>(null)

  const eventSourceRef = useRef<EventSource | null>(null)
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null)
  const reconnectAttemptsRef = useRef(0)

  // Connect to SSE stream
  const connect = useCallback(() => {
    if (!enabled || !sessionId) return

    // Close existing connection
    if (eventSourceRef.current) {
      eventSourceRef.current.close()
    }

    try {
      // Build SSE URL for resource notifications
      const sseUrl = `${API_BASE}/${serverName}/resources/stream?uri=${encodeURIComponent(uri)}&sessionId=${encodeURIComponent(sessionId)}`

      const eventSource = new EventSource(sseUrl)
      eventSourceRef.current = eventSource

      eventSource.onopen = () => {
        setIsConnected(true)
        setError(null)
        reconnectAttemptsRef.current = 0
      }

      eventSource.onmessage = (event) => {
        try {
          const notification: ResourceNotification = JSON.parse(event.data)
          setLastNotification(notification)
          onChange?.(notification)

          // Invalidate specified queries
          if (invalidateQueries) {
            invalidateQueries.forEach((queryKey) => {
              queryClient.invalidateQueries(queryKey)
            })
          }
        } catch (err) {
          console.error('[MCP Subscription] Failed to parse notification:', err)
        }
      }

      eventSource.onerror = () => {
        setIsConnected(false)
        eventSourceRef.current = null

        // Attempt reconnection with exponential backoff
        if (enabled && reconnectAttemptsRef.current < 10) {
          const delay = Math.min(
            1000 * Math.pow(2, reconnectAttemptsRef.current),
            30000
          )
          reconnectTimeoutRef.current = setTimeout(() => {
            reconnectAttemptsRef.current++
            connect()
          }, delay)
        } else {
          setError(new Error('Connection failed after multiple attempts'))
        }
      }
    } catch (err) {
      setError(
        err instanceof Error ? err : new Error('Failed to connect to SSE')
      )
    }
  }, [
    enabled,
    serverName,
    uri,
    sessionId,
    onChange,
    invalidateQueries,
    queryClient,
  ])

  // Subscribe to resource
  const subscribe = useCallback(async (): Promise<boolean> => {
    if (!sessionId) return false

    try {
      const success = await subscribeToResource(serverName, uri, sessionId)
      if (success) {
        setIsSubscribed(true)
        connect()
      }
      return success
    } catch (err) {
      setError(err instanceof Error ? err : new Error('Subscribe failed'))
      return false
    }
  }, [serverName, uri, sessionId, connect])

  // Unsubscribe from resource
  const unsubscribe = useCallback(async (): Promise<boolean> => {
    if (!sessionId) return false

    try {
      // Close SSE connection
      if (eventSourceRef.current) {
        eventSourceRef.current.close()
        eventSourceRef.current = null
      }

      const success = await unsubscribeFromResource(serverName, uri, sessionId)
      if (success) {
        setIsSubscribed(false)
        setIsConnected(false)
      }
      return success
    } catch (err) {
      setError(err instanceof Error ? err : new Error('Unsubscribe failed'))
      return false
    }
  }, [serverName, uri, sessionId])

  // Reconnect
  const reconnect = useCallback(() => {
    reconnectAttemptsRef.current = 0
    connect()
  }, [connect])

  // Auto-subscribe on mount if enabled
  useEffect(() => {
    if (enabled && sessionId) {
      subscribe()
    }

    return () => {
      // Cleanup on unmount
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current)
      }
      if (eventSourceRef.current) {
        eventSourceRef.current.close()
      }
    }
  }, [enabled, sessionId, subscribe])

  return {
    isSubscribed,
    isConnected,
    lastNotification,
    error,
    subscribe,
    unsubscribe,
    reconnect,
  }
}

// =============================================================================
// Hook for Multiple Subscriptions
// =============================================================================

export interface UseMCPSubscriptionsOptions {
  serverName: string
  sessionId: string
  enabled?: boolean
}

export interface SubscriptionEntry {
  uri: string
  isSubscribed: boolean
  lastNotification: ResourceNotification | null
}

export function useMCPSubscriptions({
  serverName,
  sessionId,
  enabled = true,
}: UseMCPSubscriptionsOptions) {
  const [subscriptions, setSubscriptions] = useState<
    Map<string, SubscriptionEntry>
  >(new Map())

  const addSubscription = useCallback(
    async (uri: string): Promise<boolean> => {
      if (!sessionId) return false

      const success = await subscribeToResource(serverName, uri, sessionId)
      if (success) {
        setSubscriptions((prev) => {
          const next = new Map(prev)
          next.set(uri, { uri, isSubscribed: true, lastNotification: null })
          return next
        })
      }
      return success
    },
    [serverName, sessionId]
  )

  const removeSubscription = useCallback(
    async (uri: string): Promise<boolean> => {
      if (!sessionId) return false

      const success = await unsubscribeFromResource(serverName, uri, sessionId)
      if (success) {
        setSubscriptions((prev) => {
          const next = new Map(prev)
          next.delete(uri)
          return next
        })
      }
      return success
    },
    [serverName, sessionId]
  )

  const handleNotification = useCallback(
    (uri: string, notification: ResourceNotification) => {
      setSubscriptions((prev) => {
        const entry = prev.get(uri)
        if (!entry) return prev

        const next = new Map(prev)
        next.set(uri, { ...entry, lastNotification: notification })
        return next
      })
    },
    []
  )

  return {
    subscriptions: Array.from(subscriptions.values()),
    addSubscription,
    removeSubscription,
    handleNotification,
    serverName,
    sessionId,
    enabled,
  }
}

// =============================================================================
// Hook for UI Resource Subscriptions
// =============================================================================

export interface UseUIResourceSubscriptionOptions {
  /** Full UI resource URI (e.g., 'ui://analytics/dashboard') */
  resourceUri: string
  /** MCP session ID */
  sessionId: string
  /** Whether subscription is enabled */
  enabled?: boolean
  /** Callback when resource content changes */
  onContentChange?: (content: string) => void
}

export function useUIResourceSubscription({
  resourceUri,
  sessionId,
  enabled = true,
  onContentChange,
}: UseUIResourceSubscriptionOptions) {
  const [content, setContent] = useState<string | null>(null)
  const [isLoading, setIsLoading] = useState(false)

  // Extract server name from URI
  const serverName = resourceUri.startsWith('ui://')
    ? resourceUri.slice(5).split('/')[0]
    : ''

  // Fetch initial content
  const fetchContent = useCallback(async () => {
    if (!serverName) return

    setIsLoading(true)
    try {
      const response = await fetch(
        `${API_BASE}/${serverName}/resources/read?uri=${encodeURIComponent(resourceUri)}`
      )
      if (response.ok) {
        const result = await response.json()
        const text = result.contents?.[0]?.text || ''
        setContent(text)
        onContentChange?.(text)
      }
    } catch (err) {
      console.error('[UI Resource] Failed to fetch content:', err)
    } finally {
      setIsLoading(false)
    }
  }, [serverName, resourceUri, onContentChange])

  // Subscribe to changes
  const subscription = useMCPSubscription({
    serverName,
    uri: resourceUri,
    sessionId,
    enabled: enabled && !!serverName,
    onChange: () => {
      // Refetch content when notified of change
      fetchContent()
    },
  })

  // Initial fetch
  useEffect(() => {
    if (enabled && serverName) {
      fetchContent()
    }
  }, [enabled, serverName, fetchContent])

  return {
    content,
    isLoading,
    ...subscription,
    refetch: fetchContent,
  }
}
