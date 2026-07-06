import type { ReactElement } from 'react'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { LinkList } from '../LinkList'
import { getLinkLabel, getLinkHandle, sortLinks } from '../presentation'
import type { DisplayLink } from '../types'

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

const githubLink: DisplayLink = {
  id: 1,
  url: 'https://github.com/EricLortie',
  display_order: 10,
  pinned: true,
  platform: { slug: 'github', display_name: 'GitHub', category: 'code' },
}

const customLink: DisplayLink = {
  id: 2,
  url: 'https://example.com/foo',
  display_order: 5,
  pinned: false,
  display_label: 'My Site',
}

describe('link presentation helpers', () => {
  it('getLinkLabel prefers display_label, then platform name, then host', () => {
    expect(getLinkLabel(customLink)).toBe('My Site')
    expect(getLinkLabel(githubLink)).toBe('GitHub')
    expect(getLinkLabel({ id: 3, url: 'https://solo.example.org/x' })).toBe('solo.example.org')
  })

  it('getLinkLabel falls back to unfurl site_name when no platform/label', () => {
    expect(
      getLinkLabel({ id: 4, url: 'https://x.io/y', metadata: { site_name: 'Cool Site' } }),
    ).toBe('Cool Site')
  })

  it('getLinkHandle returns the path, or host when path-less', () => {
    expect(getLinkHandle(githubLink)).toBe('EricLortie')
    expect(getLinkHandle({ id: 5, url: 'https://example.com/' })).toBe('example.com')
  })

  it('sortLinks orders pinned first, then by display_order', () => {
    const sorted = sortLinks([customLink, githubLink])
    expect(sorted.map((l) => l.id)).toEqual([1, 2]) // github pinned, so first
  })

  it('sortLinks pinnedOnly filters out unpinned entries', () => {
    const sorted = sortLinks([customLink, githubLink], true)
    expect(sorted.map((l) => l.id)).toEqual([1])
  })
})

describe('LinkList', () => {
  it('renders nothing when there are no links', () => {
    const { container } = renderWithTheme(<LinkList links={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('icons mode renders anchors with the link href opening in a new tab', () => {
    renderWithTheme(<LinkList links={[githubLink]} mode="icons" />)
    const link = screen.getByRole('link')
    expect(link).toHaveAttribute('href', 'https://github.com/EricLortie')
    expect(link).toHaveAttribute('target', '_blank')
  })

  it('cards mode renders the label and handle', () => {
    renderWithTheme(<LinkList links={[githubLink]} mode="cards" />)
    expect(screen.getByText('GitHub')).toBeInTheDocument()
    expect(screen.getByText('EricLortie')).toBeInTheDocument()
  })

  it('cards mode shows the unfurl description + image when metadata is present', () => {
    const enriched: DisplayLink = {
      ...githubLink,
      metadata: { description: 'Open-source profile', image_url: 'https://img.example/og.png' },
    }
    renderWithTheme(<LinkList links={[enriched]} mode="cards" />)
    expect(screen.getByText('Open-source profile')).toBeInTheDocument()
    expect(document.querySelector('img[src="https://img.example/og.png"]')).not.toBeNull()
  })

  it('buttons mode renders a labelled button', () => {
    renderWithTheme(<LinkList links={[customLink]} mode="buttons" />)
    expect(screen.getByRole('button', { name: /my site/i })).toBeInTheDocument()
  })
})
