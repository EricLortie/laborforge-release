import React, { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { useLocation } from 'react-router-dom'
import PasswordGatePage from '../pages/PasswordGatePage'
import LoadingShell from './loading/LoadingShell'
import { recordStartupTelemetry, startStartupSpan } from '../utils/startupTelemetry'
import { useLoadingLifecycleStore } from '../stores/loadingLifecycleStore'


interface PasswordGateStatus {
  site_protected: boolean
  site_unlocked: boolean
  ecosystem_protected: boolean
  ecosystem_unlocked: boolean
  protection_mode: string
  message: string | null
  expected_launch_date: string | null
}

interface CachedPasswordGateStatus {
  cachedAt: number
  status: PasswordGateStatus
}

interface PasswordGateProps {
  children: React.ReactNode
  ecosystemId?: number
}

const STATUS_TIMEOUT_MS = 5000
const STATUS_CACHE_TTL_MS = 60_000
/** Hard ceiling: never block the shell longer than this, even if axios hangs. */
const LOADING_WATCHDOG_MS = STATUS_TIMEOUT_MS + 1000
const STATUS_CACHE_PREFIX = 'lf_password_gate_status_v1'

function getCacheKey(ecosystemId?: number) {
  return `${STATUS_CACHE_PREFIX}:${ecosystemId ?? 'site'}`
}

function readCachedStatus(cacheKey: string): PasswordGateStatus | null {
  try {
    const raw = sessionStorage.getItem(cacheKey)
    if (!raw) return null

    const parsed = JSON.parse(raw) as CachedPasswordGateStatus
    if (!parsed?.status || typeof parsed.cachedAt !== 'number') {
      sessionStorage.removeItem(cacheKey)
      return null
    }

    if (Date.now() - parsed.cachedAt > STATUS_CACHE_TTL_MS) {
      sessionStorage.removeItem(cacheKey)
      return null
    }

    return parsed.status
  } catch {
    return null
  }
}

function writeCachedStatus(cacheKey: string, status: PasswordGateStatus) {
  try {
    const payload: CachedPasswordGateStatus = {
      cachedAt: Date.now(),
      status,
    }
    sessionStorage.setItem(cacheKey, JSON.stringify(payload))
  } catch {
    // Ignore storage failures; cache is opportunistic.
  }
}

/**
 * PasswordGate component that wraps the application to check for password protection.
 *
 * When site-wide or ecosystem password protection is enabled and the user hasn't
 * unlocked access, shows a password entry page instead of the protected content.
 */
export const PasswordGate: React.FC<PasswordGateProps> = ({ children, ecosystemId }) => {
  const [status, setStatus] = useState<PasswordGateStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const location = useLocation()
  const cacheKey = getCacheKey(ecosystemId)
  const loadingLoggedRef = React.useRef(false)

  const loadingMessage = (() => {
    const pathname = location.pathname
    if (pathname.startsWith('/discover/agents/')) {
      return 'Loading public chat...'
    }
    if (pathname.includes('/chat')) {
      return 'Loading chat...'
    }
    if (pathname.startsWith('/discover')) {
      return 'Loading discovery...'
    }
    if (pathname.startsWith('/ecosystem/')) {
      return 'Checking workspace access...'
    }
    return 'Checking access...'
  })()

  const checkStatus = useCallback(async (options?: { background?: boolean }) => {
    const finishSpan = startStartupSpan('password-gate-status', {
      background: Boolean(options?.background),
      ecosystemId: ecosystemId ?? null,
    })
    try {
      const params = ecosystemId ? { ecosystem_id: ecosystemId } : {}
      const response = await api.get('/api/password-gate/status', {
        params,
        timeout: STATUS_TIMEOUT_MS,
      })
      setStatus(response.data)
      writeCachedStatus(cacheKey, response.data)
      setError(null)
      finishSpan({
        result: 'ok',
        siteProtected: response.data?.site_protected ?? false,
        ecosystemProtected: response.data?.ecosystem_protected ?? false,
      })
    } catch (err: any) {
      // Check if the error response indicates password required
      if (err.response?.status === 401 && err.response?.data?.detail === 'password_required') {
        const lockedStatus = {
          site_protected: err.response.data.scope === 'site',
          site_unlocked: false,
          ecosystem_protected: err.response.data.scope === 'ecosystem',
          ecosystem_unlocked: false,
          protection_mode: 'view_only',
          message: err.response.data.message,
          expected_launch_date: err.response.data.expected_launch_date,
        }
        setStatus(lockedStatus)
        writeCachedStatus(cacheKey, lockedStatus)
        finishSpan({
          result: 'locked',
          scope: err.response?.data?.scope ?? 'unknown',
        })
      } else {
        // For other errors, just show the content (fail open for now).
        // 5xx during API warm-up is common in dev; avoid error-level console noise.
        const httpStatus = err?.response?.status
        if (httpStatus == null || httpStatus < 500) {
          console.warn('Password gate status check failed:', err)
        } else if (import.meta.env.DEV) {
          // eslint-disable-next-line no-console
          console.debug('Password gate status check server error (fail open):', httpStatus)
        }
        const fallbackStatus = {
          site_protected: false,
          site_unlocked: true,
          ecosystem_protected: false,
          ecosystem_unlocked: true,
          protection_mode: 'view_only',
          message: null,
          expected_launch_date: null,
        }
        setStatus(fallbackStatus)
        writeCachedStatus(cacheKey, fallbackStatus)
        finishSpan({
          result: 'fail-open',
          error: err?.code || err?.message || 'unknown',
          status: err?.response?.status ?? null,
        })
      }
    } finally {
      if (!options?.background) {
        setLoading(false)
      }
    }
  }, [cacheKey, ecosystemId])

  useEffect(() => {
    const cachedStatus = readCachedStatus(cacheKey)
    if (cachedStatus) {
      recordStartupTelemetry('password-gate-cache-hit', {
        ecosystemId: ecosystemId ?? null,
        siteProtected: cachedStatus.site_protected,
        ecosystemProtected: cachedStatus.ecosystem_protected,
      })
      setStatus(cachedStatus)
      setLoading(false)
      void checkStatus({ background: true })
      return
    }

    recordStartupTelemetry('password-gate-cache-miss', {
      ecosystemId: ecosystemId ?? null,
    })
    void checkStatus()
  }, [cacheKey, checkStatus])

  useEffect(() => {
    if (loading) {
      useLoadingLifecycleStore.getState().initBootstrap(loadingMessage)
      useLoadingLifecycleStore.getState().setRowStatus('access', 'active', { activate: true })
      if (!loadingLoggedRef.current) {
        loadingLoggedRef.current = true
        recordStartupTelemetry('password-gate-loading-visible', {
          ecosystemId: ecosystemId ?? null,
          message: loadingMessage,
        })
      }
      return
    }

    loadingLoggedRef.current = false
    useLoadingLifecycleStore.getState().completePlatformStep('access')
  }, [ecosystemId, loading, loadingMessage])

  useEffect(() => {
    if (!loading) return
    const watchdog = window.setTimeout(() => {
      recordStartupTelemetry('password-gate-watchdog-fail-open', {
        ecosystemId: ecosystemId ?? null,
        message: loadingMessage,
      })
      useLoadingLifecycleStore.getState().setRowStatus('access', 'skipped')
      setStatus((prev) =>
        prev ?? {
          site_protected: false,
          site_unlocked: true,
          ecosystem_protected: false,
          ecosystem_unlocked: true,
          protection_mode: 'view_only',
          message: null,
          expected_launch_date: null,
        },
      )
      setLoading(false)
    }, LOADING_WATCHDOG_MS)
    return () => window.clearTimeout(watchdog)
  }, [ecosystemId, loading, loadingMessage])

  const handleUnlock = useCallback(() => {
    // Re-check status after successful unlock
    setLoading(true)
    void checkStatus()
  }, [checkStatus])

  if (loading) {
    return <LoadingShell message={loadingMessage} phase="bootstrap" variant="fullscreen" />
  }

  // Check if site is protected and not unlocked
  if (status?.site_protected && !status.site_unlocked) {
    return (
      <PasswordGatePage
        scope="site"
        message={status.message}
        expectedLaunchDate={status.expected_launch_date}
        onUnlock={handleUnlock}
      />
    )
  }

  // Check if ecosystem is protected and not unlocked
  if (status?.ecosystem_protected && !status.ecosystem_unlocked && ecosystemId) {
    return (
      <PasswordGatePage
        scope="ecosystem"
        ecosystemId={ecosystemId}
        message={status.message}
        onUnlock={handleUnlock}
      />
    )
  }

  // Not protected or already unlocked - render children
  return <>{children}</>
}

export default PasswordGate
