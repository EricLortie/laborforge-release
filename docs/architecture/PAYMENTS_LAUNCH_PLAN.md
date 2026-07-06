# Payments launch plan

**Status:** active, branch `feat/donation-launch-readiness-bundle`
**Owner:** Eric + Claude
**Last revised:** 2026-06-02

> ⚠️ The Phase A1–A6 / Phase B / Phase C sections farther down were the
> original 2026-06-01 roadmap. They're left in place as design context
> but several are now wrong-or-stale (subscription webhook IS mounted;
> A1 + A3 + most of A4 are SHIPPED). The **active source of truth is
> the "Launch readiness — 2026-06-02 update" section directly below.**

This plan sequences the work between "pay-gate primitive is shipped in
placeholder mode (PRs #478 + #479)" and "platform accepts real money for
three distinct purposes: donations, subscriptions, per-action billing."

The phases are ordered by how soon each turns on for real users:

- **Phase A — Donations** (launch). Platform-level + tenant-level
  donation surfaces, public donate pages, Stripe Checkout, webhook
  ledger writes, agents-as-code seed shape, donor wall, campaigns.
- **Phase B — Subscriptions** (weeks after A). The schemas + service
  are already shipped; B is about exposing the routes, building UI,
  adding YAML seed, and supporting daily/weekly cadence.
- **Phase C — Per-action billing** (after B). Wire pay-gate's
  `placeholder_only=false` path: credit balances, top-up flow,
  subscription/credit/checkout satisfier chain, Stripe Connect for
  tenant payouts, external-agent Bearer auth on acknowledge.

The pay-gate primitive built in PR #478 is the **gate**. Donations
sit beside it (parallel intent). Subscriptions and credit balances
**satisfy** the gate in Phase C. The four primitives stay distinct:
gate fires on a per-call basis; donations are post-hoc voluntary;
subscriptions are recurring pre-paid access; credits are pre-paid
per-action units.

---

## Launch readiness — 2026-06-02 update

The 2026-06-01 audit underestimated how much was already shipped and
overestimated what one PR could cover. Three PRs landed since the
original plan:

- **PR #483** (`feat/payments-launch-foundation`) — GAPLESS_SEQUENCES_PLAN,
  GaplessSequence model + service + tests, donation seeder rewrite
  (full field coverage + campaigns + validation + apply_donation_block),
  donations.yaml polish, donation + subscription seeders wired into
  `seed_all`.
- **PR #485** (`feat/donations-webhook-and-checkout`) — DonationReceiptService
  consuming the sequencer, receipt-number stamping wired into the
  existing donation webhook handler, per-tenant donations via
  `ecosystem.yaml` donations block applied by the ecosystem seeder,
  DonationCheckoutService + `POST /donations/public/checkout` endpoint,
  alembic migration for `gapless_sequences` (backfilled from #483).
- (This PR — `feat/donation-launch-readiness-bundle`) — webhook handler
  tests, donation smoke test, re-issue receipt admin endpoint, Stripe
  rotation + donor support runbooks, this doc update.

### Corrections to the original audit

| Original claim | Reality |
|---|---|
| Subscription webhook isn't mounted (Phase B1) | ✅ IS mounted at `POST /api/webhooks/stripe/subscription` since the original donation-webhook PR landed |
| No donation webhook receiver (A3) | ✅ Shipped — `POST /api/webhooks/stripe/donation` with signature verification, settlement + refund + dispute handling |
| No DonationLedgerService | ✅ Shipped with full record_settlement / mark_refunded / mark_chargeback / find_by_external_id |
| Need to extend DonationLedgerEntry with platform_fee / tenant_payout cols | ✅ Already there in original schema |
| DonationDonor + DonationCampaign + donor-wall + campaign-progress endpoints don't exist | ✅ All shipped — `/public/donor-wall`, `/public/campaigns/{slug}/progress`, donor opt-in flow |

The actual gaps for launch are narrower than originally written and
fall into four buckets: **frontend (none exists)**, **email receipts**,
**test coverage for the existing webhook**, and **operator readiness**.

### Launch readiness — what's blocking, what's polish, what's ops

#### 🔴 Launch-blocking (donations literally can't go live without these)

- **L1. Public donate page frontend** — zero `*Donate*` files in
  `frontend/src/`. The entire user-facing surface doesn't exist.
  Backend exposes `/api/donations/public/config|donor-wall|campaigns|donor-opt-in|checkout`;
  nothing renders any of it.
  - Pages: `frontend/src/pages/DonatePage.tsx` for both `/donate`
    (platform) and `/ecosystem/<slug>/donate` (tenant — same component,
    different ecosystem context).
  - Components: `TierCard`, `DonorWall`, `CampaignProgress`,
    `ProviderPicker`, `CustomAmountForm`, `DonorOptInForm`.
  - **Design constraint** (Eric, 2026-06-02): reuse the **game theme**
    component library where possible (`GameAccordion`, `GameChip`,
    `GameDialog`, `GameTooltip`, etc. — see
    `frontend/src/components/game/`). For donation-specific surfaces
    that don't fit existing primitives, **standardize new ones to the
    theme** rather than introducing one-off styling. The "INSERT COIN"
    arcade framing on `DonationConfig.page_title` / `header_text`
    aligns naturally with the game theme.
  - **Secondary consideration**: typed API client at
    `frontend/src/api/donations.ts` mirroring the existing
    `payment-gates.ts` pattern.
  - Owns its own PR. Est: 1–2 days.

- **L2. Email receipts** — receipt_number is stamped onto
  `DonationLedgerEntry` by PR #485, but no email goes out.
  - New `modules/services/donation_receipt_email_service.py` that
    composes the body from `DonationConfig.thank_you_title` +
    `thank_you_message` + the ledger entry + the receipt_number.
  - Hook into the donation webhook handler immediately after
    `assign_receipt_number_for_entry` returns.
  - **Design constraint** (Eric, 2026-06-02): hook into the existing
    **email provider system** (`EmailProvider` rows + `email_service.py`
    runtime), NOT a hardcoded SMTP path. Per-ecosystem `EmailProvider`
    config determines from-address + delivery transport.
  - **Design constraint** (Eric, 2026-06-02): the email template must
    be **theme-aware** — same theme tokens the donate page uses
    (`brand_palette` cascading config + `DonationConfig.theme_color`).
    HTML email components should mirror the game-theme aesthetic where
    practical so the receipt feels like an extension of the donate
    surface, not a generic template.
  - **Secondary consideration**: rendering pipeline. HTML email is
    notoriously fiddly across clients (Gmail, Outlook, mobile). Either
    use an existing library (mjml-style) or constrain templates to a
    small known-safe HTML subset.
  - **Secondary consideration**: i18n. The platform supports bilingual
    operations (per memory: Canadian-sovereignty / PIPEDA tenants); the
    receipt template needs a locale slot.
  - **Secondary consideration**: attach a PDF receipt? Tax-deductible
    orgs need it; LaborForge launch explicitly is NOT tax-deductible
    (per resolved decision #4). For launch ship HTML-only; add PDF
    when a tax-deductible tenant comes online.
  - Owns its own PR. Est: half a day for the basic email + theme
    integration; longer if PDF or i18n surface.

#### 🟡 Launch-polish (donations work but degraded without these)

- **P1. Webhook handler test coverage** — `_record_donation_settlement`
  and `_record_donation_refund` in
  `modules/api/stripe_webhooks.py` have **zero tests**. They're the
  literal money path. Bug here = donations land in Stripe but never
  reach our ledger.
  - `tests/unit/api/test_donation_webhook_handler.py`
  - Coverage: signature verification (good + bad), idempotency on
    duplicate event_id, settlement event types (checkout.session.completed
    + charge.succeeded), ecosystem_id resolution from nested metadata,
    refund + dispute paths, missing ecosystem context (silent ignore),
    missing payment_intent id (silent ignore), currency
    USD-passthrough vs other-currency-pending fallback.
  - **In this PR (readiness bundle)**. Est: 2–3 hours.

- **P2. Donation smoke test** — no `tests/smoke_test_donation*` exists.
  The `lf tools call smoke` gate covers tool dispatch but not the
  donation flow end-to-end.
  - `tests/smoke_test_donation_flow.py` — seed donations → fetch
    public config → create checkout (mocked Stripe) → simulate webhook
    event → verify ledger row + receipt_number assigned.
  - **In this PR (readiness bundle)**. Est: 1–2 hours.

- **P3. Default tier fallthrough to Checkout** — current `donations.yaml`
  ships `payment_url: null` on every tier with a commented-out Stripe
  Payment Link suggestion. After seed, an operator has to manually
  create Stripe Payment Links + paste URLs before clicks go anywhere.
  - Donate page should automatically fall back to
    `POST /donations/public/checkout` when `payment_url` is null and a
    Stripe provider is configured. Zero operator action needed.
  - Lives inside L1's PR (donate page) since the logic is the click
    handler on `TierCard`. Est: 30 min.

- **P4. Admin UI for donation tiers / providers / campaigns / ledger** —
  backend has full CRUD (`/admin/tiers`, `/admin/providers`,
  `/admin/campaigns`, `/admin/ledger`, `/admin/ledger/{id}/refund`).
  Frontend has nothing.
  - 5 admin pages, **same game theme constraint as L1**.
  - The refund button on ledger entries is operationally critical for
    chargeback / donor-request handling.
  - Owns its own PR. Est: 1 day.

#### 🟠 Operator readiness (can run it but ops will struggle)

- **O1. Stripe key + webhook secret runbook** — `STRIPE_SECRET_KEY` +
  `STRIPE_WEBHOOK_SECRET` + `STRIPE_DONATION_WEBHOOK_SECRET` are env
  vars; no documented rotation procedure, no description of which
  dashboard URL to point Stripe webhooks at per environment.
  - `docs/runbooks/STRIPE_KEY_ROTATION.md`.
  - **In this PR (readiness bundle)**. Est: 30 min.

- **O2. Donor support workflow** — "I made a donation but didn't get a
  receipt" — what's the operator workflow? Admin ledger search by
  donor email → click "re-issue receipt" → uses
  `assign_receipt_number(force=True)` + re-send email.
  - `docs/runbooks/DONATION_OPS.md` covering this flow + Stripe
    dashboard for failed webhook deliveries + ledger audit basics.
  - Backed by a new endpoint:
    `POST /api/donations/admin/ledger/{entry_id}/reissue-receipt`
    that wraps `DonationReceiptService.assign_receipt_number(force=True)`
    and audit-logs the operator action.
  - **In this PR (readiness bundle)**. Est: 1 hour total.

- **O3. Webhook event audit visibility** — `SubscriptionBillingEvent`
  has `processing_error` column; donation webhook has no per-event
  table (audit is via `DonationLedgerEntry.settlement_metadata` JSONB
  which is queryable but awkward).
  - For launch: document the Stripe Dashboard path for failed
    deliveries (Stripe handles retries; ops can see them there).
  - For polish-later: optionally add `donation_webhook_events` table
    mirroring `SubscriptionBillingEvent` shape. Defer to a separate PR.
  - The doc piece lives in O2's runbook. **In this PR (readiness
    bundle)**.

#### Suggested order

1. **This PR (readiness bundle)** — P1, P2, O1, O2, O3-doc-portion. ~6
   commits. ~1 day total.
2. **L2 (email receipts)** — own PR. ~half day. Unblocks donor-facing
   completeness.
3. **L1 (donate pages)** — own PR. ~1–2 days. Unblocks actual launch.
4. **P4 (admin UI)** — own PR. ~1 day. Operator polish; can ship after
   L1 lands.
5. **P3** rides inside L1 (no separate PR).

### Deferred (out of scope, tracked here so nothing falls through)

| Item | Reason |
|---|---|
| Recurring donations (webhook + tier UI) | Resolved decision #1 — Phase A+1 |
| Stripe Connect + per-tenant credentials | Phase C5 |
| **Voice payment metering** (per-action prompts, per-minute meter, per-session pre-pay) | Discussed 2026-06-02 — different UX shape than chat pay-gate. Defer to Phase C+ alongside credit-balance work. Voice has no chat surface to render pay-gate cards; would need voice-agent intercept (speak prompt aloud) OR LiveKit data track OR SMS/DTMF for PSTN. Per-minute meter is the cleanest UX for real-time voice — pre-paid minutes drained by VoiceSession heartbeats — but no existing voice-cost accounting to extend; would build from scratch. |
| Subscription dashboard UI | Phase B |
| Pay-gate per-action real Stripe Checkout fallthrough | Phase C3 |
| External-agent acknowledge Bearer auth | Phase C6 |
| Tax-deductibility compliance flow (charitable status, jurisdictional receipt formats) | Out of scope for launch — explicit "not tax-deductible" disclaimer everywhere |
| Donation webhook per-event audit table (`donation_webhook_events`) | Optional polish, after launch — Stripe Dashboard covers most needs |
| PDF receipt attachment on emails | Wait for tax-deductible tenant onboarding |

---

## Current state, grounded

What's already shipped (per audit in `modules/_models_core.py`,
`modules/api/donations.py`, `modules/services/stripe_subscription_service.py`):

| Layer | Donations | Subscriptions | Pay-gate |
|---|---|---|---|
| **Models** | ✅ Config, Tier, Campaign, Donor, Event, LedgerEntry — with platform_fee_usd / tenant_payout_usd / provider_fee_usd / recurring support all in schema | ✅ Config, Tier, EcosystemSubscription, UsageRecord, BillingEvent — monthly/yearly only | ✅ PaymentGateRequest + 6 payment_* cols on MCPDiscoveredTool (PR #478/#479) |
| **Service layer** | ✅ CRUD; ❌ Stripe Checkout for donation, ❌ webhook ledger writer | ✅ Full lifecycle (checkout, portal, webhook handlers in StripeSubscriptionService) | ✅ PaymentGateService, gate_payment_call, cost resolver |
| **REST endpoints** | ✅ Public config + admin CRUD; ❌ public Stripe Checkout, ❌ Stripe webhook receiver | ✅ tiers, current, usage, checkout, portal, admin assign — but ❌ webhook receiver not mounted | ✅ acknowledge/cancel/status |
| **Frontend** | ❌ No donate page | ❌ No tier-picker / billing-portal entry | ✅ PaymentGateCard (placeholder mode) |
| **Agents-as-code seed** | ❌ No `donations.yaml` schema, no per-ecosystem `donations:` block in ecosystem.yaml | ❌ No `subscription_tiers.yaml` seed | ✅ admin/ecosystem.yaml `payments:` block |
| **Stripe Connect** | 🟡 Columns exist on Ecosystem (`stripe_connected_account_id`, `platform_donation_fee_bps`), unused | 🟡 Same | 🟡 Same |

The TL;DR: **donation schemas are 80% built; the launch work is
mostly wiring + UI + agents-as-code.** Subscriptions are 95% built but
the webhook endpoint isn't exposed and there's no UI. Pay-gate is
placeholder-mode-complete.

---

## Phase A — Donations launch

Five PRs, each a logical unit. Total est: 3–5 days.

### A1. Donation YAML seed schema + seeder

**What ships:** Declarative donation configuration via agents-as-code,
matching the existing `system_prompt`/`donations`/`subscriptions`/etc.
patterns in `ecosystem.yaml` and platform-system YAML.

**Files:**
- `imports/packages/platform/system/donations.yaml` — platform-default
  donation config (the row for ecosystem ID 1, i.e. the LaborForge
  platform itself), platform-default tiers, platform-default Stripe
  payment provider.
- `imports/packages/platform/ecosystems/<slug>/ecosystem.yaml` —
  each tenant ecosystem can have a `donations:` block. Schema matches
  the platform shape.
- `modules/yaml_seeder.py` — new `seed_donations()` step in the
  ordered seed sequence. Runs after `seed_payment_providers()` (which
  it depends on for FK resolution).
- `modules/data_validator.py` — schema validation for the new YAML
  shape, fail-closed on unknown provider types.

**YAML shape (platform-level, in `donations.yaml`):**
```yaml
donations:
  # The platform's own donation surface. Renders at /donate.
  platform:
    enabled: true
    page_title: "Support LaborForge"
    header_text: "Help fund the platform"
    subheader_text: "..."
    thank_you_title: "Thanks for keeping us going"
    show_credit_counter: true
    show_countdown: false
    theme_color: "#3b82f6"
    providers:
      - provider_type: stripe
        name: "Card or bank"
        api_key_secret_ref: "platform:stripe:secret_key"
        webhook_secret_ref: "platform:stripe:webhook_secret"
        is_primary: true
    tiers:
      - slug: coffee
        name: "Buy us a coffee"
        amount: 5
        currency: usd
        icon: "☕"
        recurrence_interval: once
      - slug: monthly-supporter
        name: "Monthly supporter"
        amount: 10
        currency: usd
        recurrence_interval: monthly
        is_popular: true
      - slug: institutional
        name: "Institutional"
        amount: 1000
        recurrence_interval: yearly
```

**YAML shape (per-tenant, inside `ecosystem.yaml`):**
```yaml
donations:
  enabled: true
  page_title: "Support {ecosystem_name}"
  header_text: "..."
  providers:
    - provider_type: stripe
      api_key_secret_ref: "ecosystem:{slug}:stripe:secret_key"  # or platform: if using shared
      webhook_secret_ref: "ecosystem:{slug}:stripe:webhook_secret"
  tiers: [ ... ]
  campaigns:
    - slug: q3-2026
      name: "Q3 fundraiser"
      target_amount: 5000
      starts_at: "2026-07-01"
      ends_at: "2026-09-30"
      stretch_goals:
        - amount: 7500
          description: "Unlocks Y"
```

**Tests:**
- `tests/unit/seed/test_donation_seeder.py` — seeds platform donations
  YAML against fresh DB, asserts `DonationConfig` + tiers + providers
  exist with right shape. Asserts idempotency (re-seed = no-op).
- `tests/unit/data_validator/test_donation_schema.py` — bad inputs
  rejected at validation (missing required fields, unknown
  provider_type, recurrence values).
- `tests/unit/seed/test_per_tenant_donations.py` — seeds Hipster
  Energy with its own donation block, asserts isolation from
  platform-level.

### A2. Public donation page UI

**What ships:** Two routes, one component tree.

**Routes:**
- `GET /donate` — platform-level donation page (renders against
  ecosystem ID 1's `DonationConfig`).
- `GET /ecosystem/<slug>/donate` — tenant-scoped donation page
  (renders against `ecosystem_slug`'s config).

**Files:**
- `frontend/src/pages/DonatePage.tsx` — shared component; takes an
  optional `ecosystem_slug` prop (omit for platform).
- `frontend/src/components/donations/TierCard.tsx`
- `frontend/src/components/donations/DonorWall.tsx`
- `frontend/src/components/donations/CampaignProgress.tsx`
- `frontend/src/components/donations/ProviderPicker.tsx` — Stripe
  primary, crypto secondary, "other" links.
- `frontend/src/api/donations.ts` — typed API client (config fetch,
  checkout-create POST, donor-wall fetch).
- `frontend/src/App.tsx` — register both routes; anonymous-safe.

**Backend endpoints to add** (`modules/api/donations.py`):
- `POST /api/donations/public/checkout` — creates a Stripe Checkout
  session. Body: `tier_slug` + optional `ecosystem_slug`,
  `donor_email`, `donor_display_name`, `donor_message`,
  `public_attribution`, `amount_override_cents` (for custom
  amounts), `recurrence_interval`. Returns `checkout_url`.
- `GET /api/donations/public/donor-wall` — list of recent
  `DonationDonor` rows with `public_attribution=true`. Optional
  `?ecosystem_slug=` filter (default = platform).
- `GET /api/donations/public/campaigns` — active campaigns with
  cached totals.

**Tests:**
- `tests/unit/api/test_donations_public_checkout.py` — happy path
  (creates Stripe Checkout session in test mode), validation errors
  (unknown tier, disabled config), idempotency on tier+email pair.
- `tests/unit/components/donations/DonatePage.test.tsx` — renders
  with mock config, mock tiers, donor-wall, campaign progress.
- E2E (in Phase A4): real Stripe test-mode webhook → row in ledger.

### A3. Stripe webhook receiver for donations

**What ships:** The HTTP endpoint Stripe POSTs to when a donation
checkout completes / subscription renews / refund happens. Writes to
`DonationLedgerEntry`. Mirrors the existing subscription webhook
handler shape (in `StripeSubscriptionService.handle_webhook_event`).

**Files:**
- `modules/api/webhooks.py` — new router (or extend the existing
  webhooks router) with `POST /webhooks/stripe/donations`. Verifies
  signature against the configured webhook secret (resolves through
  `EcosystemSecret` for tenant-scoped, env var for platform).
- `modules/services/donation_webhook_service.py` — new service.
  Receives Stripe events, idempotency-checks against
  `DonationLedgerEntry.external_transaction_id`, writes ledger row
  + creates/updates `DonationDonor` row + bumps
  `DonationCampaign.total_raised_cached` + sends thank-you email
  (Phase A5).
- Routing: webhook URL discriminates between platform-level
  donations and tenant donations via the Stripe metadata field
  `ecosystem_slug` we set at checkout-create time.

**Events handled:**
- `checkout.session.completed` — main settlement path. Decodes
  metadata (ecosystem_slug, tier_slug, donor info), writes
  `DonationLedgerEntry(state="settled")`, upserts `DonationDonor`,
  bumps `DonationCampaign.total_raised_cached` if `campaign_id` was
  in metadata.
- `charge.refunded` — flip ledger row to `state="refunded"`,
  decrement campaign totals.
- `customer.subscription.created/updated/deleted` — for recurring
  donations, write subsequent `DonationLedgerEntry` rows when
  `invoice.paid` events fire, tag with `subscription_external_id`.
- `invoice.payment_failed` — log; no automatic recovery for v1.

**Tests:**
- `tests/unit/services/test_donation_webhook_service.py` —
  signature verification (good + bad), idempotency on duplicate
  external_transaction_id, ledger write per event type, donor
  upsert, campaign total bump.
- `tests/integration/webhooks/test_donation_webhook_e2e.py` —
  hits the real route with a Stripe-signed test payload via the
  `stripe.Webhook.construct_event` test helper. Verifies row state.
- Live Stripe test mode test: smoke runbook in
  `docs/runbooks/DONATION_STRIPE_TEST.md` (manual checklist;
  separate doc).

### A4. Donor wall + campaign rendering

**What ships:** The social proof / fundraising surface.

**Files:**
- `frontend/src/components/donations/DonorWall.tsx` — paginated
  list, optional `?since=` filter, opt-in display
  (`public_attribution=true`), donor message rendering with
  link/image sanitization.
- `frontend/src/components/donations/CampaignProgress.tsx` — bar
  + stretch-goal markers, end-date countdown if `show_countdown`.
- `modules/api/donations.py` — `/api/donations/public/donor-wall`
  + `/api/donations/public/campaigns` (the schemas already exist;
  this is just exposing query endpoints).

**Tests:**
- Unit: opt-in filter actually filters (`public_attribution=false`
  rows excluded), redaction of donor message HTML, campaign math
  (stretch goal calculation).
- E2E: dummy ledger entries → donor wall renders correctly with
  pagination.

### A5. Operator surface (admin UI polish)

**What ships:** The admin pages already have route handlers
(`/donations/admin/*`); v1 just needs the React surface for
configuring donation tiers, providers, campaigns. Style matches
existing admin pages.

**Files:**
- `frontend/src/pages/admin/DonationConfigPage.tsx` — edit
  `DonationConfig` fields, link out to tier/provider/campaign
  editors.
- `frontend/src/pages/admin/DonationTiersPage.tsx` — CRUD on
  tiers, drag-reorder, enable/disable.
- `frontend/src/pages/admin/DonationProvidersPage.tsx` — Stripe
  setup (paste API key → stored as `EcosystemSecret`), other
  providers.
- `frontend/src/pages/admin/DonationCampaignsPage.tsx` — CRUD on
  campaigns + stretch goal editor.

**Tests:** primarily Playwright/Cypress E2E in a separate UI
suite. Unit tests on form validation only.

### A6. Thank-you email / receipt flow

**What ships:** Post-donation email. Uses the existing
`EmailProvider` + comms infra (`modules.services.email_service`).

**Files:**
- `modules/services/donation_receipt_service.py` — composes
  receipt body (uses `DonationConfig.thank_you_message` +
  `thank_you_title` + `disclaimer_text`). Hands to the comms
  dispatcher. Sets `DonationLedgerEntry.receipt_issued_at` and
  generates `receipt_number` (gapless sequence per ecosystem).
- Hook into `donation_webhook_service` so receipt fires after
  ledger commit.

**Tests:**
- Unit: receipt template renders with merge fields, receipt number
  is gapless + per-ecosystem.
- Integration: webhook → ledger → receipt enqueued (asserts via
  `CommsStrategyDispatchLog`).

---

## Phase B — Subscriptions wire-up

Less code than Phase A — most of the service layer ships already.

### B1. Expose subscription webhook endpoint

`StripeSubscriptionService.handle_webhook_event` exists and handles
the events. It's just not mounted as a REST route. PR adds:

- `modules/api/webhooks.py` — `POST /webhooks/stripe/subscriptions`,
  verifies signature, delegates to `handle_webhook_event`.
- `runtime/api.py` — mount the webhook router.

**Tests:** Signature verification, event routing, idempotency.

### B2. Subscription tier YAML seed

Mirror Phase A's pattern for tiers.

**Files:**
- `imports/packages/platform/system/subscription_tiers.yaml` —
  declarative tier catalog. Note: `SubscriptionTier` is
  platform-wide (not per-ecosystem), so only one file.
- `modules/yaml_seeder.py` — `seed_subscription_tiers()` step.
- Schema validation in `data_validator.py`.

**YAML shape:**
```yaml
subscription_tiers:
  - slug: starter
    name: "Starter"
    price_monthly_usd: 19
    price_yearly_usd: 190
    max_agents: 3
    llm_budget_monthly_usd: 50
    max_mcp_servers: 5
    max_members: 1
    features:
      voice: false
      vm_provisioning: false
    stripe_product_id: "prod_..."
    stripe_price_monthly_id: "price_..."
    stripe_price_yearly_id: "price_..."
  - slug: team
    name: "Team"
    price_monthly_usd: 99
    ...
```

**Tests:** Seed roundtrip; rejection of unknown features; Stripe
price ID format validation.

### B3. Daily/weekly cadence

Today `SubscriptionTier` has `price_monthly_usd` + `price_yearly_usd`
and `EcosystemSubscription.billing_interval` is `'monthly'|'yearly'`.
For arts-and-events tenants, finer cadence may be useful.

**Schema change:**
- Add `stripe_price_daily_id` + `stripe_price_weekly_id` columns to
  `SubscriptionTier` (nullable).
- Extend `billing_interval` check constraint to allow `'daily'`,
  `'weekly'`.
- Migration via `--autogenerate` on a fresh main.

**Service change:**
- `StripeSubscriptionService.create_checkout_session` — accept
  daily/weekly as `billing_interval`, route to the matching price
  id. Reject if tier doesn't have one configured.
- `EcosystemSubscription.current_period_start/end` calculation —
  alembic-generated period boundaries for daily/weekly.

**Tests:** Per-cadence checkout creation; period boundary math;
invoice settlement for daily/weekly events.

### B4. Subscription dashboard UI

Mirrors A5.

**Files:**
- `frontend/src/pages/SubscriptionPage.tsx` — current tier, usage,
  upgrade button, portal link.
- `frontend/src/pages/admin/SubscriptionTiersPage.tsx` — admin tier
  config.

**Tests:** Mock-data renders; portal link goes to the right Stripe
session.

### B5. Subscription as usage feedback

Subscription `SubscriptionUsageRecord` already tracks per-period
consumption. The platform should surface this:

- Activity-control dashboard (`modules/activity_control/`) shows
  per-ecosystem subscription usage against tier limits.
- Hooks: cost recording → subscription enforcement service →
  alert when limit threshold crossed (already wired in
  `subscription_enforcement_service.py`).
- New: surface "you're at 80% of your monthly LLM budget" as a
  notification + dashboard alert.

---

## Phase C — Per-action billing

This is the pay-gate's `placeholder_only=false` path. Three new
satisfier layers + Stripe Connect.

### C1. Credit balance models

Two new tables; mirrors the pay-gate model pattern (PR #478/#479).

**Tables:**
- `ecosystem_user_credits` — per-user-per-ecosystem balance.
  Columns: `id`, `ecosystem_id` (FK CASCADE), `user_id` (FK CASCADE),
  `balance_cents`, `currency_code`, `last_topup_at`, `last_consumed_at`,
  `lifetime_topup_cents`, `lifetime_consumed_cents`, `created_at`,
  `updated_at`. Unique `(ecosystem_id, user_id, currency_code)`.
- `guest_session_credits` — anonymous-flow balance. Columns: `id`,
  `ecosystem_id`, `guest_session_id` (FK to GuestSession ondelete
  CASCADE), `balance_cents`, `currency_code`, timestamps. Unique
  `(ecosystem_id, guest_session_id, currency_code)`.

**Service:**
- `modules/services/credit_balance_service.py` — credit/debit
  operations with row-level locking (SELECT ... FOR UPDATE pattern)
  to avoid double-spend. `consume_credits(user_id/guest_session_id,
  amount_cents) -> bool` (returns False if insufficient).

**Tests:** Concurrency (two parallel deducts cannot oversell),
guest-to-user-link migration (when `GuestAccountLinker` runs,
`GuestSessionCredit` rows port to `EcosystemUserCredit`).

### C2. Top-up flow

Stripe Checkout for credit purchase. Either fixed packs (e.g., `$5
buys 500 credits`, `$20 buys 2,100 credits`) or arbitrary amounts.

**Models:** Either a `credit_pack_tiers` table (preferred — mirror
DonationTier shape so the operator UI is reusable) or freeform via
custom-amount Checkout.

**Routes:**
- `POST /api/credits/checkout` — body: `pack_slug` or
  `amount_cents`, optional `ecosystem_slug`. Returns Stripe Checkout
  URL.
- `GET /api/credits/balance` — current user's balance (or
  guest-session's via cookie).

**Webhook:**
- `POST /webhooks/stripe/credits` — verifies signature, decodes
  metadata, calls `credit_balance_service.credit()`.

**Tests:** Same shape as donation webhook tests. Specifically:
duplicate webhook delivery doesn't double-credit (idempotency on
`stripe_event_id`).

### C3. Pay-gate satisfier chain

`gate_payment_call` currently:
1. Reads cascading config
2. If `placeholder_only=true` → row at `placeholder_acknowledged`,
   no money moves
3. If `placeholder_only=false` → row at `pending`, long-poll for
   acknowledge endpoint

Extend the `placeholder_only=false` path to consult satisfiers
**before** opening a pending row. Order:

1. **Subscription pool.** If caller has an active
   `EcosystemSubscription` with `current_llm_spend +
   current_overage_charges + this_call < monthly_budget`, deduct
   from `SubscriptionUsageRecord` and resolve gate as `paid` with
   `decision_source="subscription_pool"`.
2. **User credit balance.** Decrement `EcosystemUserCredit` if
   sufficient. `decision_source="user_credit"`.
3. **Guest session credit.** Decrement `GuestSessionCredit` if
   sufficient. `decision_source="guest_credit"`.
4. **Stripe Checkout fall-through.** Open a pending row, emit the
   SSE event with `checkout_session_url`, frontend redirects user
   to Stripe. Webhook decision → ack endpoint → tool resumes.
5. **Tenant policy: donation conversion** (optional, per-tenant
   config). Instead of Stripe Checkout, route to the donation
   flow — "this would be a $0.25 donation to keep the agent
   running, contribute?" — and tag the resulting
   `DonationLedgerEntry` with the originating
   `payment_gate_request_id`.

**Cascading config keys** added under `payments.*`:
- `satisfier_order`: list of strings (default
  `["subscription", "user_credit", "guest_credit", "stripe_checkout"]`).
- `tenant_donation_fallback`: bool (default false) — enables (5).

**Tests:** Per-satisfier test (with fakes). Order-of-evaluation
test. "All satisfiers exhausted → Checkout" path. Concurrency on
balance deduction.

### C4. Stripe Connect for tenant payouts

Today, all Stripe money lands in the platform account. For tenant
payouts (donations, paid actions, subscriptions if any), need Stripe
Connect.

**Onboarding flow:**
- New page: `/ecosystem/<slug>/admin/stripe-connect` — initiates
  Stripe Connect Express onboarding, persists
  `Ecosystem.stripe_connected_account_id` on completion.
- Webhook: `account.updated` → update
  `Ecosystem.stripe_connected_account_status`.

**Checkout split logic:**
- For ecosystem-scoped donations / subscriptions / paid actions,
  `application_fee_amount` = `gross * platform_donation_fee_bps /
  10000` (per-ecosystem override, falls back to platform default).
- Ledger entry's `platform_fee_usd` + `tenant_payout_usd` are
  populated from the Stripe payout response.

**Tests:** Full onboarding mock; fee calculation; ledger settlement;
tenant payout reconciliation.

### C5. Per-tenant payment provider credentials

Today `PaymentProvider.api_key_secret_ref` is a string reference.
Resolve it through `EcosystemSecret` consistently across all
Stripe calls:

- `modules/services/stripe_client_factory.py` (new) — returns a
  Stripe client configured with the right secret for a given
  ecosystem context. Falls through to platform default if the
  tenant has no `EcosystemSecret`.
- Migrate `StripeSubscriptionService`, donation webhook service,
  pay-gate Stripe checkout to use the factory.

**Tests:** Per-tenant client returns tenant key; missing key
falls through; rotation works (clear `credential_cache_manager`
keys for that ecosystem).

### C6. External-agent Bearer auth on ack endpoint

The deferred Phase 2 gap from PR #478. Today
`/api/payment-gates/{id}/acknowledge` accepts auth via session
cookie or guest cookie. External agents have a Bearer token
(`ExternalAgentAccess.access_token`) and can't reach the endpoint.

**Changes:**
- `modules/api/payment_gates.py` — accept Bearer auth alongside
  user-session and guest-cookie auth. Match the row's owner via
  `agent_id` (which maps to the calling `ExternalAgentAccess`).
- Capability/scope check: add `payments:acknowledge` to
  `allowed_tool_categories`. Reject acknowledge calls that don't
  have it.

**Tests:** Owner check passes for external agents; cross-agent
acknowledge denied; missing scope denied.

---

## Cross-cutting

### Migration sequencing

Each phase ships its own migration(s), generated via
`--autogenerate` on a fresh main checkout (lesson learned in PRs
#478/#479: don't autogen from a worktree, don't autogen against a
drifted local DB).

Migration order:
- Phase A: no new tables (schemas all shipped); no migration needed.
- Phase B3 (daily/weekly cadence): 1 migration, 2 columns +
  enum extension.
- Phase C1 (credit balances): 1 migration, 2 tables.
- Phase C5 (Stripe Connect): possibly 1 migration if we add
  `connected_account_capabilities` JSONB; otherwise no schema
  change.

### Stripe environment management

- **dev / test**: Stripe test mode keys stored in
  `EcosystemSecret` as `dev_stripe_secret_key` per ecosystem;
  platform default in `STRIPE_SECRET_KEY` env var.
- **prod**: live mode keys in same locations.
- Webhook signing secrets per environment. Document rotation
  procedure in `docs/runbooks/STRIPE_KEY_ROTATION.md`.

### Agents-as-code surface, consolidated

After all phases:

```yaml
# imports/packages/platform/system/donations.yaml
donations:
  platform:
    enabled: true
    page_title: ...
    providers: [...]
    tiers: [...]
    campaigns: [...]

# imports/packages/platform/system/subscription_tiers.yaml
subscription_tiers: [...]

# imports/packages/platform/system/credit_packs.yaml  (Phase C)
credit_packs:
  - slug: starter
    amount_usd: 5
    credits: 500
    bonus_pct: 0
  - slug: builder
    amount_usd: 20
    credits: 2100
    bonus_pct: 5

# imports/packages/platform/ecosystems/<slug>/ecosystem.yaml
donations: { enabled, providers, tiers, campaigns }
settings:
  payments:
    enabled: true
    placeholder_only: false   # turn on after Phase C
    satisfier_order: [...]
    tools: {...}
    actions: {...}
```

This keeps the operator's mental model uniform: a tenant declares
its money flow in one place; the platform reads it at seed time.

### Threat model + tests

Per-phase threat coverage in `tests/security/`:

- Donations: forged Stripe signature, replay attack on webhook,
  donor email spoofing, cross-ecosystem donation routing,
  ledger tamper attempts (raw SQL access checks).
- Subscriptions: same shape.
- Pay-gate: cross-agent acknowledge, expired-row replay, balance
  oversell concurrency, satisfier-chain bypass attempts.

### Observability

- Each phase adds `OspreyEventOutbox` events for compliance audit
  (already wired for cost path; add `donation_received`,
  `donation_refunded`, `credit_consumed`, `subscription_started`,
  `subscription_canceled`).
- Per-ecosystem analytics dashboards roll up:
  - Donations: amount, donor count, recurring vs one-time, top
    tier, campaign progress.
  - Subscriptions: MRR, churn, tier mix.
  - Pay-gate: gate-fire rate, acknowledge rate, top tools by
    gated revenue.

---

## Resolved decisions

Eric's calls, 2026-06-01:

1. **Recurring donations on launch.** ✋ **Defer.** Phase A handles
   one-time only (`recurrence_interval='once'`). Tier rows may still
   declare `monthly`/`yearly`/`weekly` in YAML — the seeder accepts
   them, the admin UI shows them, the webhook ignores
   `customer.subscription.*` events until A+1. Frontend: monthly /
   yearly tier cards render as "Coming soon" in launch mode. (Hides
   the option vs. accepts the click vs. explicit-coming-soon is a
   UI judgment call I'll make at A2 time — leaning toward hide.)
2. **Platform vs tenant fee split.** ✅ **0% platform cut**, and
   ✅ **launch architecture (b): external links for tenants until
   Stripe Connect lands in Phase C.**

   `platform_donation_fee_bps` default = 0. Tenant gets 100% of
   gross minus Stripe's own fee.

   For the launch window, only the platform's own donations route
   through Stripe Checkout (platform Stripe account, no Connect
   needed). Tenant donations route to the tenant's own external
   provider URL via `PaymentProvider.payment_url` — Ko-fi,
   Patreon, Buy Me a Coffee, GitHub Sponsors, or a Stripe Payment
   Link the tenant set up under their own account.

   Rationale for (b) over (a):
   - The platform never holds tenant money — cleaner regulatory /
     custody posture, matches PIPEDA expectations.
   - Tenants get day-1 working money flow without waiting for
     Stripe Connect onboarding.
   - The existing `PaymentProvider.payment_url` column was built
     for exactly this — Ko-fi etc. are already first-class.
   - Tenants who want Stripe-direct can wait for Phase C with
     Connect; the YAML schema accepts `provider_type: stripe` so
     no schema migration is needed when the day comes.
   - Webhook complexity drops by half: launch only handles
     platform-Stripe events, not multi-tenant Stripe routing.

   Tenant Stripe-direct lands in Phase C5 alongside Connect.
3. **Custom donation amounts.** ✅ **Yes, no extra caps.** Donors
   can enter any amount; Stripe enforces its own $0.50 minimum
   and $999,999.99 maximum. No platform-side override.
4. **Anonymous donations / donor email.** ✅ **Open call — pick
   what works best.** Going with: collect email by default
   (standard Stripe behavior, needed for receipts) but make
   `display_name` and `message` optional. Email is never displayed
   publicly without opt-in (see #5).
5. **Donor wall opt-in default.** ✅ **Opt-in (`public_attribution=
   false` default).** Donor must explicitly tick "show me on the
   donor wall" at checkout. PIPEDA / GDPR-friendly posture; matches
   Canadian privacy expectations for tax-deductible orgs.
6. **Receipt number sequence.** ✅ **Per-ecosystem gapless
   sequencer ships in this same foundation branch** (no stopgap,
   no migration cleanup down the road). The sequencer is a
   platform primitive used by donation receipts, future
   subscription invoices, future per-action receipts, audit-log
   sequences, etc. — see sibling `GAPLESS_SEQUENCES_PLAN.md` in
   this branch. A6 (receipts) consumes the sequencer directly
   when it ships.
7. **Daily/weekly billing cadence.** ✋ **Defer.** Not on Phase B's
   critical path. Stays in the doc but scheduled later in B (or
   B+1) if a launch tenant needs it.
8. **Phase A frontend framework consistency.** Punt to A2 time;
   default = tenant-themable via `brand_palette` cascading config,
   matching the existing public-discovery aesthetic.

---

## Dependencies / sibling workstreams

### Per-ecosystem gapless sequencer (SHIPPING in this branch)

Eric's point on decision #6 — gapless sequences are a platform
primitive, not a donation-receipt concern — drove a scope
expansion: the sequencer ships as part of this foundation branch
(`feat/payments-launch-foundation`) so Phase A6 consumes it
directly. No UUID stopgap, no rewrite-receipts-later migration,
no "the legacy receipts are different format" caveat in the
admin UI.

See sibling plan: `docs/architecture/GAPLESS_SEQUENCES_PLAN.md`
(in this same branch).

Consumers in scope at launch:
- Donation receipts (Phase A6) — primary driver, ships in this
  same branch.

Consumers planned (sequencer is built for them too, just not yet
wired):

- **Donation receipts** (Phase A6) — tax-deductible orgs
  legally need contiguous numbering with no missing values.
- **Subscription invoices** (Phase B) — same legal requirement.
- **Per-action billing receipts** (Phase C) — same.
- **Audit log entries** (`OspreyEventOutbox`, `LogEntry`) — gaps
  in a tamper-evident sequence indicate manipulation.
- **Order numbers** for any future commerce surface — tenants
  selling templates, agent rentals, fixed-price work.
- **PIPEDA-compliance trail rows** — when we add formal data-
  handling logs for Canadian-sovereignty tenants.

Full design lives in the sibling plan; the quick summary:

- New table `gapless_sequences (ecosystem_id, sequence_kind,
  period_key, current_value, last_issued_at)`.
- Service `GaplessSequenceService.next_value(ecosystem_id, kind)`
  with `SELECT ... FOR UPDATE` row-lock — true gaplessness, no
  PG-sequence gap-on-rollback footgun.
- Period restart behavior is configurable per sequence kind
  (`none|yearly|monthly`). Donation receipts use `yearly` so the
  numbering restarts at `2027-0001`.
- Integrity audit: count of issued consumer rows per
  `(ecosystem_id, kind, period_key)` should equal
  `current_value`. Mismatch → flag for investigation (gaps come
  from row deletes, which signal tampering or operator error,
  not from the sequencer itself).

---

## Open / surfacing-soon decisions

These will need calls but don't block A1:

- **A1 default tier set on platform donation page.** What tier
  amounts ship as the LaborForge-platform default? Suggested:
  $5 / $10 / $25 / $100 / custom. Subject to taste.
- **Recurring "coming soon" treatment** (resolved #1) — hide the
  cards entirely vs greyed-out with disclaimer.
- **Receipt number format per consumer**. Donations probably want
  `R-{ecosystem_slug}-{period_year}-{padded_value}`. Subscription
  invoices may want a different prefix. Each consumer declares its
  own format string — the sequencer just hands out the integer.

---

## Definition of done — Phase A launch

- [ ] `/donate` (platform) and `/ecosystem/<slug>/donate` (tenant)
      render with tiers + providers + donor wall + campaigns
- [ ] Stripe Checkout from a tier card lands a row in
      `DonationLedgerEntry` with correct fee split and donor
      upsert, via webhook
- [ ] Receipt email fires within 60 seconds of settlement
- [ ] Admin can configure tiers, providers, campaigns via YAML
      seed AND admin UI
- [ ] Smoke test for donation flow passes in
      `tests/smoke_test_donation_flow.py`
- [ ] No regression on `lf tools call smoke` (the dispatcher's
      SECTION 1A pay-gate hot path stays cheap)
- [ ] `docs/architecture/DONATIONS.md` reflects the launched
      surface
- [ ] All Stripe operations work in test mode end-to-end against
      a fresh reset+seed

Once Phase A is done, the platform can accept money. Phases B and
C compose on top without disrupting the donation flow.
