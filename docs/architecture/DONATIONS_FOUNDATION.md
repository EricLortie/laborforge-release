# Donations Foundation — Activation Guide

This document covers the donations / "insert credits" foundation introduced in
the donations-foundation PR. It is split into:

1. What shipped
2. **The migration step (must run before anything works)**
3. Activating each surface
4. Testing checklist
5. Provider integration recipes (Stripe, crypto, Ko-fi)

## 1. What shipped

### New ORM models (modules/_models_core.py)
- `DonationCampaign` — time-bound fundraising goals per ecosystem.
- `DonationDonor` — opt-in donor records with public-attribution flag and PII-free `to_public_dict()`.
- `DonationLedgerEntry` — provider-agnostic settlement record (the seam that lets Stripe, crypto, and Ko-fi all coexist). Treasury split: `gross_amount_usd = provider_fee_usd + platform_fee_usd + tenant_payout_usd`.
- `DONATION_LEDGER_STATES` constant: `pending`, `settled`, `refunded`, `chargeback`, `voided`, `failed`.

### Field additions
- `DonationTier.recurrence_interval` — `"once"` (default) | `"weekly"` | `"monthly"` | `"yearly"`.
- `PaymentProvider.wallet_address`, `.wallet_chain`, `.qr_code_uri` — crypto-ready.
- `Ecosystem.stripe_connected_account_id`, `.stripe_connected_account_status`, `.platform_donation_fee_bps` — Stripe Connect groundwork (dormant until onboarding flow ships).

### New services
- `DonationCampaignService` — CRUD + cached-aggregate recompute.
- `DonationDonorService` — opt-in records + high-score donor wall.
- `DonationLedgerService` — settlement, refund/chargeback, treasury split, summary.
- `DonationService.get_credit_counter()` — live "CREDITS REMAINING" payload (admin = aggregated provider balances; tenant = total raised).

### New public API endpoints (under `/api/donations/`)
- `GET /public/config?ecosystem_slug=…` — now accepts a slug for per-tenant lookup.
- `GET /public/campaigns`, `/public/campaigns/{slug}`, `/public/campaigns/{slug}/progress`
- `GET /public/donor-wall?order=amount|recent&campaign_id=…`
- `GET /public/credits` — credit counter
- `POST /public/donor-opt-in` — create donor before checkout (returns `donor_id`; pass it as Stripe `metadata.donor_id`).

### New admin API endpoints
- `GET/POST/PUT/DELETE /admin/campaigns[/{id}]`
- `GET /admin/ledger`, `/admin/ledger/summary`, `POST /admin/ledger/{id}/refund`
- `GET /admin/donors`

### Stripe webhook
- New endpoint `POST /api/webhooks/stripe/donation` for one-time donation events.
  Handles `checkout.session.completed`, `charge.succeeded`, `charge.refunded`,
  `charge.dispute.closed`. Uses `STRIPE_DONATION_WEBHOOK_SECRET` env (falls
  back to `STRIPE_WEBHOOK_SECRET`).
- Stripe metadata keys recognized: `ecosystem_id`, `donation_tier_id`,
  `donation_campaign_id`, `donor_id`, `donation_provider_id`.

### Frontend
- New components: `DonorWall`, `CreditsCounter`, `CampaignProgress` under
  `src/components/donations/`.
- `InsertTokensPage` accepts an `ecosystemSlug` prop or route param, wires the
  three new components, and now passes `ecosystem_slug` to all donation API
  calls so per-tenant pages "just work".
- New routes:
  - `/discover/:ecosystemSlug/support` (public per-tenant)
  - `/discover/:ecosystemSlug/insert-tokens` (alias)

### Tests
- `tests/unit/donations/test_donation_ledger_service.py` — treasury split, idempotency, refund, chargeback, no-FX-pending.
- `tests/unit/donations/test_donation_donor_service.py` — get-or-create, public wall.
- `tests/unit/donations/test_donation_campaign_service.py` — progress math.

---

## 2. Migration

Migration `d04ab1e0f5e3_donations_campaigns_donors_ledger.py` ships in this PR
and chains off `348dbca685ab` (chunk-1b head, currently the alembic head on
main). To apply:

```bash
docker exec laborforge-dev-api-1 alembic upgrade head
```

### Parallel-merge note

If subsequent schema-hygiene chunks (4 onwards) merge to main BEFORE this PR,
this migration will sit one parent behind. There are two resolutions, both
fine:

1. **Re-rebase the down_revision** — flip `down_revision` from `348dbca685ab`
   to whatever the new alembic head is on main, then push. This keeps the
   chain linear and is preferred when the chunks haven't shipped to dev yet.
2. **Alembic merge** — `alembic merge -m "merge donations and chunk-N heads"
   d04ab1e0f5e3 <other_head>`. Use this when both heads have already been
   applied to a live DB.

There are **no DDL conflicts** with any chunk 1-3: this PR adds **new** tables
that already follow the post-1b convention (CASCADE on every `ecosystem_id`
FK, `index=True` on multi-tenant lookup keys). Chunks 4-9 don't touch any
donation tables based on their stated scope.

---

## 3. Activating each surface

### Per-tenant donation page

A tenant ecosystem `acme-coffee` with donations enabled now has a public donation page at:

```
/discover/acme-coffee/support
```

The tenant must:

1. Have a `DonationConfig` row for their ecosystem with `is_enabled=true`.
2. Have at least one enabled `DonationTier`.
3. (Optional) Configure `PaymentProvider` rows for non-Stripe channels.

Seed a fresh tenant from the platform defaults:

```bash
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.seed_donations import seed_donations_for_ecosystem
db = SessionLocal()
print(seed_donations_for_ecosystem(db, ecosystem_id=<ID>, enable=True))
db.close()
"
```

### Live credit counter

Toggle `DonationConfig.show_credit_counter = true`. The component pulls
`/api/donations/public/credits`:

- For the **admin** ecosystem: aggregates real-time LLM provider credit balances
  via `ProviderCreditService` (currently OpenRouter only — extend
  `_CREDIT_CHECKERS` to add more).
- For **tenant** ecosystems: returns total settled donation USD ("amount raised").

### Campaign progress bar

Create a campaign via the admin API (or UI once an admin form ships):

```bash
curl -X POST https://your-host/api/donations/admin/campaigns \
  -H "X-Ecosystem-ID: <id>" \
  -H "Cookie: <session>" \
  -H "Content-Type: application/json" \
  -d '{
    "slug": "winter-2026",
    "name": "Help Us Survive Winter 2026",
    "target_amount": 5000,
    "ends_at": "2026-03-31T23:59:59Z",
    "is_featured": true
  }'
```

The first active campaign auto-renders on the donation page.

### Donor wall

A donor must:
1. POST `/api/donations/public/donor-opt-in` with `public_attribution: true`.
2. Have at least one settled `DonationLedgerEntry`.

To make this real, the frontend opt-in step must run **before** the user clicks the
Stripe payment link, and the returned `donor_id` must be stamped into the
Stripe Payment Link metadata as `donor_id`. (The simplest path: a small modal
on tier-click that asks "want to be on the wall?" before redirecting.)

---

## 4. Testing checklist

After running the migration:

```bash
# Unit tests (new)
docker exec laborforge-dev-api-1 pytest tests/unit/donations/ -v

# Whole suite, smoke
docker exec laborforge-dev-api-1 pytest tests/unit/ -v --tb=short

# Frontend build (catches type errors)
docker compose -f docker/docker-compose.dev.yml build frontend
```

Manual smoke (after `docker compose up -d`):

1. Visit `http://laborforge.local/insert-tokens-to-continue` → existing platform page should still render.
2. Visit `http://laborforge.local/discover/<tenant-slug>/support` → tenant donation page renders with that tenant's tiers.
3. Toggle `show_credit_counter` for admin ecosystem in DB → counter shows OpenRouter balance (or `--` if no API key).
4. Create a campaign via admin API → progress bar appears.
5. POST to `/api/donations/public/donor-opt-in`, then manually `INSERT` a
   ledger entry pointing at that donor → donor wall appears.
6. Stripe webhook test:
   ```bash
   stripe listen --events checkout.session.completed,charge.succeeded \
     --forward-to https://your-host/api/webhooks/stripe/donation
   stripe trigger checkout.session.completed
   ```

---

## 5. Provider integration recipes

> **Shipped platform defaults live in
> [`imports/packages/platform/system/donations.yaml`](../../imports/packages/platform/system/donations.yaml).**
> LaborForge now seeds real channels — a live Stripe Payment Link, Ko-fi,
> GitHub Sponsors, Buy Me a Coffee, and BTC/ETH/SOL receive addresses — so a
> fresh install can take donations to the owner out of the box. What ships, the
> config surface, the Stripe-Payment-Link-vs-Checkout distinction, and how a
> tenant overrides it all is documented in
> [`configuration/DONATION_CHANNELS.md`](../configuration/DONATION_CHANNELS.md).
> The recipes below are the underlying mechanics.

### Stripe (existing, now ledger-aware)

Configure your Payment Links / Checkout Sessions with these `metadata` keys:

| Key                       | Required | Notes                                          |
|---------------------------|----------|------------------------------------------------|
| `ecosystem_id`            | yes      | Recipient ecosystem id                         |
| `donation_tier_id`        | no       | Links the ledger entry to a tier              |
| `donation_campaign_id`    | no       | Attributes to a campaign                       |
| `donor_id`                | no       | From `/public/donor-opt-in` response           |
| `donation_provider_id`    | no       | The PaymentProvider row                        |

Refunds and disputes are handled by the existing webhook (charge.refunded,
charge.dispute.closed).

### Crypto (Bitcoin / Ethereum / Solana / Lightning)

**Config is now shipped** — BTC/ETH/SOL receive addresses seed as platform
defaults and render in the donate page's Crypto tab (address + scannable QR).
What is *not* yet automated is **settlement**: there is no chain watcher, so a
crypto donation is not auto-recorded in the ledger — an operator reconciles it
manually (manual-ledger recipe in
[`runbooks/DONATION_OPS.md`](../runbooks/DONATION_OPS.md)). To finish the
automated path:

1. A `PaymentProvider` row with `provider_type` in `{"bitcoin","ethereum","solana","lightning"}`,
   `wallet_address`, `wallet_chain`, and an EIP-681 / Solana Pay / lightning
   invoice in `qr_code_uri` — **already seeded for the platform defaults**
   (validate any new address: BTC base58check, ETH EIP-55, SOL 32-byte decode).
2. Stand up a watcher (Celery task) per chain that polls the chain or listens
   to a node for transactions to that wallet.
3. On confirmation, call:
   ```python
   DonationLedgerService(db, ecosystem_id).record_settlement(
       provider_type="ethereum",
       external_transaction_id=tx_hash,
       gross_amount=amount_eth,
       currency="ETH",
       gross_amount_usd=amount_usd_at_block_time,  # via a price oracle
       fx_rate_to_usd=eth_usd_rate,
       provider_id=provider_row.id,
       donor_id=donor_id_from_memo_field,  # if available
       campaign_id=campaign_id_from_memo,
   )
   ```
4. The ledger row goes straight to `state="settled"` and the donor wall /
   campaign progress refresh on next read.

### Ko-fi / GitHub Sponsors / Buy Me a Coffee / etc.

These ship as `payment_url` provider rows (rendered as buttons that link out) —
LaborForge's own handles are seeded as the platform defaults. They have no API
integration, so settlement is off-platform: donations land in the owner's Ko-fi/
Sponsors/BMAC account and are reconciled with a manual ledger entry when needed
(see [`runbooks/DONATION_OPS.md`](../runbooks/DONATION_OPS.md) → *Manual ledger
entry*).

---

## What's intentionally NOT in this PR

- **Alembic migration** (must be autogenerated from main — see §2).
- **CRA tax-receipt PDF generation** — receipt_number column is in the schema; PDF generator is its own concern.
- **Stripe Connect onboarding flow** — the `stripe_connected_account_id` column is in place; the actual OAuth dance / payout split was deferred.
- **Crypto watcher Celery tasks** — schema is ready, the watcher loop is its own follow-up.
- **8-bit sound effects** — needs audio assets.
- **Bilingual i18n** — donation copy is still English-only; treat as a follow-up.
- **Embeddable widget** — for a "donate to me" widget on third-party sites (later).

These are tracked as natural next steps; the schema and seams are in place to
ship them without further migrations.
