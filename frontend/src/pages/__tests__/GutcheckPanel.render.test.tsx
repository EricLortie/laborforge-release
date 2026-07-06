import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

vi.mock('../../components/EcosystemProvider', () => ({
  useEcosystem: () => ({ id: 1, name: 'Admin', slug: 'admin', userRole: 'admin' }),
}))
vi.mock('../../api/instincts', () => ({
  getAvailableInstincts: () =>
    Promise.resolve({
      instincts: [{ slug: 'shipit', kind: 'shipit', description: 'publish gate' }],
      profiles: ['output-quality', 'decision'],
      default_profile: 'output-quality',
    }),
  runGutcheck: () => Promise.resolve({ verdicts: [], ran: 0, cached: 0, skipped: [], selected: [], available_count: 1 }),
}))

import GutcheckPanel from '../GutcheckPanel'

function renderWithClient(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

describe('GutcheckPanel (render smoke)', () => {
  it('mounts and renders the panel + run control without hanging or throwing', () => {
    renderWithClient(<GutcheckPanel />)
    expect(screen.getByText(/Run a curated panel of instincts/)).toBeTruthy()
    expect(screen.getByText('Run gutcheck')).toBeTruthy()
  })
})
