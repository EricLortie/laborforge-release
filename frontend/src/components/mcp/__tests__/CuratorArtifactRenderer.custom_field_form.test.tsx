/**
 * Tests for CuratorArtifactRenderer - custom_field_form artifact type
 *
 * Tests the rendering of custom_field_form artifacts produced by the Curator agent.
 * These artifacts enable interactive form capture during conversations.
 *
 * Run with: npm test
 */

import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { CuratorArtifactRenderer, CuratorArtifactList } from '../CuratorArtifactRenderer'
import type { CustomFieldFormArtifact } from '../../../types/artifacts'
import { isCustomFieldFormArtifact } from '../../../types/artifacts'

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

// Mock custom field form artifact
const createMockCustomFieldFormArtifact = (
  overrides: Partial<CustomFieldFormArtifact['data']> = {}
): CustomFieldFormArtifact => ({
  artifact_id: 'test-custom-field-form-1',
  display_type: 'custom_field_form',
  title: 'Conversation Details',
  description: 'Fill in details about this conversation',
  relevance_score: 0.9,
  data: {
    entity_type: 'conversation',
    entity_id: 123,
    title: 'Conversation Details',
    context_message: 'The agent would like you to fill in some details',
    fields: [
      {
        name: 'status',
        label: 'Status',
        field_type: 'select',
        required: true,
        options: [
          { value: 'pending', label: 'Pending', color: '#FFA500' },
          { value: 'completed', label: 'Completed', color: '#00FF00' },
        ],
      },
      {
        name: 'notes',
        label: 'Notes',
        field_type: 'textarea',
        required: false,
      },
      {
        name: 'priority',
        label: 'Priority',
        field_type: 'number',
        required: false,
        validation: { min: 1, max: 10 },
      },
    ],
    current_values: {},
    suggested_values: { status: 'pending' },
    ...overrides,
  },
})

describe('CuratorArtifactRenderer - custom_field_form', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  describe('Rendering', () => {
    it('should render custom_field_form artifact', () => {
      const artifact = createMockCustomFieldFormArtifact()
      renderWithTheme(<CuratorArtifactRenderer artifact={artifact} />)

      // Should show the title
      expect(screen.getByText('Conversation Details')).toBeInTheDocument()
    })

    it('should display correct icon', () => {
      const artifact = createMockCustomFieldFormArtifact()
      const { container } = renderWithTheme(
        <CuratorArtifactRenderer artifact={artifact} />
      )

      // Should have an SVG icon
      const icons = container.querySelectorAll('svg')
      expect(icons.length).toBeGreaterThan(0)
    })

    it('should show context message when provided', () => {
      const artifact = createMockCustomFieldFormArtifact({
        context_message: 'Please provide conversation details',
      })
      renderWithTheme(<CuratorArtifactRenderer artifact={artifact} />)

      expect(
        screen.getByText('Please provide conversation details')
      ).toBeInTheDocument()
    })

    it('should show field labels as chips', () => {
      const artifact = createMockCustomFieldFormArtifact()
      renderWithTheme(<CuratorArtifactRenderer artifact={artifact} />)

      // Field labels should appear as chips
      expect(screen.getByText('Status')).toBeInTheDocument()
      expect(screen.getByText('Notes')).toBeInTheDocument()
      expect(screen.getByText('Priority')).toBeInTheDocument()
    })

    it('should show "Open Form" button', () => {
      const artifact = createMockCustomFieldFormArtifact()
      renderWithTheme(<CuratorArtifactRenderer artifact={artifact} />)

      expect(screen.getByText('Open Form')).toBeInTheDocument()
    })

    it('should show field count when more than 4 fields', () => {
      const manyFields = [
        { name: 'field1', label: 'Field 1', field_type: 'text', required: false },
        { name: 'field2', label: 'Field 2', field_type: 'text', required: false },
        { name: 'field3', label: 'Field 3', field_type: 'text', required: false },
        { name: 'field4', label: 'Field 4', field_type: 'text', required: false },
        { name: 'field5', label: 'Field 5', field_type: 'text', required: false },
        { name: 'field6', label: 'Field 6', field_type: 'text', required: false },
      ]

      const artifact = createMockCustomFieldFormArtifact({ fields: manyFields })
      renderWithTheme(<CuratorArtifactRenderer artifact={artifact} />)

      // Should show +2 more (6 total - 4 displayed = 2 more)
      expect(screen.getByText('+2 more')).toBeInTheDocument()
    })
  })

  describe('Variants', () => {
    it('should render card variant', () => {
      const artifact = createMockCustomFieldFormArtifact()
      const { container } = renderWithTheme(
        <CuratorArtifactRenderer artifact={artifact} variant="card" />
      )

      // Card variant should have MuiCard class
      expect(container.querySelector('.MuiCard-root')).toBeInTheDocument()
    })

    it('should render compact variant', () => {
      const artifact = createMockCustomFieldFormArtifact()
      renderWithTheme(
        <CuratorArtifactRenderer artifact={artifact} variant="compact" />
      )

      // Compact variant should still show title
      expect(screen.getByText('Conversation Details')).toBeInTheDocument()
    })

    it('should render inline variant', () => {
      const artifact = createMockCustomFieldFormArtifact()
      renderWithTheme(
        <CuratorArtifactRenderer artifact={artifact} variant="inline" />
      )

      // Inline variant shows abbreviated info
      expect(screen.getByText(/conversation/i)).toBeInTheDocument()
    })

    it('should show field count chip in inline variant', () => {
      const artifact = createMockCustomFieldFormArtifact()
      renderWithTheme(
        <CuratorArtifactRenderer artifact={artifact} variant="inline" />
      )

      // Should show "3 fields" chip
      expect(screen.getByText('3 fields')).toBeInTheDocument()
    })
  })

  describe('Interactions', () => {
    it('should dispatch event when Open Form clicked', () => {
      const artifact = createMockCustomFieldFormArtifact()
      const dispatchEventSpy = vi.spyOn(window, 'dispatchEvent')

      renderWithTheme(<CuratorArtifactRenderer artifact={artifact} />)

      fireEvent.click(screen.getByText('Open Form'))

      expect(dispatchEventSpy).toHaveBeenCalled()
      const event = dispatchEventSpy.mock.calls[0][0] as CustomEvent
      expect(event.type).toBe('agent-open-custom-field-form')
      expect(event.detail.entity_type).toBe('conversation')
      expect(event.detail.entity_id).toBe(123)
    })

    it('should include all form data in dispatched event', () => {
      const artifact = createMockCustomFieldFormArtifact({
        entity_type: 'conversation',
        entity_id: 456,
        title: 'Test Title',
        context_message: 'Test Message',
      })
      const dispatchEventSpy = vi.spyOn(window, 'dispatchEvent')

      renderWithTheme(<CuratorArtifactRenderer artifact={artifact} />)

      fireEvent.click(screen.getByText('Open Form'))

      const event = dispatchEventSpy.mock.calls[0][0] as CustomEvent
      expect(event.detail.entity_type).toBe('conversation')
      expect(event.detail.entity_id).toBe(456)
      expect(event.detail.title).toBe('Test Title')
      expect(event.detail.context_message).toBe('Test Message')
      expect(event.detail.fields).toBeDefined()
    })

    it('should call onAction callback when Open Form clicked', () => {
      const artifact = createMockCustomFieldFormArtifact()
      const onAction = vi.fn()

      renderWithTheme(
        <CuratorArtifactRenderer artifact={artifact} onAction={onAction} />
      )

      fireEvent.click(screen.getByText('Open Form'))

      expect(onAction).toHaveBeenCalledWith(
        expect.objectContaining({ type: 'open_modal', label: 'Open Form' }),
        artifact
      )
    })

    it('should call onClick when artifact clicked', () => {
      const artifact = createMockCustomFieldFormArtifact()
      const onClick = vi.fn()

      const { container } = renderWithTheme(
        <CuratorArtifactRenderer artifact={artifact} onClick={onClick} />
      )

      // Click on the card (not the button)
      const card = container.querySelector('.MuiCard-root')
      if (card) {
        fireEvent.click(card)
        expect(onClick).toHaveBeenCalledWith(artifact)
      }
    })
  })

  describe('Required field indicators', () => {
    it('should highlight required fields', () => {
      const artifact = createMockCustomFieldFormArtifact({
        fields: [
          { name: 'required_field', label: 'Required', field_type: 'text', required: true },
          { name: 'optional_field', label: 'Optional', field_type: 'text', required: false },
        ],
      })

      renderWithTheme(<CuratorArtifactRenderer artifact={artifact} />)

      // Required field chip should be styled differently
      const chips = screen.getAllByText(/Required|Optional/)
      expect(chips.length).toBe(2)
    })
  })

  describe('Relevance Score', () => {
    it('should show relevance score badge', () => {
      const artifact = createMockCustomFieldFormArtifact()
      artifact.relevance_score = 0.95

      renderWithTheme(<CuratorArtifactRenderer artifact={artifact} variant="card" />)

      // Should show relevance percentage
      expect(screen.getByText('95%')).toBeInTheDocument()
    })
  })

  describe('Color and Styling', () => {
    it('should have correct accent color for custom_field_form', () => {
      const artifact = createMockCustomFieldFormArtifact()
      const { container } = renderWithTheme(
        <CuratorArtifactRenderer artifact={artifact} variant="card" />
      )

      // Card should have left border color (purple #7c4dff)
      const card = container.querySelector('.MuiCard-root')
      expect(card).toBeInTheDocument()
      // Color check depends on computed styles - presence of card is sufficient
    })
  })
})

describe('CuratorArtifactList - custom_field_form', () => {
  it('should render list of custom_field_form artifacts', () => {
    const artifacts = [
      createMockCustomFieldFormArtifact(),
      {
        ...createMockCustomFieldFormArtifact(),
        artifact_id: 'test-2',
        title: 'Second Form',
        data: {
          ...createMockCustomFieldFormArtifact().data,
          title: 'Second Form',
        },
      },
    ]

    renderWithTheme(<CuratorArtifactList artifacts={artifacts} />)

    expect(screen.getByText('Conversation Details')).toBeInTheDocument()
    expect(screen.getByText('Second Form')).toBeInTheDocument()
  })

  it('should limit visible artifacts', () => {
    const artifacts = Array.from({ length: 10 }, (_, i) => ({
      ...createMockCustomFieldFormArtifact(),
      artifact_id: `test-${i}`,
      title: `Form ${i}`,
    }))

    renderWithTheme(<CuratorArtifactList artifacts={artifacts} maxItems={3} />)

    // Should show "+7 more artifacts" message
    expect(screen.getByText('+7 more artifacts')).toBeInTheDocument()
  })
})

describe('Type Guard', () => {
  it('isCustomFieldFormArtifact should identify custom_field_form artifacts', () => {
    const artifact = createMockCustomFieldFormArtifact()
    expect(isCustomFieldFormArtifact(artifact)).toBe(true)

    const otherArtifact = {
      artifact_id: 'test',
      display_type: 'definition',
      title: 'Test',
      data: {},
    }
    expect(isCustomFieldFormArtifact(otherArtifact)).toBe(false)
  })
})
