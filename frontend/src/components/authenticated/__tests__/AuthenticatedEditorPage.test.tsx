import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { AuthenticatedEditorPage } from '../AuthenticatedEditorPage'
import { AuthenticatedSectionCard } from '../AuthenticatedSectionCard'



const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithProviders(ui: React.ReactElement) {
  return render(
    <MemoryRouter>
      <ThemeProvider theme={theme}>{ui}</ThemeProvider>
    </MemoryRouter>
  )
}

describe('AuthenticatedEditorPage', () => {
  it('renders title, description, breadcrumbs, and content', () => {
    renderWithProviders(
      <AuthenticatedEditorPage
        title="Edit Agent"
        description="Update the agent configuration."
        breadcrumbs={[
          { label: 'Agents', href: '/ecosystem/admin/agents' },
          { label: 'Edit' },
        ]}
      >
        <div>Editor content</div>
      </AuthenticatedEditorPage>
    )

    expect(screen.getByRole('heading', { name: 'Edit Agent' })).toBeInTheDocument()
    expect(screen.getByText('Update the agent configuration.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Agents' })).toHaveAttribute('href', '/ecosystem/admin/agents')
    expect(screen.getByText('Editor content')).toBeInTheDocument()
  })
})

describe('AuthenticatedSectionCard', () => {
  it('renders section title, description, and child content', () => {
    renderWithProviders(
      <AuthenticatedSectionCard
        title="Agent configuration"
        description="Primary edit surface."
      >
        <div>Form fields</div>
      </AuthenticatedSectionCard>
    )

    expect(screen.getByText('Agent configuration')).toBeInTheDocument()
    expect(screen.getByText('Primary edit surface.')).toBeInTheDocument()
    expect(screen.getByText('Form fields')).toBeInTheDocument()
  })
})
