import type { AdminProvider, AdminTier } from '../../../api/donations'
import { isAdminEcosystem } from '../../../constants/ecosystems'

/** Known payment provider types from platform seed schema. */
export const DONATION_PROVIDER_TYPES = [
  { value: 'stripe', label: 'Stripe (Payment Link or Checkout)' },
  { value: 'kofi', label: 'Ko-fi' },
  { value: 'github', label: 'GitHub Sponsors' },
  { value: 'paypal', label: 'PayPal' },
  { value: 'buymeacoffee', label: 'Buy Me a Coffee' },
  { value: 'manual', label: 'Manual / Other URL' },
] as const

export type DonationProviderType = (typeof DONATION_PROVIDER_TYPES)[number]['value'] | string

export type DonationLiveStatus = 'disabled' | 'not_payable' | 'live'

export function getDonationPreviewPath(
  ecosystemSlug: string | null | undefined,
  ecosystemId?: number | null,
): string {
  if (isAdminEcosystem(ecosystemId, ecosystemSlug)) {
    return '/insert-tokens-to-continue'
  }
  const slug = ecosystemSlug?.trim()
  if (!slug) {
    return '/insert-tokens-to-continue'
  }
  return `/discover/${slug}/support`
}

export function computeDonationLiveStatus(
  isEnabled: boolean,
  tiers: Pick<AdminTier, 'is_enabled' | 'payment_url'>[],
  providers: Pick<AdminProvider, 'is_enabled' | 'payment_url'>[],
): DonationLiveStatus {
  if (!isEnabled) {
    return 'disabled'
  }
  const activeTiers = tiers.filter((t) => t.is_enabled !== false)
  const activeProviders = providers.filter((p) => p.is_enabled !== false)
  const hasPayableTier = activeTiers.some((t) => Boolean(t.payment_url?.trim()))
  const hasPayableProvider = activeProviders.some((p) => Boolean(p.payment_url?.trim()))
  if (hasPayableTier || hasPayableProvider) {
    return 'live'
  }
  return 'not_payable'
}

export function donationLiveStatusLabel(status: DonationLiveStatus): string {
  switch (status) {
    case 'live':
      return 'Live'
    case 'not_payable':
      return 'Not payable'
    default:
      return 'Disabled'
  }
}

export function donationLiveStatusColor(
  status: DonationLiveStatus,
): 'success' | 'warning' | 'default' {
  switch (status) {
    case 'live':
      return 'success'
    case 'not_payable':
      return 'warning'
    default:
      return 'default'
  }
}

const SLUG_PATTERN = /^[a-z0-9]+(?:-[a-z0-9]+)*$/

export function validateTierSlug(slug: string): string | undefined {
  const trimmed = slug.trim()
  if (!trimmed) {
    return 'Slug is required'
  }
  if (!SLUG_PATTERN.test(trimmed)) {
    return 'Use lowercase letters, numbers, and hyphens only'
  }
  return undefined
}

export function validatePaymentUrl(url: string, required: boolean): string | undefined {
  const trimmed = url.trim()
  if (!trimmed) {
    return required ? 'Payment URL is required for this provider type' : undefined
  }
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      return 'URL must use http or https'
    }
  } catch {
    return 'Enter a valid URL'
  }
  return undefined
}

export function isExternalProviderType(providerType: string): boolean {
  const normalized = providerType.trim().toLowerCase()
  return normalized !== 'stripe' && normalized !== ''
}

export function adminConfigToFormValues(config: {
  page_title: string
  header_text: string
  subheader_text: string | null
  disclaimer_text: string | null
  thank_you_title: string | null
  thank_you_message: string | null
  theme_color: string | null
  show_countdown: boolean
  show_credit_counter: boolean
}): Record<string, unknown> {
  return {
    page_title: config.page_title ?? '',
    header_text: config.header_text ?? '',
    subheader_text: config.subheader_text ?? '',
    disclaimer_text: config.disclaimer_text ?? '',
    thank_you_title: config.thank_you_title ?? '',
    thank_you_message: config.thank_you_message ?? '',
    theme_color: config.theme_color ?? '#FFD700',
    show_countdown: config.show_countdown ?? false,
    show_credit_counter: config.show_credit_counter ?? false,
  }
}
