import { renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import type { ReactNode } from 'react'
import { usePublicPageSeo } from './usePublicPageSeo'

function wrapper(path: string) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
  }
}

describe('usePublicPageSeo', () => {
  let originalTitle: string

  beforeEach(() => {
    originalTitle = document.title
    document.head.innerHTML = ''
    document.title = 'previous title'
    Object.defineProperty(window, 'location', {
      value: { ...window.location, origin: 'https://laborforge.localhost' },
      configurable: true,
    })
  })

  afterEach(() => {
    document.title = originalTitle
    document.head.innerHTML = ''
  })

  it('skips updates while meta is null', () => {
    renderHook(() => usePublicPageSeo(null), { wrapper: wrapper('/discover/jobs') })
    expect(document.title).toBe('previous title')
  })

  it('sets meta when provided', () => {
    renderHook(
      () =>
        usePublicPageSeo({
          title: 'Jobs',
          description: 'Browse jobs',
          url: 'https://laborforge.localhost/discover/jobs',
        }),
      { wrapper: wrapper('/discover/jobs') },
    )
    expect(document.title).toBe('Jobs | LaborForge')
  })

  it('fills url from route when builder omits it', () => {
    renderHook(
      () =>
        usePublicPageSeo({
          title: 'Jobs',
          description: 'Browse jobs',
        }),
      { wrapper: wrapper('/discover/jobs') },
    )
    const canonical = document.querySelector('link[rel="canonical"]') as HTMLLinkElement | null
    expect(canonical?.href).toBe('https://laborforge.localhost/discover/jobs')
  })

  it('clears meta on unmount', () => {
    const { unmount } = renderHook(
      () =>
        usePublicPageSeo({
          title: 'Jobs',
          description: 'Browse jobs',
        }),
      { wrapper: wrapper('/discover/jobs') },
    )
    unmount()
    expect(document.title).toBe('LaborForge — Autonomous AI Ecosystems')
  })
})
