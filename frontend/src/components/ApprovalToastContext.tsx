import React, {
  ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState
} from 'react'
import { Box, Portal, styled } from '@mui/material'
import { AnimatePresence } from 'framer-motion'
import { api } from '../api'
import {
  getApprovalPreferences,
  shouldShowToast,
  getAutoDismissMs,
  shouldPlaySound,
  type ApprovalPreferences,
  DEFAULT_APPROVAL_PREFERENCES
} from '../api/approvalPreferences'
import { useNotifications, ApprovalRequestEvent } from '../contexts/NotificationsContext'
import { useEcosystem } from './EcosystemProvider'
import { useToast } from './ToastContext'
import { ApprovalToast, ApprovalToastData } from './ApprovalToast'
import { shouldForwardTransientProp } from '../utils/styled'

/**
 * ApprovalToastContext
 *
 * Global context for managing approval toast notifications.
 * Connects to WebSocket for real-time approval requests and
 * provides methods for programmatic toast display.
 *
 * Features:
 * - Configurable toast position (top-right, top-left, bottom-right, bottom-left)
 * - Configurable max visible toasts
 * - Auto-dismissal based on user preferences per urgency level
 * - Urgency threshold filtering (only show toasts for certain urgency levels)
 * - Optional sound alerts
 * - WebSocket integration for real-time notifications
 * - Action handling (approve/deny) with API calls
 */

// =============================================================================
// TYPES
// =============================================================================

interface ApprovalToastContextType {
  /** Show a new approval toast */
  showApprovalToast: (data: Omit<ApprovalToastData, 'id'>) => string
  /** Dismiss a specific toast */
  dismissToast: (id: string) => void
  /** Dismiss all toasts */
  dismissAll: () => void
  /** Number of active toasts */
  toastCount: number
}

interface ApprovalToastWithState extends ApprovalToastData {
  processing: boolean
  processingAction: 'approve' | 'deny' | null
}

// =============================================================================
// CONTEXT
// =============================================================================

const ApprovalToastContext = createContext<ApprovalToastContextType | undefined>(undefined)

export function useApprovalToast(): ApprovalToastContextType {
  const ctx = useContext(ApprovalToastContext)
  if (!ctx) {
    throw new Error('useApprovalToast must be used within an ApprovalToastProvider')
  }
  return ctx
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface ToastStackProps {
  $position: ApprovalPreferences['toast_position']
}

const ToastStack = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<ToastStackProps>(({ $position }) => {
  const positionStyles: Record<ApprovalPreferences['toast_position'], object> = {
    'top-right': { top: '16px', right: '16px' },
    'top-left': { top: '16px', left: '16px' },
    'bottom-right': { bottom: '16px', right: '16px' },
    'bottom-left': { bottom: '16px', left: '16px' },
  }

  return {
    position: 'fixed',
    ...positionStyles[$position],
    display: 'flex',
    flexDirection: 'column',
    gap: '12px',
    zIndex: 9999,
    pointerEvents: 'none',
    '& > *': {
      pointerEvents: 'auto',
    },
  }
})

// =============================================================================
// PROVIDER COMPONENT
// =============================================================================

interface ApprovalToastProviderProps {
  children: ReactNode
}

export const ApprovalToastProvider: React.FC<ApprovalToastProviderProps> = ({
  children,
}) => {
  const [toasts, setToasts] = useState<ApprovalToastWithState[]>([])
  const [preferences, setPreferences] = useState<ApprovalPreferences | null>(null)
  const preferencesRef = useRef<ApprovalPreferences | null>(null)
  const { id: ecosystemId } = useEcosystem()
  const { showToast } = useToast()
  const { setApprovalRequestHandler } = useNotifications()

  // Keep ref in sync for use in callbacks
  useEffect(() => {
    preferencesRef.current = preferences
  }, [preferences])

  // ==========================================================================
  // LOAD PREFERENCES
  // ==========================================================================

  useEffect(() => {
    if (!ecosystemId) return

    const loadPreferences = async () => {
      try {
        const prefs = await getApprovalPreferences(ecosystemId)
        setPreferences(prefs)
      } catch (error) {
        console.error('Failed to load approval preferences:', error)
        // Use defaults if fetch fails
        setPreferences({
          id: 0,
          user_id: 0,
          ecosystem_id: ecosystemId,
          ...DEFAULT_APPROVAL_PREFERENCES,
        } as ApprovalPreferences)
      }
    }

    loadPreferences()
  }, [ecosystemId])

  // ==========================================================================
  // TOAST MANAGEMENT
  // ==========================================================================

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id))
  }, [])

  const showApprovalToast = useCallback((
    data: Omit<ApprovalToastData, 'id'>,
    wsPreferences?: Partial<ApprovalPreferences>
  ): string => {
    // Use WebSocket-provided preferences if available, otherwise use cached preferences
    const prefs = wsPreferences
      ? { ...preferencesRef.current, ...wsPreferences } as ApprovalPreferences
      : preferencesRef.current

    // Check if toasts are enabled and if this urgency level should show
    if (prefs && !shouldShowToast(prefs, data.urgency)) {
      console.log(`Toast suppressed for urgency ${data.urgency} (threshold: ${prefs.toast_urgency_threshold})`)
      return ''
    }

    const id = `approval-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`

    const newToast: ApprovalToastWithState = {
      ...data,
      id,
      processing: false,
      processingAction: null,
    }

    setToasts((prev) => {
      // Prevent duplicates based on approval_id
      if (prev.some((t) => t.approval_id === data.approval_id)) {
        return prev
      }
      return [newToast, ...prev]
    })

    // Set auto-dismiss timer based on preferences
    if (prefs) {
      const dismissMs = getAutoDismissMs(prefs, data.urgency)
      if (dismissMs !== null) {
        setTimeout(() => {
          dismissToast(id)
        }, dismissMs)
      }

      // Play sound if enabled
      if (shouldPlaySound(prefs, data.urgency)) {
        playNotificationSound()
      }
    }

    return id
  }, [dismissToast])

  const dismissAll = useCallback(() => {
    setToasts([])
  }, [])

  // ==========================================================================
  // SOUND NOTIFICATION
  // ==========================================================================

  const playNotificationSound = useCallback(() => {
    try {
      // Use Web Audio API for a simple notification sound
      const audioContext = new (window.AudioContext || (window as any).webkitAudioContext)()
      const oscillator = audioContext.createOscillator()
      const gainNode = audioContext.createGain()

      oscillator.connect(gainNode)
      gainNode.connect(audioContext.destination)

      oscillator.frequency.value = 800
      oscillator.type = 'sine'
      gainNode.gain.setValueAtTime(0.3, audioContext.currentTime)
      gainNode.gain.exponentialRampToValueAtTime(0.01, audioContext.currentTime + 0.3)

      oscillator.start(audioContext.currentTime)
      oscillator.stop(audioContext.currentTime + 0.3)
    } catch (error) {
      console.warn('Failed to play notification sound:', error)
    }
  }, [])

  // ==========================================================================
  // WEBSOCKET INTEGRATION
  // ==========================================================================

  // Handler for WebSocket approval request events
  // The event may include approval_preferences from the WebSocket payload
  const handleWebSocketApproval = useCallback((event: ApprovalRequestEvent & { approval_preferences?: Partial<ApprovalPreferences> }) => {
    // If WebSocket payload includes preferences, update our cached preferences
    if (event.approval_preferences) {
      setPreferences((prev) => prev ? { ...prev, ...event.approval_preferences } : null)
    }

    showApprovalToast(
      {
        approval_id: event.approval_id,
        conversation_id: event.conversation_id,
        thread_id: event.thread_id,
        workflow_request_id: event.workflow_request_id,
        workflow_id: event.workflow_id,
        execution_id: event.execution_id,
        title: event.title,
        description: event.description,
        urgency: event.urgency,
        requesting_agent: event.requesting_agent,
        expires_at: event.expires_at,
      },
      event.approval_preferences
    )
  }, [showApprovalToast])

  // Register approval handler with notifications context
  useEffect(() => {
    setApprovalRequestHandler(handleWebSocketApproval)
  }, [setApprovalRequestHandler, handleWebSocketApproval])

  // ==========================================================================
  // ACTION HANDLERS
  // ==========================================================================

  const handleApprove = useCallback(
    async (toast: ApprovalToastData) => {
      // Mark as processing
      setToasts((prev) =>
        prev.map((t) =>
          t.id === toast.id
            ? { ...t, processing: true, processingAction: 'approve' as const }
            : t
        )
      )

      try {
        if (toast.conversation_id) {
          await api.post(`/api/conversations/${toast.conversation_id}/resume`, null, {
            params: {
              action: 'approve',
              thread_id: toast.thread_id,
              approval_id: toast.approval_id,
              ecosystem_id: ecosystemId,
            },
          })
        } else if (toast.workflow_request_id) {
          await api.post(`/api/workflows/approval-requests/${toast.workflow_request_id}/decision`, {
            action: 'approve',
          }, {
            params: { ecosystem_id: ecosystemId },
          })
        }

        showToast('Request approved', 'success')
        dismissToast(toast.id)
      } catch (error: any) {
        console.error('Failed to approve:', error)
        showToast(
          error.response?.data?.detail || 'Failed to approve request',
          'error'
        )
        // Reset processing state
        setToasts((prev) =>
          prev.map((t) =>
            t.id === toast.id
              ? { ...t, processing: false, processingAction: null }
              : t
          )
        )
      }
    },
    [ecosystemId, showToast, dismissToast]
  )

  const handleDeny = useCallback(
    async (toast: ApprovalToastData) => {
      // Mark as processing
      setToasts((prev) =>
        prev.map((t) =>
          t.id === toast.id
            ? { ...t, processing: true, processingAction: 'deny' as const }
            : t
        )
      )

      try {
        if (toast.conversation_id) {
          await api.post(`/api/conversations/${toast.conversation_id}/resume`, null, {
            params: {
              action: 'deny',
              thread_id: toast.thread_id,
              approval_id: toast.approval_id,
              ecosystem_id: ecosystemId,
            },
          })
        } else if (toast.workflow_request_id) {
          await api.post(`/api/workflows/approval-requests/${toast.workflow_request_id}/decision`, {
            action: 'deny',
          }, {
            params: { ecosystem_id: ecosystemId },
          })
        }

        showToast('Request denied', 'info')
        dismissToast(toast.id)
      } catch (error: any) {
        console.error('Failed to deny:', error)
        showToast(
          error.response?.data?.detail || 'Failed to deny request',
          'error'
        )
        // Reset processing state
        setToasts((prev) =>
          prev.map((t) =>
            t.id === toast.id
              ? { ...t, processing: false, processingAction: null }
              : t
          )
        )
      }
    },
    [ecosystemId, showToast, dismissToast]
  )

  // ==========================================================================
  // RENDER
  // ==========================================================================

  // Use preferences for max visible and position, with sensible defaults
  const maxVisible = preferences?.toast_max_visible ?? 4
  const position = preferences?.toast_position ?? 'top-right'
  const visibleToasts = toasts.slice(0, maxVisible)

  return (
    <ApprovalToastContext.Provider
      value={{
        showApprovalToast,
        dismissToast,
        dismissAll,
        toastCount: toasts.length,
      }}
    >
      {children}

      <Portal>
        <ToastStack $position={position}>
          <AnimatePresence mode="popLayout">
            {visibleToasts.map((toast) => (
              <ApprovalToast
                key={toast.id}
                toast={toast}
                onApprove={handleApprove}
                onDeny={handleDeny}
                onDismiss={dismissToast}
                processing={toast.processing}
                processingAction={toast.processingAction}
              />
            ))}
          </AnimatePresence>
        </ToastStack>
      </Portal>
    </ApprovalToastContext.Provider>
  )
}

export default ApprovalToastProvider
