import { create } from 'zustand'

/**
 * Live agent view — per-session viewport state.
 *
 * Frames (`viewport_frame`), actions (`agent_action`) and coarse state
 * (`agent_state`) arrive over the existing chat SSE/metadata channel and are
 * routed here by the SSE parser via `ingestLiveViewEvent`. The
 * `LiveViewportArtifact` component reads a session by id.
 *
 * The reducer (`applyViewportEvent`) is pure so it can be unit-tested without
 * React. See docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md.
 */

export type ViewportStatus = 'idle' | 'working' | 'blocked' | 'waiting' | 'done'

export interface ViewportFrame {
  frameRef: string
  width?: number
  height?: number
  source?: string
  seq?: number
  ts?: number
}

export interface ViewportAction {
  action: string
  target?: string
  coords?: [number, number] | null
  element?: string
  ts?: number
}

export interface ViewportSessionState {
  sessionId: string
  latestFrame?: ViewportFrame
  frameCount: number
  recentActions: ViewportAction[]
  status: ViewportStatus
  statusDetail?: string
  lastUpdated?: number
}

/** A live-view stream event (loose shape as it arrives from SSE/the bus). */
export interface LiveViewEvent {
  type: string
  session_id?: string
  // viewport_frame
  frame_ref?: string
  width?: number
  height?: number
  source?: string
  seq?: number
  ts?: number
  // agent_action
  action?: string
  target?: string
  coords?: number[] | null
  element?: string
  // agent_state
  status?: string
  detail?: string
}

export const LIVE_VIEW_EVENT_TYPES = ['viewport_frame', 'agent_action', 'agent_state'] as const

const MAX_ACTIONS = 12

function emptySession(sessionId: string): ViewportSessionState {
  return { sessionId, frameCount: 0, recentActions: [], status: 'idle' }
}

function normalizeStatus(raw?: string): ViewportStatus {
  switch (raw) {
    case 'working':
    case 'blocked':
    case 'waiting':
    case 'done':
      return raw
    default:
      return 'working'
  }
}

/** Pure reducer: apply one live-view event to a session's state. */
export function applyViewportEvent(
  prev: ViewportSessionState | undefined,
  event: LiveViewEvent,
): ViewportSessionState {
  const sessionId = String(event.session_id ?? prev?.sessionId ?? '')
  const state = prev ?? emptySession(sessionId)

  switch (event.type) {
    case 'viewport_frame': {
      if (!event.frame_ref) return state
      const frame: ViewportFrame = {
        frameRef: event.frame_ref,
        width: event.width,
        height: event.height,
        source: event.source,
        seq: event.seq,
        ts: event.ts,
      }
      return {
        ...state,
        sessionId,
        latestFrame: frame,
        frameCount: state.frameCount + 1,
        status: state.status === 'idle' ? 'working' : state.status,
        lastUpdated: event.ts,
      }
    }
    case 'agent_action': {
      if (!event.action) return state
      const action: ViewportAction = {
        action: event.action,
        target: event.target,
        coords: (event.coords as [number, number] | null) ?? null,
        element: event.element,
        ts: event.ts,
      }
      const recentActions = [...state.recentActions, action].slice(-MAX_ACTIONS)
      return { ...state, sessionId, recentActions, lastUpdated: event.ts }
    }
    case 'agent_state': {
      return {
        ...state,
        sessionId,
        status: normalizeStatus(event.status),
        statusDetail: event.detail,
        lastUpdated: event.ts,
      }
    }
    default:
      return state
  }
}

interface ViewportStoreState {
  sessions: Record<string, ViewportSessionState>
  ingestEvent: (event: LiveViewEvent) => void
  resetSession: (sessionId: string) => void
}

export const useViewportStore = create<ViewportStoreState>((set) => ({
  sessions: {},
  ingestEvent: (event) => {
    const sessionId = String(event.session_id ?? '')
    if (!sessionId) return
    if (!event.type || !(LIVE_VIEW_EVENT_TYPES as readonly string[]).includes(event.type)) return
    set((s) => ({
      sessions: {
        ...s.sessions,
        [sessionId]: applyViewportEvent(s.sessions[sessionId], event),
      },
    }))
  },
  resetSession: (sessionId) => {
    set((s) => {
      const next = { ...s.sessions }
      delete next[sessionId]
      return { sessions: next }
    })
  },
}))

/** Selector hook for a single session (undefined until the first event). */
export function useViewportSession(sessionId: string): ViewportSessionState | undefined {
  return useViewportStore((s) => s.sessions[sessionId])
}

/**
 * Module-level ingest entrypoint for the SSE parser (no React required).
 * Returns true iff the event was a recognized live-view event with a session.
 */
export function ingestLiveViewEvent(event: LiveViewEvent): boolean {
  if (!event || !event.type) return false
  if (!(LIVE_VIEW_EVENT_TYPES as readonly string[]).includes(event.type)) return false
  if (!event.session_id) return false
  useViewportStore.getState().ingestEvent(event)
  return true
}

/** Test helper — clear all sessions. */
export function resetViewportStore() {
  useViewportStore.setState({ sessions: {} })
}
