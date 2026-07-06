# Monetization & Payments Architecture

**Status:** Project plan — launch-critical, significant effort. Most of the
substrate already exists; this is a *solid implementation into an existing
system*, not a green-field build.

## Goal

Every ecosystem (tenant) can be funded one of several ways, chosen per tenant:

- **Free** — platform-funded (or zero-LLM), guarded by spend caps.
- **Donation-funded** — supporters fund the tenant's usage pool; optional direct
  payout to the tenant.
- **Subscription (per-seat SaaS)** — recurring plan with a bundled budget +
  metered overage.
- **Usage-based / prepaid** — pay-as-you-go from a prepaid balance ("insert
  tokens").
- **Hybrid** — e.g. a free tier that accepts donations, or a subscription that
  also allows top-ups.

Design tenets:

1. **Extend the existing rails.** Donations, subscriptions, the provider-agnostic
   ledger, cost tracking, budget caps, and Stripe Connect scaffolding already
   exist (see Current State). We wire and unify them — we do not rebuild.
2. **Stripe is the reference rail, not a hard dependency.** Use industry-standard
   Stripe products (Billing, Checkout, Metered Usage, Customer Portal, Connect).
   The integration must degrade gracefully to **free** when Stripe is absent, so
   an open-source self-hoster can run the platform with no payment provider, or
   bring their own via the existing `PaymentProvider` abstraction.
3. **Never touch card data.** All card entry happens on Stripe-hosted pages
   (Checkout / Portal). This keeps the platform out of PCI-DSS scope. The backend
   only ever sees tokens, IDs, and webhook events.
4. **One ledger, one balance.** Every money movement (donation, invoice, top-up,
   platform grant, refund) is a row in the canonical ledger; the tenant's
   spendable funds are one balance that usage draws down. No per-feature shadow
   accounting.
5. **Open-source-first.** This will be open-sourced; the monetization layer must
   help operators help people — free and donation paths are first-class, not
   second-class to SaaS.

## Current state (audited 2026-06-14)

What exists and works:

- **Donations subsystem — code-complete, mounted, read paths live.** Models
  `DonationConfig` / `DonationTier` / `DonationCampaign` / `DonationDonor` /
  `DonationLedgerEntry` (`modules/_models_core.py`); ~30 REST endpoints
  (`modules/api/donations.py`); a provider-agnostic settlement **ledger** with
  treasury split (provider fee / platform fee / tenant payout) and sequential
  receipt numbering (`modules/services/donation_ledger_service.py`). Verified
  live: `GET /api/donations/public/config|credits` → 200, `subscriptions/tiers`
  → 200, checkout/webhook → 405-on-GET (POST routes mounted).
- **Subscriptions — code-complete, mounted.** `SubscriptionTier` (with
  `llm_budget_monthly_usd`, `overage_rate_llm_per_dollar`, `overage_rate_vm_per_hour`)
  and `EcosystemSubscription` (`modules/models/subscriptions.py`); Stripe
  checkout/portal/webhook service (`modules/services/stripe_subscription_service.py`,
  `modules/api/stripe_webhooks.py`); period-spend tracking + Stripe metered
  reporting partially wired in `modules/tasks/subscription_tasks.py`.
- **Stripe charge code is real** — `stripe.checkout.Session.create` (payment +
  subscription), `stripe.Webhook.construct_event` with signature verification,
  billing portal sessions.
- **Cost tracking (mature).** `unified_cost_records` logs every LLM/embedding/
  image/voice call with `cost_usd` + `ecosystem_id`. `EcosystemBudget` /
  `EcosystemBudgetPeriod` enforce daily/monthly **caps** with auto-halt → 402 →
  degradation (the budget fast-degrade work).
- **Per-tenant payout scaffolding.** `Ecosystem.stripe_connected_account_id` +
  `platform_donation_fee_bps` (`_models_core.py:182,184`) — Stripe Connect fields
  present but dormant.

What is missing (the actual work):

- **`stripe` SDK not installed.** `import stripe` → `ModuleNotFoundError`; not in
  `docker/requirements.txt`. So every charge path lazy-imports, fails, and 503s.
  **This is the single highest-leverage gap** — one line + rebuild unblocks all
  the donation/subscription code above.
- **No wallet.** There is no `EcosystemBalance` — only spend *caps*, not
  spendable *funds*. There is no concept of "this tenant has $X to burn."
- **No per-tenant billing mode.** No `billing_mode` selector anywhere; nothing
  lets a tenant be free vs donation vs subscription vs usage.
- **No one-time top-up / "insert tokens" flow.** The "CREDITS REMAINING" UI is a
  display counter, not a wallet top-up.
- **Metered/overage billing not finished.** Rate fields + a reporting task exist;
  the end-to-end "usage → Stripe meter → invoice" loop isn't closed.
- **No operational config.** No Stripe keys/products/registered webhooks; never
  tested.
- **`/openapi.json` returns 500** (slow schema-gen on the 139-router app) —
  breaks `/docs`; cosmetic but worth fixing for launch + client SDKs.

## Target architecture

### 1. Per-tenant billing mode (the new spine)

Add a first-class, queryable `Ecosystem.billing_mode` enum
(`free | donation | subscription | usage | hybrid`), with the detailed knobs in
cascading config (`billing_config`: allowed funding sources, low-balance
thresholds, free-tier caps, whether donations are accepted, etc.). First-class
column because activity gating queries it hot; cascading config for the rest,
consistent with the platform's "no bespoke env knobs; cascading config for tenant
settings" rule.

### 2. Unified funding & balance (`EcosystemBalance`)

New model — the wallet every funding source feeds and every usage event draws
down:

```
EcosystemBalance(ecosystem_id, balance_usd, reserved_usd,
                 lifetime_funded_usd, lifetime_spent_usd,
                 low_balance_threshold_usd, last_topup_at, last_debit_at)
```

- **Credits (funding):** donation settlements, subscription period grants
  (tier.llm_budget_monthly_usd at each `invoice.paid`), prepaid top-ups,
  platform grants (free/platform-funded tenants).
- **Debits (usage):** a hook on `unified_cost_records` writes decrements.
- **Guardrails stay:** `EcosystemBudget` caps remain the safety ceiling (max
  spend/period, auto-halt) — orthogonal to "do you have funds."
- **Gating:** usage is allowed when `billing_mode` permits AND (mode is
  free/platform-funded OR balance covers the reservation) AND within budget caps.
  Insufficient funds → the **same** 402/degradation + activity-readiness pause
  the platform already uses, with a "top up / your funding ran out" surface
  instead of a hard error.

### 3. Stripe surface (reference rail)

| Need | Stripe product | Reuse / build |
|---|---|---|
| Donations (one-time + recurring) | Checkout (payment/subscription mode) | **Exists** — wire + page |
| Subscriptions (per-seat) | Billing (Products/Prices) + Checkout + Customer Portal | **Exists** — wire + price sync |
| Metered overage / pay-as-you-go usage | Billing **Meters** / usage records | Partially wired — finish the loop |
| One-time credit top-up | Checkout (PaymentIntent, not subscription) | **New** small flow → credits balance |
| Per-tenant payout (donation/SaaS revenue share) | **Connect** (Express/Standard) | Scaffolding exists — activate (P4) |

Stripe is selected via the existing `PaymentProvider` abstraction; the system
already models alternates (Ko-fi, PayPal, crypto). For OSS, Stripe is optional.

### 4. The ledger as single source of truth

Generalize the (already provider-agnostic, treasury-split) donation ledger into
the canonical **billing ledger** for *all* money movements — donation, invoice,
top-up, grant, usage-debit, refund, payout. Balance changes reference ledger
entries; reconciliation, receipts (CRA-sequential numbering already present), and
reporting all read from one place. Idempotent on `(provider_type,
external_transaction_id)`, as donations already are.

### 5. Entitlements & gating

`billing_mode` + balance + budget caps resolve to an "may this tenant act now?"
decision that plugs into the **existing** `check_activity_allowed` /
activity-readiness gate and the 402/degradation circuit — so a defunded tenant
pauses ambient work (never interactive chat) exactly like a provisioning or
degraded one, with a fund-me surface. No new enforcement engine.

## Data-model changes

- **New:** `EcosystemBalance` (wallet) + balance-transaction entries (or extend
  the ledger entry-type enum to cover top-ups/grants/usage-debits).
- **New column:** `Ecosystem.billing_mode` (+ `billing_config` in cascading
  config).
- **Extend:** ledger entry types; subscription period-grant → balance credit;
  `unified_cost_records` → balance debit hook.
- **Migrations:** every schema change needs an Alembic `--autogenerate` migration
  authored in a **non-worktree checkout** (down_revision goes stale in worktrees
  → multiple-heads at merge). Sequence migrations carefully across the phases.

## Phased delivery

Effort: S/M/L. Ownership: **[code]** = buildable by Claude; **[ops]** = operator
(Stripe account + secret keys + dashboard config — financial credentials are not
enterable by the assistant by policy).

**Phase 0 — Make existing code run (the 80/20).**
- [code] Add `stripe` to `docker/requirements.txt`; rebuild api + workers. (S)
- [code] Fix the `/openapi.json` 500 (restore `/docs` + SDK introspection). (M)
- [ops] Stripe account in **test mode**; set `STRIPE_SECRET_KEY` +
  `STRIPE_WEBHOOK_SECRET` via the credential system (not env-fallback). (S)
- [ops] Create test products/prices; register webhook → prod
  `/api/webhooks/stripe/*`. (S)
- [code] Price-sync so `DonationTier.stripe_price_id` / subscription tier IDs
  reconcile to Stripe on seed/reset (no manual step each reset). (M)

**Phase 1 — Donations live.** (launch-critical for the donation model)
- [code] Compose the public donation page from existing components → `/checkout`
  → Stripe → thank-you. (M)
- [code+ops] End-to-end test-card run → webhook → ledger entry + receipt. (S)
- [ops] Flip to live keys once test passes. (S)

**Phase 2 — Subscriptions live (per-seat SaaS).**
- [code] Wire the subscription checkout page + Customer Portal entry; verify the
  `invoice.paid` → period-grant path. (M)
- [code] Make the period grant **credit the wallet** (P3 dependency, but the
  subscription model already tracks period spend). (M)
- [ops] Subscription products/prices in Stripe. (S)

**Phase 3 — Wallet + usage-based / prepaid ("insert tokens").** (the net-new core)
- [code] `EcosystemBalance` model + migration. (M)
- [code] `Ecosystem.billing_mode` + `billing_config` + the gating resolver into
  `check_activity_allowed` / 402. (M)
- [code] Balance debit hook on `unified_cost_records`; credit hooks from all
  funding sources. (M)
- [code] One-time top-up Checkout (PaymentIntent) → webhook → balance credit;
  the "insert tokens" page. (M)
- [code] Finish metered overage → Stripe Meters for subscription tenants. (M)

**Phase 4 — Connect / payouts + multi-PSP.** (post-launch)
- [code+ops] Activate Stripe **Connect** for tenants who want direct
  donation/revenue payout (fields exist; `platform_donation_fee_bps` is the
  platform's cut). (L)
- [code] Harden the `PaymentProvider` abstraction so a self-hoster can run
  donation-only / BYO-PSP / free-only. (M)

Launch-viable line: **Phases 0–2 (and the wallet basics of P3 if usage-based is
needed at launch).** Free + donation + subscription all work; payouts and full
pay-as-you-go follow.

## Security & compliance

- **PCI:** Stripe-hosted Checkout/Portal only → no card data on platform → SAQ-A
  scope. Never build a card form.
- **Credentials:** Stripe secret + webhook signing secrets live in the
  credential system (file→DB→cache), reachable only by `api`/workers that hold
  `APP_SECRET`; MCP/sidecars proxy via the HTTP secrets provider. Distinct from
  `AUTH_SECRET` / `INTERNAL_SERVICE_JWT_SECRET` trust domains.
- **Webhooks:** signature-verified (already implemented); idempotent settlement.
- **Tax/receipts:** ledger already issues sequential receipt numbers per
  ecosystem (CRA-shaped — aligns with the Canadian-public-infrastructure goal).
  Confirm charitable-vs-commercial receipting per tenant billing mode.
- **Assistant boundary:** creating the Stripe account, entering secret keys, and
  executing/refunding transactions are operator actions; the assistant scaffolds
  code and never enters financial credentials or moves money.

## Open decisions

1. **Platform Stripe account vs per-tenant Connect at launch.** Recommend
   platform-account for launch (ledger already attributes per-tenant + platform
   fee); Connect in P4.
2. **Is usage-based/prepaid needed *at* launch, or P3-after?** Drives whether the
   wallet lands pre- or post-launch.
3. **Free-tier abuse ceiling.** Free + platform-funded needs a hard `EcosystemBudget`
   cap + anti-abuse (per-tenant + global) so free tenants can't drain the platform.
4. **Default mode for new tenants** (free? donation-enabled free?).
