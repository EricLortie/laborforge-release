/**
 * Unit tests for the SessionManager auth state machine (Phase 7.2).
 *
 * SessionManager is the source of truth for `isAuthenticated`, `user`,
 * and the login/MFA flow. Every protected route depends on it. There
 * were no unit tests before this commit.
 *
 * Scope:
 *   - useSession throws outside SessionProvider (contract guard).
 *   - Provider initializes by calling /api/auth/me; 200 → authenticated,
 *     401 → unauthenticated.
 *   - loginCookie happy path → user populated, isAuthenticated=true.
 *   - loginCookie MFA path → success=false, mfaRequired=true, sessionToken
 *     forwarded.
 *   - loginCookie failure → success=false, error surfaced.
 *
 * Out of scope (integration-flavored): the axios response interceptor's
 * 401-refresh loop and the updateAuthCache sync. Those exercise the
 * interceptor lifecycle and belong with end-to-end auth tests.
 */

import React from 'react'
import { describe, it, expect, beforeEach, vi } from 'vitest'
import { renderHook, waitFor, act } from '@testing-library/react'


// ---------------------------------------------------------------------------
// Mock api + axios + updateAuthCache before importing the module
// ---------------------------------------------------------------------------


const mockApi = {
  get: vi.fn(),
  post: vi.fn(),
  interceptors: {
    response: {
      use: vi.fn().mockReturnValue(0),  // returns an interceptor id
      eject: vi.fn(),
    },
  },
}

vi.mock('../../api', () => ({
  api: mockApi,
}))

vi.mock('axios', () => ({
  default: { defaults: { withCredentials: false } },
}))

vi.mock('../../webmcp/utils/auth', () => ({
  updateAuthCache: vi.fn(),
}))


// Import AFTER mocks so the module sees the mocked deps.
import { SessionProvider, useSession } from '../SessionManager'


// ---------------------------------------------------------------------------
// Hook contract
// ---------------------------------------------------------------------------


describe('useSession hook contract', () => {
  it('throws when called outside a SessionProvider', () => {
    const originalConsoleError = console.error
    console.error = vi.fn()
    try {
      expect(() => renderHook(() => useSession())).toThrow(
        /useSession must be used within a SessionProvider/i
      )
    } finally {
      console.error = originalConsoleError
    }
  })
})


// ---------------------------------------------------------------------------
// Provider initialization
// ---------------------------------------------------------------------------


describe('SessionProvider initialization', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
  })

  function wrapper({ children }: { children: React.ReactNode }) {
    return <SessionProvider>{children}</SessionProvider>
  }

  it('hydrates as authenticated when /api/auth/me returns 200', async () => {
    mockApi.get.mockResolvedValueOnce({
      data: {
        id: 1,
        email: 'tester@example.com',
        username: 'tester',
        is_superuser: false,
        is_active: true,
        login_count: 1,
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
    })

    const { result } = renderHook(() => useSession(), { wrapper })

    await waitFor(() => {
      expect(result.current.isLoading).toBe(false)
    })

    expect(result.current.isAuthenticated).toBe(true)
    expect(result.current.user).not.toBeNull()
    expect(result.current.user!.email).toBe('tester@example.com')
    expect(mockApi.get).toHaveBeenCalledWith('/api/auth/me')
  })

  it('hydrates as unauthenticated when /api/auth/me returns 401', async () => {
    mockApi.get.mockRejectedValueOnce({
      response: { status: 401 },
    })

    const { result } = renderHook(() => useSession(), { wrapper })

    await waitFor(() => {
      expect(result.current.isLoading).toBe(false)
    })

    expect(result.current.isAuthenticated).toBe(false)
    expect(result.current.user).toBeNull()
  })

  it('clears legacy localStorage tokens on a 401', async () => {
    localStorage.setItem('access_token', 'legacy-stale-token')
    localStorage.setItem('refresh_token', 'legacy-stale-refresh')
    mockApi.get.mockRejectedValueOnce({
      response: { status: 401 },
    })

    const { result } = renderHook(() => useSession(), { wrapper })

    await waitFor(() => {
      expect(result.current.isLoading).toBe(false)
    })

    expect(localStorage.getItem('access_token')).toBeNull()
    expect(localStorage.getItem('refresh_token')).toBeNull()
  })
})


// ---------------------------------------------------------------------------
// Login flows
// ---------------------------------------------------------------------------


describe('loginCookie flow', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    // Default: initial auth-status check resolves 401 so the provider lands
    // unauthenticated and we can exercise login from a clean state.
    mockApi.get.mockRejectedValueOnce({ response: { status: 401 } })
  })

  function wrapper({ children }: { children: React.ReactNode }) {
    return <SessionProvider>{children}</SessionProvider>
  }

  it('returns success=true and populates user on a clean login', async () => {
    const userData = {
      id: 42,
      email: 'user@example.com',
      username: 'user42',
      is_superuser: false,
      is_active: true,
      login_count: 5,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    }
    mockApi.post.mockResolvedValueOnce({
      data: { user: userData },
    })

    const { result } = renderHook(() => useSession(), { wrapper })
    await waitFor(() => {
      expect(result.current.isLoading).toBe(false)
    })

    let loginResult: any
    await act(async () => {
      loginResult = await result.current.loginCookie(
        'user@example.com',
        'password123',
      )
    })

    expect(loginResult).toEqual({ success: true })
    expect(result.current.isAuthenticated).toBe(true)
    expect(result.current.user!.email).toBe('user@example.com')
    expect(mockApi.post).toHaveBeenCalledWith(
      '/api/auth/login-cookie',
      { email: 'user@example.com', password: 'password123' },
    )
  })

  it('surfaces mfaRequired + mfaSessionToken when MFA is required', async () => {
    mockApi.post.mockResolvedValueOnce({
      data: {
        mfa_required: true,
        mfa_session_token: 'mfa-token-12345',
      },
    })

    const { result } = renderHook(() => useSession(), { wrapper })
    await waitFor(() => {
      expect(result.current.isLoading).toBe(false)
    })

    let loginResult: any
    await act(async () => {
      loginResult = await result.current.loginCookie(
        'user@example.com',
        'password123',
      )
    })

    expect(loginResult).toEqual({
      success: false,
      mfaRequired: true,
      mfaSessionToken: 'mfa-token-12345',
    })
    // User must NOT be considered authenticated until MFA completes.
    expect(result.current.isAuthenticated).toBe(false)
    expect(result.current.user).toBeNull()
  })

  it('returns success=false with error when the API returns 4xx', async () => {
    mockApi.post.mockRejectedValueOnce({
      response: { data: { detail: 'Invalid credentials' } },
    })

    const { result } = renderHook(() => useSession(), { wrapper })
    await waitFor(() => {
      expect(result.current.isLoading).toBe(false)
    })

    // Suppress the expected console.error from the login failure path.
    const originalConsoleError = console.error
    console.error = vi.fn()

    let loginResult: any
    try {
      await act(async () => {
        loginResult = await result.current.loginCookie(
          'user@example.com',
          'wrong',
        )
      })
    } finally {
      console.error = originalConsoleError
    }

    expect(loginResult.success).toBe(false)
    expect(loginResult.error).toBe('Invalid credentials')
    expect(result.current.isAuthenticated).toBe(false)
  })

  it('clears legacy access/refresh tokens before logging in', async () => {
    localStorage.setItem('access_token', 'legacy-stale-token')
    localStorage.setItem('refresh_token', 'legacy-stale-refresh')
    mockApi.post.mockResolvedValueOnce({
      data: {
        user: {
          id: 1,
          email: 'x@x.com',
          username: 'x',
          is_superuser: false,
          is_active: true,
          login_count: 1,
          created_at: '2026-01-01T00:00:00Z',
          updated_at: '2026-01-01T00:00:00Z',
        },
      },
    })

    const { result } = renderHook(() => useSession(), { wrapper })
    await waitFor(() => {
      expect(result.current.isLoading).toBe(false)
    })

    await act(async () => {
      await result.current.loginCookie('x@x.com', 'pw')
    })

    expect(localStorage.getItem('access_token')).toBeNull()
    expect(localStorage.getItem('refresh_token')).toBeNull()
  })
})
