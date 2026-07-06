import { api } from './index'
import type { PublicEntityLink } from './index'
/**
 * Donations API Client
 *
 * Handles all API calls for the donation system:
 * - Public config retrieval for the donation page
 * - Event tracking
 * - Admin CRUD for config, tiers, and providers
 */



// =============================================================================
// TYPES
// =============================================================================

export interface DonationConfig {
  page_title: string;
  header_text: string;
  subheader_text: string | null;
  disclaimer_text: string | null;
  show_countdown: boolean;
  show_credit_counter: boolean;
  theme_color: string | null;
  thank_you_title: string | null;
  thank_you_message: string | null;
}

export interface DonationTier {
  id: number;
  slug: string;
  name: string;
  amount: number;
  currency: string;
  description: string | null;
  tagline: string | null;
  icon: string;
  color: string;
  is_popular: boolean;
  payment_url: string | null;
  sort_order: number;
  /** "once" | "monthly" | "yearly" | "weekly". Launch renders only "once". */
  recurrence_interval: string;
}

export interface PaymentProvider {
  id: number;
  provider_type: string;
  name: string;
  payment_url: string | null;
  icon: string | null;
  color: string | null;
  button_text: string | null;
}

export interface CryptoAddress {
  id: number;
  provider_type: string;
  name: string;
  wallet_address: string;
  wallet_chain: string | null;
  qr_code_uri: string | null;
  icon: string | null;
  color: string | null;
  button_text: string | null;
}

export interface PublicDonationConfig {
  config: DonationConfig;
  tiers: DonationTier[];
  providers: PaymentProvider[];
  /** Direct-send crypto wallets for this ecosystem (drives the Crypto tab). */
  crypto_addresses?: CryptoAddress[];
  /** Ecosystem "ways to support" links (Ko-fi, Patreon, Open Collective, …),
   *  modeled as entity_links — distinct from crypto wallets + Stripe providers. */
  support_links?: PublicEntityLink[];
}

export interface EventTrackingPayload {
  event_type: string;
  tier_id?: number;
  provider_id?: number;
  session_id?: string;
  referrer?: string;
  utm_source?: string;
  utm_medium?: string;
  utm_campaign?: string;
  /** Arbitrary extra context (e.g. { amount }, { custom_amount }). */
  event_metadata?: Record<string, unknown>;
}

export interface AdminConfig extends DonationConfig {
  id: number;
  ecosystem_id: number;
  is_enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface AdminTier extends DonationTier {
  config_id: number;
  stripe_price_id: string | null;
  is_enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface AdminProvider extends PaymentProvider {
  config_id: number;
  is_primary: boolean;
  config_json: Record<string, unknown>;
  is_enabled: boolean;
  sort_order: number;
  created_at: string;
  updated_at: string;
}

export interface TierCreatePayload {
  slug: string;
  name: string;
  amount: number;
  currency?: string;
  description?: string;
  tagline?: string;
  icon?: string;
  color?: string;
  is_popular?: boolean;
  payment_url?: string;
  stripe_price_id?: string;
  sort_order?: number;
}

export interface TierUpdatePayload {
  slug?: string;
  name?: string;
  amount?: number;
  currency?: string;
  description?: string;
  tagline?: string;
  icon?: string;
  color?: string;
  is_popular?: boolean;
  payment_url?: string;
  stripe_price_id?: string;
  sort_order?: number;
  is_enabled?: boolean;
}

export interface ProviderCreatePayload {
  provider_type: string;
  name: string;
  payment_url?: string;
  icon?: string;
  color?: string;
  button_text?: string;
  is_primary?: boolean;
  config_json?: Record<string, unknown>;
  sort_order?: number;
}

export interface ProviderUpdatePayload {
  provider_type?: string;
  name?: string;
  payment_url?: string;
  icon?: string;
  color?: string;
  button_text?: string;
  is_primary?: boolean;
  config_json?: Record<string, unknown>;
  sort_order?: number;
  is_enabled?: boolean;
}

export interface ConfigUpdatePayload {
  is_enabled?: boolean;
  page_title?: string;
  header_text?: string;
  subheader_text?: string;
  disclaimer_text?: string;
  show_countdown?: boolean;
  show_credit_counter?: boolean;
  theme_color?: string;
  thank_you_title?: string;
  thank_you_message?: string;
}

export interface DonationStats {
  total_events: number;
  event_counts: Record<string, number>;
  total_donations: number;
  total_amount: number;
}

// =============================================================================
// CAMPAIGNS, DONORS, LEDGER, CREDITS — types
// =============================================================================

export interface DonationCampaign {
  id: number;
  ecosystem_id: number;
  slug: string;
  name: string;
  description: string | null;
  image_url: string | null;
  target_amount: number | null;
  currency: string;
  starts_at: string | null;
  ends_at: string | null;
  theme_color: string | null;
  is_active: boolean;
  is_featured: boolean;
  sort_order: number;
  stretch_goals: Array<Record<string, unknown>>;
  total_raised: number;
  donor_count: number;
  last_donation_at: string | null;
}

export interface CampaignProgress {
  campaign_id: number;
  slug: string;
  raised_usd: number;
  target_usd: number | null;
  currency: string;
  percent: number | null;
  donor_count: number;
  ends_at: string | null;
  stretch_goals: Array<Record<string, unknown>>;
}

export interface CampaignCreatePayload {
  slug: string;
  name: string;
  description?: string;
  image_url?: string;
  target_amount?: number;
  currency?: string;
  starts_at?: string;
  ends_at?: string;
  theme_color?: string;
  stretch_goals?: Array<Record<string, unknown>>;
  is_featured?: boolean;
  sort_order?: number;
}

export interface CampaignUpdatePayload extends Partial<CampaignCreatePayload> {
  is_active?: boolean;
}

export interface PublicDonor {
  id: number;
  display_name: string;
  message: string | null;
  total_donated_usd: number | null;
  donation_count: number;
  first_donation_at: string | null;
  last_donation_at: string | null;
}

export interface DonorWall {
  donors: PublicDonor[];
}

export interface CreditCounter {
  scope: 'platform' | 'tenant';
  ecosystem_id: number;
  credits_remaining_usd: number;
  label: string;
  providers: Array<{
    provider: string;
    remaining_usd: number;
    is_low: boolean;
    is_critical: boolean;
  }>;
  is_low: boolean;
  is_critical: boolean;
}

export interface DonorOptInPayload {
  display_name?: string;
  email?: string;
  message?: string;
  public_attribution?: boolean;
  show_amount?: boolean;
  wants_tax_receipt?: boolean;
}

export interface LedgerEntry {
  id: number;
  ecosystem_id: number;
  donor_id: number | null;
  campaign_id: number | null;
  tier_id: number | null;
  provider_id: number | null;
  provider_type: string;
  external_transaction_id: string;
  gross_amount: number | null;
  currency: string;
  gross_amount_usd: number | null;
  provider_fee_usd: number;
  platform_fee_usd: number;
  tenant_payout_usd: number;
  is_recurring: boolean;
  state: 'pending' | 'settled' | 'refunded' | 'chargeback' | 'voided' | 'failed';
  settled_at: string | null;
  refunded_at: string | null;
  receipt_number: string | null;
  created_at: string | null;
}

export interface LedgerSummary {
  settlement_count: number;
  refund_count: number;
  total_settled_usd: number;
  total_refunded_usd: number;
  total_provider_fees_usd: number;
  total_platform_fees_usd: number;
  total_tenant_payout_usd: number;
  unique_donors: number;
  by_provider: Record<string, { count: number; usd: number }>;
}

// =============================================================================
// PUBLIC ENDPOINTS (No auth required)
// =============================================================================

/**
 * Get public donation configuration for the donation page.
 * Returns config, tiers, and payment providers.
 *
 * @param ecosystemSlug Optional — when provided, fetches the per-tenant config
 *                      instead of using the X-Ecosystem-ID header. Used by
 *                      public/discover pages outside the ecosystem subdomain.
 */
export const getPublicConfig = async (
  ecosystemSlug?: string
): Promise<PublicDonationConfig | null> => {
  const params = ecosystemSlug ? { ecosystem_slug: ecosystemSlug } : undefined;
  const response = await api.get<PublicDonationConfig | null>(
    '/api/donations/public/config',
    { params }
  );
  return response.data;
};

/**
 * Track a donation-related event.
 * Used for analytics (page views, tier clicks, etc.)
 */
export const trackEvent = async (
  payload: EventTrackingPayload,
  ecosystemSlug?: string
): Promise<{ status: string; event_id: number }> => {
  const params = ecosystemSlug ? { ecosystem_slug: ecosystemSlug } : undefined;
  const response = await api.post('/api/donations/public/track', payload, { params });
  return response.data;
};

// =============================================================================
// PUBLIC CAMPAIGN / DONOR-WALL / CREDIT-COUNTER ENDPOINTS
// =============================================================================

export const listPublicCampaigns = async (
  ecosystemSlug?: string,
  activeOnly = true
): Promise<DonationCampaign[]> => {
  const response = await api.get<DonationCampaign[]>('/api/donations/public/campaigns', {
    params: { ecosystem_slug: ecosystemSlug, active_only: activeOnly },
  });
  return response.data;
};

export const getPublicCampaign = async (
  slug: string,
  ecosystemSlug?: string
): Promise<DonationCampaign> => {
  const response = await api.get<DonationCampaign>(
    `/api/donations/public/campaigns/${encodeURIComponent(slug)}`,
    { params: { ecosystem_slug: ecosystemSlug } }
  );
  return response.data;
};

export const getPublicCampaignProgress = async (
  slug: string,
  ecosystemSlug?: string
): Promise<CampaignProgress> => {
  const response = await api.get<CampaignProgress>(
    `/api/donations/public/campaigns/${encodeURIComponent(slug)}/progress`,
    { params: { ecosystem_slug: ecosystemSlug } }
  );
  return response.data;
};

export const getPublicDonorWall = async (
  options: {
    ecosystemSlug?: string;
    campaignId?: number;
    order?: 'amount' | 'recent';
    limit?: number;
  } = {}
): Promise<DonorWall> => {
  const response = await api.get<DonorWall>('/api/donations/public/donor-wall', {
    params: {
      ecosystem_slug: options.ecosystemSlug,
      campaign_id: options.campaignId,
      order: options.order ?? 'amount',
      limit: options.limit ?? 50,
    },
  });
  return response.data;
};

export const getPublicCreditCounter = async (
  ecosystemSlug?: string
): Promise<CreditCounter> => {
  const response = await api.get<CreditCounter>('/api/donations/public/credits', {
    params: { ecosystem_slug: ecosystemSlug },
  });
  return response.data;
};

export const submitDonorOptIn = async (
  payload: DonorOptInPayload,
  ecosystemSlug?: string
): Promise<{ donor_id: number }> => {
  const response = await api.post<{ donor_id: number }>(
    '/api/donations/public/donor-opt-in',
    payload,
    { params: { ecosystem_slug: ecosystemSlug } }
  );
  return response.data;
};

// =============================================================================
// PUBLIC CHECKOUT (dynamic Stripe Checkout session)
// =============================================================================

export interface PublicCheckoutPayload {
  /** Use a configured tier's amount, OR amount_cents for a custom amount. */
  tier_slug?: string;
  amount_cents?: number;
  currency?: string;
  donor_id?: number;
  donor_email?: string;
  donor_display_name?: string;
  campaign_id?: number;
  success_url?: string;
  cancel_url?: string;
}

export interface PublicCheckoutResponse {
  checkout_url: string;
  session_id: string;
  amount_cents: number;
  currency: string;
}

/**
 * Create a Stripe Checkout session for a one-time donation and return the
 * hosted `checkout_url` to redirect the browser to.
 *
 * Anonymous-safe. The donate page calls this when a tier has no external
 * `payment_url` (or for a custom amount). Per the launch architecture this is
 * used for the PLATFORM donate surface only; tenant pages route to their own
 * external `payment_url` until per-tenant Stripe lands.
 */
export const createCheckoutSession = async (
  payload: PublicCheckoutPayload,
  ecosystemSlug?: string
): Promise<PublicCheckoutResponse> => {
  const params = ecosystemSlug ? { ecosystem_slug: ecosystemSlug } : undefined;
  const response = await api.post<PublicCheckoutResponse>(
    '/api/donations/public/checkout',
    payload,
    { params }
  );
  return response.data;
};

// =============================================================================
// ADMIN CONFIG ENDPOINTS
// =============================================================================

/**
 * Get admin donation configuration.
 * Requires ecosystem membership.
 */
export const getAdminConfig = async (): Promise<AdminConfig | null> => {
  const response = await api.get<AdminConfig | null>('/api/donations/admin/config');
  return response.data;
};

/**
 * Update donation configuration.
 * Requires ecosystem membership.
 */
export const updateConfig = async (
  payload: ConfigUpdatePayload
): Promise<AdminConfig> => {
  const response = await api.patch<AdminConfig>(
    '/api/donations/admin/config',
    payload
  );
  return response.data;
};

// =============================================================================
// ADMIN TIER ENDPOINTS
// =============================================================================

/**
 * List all donation tiers.
 * Requires ecosystem membership.
 */
export const listTiers = async (
  includeDisabled = false
): Promise<AdminTier[]> => {
  const params = new URLSearchParams();
  if (includeDisabled) params.append('include_disabled', 'true');
  const response = await api.get<AdminTier[]>(
    `/api/donations/admin/tiers?${params.toString()}`
  );
  return response.data;
};

/**
 * Get a specific tier.
 * Requires ecosystem membership.
 */
export const getTier = async (tierId: number): Promise<AdminTier> => {
  const response = await api.get<AdminTier>(`/api/donations/admin/tiers/${tierId}`);
  return response.data;
};

/**
 * Create a new donation tier.
 * Requires ecosystem membership.
 */
export const createTier = async (
  payload: TierCreatePayload
): Promise<AdminTier> => {
  const response = await api.post<AdminTier>('/api/donations/admin/tiers', payload);
  return response.data;
};

/**
 * Update an existing tier.
 * Requires ecosystem membership.
 */
export const updateTier = async (
  tierId: number,
  payload: TierUpdatePayload
): Promise<AdminTier> => {
  const response = await api.patch<AdminTier>(
    `/api/donations/admin/tiers/${tierId}`,
    payload
  );
  return response.data;
};

/**
 * Delete a tier.
 * Requires ecosystem membership.
 */
export const deleteTier = async (
  tierId: number
): Promise<{ status: string; tier_id: number }> => {
  const response = await api.delete(`/api/donations/admin/tiers/${tierId}`);
  return response.data;
};

// =============================================================================
// ADMIN PROVIDER ENDPOINTS
// =============================================================================

/**
 * List all payment providers.
 * Requires ecosystem membership.
 */
export const listProviders = async (
  includeDisabled = false
): Promise<AdminProvider[]> => {
  const params = new URLSearchParams();
  if (includeDisabled) params.append('include_disabled', 'true');
  const response = await api.get<AdminProvider[]>(
    `/api/donations/admin/providers?${params.toString()}`
  );
  return response.data;
};

/**
 * Get a specific provider.
 * Requires ecosystem membership.
 */
export const getProvider = async (providerId: number): Promise<AdminProvider> => {
  const response = await api.get<AdminProvider>(
    `/api/donations/admin/providers/${providerId}`
  );
  return response.data;
};

/**
 * Create a new payment provider.
 * Requires ecosystem membership.
 */
export const createProvider = async (
  payload: ProviderCreatePayload
): Promise<AdminProvider> => {
  const response = await api.post<AdminProvider>(
    '/api/donations/admin/providers',
    payload
  );
  return response.data;
};

/**
 * Update an existing provider.
 * Requires ecosystem membership.
 */
export const updateProvider = async (
  providerId: number,
  payload: ProviderUpdatePayload
): Promise<AdminProvider> => {
  const response = await api.patch<AdminProvider>(
    `/api/donations/admin/providers/${providerId}`,
    payload
  );
  return response.data;
};

/**
 * Delete a provider.
 * Requires ecosystem membership.
 */
export const deleteProvider = async (
  providerId: number
): Promise<{ status: string; provider_id: number }> => {
  const response = await api.delete(`/api/donations/admin/providers/${providerId}`);
  return response.data;
};

// =============================================================================
// ADMIN STATS ENDPOINTS
// =============================================================================

/**
 * Get donation event statistics.
 * Requires ecosystem membership.
 */
export const getStats = async (
  startDate?: string,
  endDate?: string
): Promise<DonationStats> => {
  const params = new URLSearchParams();
  if (startDate) params.append('start_date', startDate);
  if (endDate) params.append('end_date', endDate);
  const response = await api.get<DonationStats>(
    `/api/donations/admin/stats?${params.toString()}`
  );
  return response.data;
};

// =============================================================================
// ADMIN CAMPAIGN ENDPOINTS
// =============================================================================

export const listAdminCampaigns = async (activeOnly = false): Promise<DonationCampaign[]> => {
  const response = await api.get<DonationCampaign[]>('/api/donations/admin/campaigns', {
    params: { active_only: activeOnly },
  });
  return response.data;
};

export const getAdminCampaign = async (campaignId: number): Promise<DonationCampaign> => {
  const response = await api.get<DonationCampaign>(`/api/donations/admin/campaigns/${campaignId}`);
  return response.data;
};

export const createAdminCampaign = async (
  payload: CampaignCreatePayload
): Promise<DonationCampaign> => {
  const response = await api.post<DonationCampaign>('/api/donations/admin/campaigns', payload);
  return response.data;
};

export const updateAdminCampaign = async (
  campaignId: number,
  payload: CampaignUpdatePayload
): Promise<DonationCampaign> => {
  const response = await api.put<DonationCampaign>(
    `/api/donations/admin/campaigns/${campaignId}`,
    payload
  );
  return response.data;
};

export const deleteAdminCampaign = async (campaignId: number): Promise<void> => {
  await api.delete(`/api/donations/admin/campaigns/${campaignId}`);
};

// =============================================================================
// ADMIN LEDGER ENDPOINTS
// =============================================================================

export const listAdminLedger = async (
  options: {
    campaignId?: number;
    donorId?: number;
    state?: string;
    limit?: number;
    offset?: number;
  } = {}
): Promise<LedgerEntry[]> => {
  const response = await api.get<LedgerEntry[]>('/api/donations/admin/ledger', {
    params: {
      campaign_id: options.campaignId,
      donor_id: options.donorId,
      state: options.state,
      limit: options.limit ?? 100,
      offset: options.offset ?? 0,
    },
  });
  return response.data;
};

export const getAdminLedgerSummary = async (campaignId?: number): Promise<LedgerSummary> => {
  const response = await api.get<LedgerSummary>('/api/donations/admin/ledger/summary', {
    params: { campaign_id: campaignId },
  });
  return response.data;
};

export const refundAdminLedgerEntry = async (
  entryId: number,
  reason?: string
): Promise<LedgerEntry> => {
  const response = await api.post<LedgerEntry>(
    `/api/donations/admin/ledger/${entryId}/refund`,
    null,
    { params: { reason } }
  );
  return response.data;
};
