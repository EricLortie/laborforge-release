export interface StartupTelemetryEvent {
  id: string
  event: string
  timestamp: string
  relativeMs: number
  path: string
  details?: Record<string, unknown>
}

interface StartupTelemetryApi {
  events: StartupTelemetryEvent[]
  read: () => StartupTelemetryEvent[]
  clear: () => void
}

const STORAGE_KEY = 'lf_startup_telemetry_v1'
const MAX_EVENTS = 120
const DEBUG_STARTUP = import.meta.env.VITE_DEBUG_STARTUP === 'true'
const bootEpoch = performance.now()

function getPath() {
  if (typeof window === 'undefined') return ''
  return `${window.location.pathname}${window.location.search}`
}

function readEvents(): StartupTelemetryEvent[] {
  if (typeof sessionStorage === 'undefined') return []
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed as StartupTelemetryEvent[] : []
  } catch {
    return []
  }
}

function writeEvents(events: StartupTelemetryEvent[]) {
  if (typeof sessionStorage === 'undefined') return
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(events.slice(-MAX_EVENTS)))
  } catch {
    // Ignore storage quota issues; telemetry is best-effort.
  }
}

function syncGlobalApi(events: StartupTelemetryEvent[]) {
  if (typeof window === 'undefined') return
  ;(window as Window & { __laborforgeStartupTelemetry?: StartupTelemetryApi }).__laborforgeStartupTelemetry = {
    events,
    read: () => readEvents(),
    clear: () => {
      if (typeof sessionStorage !== 'undefined') {
        sessionStorage.removeItem(STORAGE_KEY)
      }
    },
  }
}

export function getStartupTelemetryEvents(): StartupTelemetryEvent[] {
  return readEvents()
}

export function clearStartupTelemetryEvents() {
  if (typeof sessionStorage !== 'undefined') {
    sessionStorage.removeItem(STORAGE_KEY)
  }
  syncGlobalApi([])
}

export function recordStartupTelemetry(
  event: string,
  details?: Record<string, unknown>
): StartupTelemetryEvent {
  const entry: StartupTelemetryEvent = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    event,
    timestamp: new Date().toISOString(),
    relativeMs: Math.round(performance.now() - bootEpoch),
    path: getPath(),
    details,
  }

  const events = [...readEvents(), entry].slice(-MAX_EVENTS)
  writeEvents(events)
  syncGlobalApi(events)

  if (DEBUG_STARTUP) {
    console.info('[startup]', entry.event, entry)
  }

  return entry
}

export function startStartupSpan(
  event: string,
  details?: Record<string, unknown>
) {
  const startedAt = performance.now()
  recordStartupTelemetry(`${event}:start`, details)

  return (resultDetails?: Record<string, unknown>) => {
    recordStartupTelemetry(`${event}:end`, {
      ...details,
      ...resultDetails,
      durationMs: Math.round(performance.now() - startedAt),
    })
  }
}

syncGlobalApi(readEvents())
