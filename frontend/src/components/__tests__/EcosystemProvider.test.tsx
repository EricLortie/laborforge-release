/**
 * Unit tests for the EcosystemProvider auth/tenant kernel (Phase 7.1).
 *
 * The full EcosystemProvider has heavy dependencies (react-router,
 * SessionManager, axios, react-query, getEcosystemFromHost, brand
 * theme generator). Mocking that full tree for every test produces
 * brittle, low-signal coverage.
 *
 * This file focuses on the load-bearing utility surface that the
 * `X-Ecosystem-ID` header-injection path actually uses:
 *
 *   - setCurrentEcosystemId / getCurrentEcosystemId — global state +
 *     localStorage. Used by the API axios interceptor to inject the
 *     header on every request.
 *   - useEcosystem — throws outside provider (contract guard).
 *   - useOptionalEcosystem — returns undefined outside provider (the
 *     graceful-degrade path for public /discover routes).
 *
 * Full provider-tree behaviour (slug resolution, subdomain detection,
 * error states, query invalidation) belongs in higher-level integration
 * tests where mocking the dependency tree once is worth the setup cost.
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, renderHook } from '@testing-library/react'
import React from 'react'


// ---------------------------------------------------------------------------
// Mock external deps before importing the module under test.
// EcosystemProvider imports SessionManager (which would require its own
// provider) and react-router (useNavigate/useParams). We don't need them
// for the utility / hook contract tests, but we do need them to be
// importable without crashing.
// ---------------------------------------------------------------------------

vi.mock('react-router-dom', () => ({
  useNavigate: () => vi.fn(),
  useParams: () => ({}),
}))

vi.mock('@tanstack/react-query', () => ({
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}))

vi.mock('../SessionManager', () => ({
  useSession: () => ({ user: null, isAuthenticated: false }),
}))

vi.mock('../../utils/ecosystemFromHost', () => ({
  getEcosystemFromHost: () => ({
    slug: null,
    usePathRouting: true,
    isApex: false,
    customDomain: null,
  }),
}))

vi.mock('axios', () => ({
  default: { defaults: { withCredentials: false }, get: vi.fn() },
}))

// EcosystemAccessError + LoadingIndicator render some UI. Stub them so
// we don't pull MUI / GameTheme into the test bundle.
vi.mock('../common/EcosystemAccessError', () => ({
  EcosystemAccessError: () => <div data-testid="eco-access-error" />,
}))

vi.mock('../loading', () => ({
  LoadingIndicator: () => <div data-testid="loading-indicator" />,
}))

// Now import the module under test.
import {
  getCurrentEcosystemId,
  setCurrentEcosystemId,
  useEcosystem,
  useOptionalEcosystem,
} from '../EcosystemProvider'


// ---------------------------------------------------------------------------
// setCurrentEcosystemId + getCurrentEcosystemId — the X-Ecosystem-ID
// injection surface
// ---------------------------------------------------------------------------


describe('setCurrentEcosystemId / getCurrentEcosystemId', () => {
  beforeEach(() => {
    // Clear localStorage and reset module state between tests so they
    // don't leak through the shared module-level `currentEcosystemId`.
    localStorage.clear()
    setCurrentEcosystemId(undefined)
  })

  it('round-trips an id through getter + setter', () => {
    setCurrentEcosystemId(42)
    expect(getCurrentEcosystemId()).toBe(42)
  })

  it('persists the id to localStorage', () => {
    setCurrentEcosystemId(7)
    expect(localStorage.getItem('ecosystemId')).toBe('7')
  })

  it('removes the id from localStorage when set to undefined', () => {
    setCurrentEcosystemId(11)
    expect(localStorage.getItem('ecosystemId')).toBe('11')

    setCurrentEcosystemId(undefined)
    expect(localStorage.getItem('ecosystemId')).toBeNull()
  })

  it('falls back to localStorage when the in-memory value is unset', () => {
    // Simulate a page reload: localStorage has the id but the module-level
    // currentEcosystemId is undefined (cleared in beforeEach).
    localStorage.setItem('ecosystemId', '99')
    expect(getCurrentEcosystemId()).toBe(99)
  })

  it('returns undefined when nothing is set', () => {
    expect(getCurrentEcosystemId()).toBeUndefined()
  })

  it('exposes getCurrentEcosystemId on window for non-React callers', () => {
    setCurrentEcosystemId(123)
    // The module attaches getCurrentEcosystemId to window so the API
    // axios interceptor (which runs outside React) can resolve the id.
    expect((window as any).getCurrentEcosystemId).toBe(getCurrentEcosystemId)
    expect((window as any).getCurrentEcosystemId()).toBe(123)
  })
})


// ---------------------------------------------------------------------------
// useEcosystem + useOptionalEcosystem — context-hook contracts
// ---------------------------------------------------------------------------


describe('useEcosystem hook', () => {
  it('throws when called outside an EcosystemProvider', () => {
    // Suppress the expected React error boundary console.error so the
    // test output stays readable.
    const originalConsoleError = console.error
    console.error = vi.fn()
    try {
      expect(() => renderHook(() => useEcosystem())).toThrow(
        /useEcosystem must be used within an EcosystemProvider/i
      )
    } finally {
      console.error = originalConsoleError
    }
  })
})


describe('useOptionalEcosystem hook', () => {
  it('returns undefined when called outside an EcosystemProvider', () => {
    // The optional form is what /discover and other public routes use to
    // degrade gracefully. It MUST NOT throw.
    const { result } = renderHook(() => useOptionalEcosystem())
    expect(result.current).toBeUndefined()
  })
})
