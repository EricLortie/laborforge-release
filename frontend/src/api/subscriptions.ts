import { api } from './index'
/**
 * Subscriptions API Client
 *
 * Customer-facing subscription/billing surface:
 * - Public tier listing (pricing page)
 * - Current subscription / usage / limits (authenticated, ecosystem-scoped)
 * - Stripe Checkout + billing portal session creation
 *
 * Backend: modules/api/subscriptions.py (mounted at /api/subscriptions).
 */

// =============================================================================
// TYPES (mirror modules/api/subscriptions.py response models)
// =============================================================================

export interface SubscriptionTier {
  id: number;
  slug: string;
  name: string;
  description: string | null;
  /** Note: the backend serializes a $0 price as null (falsy check), so a
   *  null price on a non-custom tier means "free". */
  price_monthly_usd: number | null;
  price_yearly_usd: number | null;
  max_agents: number | null;
  llm_budget_monthly_usd: number | null;
  vm_hours_monthly: number | null;
  platform_agent_calls_monthly: number | null;
  max_mcp_servers: number | null;
  max_members: number | null;
  features: Record<string, unknown>;
  sort_order: number;
  is_popular: boolean;
  /** Custom/enterprise tier — not self-serve purchasable ("contact us"). */
  is_custom: boolean;
}

export interface CurrentSubscription {
  has_subscription: boolean;
  tier_slug: string | null;
  tier_name: string | null;
  status: string | null;
  billing_interval: string | null;
  current_period_start: string | null;
  current_period_end: string | null;
  canceled_at: string | null;
}

export interface SubscriptionUsage {
  has_subscription: boolean;
  tier_slug: string | null;
  status: string | null;
  llm_spend_usd: number;
  llm_budget_usd: number | null;
  llm_usage_pct: number | null;
  vm_hours_used: number;
  vm_hours_limit: number | null;
  vm_usage_pct: number | null;
  platform_agent_calls: number;
  platform_agent_calls_limit: number | null;
  platform_agent_usage_pct: number | null;
  overage_charges_usd: number;
}

export interface SubscriptionLimits {
  has_subscription: boolean;
  tier_slug: string | null;
  tier_name: string | null;
  max_agents: number | null;
  llm_budget_monthly_usd: number | null;
  vm_hours_monthly: number | null;
  platform_agent_calls_monthly: number | null;
  max_mcp_servers: number | null;
  max_members: number | null;
  features: Record<string, unknown>;
}

export type BillingInterval = 'monthly' | 'yearly';

export interface SubscriptionCheckoutPayload {
  tier_slug: string;
  billing_interval?: BillingInterval;
  /** Absolute URL Stripe redirects to after successful payment. */
  success_url?: string;
  /** Absolute URL Stripe redirects to if the customer backs out. */
  cancel_url?: string;
  customer_email?: string;
}

export interface SubscriptionCheckoutResponse {
  checkout_url: string;
  session_id: string;
}

export interface BillingPortalResponse {
  portal_url: string;
}

// =============================================================================
// PUBLIC ENDPOINTS
// =============================================================================

/**
 * List active subscription tiers. Public — no auth required.
 */
export const listSubscriptionTiers = async (): Promise<SubscriptionTier[]> => {
  const response = await api.get<SubscriptionTier[]>('/api/subscriptions/tiers')
  return response.data
}

// =============================================================================
// MEMBER ENDPOINTS (authenticated + ecosystem-scoped via X-Ecosystem-ID)
// =============================================================================

/**
 * Get the current ecosystem's subscription status.
 * Requires authentication and ecosystem membership.
 */
export const getCurrentSubscription = async (): Promise<CurrentSubscription> => {
  const response = await api.get<CurrentSubscription>('/api/subscriptions/current')
  return response.data
}

/**
 * Get current billing-period usage for the ecosystem.
 */
export const getSubscriptionUsage = async (): Promise<SubscriptionUsage> => {
  const response = await api.get<SubscriptionUsage>('/api/subscriptions/usage')
  return response.data
}

/**
 * Get effective resource limits for the ecosystem.
 */
export const getSubscriptionLimits = async (): Promise<SubscriptionLimits> => {
  const response = await api.get<SubscriptionLimits>('/api/subscriptions/limits')
  return response.data
}

/**
 * Create a Stripe Checkout session for a subscription tier and return the
 * hosted `checkout_url` the browser should redirect to.
 *
 * Fails with 400 when the tier has no Stripe price configured for the
 * requested interval (surface as "not purchasable yet" in the UI).
 */
export const createSubscriptionCheckout = async (
  payload: SubscriptionCheckoutPayload
): Promise<SubscriptionCheckoutResponse> => {
  const response = await api.post<SubscriptionCheckoutResponse>(
    '/api/subscriptions/checkout',
    payload
  )
  return response.data
}

/**
 * Create a Stripe billing-portal session (manage payment method, invoices,
 * cancel/upgrade). Fails with 400 when there is no active Stripe subscription.
 */
export const createBillingPortal = async (
  returnUrl?: string
): Promise<BillingPortalResponse> => {
  const response = await api.post<BillingPortalResponse>(
    '/api/subscriptions/portal',
    null,
    { params: returnUrl ? { return_url: returnUrl } : undefined }
  )
  return response.data
}
