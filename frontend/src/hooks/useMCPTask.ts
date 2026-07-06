import { useCallback, useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getConversationMCPTasks, type ConversationMCPTask } from '../api'
import { isMCPTaskTerminal } from '../types/mcp'
import type { MCPTask, MCPTaskProgress, MCPTaskResult, MCPTaskState } from '../types/mcp'
/**
 * useMCPTask - Hook for MCP 2025-11-25 async task polling
 *
 * Provides real-time progress tracking for long-running MCP tool calls.
 * Integrates with the Tasks primitive for async tool execution.
 */


// =============================================================================
// API Functions (to be integrated with main API client)
// =============================================================================

const API_BASE = '/api/mcp'

function buildMCPHeaders(sessionId?: string): Record<string, string> {
  // SEC-008: Auth is now via httpOnly cookies (sent via credentials: 'include')
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  }
  if (sessionId) {
    headers['MCP-Session-Id'] = sessionId
  }
  // Note: No Authorization header needed - cookies handle auth
  const ecosystemId = localStorage.getItem('ecosystemId')
  if (ecosystemId) {
    headers['X-Ecosystem-ID'] = ecosystemId
  }
  return headers
}

async function fetchMCPTask(
  serverName: string,
  taskId: string,
  sessionId?: string
): Promise<MCPTask> {
  const headers = buildMCPHeaders(sessionId)

  const response = await fetch(
    `${API_BASE}/${serverName}/tasks/get/${taskId}`,
    { headers, credentials: 'include' }
  )

  if (!response.ok) {
    if (response.status === 404) {
      throw new Error(`Task not found: ${taskId}`)
    }
    throw new Error(`Failed to fetch task: ${response.statusText}`)
  }

  return response.json()
}

async function fetchMCPTaskResult(
  serverName: string,
  taskId: string,
  block: boolean = false,
  timeout: number = 30,
  sessionId?: string
): Promise<MCPTaskResult> {
  const headers = buildMCPHeaders(sessionId)

  const response = await fetch(
    `${API_BASE}/${serverName}/tasks/result/${taskId}?block=${block}&timeout=${timeout}`,
    { headers, credentials: 'include' }
  )

  if (!response.ok) {
    if (response.status === 408) {
      throw new Error(`Task result timeout: ${taskId}`)
    }
    throw new Error(`Failed to fetch task result: ${response.statusText}`)
  }

  return response.json()
}

async function cancelMCPTask(
  serverName: string,
  taskId: string,
  sessionId?: string
): Promise<boolean> {
  const headers = buildMCPHeaders(sessionId)

  const response = await fetch(
    `${API_BASE}/${serverName}/tasks/cancel/${taskId}`,
    { method: 'POST', headers, credentials: 'include' }
  )

  return response.ok
}

// =============================================================================
// Hook Options
// =============================================================================

export interface UseMCPTaskOptions {
  /** MCP server name (e.g., 'analytics', 'memory') */
  serverName: string
  /** Task ID from initial tool call response */
  taskId?: string
  /** MCP session ID for session-scoped tasks */
  sessionId?: string
  /** Whether polling is enabled */
  enabled?: boolean
  /** Default poll interval in ms (overridden by server's pollInterval) */
  defaultPollInterval?: number
  /** Callback when task completes successfully */
  onComplete?: (result: MCPTaskResult) => void
  /** Callback when task fails */
  onError?: (error: Error) => void
  /** Callback on progress updates */
  onProgress?: (progress: MCPTaskProgress) => void
}

export interface UseMCPTaskResult {
  /** Current task state */
  task: MCPTask | null
  /** Whether task is loading (initial fetch) */
  isLoading: boolean
  /** Whether task is currently polling */
  isPolling: boolean
  /** Whether task is in a terminal state */
  isTerminal: boolean
  /** Error if task fetch failed */
  error: Error | null
  /** Progress percentage (0-100) */
  progressPercent: number
  /** Progress message from server */
  progressMessage: string
  /** Cancel the running task */
  cancel: () => Promise<boolean>
  /** Manually refetch task status */
  refetch: () => void
  /** Get the final result (blocking) */
  getResult: (timeout?: number) => Promise<MCPTaskResult | null>
}

// =============================================================================
// Main Hook
// =============================================================================

export function useMCPTask({
  serverName,
  taskId,
  sessionId,
  enabled = true,
  defaultPollInterval = 5000,
  onComplete,
  onError,
  onProgress,
}: UseMCPTaskOptions): UseMCPTaskResult {
  const queryClient = useQueryClient()
  const [isPolling, setIsPolling] = useState(false)
  const previousProgressRef = useRef<number | undefined>(undefined)
  const completedRef = useRef(false)

  // Query for task status
  const {
    data: task,
    isLoading,
    error,
    refetch,
  } = useQuery<MCPTask, Error>({
    queryKey: ['mcp-task', serverName, taskId],
    queryFn: () => fetchMCPTask(serverName, taskId!, sessionId),
    enabled: enabled && !!taskId && !completedRef.current,
    refetchInterval: (query) => {
      const data = query.state.data
      if (!data) return defaultPollInterval
      if (isMCPTaskTerminal(data.status)) {
        setIsPolling(false)
        return false
      }
      setIsPolling(true)
      return data.pollInterval || defaultPollInterval
    },
    refetchIntervalInBackground: false,
    staleTime: 1000,
    gcTime: 5 * 60 * 1000,
    retry: 2,
    retryDelay: 1000,
  })

  // Handle query errors (replaced onError callback removed in v5)
  useEffect(() => {
    if (error) {
      setIsPolling(false)
      onError?.(error)
    }
  }, [error, onError])

  // Handle completion
  useEffect(() => {
    if (!task) return

    // Emit progress updates
    if (
      task.progress !== undefined &&
      task.progress !== previousProgressRef.current
    ) {
      previousProgressRef.current = task.progress
      onProgress?.({
        taskId: task.taskId,
        progress: task.progress,
        message: task.message,
        timestamp: task.updatedAt,
      })
    }

    // Handle terminal states
    if (isMCPTaskTerminal(task.status) && !completedRef.current) {
      completedRef.current = true
      setIsPolling(false)

      if (task.status === 'completed' && task.result) {
        onComplete?.(task.result)
      } else if (task.status === 'failed' && task.error) {
        onError?.(new Error(task.error.message))
      }
    }
  }, [task, onComplete, onError, onProgress])

  // Cancel task
  const cancel = useCallback(async (): Promise<boolean> => {
    if (!taskId) return false
    const cancelled = await cancelMCPTask(serverName, taskId, sessionId)
    if (cancelled) {
      // Invalidate cache to trigger refetch
      queryClient.invalidateQueries({ queryKey: ['mcp-task', serverName, taskId] })
    }
    return cancelled
  }, [serverName, taskId, sessionId, queryClient])

  // Get result (blocking)
  const getResult = useCallback(
    async (timeout: number = 30): Promise<MCPTaskResult | null> => {
      if (!taskId) return null
      try {
        return await fetchMCPTaskResult(
          serverName,
          taskId,
          true,
          timeout,
          sessionId
        )
      } catch {
        return null
      }
    },
    [serverName, taskId, sessionId]
  )

  // Calculate progress percentage
  const progressPercent = task?.progress
    ? Math.round(task.progress * 100)
    : 0

  const progressMessage = task?.message || ''

  const isTerminal = task ? isMCPTaskTerminal(task.status) : false

  return {
    task: task || null,
    isLoading,
    isPolling,
    isTerminal,
    error: error || null,
    progressPercent,
    progressMessage,
    cancel,
    refetch,
    getResult,
  }
}

// =============================================================================
// Convenience Hook for Multiple Tasks
// =============================================================================

export interface UseMCPTasksOptions {
  serverName: string
  sessionId?: string
  enabled?: boolean
}

export function useMCPTasks({
  serverName,
  sessionId,
  enabled = true,
}: UseMCPTasksOptions) {
  const [taskIds, setTaskIds] = useState<string[]>([])

  const addTask = useCallback((taskId: string) => {
    setTaskIds((prev) => [...prev, taskId])
  }, [])

  const removeTask = useCallback((taskId: string) => {
    setTaskIds((prev) => prev.filter((id) => id !== taskId))
  }, [])

  const clearTasks = useCallback(() => {
    setTaskIds([])
  }, [])

  return {
    taskIds,
    addTask,
    removeTask,
    clearTasks,
    serverName,
    sessionId,
    enabled,
  }
}

// =============================================================================
// Hook for Task-Augmented Tool Calls
// =============================================================================

export interface UseAsyncToolCallOptions {
  serverName: string
  sessionId?: string
  ttl?: number
  onComplete?: (result: MCPTaskResult) => void
  onError?: (error: Error) => void
}

export function useAsyncToolCall({
  serverName,
  sessionId,
  ttl = 600,
  onComplete,
  onError,
}: UseAsyncToolCallOptions) {
  const [taskId, setTaskId] = useState<string | undefined>()
  const [isSubmitting, setIsSubmitting] = useState(false)

  const taskHook = useMCPTask({
    serverName,
    taskId,
    sessionId,
    enabled: !!taskId,
    onComplete: (result) => {
      setTaskId(undefined)
      onComplete?.(result)
    },
    onError: (error) => {
      setTaskId(undefined)
      onError?.(error)
    },
  })

  const callTool = useCallback(
    async (
      toolName: string,
      args: Record<string, unknown>
    ): Promise<string | null> => {
      setIsSubmitting(true)
      try {
        const headers: Record<string, string> = {
          'Content-Type': 'application/json',
        }
        if (sessionId) {
          headers['MCP-Session-Id'] = sessionId
        }

        const response = await fetch(`${API_BASE}/${serverName}/tools/call`, {
          method: 'POST',
          headers,
          body: JSON.stringify({
            name: toolName,
            arguments: args,
            task: { ttl },
          }),
        })

        if (!response.ok) {
          throw new Error(`Tool call failed: ${response.statusText}`)
        }

        const result = await response.json()

        if (result.task?.taskId) {
          setTaskId(result.task.taskId)
          return result.task.taskId
        }

        // Sync response (no task created)
        if (result.content) {
          onComplete?.(result)
        }
        return null
      } catch (err) {
        onError?.(err instanceof Error ? err : new Error(String(err)))
        return null
      } finally {
        setIsSubmitting(false)
      }
    },
    [serverName, sessionId, ttl, onComplete, onError]
  )

  return {
    callTool,
    taskId,
    isSubmitting,
    ...taskHook,
  }
}

// =============================================================================
// Conversation-Scoped MCP Task Polling
// =============================================================================



export interface UseConversationMCPTasksOptions {
  /** Conversation ID to poll tasks for */
  conversationId: number | null
  /** Whether polling is enabled */
  enabled?: boolean
  /** Poll interval in ms (default 3000) */
  pollInterval?: number
  /** Only fetch active (non-terminal) tasks */
  activeOnly?: boolean
  /** Callback when tasks are updated */
  onTasksUpdate?: (tasks: ConversationMCPTask[]) => void
}

export interface UseConversationMCPTasksResult {
  /** Current tasks for this conversation */
  tasks: ConversationMCPTask[]
  /** Whether initial load is in progress */
  isLoading: boolean
  /** Error if fetch failed */
  error: Error | null
  /** Force refetch */
  refetch: () => void
  /** Whether any active tasks exist */
  hasActiveTasks: boolean
}

/**
 * Hook for polling conversation-scoped MCP tasks.
 *
 * This hook polls the `/conversations/{id}/mcp-tasks` endpoint to fetch
 * task progress for Curator and other async operations tied to a conversation.
 *
 * @example
 * const { tasks, hasActiveTasks } = useConversationMCPTasks({
 *   conversationId: conversation.id,
 *   enabled: true,
 *   onTasksUpdate: (tasks) => {
 *     // Update MCPUIProvider state
 *     tasks.forEach(t => mcpUI.updateTask(convertToMCPTask(t)))
 *   }
 * })
 */
export function useConversationMCPTasks({
  conversationId,
  enabled = true,
  pollInterval = 3000,
  activeOnly = true,
  onTasksUpdate,
}: UseConversationMCPTasksOptions): UseConversationMCPTasksResult {
  const {
    data: tasks = [],
    isLoading,
    error,
    refetch,
  } = useQuery<ConversationMCPTask[], Error>({
    queryKey: ['conversation-mcp-tasks', conversationId, activeOnly],
    queryFn: async () => {
      if (!conversationId) return []
      return getConversationMCPTasks(conversationId, activeOnly)
    },
    enabled: enabled && conversationId !== null,
    refetchInterval: (query) => {
      const data = query.state.data
      // Stop polling if no active tasks
      if (!data || data.length === 0) return false
      // Check if any tasks are still active
      const hasActive = data.some(
        t => !['completed', 'failed', 'cancelled'].includes(t.state)
      )
      return hasActive ? pollInterval : false
    },
    refetchIntervalInBackground: false,
    staleTime: 1000,
    gcTime: 30000,
    retry: 1,
  })

  // Handle tasks update callback (replaced onSuccess callback removed in v5)
  useEffect(() => {
    if (tasks && tasks.length > 0) {
      onTasksUpdate?.(tasks)
    }
  }, [tasks, onTasksUpdate])

  const hasActiveTasks = tasks.some(
    t => !['completed', 'failed', 'cancelled'].includes(t.state)
  )

  return {
    tasks,
    isLoading,
    error: error || null,
    refetch,
    hasActiveTasks,
  }
}

/**
 * Convert ConversationMCPTask to MCPTask format for MCPUIProvider integration.
 */
export function convertToMCPTask(task: ConversationMCPTask): MCPTask {
  return {
    taskId: task.task_id,
    status: task.state as MCPTaskState,
    progress: task.progress,
    message: task.message,
    createdAt: task.created_at,
    updatedAt: task.updated_at,
    expiresAt: '', // Not provided by conversation endpoint
  }
}
