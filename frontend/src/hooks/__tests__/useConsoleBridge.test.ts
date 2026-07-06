import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useConsoleBridge } from '../useConsoleBridge'

const fetchMock = vi.fn()

const infoOk = {
  ok: true,
  json: async () => ({ console: true, version: '0.1.0', capabilities: ['return'] }),
}

describe('useConsoleBridge', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
    fetchMock.mockReset()
    sessionStorage.clear()
    window.history.replaceState({}, '', '/')
  })
  afterEach(() => vi.unstubAllGlobals())

  it('stays inactive with no marker — no probe, no button', () => {
    const { result } = renderHook(() => useConsoleBridge())
    expect(result.current.inConsole).toBe(false)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('detects the Console: persists token, strips the marker, verifies, activates', async () => {
    window.history.replaceState({}, '', '/ecosystem/acme/dashboard?lfconsole=tok123&foo=bar')
    fetchMock.mockResolvedValue(infoOk)

    const { result } = renderHook(() => useConsoleBridge())
    await waitFor(() => expect(result.current.inConsole).toBe(true))

    // token persisted for the tab; marker stripped but other params kept
    expect(sessionStorage.getItem('lf.console.token')).toBe('tok123')
    expect(window.location.search).toBe('?foo=bar')
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('/console/info'),
      expect.anything(),
    )
  })

  it('stays inactive when the control server is unreachable (stale/forged marker)', async () => {
    window.history.replaceState({}, '', '/?lfconsole=tok123')
    fetchMock.mockRejectedValue(new Error('connection refused'))

    const { result } = renderHook(() => useConsoleBridge())
    await new Promise((r) => setTimeout(r, 0)) // let the rejected probe settle
    expect(result.current.inConsole).toBe(false)
  })

  it('returnToConsole POSTs to /console/return with the token header', async () => {
    window.history.replaceState({}, '', '/?lfconsole=tok123')
    fetchMock.mockResolvedValue(infoOk)

    const { result } = renderHook(() => useConsoleBridge())
    await waitFor(() => expect(result.current.inConsole).toBe(true))

    act(() => result.current.returnToConsole())
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('/console/return'),
      expect.objectContaining({
        method: 'POST',
        headers: { 'X-Console-Token': 'tok123' },
      }),
    )
  })
})
