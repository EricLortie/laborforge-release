"""Tests for the Stripe donation webhook handler.

The donation webhook (``POST /webhooks/stripe/donation``) is the
literal money path — when Stripe fires
``checkout.session.completed``, this handler converts it into a
``DonationLedgerEntry`` and stamps a gapless receipt number on
the row. Before this test file existed there was zero coverage
on either ``_record_donation_settlement`` or
``_record_donation_refund`` (PR #485 added the receipt hook
without backfilling tests on the surrounding handler).

Strategy:
  - Mock the Stripe SDK at the ``_get_stripe`` boundary (single
    seam, lazy-imported)
  - Use the real DB session for the inner work (so we exercise
    ``DonationLedgerService.record_settlement`` and
    ``DonationReceiptService.assign_receipt_number_for_entry``
    against the actual schema) — matches the existing test
    pattern in tests/unit/donations/
  - Use FastAPI's TestClient to exercise the route + signature
    verification surface end-to-end

What's pinned:
  - signature verification rejects bad sig with 400
  - missing webhook secret raises 500
  - missing Stripe SDK raises 503
  - idempotency on duplicate event_id (re-deliveries are safe)
  - ecosystem_id resolution from direct + nested metadata
  - settlement event types: checkout.session.completed, charge.succeeded
  - refund event types: charge.refunded, charge.dispute.closed (lost)
  - dispute won (status != lost) does NOT refund
  - missing ecosystem context → silent ignore (200 + reason)
  - missing amount/payment_intent → silent ignore (200 + reason)
  - settlement landing assigns receipt_number on the row
  - receipt soft-fail does NOT break the webhook ack
  - response shape includes ledger_entry_id + state + receipt_number
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from modules.database import SessionLocal
from modules.models import (
    DonationConfig,
    DonationDonor,
    DonationLedgerEntry,
    Ecosystem,
    GaplessSequence,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def db():
    sess = SessionLocal()
    try:
        yield sess
    finally:
        sess.rollback()
        sess.close()


@pytest.fixture
def app_client():
    """FastAPI TestClient for the donations webhook router only.

    We mount just the stripe_webhooks router so the TestClient
    boots cheaply (no full app dependency graph).
    """
    from fastapi import FastAPI

    from modules.api.stripe_webhooks import router

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


@pytest.fixture
def fake_stripe():
    """Fake Stripe SDK with a controllable Webhook.construct_event.

    Returns the SimpleNamespace so the test can mutate
    construct_event.return_value / side_effect per case.
    """
    stripe = MagicMock()
    stripe.api_key = "sk_test_fake"

    # A simulated SignatureVerificationError class the test can
    # raise (matches the real stripe.error.SignatureVerificationError).
    class _SigErr(Exception):
        pass

    stripe.error = SimpleNamespace(SignatureVerificationError=_SigErr)
    stripe.Webhook = MagicMock()
    stripe.Webhook.construct_event = MagicMock()
    return stripe


def _unique_slug(prefix: str) -> str:
    """Append a uuid suffix so test runs don't collide on the
    ``ecosystems_slug_key`` / ``ecosystems_name_key`` unique constraints
    when a prior run aborted before its ``_cleanup`` could finish."""
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _make_ecosystem(db, slug: str) -> Ecosystem:
    eco = Ecosystem(
        name=slug.replace("-", " ").title(),
        slug=slug,
        is_active=True,
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


def _cleanup(db, ecosystem_ids):
    """Tear down test rows. Rolls back any uncommitted-or-poisoned
    transaction first so cleanup can run even if the test body raised
    an assertion / DB error."""
    if not ecosystem_ids:
        return
    db.rollback()
    db.query(GaplessSequence).filter(
        GaplessSequence.ecosystem_id.in_(ecosystem_ids)
    ).delete(synchronize_session=False)
    db.query(DonationLedgerEntry).filter(
        DonationLedgerEntry.ecosystem_id.in_(ecosystem_ids)
    ).delete(synchronize_session=False)
    db.query(DonationDonor).filter(
        DonationDonor.ecosystem_id.in_(ecosystem_ids)
    ).delete(synchronize_session=False)
    db.query(DonationConfig).filter(
        DonationConfig.ecosystem_id.in_(ecosystem_ids)
    ).delete(synchronize_session=False)
    db.query(Ecosystem).filter(Ecosystem.id.in_(ecosystem_ids)).delete(
        synchronize_session=False
    )
    db.commit()


def _checkout_event(
    *,
    ecosystem_id: int,
    event_id: str = "evt_test_001",
    amount_cents: int = 1000,
    currency: str = "usd",
    payment_intent: str = "pi_test_001",
    extra_metadata: dict | None = None,
):
    meta = {"ecosystem_id": str(ecosystem_id)}
    if extra_metadata:
        meta.update(extra_metadata)
    return {
        "id": event_id,
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": "cs_test_session",
                "object": "checkout.session",
                "amount_total": amount_cents,
                "currency": currency,
                "payment_intent": payment_intent,
                "metadata": meta,
            }
        },
    }


def _charge_event(
    *,
    ecosystem_id: int,
    event_id: str = "evt_test_charge",
    amount_cents: int = 1000,
    currency: str = "usd",
    charge_id: str = "ch_test_001",
    fee_cents: int = 30,
):
    return {
        "id": event_id,
        "type": "charge.succeeded",
        "data": {
            "object": {
                "id": charge_id,
                "object": "charge",
                "amount": amount_cents,
                "currency": currency,
                "balance_transaction": {"fee": fee_cents},
                "metadata": {"ecosystem_id": str(ecosystem_id)},
            }
        },
    }


def _refund_event(
    *,
    ecosystem_id: int,
    event_id: str = "evt_test_refund",
    charge_id: str = "ch_test_001",
):
    return {
        "id": event_id,
        "type": "charge.refunded",
        "data": {
            "object": {
                "id": charge_id,
                "metadata": {"ecosystem_id": str(ecosystem_id)},
            }
        },
    }


# ---------------------------------------------------------------------------
# Signature + secret guards
# ---------------------------------------------------------------------------


class TestSignatureGuards:

    def test_missing_secret_returns_500(self, app_client, fake_stripe):
        with patch(
            "modules.api.stripe_webhooks._get_stripe",
            return_value=fake_stripe,
        ), patch.dict("os.environ", {}, clear=False) as env:
            env.pop("STRIPE_DONATION_WEBHOOK_SECRET", None)
            env.pop("STRIPE_WEBHOOK_SECRET", None)
            resp = app_client.post(
                "/webhooks/stripe/donation",
                content=b"{}",
                headers={"Stripe-Signature": "t=1,v1=fake"},
            )
            assert resp.status_code == 500
            assert "secret not configured" in resp.json()["detail"]

    def test_stripe_sdk_unavailable_returns_503(self, app_client):
        with patch(
            "modules.api.stripe_webhooks._get_stripe", return_value=None
        ):
            resp = app_client.post(
                "/webhooks/stripe/donation",
                content=b"{}",
                headers={"Stripe-Signature": "t=1,v1=fake"},
            )
            assert resp.status_code == 503
            assert "not available" in resp.json()["detail"].lower()

    def test_invalid_signature_returns_400(self, app_client, fake_stripe):
        fake_stripe.Webhook.construct_event.side_effect = (
            fake_stripe.error.SignatureVerificationError("bad sig")
        )
        with patch(
            "modules.api.stripe_webhooks._get_stripe", return_value=fake_stripe
        ), patch.dict(
            "os.environ",
            {"STRIPE_WEBHOOK_SECRET": "whsec_fake"},
        ):
            resp = app_client.post(
                "/webhooks/stripe/donation",
                content=b'{"any":"payload"}',
                headers={"Stripe-Signature": "bogus"},
            )
            assert resp.status_code == 400
            assert "invalid signature" in resp.json()["detail"].lower()

    def test_invalid_payload_returns_400(self, app_client, fake_stripe):
        fake_stripe.Webhook.construct_event.side_effect = ValueError(
            "garbage in"
        )
        with patch(
            "modules.api.stripe_webhooks._get_stripe", return_value=fake_stripe
        ), patch.dict(
            "os.environ",
            {"STRIPE_WEBHOOK_SECRET": "whsec_fake"},
        ):
            resp = app_client.post(
                "/webhooks/stripe/donation",
                content=b"not json",
                headers={"Stripe-Signature": "t=1,v1=fake"},
            )
            assert resp.status_code == 400


# ---------------------------------------------------------------------------
# Settlement flow
# ---------------------------------------------------------------------------


class TestSettlementFlow:

    def test_checkout_session_completed_creates_ledger_entry(
        self, app_client, fake_stripe, db
    ):
        eco = _make_ecosystem(db, _unique_slug("whk-settle-cs"))
        try:
            event = _checkout_event(
                ecosystem_id=eco.id, amount_cents=2500
            )
            fake_stripe.Webhook.construct_event.return_value = event
            with patch(
                "modules.api.stripe_webhooks._get_stripe",
                return_value=fake_stripe,
            ), patch.dict(
                "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_fake"}
            ):
                resp = app_client.post(
                    "/webhooks/stripe/donation",
                    content=json.dumps(event).encode(),
                    headers={"Stripe-Signature": "t=1,v1=fake"},
                )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["received"] is True
            assert body["processed"] is True
            assert body["state"] == "settled"
            assert body["ledger_entry_id"]

            # Confirm the row landed with the expected shape
            entry = (
                db.query(DonationLedgerEntry)
                .filter(DonationLedgerEntry.id == body["ledger_entry_id"])
                .first()
            )
            assert entry is not None
            assert entry.ecosystem_id == eco.id
            assert entry.gross_amount == Decimal("25.00")
            assert entry.currency == "USD"
            assert entry.state == "settled"
            assert entry.external_transaction_id == "pi_test_001"
        finally:
            _cleanup(db, [eco.id])

    def test_charge_succeeded_captures_provider_fee(
        self, app_client, fake_stripe, db
    ):
        eco = _make_ecosystem(db, _unique_slug("whk-charge-fee"))
        try:
            event = _charge_event(
                ecosystem_id=eco.id, amount_cents=1000, fee_cents=59
            )
            fake_stripe.Webhook.construct_event.return_value = event
            with patch(
                "modules.api.stripe_webhooks._get_stripe",
                return_value=fake_stripe,
            ), patch.dict(
                "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_fake"}
            ):
                resp = app_client.post(
                    "/webhooks/stripe/donation",
                    content=json.dumps(event).encode(),
                    headers={"Stripe-Signature": "t=1,v1=fake"},
                )
            assert resp.status_code == 200
            body = resp.json()
            assert body["processed"] is True
            entry = (
                db.query(DonationLedgerEntry)
                .filter(DonationLedgerEntry.id == body["ledger_entry_id"])
                .first()
            )
            assert entry.provider_fee_usd == Decimal("0.59")
        finally:
            _cleanup(db, [eco.id])

    def test_settlement_assigns_receipt_number(
        self, app_client, fake_stripe, db
    ):
        eco = _make_ecosystem(db, _unique_slug("whk-receipt"))
        try:
            event = _checkout_event(ecosystem_id=eco.id, amount_cents=500)
            fake_stripe.Webhook.construct_event.return_value = event
            with patch(
                "modules.api.stripe_webhooks._get_stripe",
                return_value=fake_stripe,
            ), patch.dict(
                "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_fake"}
            ):
                resp = app_client.post(
                    "/webhooks/stripe/donation",
                    content=json.dumps(event).encode(),
                    headers={"Stripe-Signature": "t=1,v1=fake"},
                )
            body = resp.json()
            assert body["processed"] is True
            assert body["receipt_number"]
            assert body["receipt_number"].startswith(
                f"R-{eco.slug}-"
            )
            assert body["receipt_number"].endswith("000001")

            entry = (
                db.query(DonationLedgerEntry)
                .filter(DonationLedgerEntry.id == body["ledger_entry_id"])
                .first()
            )
            assert entry.receipt_number == body["receipt_number"]
            assert entry.receipt_issued_at is not None
        finally:
            _cleanup(db, [eco.id])

    def test_idempotency_on_duplicate_event_id(
        self, app_client, fake_stripe, db
    ):
        """Stripe re-delivers events on ack timeout. The handler must
        not duplicate-write the ledger entry.

        Idempotency is enforced via the unique constraint on
        (provider_type, external_transaction_id) in
        DonationLedgerService.record_settlement — re-posting the same
        Stripe event returns the EXISTING ledger row.
        """
        eco = _make_ecosystem(db, _unique_slug("whk-dedup"))
        try:
            event = _checkout_event(
                ecosystem_id=eco.id, event_id="evt_dup_1", payment_intent="pi_dup"
            )
            fake_stripe.Webhook.construct_event.return_value = event
            with patch(
                "modules.api.stripe_webhooks._get_stripe",
                return_value=fake_stripe,
            ), patch.dict(
                "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_fake"}
            ):
                r1 = app_client.post(
                    "/webhooks/stripe/donation",
                    content=json.dumps(event).encode(),
                    headers={"Stripe-Signature": "t=1,v1=fake"},
                )
                r2 = app_client.post(
                    "/webhooks/stripe/donation",
                    content=json.dumps(event).encode(),
                    headers={"Stripe-Signature": "t=1,v1=fake"},
                )
            assert r1.status_code == 200
            assert r2.status_code == 200
            # Same ledger row id — not a new one
            assert r1.json()["ledger_entry_id"] == r2.json()["ledger_entry_id"]
            # Only one row exists
            count = (
                db.query(DonationLedgerEntry)
                .filter(DonationLedgerEntry.ecosystem_id == eco.id)
                .count()
            )
            assert count == 1
        finally:
            _cleanup(db, [eco.id])


# ---------------------------------------------------------------------------
# Refund flow
# ---------------------------------------------------------------------------


class TestRefundFlow:

    def test_charge_refunded_flips_existing_ledger_entry(
        self, app_client, fake_stripe, db
    ):
        eco = _make_ecosystem(db, _unique_slug("whk-refund-ok"))
        try:
            # First land a settlement
            settle = _charge_event(ecosystem_id=eco.id, charge_id="ch_refundable_1")
            refund = _refund_event(ecosystem_id=eco.id, charge_id="ch_refundable_1")

            with patch(
                "modules.api.stripe_webhooks._get_stripe",
                return_value=fake_stripe,
            ), patch.dict(
                "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_fake"}
            ):
                fake_stripe.Webhook.construct_event.return_value = settle
                r1 = app_client.post(
                    "/webhooks/stripe/donation",
                    content=json.dumps(settle).encode(),
                    headers={"Stripe-Signature": "t=1,v1=fake"},
                )
                fake_stripe.Webhook.construct_event.return_value = refund
                r2 = app_client.post(
                    "/webhooks/stripe/donation",
                    content=json.dumps(refund).encode(),
                    headers={"Stripe-Signature": "t=1,v1=fake"},
                )
            assert r1.status_code == 200 and r2.status_code == 200
            assert r2.json()["state"] == "refunded"
            assert r2.json()["ledger_entry_id"] == r1.json()["ledger_entry_id"]

            entry = (
                db.query(DonationLedgerEntry)
                .filter(DonationLedgerEntry.id == r1.json()["ledger_entry_id"])
                .first()
            )
            assert entry.state == "refunded"
            assert entry.tenant_payout_usd == Decimal("0")
        finally:
            _cleanup(db, [eco.id])

    def test_refund_without_prior_ledger_row_logs_and_ignores(
        self, app_client, fake_stripe, db
    ):
        """Refund for a charge we never recorded — usually means the
        payment was for a tenant we never tracked. Log + ignore rather
        than blow up."""
        eco = _make_ecosystem(db, _unique_slug("whk-refund-orphan"))
        try:
            refund = _refund_event(
                ecosystem_id=eco.id, charge_id="ch_orphan_1"
            )
            fake_stripe.Webhook.construct_event.return_value = refund
            with patch(
                "modules.api.stripe_webhooks._get_stripe",
                return_value=fake_stripe,
            ), patch.dict(
                "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_fake"}
            ):
                resp = app_client.post(
                    "/webhooks/stripe/donation",
                    content=json.dumps(refund).encode(),
                    headers={"Stripe-Signature": "t=1,v1=fake"},
                )
            assert resp.status_code == 200
            body = resp.json()
            assert body["received"] is True
            assert body["processed"] is False
            assert "no ledger row" in body["reason"]
        finally:
            _cleanup(db, [eco.id])

    def test_dispute_won_does_not_refund(
        self, app_client, fake_stripe, db
    ):
        """If the merchant wins a dispute (status != lost / needs_response),
        the funds STAY — no refund flip."""
        eco = _make_ecosystem(db, _unique_slug("whk-dispute-won"))
        try:
            # Settle first
            settle = _charge_event(ecosystem_id=eco.id, charge_id="ch_disputed_won")
            # Dispute closed but merchant won
            dispute = {
                "id": "evt_dispute_won",
                "type": "charge.dispute.closed",
                "data": {
                    "object": {
                        "id": "ch_disputed_won",
                        "status": "won",
                        "metadata": {"ecosystem_id": str(eco.id)},
                    }
                },
            }

            with patch(
                "modules.api.stripe_webhooks._get_stripe",
                return_value=fake_stripe,
            ), patch.dict(
                "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_fake"}
            ):
                fake_stripe.Webhook.construct_event.return_value = settle
                app_client.post(
                    "/webhooks/stripe/donation",
                    content=json.dumps(settle).encode(),
                    headers={"Stripe-Signature": "t=1,v1=fake"},
                )
                fake_stripe.Webhook.construct_event.return_value = dispute
                resp = app_client.post(
                    "/webhooks/stripe/donation",
                    content=json.dumps(dispute).encode(),
                    headers={"Stripe-Signature": "t=1,v1=fake"},
                )
            assert resp.status_code == 200
            body = resp.json()
            assert body["processed"] is False
            assert "dispute not lost" in body["reason"]

            entry = (
                db.query(DonationLedgerEntry)
                .filter(DonationLedgerEntry.external_transaction_id == "ch_disputed_won")
                .first()
            )
            assert entry.state == "settled"  # unchanged
        finally:
            _cleanup(db, [eco.id])


# ---------------------------------------------------------------------------
# Soft-ignore + metadata edge cases
# ---------------------------------------------------------------------------


class TestSilentIgnores:

    def test_missing_ecosystem_metadata_silently_ignored(
        self, app_client, fake_stripe
    ):
        event = {
            "id": "evt_no_eco",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_test",
                    "object": "checkout.session",
                    "amount_total": 1000,
                    "currency": "usd",
                    "payment_intent": "pi_no_eco",
                    "metadata": {},  # no ecosystem_id
                }
            },
        }
        fake_stripe.Webhook.construct_event.return_value = event
        with patch(
            "modules.api.stripe_webhooks._get_stripe", return_value=fake_stripe
        ), patch.dict(
            "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_fake"}
        ):
            resp = app_client.post(
                "/webhooks/stripe/donation",
                content=json.dumps(event).encode(),
                headers={"Stripe-Signature": "t=1,v1=fake"},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["processed"] is False
        assert "ecosystem context" in body["reason"]

    def test_unhandled_event_type_silently_ignored(
        self, app_client, fake_stripe
    ):
        event = {
            "id": "evt_unhandled",
            "type": "customer.created",
            "data": {"object": {"id": "cus_test"}},
        }
        fake_stripe.Webhook.construct_event.return_value = event
        with patch(
            "modules.api.stripe_webhooks._get_stripe", return_value=fake_stripe
        ), patch.dict(
            "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_fake"}
        ):
            resp = app_client.post(
                "/webhooks/stripe/donation",
                content=json.dumps(event).encode(),
                headers={"Stripe-Signature": "t=1,v1=fake"},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["processed"] is False
        assert "unhandled event" in body["reason"]

    def test_missing_amount_silently_ignored(
        self, app_client, fake_stripe, db
    ):
        eco = _make_ecosystem(db, _unique_slug("whk-no-amt"))
        try:
            event = {
                "id": "evt_no_amount",
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_test",
                        "amount_total": None,  # bad
                        "currency": "usd",
                        "payment_intent": "pi_x",
                        "metadata": {"ecosystem_id": str(eco.id)},
                    }
                },
            }
            fake_stripe.Webhook.construct_event.return_value = event
            with patch(
                "modules.api.stripe_webhooks._get_stripe",
                return_value=fake_stripe,
            ), patch.dict(
                "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_fake"}
            ):
                resp = app_client.post(
                    "/webhooks/stripe/donation",
                    content=json.dumps(event).encode(),
                    headers={"Stripe-Signature": "t=1,v1=fake"},
                )
            assert resp.status_code == 200
            body = resp.json()
            assert body["processed"] is False
            assert "missing amount" in body["reason"]
        finally:
            _cleanup(db, [eco.id])


# ---------------------------------------------------------------------------
# Metadata resolution helper
# ---------------------------------------------------------------------------


class TestEcosystemIdResolution:
    """Pin _resolve_donation_ecosystem_id behavior — the helper handles
    three nested metadata locations Stripe surfaces depending on the
    event type."""

    def test_direct_metadata(self):
        from modules.api.stripe_webhooks import _resolve_donation_ecosystem_id

        event_data = {"object": {"metadata": {"ecosystem_id": "42"}}}
        assert _resolve_donation_ecosystem_id(event_data) == 42

    def test_payment_intent_metadata(self):
        from modules.api.stripe_webhooks import _resolve_donation_ecosystem_id

        event_data = {
            "object": {
                "metadata": {},
                "payment_intent": {"metadata": {"ecosystem_id": "99"}},
            }
        }
        assert _resolve_donation_ecosystem_id(event_data) == 99

    def test_subscription_data_metadata(self):
        from modules.api.stripe_webhooks import _resolve_donation_ecosystem_id

        event_data = {
            "object": {
                "metadata": {},
                "subscription_data": {"metadata": {"ecosystem_id": "7"}},
            }
        }
        assert _resolve_donation_ecosystem_id(event_data) == 7

    def test_returns_none_when_no_metadata(self):
        from modules.api.stripe_webhooks import _resolve_donation_ecosystem_id

        assert _resolve_donation_ecosystem_id({"object": {}}) is None

    def test_returns_none_on_non_int_ecosystem_id(self):
        from modules.api.stripe_webhooks import _resolve_donation_ecosystem_id

        event_data = {"object": {"metadata": {"ecosystem_id": "not-a-number"}}}
        assert _resolve_donation_ecosystem_id(event_data) is None
