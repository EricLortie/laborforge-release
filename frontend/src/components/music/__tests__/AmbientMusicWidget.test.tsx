import React from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// Mock api.get so the gating query is observable & controllable.
const apiGetMock = vi.fn()
vi.mock('../../../api', () => ({
  api: {
    get: (...args: unknown[]) => apiGetMock(...args),
  },
}))

// Mock the heavyweight context — provide just the state shape the widget reads.
let mockContext = {
  session: null as { listener_count: number; scope: string; params: { mood: string; energy: number; tempo_bpm: number } } | null,
  isPlaying: false,
  isConnected: false,
  error: null as string | null,
  analyserNode: null as AnalyserNode | null,
  volume: 0.5,
  setVolume: vi.fn(),
  joinSession: vi.fn().mockResolvedValue(undefined),
  leaveSession: vi.fn(),
}
vi.mock('../../../contexts/AmbientMusicContext', () => ({
  useAmbientMusic: () => mockContext,
}))

// AudioVisualizer pulls in audio APIs we don't need here.
vi.mock('../../visualizer/AudioVisualizer', () => ({
  AudioVisualizer: () => null,
}))

import { AmbientMusicWidget } from '../AmbientMusicWidget'

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWidget(props?: Partial<React.ComponentProps<typeof AmbientMusicWidget>>) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  return render(
    <QueryClientProvider client={client}>
      <ThemeProvider theme={theme}>
        <AmbientMusicWidget scope="ecosystem" scopeId={42} {...props} />
      </ThemeProvider>
    </QueryClientProvider>,
  )
}

describe('AmbientMusicWidget gating', () => {
  beforeEach(() => {
    apiGetMock.mockReset()
    mockContext = {
      session: null,
      isPlaying: false,
      isConnected: false,
      error: null,
      analyserNode: null,
      volume: 0.5,
      setVolume: vi.fn(),
      joinSession: vi.fn().mockResolvedValue(undefined),
      leaveSession: vi.fn(),
    }
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('renders nothing while the provider-status query is loading', () => {
    // Pending forever — simulate in-flight network call.
    apiGetMock.mockReturnValue(new Promise(() => {}))
    const { container } = renderWidget()
    expect(container).toBeEmptyDOMElement()
  })

  it('renders nothing when the provider reports configured=false', async () => {
    apiGetMock.mockResolvedValue({ data: { configured: false, mock_mode: false } })
    const { container } = renderWidget()

    await waitFor(() => {
      // Query has resolved; widget still empty because provider isn't configured
      // and no active session exists.
      expect(container).toBeEmptyDOMElement()
    })
  })

  it('renders the widget when the provider reports configured=true', async () => {
    apiGetMock.mockResolvedValue({ data: { configured: true, mock_mode: false } })
    const { container } = renderWidget()

    await waitFor(() => {
      expect(container.querySelector('[data-game-component="card"]')).not.toBeNull()
    })
  })

  it('renders the widget in mock_mode (dev stacks without real credentials)', async () => {
    apiGetMock.mockResolvedValue({ data: { configured: false, mock_mode: true } })
    const { container } = renderWidget()

    await waitFor(() => {
      expect(container.querySelector('[data-game-component="card"]')).not.toBeNull()
    })
  })

  it('keeps the widget visible when an active session exists, even if provider is misreporting', async () => {
    apiGetMock.mockResolvedValue({ data: { configured: false, mock_mode: false } })
    mockContext.session = {
      listener_count: 3,
      scope: 'ecosystem',
      params: { mood: 'calm', energy: 0.4, tempo_bpm: 90 },
    }
    mockContext.isPlaying = true

    const { container } = renderWidget()

    await waitFor(() => {
      expect(container.querySelector('[data-game-component="card"]')).not.toBeNull()
    })
  })

  it('passes the ecosystem id through to /api/music/provider/status', async () => {
    apiGetMock.mockResolvedValue({ data: { configured: true } })
    renderWidget({ scopeId: 99 })

    await waitFor(() => {
      expect(apiGetMock).toHaveBeenCalledWith('/api/music/provider/status', {
        headers: { 'X-Ecosystem-ID': '99' },
      })
    })
  })
})
