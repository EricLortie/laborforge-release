/**
 * Shared console error ring buffer for public bug-report intake.
 * Used by buildPublicBugReportContext and ReportIssueDrawer.
 */

const CONSOLE_ERROR_BUFFER: string[] = []
const CONSOLE_ERROR_CAP = 5
let consoleCaptureInstalled = false

export function installConsoleErrorCapture(): void {
  if (consoleCaptureInstalled) return
  consoleCaptureInstalled = true

  const originalError = console.error.bind(console)
  console.error = (...args: unknown[]) => {
    try {
      const text = args
        .map((a) => {
          if (a instanceof Error) return `${a.name}: ${a.message}`
          if (typeof a === 'string') return a
          try {
            return JSON.stringify(a)
          } catch {
            return String(a)
          }
        })
        .join(' ')
      if (text) {
        CONSOLE_ERROR_BUFFER.push(text.slice(0, 500))
        while (CONSOLE_ERROR_BUFFER.length > CONSOLE_ERROR_CAP) {
          CONSOLE_ERROR_BUFFER.shift()
        }
      }
    } catch {
      // swallow — never break console.error
    }
    originalError(...args)
  }

  window.addEventListener('error', (event) => {
    try {
      const msg = event?.message ? String(event.message).slice(0, 500) : ''
      if (msg) {
        CONSOLE_ERROR_BUFFER.push(msg)
        while (CONSOLE_ERROR_BUFFER.length > CONSOLE_ERROR_CAP) CONSOLE_ERROR_BUFFER.shift()
      }
    } catch {
      // swallow
    }
  })
}

export function captureRecentConsoleErrors(limit: number = CONSOLE_ERROR_CAP): string[] {
  return CONSOLE_ERROR_BUFFER.slice(-limit)
}

export function newBugReportCorrelationId(): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID()
    }
  } catch {
    // fall through
  }
  return `br-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}
