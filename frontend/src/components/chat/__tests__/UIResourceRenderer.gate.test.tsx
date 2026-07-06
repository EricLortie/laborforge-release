/**
 * Tests for UIResourceRenderer's resource-gate enforcement (the "agent's
 * ui_components allow-list" half of the May 2026 runtime enforcement).
 *
 * Verifies:
 *   - When the gate returns `true`, the renderer fetches and renders.
 *   - When the gate returns a string reason, the renderer:
 *       * skips the fetch entirely (no network)
 *       * shows a "UI resource not rendered" Alert with the reason
 *   - When the gate returns `false`, same as string-return but with a
 *     generic placeholder reason.
 *
 * Mocks @mcp-ui/client + mcpResourceClient at the module boundary so we
 * exercise the renderer's gate logic, not the upstream Remote-DOM
 * machinery.
 *
 * Run with: npm test
 */

import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'

// Stub the upstream @mcp-ui/client renderer so we don't pull in
// sandboxed-iframe + Worker setup during unit tests.
vi.mock('@mcp-ui/client', () => ({
  UIResourceRenderer: ({ resource }: any) => (
    <div data-testid="mcp-upstream-render">{resource?.text || 'no-content'}</div>
  ),
}))

// Stub the resource fetcher so we can assert it was/wasn't called.
const mockReadResource = vi.fn()
vi.mock('../../../services/mcpResourceClient', () => ({
  readResource: (...args: unknown[]) => mockReadResource(...args),
}))

import UIResourceRenderer from '../UIResourceRenderer'

beforeEach(() => {
  mockReadResource.mockReset()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('UIResourceRenderer — resource gate', () => {
  it('renders the resource when the gate returns true', async () => {
    mockReadResource.mockResolvedValueOnce({
      uri: 'ui://polygone-ui/simulation-surface',
      mimeType: 'text/html',
      text: '<div>hello</div>',
    })
    render(
      <UIResourceRenderer
        uiMeta={{ resourceUri: 'ui://polygone-ui/simulation-surface' }}
        resourceGate={() => true}
      />,
    )
    await waitFor(() =>
      expect(screen.getByTestId('mcp-upstream-render')).toBeInTheDocument(),
    )
    expect(mockReadResource).toHaveBeenCalledWith(
      'ui://polygone-ui/simulation-surface',
    )
  })

  it('skips fetch and shows a placeholder when the gate returns a string', async () => {
    render(
      <UIResourceRenderer
        uiMeta={{ resourceUri: 'ui://polygone-ui/blocked-component' }}
        resourceGate={() =>
          'UI resource not declared in agent ui_components: ui://polygone-ui/blocked-component'
        }
      />,
    )
    await waitFor(() =>
      expect(screen.getByText(/UI resource not rendered/i)).toBeInTheDocument(),
    )
    expect(
      screen.getByText(/UI resource not declared/i),
    ).toBeInTheDocument()
    expect(mockReadResource).not.toHaveBeenCalled()
  })

  it('skips fetch and shows a generic placeholder when the gate returns false', async () => {
    render(
      <UIResourceRenderer
        uiMeta={{ resourceUri: 'ui://polygone-ui/anything' }}
        resourceGate={() => false}
      />,
    )
    await waitFor(() =>
      expect(screen.getByText(/UI resource not rendered/i)).toBeInTheDocument(),
    )
    expect(mockReadResource).not.toHaveBeenCalled()
  })

  it('also gates inline content (synthetic ui://inline/content URI)', async () => {
    render(
      <UIResourceRenderer
        uiMeta={{
          content: { mimeType: 'text/html', text: '<p>inline</p>' },
        }}
        resourceGate={(uri) =>
          uri.includes('inline') ? 'Inline content blocked by agent policy' : true
        }
      />,
    )
    await waitFor(() =>
      expect(
        screen.getByText(/Inline content blocked by agent policy/i),
      ).toBeInTheDocument(),
    )
    expect(mockReadResource).not.toHaveBeenCalled()
  })

  it('renders nothing when uiMeta itself is null (no gate decision needed)', () => {
    const { container } = render(<UIResourceRenderer uiMeta={null} />)
    expect(container.firstChild).toBeNull()
    expect(mockReadResource).not.toHaveBeenCalled()
  })
})
