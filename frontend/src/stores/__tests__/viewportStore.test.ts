import { describe, expect, it, beforeEach } from 'vitest'
import {
  applyViewportEvent,
  ingestLiveViewEvent,
  resetViewportStore,
  useViewportStore,
  type ViewportSessionState,
} from '../viewportStore'

describe('applyViewportEvent (pure reducer)', () => {
  it('ingests a viewport_frame as the latest frame and marks working', () => {
    const s = applyViewportEvent(undefined, {
      type: 'viewport_frame',
      session_id: 's1',
      frame_ref: 'f://1',
      width: 800,
      height: 600,
      seq: 0,
      ts: 10,
    })
    expect(s.latestFrame?.frameRef).toBe('f://1')
    expect(s.latestFrame?.width).toBe(800)
    expect(s.frameCount).toBe(1)
    expect(s.status).toBe('working')
  })

  it('increments frameCount and replaces latest on subsequent frames', () => {
    let s = applyViewportEvent(undefined, { type: 'viewport_frame', session_id: 's1', frame_ref: 'f0' })
    s = applyViewportEvent(s, { type: 'viewport_frame', session_id: 's1', frame_ref: 'f1' })
    expect(s.frameCount).toBe(2)
    expect(s.latestFrame?.frameRef).toBe('f1')
  })

  it('ignores a viewport_frame without a frame_ref', () => {
    const s = applyViewportEvent(undefined, { type: 'viewport_frame', session_id: 's1' })
    expect(s.latestFrame).toBeUndefined()
    expect(s.frameCount).toBe(0)
  })

  it('appends actions and caps the ring at 12 (newest kept)', () => {
    let s: ViewportSessionState | undefined
    for (let i = 0; i < 20; i++) {
      s = applyViewportEvent(s, { type: 'agent_action', session_id: 's1', action: 'click', target: `t${i}` })
    }
    expect(s?.recentActions).toHaveLength(12)
    expect(s?.recentActions[11].target).toBe('t19') // newest kept
    expect(s?.recentActions[0].target).toBe('t8') // oldest within window
  })

  it('listifies action coords into a tuple', () => {
    const s = applyViewportEvent(undefined, {
      type: 'agent_action',
      session_id: 's1',
      action: 'click',
      coords: [12, 34],
    })
    expect(s.recentActions[0].coords).toEqual([12, 34])
  })

  it('updates status + detail from agent_state, normalizing unknown to working', () => {
    const blocked = applyViewportEvent(undefined, {
      type: 'agent_state',
      session_id: 's1',
      status: 'blocked',
      detail: 'captcha',
    })
    expect(blocked.status).toBe('blocked')
    expect(blocked.statusDetail).toBe('captcha')

    const weird = applyViewportEvent(undefined, { type: 'agent_state', session_id: 's1', status: 'whatever' })
    expect(weird.status).toBe('working')
  })

  it('returns state unchanged for an unknown event type', () => {
    const before = applyViewportEvent(undefined, { type: 'viewport_frame', session_id: 's1', frame_ref: 'f' })
    const after = applyViewportEvent(before, { type: 'message', session_id: 's1' } as never)
    expect(after).toEqual(before)
  })
})

describe('viewportStore + ingestLiveViewEvent', () => {
  beforeEach(() => resetViewportStore())

  it('routes only live-view events with a session, reporting whether it handled them', () => {
    expect(ingestLiveViewEvent({ type: 'message', session_id: 's1' } as never)).toBe(false)
    expect(ingestLiveViewEvent({ type: 'viewport_frame', frame_ref: 'f' } as never)).toBe(false) // no session_id
    expect(ingestLiveViewEvent({ type: 'viewport_frame', session_id: 's1', frame_ref: 'f' })).toBe(true)
    expect(useViewportStore.getState().sessions['s1']?.latestFrame?.frameRef).toBe('f')
  })

  it('does not create a session for non-live-view or session-less events', () => {
    ingestLiveViewEvent({ type: 'message', session_id: 's1' } as never)
    ingestLiveViewEvent({ type: 'viewport_frame', frame_ref: 'f' } as never)
    expect(Object.keys(useViewportStore.getState().sessions)).toHaveLength(0)
  })

  it('resetSession clears a single session', () => {
    ingestLiveViewEvent({ type: 'viewport_frame', session_id: 's1', frame_ref: 'f' })
    expect(useViewportStore.getState().sessions['s1']).toBeDefined()
    useViewportStore.getState().resetSession('s1')
    expect(useViewportStore.getState().sessions['s1']).toBeUndefined()
  })
})
