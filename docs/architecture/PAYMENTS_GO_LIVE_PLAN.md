# Payments go-live execution plan (donations)

**Status:** ready to execute — Phase 1 prep is keyless and can start immediately
**Owner:** Eric + Claude
**Created:** 2026-06-18
**Supersedes for execution:** the "Launch readiness" section of
[`PAYMENTS_LAUNCH_PLAN.md`](PAYMENTS_LAUNCH_PLAN.md) (that doc stays the
strategic roadmap; this doc is the concrete go-live runbook + deferred-phase
breakdown). Audit that produced it: memory `project_donations_prod_readiness`.

---

## Objective

Get the **platform's own donations** (`ecosystem_id = 1`) accepting and
recording real money on prod, with the work sequenced so that **all keyless
engineering is done first**, leaving a single clean hand-off: Eric supplies
keys + a few facts → we wire them in → verify in Stripe **test** mode →
flip to **live**.

Per-tenant Stripe (each tenant using their own Stripe account through the
platform) is **explicitly deferred** to Phases 2–3 below, with the schema
already reserved for it. At launch, tenants keep using their own external
payment links (Ko-fi / Patreon / their own Stripe Payment Link) — unchanged.

---

## Current state (grounded)

The backend money path is **built, mounted, and tested**: Stripe Checkout
session creation ([`donation_checkout_service.py`](../../modules/services/donation_checkout_service.py)),
webhook settlement/refund/dispute → ledger
([`stripe_webhooks.py`](../../modules/api/stripe_webhooks.py)), gapless
per-ecosystem receipt numbering, admin CRUD + re-issue endpoint, ops runbooks.

The gap to live transactions is **three things** (none architectural):

1. `STRIPE_*` env vars are not wired into the prod container (the `api`
   service uses an explicit `environment:` allowlist, not `env_file`, so a
   `.env` value never reaches the process).
2. The donate page never calls the built `/public/checkout` endpoint — it
   only `window.open`s a `payment_url`, which is `null` by default, so a tier
   click is a silent no-op.
3. No receipt email is sent on settlement (a receipt *number* is assigned;
   no email goes out).

Plus cleanup: misleading secret-config docs (`lf secrets` doesn't exist; the
`api_key_secret_ref` is never read), a recurring-tier UI gap, and a
`PUBLIC_BASE_URL` vs `LABORFORGE_PUBLIC_BASE_URL` env-name mismatch.

---

## Guiding decisions (locked for this plan)

| # | Decision | Rationale |
|---|---|---|
| D1 | **Platform launch uses the OS env var** (`STRIPE_SECRET_KEY`) — not the credential service. | Matches the code as written; fastest path; one platform account. Per-tenant key resolution is Phase 2. |
| D2 | **Dynamic Checkout is scoped to the platform ecosystem only.** Tenant donate pages stay on the external-link path. | Routing a tenant through the platform key lands their money in the *platform* account with no payout rail — the exact custody problem we're avoiding. Hard guardrail in the frontend wire. |
| D3 | **Redirect-to-hosted-Checkout** (no Stripe.js / publishable key on the frontend). | The endpoint returns a Stripe-hosted `checkout_url`; the page just navigates to it. Keeps the only secrets server-side. |
| D4 | **0% platform fee at launch** (`platform_donation_fee_bps` default 0). | Carried over from `PAYMENTS_LAUNCH_PLAN.md` decision #2. |
| D5 | **One-time donations only.** Recurring tiers are hidden/"coming soon" in UI. | Carried over from decision #1. Webhook ignores `customer.subscription.*`. |
| D6 | **Recommended email provider = Gmail API (`google_mail`).** | Already `is_active: true`, OAuth-backed, reuses your `admin@laborforge.io` Workspace + the `GOOGLE_OAUTH_*` creds already in prod compose. Postmark (the doc's `production_defaults`) is the alternative but needs a seeder fix to resolve its token — more work. Final call is config-time, doesn't block prep. |

---

## Recommended execution order

The keyless engineering (step 1) has **no dependency on you** and proceeds now,
in parallel. Your config (step 2) is the single mid-point "swoop." Steps 3–4 we
do together once keys are in.

1. **Claude, now (zero inputs):** T1 env wiring ✅ → T5 config cleanup → T2
   donate-page Checkout wire → T3 receipt composer + hook → T4 recurring guard
   → T6 tests. (Email default flip is a one-liner staged for your provider pick.)
2. **Eric, midpoint swoop (one sitting):** confirm/create the platform Stripe
   account → drop **Stripe TEST keys** + the chosen **email credential**
   (Gmail OAuth connect *or* Postmark token) into config → pick the email
   provider → register the donation webhook endpoint in the Stripe dashboard.
3. **Together — verify in TEST mode:** donation smoke + a real test-card
   donation → assert ledger row + receipt email.
4. **Flip to LIVE:** swap in live Stripe keys + live webhook secret in the prod
   secret store; smoke a $1 real donation; refund it to prove the refund path.

Everything in step 1 stays in flight regardless of when step 2 lands.

---

## Phase 1 — Platform donations go-live  ⬅ ACTIVE

### 1A. Keyless engineering (Claude does now — no keys required)

Each task is independently committable. All are verifiable in Stripe **test**
mode; none need live credentials.

| ID | Task | Files | Acceptance |
|----|------|-------|------------|
| **T1** | Wire `STRIPE_*` env vars into both composes + document them | [`docker/docker-compose.yml`](../../docker/docker-compose.yml) (api `environment:`), [`docker-compose.dev.yml`](../../docker/docker-compose.dev.yml), [`docker/env.template`](../../docker/env.template) | `STRIPE_SECRET_KEY` / `STRIPE_WEBHOOK_SECRET` / `STRIPE_DONATION_WEBHOOK_SECRET` pass through `${VAR:-}`; documented in template with test-vs-live note. Worker left out (doesn't call Stripe). |
| **T2** | Frontend Checkout wire + null-`payment_url` fallback, **platform-scoped** | [`frontend/src/api/donations.ts`](../../frontend/src/api/donations.ts) (`createCheckoutSession()`), [`InsertTokensPage.tsx`](../../frontend/src/pages/InsertTokensPage.tsx) (tier + custom-amount handlers) | Platform tier with no `payment_url` → POST `/public/checkout` → `window.location.href = checkout_url`. Tenant pages still `window.open(payment_url)` only (D2). External `payment_url` still wins when present. |
| **T3** | Receipt-email service + webhook hook | new `modules/services/donation_receipt_email_service.py`, hook in [`stripe_webhooks.py`](../../modules/api/stripe_webhooks.py) after `assign_receipt_number_for_entry` (≈L305); likely a small `modules/tasks/donation_tasks.py` celery task so the webhook stays fast | On settlement with a donor email, a themed receipt (using `DonationConfig.thank_you_*` + receipt number) is enqueued + sent via `EmailService.send_email`. Best-effort: failure never breaks the webhook ack. No-email donors are skipped cleanly. |
| **T4** | Recurring-tier UI guard | [`InsertTokensPage.tsx`](../../frontend/src/pages/InsertTokensPage.tsx) | `recurrence_interval` in {monthly, yearly, weekly} → tier hidden (or "coming soon" badge). One-time tiers unaffected. |
| **T5** | Cleanup misleading config | [`donations.yaml`](../../imports/packages/platform/system/donations.yaml) provider comment, `DonationsProvidersSection` help text, `PUBLIC_BASE_URL`→`LABORFORGE_PUBLIC_BASE_URL` in [`donation_checkout_service.py:223`](../../modules/services/donation_checkout_service.py#L223) | Docs/UI describe the **env-var** mechanism (no `lf secrets`, no silently-ignored `api_key_secret_ref` for platform). Checkout reads the env var the platform actually sets. |
| **T6** | Tests + smoke | extend [`tests/smoke_test_donation_flow.py`](../../tests/smoke_test_donation_flow.py); a frontend test for the checkout wire | Smoke exercises config → checkout (test-mode/mocked) → simulated webhook → ledger row + receipt number + email enqueued. Green. |
| **T7** | (optional) DoD doc | new `docs/architecture/DONATIONS.md` | Reflects the launched surface (closes a `PAYMENTS_LAUNCH_PLAN.md` DoD item). |

### 1B. Inputs required from Eric  ⬅ THE HAND-OFF

Nothing in 1A is blocked on these. They unblock 1C/1D.

| ID | Input | When | Notes |
|----|-------|------|-------|
| **I1** | Stripe **test-mode** secret key (`sk_test_…`) | to verify 1A end-to-end | Lets us prove the whole flow before any live money. |
| **I2** | Stripe **live-mode** secret key (`sk_live_…`) | at flip (1D) | Goes only into the prod secret store, never the repo. |
| **I3** | Donation webhook **signing secret** (`whsec_…`) | per env | Generated when the webhook endpoint is registered in the Stripe dashboard (I can guide; local dev gets one from `stripe listen`). |
| **I4** | Prod public **hostname** (e.g. `laborforge.io` or the Canadian-relaunch domain) | before 1D | Used for the webhook URL + Checkout success/cancel URLs. |
| **I5** | Platform **email provider** confirmation | before T3 ships usefully | Is there a verified-from-address `EmailProvider` (default+active) on the admin ecosystem? If not, which provider + creds. Without it, receipts compose but can't send. |
| **I6** | Platform **Stripe account** ownership | before I1 | Confirm the account exists and who controls the dashboard (needed for webhook registration + going live). |

### 1C. Wire & verify in TEST mode (after I1, I3–I5)

1. Put `sk_test_…` + the test `whsec_…` into the dev env; bring up `api`.
2. `stripe listen --forward-to https://laborforge.local/api/webhooks/stripe/donation` (prints the test webhook secret).
3. Run the donation smoke test + a manual click-through on `/insert-tokens-to-continue`: pick a tier → redirected to Stripe test Checkout → complete with a test card → land back on success URL.
4. Confirm: `DonationLedgerEntry` row `state=settled`, `receipt_number` stamped, receipt email delivered, donor wall/campaign totals updated.
5. Verification commands already exist in [`STRIPE_KEY_ROTATION.md`](../runbooks/STRIPE_KEY_ROTATION.md#L128) (`stripe.Balance.retrieve()`, smoke).

### 1D. Flip to LIVE (ops — Eric/Claude together)

1. **Eric (Stripe dashboard):** create the platform's live products/tiers; register the live donation webhook → `https://<I4>/api/webhooks/stripe/donation` (events: `checkout.session.completed`, `charge.succeeded`, `charge.refunded`, `charge.dispute.closed`); copy the live `whsec_…`.
2. Put `sk_live_…` + live `whsec_…` into the **prod** secret store; redeploy `api`.
3. Confirm platform `DonationConfig.is_active=True` and an active Stripe `PaymentProvider` after seed.
4. Smoke a **real** $1 donation; confirm ledger + receipt; refund it from the dashboard; confirm the refund webhook flips the row.
5. Done — platform accepts money.

### Definition of done (Phase 1)

- [ ] `/insert-tokens-to-continue` tier click → Stripe Checkout → settled ledger row via webhook, receipt number assigned
- [ ] Receipt email fires within ~60s of settlement
- [ ] Recurring tiers hidden/"coming soon"; no silent no-op clicks
- [ ] Refund + dispute paths verified against the live account
- [ ] Smoke green on a fresh reset+seed; no misleading secret-config docs remain

---

## Phase 1E — Transactional email enablement  ⬅ part of go-live

Receipt emails (T3) and every other platform notification ride the existing
`EmailService` → per-ecosystem `EmailProvider` path. It has **never sent**
because **no provider row is marked `is_default: true`** (the default lookup in
[`email_service.py`](../../modules/services/email_service.py) requires
`is_default AND is_active`), and the active providers aren't OAuth-connected.

**Verified reality (the YAML comments are misleading):**
- The seeder ([`seed_complete_database.py:3514`](../../modules/seed_complete_database.py#L3514))
  stores `connection_config` **verbatim** — it does **not** expand
  `${SENDGRID_API_KEY}` / `${MAILGUN_API_KEY}` / `${POSTMARK_SERVER_TOKEN}`. So
  the API-key providers are non-functional as seeded (the key becomes the
  literal string `"${…}"`). Using one needs the real token pasted into
  `connection_config` (admin UI) or a small seeder fix.
- `google_mail` + `microsoft_mail` are `is_active: true`, OAuth-backed; tokens
  come from an OAuth connect flow or seed tokens in `config/api_keys.yaml`.

**Recommended — Gmail API via `google_mail`** (decision D6):
- **Keyless prep (Claude):** flip `google_mail` `is_default: true` in the seed
  (staged with your pick); build the receipt composer (T3) provider-agnostically;
  confirm the OAuth scopes include `gmail.send`.
- **Your config step:** OAuth-connect `admin@laborforge.io` once (consent), or
  drop a seed token in `api_keys.yaml`; confirm the from-address.

**Alternative — Postmark** (`production_defaults`, best transactional
deliverability): needs a small seeder change to resolve the server token from a
real source + a verified sender signature. Pick only if volume deliverability
outweighs reusing existing Google infra.

**DECISION NEEDED (config-time, non-blocking): Gmail vs Postmark.**

---

## Phase 2 (DEFERRED) — Per-tenant Stripe via direct API keys  *(= `PAYMENTS_LAUNCH_PLAN.md` Phase C5)*

**Goal:** a tenant uses **their own Stripe account** through the platform UI —
the platform creates Checkout sessions against the tenant's key and verifies
that tenant's webhooks. Money lands in the tenant's account directly.

**Schema already reserved:** `PaymentProvider.api_key_secret_ref` +
`webhook_secret_ref` (per-ecosystem provider rows). No migration needed.

**What to build:**
- `modules/services/stripe_client_factory.py` — return a Stripe client keyed to an ecosystem: resolve `api_key_secret_ref` via `UnifiedCredentialService`/`EcosystemSecret`, **fall back to the platform env key**. Migrate all three SDK call sites ([checkout](../../modules/services/donation_checkout_service.py#L68), [donation webhook](../../modules/api/stripe_webhooks.py#L36), [subscription service](../../modules/services/stripe_subscription_service.py#L35)) onto it.
- **Per-tenant webhook secret resolution** — today the webhook verifies with one platform secret. Need either per-tenant endpoints (URL carries the ecosystem) or account-id → secret lookup, plus a real way to *store* the secret.
- **A real secret-entry path** — admin "paste your Stripe key" UI that writes an `EcosystemSecret`, and/or an actual `lf secrets` CLI (neither exists today; T5 removes the misleading references).
- Lift the D2 frontend guardrail for tenants that have a configured key.

**Prerequisites:** Phase 1 live; a pilot tenant that wants Stripe-direct.

---

## Phase 3 (DEFERRED) — Stripe Connect + tenant payouts  *(= `PAYMENTS_LAUNCH_PLAN.md` Phase C4)*

**Goal:** platform-mediated payments with automatic split + payout to the
tenant's connected account (the alternative to Phase 2 where the platform
*does* sit in the money path, but cleanly, with `application_fee_amount`).

**Schema already reserved:** `Ecosystem.stripe_connected_account_id`,
`stripe_connected_account_status`, `platform_donation_fee_bps` (the fee math
is already consumed in [`donation_ledger_service.py:172`](../../modules/services/donation_ledger_service.py#L172); the rest is unused).

**What to build:** Connect Express onboarding page + `account.updated`
webhook; `application_fee_amount` on Checkout for tenant-scoped donations;
populate `platform_fee_usd` / `tenant_payout_usd` from the payout response;
reconciliation. Heavier than Phase 2 (custody/regulatory posture, KYC via
Connect).

**Prerequisites:** Phase 1 live; decision on whether the platform wants to
hold tenant money at all (Phase 2 avoids it; Phase 3 embraces it for tenants
who prefer a single managed experience).

---

## Phase 4 (DEFERRED) — Adjacent surfaces

Already specced in [`PAYMENTS_LAUNCH_PLAN.md`](PAYMENTS_LAUNCH_PLAN.md); not
on the donation critical path:

- **Recurring donations** (A+1) — handle `customer.subscription.*`, un-hide monthly/yearly tiers.
- **Subscriptions** (Phase B) — service layer mostly shipped; needs tier YAML + UI; webhook already mounted.
- **Per-action billing / credits** (Phase C1–C3) — pay-gate `placeholder_only=false`, credit balances, top-up, satisfier chain.

---

## Risks & guardrails

- **Custody trap (D2):** never route a *tenant* through the platform Checkout key — their money would land in the platform account with no payout. The frontend wire (T2) must gate dynamic Checkout to `ecosystem_id == 1`.
- **Webhook attribution:** every settlement needs `metadata.ecosystem_id`. The dynamic Checkout path sets it automatically; any hand-made Payment Link must set it manually or the event is ignored ("no ecosystem context").
- **Webhook speed:** keep the handler fast (enqueue the receipt email rather than sending inline) so Stripe gets a prompt 2xx and doesn't retry.
- **Receipt gaplessness:** receipt numbers are a per-ecosystem gapless sequence; re-issues burn the next integer (audited). Don't hand-edit.
- **PIPEDA / donor wall:** opt-in default stays `public_attribution=false`; launch is explicitly **not** tax-deductible (disclaimer stays).
- **Secrets:** live keys go only into the prod secret store; never the repo or `api_keys.yaml` (seed-time, gitignored, and not read by the SDK anyway).

---

## Consolidated "what I need from Eric" checklist

```
[ ] I1  Stripe TEST secret key (sk_test_…)         → so I can verify everything now
[ ] I6  Confirm platform Stripe account + owner    → needed before I1 is meaningful
[ ] I5a Email provider choice: Gmail or Postmark    → picks which credential path
[ ] I5b Email credential:
          • Gmail   → OAuth-connect admin@laborforge.io (consent) or seed token
          • Postmark→ server token + verified sender signature
[ ] I5c Confirm from-address (e.g. admin@laborforge.io)
[ ] I4  Prod hostname (laborforge.io / CA domain)  → webhook + success/cancel URLs
[ ] I3  Donation webhook signing secret (whsec_…)  → from dashboard at registration
[ ] I2  Stripe LIVE secret key (sk_live_…)         → at flip only, into prod secret store
```

Smallest set to prove the whole flow in test mode: **I1 + I5a/b + I6**. The
rest (I2, I3, I4) is the live-flip.

Everything in **1A (T1–T7)** proceeds in parallel with zero inputs. Hand me
**I1 + I5 + I6** and we can prove the full flow end-to-end in test mode; the
rest is the live-flip.
