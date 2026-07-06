import { renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { inferWorkspaceTitle, useDocumentTitle } from './useDocumentTitle'

/**
 * The hook should:
 *   - leave the title alone when called with null/undefined
 *   - set "Title | LaborForge" for a bare title
 *   - set "Title · Scope | LaborForge" when given a scope
 *   - not duplicate the site-name suffix
 *   - restore the previous title on unmount (unless another caller already changed it)
 */
describe('useDocumentTitle', () => {
  let originalTitle: string

  beforeEach(() => {
    originalTitle = document.title
    document.title = 'previous title'
  })

  afterEach(() => {
    document.title = originalTitle
  })

  it('does nothing when title is null', () => {
    renderHook(() => useDocumentTitle(null))
    expect(document.title).toBe('previous title')
  })

  it('appends the site name to a bare title', () => {
    renderHook(() => useDocumentTitle('Agents'))
    expect(document.title).toBe('Agents | LaborForge')
  })

  it('formats scope before the site suffix', () => {
    renderHook(() => useDocumentTitle('Agents', { scope: 'Eric Lortie' }))
    expect(document.title).toBe('Agents · Eric Lortie | LaborForge')
  })

  it('does not double the site name when title already equals it', () => {
    renderHook(() => useDocumentTitle('LaborForge'))
    expect(document.title).toBe('LaborForge')
  })

  it('restores the previous title on unmount', () => {
    const { unmount } = renderHook(() => useDocumentTitle('Agents'))
    expect(document.title).toBe('Agents | LaborForge')
    unmount()
    expect(document.title).toBe('previous title')
  })

  it('does not restore when something else has already changed the title', () => {
    const { unmount } = renderHook(() => useDocumentTitle('Agents'))
    document.title = 'someone else won the race'
    unmount()
    expect(document.title).toBe('someone else won the race')
  })
})

describe('inferWorkspaceTitle', () => {
  it('maps the bare /ecosystem/:slug entry point to Dashboard', () => {
    expect(inferWorkspaceTitle('/ecosystem/eric', 'eric')).toBe('Dashboard')
    expect(inferWorkspaceTitle('/ecosystem/eric/', 'eric')).toBe('Dashboard')
  })

  it('maps well-known segments to display titles', () => {
    expect(inferWorkspaceTitle('/ecosystem/eric/agents', 'eric')).toBe('Agents')
    expect(inferWorkspaceTitle('/ecosystem/eric/mcp-servers', 'eric')).toBe('MCP Servers')
    expect(inferWorkspaceTitle('/ecosystem/eric/conversation/foo', 'eric')).toBe('Conversation')
  })

  it('humanises unknown kebab-case segments', () => {
    expect(inferWorkspaceTitle('/ecosystem/eric/my-new-route', 'eric')).toBe('My New Route')
  })

  it('handles subdomain hosts without the /ecosystem/:slug prefix', () => {
    expect(inferWorkspaceTitle('/agents')).toBe('Agents')
    expect(inferWorkspaceTitle('/dashboard')).toBe('Dashboard')
  })

  it('still strips a prefix that does not match the supplied slug', () => {
    // Slug isn't loaded yet but pathname has the shape — fall back to second segment.
    expect(inferWorkspaceTitle('/ecosystem/some-other/agents')).toBe('Agents')
  })
})
