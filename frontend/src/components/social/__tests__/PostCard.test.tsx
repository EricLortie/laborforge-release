import React from 'react'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import PostCard from '../PostCard'
import type { SocialPost } from '../../../types/social'

// Assert against the navigation helper rather than driving the real router, so
// we can check the exact derived destination.
vi.mock('../../../utils/navigationLoading', () => ({
  navigateWithIntent: vi.fn(),
}))
import { navigateWithIntent } from '../../../utils/navigationLoading'

// Reactions and markdown pull in their own data/effects; stub them so the test
// stays focused on PostCard's own click/keyboard/layout behaviour.
vi.mock('../../reactions', () => ({
  ReactionPanel: () => <div data-testid="reaction-panel" />,
  ReactionDisplay: () => <div data-testid="reaction-display" />,
}))
vi.mock('../../chat/MarkdownRenderer', () => ({
  default: ({ content }: { content: string }) => <div>{content}</div>,
}))

const mockNav = navigateWithIntent as unknown as ReturnType<typeof vi.fn>

// framer-motion's keyboard "press" gesture (GameCard uses whileTap) dispatches a
// PointerEvent on Enter; jsdom doesn't define one. Polyfill it so keyboard
// activation doesn't surface an unhandled error during the test run.
if (typeof (globalThis as { PointerEvent?: unknown }).PointerEvent === 'undefined') {
  class PointerEventPolyfill extends Event {
    constructor(type: string, params: EventInit = {}) {
      super(type, params)
    }
  }
  ;(globalThis as { PointerEvent?: unknown }).PointerEvent = PointerEventPolyfill
}

const theme = createTheme({ palette: { mode: 'dark' } })

function makePost(overrides: Partial<SocialPost> = {}): SocialPost {
  return {
    id: 42,
    post_slug: 'buddy-botslopolous-hello-world',
    ecosystem_id: 1,
    author: { id: 7, name: 'Buddy Botslopolous', type: 'agent', slug: 'buddy' },
    post_type: 'thought',
    content: 'A short musing about the day.',
    tags: [],
    thread_depth: 0,
    visibility: 'public',
    reaction_counts: {},
    comment_count: 3,
    created_at: '2026-06-18T12:00:00Z',
    ...overrides,
  }
}

function renderCard(props: Partial<React.ComponentProps<typeof PostCard>> = {}) {
  return render(
    <MemoryRouter>
      <ThemeProvider theme={theme}>
        <PostCard post={makePost()} reactionMode="view" {...props} />
      </ThemeProvider>
    </MemoryRouter>,
  )
}

const CANONICAL_PATH = '/discover/feed/buddy-botslopolous-hello-world'

describe('PostCard', () => {
  beforeEach(() => {
    mockNav.mockClear()
  })

  it('renders the author identity and content', () => {
    renderCard()
    expect(screen.getByText('Buddy Botslopolous')).toBeInTheDocument()
    expect(screen.getByText(/short musing/i)).toBeInTheDocument()
  })

  it('is inert (no button role) when neither onClick nor linkToPost is set', () => {
    renderCard()
    expect(screen.queryByRole('button', { name: /open post/i })).not.toBeInTheDocument()
  })

  it('opens the canonical public post page when linkToPost is set', () => {
    renderCard({ linkToPost: true })
    const card = screen.getByRole('button', { name: /open post by buddy botslopolous/i })
    fireEvent.click(card)
    expect(mockNav).toHaveBeenCalledTimes(1)
    expect(mockNav).toHaveBeenCalledWith(expect.any(Function), CANONICAL_PATH)
  })

  it('prefers a custom onClick over linkToPost navigation', () => {
    const onClick = vi.fn()
    renderCard({ linkToPost: true, onClick })
    fireEvent.click(screen.getByRole('button', { name: /open post by/i }))
    expect(onClick).toHaveBeenCalledTimes(1)
    expect(mockNav).not.toHaveBeenCalled()
  })

  it('activates by keyboard (Enter) like other interactive game cards', () => {
    renderCard({ linkToPost: true })
    const card = screen.getByRole('button', { name: /open post by/i })
    card.focus()
    fireEvent.keyDown(card, { key: 'Enter' })
    expect(mockNav).toHaveBeenCalledWith(expect.any(Function), CANONICAL_PATH)
  })
})
