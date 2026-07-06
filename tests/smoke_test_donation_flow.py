"""Donation flow smoke test.

End-to-end exercise of the donation money path WITHOUT any real
Stripe API calls:

    1. Seed donation config + tiers + Stripe provider for a fresh
       throwaway ecosystem
    2. Fetch the public config (the donate page reads this)
    3. Construct a checkout session (mocked Stripe SDK)
    4. Simulate the Stripe webhook for ``checkout.session.completed``
    5. Verify the ledger entry landed with the right fields
    6. Verify the gapless receipt_number was stamped
    7. Simulate a refund webhook
    8. Verify the ledger flipped to ``refunded`` + tenant_payout zeroed
    9. Clean up the throwaway state

Designed to run as part of the agential smoke gate; complements
``smoke_test_tool_integration.py`` (which covers MCP tools but
nothing on the donations surface). Run directly:

    docker exec laborforge-dev-api-1 python //app/tests/smoke_test_donation_flow.py

Or as part of the full pre-credit smoke suite (when wired in):

    lf tools call smoke --param suite=donations

Exit codes:
    0 — all assertions pass
    1 — one or more failures (printed individually)
    2 — setup error (couldn't even start, e.g. DB unavailable)

Crucially: this test runs against the LIVE dev DB and writes real
rows. Cleanup runs in a try/finally so even partial failures don't
leave debris. The ecosystem slug uses a uuid prefix to avoid
colliding with anything else operators may have.
"""

from __future__ import annotations

import json
import sys
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from sqlalchemy.orm import Session


# ============================================================================
# Reporter
# ============================================================================


class _Reporter:
    """Tiny reporter — list of (label, ok, detail) tuples + final summary."""

    def __init__(self):
        self.results: list[tuple[str, bool, str]] = []

    def ok(self, label: str, detail: str = ""):
        self.results.append((label, True, detail))
        print(f"  [OK   ] {label:<55} {detail}")

    def fail(self, label: str, detail: str = ""):
        self.results.append((label, False, detail))
        print(f"  [FAIL ] {label:<55} {detail}")

    def summary(self) -> int:
        passed = sum(1 for _, ok, _ in self.results if ok)
        total = len(self.results)
        bar = "=" * 70
        status = "PASS" if passed == total else "FAIL"
        print()
        print(bar)
        print(f"  DONATION SMOKE — {status} — {passed}/{total} passed")
        print(bar)
        return 0 if passed == total else 1


# ============================================================================
# Fixtures
# ============================================================================


def _make_ecosystem(db: Session, slug: str):
    from modules.models import Ecosystem

    eco = Ecosystem(
        name=f"Donation Smoke {slug}",
        slug=slug,
        is_active=True,
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


def _seed_donation_block(db: Session, eco) -> None:
    """Apply a fully-populated donation block via the real seeder.

    Exercises:
      - DonationConfig upsert
      - DonationTier upsert with recurrence_interval
      - PaymentProvider upsert with api_key_secret_ref (Stripe)
      - DonationCampaign upsert with stretch_goals
    """
    from modules.seed_donations import apply_donation_block

    block = {
        "config": {
            "enabled": True,
            "page_title": "Donation Smoke",
            "header_text": "INSERT COIN",
            "thank_you_title": "Thanks",
            "thank_you_message": "Test receipt.",
            "show_credit_counter": True,
            "theme_color": "#FFD700",
        },
        "tiers": [
            {
                "slug": "bronze",
                "name": "Bronze",
                "amount": 5.00,
                "currency": "USD",
                "icon": "coin",
                "color": "#CD7F32",
                "recurrence_interval": "once",
                "sort_order": 0,
            },
            {
                "slug": "gold",
                "name": "Gold",
                "amount": 50.00,
                "currency": "USD",
                "icon": "sparkle",
                "is_popular": True,
                "recurrence_interval": "once",
                "sort_order": 1,
            },
        ],
        "providers": [
            {
                "provider_type": "stripe",
                "name": "Stripe",
                "is_primary": True,
                "is_enabled": True,
                "api_key_secret_ref": "platform:stripe:secret_key",
                "webhook_secret_ref": "platform:stripe:webhook_secret",
            },
        ],
        "campaigns": [
            {
                "slug": "smoke-campaign",
                "name": "Smoke Test Campaign",
                "target_amount": 1000.00,
                "currency": "USD",
                "stretch_goals": [
                    {"amount": 1500, "description": "Stretch"},
                ],
            },
        ],
    }
    apply_donation_block(db, ecosystem=eco, block=block)
    db.commit()


def _cleanup(db: Session, ecosystem_id: int) -> None:
    from modules.models import (
        DonationCampaign,
        DonationConfig,
        DonationDonor,
        DonationLedgerEntry,
        Ecosystem,
        GaplessSequence,
        PaymentProvider,
        DonationTier,
    )

    db.query(GaplessSequence).filter(
        GaplessSequence.ecosystem_id == ecosystem_id
    ).delete(synchronize_session=False)
    db.query(DonationLedgerEntry).filter(
        DonationLedgerEntry.ecosystem_id == ecosystem_id
    ).delete(synchronize_session=False)
    db.query(DonationCampaign).filter(
        DonationCampaign.ecosystem_id == ecosystem_id
    ).delete(synchronize_session=False)
    db.query(DonationDonor).filter(
        DonationDonor.ecosystem_id == ecosystem_id
    ).delete(synchronize_session=False)
    # Tiers + providers cascade via config FK; clearing config last.
    cfg_ids = [
        c.id for c in db.query(DonationConfig).filter(
            DonationConfig.ecosystem_id == ecosystem_id
        ).all()
    ]
    if cfg_ids:
        db.query(DonationTier).filter(
            DonationTier.config_id.in_(cfg_ids)
        ).delete(synchronize_session=False)
        db.query(PaymentProvider).filter(
            PaymentProvider.config_id.in_(cfg_ids)
        ).delete(synchronize_session=False)
    db.query(DonationConfig).filter(
        DonationConfig.ecosystem_id == ecosystem_id
    ).delete(synchronize_session=False)
    db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).delete(
        synchronize_session=False
    )
    db.commit()


def _fake_stripe_sdk() -> MagicMock:
    """Fake stripe module matching the surface the donation services use."""
    s = MagicMock()
    s.api_key = "sk_test_smoke"
    s.checkout = SimpleNamespace(
        Session=SimpleNamespace(
            create=MagicMock(
                return_value=SimpleNamespace(
                    id="cs_smoke_session",
                    url="https://checkout.stripe.com/c/pay/cs_smoke",
                )
            )
        )
    )

    class _SigErr(Exception):
        pass

    s.error = SimpleNamespace(SignatureVerificationError=_SigErr)
    s.Webhook = MagicMock()
    return s


# ============================================================================
# Smoke
# ============================================================================


def run() -> int:
    print("=" * 70)
    print("  DONATION SMOKE")
    print("=" * 70)
    print()

    try:
        from modules.database import SessionLocal
    except Exception as exc:
        print(f"FATAL: cannot import SessionLocal: {exc}")
        return 2

    db = SessionLocal()
    report = _Reporter()
    eco_id: int | None = None
    fake_stripe = _fake_stripe_sdk()

    try:
        slug = f"smk-don-{uuid.uuid4().hex[:8]}"
        eco = _make_ecosystem(db, slug)
        eco_id = eco.id
        report.ok("ecosystem created", f"id={eco.id} slug={eco.slug}")

        # --- 1. seed donation block ----------------------------------------
        _seed_donation_block(db, eco)
        from modules.models import DonationConfig, DonationTier, PaymentProvider
        cfg = (
            db.query(DonationConfig)
            .filter(DonationConfig.ecosystem_id == eco.id)
            .first()
        )
        tier_count = (
            db.query(DonationTier).filter(DonationTier.config_id == cfg.id).count()
        )
        prov_count = (
            db.query(PaymentProvider).filter(PaymentProvider.config_id == cfg.id).count()
        )
        if cfg and tier_count == 2 and prov_count == 1:
            report.ok("donation block seeded", f"cfg={cfg.id} tiers={tier_count} providers={prov_count}")
        else:
            report.fail(
                "donation block seeded",
                f"cfg={cfg} tiers={tier_count} providers={prov_count}",
            )

        # --- 2. public config fetch ----------------------------------------
        from modules.services.donation_service import DonationService
        public = DonationService(db, eco.id).get_public_config()
        if public and public.get("config") and len(public.get("tiers", [])) == 2:
            report.ok("public config returns config+tiers", f"tiers={len(public['tiers'])}")
        else:
            report.fail("public config returns config+tiers", str(public))

        # --- 3. checkout session creation (mocked Stripe) ------------------
        from modules.services.donation_checkout_service import (
            create_donation_checkout_session,
        )
        with patch(
            "modules.services.donation_checkout_service._get_stripe",
            return_value=fake_stripe,
        ):
            result = create_donation_checkout_session(
                db,
                ecosystem_id=eco.id,
                tier_slug="bronze",
                donor_email="smoke@example.com",
                donor_display_name="Smoke Donor",
            )
        if result and result.get("checkout_url") and result.get("amount_cents") == 500:
            report.ok(
                "checkout session created",
                f"url={result['checkout_url'][:60]}... amount=500¢",
            )
        else:
            report.fail("checkout session created", str(result))

        # Verify metadata contract with webhook handler.
        create_call = fake_stripe.checkout.Session.create.call_args
        meta = create_call.kwargs["metadata"]
        if (
            meta.get("ecosystem_id") == str(eco.id)
            and meta.get("donation_tier_id")
            and meta.get("donation_tier_slug") == "bronze"
            and meta.get("donation_provider_id")
        ):
            report.ok("checkout metadata contract", "ecosystem + tier + provider stamped")
        else:
            report.fail("checkout metadata contract", json.dumps(meta))

        # --- 4. simulate webhook for checkout.session.completed ------------
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from modules.api.stripe_webhooks import router as webhooks_router

        app = FastAPI()
        app.include_router(webhooks_router)
        client = TestClient(app)

        settle_event = {
            "id": "evt_smoke_settle",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_smoke_session",
                    "object": "checkout.session",
                    "amount_total": 500,
                    "currency": "usd",
                    "payment_intent": "pi_smoke_001",
                    "metadata": {
                        "ecosystem_id": str(eco.id),
                        "donation_tier_id": str(
                            db.query(DonationTier)
                            .filter(
                                DonationTier.config_id == cfg.id,
                                DonationTier.slug == "bronze",
                            )
                            .first().id
                        ),
                    },
                }
            },
        }
        fake_stripe.Webhook.construct_event.return_value = settle_event
        # Patch the receipt-email enqueue so the smoke run never depends on a
        # broker/worker, and so we can assert the webhook wired it up.
        with patch(
            "modules.api.stripe_webhooks._get_stripe", return_value=fake_stripe
        ), patch.dict(
            "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_smoke"}
        ), patch(
            "modules.tasks.donation_tasks.send_donation_receipt_email.delay"
        ) as mock_receipt_delay:
            resp = client.post(
                "/webhooks/stripe/donation",
                content=json.dumps(settle_event).encode(),
                headers={"Stripe-Signature": "t=1,v1=fake"},
            )
        if resp.status_code == 200 and resp.json().get("processed"):
            report.ok(
                "webhook settled",
                f"ledger_id={resp.json()['ledger_entry_id']} state={resp.json()['state']}",
            )
        else:
            report.fail("webhook settled", f"status={resp.status_code} body={resp.text[:200]}")

        # The settle path should enqueue the receipt email (best-effort, out-of-band).
        if mock_receipt_delay.called and (
            mock_receipt_delay.call_args.kwargs.get("ledger_entry_id")
            == resp.json().get("ledger_entry_id")
        ):
            report.ok("receipt email enqueued", "send_donation_receipt_email.delay(entry)")
        else:
            report.fail(
                "receipt email enqueued",
                f"called={mock_receipt_delay.called} args={mock_receipt_delay.call_args}",
            )

        # --- 5. verify receipt + ledger shape ------------------------------
        from modules.models import DonationLedgerEntry
        entry = (
            db.query(DonationLedgerEntry)
            .filter(DonationLedgerEntry.ecosystem_id == eco.id)
            .first()
        )
        if (
            entry
            and entry.state == "settled"
            and entry.gross_amount == Decimal("5.00")
            and entry.currency == "USD"
            and entry.receipt_number
            and entry.receipt_number.startswith(f"R-{eco.slug}-")
        ):
            report.ok(
                "ledger + receipt landed",
                f"receipt={entry.receipt_number} payout=${entry.tenant_payout_usd}",
            )
        else:
            report.fail(
                "ledger + receipt landed",
                f"entry={entry and entry.to_dict()}",
            )

        # --- 6. simulate refund webhook ------------------------------------
        refund_event = {
            "id": "evt_smoke_refund",
            "type": "charge.refunded",
            "data": {
                "object": {
                    "id": "pi_smoke_001",
                    "metadata": {"ecosystem_id": str(eco.id)},
                }
            },
        }
        fake_stripe.Webhook.construct_event.return_value = refund_event
        with patch(
            "modules.api.stripe_webhooks._get_stripe", return_value=fake_stripe
        ), patch.dict(
            "os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_smoke"}
        ):
            resp = client.post(
                "/webhooks/stripe/donation",
                content=json.dumps(refund_event).encode(),
                headers={"Stripe-Signature": "t=1,v1=fake"},
            )
        db.expire_all()  # SQLAlchemy session cache
        entry = (
            db.query(DonationLedgerEntry)
            .filter(DonationLedgerEntry.ecosystem_id == eco.id)
            .first()
        )
        if (
            resp.status_code == 200
            and entry
            and entry.state == "refunded"
            and entry.tenant_payout_usd == Decimal("0")
        ):
            report.ok(
                "refund webhook processed",
                f"state={entry.state} payout=${entry.tenant_payout_usd}",
            )
        else:
            report.fail(
                "refund webhook processed",
                f"status={resp.status_code} entry.state={entry and entry.state}",
            )

        return report.summary()
    except Exception as exc:
        import traceback

        print(f"FATAL: {exc}")
        traceback.print_exc()
        return 2
    finally:
        if eco_id is not None:
            try:
                _cleanup(db, eco_id)
            except Exception as exc:
                print(f"WARNING: cleanup failed for eco {eco_id}: {exc}")
        db.close()


if __name__ == "__main__":
    sys.exit(run())
