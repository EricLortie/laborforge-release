"""
Stripe Webhooks API endpoints.

Handles incoming Stripe webhook events for subscription management AND one-time
donations. Validates webhook signatures and routes events to appropriate
handlers. Donation webhook lives at /webhooks/stripe/donation; subscription
webhook lives at /webhooks/stripe/subscription.

Stripe metadata convention for donations (set when creating the Checkout
Session or Payment Link):
  - ecosystem_id           recipient ecosystem (required for tenant attribution)
  - donation_tier_id       optional — links to DonationTier
  - donation_campaign_id   optional — links to DonationCampaign
  - donor_id               optional — links to DonationDonor (from public_donor_opt_in)
  - donation_provider_id   optional — links to PaymentProvider row
"""

import os
import logging
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Request, HTTPException, status, Depends, Header
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.log_handlers_utils import get_logger
from modules.services.donation_ledger_service import DonationLedgerService, LedgerError
from modules.services.donation_receipt_service import assign_receipt_number_for_entry
from modules.services.stripe_subscription_service import StripeSubscriptionService

router = APIRouter(prefix="/webhooks/stripe", tags=["webhooks"])
logger = get_logger(__name__)


def _get_stripe():
    """Lazy import stripe to avoid import errors if not installed."""
    try:
        import stripe
        stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
        return stripe
    except ImportError:
        logger.warning("Stripe library not installed.")
        return None


@router.post("/subscription")
async def handle_subscription_webhook(
    request: Request,
    db: Session = Depends(get_db),
    stripe_signature: Optional[str] = Header(None, alias="Stripe-Signature"),
):
    """
    Handle Stripe subscription webhooks.

    Validates webhook signature and processes subscription events:
    - checkout.session.completed
    - customer.subscription.created
    - customer.subscription.updated
    - customer.subscription.deleted
    - invoice.paid
    - invoice.payment_failed

    The webhook endpoint URL should be configured in Stripe dashboard as:
    https://your-domain.com/api/webhooks/stripe/subscription
    """
    stripe = _get_stripe()
    if not stripe:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe integration not available",
        )

    webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET")
    if not webhook_secret:
        logger.error("STRIPE_WEBHOOK_SECRET not configured")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Webhook secret not configured",
        )

    # Get raw body for signature verification
    body = await request.body()

    # Verify webhook signature
    try:
        event = stripe.Webhook.construct_event(
            payload=body,
            sig_header=stripe_signature,
            secret=webhook_secret,
        )
    except ValueError as e:
        logger.error(f"Invalid webhook payload: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid payload",
        )
    except stripe.error.SignatureVerificationError as e:
        logger.error(f"Invalid webhook signature: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid signature",
        )

    event_type = event["type"]
    event_id = event["id"]
    event_data = event["data"]

    logger.info(f"Received Stripe webhook: {event_type} ({event_id})")

    # Extract ecosystem_id from metadata if available
    ecosystem_id = _extract_ecosystem_id(event_data)

    if ecosystem_id:
        # Process with ecosystem context
        service = StripeSubscriptionService(db, ecosystem_id)
        success = service.handle_webhook_event(
            event_id=event_id,
            event_type=event_type,
            event_data=event_data,
        )
    else:
        # For events without ecosystem context, try to find subscription
        subscription_id = _extract_subscription_id(event_data)
        if subscription_id:
            # Look up ecosystem from subscription
            from modules.models import EcosystemSubscription
            subscription = (
                db.query(EcosystemSubscription)
                .filter(EcosystemSubscription.stripe_subscription_id == subscription_id)
                .first()
            )
            if subscription:
                service = StripeSubscriptionService(db, subscription.ecosystem_id)
                success = service.handle_webhook_event(
                    event_id=event_id,
                    event_type=event_type,
                    event_data=event_data,
                )
            else:
                logger.warning(
                    f"No subscription found for Stripe subscription: {subscription_id}"
                )
                success = False
        else:
            # Log but don't fail - some events may not need ecosystem context
            logger.info(f"Webhook event {event_type} has no ecosystem context")
            success = True

    return {"received": True, "processed": success}


def _extract_ecosystem_id(event_data: dict) -> Optional[int]:
    """Extract ecosystem_id from event metadata."""
    obj = event_data.get("object", {})

    # Check direct metadata
    ecosystem_id = obj.get("metadata", {}).get("ecosystem_id")
    if ecosystem_id:
        try:
            return int(ecosystem_id)
        except (ValueError, TypeError):
            pass

    # Check subscription_data metadata (for checkout sessions)
    sub_data = obj.get("subscription_data", {})
    ecosystem_id = sub_data.get("metadata", {}).get("ecosystem_id")
    if ecosystem_id:
        try:
            return int(ecosystem_id)
        except (ValueError, TypeError):
            pass

    return None


def _extract_subscription_id(event_data: dict) -> Optional[str]:
    """Extract Stripe subscription ID from event."""
    obj = event_data.get("object", {})

    # Direct subscription object
    if obj.get("object") == "subscription":
        return obj.get("id")

    # Invoice with subscription
    subscription = obj.get("subscription")
    if subscription:
        return subscription

    # Checkout session with subscription
    if obj.get("object") == "checkout.session":
        return obj.get("subscription")

    return None


# ---------------------------------------------------------------------------
# DONATION WEBHOOK (one-time payments → ledger)
# ---------------------------------------------------------------------------

# Events handled. We accept both checkout.session.completed (Payment Links + Checkout)
# and charge.succeeded (raw PaymentIntent flow). Refund events update existing rows.
_DONATION_SETTLE_EVENTS = {"checkout.session.completed", "charge.succeeded"}
_DONATION_REFUND_EVENTS = {"charge.refunded", "charge.dispute.closed"}


def _resolve_donation_ecosystem_id(event_data: dict) -> Optional[int]:
    """Pull ecosystem_id from metadata, walking through nested objects."""
    obj = event_data.get("object", {})
    candidates = [
        obj.get("metadata") or {},
        (obj.get("payment_intent") or {}).get("metadata", {}) if isinstance(obj.get("payment_intent"), dict) else {},
        (obj.get("subscription_data") or {}).get("metadata", {}),
    ]
    for meta in candidates:
        if not meta:
            continue
        eco_id = meta.get("ecosystem_id")
        if eco_id is None:
            continue
        try:
            return int(eco_id)
        except (TypeError, ValueError):
            continue
    return None


def _opt_int(meta: dict, key: str) -> Optional[int]:
    raw = meta.get(key) if meta else None
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _record_donation_settlement(db: Session, event: dict) -> dict:
    """
    Translate a Stripe charge/checkout-session event into a ledger entry.

    Returns a dict suitable for the webhook response.
    """
    event_type = event["type"]
    event_id = event["id"]
    obj = event["data"]["object"]

    ecosystem_id = _resolve_donation_ecosystem_id(event["data"])
    if not ecosystem_id:
        logger.info(f"Donation webhook {event_type} ({event_id}) has no ecosystem_id; ignoring")
        return {"received": True, "processed": False, "reason": "no ecosystem context"}

    # Pull amount + provider txn id depending on event shape
    if event_type == "checkout.session.completed":
        amount_total = obj.get("amount_total")  # cents
        currency = (obj.get("currency") or "usd").upper()
        external_id = obj.get("payment_intent") or obj.get("id")
        meta = obj.get("metadata") or {}
        provider_fee_cents = 0  # not available on session
    elif event_type == "charge.succeeded":
        amount_total = obj.get("amount")  # cents
        currency = (obj.get("currency") or "usd").upper()
        external_id = obj.get("id")
        meta = obj.get("metadata") or {}
        balance_txn = obj.get("balance_transaction")
        # balance_transaction may be expanded — only use it if it's a dict
        provider_fee_cents = (
            (balance_txn.get("fee", 0) if isinstance(balance_txn, dict) else 0)
        )
    else:  # pragma: no cover — guarded by caller
        return {"received": True, "processed": False, "reason": f"unhandled event {event_type}"}

    if not amount_total or not external_id:
        return {"received": True, "processed": False, "reason": "missing amount or id"}

    gross_amount = Decimal(amount_total) / Decimal(100)
    provider_fee_usd = (
        (Decimal(provider_fee_cents) / Decimal(100)) if provider_fee_cents else Decimal("0")
    )

    service = DonationLedgerService(db, ecosystem_id)
    # Idempotency: only issue a receipt + send the email the FIRST time we
    # settle this payment. record_settlement is idempotent on (provider,
    # external_id) and returns the existing row on a Stripe retry, but the
    # receipt/email below would otherwise re-fire on every retry of the event.
    already_recorded = service.find_by_external_id("stripe", external_id) is not None
    try:
        entry = service.record_settlement(
            provider_type="stripe",
            external_transaction_id=external_id,
            gross_amount=gross_amount,
            currency=currency,
            gross_amount_usd=gross_amount if currency == "USD" else None,
            provider_fee_usd=provider_fee_usd,
            donor_id=_opt_int(meta, "donor_id"),
            campaign_id=_opt_int(meta, "donation_campaign_id"),
            tier_id=_opt_int(meta, "donation_tier_id"),
            provider_id=_opt_int(meta, "donation_provider_id"),
            metadata={"stripe_event_id": event_id, "event_type": event_type, "raw": meta},
        )
    except LedgerError as e:
        logger.warning(f"Donation ledger refused {event_type} ({event_id}): {e}")
        return {"received": True, "processed": False, "reason": str(e)}

    # Receipt number issuance is downstream of settlement — soft-fail
    # so a sequencer hiccup doesn't break the webhook ack to Stripe.
    # The ledger row is already committed; missing receipt_numbers
    # are caught by GaplessSequenceService.audit_integrity() on the
    # next sweep and re-issued via assign_receipt_number(force=True).
    receipt_number = None
    if entry.state == "settled" and not already_recorded:
        try:
            receipt_number = assign_receipt_number_for_entry(db, entry)
            if receipt_number:
                # The receipt service flushes but doesn't commit —
                # finalize the receipt fields onto the row here.
                db.commit()
        except Exception as exc:  # pragma: no cover — defensive
            logger.exception(
                "Receipt issuance hard-failed for entry id=%d: %s", entry.id, exc
            )
            db.rollback()

    # Fire the receipt email out-of-band (best-effort) so a slow mail provider
    # never delays the webhook's 2xx ack to Stripe. The task re-reads the
    # committed entry in a worker; failures retry independently and never touch
    # the ledger row, and it no-ops cleanly when the donor left no email.
    # No-ops harmlessly if Celery/broker is unavailable.
    if entry.state == "settled" and not already_recorded:
        try:
            from modules.tasks.donation_tasks import send_donation_receipt_email
            send_donation_receipt_email.delay(
                ledger_entry_id=entry.id, ecosystem_id=ecosystem_id
            )
        except Exception as exc:  # pragma: no cover — enqueue must never break the ack
            logger.warning(
                "Could not enqueue donation receipt email for entry id=%s: %s",
                entry.id, exc,
            )

    return {
        "received": True,
        "processed": True,
        "ledger_entry_id": entry.id,
        "state": entry.state,
        "receipt_number": receipt_number,
    }


def _record_donation_refund(db: Session, event: dict) -> dict:
    obj = event["data"]["object"]
    event_id = event["id"]
    ecosystem_id = _resolve_donation_ecosystem_id(event["data"])
    if not ecosystem_id:
        return {"received": True, "processed": False, "reason": "no ecosystem context"}
    external_id = obj.get("id") or obj.get("payment_intent")
    if not external_id:
        return {"received": True, "processed": False, "reason": "missing charge id"}

    service = DonationLedgerService(db, ecosystem_id)
    existing = service.find_by_external_id("stripe", external_id)
    if not existing:
        # Refund without a prior ledger row — usually means the payment was for
        # a tenant we never recorded. Log and ignore rather than crashing.
        logger.warning(
            f"Refund event {event_id} for stripe txn {external_id} has no ledger row; ignoring"
        )
        return {"received": True, "processed": False, "reason": "no ledger row"}

    is_dispute = event["type"] == "charge.dispute.closed"
    if is_dispute and obj.get("status") not in ("lost", "needs_response"):
        # Disputes that the merchant won don't refund.
        return {"received": True, "processed": False, "reason": "dispute not lost"}

    if is_dispute:
        entry = service.mark_chargeback(existing.id, reason=f"dispute:{event_id}")
    else:
        entry = service.mark_refunded(existing.id, reason=f"stripe_refund:{event_id}")

    return {
        "received": True,
        "processed": True,
        "ledger_entry_id": entry.id if entry else None,
        "state": entry.state if entry else None,
    }


@router.post("/donation")
async def handle_donation_webhook(
    request: Request,
    db: Session = Depends(get_db),
    stripe_signature: Optional[str] = Header(None, alias="Stripe-Signature"),
):
    """
    Stripe webhook for one-time donation events.

    Configure two webhook endpoints in the Stripe dashboard:
      - https://your-domain.com/api/webhooks/stripe/subscription   (subscription events)
      - https://your-domain.com/api/webhooks/stripe/donation       (donation events)

    Listen for: checkout.session.completed, charge.succeeded,
    charge.refunded, charge.dispute.closed.

    The webhook secret may be the same or a different secret depending on how
    you configure Stripe. We look at STRIPE_DONATION_WEBHOOK_SECRET first then
    fall back to STRIPE_WEBHOOK_SECRET.
    """
    stripe = _get_stripe()
    if not stripe:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe integration not available",
        )

    secret = os.getenv("STRIPE_DONATION_WEBHOOK_SECRET") or os.getenv("STRIPE_WEBHOOK_SECRET")
    if not secret:
        logger.error("No Stripe webhook secret configured for donation endpoint")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Webhook secret not configured",
        )

    body = await request.body()
    try:
        event = stripe.Webhook.construct_event(body, stripe_signature, secret)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid payload")
    except stripe.error.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="Invalid signature")

    event_type = event["type"]
    logger.info(f"Stripe donation webhook: {event_type} ({event['id']})")

    if event_type in _DONATION_SETTLE_EVENTS:
        return _record_donation_settlement(db, event)
    if event_type in _DONATION_REFUND_EVENTS:
        return _record_donation_refund(db, event)

    return {"received": True, "processed": False, "reason": f"unhandled event {event_type}"}
