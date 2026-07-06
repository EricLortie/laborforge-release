# Stripe key + webhook secret rotation

How to rotate the Stripe credentials the platform reads at runtime,
plus the Stripe-dashboard webhook endpoint configuration each
environment needs.

Scope: the **platform's own Stripe account** (the only one used at
launch under the platform-Stripe-only architecture from
`PAYMENTS_LAUNCH_PLAN.md` resolved decision #2 / option b).
Per-tenant Stripe credentials via Stripe Connect are Phase C5;
once that lands, this runbook gets a parallel "tenant key
rotation" section.

---

## Environment variables

| Var | Used by | Where it's read |
|---|---|---|
| `STRIPE_SECRET_KEY` | Stripe SDK (server-to-Stripe API calls) | `modules/api/stripe_webhooks.py:_get_stripe()`, `modules/services/donation_checkout_service.py:_get_stripe()`, `modules/services/stripe_subscription_service.py` |
| `STRIPE_WEBHOOK_SECRET` | Subscription webhook signature verification | `modules/api/stripe_webhooks.py` subscription handler |
| `STRIPE_DONATION_WEBHOOK_SECRET` | Donation webhook signature verification (falls back to `STRIPE_WEBHOOK_SECRET` if unset) | `modules/api/stripe_webhooks.py` donation handler |
| `PUBLIC_BASE_URL` | Default success/cancel URL hostname for Checkout sessions | `modules/services/donation_checkout_service.py` |

All four must be set in:
- **dev**: `docker/.env.dev` or `.env.local` (gitignored)
- **prod**: GCP Secret Manager / wherever the prod compose env loads from
- **CI**: GitHub Actions secrets (use Stripe test mode keys)

---

## Dashboard webhook configuration

Stripe needs to be told where to send webhooks. **Two endpoints, two
secrets** — keep them separate so a rotation of one doesn't blast the
other:

### Subscription webhook

- URL: `https://<your-host>/api/webhooks/stripe/subscription`
- Events to subscribe to:
  - `checkout.session.completed`
  - `customer.subscription.created`
  - `customer.subscription.updated`
  - `customer.subscription.deleted`
  - `invoice.paid`
  - `invoice.payment_failed`
- Signing secret → `STRIPE_WEBHOOK_SECRET`

### Donation webhook

- URL: `https://<your-host>/api/webhooks/stripe/donation`
- Events to subscribe to:
  - `checkout.session.completed`
  - `charge.succeeded`
  - `charge.refunded`
  - `charge.dispute.closed`
- Signing secret → `STRIPE_DONATION_WEBHOOK_SECRET`

### Per-environment hostnames

| Env | Webhook hostname | Mode |
|---|---|---|
| Local dev | `https://laborforge.local/api/...` via `stripe listen --forward-to` | test |
| Staging | `https://staging.laborforge.io/api/...` | test |
| Production | `https://laborforge.io/api/...` | live |

Local dev uses `stripe listen` (the Stripe CLI) to forward events from
Stripe to your local container without a public URL:

```
stripe listen --forward-to https://laborforge.local/api/webhooks/stripe/donation
```

The CLI prints the webhook signing secret on startup — use that for
`STRIPE_DONATION_WEBHOOK_SECRET` while you're testing locally.

---

## Rotation procedure

**Default cadence: every 90 days, or immediately on suspected leak.**

Same procedure for `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, and
`STRIPE_DONATION_WEBHOOK_SECRET`. Stripe supports overlapping
old + new keys briefly during rotation; use the overlap to do a
zero-downtime swap.

### 1. API secret key rotation

1. Stripe Dashboard → **Developers → API keys**.
2. Click **Roll key** on the active secret key.
   - Stripe generates a new key. The old key stays valid for an
     **adjustable expiry window** (default 1 hour, can extend to
     12h). Set it long enough to deploy + verify.
3. Store the new key in your secret manager (Secret Manager / Vault).
4. Deploy a new build of the api + worker containers picking up the
   new key. Restart all containers that read `STRIPE_SECRET_KEY`:
   ```
   docker compose -f docker/docker-compose.dev.yml up -d --force-recreate api worker worker-low celery-beat
   ```
5. Hit `POST /api/donations/public/checkout` against a tier in test
   mode to verify the new key works (creates a Checkout session
   without error).
6. Once verified, **revoke** the old key in Stripe Dashboard
   (don't wait for the auto-expiry; revoke explicitly to close the
   window).

### 2. Webhook signing secret rotation

Webhook secrets are per-endpoint. You can do them independently.

1. Stripe Dashboard → **Developers → Webhooks** → click the
   subscription (or donation) endpoint.
2. Under **Signing secret**, click **Roll secret**. Stripe shows the
   new secret + keeps the old one valid for a configurable window
   (default 24h, max 7 days).
3. Store the new secret in your secret manager.
4. Deploy + restart api containers picking up the new
   `STRIPE_WEBHOOK_SECRET` / `STRIPE_DONATION_WEBHOOK_SECRET`.
5. Trigger a test event from Stripe Dashboard → **Send test webhook**
   for a settlement event. Verify api logs show
   `Stripe donation webhook: checkout.session.completed (...)`.
6. Once verified, **expire** the old secret immediately in the
   Stripe dashboard (don't rely on auto-expiry).

### 3. Verification commands

After rotation, run these in order to confirm everything's wired:

```bash
# (a) api container has the new env vars loaded
docker exec laborforge-dev-api-1 sh -c 'echo "${STRIPE_SECRET_KEY:0:7}..."'
# expect: sk_test_<7-char-prefix>...  or sk_live_... for prod

# (b) Stripe SDK can authenticate
docker exec laborforge-dev-api-1 python -c "
import stripe, os
stripe.api_key = os.environ['STRIPE_SECRET_KEY']
print(stripe.Balance.retrieve()['object'])
"
# expect: balance

# (c) Donation smoke test exercises Checkout + webhook
docker exec laborforge-dev-api-1 python //app/tests/smoke_test_donation_flow.py
# expect: DONATION SMOKE — PASS — 6/6 passed
```

---

## Rollback

If a rotation breaks something (wrong key in secret manager, container
didn't pick it up, etc.):

1. Stripe Dashboard → set the **old** key/secret as active again
   (this is a click — Stripe keeps the old one alive within the
   expiry window).
2. Revert the env var in your secret manager to the old value.
3. Restart containers.
4. Diagnose the failed rotation before re-trying.

The overlap window is **why we rotate this way**: there is no point
where both old and new keys are dead. As long as you complete the
verification step before revoking the old key, rollback is trivial.

---

## Audit + monitoring

- Stripe Dashboard → **Developers → Logs** shows every API call with
  the API key prefix that made it. Use this to confirm a rotated key
  is actually being used after deploy, and to detect rogue use of an
  old key after revocation.
- Stripe Dashboard → **Developers → Webhooks** → click an endpoint →
  **Webhook attempts** shows every delivery + response. Failed
  deliveries surface here before they surface anywhere in our logs;
  this is the operator's primary debug surface for "donations are
  failing." See `DONATION_OPS.md` for the workflow.

---

## Threat model — what this rotation defends against

- **Leaked key in repo / CI logs**: rotate immediately, revoke
  the old, audit for unauthorized API calls during the leak window.
- **Compromised developer machine**: same as above; assume the dev
  had access to test-mode keys minimum.
- **Stripe-side compromise**: not really a thing — Stripe forces
  rotation if they suspect their side is compromised.
- **Insider threat / off-boarding**: rotate as part of any departure
  from the team with prod access.

What this does NOT defend against:
- **Webhook replay attacks** — Stripe webhook signatures include a
  timestamp; the SDK rejects anything older than 5 minutes. Don't
  override this default.
- **Per-tenant key bleed** — at launch we use one platform key for
  everything; tenant payouts happen off-platform. Stripe Connect
  (Phase C5) is when per-tenant keys become a thing and rotation
  becomes per-tenant.
