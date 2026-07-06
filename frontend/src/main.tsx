import React, { Component, ErrorInfo, ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import './index.css'
import './styles/agent-ui-control.css'
import { installConsoleErrorCapture } from './utils/buildPublicBugReportContext'

installConsoleErrorCapture()

/**
 * Top-level error boundary that catches errors from the entire React tree,
 * including App's own hooks and providers. Uses plain HTML/CSS so it works
 * even when MUI or the theme system is broken.
 */
class TopLevelErrorBoundary extends Component<
  { children: ReactNode },
  { hasError: boolean; error: Error | null }
> {
  constructor(props: { children: ReactNode }) {
    super(props)
    this.state = { hasError: false, error: null }
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, error }
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('[TopLevelErrorBoundary] Uncaught error:', error, errorInfo)
  }

  render() {
    if (this.state.hasError) {
      return (
        <div style={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          minHeight: '100vh',
          backgroundColor: '#1a1a2e',
          color: '#e0e0e0',
          fontFamily: 'system-ui, -apple-system, sans-serif',
          padding: '2rem',
          textAlign: 'center',
        }}>
          <div style={{
            maxWidth: '600px',
            padding: '2rem',
            border: '1px solid #ff4444',
            borderRadius: '8px',
            backgroundColor: 'rgba(255, 68, 68, 0.1)',
          }}>
            <h1 style={{ color: '#ff6b6b', margin: '0 0 1rem', fontSize: '1.5rem' }}>
              LaborForge failed to start
            </h1>
            <p style={{ margin: '0 0 1rem', lineHeight: 1.6, color: '#aaa' }}>
              An error occurred during application initialization.
              This usually means a JavaScript module failed to load or a provider crashed.
            </p>
            {this.state.error && (
              <pre style={{
                textAlign: 'left',
                padding: '1rem',
                borderRadius: '4px',
                backgroundColor: 'rgba(0, 0, 0, 0.3)',
                overflow: 'auto',
                maxHeight: '200px',
                fontSize: '0.85rem',
                color: '#ff8888',
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
              }}>
                {this.state.error.message}
                {this.state.error.stack && '\n\n' + this.state.error.stack}
              </pre>
            )}
            <button
              onClick={() => window.location.reload()}
              style={{
                marginTop: '1rem',
                padding: '0.75rem 2rem',
                border: 'none',
                borderRadius: '4px',
                backgroundColor: '#4a90d9',
                color: '#fff',
                fontSize: '1rem',
                cursor: 'pointer',
              }}
            >
              Reload Page
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime:            1000 * 60 * 5,
      gcTime:               1000 * 60 * 10,
      refetchOnMount:       true,
      refetchOnWindowFocus: true,
      retry: (failureCount, error: any) => {
        if (failureCount < 3 && (
          error?.response?.status === 502 ||
          error?.response?.status === 503 ||
          error?.response?.status === 504 ||
          error?.code === 'ECONNABORTED'
        )) {
          return true
        }
        return false
      },
      retryDelay: (attemptIndex) => Math.min(1000 * 2 ** attemptIndex, 30000),
    },
  },
})

ReactDOM.createRoot(document.getElementById('root')!).render(
  <TopLevelErrorBoundary>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter
        future={{
          v7_startTransition: true,
          v7_relativeSplatPath: true,
        }}
      >
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </TopLevelErrorBoundary>
)
