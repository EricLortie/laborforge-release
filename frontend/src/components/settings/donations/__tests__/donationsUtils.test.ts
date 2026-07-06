import { describe, expect, it } from 'vitest'
import {
  adminConfigToFormValues,
  computeDonationLiveStatus,
  donationLiveStatusLabel,
  getDonationPreviewPath,
  validatePaymentUrl,
  validateTierSlug,
} from '../donationsUtils'

describe('donationsUtils', () => {
  describe('getDonationPreviewPath', () => {
    it('returns platform path for admin ecosystem by id', () => {
      expect(getDonationPreviewPath('brand', 1)).toBe('/insert-tokens-to-continue')
    })

    it('returns platform path for admin ecosystem by slug when id is absent', () => {
      expect(getDonationPreviewPath('admin', null)).toBe('/insert-tokens-to-continue')
    })

    it('returns tenant discover support path for non-admin ecosystems', () => {
      expect(getDonationPreviewPath('eric', 4)).toBe('/discover/eric/support')
      expect(getDonationPreviewPath('sonder-uncertainly', 6)).toBe(
        '/discover/sonder-uncertainly/support',
      )
    })
  })

  describe('computeDonationLiveStatus', () => {
    it('returns disabled when page is off', () => {
      expect(
        computeDonationLiveStatus(
          false,
          [{ is_enabled: true, payment_url: 'https://example.com' }],
          [],
        ),
      ).toBe('disabled')
    })

    it('returns not_payable when enabled but no URLs', () => {
      expect(
        computeDonationLiveStatus(
          true,
          [{ is_enabled: true, payment_url: null }],
          [{ is_enabled: true, payment_url: '' }],
        ),
      ).toBe('not_payable')
    })

    it('returns live when a tier has a payment URL', () => {
      expect(
        computeDonationLiveStatus(
          true,
          [{ is_enabled: true, payment_url: 'https://buy.stripe.com/test' }],
          [],
        ),
      ).toBe('live')
    })

    it('returns live when a provider has a payment URL', () => {
      expect(
        computeDonationLiveStatus(
          true,
          [],
          [{ is_enabled: true, payment_url: 'https://ko-fi.com/example' }],
        ),
      ).toBe('live')
    })
  })

  describe('donationLiveStatusLabel', () => {
    it('maps statuses to labels', () => {
      expect(donationLiveStatusLabel('live')).toBe('Live')
      expect(donationLiveStatusLabel('not_payable')).toBe('Not payable')
      expect(donationLiveStatusLabel('disabled')).toBe('Disabled')
    })
  })

  describe('validateTierSlug', () => {
    it('accepts valid slugs', () => {
      expect(validateTierSlug('bronze')).toBeUndefined()
      expect(validateTierSlug('gold-token')).toBeUndefined()
    })

    it('rejects invalid slugs', () => {
      expect(validateTierSlug('')).toBeTruthy()
      expect(validateTierSlug('Bad Slug')).toBeTruthy()
    })
  })

  describe('validatePaymentUrl', () => {
    it('requires URL when required flag is set', () => {
      expect(validatePaymentUrl('', true)).toBeTruthy()
    })

    it('allows empty URL when not required', () => {
      expect(validatePaymentUrl('', false)).toBeUndefined()
    })

    it('validates http(s) URLs', () => {
      expect(validatePaymentUrl('https://ko-fi.com/x', true)).toBeUndefined()
      expect(validatePaymentUrl('not-a-url', true)).toBeTruthy()
    })
  })

  describe('adminConfigToFormValues', () => {
    it('maps admin config into form defaults', () => {
      const values = adminConfigToFormValues({
        page_title: 'Support us',
        header_text: 'INSERT COIN',
        subheader_text: 'Help keep the forge running',
        disclaimer_text: 'Not tax deductible',
        thank_you_title: 'Thanks',
        thank_you_message: 'We appreciate it',
        theme_color: '#FFD700',
        show_countdown: true,
        show_credit_counter: false,
      })
      expect(values.page_title).toBe('Support us')
      expect(values.show_countdown).toBe(true)
      expect(values.show_credit_counter).toBe(false)
    })
  })
})
