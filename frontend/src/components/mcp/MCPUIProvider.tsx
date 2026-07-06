import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer
} from 'react'
import { isMCPTaskTerminal } from '../../types/mcp'
import type { ElicitationRequest, MCPCapabilities, MCPSession, MCPTask, MCPTaskState, MCPToolDefinition, ResourceSubscription } from '../../types/mcp'
import { CustomFieldFormModal } from './CustomFieldFormModal'
import { ElicitationDialog } from './ElicitationDialog'
/**
 * MCPUIProvider - Global MCP UI State Management
 *
 * Provides context for MCP 2025-11-25 features:
 * - Session management
 * - Active tasks tracking
 * - Pending elicitations
 * - Resource subscriptions
 * - Tool definitions cache
 */



// =============================================================================
// Types
// =============================================================================

interface MCPUIState {
  // Session
  session: MCPSession | null
  isInitializing: boolean
  initError: Error | null

  // Tasks
  activeTasks: Map<string, MCPTask>

  // Elicitations
  pendingElicitations: Map<string, ElicitationRequest>
  currentElicitation: ElicitationRequest | null

  // Subscriptions
  subscriptions: Map<string, ResourceSubscription>

  // Tools cache
  toolsCache: Map<string, MCPToolDefinition[]>
  toolsLoading: Set<string>
}

type MCPUIAction =
  | { type: 'SET_SESSION'; payload: MCPSession }
  | { type: 'CLEAR_SESSION' }
  | { type: 'SET_INITIALIZING'; payload: boolean }
  | { type: 'SET_INIT_ERROR'; payload: Error | null }
  | { type: 'ADD_TASK'; payload: MCPTask }
  | { type: 'UPDATE_TASK'; payload: MCPTask }
  | { type: 'REMOVE_TASK'; payload: string }
  | { type: 'CLEAR_COMPLETED_TASKS' }
  | { type: 'ADD_ELICITATION'; payload: ElicitationRequest }
  | { type: 'SET_CURRENT_ELICITATION'; payload: ElicitationRequest | null }
  | { type: 'COMPLETE_ELICITATION'; payload: string }
  | { type: 'CANCEL_ELICITATION'; payload: string }
  | { type: 'ADD_SUBSCRIPTION'; payload: ResourceSubscription }
  | { type: 'REMOVE_SUBSCRIPTION'; payload: string }
  | { type: 'SET_TOOLS'; payload: { serverName: string; tools: MCPToolDefinition[] } }
  | { type: 'SET_TOOLS_LOADING'; payload: { serverName: string; loading: boolean } }

interface MCPUIContextValue {
  state: MCPUIState
  dispatch: React.Dispatch<MCPUIAction>

  // Session methods
  initializeSession: (serverName: string) => Promise<MCPSession | null>
  terminateSession: () => Promise<void>

  // Task methods
  addTask: (task: MCPTask) => void
  updateTask: (task: MCPTask) => void
  dismissTask: (taskId: string) => void
  cancelTask: (taskId: string) => Promise<boolean>
  clearCompletedTasks: () => void

  // Elicitation methods
  handleElicitation: (elicitation: ElicitationRequest) => void
  completeElicitation: (elicitationId: string, data: Record<string, unknown>) => Promise<void>
  cancelElicitation: (elicitationId: string) => Promise<void>

  // Tool methods
  getTools: (serverName: string) => MCPToolDefinition[]
  loadTools: (serverName: string) => Promise<MCPToolDefinition[]>

  // Helpers
  getTasksByState: (state: MCPTaskState) => MCPTask[]
  hasActiveTasks: boolean
  hasPendingElicitations: boolean
}

// =============================================================================
// Initial State
// =============================================================================

const initialState: MCPUIState = {
  session: null,
  isInitializing: false,
  initError: null,
  activeTasks: new Map(),
  pendingElicitations: new Map(),
  currentElicitation: null,
  subscriptions: new Map(),
  toolsCache: new Map(),
  toolsLoading: new Set(),
}

// =============================================================================
// Reducer
// =============================================================================

function mcpUIReducer(state: MCPUIState, action: MCPUIAction): MCPUIState {
  switch (action.type) {
    case 'SET_SESSION':
      return { ...state, session: action.payload, initError: null }

    case 'CLEAR_SESSION':
      return { ...state, session: null }

    case 'SET_INITIALIZING':
      return { ...state, isInitializing: action.payload }

    case 'SET_INIT_ERROR':
      return { ...state, initError: action.payload, isInitializing: false }

    case 'ADD_TASK': {
      const newTasks = new Map(state.activeTasks)
      newTasks.set(action.payload.taskId, action.payload)
      return { ...state, activeTasks: newTasks }
    }

    case 'UPDATE_TASK': {
      const newTasks = new Map(state.activeTasks)
      newTasks.set(action.payload.taskId, action.payload)
      return { ...state, activeTasks: newTasks }
    }

    case 'REMOVE_TASK': {
      const newTasks = new Map(state.activeTasks)
      newTasks.delete(action.payload)
      return { ...state, activeTasks: newTasks }
    }

    case 'CLEAR_COMPLETED_TASKS': {
      const newTasks = new Map(state.activeTasks)
      for (const [taskId, task] of newTasks) {
        if (isMCPTaskTerminal(task.status)) {
          newTasks.delete(taskId)
        }
      }
      return { ...state, activeTasks: newTasks }
    }

    case 'ADD_ELICITATION': {
      const newElicitations = new Map(state.pendingElicitations)
      newElicitations.set(action.payload.elicitationId, action.payload)
      // Auto-set as current if none active
      const current =
        state.currentElicitation === null ? action.payload : state.currentElicitation
      return { ...state, pendingElicitations: newElicitations, currentElicitation: current }
    }

    case 'SET_CURRENT_ELICITATION':
      return { ...state, currentElicitation: action.payload }

    case 'COMPLETE_ELICITATION':
    case 'CANCEL_ELICITATION': {
      const newElicitations = new Map(state.pendingElicitations)
      newElicitations.delete(action.payload)
      // Move to next pending if current was dismissed
      let nextCurrent = state.currentElicitation
      if (state.currentElicitation?.elicitationId === action.payload) {
        const pending = Array.from(newElicitations.values())
        nextCurrent = pending.length > 0 ? pending[0] : null
      }
      return {
        ...state,
        pendingElicitations: newElicitations,
        currentElicitation: nextCurrent,
      }
    }

    case 'ADD_SUBSCRIPTION': {
      const newSubs = new Map(state.subscriptions)
      newSubs.set(action.payload.uri, action.payload)
      return { ...state, subscriptions: newSubs }
    }

    case 'REMOVE_SUBSCRIPTION': {
      const newSubs = new Map(state.subscriptions)
      newSubs.delete(action.payload)
      return { ...state, subscriptions: newSubs }
    }

    case 'SET_TOOLS': {
      const newCache = new Map(state.toolsCache)
      newCache.set(action.payload.serverName, action.payload.tools)
      return { ...state, toolsCache: newCache }
    }

    case 'SET_TOOLS_LOADING': {
      const newLoading = new Set(state.toolsLoading)
      if (action.payload.loading) {
        newLoading.add(action.payload.serverName)
      } else {
        newLoading.delete(action.payload.serverName)
      }
      return { ...state, toolsLoading: newLoading }
    }

    default:
      return state
  }
}

// =============================================================================
// Context
// =============================================================================

const MCPUIContext = createContext<MCPUIContextValue | null>(null)

// =============================================================================
// Provider Component
// =============================================================================

interface MCPUIProviderProps {
  children: React.ReactNode
  /** Base URL for MCP API */
  apiBase?: string
  /** Auto-initialize session on mount */
  autoInitialize?: boolean
  /** Default MCP server for initialization */
  defaultServer?: string
}

export const MCPUIProvider: React.FC<MCPUIProviderProps> = ({
  children,
  apiBase = '/api/mcp',
  autoInitialize = false,
  defaultServer,
}) => {
  const [state, dispatch] = useReducer(mcpUIReducer, initialState)

  const buildRequestHeaders = useCallback(
    (extra?: Record<string, string>): Record<string, string> => {
      // SEC-008: Auth is now via httpOnly cookies (sent via credentials: 'include')
      const headers: Record<string, string> = {
        'Content-Type': 'application/json',
        ...(extra || {}),
      }
      // Note: No Authorization header needed - cookies handle auth
      const ecosystemId = localStorage.getItem('ecosystemId')
      if (ecosystemId) {
        headers['X-Ecosystem-ID'] = ecosystemId
      }
      return headers
    },
    []
  )

  // ==========================================================================
  // Session Methods
  // ==========================================================================

  const initializeSession = useCallback(
    async (serverName: string): Promise<MCPSession | null> => {
      dispatch({ type: 'SET_INITIALIZING', payload: true })

      try {
        const response = await fetch(`${apiBase}/${serverName}/initialize`, {
          method: 'POST',
          headers: buildRequestHeaders(),
          credentials: 'include',
          body: JSON.stringify({
            protocolVersion: '2025-11-25',
            clientInfo: {
              name: 'LaborForge Frontend',
              version: '1.0.0',
            },
          }),
        })

        if (!response.ok) {
          throw new Error(`Initialize failed: ${response.statusText}`)
        }

        const data = await response.json()
        const session: MCPSession = {
          sessionId: data.sessionId || crypto.randomUUID(),
          protocolVersion: data.protocolVersion,
          serverInfo: data.serverInfo,
          capabilities: data.capabilities,
          createdAt: new Date().toISOString(),
        }

        dispatch({ type: 'SET_SESSION', payload: session })
        dispatch({ type: 'SET_INITIALIZING', payload: false })
        return session
      } catch (error) {
        dispatch({
          type: 'SET_INIT_ERROR',
          payload: error instanceof Error ? error : new Error(String(error)),
        })
        return null
      }
    },
    [apiBase, buildRequestHeaders]
  )

  const terminateSession = useCallback(async () => {
    if (!state.session) return

    try {
      await fetch(`${apiBase}/session`, {
        method: 'DELETE',
        headers: buildRequestHeaders({
          'MCP-Session-Id': state.session.sessionId,
        }),
        credentials: 'include',
      })
    } catch {
      // Ignore errors on termination
    }

    dispatch({ type: 'CLEAR_SESSION' })
  }, [apiBase, buildRequestHeaders, state.session])

  // ==========================================================================
  // Task Methods
  // ==========================================================================

  const addTask = useCallback((task: MCPTask) => {
    dispatch({ type: 'ADD_TASK', payload: task })
  }, [])

  const updateTask = useCallback((task: MCPTask) => {
    dispatch({ type: 'UPDATE_TASK', payload: task })
  }, [])

  const dismissTask = useCallback((taskId: string) => {
    dispatch({ type: 'REMOVE_TASK', payload: taskId })
  }, [])

  const cancelTask = useCallback(
    async (taskId: string): Promise<boolean> => {
      const task = state.activeTasks.get(taskId)
      if (!task || isMCPTaskTerminal(task.status)) {
        return false
      }

      try {
        // Would need server name to cancel - for now just update state
        dispatch({
          type: 'UPDATE_TASK',
          payload: { ...task, status: 'cancelled' as MCPTaskState },
        })
        return true
      } catch {
        return false
      }
    },
    [state.activeTasks]
  )

  const clearCompletedTasks = useCallback(() => {
    dispatch({ type: 'CLEAR_COMPLETED_TASKS' })
  }, [])

  // ==========================================================================
  // Elicitation Methods
  // ==========================================================================

  const handleElicitation = useCallback((elicitation: ElicitationRequest) => {
    dispatch({ type: 'ADD_ELICITATION', payload: elicitation })
  }, [])

  /**
   * Resolve the MCP server name to route an elicitation through. Prefer the
   * elicitation's own `serverName` (set by whoever called handleElicitation);
   * fall back to the currently active session's server.
   */
  const resolveElicitationServer = useCallback(
    (elicitation: ElicitationRequest | undefined): string | null => {
      if (elicitation?.serverName) return elicitation.serverName
      const sessionServer = state.session?.serverInfo?.name
      return sessionServer || null
    },
    [state.session],
  )

  const completeElicitation = useCallback(
    async (elicitationId: string, data: Record<string, unknown>) => {
      const elicitation = state.pendingElicitations.get(elicitationId)
      if (!elicitation) return

      const serverName = resolveElicitationServer(elicitation)
      if (!serverName) {
        console.error(
          'Cannot complete elicitation: no serverName and no active MCP session',
          { elicitationId },
        )
        return
      }

      try {
        const headers = buildRequestHeaders()
        if (state.session?.sessionId) {
          headers['MCP-Session-Id'] = state.session.sessionId
        }
        const response = await fetch(
          `${apiBase}/${serverName}/elicitation/complete/${encodeURIComponent(elicitationId)}`,
          {
            method: 'POST',
            headers,
            credentials: 'include',
            body: JSON.stringify({ data }),
          },
        )
        if (!response.ok) {
          throw new Error(
            `Elicitation complete failed: ${response.status} ${response.statusText}`,
          )
        }
        // Only update local state once the server has accepted the response,
        // so a network/server error leaves the dialog open for retry.
        dispatch({ type: 'COMPLETE_ELICITATION', payload: elicitationId })
      } catch (error) {
        console.error('Failed to complete elicitation:', error)
      }
    },
    [apiBase, buildRequestHeaders, resolveElicitationServer, state.pendingElicitations, state.session],
  )

  const cancelElicitation = useCallback(
    async (elicitationId: string) => {
      const elicitation = state.pendingElicitations.get(elicitationId)
      const serverName = resolveElicitationServer(elicitation)

      // Always clear local state — if the backend never acked the elicitation
      // (network drop, server gone) we still want the dialog to close.
      // But we still try to inform the server so its bookkeeping stays clean.
      try {
        if (serverName) {
          const headers = buildRequestHeaders()
          if (state.session?.sessionId) {
            headers['MCP-Session-Id'] = state.session.sessionId
          }
          const response = await fetch(
            `${apiBase}/${serverName}/elicitation/cancel/${encodeURIComponent(elicitationId)}`,
            {
              method: 'POST',
              headers,
              credentials: 'include',
            },
          )
          if (!response.ok && response.status !== 400) {
            // 400 means "cannot cancel" (already terminal) — that's fine.
            console.warn(
              `Elicitation cancel returned ${response.status} ${response.statusText}`,
            )
          }
        }
      } catch (error) {
        console.warn('Failed to inform server of elicitation cancel:', error)
      } finally {
        dispatch({ type: 'CANCEL_ELICITATION', payload: elicitationId })
      }
    },
    [apiBase, buildRequestHeaders, resolveElicitationServer, state.pendingElicitations, state.session],
  )

  // ==========================================================================
  // Tool Methods
  // ==========================================================================

  const getTools = useCallback(
    (serverName: string): MCPToolDefinition[] => {
      return state.toolsCache.get(serverName) || []
    },
    [state.toolsCache]
  )

  const loadTools = useCallback(
    async (serverName: string): Promise<MCPToolDefinition[]> => {
      // Return cached if available
      const cached = state.toolsCache.get(serverName)
      if (cached) return cached

      // Check if already loading
      if (state.toolsLoading.has(serverName)) {
        return []
      }

      dispatch({ type: 'SET_TOOLS_LOADING', payload: { serverName, loading: true } })

      try {
        const response = await fetch(`${apiBase}/${serverName}/tools/list`, {
          headers: buildRequestHeaders(),
          credentials: 'include',
        })
        if (!response.ok) {
          throw new Error(`Failed to load tools: ${response.statusText}`)
        }

        const data = await response.json()
        const tools: MCPToolDefinition[] = data.tools || []

        dispatch({ type: 'SET_TOOLS', payload: { serverName, tools } })
        return tools
      } catch (error) {
        console.error('Failed to load tools:', error)
        return []
      } finally {
        dispatch({ type: 'SET_TOOLS_LOADING', payload: { serverName, loading: false } })
      }
    },
    [apiBase, state.toolsCache, state.toolsLoading, buildRequestHeaders]
  )

  // ==========================================================================
  // Helpers
  // ==========================================================================

  const getTasksByState = useCallback(
    (taskState: MCPTaskState): MCPTask[] => {
      return Array.from(state.activeTasks.values()).filter(
        (task) => task.status === taskState
      )
    },
    [state.activeTasks]
  )

  const hasActiveTasks = useMemo(() => {
    return Array.from(state.activeTasks.values()).some(
      (task) => !isMCPTaskTerminal(task.status)
    )
  }, [state.activeTasks])

  const hasPendingElicitations = useMemo(() => {
    return state.pendingElicitations.size > 0
  }, [state.pendingElicitations])

  // ==========================================================================
  // Auto-initialize
  // ==========================================================================

  useEffect(() => {
    if (autoInitialize && defaultServer && !state.session) {
      initializeSession(defaultServer)
    }
  }, [autoInitialize, defaultServer, state.session, initializeSession])

  // ==========================================================================
  // Context Value
  // ==========================================================================

  const value: MCPUIContextValue = useMemo(
    () => ({
      state,
      dispatch,
      initializeSession,
      terminateSession,
      addTask,
      updateTask,
      dismissTask,
      cancelTask,
      clearCompletedTasks,
      handleElicitation,
      completeElicitation,
      cancelElicitation,
      getTools,
      loadTools,
      getTasksByState,
      hasActiveTasks,
      hasPendingElicitations,
    }),
    [
      state,
      initializeSession,
      terminateSession,
      addTask,
      updateTask,
      dismissTask,
      cancelTask,
      clearCompletedTasks,
      handleElicitation,
      completeElicitation,
      cancelElicitation,
      getTools,
      loadTools,
      getTasksByState,
      hasActiveTasks,
      hasPendingElicitations,
    ]
  )

  return (
    <MCPUIContext.Provider value={value}>
      {children}

      {/* Global Elicitation Dialog */}
      {state.currentElicitation && (
        <ElicitationDialog
          elicitation={state.currentElicitation}
          open={true}
          onSubmit={(data) =>
            completeElicitation(state.currentElicitation!.elicitationId, data)
          }
          onCancel={() =>
            cancelElicitation(state.currentElicitation!.elicitationId)
          }
        />
      )}

      {/* Global Custom Field Form Modal - listens for agent events */}
      <CustomFieldFormModal />
    </MCPUIContext.Provider>
  )
}

// =============================================================================
// Hook
// =============================================================================

export function useMCPUI(): MCPUIContextValue {
  const context = useContext(MCPUIContext)
  if (!context) {
    throw new Error('useMCPUI must be used within an MCPUIProvider')
  }
  return context
}

// =============================================================================
// Convenience Hooks
// =============================================================================

export function useMCPSession() {
  const { state, initializeSession, terminateSession } = useMCPUI()
  return {
    session: state.session,
    isInitializing: state.isInitializing,
    initError: state.initError,
    initialize: initializeSession,
    terminate: terminateSession,
  }
}

export function useMCPActiveTasks() {
  const { state, addTask, updateTask, dismissTask, cancelTask, clearCompletedTasks } =
    useMCPUI()
  return {
    tasks: Array.from(state.activeTasks.values()),
    addTask,
    updateTask,
    dismissTask,
    cancelTask,
    clearCompletedTasks,
    hasActive: state.activeTasks.size > 0,
  }
}

export function useMCPElicitations() {
  const { state, handleElicitation, completeElicitation, cancelElicitation } =
    useMCPUI()
  return {
    pending: Array.from(state.pendingElicitations.values()),
    current: state.currentElicitation,
    handle: handleElicitation,
    complete: completeElicitation,
    cancel: cancelElicitation,
  }
}

export function useMCPTools(serverName: string) {
  const { getTools, loadTools, state } = useMCPUI()

  useEffect(() => {
    if (!state.toolsCache.has(serverName)) {
      loadTools(serverName)
    }
  }, [serverName, state.toolsCache, loadTools])

  return {
    tools: getTools(serverName),
    isLoading: state.toolsLoading.has(serverName),
    reload: () => loadTools(serverName),
  }
}

export default MCPUIProvider
