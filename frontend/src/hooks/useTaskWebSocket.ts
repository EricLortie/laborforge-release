import { useCallback, useEffect, useRef, useState } from 'react'
import { useSession } from '../components/SessionManager'


interface TaskEvent {
  event_type: string
  timestamp: string
  ecosystem_id?: number
  agent_id?: number
  data: {
    task_id: string
    status?: string
    is_paused?: boolean
    last_run?: string
    next_run?: string
    error?: string
    result?: any
    [key: string]: any
  }
}

interface UseTaskWebSocketOptions {
  ecosystemId: number
  onTaskUpdate?: (taskId: string, updates: Partial<TaskEvent['data']>) => void
  enabled?: boolean
}

export function useTaskWebSocket({ ecosystemId, onTaskUpdate, enabled = true }: UseTaskWebSocketOptions) {
  const [isConnected, setIsConnected] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const wsRef = useRef<WebSocket | null>(null)
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null)
  const reconnectAttemptsRef = useRef(0)
  const { session } = useSession()

  const connect = useCallback(() => {
    if (!enabled || !session?.access_token) {
      console.log('[TaskWebSocket] Not connecting: enabled=', enabled, ', has token=', !!session?.access_token)
      return
    }

    // Close existing connection
    if (wsRef.current) {
      wsRef.current.close()
    }

    try {
      // Determine WebSocket protocol based on current page protocol
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
      const host = window.location.host
      
      // Build WebSocket URL with query params
      // Route via /api prefix so production nginx proxies correctly.
      const wsUrl = `${protocol}//${host}/api/ws/monitoring?scope=ecosystem&ecosystem_id=${ecosystemId}&event_types=task_created,task_started,task_running,task_completed,task_failed,task_paused,task_resumed&token=${session.access_token}`
      
      console.log('[TaskWebSocket] Connecting to:', wsUrl.replace(session.access_token, 'TOKEN'))
      
      const ws = new WebSocket(wsUrl)
      wsRef.current = ws

      ws.onopen = () => {
        console.log('[TaskWebSocket] Connected successfully')
        setIsConnected(true)
        setError(null)
        reconnectAttemptsRef.current = 0
      }

      ws.onmessage = (event) => {
        try {
          const message: TaskEvent = JSON.parse(event.data)
          
          console.log('[TaskWebSocket] Received event:', message.event_type, message.data)

          // Handle connection confirmation
          if (message.event_type === 'connected') {
            console.log('[TaskWebSocket] Connection confirmed:', message)
            return
          }

          // Handle task events
          if (message.event_type && message.event_type.startsWith('task_') && message.data?.task_id) {
            const updates: Partial<TaskEvent['data']> = {}

            // Map event types to status changes
            switch (message.event_type) {
              case 'task_started':
                updates.status = 'running'
                updates.last_run = message.timestamp
                updates.is_paused = false
                break
              
              case 'task_running':
                updates.status = 'running'
                updates.is_paused = false
                break
              
              case 'task_completed':
                updates.status = 'completed'
                updates.last_run = message.timestamp
                updates.is_paused = false
                if (message.data.result) {
                  updates.result = message.data.result
                }
                break
              
              case 'task_failed':
                updates.status = 'failed'
                updates.last_run = message.timestamp
                if (message.data.error) {
                  updates.error = message.data.error
                }
                break
              
              case 'task_paused':
                updates.is_paused = true
                break
              
              case 'task_resumed':
                updates.is_paused = false
                break
              
              default:
                // Include all data from event
                Object.assign(updates, message.data)
            }

            // Notify parent component
            if (onTaskUpdate && Object.keys(updates).length > 0) {
              onTaskUpdate(message.data.task_id, updates)
            }
          }
        } catch (err) {
          console.error('[TaskWebSocket] Error parsing message:', err)
        }
      }

      ws.onerror = (event) => {
        console.error('[TaskWebSocket] WebSocket error:', event)
        setError('WebSocket connection error')
      }

      ws.onclose = (event) => {
        console.log('[TaskWebSocket] Disconnected:', event.code, event.reason)
        setIsConnected(false)
        wsRef.current = null

        // Attempt to reconnect with exponential backoff
        if (enabled && reconnectAttemptsRef.current < 10) {
          const delay = Math.min(1000 * Math.pow(2, reconnectAttemptsRef.current), 30000)
          console.log(`[TaskWebSocket] Reconnecting in ${delay}ms (attempt ${reconnectAttemptsRef.current + 1})`)
          
          reconnectTimeoutRef.current = setTimeout(() => {
            reconnectAttemptsRef.current++
            connect()
          }, delay)
        }
      }
    } catch (err: any) {
      console.error('[TaskWebSocket] Connection error:', err)
      setError(err.message || 'Failed to connect')
    }
  }, [enabled, ecosystemId, onTaskUpdate, session?.access_token])

  useEffect(() => {
    connect()

    // Cleanup on unmount
    return () => {
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current)
      }
      if (wsRef.current) {
        wsRef.current.close()
        wsRef.current = null
      }
    }
  }, [connect])

  // Send ping periodically to keep connection alive
  useEffect(() => {
    if (!isConnected || !wsRef.current) return

    const pingInterval = setInterval(() => {
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'ping' }))
      }
    }, 20000) // Ping every 20 seconds (keep under load balancer idle timeout)

    return () => clearInterval(pingInterval)
  }, [isConnected])

  const reconnect = useCallback(() => {
    reconnectAttemptsRef.current = 0
    connect()
  }, [connect])

  return {
    isConnected,
    error,
    reconnect
  }
}


