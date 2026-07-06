import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('../../components/EcosystemProvider', () => ({
  useEcosystem: () => ({ id: 1, name: 'Admin', slug: 'admin', userRole: 'admin' }),
}))
vi.mock('../../api', () => ({
  getEcosystemUsers: () => Promise.resolve({ data: [] }),
}))

import EcosystemAdminUsersPage from '../EcosystemAdminUsersPage'

describe('EcosystemAdminUsersPage (render smoke)', () => {
  it('mounts and renders its heading without hanging or throwing', () => {
    render(<EcosystemAdminUsersPage />)
    expect(screen.getByText(/Users in Admin/)).toBeTruthy()
  })
})
