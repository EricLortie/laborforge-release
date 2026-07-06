import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../../components/EcosystemProvider', () => ({
  useEcosystem: () => ({ id: 1, name: 'Admin', slug: 'admin', userRole: 'admin' }),
}))
vi.mock('../../components/ToastContext', () => ({
  useToast: () => ({ showToast: vi.fn() }),
}))
vi.mock('../../api', () => ({
  getEcosystemInvites: () => Promise.resolve({ data: [] }),
  inviteUserToEcosystem: vi.fn(() => Promise.resolve({ data: {} })),
  resendEcosystemInvite: vi.fn(() => Promise.resolve({ data: {} })),
  revokeEcosystemInvite: vi.fn(() => Promise.resolve()),
}))

import EcosystemAdminInvitesPage from '../EcosystemAdminInvitesPage'

describe('EcosystemAdminInvitesPage (render smoke)', () => {
  it('mounts with SchemaList + invite editor and renders its heading', () => {
    render(
      <MemoryRouter>
        <EcosystemAdminInvitesPage />
      </MemoryRouter>,
    )
    expect(screen.getByText(/Pending Invites for Admin/)).toBeTruthy()
  })
})
