import { describe, expect, it } from 'vitest'
import { AxiosError } from 'axios'
import { getPublicResourceError } from '../publicApiErrors'

function axiosError(status: number, detail?: string) {
  return new AxiosError(
    'Request failed',
    undefined,
    undefined,
    undefined,
    {
      status,
      data: detail ? { detail } : {},
      statusText: 'Error',
      headers: {},
      config: {} as never,
    },
  )
}

describe('getPublicResourceError', () => {
  it('maps 404 with API detail for content', () => {
    const result = getPublicResourceError(axiosError(404, 'Content not found'), 'content')
    expect(result.title).toBe('Not found')
    expect(result.message).toBe('Content not found')
    expect(result.status).toBe(404)
  })

  it('maps 403 with not-available title for agents', () => {
    const result = getPublicResourceError(axiosError(403, 'Access denied'), 'agent')
    expect(result.title).toBe('Not available')
    expect(result.message).toBe('Access denied')
    expect(result.status).toBe(403)
  })

  it('maps 410 to link expired', () => {
    const result = getPublicResourceError(axiosError(410), 'conversation')
    expect(result.title).toBe('Link expired')
    expect(result.status).toBe(410)
  })

  it('uses resource-specific default when detail is missing', () => {
    const result = getPublicResourceError(axiosError(404), 'skill')
    expect(result.message).toContain('skill')
  })

  it('falls back for unknown errors', () => {
    const result = getPublicResourceError(new Error('Network down'), 'page')
    expect(result.title).toBe('Unable to load')
    expect(result.message).toBeTruthy()
  })
})
