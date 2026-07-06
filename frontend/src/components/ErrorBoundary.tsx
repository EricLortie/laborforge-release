import React, { Component, ErrorInfo, ReactNode, useCallback, useEffect, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { GameAlert, GameButton, GameCard } from './game'
import { submitBugReport } from '../api/bugReport'
import { captureRecentConsoleErrors } from '../utils/bugReportCapture'

const FALLBACK_DOCUMENT_TITLE = 'Something went wrong | LaborForge'

interface Props {
  children: ReactNode
  fallback?: ReactNode
}

interface State {
  hasError: boolean
  error: Error | null
  errorInfo: ErrorInfo | null
}

export default class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props)
    this.state = { hasError: false, error: null, errorInfo: null }
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error, errorInfo: null }
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    this.setState({
      error,
      errorInfo,
    })

    if (process.env.NODE_ENV === 'development') {
      console.error('ErrorBoundary caught an error:', error, errorInfo)
    }
  }

  render() {
    if (this.state.hasError) {
      if (this.props.fallback) {
        return this.props.fallback
      }

      return <ErrorFallback error={this.state.error} errorInfo={this.state.errorInfo} />
    }

    return this.props.children
  }
}

interface ErrorFallbackProps {
  error: Error | null
  errorInfo: ErrorInfo | null
}

type ReportStatus = 'idle' | 'submitting' | 'success' | 'error'

/**
 * ErrorFallback — global error UI shown when any descendant of the top-level
 * ErrorBoundary throws. Three concerns the old MUI-only version got wrong:
 *
 *   1. Heading semantics — used `Typography variant="h6"` with no
 *      `component="h1"`. The page's h1 vanished and a11y tooling reported
 *      the document outline as empty.
 *   2. Browser tab title — never set a per-fallback title, so the tab
 *      defaulted to whatever the previous owner left (commonly `LaborForge UI`).
 *   3. Visual theming — used raw MUI Alert + Button, ignoring the GameTheme
 *      tokens that drive the rest of the platform. Errors looked like they
 *      had escaped to a different app.
 *
 * Drop-in replacement using GameAlert + GameCard + GameButton plus a
 * native h1 and a `document.title` effect so the failure surface matches
 * the rest of the platform.
 *
 * Theming note: this fallback renders *outside* every theme/context provider
 * (the top-level ErrorBoundary wraps ThemeProvider, AdminThemeProvider and
 * DebugOverlayProvider). The `--game-*` design tokens still resolve because
 * they live on `:root` (`document.documentElement`), but anything that needs a
 * React context (e.g. `useBugReportData` → `useDebugOverlay`) is unavailable
 * here. Every `var()` therefore carries a literal fallback, the bug report is
 * built from provider-free sources, and the detail panel uses a real surface
 * token for its background instead of a tint derived from the text colour —
 * the latter produced low-contrast light-on-light text.
 */
function ErrorFallback({ error, errorInfo }: ErrorFallbackProps) {
  const navigate = useNavigate()
  const [reportStatus, setReportStatus] = useState<ReportStatus>('idle')
  const [referenceCode, setReferenceCode] = useState<string | null>(null)
  const [reportError, setReportError] = useState<string | null>(null)

  // Browser-tab title — explicit useEffect rather than the useDocumentTitle
  // hook because the hook restores the previous title on unmount, and an
  // error boundary by design doesn't unmount until the route changes.
  useEffect(() => {
    const previous = document.title
    document.title = FALLBACK_DOCUMENT_TITLE
    return () => {
      if (document.title === FALLBACK_DOCUMENT_TITLE) {
        document.title = previous
      }
    }
  }, [])

  const handleRetry = () => {
    window.location.reload()
  }

  const handleGoHome = () => {
    navigate('/')
  }

  // Auto-submit a bug report from the crash context. Built entirely from
  // provider-free sources (the error itself, navigator, and the boot-time
  // console-error ring buffer) because no React context is available here.
  // Persists via POST /api/public/bug-report — the same endpoint the public
  // ReportIssueDrawer uses — and tolerates missing ecosystem context.
  const handleReportBug = useCallback(async () => {
    setReportStatus('submitting')
    setReportError(null)
    try {
      const detail = [
        error ? `${error.name}: ${error.message}` : 'Unknown render error',
        error?.stack ? `\nStack:\n${error.stack}` : '',
        errorInfo?.componentStack ? `\nComponent stack:${errorInfo.componentStack}` : '',
      ]
        .filter(Boolean)
        .join('\n')

      const response = await submitBugReport({
        what_happened:
          `Automatic crash report from the application error boundary.\n\n${detail}`.slice(0, 8000),
        url: typeof window !== 'undefined' ? window.location.href : undefined,
        browser_info: {
          userAgent: navigator.userAgent,
          platform: navigator.platform,
          language: navigator.language,
          viewport: { width: window.innerWidth, height: window.innerHeight },
        },
        console_errors: captureRecentConsoleErrors().map((message) => ({ message })),
      })

      setReferenceCode(response.reference_code)
      setReportStatus('success')
    } catch (err: unknown) {
      const ax = err as { response?: { data?: { detail?: string } }; message?: string }
      setReportError(ax?.response?.data?.detail || ax?.message || 'Could not submit the report')
      setReportStatus('error')
    }
  }, [error, errorInfo])

  return (
    <Box
      display="flex"
      flexDirection="column"
      alignItems="center"
      justifyContent="center"
      minHeight="100vh"
      sx={{ p: 3, bgcolor: 'var(--game-surface-dark)' }}
    >
      <GameCard variant="default" size="lg" sx={{ maxWidth: 600, width: '100%', mb: 3 }}>
        <GameAlert severity="error" title="Something went wrong" sx={{ mb: 2 }}>
          <Typography
            component="h1"
            variant="h6"
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontWeight: 700,
              color: 'var(--game-text-primary)',
              mb: 1,
              // Visual hidden but semantic h1 — GameAlert already provides
              // a visible title and adding another would duplicate the lede.
              position: 'absolute',
              width: 1,
              height: 1,
              padding: 0,
              margin: -1,
              overflow: 'hidden',
              clip: 'rect(0, 0, 0, 0)',
              whiteSpace: 'nowrap',
              border: 0,
            }}
          >
            Something went wrong
          </Typography>
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary, rgba(255,255,255,0.75))' }}>
            An unexpected error occurred. Please try again or contact support if the problem persists.
          </Typography>

          {process.env.NODE_ENV === 'development' && error && (
            <Box
              sx={{
                mt: 2,
                p: 2,
                // Use a real surface token (a guaranteed-dark panel) rather than
                // a tint derived from the text colour — the old
                // `color-mix(var(--game-text-primary) 5%)` rendered a near-white
                // panel that the dim secondary text could not contrast against.
                bgcolor: 'var(--game-surface-dark, #0d1117)',
                border: '1px solid var(--game-border-subtle, rgba(148,163,184,0.24))',
                borderRadius: 'var(--game-radius-sm, 6px)',
                fontSize: '0.875rem',
              }}
            >
              <Typography
                component="h2"
                variant="subtitle2"
                sx={{
                  fontFamily: 'var(--game-font-heading)',
                  color: 'var(--game-text-primary, #f5f7fa)',
                  fontWeight: 600,
                  mb: 1,
                }}
              >
                Error Details (Development):
              </Typography>
              <Box
                component="pre"
                sx={{
                  margin: 0,
                  whiteSpace: 'pre-wrap',
                  wordBreak: 'break-word',
                  fontFamily: 'var(--game-font-mono, monospace)',
                  fontSize: '0.8rem',
                  // Primary (brightest) text on the dark panel for legibility.
                  color: 'var(--game-text-primary, #f5f7fa)',
                }}
              >
                {error.message}
              </Box>
            </Box>
          )}
        </GameAlert>

        <Box sx={{ display: 'flex', gap: 2, justifyContent: 'center', flexWrap: 'wrap', mt: 2 }}>
          <GameButton
            variant="primary"
            onClick={handleRetry}
            agentId="error-boundary-retry"
            agentAction="retry"
          >
            Try Again
          </GameButton>
          <GameButton
            variant="secondary"
            onClick={handleGoHome}
            agentId="error-boundary-go-home"
            agentAction="navigate"
          >
            Go Home
          </GameButton>
          <GameButton
            variant="ghost"
            onClick={handleReportBug}
            disabled={reportStatus === 'submitting' || reportStatus === 'success'}
            agentId="error-boundary-report-bug"
            agentAction="report"
          >
            {reportStatus === 'submitting'
              ? 'Reporting…'
              : reportStatus === 'success'
                ? 'Report Sent'
                : 'Report Bug'}
          </GameButton>
        </Box>

        {reportStatus === 'success' && (
          <Typography
            variant="body2"
            role="status"
            sx={{ mt: 2, textAlign: 'center', color: 'var(--game-text-secondary, rgba(255,255,255,0.75))' }}
          >
            Thanks — your report was sent.
            {referenceCode && (
              <>
                {' '}Reference:{' '}
                <Box
                  component="span"
                  sx={{
                    fontFamily: 'var(--game-font-mono, monospace)',
                    color: 'var(--game-text-primary, #f5f7fa)',
                    fontWeight: 600,
                  }}
                >
                  {referenceCode}
                </Box>
              </>
            )}
          </Typography>
        )}

        {reportStatus === 'error' && (
          <Typography
            variant="body2"
            role="alert"
            sx={{ mt: 2, textAlign: 'center', color: 'var(--game-danger, #ef4444)' }}
          >
            {reportError || 'Could not submit the report.'}
          </Typography>
        )}
      </GameCard>
    </Box>
  )
}
