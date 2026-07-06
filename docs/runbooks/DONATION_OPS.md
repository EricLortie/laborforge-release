# Donation operations runbook

Day-2 operator workflows for the donations surface. Sister doc to
`STRIPE_KEY_ROTATION.md` (which covers credentials) — this one
covers what happens when a donor or operator notices something
off.

Audience: anyone with ecosystem-admin or superuser access to the
admin UI / database.

---

## Index

- [Donor didn't get a receipt](#donor-didnt-get-a-receipt)
- [Donor wants a corrected receipt](#donor-wants-a-corrected-receipt)
- [Donor wants to be removed from the donor wall](#donor-wants-to-be-removed-from-the-donor-wall)
- [Donor disputes a charge / asks for refund](#donor-disputes-a-charge--asks-for-refund)
- [Webhook deliveries failing in Stripe Dashboard](#webhook-deliveries-failing-in-stripe-dashboard)
- [Auditing the ledger](#auditing-the-ledger)
- [Manual ledger entry (off-Stripe donation)](#manual-ledger-entry-off-stripe-donation)

---

## Donor didn't get a receipt

**Symptom**: donor says "I donated $X yesterday and never got an
email."

**Diagnosis**:

1. Find the ledger entry. Two paths:
   - `GET /api/donations/admin/ledger?donor_id=<id>` if you know
     the donor id
   - `GET /api/donations/admin/donors?email=<donor_email>` to find
     the donor record + its ledger entries
2. Inspect the entry:
   - `state` — if `pending`, settlement never landed → see
     "Webhook deliveries failing" below
   - `receipt_number` — if `NULL`, the sequencer call failed
     (rare) → re-issue with the endpoint below
   - `receipt_issued_at` — if set but they didn't get the email,
     check the comms dispatch log

**Resolution**: if `receipt_number` is set but the email didn't
arrive, **re-issue the receipt** — this also re-sends the email
(once the receipt-email service ships in the L2 PR; for now,
manual re-send via `email_service`):

```
POST /api/donations/admin/ledger/{entry_id}/reissue-receipt
```

The new receipt_number burns the next integer in the gapless
sequence; the previous number becomes orphaned but is **not**
re-used. This matches CRA / tax-deductible compliance semantics:
re-issued receipts are auditable operator actions.

The endpoint logs the operator's email + the new receipt number;
search api logs for `re-issued receipt for ledger entry` to find
all re-issuances.

---

## Donor wants a corrected receipt

**Symptom**: donor name was misspelled, email was wrong, etc.

**Resolution**: update the donor row, then re-issue:

```
PUT /api/donations/admin/donors/{donor_id}  # fix display_name / email
POST /api/donations/admin/ledger/{entry_id}/reissue-receipt
```

The new receipt embeds the corrected donor info. Both old + new
receipts technically exist for audit; the donor only sees the
new one (the email re-sends to the corrected address).

---

## Donor wants to be removed from the donor wall

**Symptom**: donor opted into `public_attribution` but changed
their mind.

**Resolution**:

```
PUT /api/donations/admin/donors/{donor_id}
{"public_attribution": false}
```

The donor wall query filters on `public_attribution=true`; flipping
this hides them immediately on next page render.

The ledger entries themselves stay (financial records aren't
removable on donor request — this is consistent with PIPEDA's
allowance for retention of records required by law). Only the
public display flag changes.

For **full PIPEDA / GDPR deletion** (the donor wants their email +
name purged entirely, not just hidden), the workflow is heavier
and out of scope for this runbook — track it through the platform's
general data-deletion procedure (TBD as part of pre-launch
compliance work).

---

## Donor disputes a charge / asks for refund

**Symptom**: donor emails asking for a refund, OR Stripe sends
a dispute notification.

**Resolution depends on the path**:

### Voluntary refund (donor asks nicely)

1. Issue the actual refund in Stripe Dashboard → **Payments** →
   find the charge → **Refund**.
2. Stripe fires `charge.refunded` → our webhook handler flips the
   ledger row to `state="refunded"`, zeroes the tenant_payout,
   triggers cache recompute on campaigns + donor totals.
3. **Verify**: `GET /api/donations/admin/ledger/{entry_id}` —
   expect `state="refunded"` + `tenant_payout_usd=0`.
4. Receipt stays issued (it's an audit record of what happened,
   not a tax-deductible claim).

### Stripe-initiated dispute (chargeback)

1. Stripe fires `charge.dispute.created` (not currently handled —
   log only). Operator gets emailed by Stripe.
2. Decide whether to contest or accept. Stripe Dashboard →
   **Disputes** for the workflow.
3. When the dispute closes, Stripe fires `charge.dispute.closed`:
   - If status=`lost` or `needs_response`: webhook handler treats
     it as a refund (ledger flips to `refunded`).
   - If status=`won`: webhook handler logs but doesn't change the
     ledger (the merchant kept the money).

### Manual / non-Stripe donation refund

For Ko-fi / crypto / wire-transfer donations that weren't routed
through Stripe — refund happens off-platform. Record the refund in
the ledger manually:

```
POST /api/donations/admin/ledger/{entry_id}/refund?reason=<reason>
```

This flips the ledger state without involving Stripe.

---

## Webhook deliveries failing in Stripe Dashboard

**Symptom**: Stripe Dashboard → **Developers → Webhooks** → endpoint
shows red attempts. OR a donor reports a settled-on-Stripe donation
that never appeared in your ledger.

**Diagnosis**:

1. Stripe Dashboard → **Developers → Webhooks** → click the donation
   endpoint.
2. Look at **Recent attempts**. Failed attempts show the HTTP
   status + response body our server returned.

Common patterns:

| Status | Likely cause |
|---|---|
| 400 — "Invalid signature" | `STRIPE_DONATION_WEBHOOK_SECRET` is wrong or missing in the api container. Check env var; see `STRIPE_KEY_ROTATION.md`. |
| 500 — "Webhook secret not configured" | Same — env var literally missing. |
| 503 — "Stripe integration not available" | Stripe SDK isn't installed in the container. Rebuild. |
| 200 — "no ecosystem context" | The Checkout session was created without `metadata.ecosystem_id`. **This is a bug in whoever created the session**, not the webhook. Trace back to who/what created the session. |
| 200 — "missing amount" | Malformed event. Stripe shouldn't send these in practice; investigate. |
| 5xx — timeout | API container hung or crashed mid-request. Stripe will auto-retry up to 3 days; you have time. |

**Stripe retries failed deliveries** up to 3 days with exponential
backoff. Most transient failures self-heal. For persistent failures,
you can **manually re-trigger** any failed event from the Stripe
Dashboard → **Resend**.

After fixing the root cause (e.g. setting the correct webhook
secret), re-send any failed events from Stripe Dashboard to backfill
missing ledger rows.

---

## Auditing the ledger

The complete settlement audit trail lives in `donation_ledger_entries`.
Each row carries:

- `provider_type` + `external_transaction_id` — pin to the
  upstream payment system's identifier (unique constraint)
- `gross_amount` + `currency` — what the donor paid
- `gross_amount_usd` + `fx_rate_to_usd` — USD-normalized
- `provider_fee_usd` — Stripe's cut
- `platform_fee_usd` — our cut (0 at launch per resolved decision #2)
- `tenant_payout_usd` — what should land in the tenant's bank account
- `state` — `pending|settled|refunded`
- `receipt_number` + `receipt_issued_at` — gapless per-ecosystem
  per-year sequence
- `settlement_metadata` — full Stripe event payload (JSONB)

Useful queries:

```sql
-- All settled donations to a specific ecosystem in the last 30 days
SELECT id, gross_amount_usd, tenant_payout_usd, receipt_number, settled_at
FROM donation_ledger_entries
WHERE ecosystem_id = 7
  AND state = 'settled'
  AND settled_at > now() - interval '30 days'
ORDER BY settled_at DESC;

-- Pending settlements (likely webhook never fired)
SELECT id, gross_amount, currency, external_transaction_id, created_at
FROM donation_ledger_entries
WHERE state = 'pending'
  AND created_at < now() - interval '1 hour';

-- Gap detection on receipt numbers — should be contiguous within
-- (ecosystem_id, year). Any gap = a row was deleted (suspicious)
-- OR a receipt was re-issued via force=True (legitimate; check
-- audit logs).
SELECT ecosystem_id,
       date_part('year', receipt_issued_at) AS year,
       count(*) AS issued,
       max(split_part(receipt_number, '-', 4)::int) AS highest
FROM donation_ledger_entries
WHERE receipt_number IS NOT NULL
GROUP BY ecosystem_id, year
HAVING count(*) != max(split_part(receipt_number, '-', 4)::int);
```

The third query is the **integrity check the sequencer's
audit_integrity method does programmatically** — see
`GaplessSequenceService.audit_integrity()`. Either method should
return zero drift in a healthy system.

---

## Manual ledger entry (off-Stripe donation)

For Ko-fi / GitHub Sponsors / wire transfer / crypto donations
that didn't route through Stripe Checkout, record them in the
ledger manually so the donor wall + campaign totals reflect them:

```
POST /api/donations/admin/ledger
{
  "provider_type": "kofi" | "github" | "crypto" | "wire" | "manual",
  "external_transaction_id": "<idempotency key, e.g. ko-fi tip id>",
  "gross_amount": 25.00,
  "currency": "USD",
  "donor_id": <id, optional>,
  "campaign_id": <id, optional>,
  "tier_id": <id, optional>,
  "metadata": {"note": "Ko-fi tip from anonymous donor"}
}
```

The endpoint enforces idempotency on `(provider_type,
external_transaction_id)` — re-running the same insert is safe.

Receipt number gets assigned automatically (settled state →
`assign_receipt_number_for_entry` runs). The receipt-email
service won't fire if there's no donor email; in that case,
send the receipt manually if requested.

---

## Escalation

- **Anything involving real money flowing the wrong way**: pause
  donations system-wide before debugging.
  ```
  PUT /api/donations/admin/config
  {"is_enabled": false}
  ```
  Donate pages will return 404 on `/public/config` for that
  ecosystem; users see "donations temporarily unavailable."
- **Suspected fraud / abuse**: rotate Stripe keys
  (`STRIPE_KEY_ROTATION.md`) immediately, then investigate.
- **Schema / data integrity issue**: stop reset+seed cycles until
  diagnosed (the existing data is the audit trail; don't
  blow it away).
