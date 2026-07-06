import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { ArtifactRenderer } from '../ArtifactRenderer'

// Proves the chat artifact pipeline renders the LLM queue-status card: the
// status_brief case was missing from the renderer switch (fell through to
// UnknownArtifact). This pins that status_brief routes to the StatusBrief
// renderer and shows its summary.
describe('ArtifactRenderer — status_brief', () => {
  it('renders a status_brief artifact inline (not UnknownArtifact)', () => {
    const artifact: any = {
      id: 'llm-queue-status',
      artifact_id: 'llm-queue-status',
      display_type: 'status_brief',
      title: 'Model availability',
      data: {
        scope: 'platform',
        scope_label: 'Model queue',
        status: 'warn',
        summary: 'Waiting for an open model slot.',
        awareness_label: 'live',
        key_metrics: [
          { label: 'Active', value: '1/1', tone: 'warning' },
          { label: 'Queued', value: 2, tone: 'warning' },
        ],
      },
    }
    render(<ArtifactRenderer artifacts={[artifact]} />)
    expect(screen.getByText(/Waiting for an open model slot/)).toBeTruthy()
    expect(screen.queryByText(/Unknown artifact/i)).toBeNull()
  })
})
