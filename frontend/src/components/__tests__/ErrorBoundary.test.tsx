import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import ErrorBoundary from '../ErrorBoundary'
import { submitBugReport } from '../../api/bugReport'

/**
 * Tests for the top-level ErrorBoundary fallback.
 *
 * Focus: the "Report Bug" action auto-submits a report from the crash context
 * using provider-free sources (the boundary renders outside every context
 * provider). The dev-only "Error Details" panel is intentionally not asserted
 * here — it is gated behind NODE_ENV==='development', which is not the case
 * under vitest.
 */

vi.mock('../../api/bugReport', () => ({
  submitBugReport: vi.fn(),
}))

const mockedSubmit = vi.mocked(submitBugReport)

function Boom(): JSX.Element {
  throw new Error('filterSource is not defined')
}

function renderBoundary() {
  return render(
    <MemoryRouter>
      <ErrorBoundary>
        <Boom />
      </ErrorBoundary>
    </MemoryRouter>
  )
}

describe('ErrorBoundary', () => {
  let consoleErrorSpy: ReturnType<typeof vi.spyOn>

  beforeEach(() => {
    // React logs caught render errors to console.error — silence the noise.
    consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
  })

  afterEach(() => {
    consoleErrorSpy.mockRestore()
    vi.clearAllMocks()
  })

  it('renders the fallback with all three actions when a child throws', () => {
    renderBoundary()
    // "Something went wrong" appears twice by design: the visually-hidden
    // semantic <h1> and the visible GameAlert title.
    expect(screen.getAllByText('Something went wrong').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByRole('button', { name: /try again/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /go home/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /report bug/i })).toBeInTheDocument()
  })

  it('submits the crash context and surfaces the reference code', async () => {
    mockedSubmit.mockResolvedValue({
      success: true,
      reference_code: 'BR-1234',
      message: 'received',
    })

    renderBoundary()
    fireEvent.click(screen.getByRole('button', { name: /report bug/i }))

    await waitFor(() => expect(mockedSubmit).toHaveBeenCalledTimes(1))

    // The auto-built payload carries the error and page context.
    const payload = mockedSubmit.mock.calls[0][0]
    expect(payload.what_happened).toContain('filterSource is not defined')
    expect(payload.url).toBeTruthy()
    expect(payload.browser_info).toBeDefined()

    expect(await screen.findByText(/BR-1234/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /report sent/i })).toBeDisabled()
  })

  it('shows an error message when the report submission fails', async () => {
    mockedSubmit.mockRejectedValue({ message: 'network down' })

    renderBoundary()
    fireEvent.click(screen.getByRole('button', { name: /report bug/i }))

    expect(await screen.findByText('network down')).toBeInTheDocument()
    // The button re-enables so the user can retry.
    expect(screen.getByRole('button', { name: /report bug/i })).not.toBeDisabled()
  })
})
