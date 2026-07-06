import React, { ReactElement } from 'react'
import { CssBaseline } from '@mui/material'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { RenderOptions, RenderResult, render } from '@testing-library/react'
import { BrowserRouter, MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
/**
 * Test Utilities
 *
 * Comprehensive testing utilities combining:
 * - Provider wrappers (React Query, MUI Theme, Router)
 * - Accessibility testing helpers
 * - MSW server utilities
 *
 * Usage:
 * ```tsx
 * import { renderWithProviders, checkA11y } from '../test/utils'
 *
 * it('renders without a11y violations', async () => {
 *   const { container } = renderWithProviders(<MyComponent />)
 *   await expect(await checkA11y(container)).toHaveNoViolations()
 * })
 * ```
 */



// Re-export accessibility utilities
export { checkA11y, withA11yCheck, formatViolations } from './a11y'

/**
 * Create a fresh QueryClient for each test
 */
export function createTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        gcTime: 0,
        staleTime: 0,
      },
      mutations: {
        retry: false,
      },
    },
  })
}

// Default dark theme for tests (matches app default)
const defaultTheme = createTheme({ palette: { mode: 'dark' } })

// Light theme option
const lightTheme = createTheme({ palette: { mode: 'light' } })

interface ProviderOptions {
  theme?: 'dark' | 'light'
  initialRoute?: string
  queryClient?: QueryClient
}

/**
 * All providers wrapper component
 */
function AllProviders({
  children,
  options = {},
}: {
  children: React.ReactNode
  options?: ProviderOptions
}) {
  const theme = options.theme === 'light' ? lightTheme : defaultTheme
  const queryClient = options.queryClient ?? createTestQueryClient()

  const Router = options.initialRoute ? MemoryRouter : BrowserRouter
  const routerProps = options.initialRoute
    ? { initialEntries: [options.initialRoute] }
    : {}

  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        <Router {...routerProps}>{children}</Router>
      </ThemeProvider>
    </QueryClientProvider>
  )
}

/**
 * Custom render function with all providers
 */
export function renderWithProviders(
  ui: ReactElement,
  options?: ProviderOptions & Omit<RenderOptions, 'wrapper'>
): RenderResult & { queryClient: QueryClient } {
  const queryClient = options?.queryClient ?? createTestQueryClient()

  const Wrapper = ({ children }: { children: React.ReactNode }) => (
    <AllProviders options={{ ...options, queryClient }}>{children}</AllProviders>
  )

  return {
    ...render(ui, { wrapper: Wrapper, ...options }),
    queryClient,
  }
}

/**
 * Render with providers and run a11y check automatically.
 * Throws if accessibility violations are found.
 */
export async function renderWithA11yCheck(
  ui: ReactElement,
  options?: ProviderOptions & Omit<RenderOptions, 'wrapper'>
): Promise<RenderResult & { queryClient: QueryClient }> {
  const { checkA11y, formatViolations } = await import('./a11y')
  const result = renderWithProviders(ui, options)

  const a11yResults = await checkA11y(result.container)
  if (a11yResults.violations.length > 0) {
    throw new Error(
      `Accessibility violations found:\n${formatViolations(a11yResults.violations)}`
    )
  }

  return result
}

/**
 * Wait for loading states to resolve
 */
export async function waitForLoadingToFinish(
  container: HTMLElement
): Promise<void> {
  const { waitFor } = await import('@testing-library/react')
  await waitFor(() => {
    const loadingElements = container.querySelectorAll(
      '[aria-busy="true"], [data-loading="true"], .MuiSkeleton-root'
    )
    if (loadingElements.length > 0) {
      throw new Error('Still loading')
    }
  })
}

/**
 * Type-safe mock function creator
 */
export function createMockFn<T extends (...args: never[]) => unknown>() {
  return vi.fn() as unknown as ReturnType<typeof vi.fn<T>>
}
