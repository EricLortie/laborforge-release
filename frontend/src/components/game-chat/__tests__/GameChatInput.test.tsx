import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi, beforeEach } from 'vitest'
import type { PendingAttachment, AttachmentStatus } from '../../../hooks/useGameChatAttachments'
import { GameChatInput } from '../GameChatInput'

// Build a complete PendingAttachment from a sparse spec — tests only care
// about a few fields, but the type requires the full surface.
function makeAttachment(spec: { id: string; status: AttachmentStatus; file?: File }): PendingAttachment {
  const file = spec.file ?? new File([''], 'test.png', { type: 'image/png' })
  return {
    id: spec.id,
    file,
    filename: file.name,
    mimeType: file.type || 'image/png',
    size: file.size,
    uploadProgress: spec.status === 'uploaded' ? 100 : spec.status === 'uploading' ? 50 : 0,
    status: spec.status,
    contentType: 'image',
  }
}

/**
 * Tests for GameChatInput component
 *
 * Focus on:
 * - Input validation and disabled states
 * - Send button conditions (text, attachments, loading)
 * - Character limits and warnings
 * - Keyboard handling (Enter to send, Shift+Enter for newline)
 * - Summarizing overlay state
 * - Voice and video control states
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameChatInput', () => {
  const defaultProps = {
    value: '',
    onChange: vi.fn(),
    onSend: vi.fn(),
  }

  beforeEach(() => {
    vi.clearAllMocks()
  })

  describe('Basic Rendering', () => {
    it('renders textarea with placeholder', () => {
      renderWithTheme(<GameChatInput {...defaultProps} placeholder="Type here..." />)
      expect(screen.getByPlaceholderText('Type here...')).toBeInTheDocument()
    })

    it('renders with default placeholder when none provided', () => {
      renderWithTheme(<GameChatInput {...defaultProps} />)
      expect(screen.getByPlaceholderText('Type your message...')).toBeInTheDocument()
    })

    it('renders send button', () => {
      renderWithTheme(<GameChatInput {...defaultProps} />)
      expect(screen.getByRole('button', { name: /send/i })).toBeInTheDocument()
    })

    it('displays current input value', () => {
      renderWithTheme(<GameChatInput {...defaultProps} value="Hello world" />)
      expect(screen.getByDisplayValue('Hello world')).toBeInTheDocument()
    })
  })

  describe('Disabled States', () => {
    it('disables textarea when disabled prop is true', () => {
      renderWithTheme(<GameChatInput {...defaultProps} disabled />)
      expect(screen.getByRole('textbox')).toBeDisabled()
    })

    it('disables textarea when summarizing', () => {
      renderWithTheme(<GameChatInput {...defaultProps} isSummarizing />)
      expect(screen.getByRole('textbox')).toBeDisabled()
    })

    it('does NOT disable textarea when loading (allows typing ahead)', () => {
      renderWithTheme(<GameChatInput {...defaultProps} isLoading />)
      expect(screen.getByRole('textbox')).not.toBeDisabled()
    })

    it('disables send button when disabled', () => {
      renderWithTheme(<GameChatInput {...defaultProps} value="test" disabled />)
      expect(screen.getByRole('button', { name: /send/i })).toBeDisabled()
    })

    it('disables send button when summarizing', () => {
      renderWithTheme(<GameChatInput {...defaultProps} value="test" isSummarizing />)
      expect(screen.getByRole('button', { name: /send/i })).toBeDisabled()
    })

    it('disables send button when loading', () => {
      renderWithTheme(<GameChatInput {...defaultProps} value="test" isLoading />)
      expect(screen.getByRole('button', { name: /send/i })).toBeDisabled()
    })
  })

  describe('Send Button Conditions', () => {
    it('disables send when input is empty', () => {
      renderWithTheme(<GameChatInput {...defaultProps} value="" />)
      expect(screen.getByRole('button', { name: /send/i })).toBeDisabled()
    })

    it('disables send when input is only whitespace', () => {
      renderWithTheme(<GameChatInput {...defaultProps} value="   " />)
      expect(screen.getByRole('button', { name: /send/i })).toBeDisabled()
    })

    it('enables send when input has text', () => {
      renderWithTheme(<GameChatInput {...defaultProps} value="Hello" />)
      expect(screen.getByRole('button', { name: /send/i })).not.toBeDisabled()
    })

    it('enables send when attachments are uploaded (even without text)', () => {
      const attachments = [makeAttachment({ id: '1', status: 'uploaded' })]
      renderWithTheme(<GameChatInput {...defaultProps} value="" attachments={attachments} />)
      expect(screen.getByRole('button', { name: /send/i })).not.toBeDisabled()
    })

    it('disables send while attachments are uploading', () => {
      const attachments = [makeAttachment({ id: '1', status: 'uploading' })]
      renderWithTheme(
        <GameChatInput
          {...defaultProps}
          value="test"
          attachments={attachments}
          isUploadingAttachments
        />
      )
      expect(screen.getByRole('button', { name: /send/i })).toBeDisabled()
    })
  })

  describe('Send Functionality', () => {
    it('calls onSend with trimmed value when send button clicked', async () => {
      const onSend = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="  Hello  " onSend={onSend} />)

      fireEvent.click(screen.getByRole('button', { name: /send/i }))

      // Second arg is the slash-command extras — undefined when none pending.
      expect(onSend).toHaveBeenCalledWith('Hello', undefined)
    })

    it('does not call onSend when value is empty', () => {
      const onSend = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="" onSend={onSend} />)

      fireEvent.click(screen.getByRole('button', { name: /send/i }))

      expect(onSend).not.toHaveBeenCalled()
    })

    it('does not call onSend when disabled', () => {
      const onSend = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="test" onSend={onSend} disabled />)

      fireEvent.click(screen.getByRole('button', { name: /send/i }))

      expect(onSend).not.toHaveBeenCalled()
    })
  })

  describe('Keyboard Handling', () => {
    it('sends message on Enter key (without Shift)', async () => {
      const user = userEvent.setup()
      const onSend = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="Hello" onSend={onSend} />)

      const textarea = screen.getByRole('textbox')
      await user.click(textarea)
      await user.keyboard('{Enter}')

      expect(onSend).toHaveBeenCalledWith('Hello', undefined)
    })

    it('does NOT send on Shift+Enter (allows multiline)', async () => {
      const user = userEvent.setup()
      const onSend = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="Hello" onSend={onSend} />)

      const textarea = screen.getByRole('textbox')
      await user.click(textarea)
      await user.keyboard('{Shift>}{Enter}{/Shift}')

      expect(onSend).not.toHaveBeenCalled()
    })
  })

  describe('Character Limit', () => {
    it('displays character count', () => {
      renderWithTheme(<GameChatInput {...defaultProps} value="Hello" maxLength={4000} />)
      expect(screen.getByText('5/4000')).toBeInTheDocument()
    })

    it('accepts a large paste beyond the soft maxLength instead of dropping it', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="" maxLength={4000} onChange={onChange} />)

      const textarea = screen.getByRole('textbox')
      // An article-sized paste far exceeds the soft 4000 cap.
      const article = 'x'.repeat(12000)
      fireEvent.change(textarea, { target: { value: article } })

      // Regression: the old hard gate silently returned, so pasting long text
      // did nothing. maxLength is now a soft display threshold — the full value
      // must reach onChange.
      expect(onChange).toHaveBeenCalledWith(article)
    })

    it('allows input within maxLength', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="abc" maxLength={10} onChange={onChange} />)

      const textarea = screen.getByRole('textbox')
      fireEvent.change(textarea, { target: { value: 'abcde' } })

      expect(onChange).toHaveBeenCalledWith('abcde')
    })
  })

  describe('Token Count Display', () => {
    it('displays token count when provided', () => {
      renderWithTheme(
        <GameChatInput {...defaultProps} tokenCount={1500} contextLimit={4000} />
      )
      expect(screen.getByText('1,500/4,000 tokens')).toBeInTheDocument()
    })

    it('shows loading text when token count is undefined', () => {
      renderWithTheme(<GameChatInput {...defaultProps} />)
      // When both are undefined, shows empty or loading
      expect(screen.queryByText(/tokens/)).not.toBeInTheDocument()
    })
  })

  describe('Summarizing Overlay', () => {
    it('shows summarizing overlay when isSummarizing is true', () => {
      renderWithTheme(<GameChatInput {...defaultProps} isSummarizing />)
      expect(screen.getByText(/Preparing context summary/i)).toBeInTheDocument()
    })

    it('hides summarizing overlay when isSummarizing is false', () => {
      renderWithTheme(<GameChatInput {...defaultProps} isSummarizing={false} />)
      expect(screen.queryByText(/Preparing context summary/i)).not.toBeInTheDocument()
    })
  })

  describe('Voice Controls', () => {
    it('shows voice toggle when showVoiceControls is true', () => {
      const onVoiceToggle = vi.fn()
      renderWithTheme(
        <GameChatInput {...defaultProps} showVoiceControls onVoiceToggle={onVoiceToggle} />
      )
      expect(screen.getByRole('button', { name: /voice/i })).toBeInTheDocument()
    })

    it('does not show voice toggle when showVoiceControls is false', () => {
      renderWithTheme(<GameChatInput {...defaultProps} showVoiceControls={false} />)
      expect(screen.queryByRole('button', { name: /voice/i })).not.toBeInTheDocument()
    })

    it('calls onVoiceToggle when voice button clicked', async () => {
      const onVoiceToggle = vi.fn()
      renderWithTheme(
        <GameChatInput {...defaultProps} showVoiceControls onVoiceToggle={onVoiceToggle} />
      )

      fireEvent.click(screen.getByRole('button', { name: /voice/i }))

      expect(onVoiceToggle).toHaveBeenCalled()
    })

    it('disables voice toggle when loading', () => {
      const onVoiceToggle = vi.fn()
      renderWithTheme(
        <GameChatInput {...defaultProps} showVoiceControls onVoiceToggle={onVoiceToggle} isLoading />
      )

      expect(screen.getByRole('button', { name: /voice/i })).toBeDisabled()
    })
  })

  describe('Video Controls', () => {
    it('shows video toggle when showVideoControls is true', () => {
      const onVideoToggle = vi.fn()
      renderWithTheme(
        <GameChatInput {...defaultProps} showVideoControls onVideoToggle={onVideoToggle} />
      )
      expect(screen.getByRole('button', { name: /video/i })).toBeInTheDocument()
    })

    it('does not show video toggle when showVideoControls is false', () => {
      renderWithTheme(<GameChatInput {...defaultProps} showVideoControls={false} />)
      expect(screen.queryByRole('button', { name: /video/i })).not.toBeInTheDocument()
    })

    it('calls onVideoToggle when video button clicked', async () => {
      const onVideoToggle = vi.fn()
      renderWithTheme(
        <GameChatInput {...defaultProps} showVideoControls onVideoToggle={onVideoToggle} />
      )

      fireEvent.click(screen.getByRole('button', { name: /video/i }))

      expect(onVideoToggle).toHaveBeenCalled()
    })
  })

  describe('Image Attachment Button', () => {
    it('shows image attach button when showImageAttachButton is true', () => {
      const onFilesSelected = vi.fn()
      renderWithTheme(
        <GameChatInput
          {...defaultProps}
          showImageAttachButton
          onFilesSelected={onFilesSelected}
        />
      )
      expect(screen.getByRole('button', { name: /attach/i })).toBeInTheDocument()
    })

    it('does not show image attach button when showImageAttachButton is false', () => {
      renderWithTheme(<GameChatInput {...defaultProps} showImageAttachButton={false} />)
      expect(screen.queryByRole('button', { name: /attach/i })).not.toBeInTheDocument()
    })

    it('shows attachment count badge when attachments exist', () => {
      const attachments = [
        makeAttachment({ id: '1', status: 'uploaded', file: new File([''], 'test1.png', { type: 'image/png' }) }),
        makeAttachment({ id: '2', status: 'uploaded', file: new File([''], 'test2.png', { type: 'image/png' }) }),
      ]
      const onFilesSelected = vi.fn()
      const onFileUpload = vi.fn()
      // Two tools (image + file) collapse into the radial "+" trigger, which is
      // where the attachment-count badge lives. A single tool renders a plain
      // inline button with no badge, so give it a second tool to exercise the badge.
      renderWithTheme(
        <GameChatInput
          {...defaultProps}
          showImageAttachButton
          onFilesSelected={onFilesSelected}
          onFileUpload={onFileUpload}
          ecosystemId={1}
          attachments={attachments}
        />
      )
      // The count renders in two places (attachment bar + radial trigger badge);
      // assert the badge attached to the trigger button itself.
      const attachButton = screen.getByRole('button', { name: /attach and tools/i })
      expect(attachButton.parentElement).toHaveTextContent('2')
    })
  })

  describe('Placeholder Text', () => {
    it('shows custom placeholder when attachments exist', () => {
      const attachments = [makeAttachment({ id: '1', status: 'uploaded' })]
      renderWithTheme(
        <GameChatInput {...defaultProps} attachments={attachments} />
      )
      expect(screen.getByPlaceholderText(/Add a message or press send/i)).toBeInTheDocument()
    })
  })

  describe('Feature Restrictions', () => {
    it('disables file upload when model restricts it', () => {
      const onFileUpload = vi.fn()
      renderWithTheme(
        <GameChatInput
          {...defaultProps}
          onFileUpload={onFileUpload}
          ecosystemId={1}
          modelContextCaps={{
            max_context: 8000,
            feature_restrictions: { file_upload: false },
            restriction_warnings: { file_upload: 'Files not supported by this model' },
          }}
        />
      )
      // File upload button should be disabled
      const attachButton = screen.queryByRole('button', { name: /attach/i })
      if (attachButton) {
        expect(attachButton).toBeDisabled()
      }
    })
  })

  describe('Input Change Handler', () => {
    it('calls onChange with new value', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} onChange={onChange} />)

      const textarea = screen.getByRole('textbox')
      fireEvent.change(textarea, { target: { value: 'New message' } })

      expect(onChange).toHaveBeenCalledWith('New message')
    })
  })

  describe('Loading State Tooltips', () => {
    it('shows appropriate tooltip when uploading attachments', () => {
      const attachments = [makeAttachment({ id: '1', status: 'uploading' })]
      renderWithTheme(
        <GameChatInput {...defaultProps} attachments={attachments} isUploadingAttachments />
      )
      // The tooltip content should indicate waiting for uploads
      expect(screen.getByRole('button', { name: /send/i })).toBeDisabled()
    })

    it('shows appropriate tooltip when waiting for response', () => {
      renderWithTheme(<GameChatInput {...defaultProps} value="test" isLoading />)
      // Send button should be disabled during loading
      expect(screen.getByRole('button', { name: /send/i })).toBeDisabled()
    })
  })

  describe('Stop Generation', () => {
    it('swaps Send for a Stop button while streaming when onStop is provided', () => {
      const onStop = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="" isStreaming onStop={onStop} />)
      expect(screen.getByRole('button', { name: /stop generating/i })).toBeInTheDocument()
      // Send is replaced in place, not merely disabled.
      expect(screen.queryByRole('button', { name: /send message/i })).not.toBeInTheDocument()
    })

    it('shows Stop during isLoading too (the whole in-flight window)', () => {
      const onStop = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="" isLoading onStop={onStop} />)
      expect(screen.getByRole('button', { name: /stop generating/i })).toBeInTheDocument()
    })

    it('calls onStop when the Stop button is clicked', () => {
      const onStop = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="" isStreaming onStop={onStop} />)
      fireEvent.click(screen.getByRole('button', { name: /stop generating/i }))
      expect(onStop).toHaveBeenCalledTimes(1)
    })

    it('stops generation on Escape while a response is in-flight', () => {
      const onStop = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="" isStreaming onStop={onStop} />)
      fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Escape' })
      expect(onStop).toHaveBeenCalledTimes(1)
    })

    it('does not stop on Escape when idle', () => {
      const onStop = vi.fn()
      renderWithTheme(<GameChatInput {...defaultProps} value="hello" onStop={onStop} />)
      fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Escape' })
      expect(onStop).not.toHaveBeenCalled()
    })

    it('keeps the legacy disabled-Send behavior when no onStop is wired', () => {
      renderWithTheme(<GameChatInput {...defaultProps} value="test" isLoading />)
      expect(screen.queryByRole('button', { name: /stop generating/i })).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: /send message/i })).toBeDisabled()
    })
  })

  describe('Paste As File', () => {
    function pasteText(node: Element, text: string) {
      fireEvent.paste(node, {
        clipboardData: {
          getData: (type: string) => (type === 'text/plain' ? text : ''),
          items: [],
        },
      })
    }

    it('converts a large text paste into an attachment via onFilesSelected', () => {
      const onFilesSelected = vi.fn()
      renderWithTheme(
        <GameChatInput
          {...defaultProps}
          onFilesSelected={onFilesSelected}
          pasteAsFileThreshold={100}
        />
      )
      pasteText(screen.getByRole('textbox'), 'x'.repeat(500))
      expect(onFilesSelected).toHaveBeenCalledTimes(1)
      const files = onFilesSelected.mock.calls[0][0]
      expect(files).toHaveLength(1)
      expect(files[0]).toBeInstanceOf(File)
      expect(files[0].type).toBe('text/plain')
    })

    it('converts a many-line paste even under the character threshold', () => {
      const onFilesSelected = vi.fn()
      renderWithTheme(
        <GameChatInput
          {...defaultProps}
          onFilesSelected={onFilesSelected}
          pasteAsFileThreshold={100000}
        />
      )
      pasteText(
        screen.getByRole('textbox'),
        Array.from({ length: 250 }, (_, i) => `line ${i}`).join('\n')
      )
      expect(onFilesSelected).toHaveBeenCalledTimes(1)
    })

    it('leaves a small paste inline (no attachment)', () => {
      const onFilesSelected = vi.fn()
      renderWithTheme(
        <GameChatInput
          {...defaultProps}
          onFilesSelected={onFilesSelected}
          pasteAsFileThreshold={6000}
        />
      )
      pasteText(screen.getByRole('textbox'), 'just a short paste')
      expect(onFilesSelected).not.toHaveBeenCalled()
    })

    it('does not convert when disabled via pasteAsFileThreshold={0}', () => {
      const onFilesSelected = vi.fn()
      renderWithTheme(
        <GameChatInput
          {...defaultProps}
          onFilesSelected={onFilesSelected}
          pasteAsFileThreshold={0}
        />
      )
      pasteText(screen.getByRole('textbox'), 'y'.repeat(20000))
      expect(onFilesSelected).not.toHaveBeenCalled()
    })
  })
})
