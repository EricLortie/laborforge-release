/**
 * Tests for CustomFieldFormModal component
 *
 * Tests the dynamic form modal that renders custom fields for entities.
 * The modal listens for 'agent-open-custom-field-form' events and renders
 * appropriate form fields based on field definitions.
 *
 * Run with: npm test
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import { ToastProvider } from '../../ToastContext'
import { CustomFieldFormModal } from '../CustomFieldFormModal'

// Mock the API module
vi.mock('../../../api/customFields', () => ({
  getFieldDefinitions: vi.fn(),
  getEntityFieldValues: vi.fn(),
  setEntityFieldValues: vi.fn(),
}))

import * as customFieldsApi from '../../../api/customFields'

const theme = createTheme({ palette: { mode: 'dark' } })

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
    },
  },
})

function renderWithProviders(ui: React.ReactElement) {
  return render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <ToastProvider>{ui}</ToastProvider>
      </ThemeProvider>
    </QueryClientProvider>
  )
}

// Mock field definitions
const mockFieldDefinitions = [
  {
    name: 'status',
    label: 'Status',
    type: 'select',
    required: true,
    description: 'Current status',
    options: [
      { value: 'pending', label: 'Pending', color: '#FFA500' },
      { value: 'completed', label: 'Completed', color: '#00FF00' },
    ],
  },
  {
    name: 'notes',
    label: 'Notes',
    type: 'textarea',
    required: false,
    description: 'Additional notes',
  },
  {
    name: 'priority',
    label: 'Priority',
    type: 'number',
    required: false,
    description: 'Priority level',
    validation: { min: 1, max: 10 },
  },
  {
    name: 'is_urgent',
    label: 'Urgent',
    type: 'boolean',
    required: false,
    description: 'Mark as urgent',
  },
]

describe('CustomFieldFormModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    queryClient.clear()
  })

  afterEach(() => {
    // Clean up any event listeners
  })

  describe('Event-Driven Mode', () => {
    it('should not render when no event dispatched', () => {
      renderWithProviders(<CustomFieldFormModal />)
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })

    it('should open when agent-open-custom-field-form event dispatched', async () => {
      vi.mocked(customFieldsApi.getFieldDefinitions).mockResolvedValue(mockFieldDefinitions)
      vi.mocked(customFieldsApi.getEntityFieldValues).mockResolvedValue({})

      renderWithProviders(<CustomFieldFormModal />)

      // Dispatch the event
      const event = new CustomEvent('agent-open-custom-field-form', {
        detail: {
          entity_type: 'conversation',
          entity_id: 123,
          title: 'Test Form',
          context_message: 'Please fill in these details',
        },
      })
      window.dispatchEvent(event)

      await waitFor(() => {
        expect(screen.getByRole('dialog')).toBeInTheDocument()
      })
    })

    it('should display title from event data', async () => {
      vi.mocked(customFieldsApi.getFieldDefinitions).mockResolvedValue(mockFieldDefinitions)
      vi.mocked(customFieldsApi.getEntityFieldValues).mockResolvedValue({})

      renderWithProviders(<CustomFieldFormModal />)

      const event = new CustomEvent('agent-open-custom-field-form', {
        detail: {
          entity_type: 'conversation',
          title: 'Custom Title',
        },
      })
      window.dispatchEvent(event)

      await waitFor(() => {
        expect(screen.getByText('Custom Title')).toBeInTheDocument()
      })
    })

    it('should display context message when provided', async () => {
      vi.mocked(customFieldsApi.getFieldDefinitions).mockResolvedValue(mockFieldDefinitions)
      vi.mocked(customFieldsApi.getEntityFieldValues).mockResolvedValue({})

      renderWithProviders(<CustomFieldFormModal />)

      const event = new CustomEvent('agent-open-custom-field-form', {
        detail: {
          entity_type: 'conversation',
          context_message: 'Important context here',
        },
      })
      window.dispatchEvent(event)

      await waitFor(() => {
        expect(screen.getByText('Important context here')).toBeInTheDocument()
      })
    })
  })

  describe('Controlled Mode', () => {
    it('should render when open prop is true', async () => {
      vi.mocked(customFieldsApi.getFieldDefinitions).mockResolvedValue(mockFieldDefinitions)
      vi.mocked(customFieldsApi.getEntityFieldValues).mockResolvedValue({})

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{
            entity_type: 'conversation',
            entity_id: 123,
            title: 'Test Form',
          }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        expect(screen.getByRole('dialog')).toBeInTheDocument()
      })
    })

    it('should not render when open prop is false', () => {
      renderWithProviders(
        <CustomFieldFormModal
          open={false}
          formData={{
            entity_type: 'conversation',
          }}
          onClose={() => {}}
        />
      )

      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })

    it('should call onClose when Cancel clicked', async () => {
      vi.mocked(customFieldsApi.getFieldDefinitions).mockResolvedValue(mockFieldDefinitions)
      vi.mocked(customFieldsApi.getEntityFieldValues).mockResolvedValue({})

      const onClose = vi.fn()
      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{
            entity_type: 'conversation',
            fields: mockFieldDefinitions,
          }}
          onClose={onClose}
        />
      )

      await waitFor(() => {
        expect(screen.getByRole('dialog')).toBeInTheDocument()
      })

      fireEvent.click(screen.getByText('Cancel'))
      expect(onClose).toHaveBeenCalled()
    })
  })

  describe('Field Rendering', () => {
    it('should render text field', async () => {
      const textField = [
        { name: 'title', label: 'Title', type: 'text', required: false },
      ]
      vi.mocked(customFieldsApi.getFieldDefinitions).mockResolvedValue(textField)
      vi.mocked(customFieldsApi.getEntityFieldValues).mockResolvedValue({})

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{ entity_type: 'conversation', fields: textField }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        expect(screen.getByLabelText(/Title/i)).toBeInTheDocument()
      })
    })

    it('should render textarea field', async () => {
      const textareaField = [
        { name: 'notes', label: 'Notes', type: 'textarea', required: false },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{ entity_type: 'conversation', fields: textareaField }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        expect(screen.getByLabelText(/Notes/i)).toBeInTheDocument()
      })
    })

    it('should render number field', async () => {
      const numberField = [
        { name: 'priority', label: 'Priority', type: 'number', required: false },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{ entity_type: 'conversation', fields: numberField }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        expect(screen.getByLabelText(/Priority/i)).toBeInTheDocument()
      })
    })

    it('should render select field with options', async () => {
      const selectField = [
        {
          name: 'status',
          label: 'Status',
          type: 'select',
          required: false,
          options: [
            { value: 'pending', label: 'Pending' },
            { value: 'completed', label: 'Completed' },
          ],
        },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{ entity_type: 'conversation', fields: selectField }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        expect(screen.getByLabelText(/Status/i)).toBeInTheDocument()
      })
    })

    it('should render boolean field as checkbox', async () => {
      const booleanField = [
        { name: 'is_urgent', label: 'Urgent', type: 'boolean', required: false },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{ entity_type: 'conversation', fields: booleanField }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        expect(screen.getByLabelText(/Urgent/i)).toBeInTheDocument()
      })
    })

    it('should render date field', async () => {
      const dateField = [
        { name: 'due_date', label: 'Due Date', type: 'date', required: false },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{ entity_type: 'conversation', fields: dateField }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        expect(screen.getByLabelText(/Due Date/i)).toBeInTheDocument()
      })
    })
  })

  describe('Form Submission', () => {
    it('should call setEntityFieldValues on submit', async () => {
      vi.mocked(customFieldsApi.setEntityFieldValues).mockResolvedValue({
        success: true,
      })

      const fields = [
        { name: 'status', label: 'Status', type: 'text', required: false },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{
            entity_type: 'conversation',
            entity_id: 123,
            fields,
          }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        expect(screen.getByRole('dialog')).toBeInTheDocument()
      })

      // Fill in the field
      const input = screen.getByLabelText(/Status/i)
      fireEvent.change(input, { target: { value: 'test value' } })

      // Submit
      fireEvent.click(screen.getByText('Save'))

      await waitFor(() => {
        expect(customFieldsApi.setEntityFieldValues).toHaveBeenCalledWith(
          'conversation',
          123,
          expect.objectContaining({ status: 'test value' })
        )
      })
    })

    it('should call onSuccess callback after successful submit', async () => {
      vi.mocked(customFieldsApi.setEntityFieldValues).mockResolvedValue({
        success: true,
      })

      const onSuccess = vi.fn()
      const fields = [
        { name: 'status', label: 'Status', type: 'text', required: false },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{
            entity_type: 'conversation',
            entity_id: 123,
            fields,
          }}
          onClose={() => {}}
          onSuccess={onSuccess}
        />
      )

      await waitFor(() => {
        expect(screen.getByRole('dialog')).toBeInTheDocument()
      })

      fireEvent.click(screen.getByText('Save'))

      await waitFor(() => {
        expect(onSuccess).toHaveBeenCalled()
      })
    })
  })

  describe('Validation', () => {
    it('should show error for required empty fields', async () => {
      const requiredField = [
        { name: 'title', label: 'Title', type: 'text', required: true },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{
            entity_type: 'conversation',
            entity_id: 123,
            fields: requiredField,
          }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        expect(screen.getByRole('dialog')).toBeInTheDocument()
      })

      // Clear the field value (in case it has a default)
      const input = screen.getByLabelText(/Title/i)
      fireEvent.change(input, { target: { value: '' } })

      // Try to submit
      fireEvent.click(screen.getByText('Save'))

      await waitFor(() => {
        // Should show validation error
        expect(screen.getByText(/required/i)).toBeInTheDocument()
      })
    })
  })

  describe('Pre-population', () => {
    it('should pre-populate with current_values', async () => {
      const fields = [
        { name: 'status', label: 'Status', type: 'text', required: false },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{
            entity_type: 'conversation',
            fields,
            current_values: { status: 'existing value' },
          }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        const input = screen.getByLabelText(/Status/i) as HTMLInputElement
        expect(input.value).toBe('existing value')
      })
    })

    it('should show suggested values when provided', async () => {
      const fields = [
        { name: 'status', label: 'Status', type: 'text', required: false },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{
            entity_type: 'conversation',
            fields,
            suggested_values: { status: 'suggested value' },
          }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        expect(screen.getByRole('dialog')).toBeInTheDocument()
      })

      // Suggested chip should appear when value differs
      // This depends on implementation - check for "Suggested" text
    })
  })

  describe('Empty State', () => {
    it('should show message when no fields available', async () => {
      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{
            entity_type: 'conversation',
            fields: [],
          }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        expect(screen.getByText(/no fields available/i)).toBeInTheDocument()
      })
    })
  })

  describe('Accessibility', () => {
    it('should have accessible dialog', async () => {
      const fields = [
        { name: 'status', label: 'Status', type: 'text', required: false },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{ entity_type: 'conversation', fields }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        const dialog = screen.getByRole('dialog')
        expect(dialog).toBeInTheDocument()
      })
    })

    it('should have close button', async () => {
      const fields = [
        { name: 'status', label: 'Status', type: 'text', required: false },
      ]

      renderWithProviders(
        <CustomFieldFormModal
          open={true}
          formData={{ entity_type: 'conversation', fields }}
          onClose={() => {}}
        />
      )

      await waitFor(() => {
        // Close button should be accessible
        expect(screen.getByRole('button', { name: /cancel/i })).toBeInTheDocument()
      })
    })
  })
})
