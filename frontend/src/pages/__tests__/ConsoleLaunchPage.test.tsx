import React from 'react'
import { render, waitFor } from '@testing-library/react'
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import ConsoleLaunchPage from '../ConsoleLaunchPage'

// Mutable per-test state for the mocked Console bridge.
let mockInConsole = false
const mockNavigate = vi.fn()
const mockRefresh = vi.fn()
const mockStart = vi.fn()

vi.mock('../../hooks/useConsoleBridge', () => ({
  useConsoleBridge: () => ({ inConsole: mockInConsole, returnToConsole: vi.fn() }),
}))
vi.mock('../../components/SessionManager', () => ({
  useSession: () => ({ refreshSession: mockRefresh }),
}))
vi.mock('../../utils/localAuth', () => ({
  startLocalSuperadminSession: () => mockStart(),
}))
vi.mock('react-router-dom', async (orig) => ({
  ...(await (orig as () => Promise<Record<string, unknown>>)()),
  useNavigate: () => mockNavigate,
}))
// LoadingIndicator pulls in a lot; stub it to a marker.
vi.mock('../../components/loading', () => ({
  LoadingIndicator: ({ message }: { message?: string }) => <div data-testid="loader">{message}</div>,
}))

describe('ConsoleLaunchPage', () => {
  beforeEach(() => {
    mockInConsole = false
    mockNavigate.mockReset()
    mockRefresh.mockReset().mockResolvedValue(undefined)
    mockStart.mockReset().mockResolvedValue(undefined)
    window.history.replaceState({}, '', '/console/launch?as=superadmin')
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('is inert in a plain browser (not in a Console): never logs in, forwards to /login', async () => {
    mockInConsole = false
    vi.useFakeTimers()
    render(<ConsoleLaunchPage />)

    expect(mockStart).not.toHaveBeenCalled()
    await act(async () => {
      vi.advanceTimersByTime(2500)
    })
    expect(mockStart).not.toHaveBeenCalled()
    expect(mockNavigate).toHaveBeenCalledWith('/login', { replace: true })
  })

  it('signs in as superadmin and forwards to /my/ecosystems inside a verified Console', async () => {
    mockInConsole = true
    render(<ConsoleLaunchPage />)

    await waitFor(() => expect(mockStart).toHaveBeenCalledTimes(1))
    await waitFor(() =>
      expect(mockNavigate).toHaveBeenCalledWith('/my/ecosystems', { replace: true }),
    )
  })

  it('falls back to /login when the backend dev-bypass gates reject', async () => {
    mockInConsole = true
    mockStart.mockRejectedValue(new Error('404'))
    render(<ConsoleLaunchPage />)

    await waitFor(() => expect(mockStart).toHaveBeenCalled())
    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith('/login', { replace: true }))
  })

  it('does not log in for an unrecognised action', async () => {
    mockInConsole = true
    window.history.replaceState({}, '', '/console/launch?as=bogus')
    vi.useFakeTimers()
    render(<ConsoleLaunchPage />)

    await act(async () => {
      vi.advanceTimersByTime(2500)
    })
    expect(mockStart).not.toHaveBeenCalled()
    expect(mockNavigate).toHaveBeenCalledWith('/login', { replace: true })
  })
})
