import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, beforeEach } from 'vitest'

import { LiveViewportArtifact } from '../LiveViewportArtifact'
import type { Artifact } from '../../../types/artifacts'
import { resetViewportStore, useViewportStore } from '../../../stores/viewportStore'

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

const artifact = (session_id: string): Artifact => ({
  artifact_id: 'lv1',
  display_type: 'live_viewport',
  title: 'Live agent view',
  data: { session_id, source: 'browser' },
})

describe('LiveViewportArtifact', () => {
  beforeEach(() => resetViewportStore())

  it('shows the empty state before any frame arrives', () => {
    renderWithTheme(<LiveViewportArtifact artifact={artifact('s1')} />)
    expect(screen.getByTestId('live-viewport-empty')).toBeInTheDocument()
    expect(screen.queryByTestId('live-viewport-frame')).not.toBeInTheDocument()
  })

  it('renders the latest frame once one is ingested', () => {
    useViewportStore.getState().ingestEvent({
      type: 'viewport_frame',
      session_id: 's2',
      frame_ref: 'http://x/f.png',
      width: 800,
      height: 600,
    })
    renderWithTheme(<LiveViewportArtifact artifact={artifact('s2')} />)
    const img = screen.getByTestId('live-viewport-frame')
    expect(img).toBeInTheDocument()
    expect(img.getAttribute('src')).toBe('http://x/f.png')
  })

  it('reflects agent_state status and the latest action', () => {
    const sid = 's3'
    const ingest = useViewportStore.getState().ingestEvent
    ingest({ type: 'viewport_frame', session_id: sid, frame_ref: 'f' })
    ingest({ type: 'agent_state', session_id: sid, status: 'blocked', detail: 'captcha' })
    ingest({ type: 'agent_action', session_id: sid, action: 'click', target: 'Submit' })

    renderWithTheme(<LiveViewportArtifact artifact={artifact(sid)} />)
    expect(screen.getByTestId('live-viewport-status')).toHaveAttribute('data-status', 'blocked')
    expect(screen.getByTestId('live-viewport-action')).toHaveTextContent('click → Submit')
  })
})
