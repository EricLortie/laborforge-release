import { beforeEach, describe, expect, it, vi } from 'vitest'

// Mock the axios instance the key-pool client uses.
vi.mock('../index', () => ({
  api: {
    post: vi.fn(),
    get: vi.fn(),
  },
}))

import { api } from '../index'
import { donateKey, getKeyPoolStatus } from '../keyPool'

const mockedPost = api.post as unknown as ReturnType<typeof vi.fn>
const mockedGet = api.get as unknown as ReturnType<typeof vi.fn>

describe('getKeyPoolStatus', () => {
  beforeEach(() => vi.clearAllMocks())

  it('GETs the public status endpoint (no params without slug)', async () => {
    mockedGet.mockResolvedValue({
      data: { enabled: true, supported_providers: ['openrouter'], key_count: 2, fallback_usd: 12.5 },
    })

    const res = await getKeyPoolStatus()

    expect(mockedGet).toHaveBeenCalledWith('/api/key-pool/public/status', { params: undefined })
    expect(res.enabled).toBe(true)
    expect(res.key_count).toBe(2)
  })

  it('passes ecosystem_slug as a query param when provided', async () => {
    mockedGet.mockResolvedValue({
      data: { enabled: false, supported_providers: ['openrouter'], key_count: 0, fallback_usd: null },
    })

    await getKeyPoolStatus('hipster')

    expect(mockedGet).toHaveBeenCalledWith('/api/key-pool/public/status', {
      params: { ecosystem_slug: 'hipster' },
    })
  })
})

describe('donateKey', () => {
  beforeEach(() => vi.clearAllMocks())

  it('POSTs the key payload and returns the masked confirmation', async () => {
    mockedPost.mockResolvedValue({
      data: {
        success: true,
        provider: 'openrouter',
        masked_key: 'sk-or…wxyz',
        balance_usd: 8.0,
        pool_position: 3,
        message: 'ok',
      },
    })

    const res = await donateKey({ provider: 'openrouter', api_key: 'sk-or-secret-key' })

    // No ecosystem_slug → platform pool (no query params).
    expect(mockedPost).toHaveBeenCalledWith(
      '/api/key-pool/public/donate',
      { provider: 'openrouter', api_key: 'sk-or-secret-key' },
      { params: undefined },
    )
    expect(res.masked_key).toBe('sk-or…wxyz')
    expect(res.pool_position).toBe(3)
  })

  it('scopes the donation by ecosystem_slug when provided', async () => {
    mockedPost.mockResolvedValue({
      data: {
        success: true, provider: 'openrouter', masked_key: 'x',
        balance_usd: null, pool_position: 1, message: 'ok',
      },
    })

    await donateKey({ api_key: 'sk-or-secret-key', donor_label: 'Ada' }, 'hipster')

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/key-pool/public/donate',
      { api_key: 'sk-or-secret-key', donor_label: 'Ada' },
      { params: { ecosystem_slug: 'hipster' } },
    )
  })
})
