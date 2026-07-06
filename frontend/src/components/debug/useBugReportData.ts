import { useEffect, useMemo, useRef } from 'react'
import { useLocation } from 'react-router-dom'
import { useDebugOverlay } from '../../contexts/DebugOverlayContext'
/**
 * Hook for collecting auto-captured data for bug reports
 * Gathers browser info, API errors, and console errors
 */



export interface BrowserInfo {
  userAgent: string
  platform: string
  language: string
  viewport: {
    width: number
    height: number
  }
  screen: {
    width: number
    height: number
    colorDepth: number
  }
  timezone: string
  touchSupport: boolean
}

export interface ConsoleError {
  message: string
  source?: string
  lineno?: number
  colno?: number
  timestamp: string
}

export interface BugReportData {
  url: string
  browser_info: BrowserInfo
  console_errors: ConsoleError[]
  api_errors: Array<Record<string, any>>
  trace_id?: string
  session_id?: string
}

// Global storage for console errors
const consoleErrors: ConsoleError[] = []
const MAX_CONSOLE_ERRORS = 20

// Set up global error listener
if (typeof window !== 'undefined') {
  const originalConsoleError = console.error
  console.error = (...args) => {
    // Capture the error
    const message = args
      .map((arg) => {
        if (arg instanceof Error) return arg.message
        if (typeof arg === 'object') {
          try {
            return JSON.stringify(arg)
          } catch {
            return String(arg)
          }
        }
        return String(arg)
      })
      .join(' ')

    consoleErrors.push({
      message,
      timestamp: new Date().toISOString(),
    })

    // Keep only recent errors
    while (consoleErrors.length > MAX_CONSOLE_ERRORS) {
      consoleErrors.shift()
    }

    // Call original
    originalConsoleError.apply(console, args)
  }

  // Also capture window.onerror
  window.addEventListener('error', (event) => {
    consoleErrors.push({
      message: event.message,
      source: event.filename,
      lineno: event.lineno,
      colno: event.colno,
      timestamp: new Date().toISOString(),
    })

    while (consoleErrors.length > MAX_CONSOLE_ERRORS) {
      consoleErrors.shift()
    }
  })

  // Capture unhandled promise rejections
  window.addEventListener('unhandledrejection', (event) => {
    const message =
      event.reason instanceof Error
        ? event.reason.message
        : String(event.reason)

    consoleErrors.push({
      message: `Unhandled Promise Rejection: ${message}`,
      timestamp: new Date().toISOString(),
    })

    while (consoleErrors.length > MAX_CONSOLE_ERRORS) {
      consoleErrors.shift()
    }
  })
}

export function useBugReportData(): BugReportData {
  const location = useLocation()
  const { history, lastError } = useDebugOverlay()
  const sessionIdRef = useRef<string | null>(null)

  // Generate a session ID on first use
  useEffect(() => {
    if (!sessionIdRef.current) {
      sessionIdRef.current = `session_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`
    }
  }, [])

  const browserInfo: BrowserInfo = useMemo(
    () => ({
      userAgent: navigator.userAgent,
      platform: navigator.platform,
      language: navigator.language,
      viewport: {
        width: window.innerWidth,
        height: window.innerHeight,
      },
      screen: {
        width: screen.width,
        height: screen.height,
        colorDepth: screen.colorDepth,
      },
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      touchSupport: 'ontouchstart' in window || navigator.maxTouchPoints > 0,
    }),
    []
  )

  // Get API errors from debug context
  const apiErrors = useMemo(() => {
    // Get recent errors from history
    const errors = history
      .filter((h) => h.status && h.status >= 400)
      .slice(0, 10)
      .map((h) => ({
        url: h.url,
        method: h.method,
        status: h.status,
        captured_at: h.captured_at,
        request_id: h.request_id,
        trace_id: h.trace_id,
        message: h.message,
        detail: h.response?.data?.detail,
      }))

    return errors
  }, [history])

  // Get trace_id from the last error if available
  const traceId = useMemo(() => {
    return lastError?.trace_id
  }, [lastError])

  return {
    url: window.location.href,
    browser_info: browserInfo,
    console_errors: [...consoleErrors],
    api_errors: apiErrors,
    trace_id: traceId,
    session_id: sessionIdRef.current || undefined,
  }
}
