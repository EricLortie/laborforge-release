import { beforeEach, describe, expect, it, vi } from 'vitest'

// Mock the axios instance the donations client uses.
vi.mock('../index', () => ({
  api: {
    post: vi.fn(),
    get: vi.fn(),
  },
}))

import { api } from '../index'
import { createCheckoutSession } from '../donations'

const mockedPost = api.post as unknown as ReturnType<typeof vi.fn>

describe('createCheckoutSession', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('POSTs to the public checkout endpoint and returns the checkout_url', async () => {
    mockedPost.mockResolvedValue({
      data: {
        checkout_url: 'https://checkout.stripe.com/c/pay/cs_1',
        session_id: 'cs_1',
        amount_cents: 500,
        currency: 'usd',
      },
    })

    const res = await createCheckoutSession({ tier_slug: 'bronze' })

    // No ecosystem_slug → no query params (platform donate surface).
    expect(mockedPost).toHaveBeenCalledWith(
      '/api/donations/public/checkout',
      { tier_slug: 'bronze' },
      { params: undefined },
    )
    expect(res.checkout_url).toBe('https://checkout.stripe.com/c/pay/cs_1')
    expect(res.amount_cents).toBe(500)
  })

  it('passes ecosystem_slug as a query param when provided', async () => {
    mockedPost.mockResolvedValue({
      data: { checkout_url: 'u', session_id: 's', amount_cents: 1000, currency: 'usd' },
    })

    await createCheckoutSession({ amount_cents: 1000 }, 'hipster')

    expect(mockedPost).toHaveBeenCalledWith(
      '/api/donations/public/checkout',
      { amount_cents: 1000 },
      { params: { ecosystem_slug: 'hipster' } },
    )
  })
})
