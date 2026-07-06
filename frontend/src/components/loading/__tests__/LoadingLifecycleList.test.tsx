import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { LoadingLifecycleList } from '../LoadingLifecycleList'
import type { LoadingLifecycleRow } from '../../../stores/loadingLifecycleStore'

const sampleRows: LoadingLifecycleRow[] = [
  { id: 'shell', label: 'Shell', status: 'done', scope: 'platform', order: 10 },
  { id: 'access', label: 'Access', status: 'active', scope: 'platform', order: 20 },
  { id: 'data', label: 'Data', subLabel: 'Stream', status: 'pending', subStatus: 'pending', scope: 'page', order: 100 },
]

describe('LoadingLifecycleList', () => {
  it('renders row labels and checklist region', () => {
    render(<LoadingLifecycleList rows={sampleRows} />)
    expect(screen.getByLabelText('Loading progress')).toBeInTheDocument()
    expect(screen.getByText('Shell')).toBeInTheDocument()
    expect(screen.getByText(/Stream/)).toBeInTheDocument()
  })
})
