import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameVoiceModeView } from '../GameVoiceModeView'

/**
 * Podcast layout renders dual-channel visualizers with the agent on top and
 * the user microphone on the bottom. These tests pin the structural contract
 * the container relies on.
 */

// AudioVisualizer hits Web Audio APIs not available in jsdom — stub it so the
// render is still meaningful for the rest of the layout.
vi.mock('../../visualizer/AudioVisualizer', () => ({
  AudioVisualizer: ({ config }: any) => (
    <div data-testid="audio-visualizer" data-type={config?.type} />
  ),
}))

const theme = createTheme({ palette: { mode: 'dark' } })

function renderView(props: Partial<React.ComponentProps<typeof GameVoiceModeView>> = {}) {
  return render(
    <ThemeProvider theme={theme}>
      <GameVoiceModeView
        state="ready"
        interactionMode="push-to-talk"
        audioLevel={0}
        agentName="Test Agent"
        onStartRecording={vi.fn()}
        onStopRecording={vi.fn()}
        onDisconnect={vi.fn()}
        onSwitchToText={vi.fn()}
        layout="podcast"
        {...props}
      />
    </ThemeProvider>,
  )
}

describe('GameVoiceModeView podcast layout', () => {
  it('renders agent and user channels', () => {
    renderView()
    expect(screen.getByLabelText(/Podcast voice chat with Test Agent/i)).toBeInTheDocument()
    expect(screen.getByText('Agent')).toBeInTheDocument()
    expect(screen.getByText('You')).toBeInTheDocument()
  })

  it('renders two visualizers (agent bars + user waveform)', () => {
    renderView()
    const visualizers = screen.getAllByTestId('audio-visualizer')
    expect(visualizers.length).toBe(2)
    expect(visualizers[0].getAttribute('data-type')).toBe('bars')
    expect(visualizers[1].getAttribute('data-type')).toBe('waveform')
  })

  it('shows agent transcript when agent is speaking', () => {
    renderView({ state: 'speaking', currentResponse: 'I am responding now.' })
    expect(screen.getByText(/I am responding now/)).toBeInTheDocument()
  })

  it('exposes settings button when onOpenSettings is provided', () => {
    const onOpen = vi.fn()
    renderView({ onOpenSettings: onOpen })
    expect(screen.getByLabelText(/Voice settings/i)).toBeInTheDocument()
  })

  it('falls back to standard layout when layout prop is "standard"', () => {
    renderView({ layout: 'standard' })
    // Standard layout has neither "Agent" nor "You" labels — it has the state
    // text instead, e.g. "Ready" / sublabel "Hold Space to speak".
    expect(screen.queryByText('Agent')).not.toBeInTheDocument()
    expect(screen.getByText('Ready')).toBeInTheDocument()
  })
})
