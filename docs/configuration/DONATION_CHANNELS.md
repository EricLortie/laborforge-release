# Donation Channels — Platform Defaults & Tenant Overrides

How LaborForge ships donation channels, and how any install redirects them to
its own accounts. The seed source of truth is
[`imports/packages/platform/system/donations.yaml`](../../imports/packages/platform/system/donations.yaml);
the operational side (receipts, refunds, ledger) is in
[`runbooks/DONATION_OPS.md`](../runbooks/DONATION_OPS.md); the system internals
are in [`architecture/DONATIONS_FOUNDATION.md`](../architecture/DONATIONS_FOUNDATION.md).

## The model in one paragraph

Everything donation-facing is a **platform default that a tenant can override**.
The shipped `donations.yaml` seeds the *admin* (platform) ecosystem with
LaborForge's own donation channels, so a fresh install can accept donations to
the project owner out of the box. Any tenant ecosystem overrides these in its
own `ecosystem.yaml` `donations:` block (or the admin UI), pointing card/crypto/
support links at their own accounts. Nothing here is a secret — every shipped
value is a **public identifier** (a payment-link URL, a Ko-fi handle, a receive
address), which is exactly why it is safe to commit.

## What ships (platform defaults)

| Channel | Type | Ships as | Routes to |
|---|---|---|---|
| Card | Stripe Payment Link | `buy.stripe.com/…` ("name your amount") | Platform owner's Stripe |
| Ko-fi | support link | `ko-fi.com/somegingerhipster` | Platform owner |
| GitHub Sponsors | support link | `github.com/sponsors/EricLortie` | Platform owner |
| Buy Me a Coffee | support link | `buymeacoffee.com/gingerhipster` | Platform owner |
| Bitcoin | crypto receive address | on-chain `bc1…`/`3…` + QR | Platform owner's wallet |
| Ethereum | crypto receive address | `0x…` (EIP-681 QR) | Platform owner's wallet |
| Solana | crypto receive address | base58 + Solana Pay QR | Platform owner's wallet |

The donate page renders these as: a **button row** (card + the three support
links) and a **Crypto tab** (BTC/ETH/SOL with scannable QR). Fixed tiers
($5/$15/$50/$100) are also shown; see *Stripe: two modes* below for how they
route.

## The config surface (`donations.yaml`)

Four blocks, all overridable per tenant:

- **`default_tiers`** — suggested amounts (slug, name, amount, currency, icon,
  color, `payment_url` *or* `stripe_price_id`, `recurrence_interval`).
- **`default_providers`** — payment channels. A provider is either a **link**
  (`payment_url` → rendered as a button) or a **crypto** row
  (`wallet_address` + `wallet_chain` + `qr_code_uri` → rendered in the Crypto
  tab). The public config splits them automatically:
  `providers.filter(p => p.payment_url)` are buttons; `crypto_addresses` (any
  row with a `wallet_address`) are the Crypto tab — so a crypto row never shows
  as a dead button.
- **`default_config`** — page copy (`page_title`, `header_text`,
  `subheader_text`, `disclaimer_text`, `thank_you_*`), `theme_color`, and the
  `show_credit_counter` / `show_countdown` toggles.
- **`overage_rates`** — unrelated to channels (subscription overage).

## Stripe: two modes, and why the shipped default is a Payment Link

Stripe donations can run two ways, and the distinction is the whole reason the
platform can "ship donating to the owner" safely:

1. **Dynamic Checkout** — the server creates a Checkout Session on the fly from
   the tier/custom amount. It reads a single **`STRIPE_SECRET_KEY`** env var
   (`donation_checkout_service.py`, `api/stripe_webhooks.py`) — *not* a
   per-tenant key (Stripe Connect is not wired yet; the `*_secret_ref` columns
   are reserved for it). This path only runs on the **platform's own
   deployment**, where the owner sets the secret in the prod env/secret store.
2. **Payment Link** — a public `buy.stripe.com/…` URL tied to the owner's
   Stripe account. It takes real card payments with **no secret key anywhere in
   the image**, so it is safe to commit and works on *any* install.

The shipped default uses **mode 2**: the Stripe provider carries a live
"customer chooses amount" Payment Link and is marked `is_primary: false` so it
renders as a public **"Pay with Card"** button. `is_primary` only controls
whether a provider is hidden from the public list
([`donation_service.py`](../../modules/services/donation_service.py) ~L226) — it
has **no effect on checkout** — so the platform's own tier/custom dynamic
Checkout (gated on `isPlatform` + the env key) is unaffected. Net result: the
platform site can use either mode; every other install gets a working card
button that routes to the owner until overridden.

> **Never ship the live Stripe *secret* key.** A `sk_live_…` secret is full
> API access to the account (charge, refund, read every customer). It goes only
> in the platform's prod env/secret store, never in the repo or image. The
> publishable key (`pk_live_`) is public and harmless but useless without the
> secret. See [`SECURITY.md`](../../SECURITY.md) and
> [`architecture/CREDENTIAL_ARCHITECTURE.md`](../architecture/CREDENTIAL_ARCHITECTURE.md).

## Crypto: receive-only, addresses are public

Crypto rows ship the owner's **receive addresses** — public by nature, so
committing them is safe (unlike a private key or seed phrase, which must never
appear anywhere). Chains shipped: Bitcoin, Ethereum, Solana — chosen because
none needs a destination tag/memo (avoid XRP/XLM-style assets that do, or funds
get stranded). `qr_code_uri` uses each chain's payment-URI scheme
(`bitcoin:…`, `ethereum:…@1`, `solana:…`) so wallet apps scan directly.

**What is *not* automated:** there is no chain watcher yet, so crypto donations
are not auto-recorded in the ledger — a donor sends to the address, and an
operator reconciles manually (see the manual-ledger recipe in
[`runbooks/DONATION_OPS.md`](../runbooks/DONATION_OPS.md)). Validate any address
before committing: BTC base58check, ETH EIP-55 checksum, SOL 32-byte decode.

## How a tenant overrides the defaults

A tenant ecosystem redirects every channel to its own accounts without touching
platform config:

```yaml
# imports/packages/platform/ecosystems/<tenant>/ecosystem.yaml
donations:
  enabled: true
  providers:
    - provider_type: stripe
      name: Pay with Card
      is_primary: false
      payment_url: "https://buy.stripe.com/<their-live-link>"
    - provider_type: kofi
      name: Ko-fi
      payment_url: "https://ko-fi.com/<their-handle>"
    - provider_type: ethereum
      name: Ethereum
      wallet_address: "0x<their-address>"
      wallet_chain: "ethereum:1"
      qr_code_uri: "ethereum:0x<their-address>@1"
  config:
    page_title: "Support Acme Coffee"
```

Runtime edits go through the admin UI / `POST /api/donations/admin/providers`
(see [`architecture/DONATIONS_FOUNDATION.md`](../architecture/DONATIONS_FOUNDATION.md)
§3). After a YAML change, reseed:

```bash
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.seed_donations import seed_donations
db = SessionLocal(); seed_donations(db); db.commit(); db.close()
"
```

## Operator checklist — standing up your own defaults

1. **Card** — create a live Stripe Payment Link ("Customers choose what to pay")
   in your dashboard; paste the `buy.stripe.com/…` URL as the Stripe provider's
   `payment_url`. (Only your own prod deployment also needs `STRIPE_SECRET_KEY`
   set in its env, for dynamic Checkout + webhook settlement.)
2. **Support links** — set the Ko-fi / GitHub Sponsors / Buy Me a Coffee
   `payment_url`s to your handles.
3. **Crypto** — paste your validated BTC/ETH/SOL receive addresses (+ matching
   `qr_code_uri`). Never a private key.
4. **Copy** — set `default_config` page title/text to your project.
5. Reseed, then load `/donate` (platform) or `/discover/<tenant>/support`
   (tenant) and confirm each button/address routes where you expect.

Verify the public config from the API:

```bash
curl -s http://127.0.0.1:17000/api/donations/public/config -H "X-Ecosystem-ID: 1" \
  | python -m json.tool
```
