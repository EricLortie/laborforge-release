import React, {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState
} from 'react'


export type DebugHttpErrorSnapshot = {
  captured_at: string
  method?: string
  url?: string
  status?: number
  ecosystem_id?: string
  request_id?: string
  trace_id?: string
  span_id?: string
  log_id?: string
  message?: string
  request?: {
    headers?: Record<string, any>
    data?: any
  }
  response?: {
    headers?: Record<string, any>
    data?: any
  }
}

type DebugOverlayState = {
  isOpen: boolean
  lastError: DebugHttpErrorSnapshot | null
  history: DebugHttpErrorSnapshot[]
  open: () => void
  close: () => void
  clear: () => void
  captureAxiosError: (error: any) => void
}

const DebugOverlayContext = createContext<DebugOverlayState | undefined>(undefined)

function normalizeHeaderKey(headers: any, key: string): string | undefined {
  if (!headers) return undefined
  const direct = headers[key]
  if (direct) return String(direct)
  const lower = headers[String(key).toLowerCase()]
  if (lower) return String(lower)
  const upper = headers[String(key).toUpperCase()]
  if (upper) return String(upper)
  return undefined
}

function tryExtractCorrelationIds(payload: any): { log_id?: string; trace_id?: string } {
  if (!payload) return {}
  // Common patterns:
  // - { log_id, trace_id }
  // - { detail: "... log_id=... trace_id=..." }
  // - { detail: "... (log_id=..., trace_id=...)" }
  const out: { log_id?: string; trace_id?: string } = {}
  try {
    if (typeof payload === 'object') {
      if (payload.log_id) out.log_id = String(payload.log_id)
      if (payload.trace_id) out.trace_id = String(payload.trace_id)
      const detail = payload.detail
      if (!out.log_id && typeof detail === 'string') {
        const m = detail.match(/\blog_id=([a-zA-Z0-9_-]+)/)
        if (m?.[1]) out.log_id = m[1]
      }
      if (!out.trace_id && typeof detail === 'string') {
        const m = detail.match(/\btrace_id=([a-zA-Z0-9_-]+)/)
        if (m?.[1]) out.trace_id = m[1]
      }
    }
    if (typeof payload === 'string') {
      const m1 = payload.match(/\blog_id=([a-zA-Z0-9_-]+)/)
      if (m1?.[1]) out.log_id = m1[1]
      const m2 = payload.match(/\btrace_id=([a-zA-Z0-9_-]+)/)
      if (m2?.[1]) out.trace_id = m2[1]
    }
  } catch {
    // ignore
  }
  return out
}

export function DebugOverlayProvider({ children }: { children: React.ReactNode }) {
  const [isOpen, setIsOpen] = useState(false)
  const [history, setHistory] = useState<DebugHttpErrorSnapshot[]>([])

  const lastError = history.length ? history[0] : null

  const open = useCallback(() => setIsOpen(true), [])
  const close = useCallback(() => setIsOpen(false), [])
  const clear = useCallback(() => setHistory([]), [])

  const captureAxiosError = useCallback((error: any) => {
    try {
      const cfg = error?.config || {}
      const resp = error?.response
      const respHeaders = resp?.headers || {}
      const reqHeaders = cfg?.headers || {}

      const request_id = normalizeHeaderKey(respHeaders, 'x-request-id')
      const trace_id = normalizeHeaderKey(respHeaders, 'x-trace-id')
      const span_id = normalizeHeaderKey(respHeaders, 'x-span-id')

      const method = cfg?.method ? String(cfg.method).toUpperCase() : undefined
      const url = (() => {
        const baseURL = cfg?.baseURL ? String(cfg.baseURL) : ''
        const u = cfg?.url ? String(cfg.url) : ''
        if (u.startsWith('http://') || u.startsWith('https://')) return u
        return `${baseURL}${u}`
      })()

      const status = resp?.status ? Number(resp.status) : undefined
      const ecosystem_id =
        normalizeHeaderKey(reqHeaders, 'X-Ecosystem-ID') ||
        normalizeHeaderKey(reqHeaders, 'x-ecosystem-id') ||
        (typeof localStorage !== 'undefined' ? (localStorage.getItem('ecosystemId') || undefined) : undefined)

      const responseData = resp?.data
      const correlation = tryExtractCorrelationIds(responseData)

      const snapshot: DebugHttpErrorSnapshot = {
        captured_at: new Date().toISOString(),
        method,
        url,
        status,
        ecosystem_id,
        request_id: request_id || undefined,
        trace_id: (correlation.trace_id || trace_id) || undefined,
        span_id: span_id || undefined,
        log_id: correlation.log_id || undefined,
        message: error?.message ? String(error.message) : undefined,
        request: {
          headers: reqHeaders,
          data: cfg?.data,
        },
        response: {
          headers: respHeaders,
          data: responseData,
        },
      }

      // Keep a small ring buffer (newest first)
      setHistory((prev) => [snapshot, ...prev].slice(0, 20))
    } catch {
      // ignore capture failures
    }
  }, [])

  const value = useMemo(
    () => ({
      isOpen,
      lastError,
      history,
      open,
      close,
      clear,
      captureAxiosError,
    }),
    [isOpen, lastError, history, open, close, clear, captureAxiosError]
  )

  return <DebugOverlayContext.Provider value={value}>{children}</DebugOverlayContext.Provider>
}

export function useDebugOverlay(): DebugOverlayState {
  const ctx = useContext(DebugOverlayContext)
  if (!ctx) throw new Error('useDebugOverlay must be used within a DebugOverlayProvider')
  return ctx
}


