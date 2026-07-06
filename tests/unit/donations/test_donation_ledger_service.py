"""
Unit tests for DonationLedgerService.

Mocks the SQLAlchemy session — focuses on:
- treasury split math (gross = provider_fee + platform_fee + tenant_payout)
- idempotency by (provider_type, external_transaction_id)
- refund + chargeback state transitions
- the no-USD-FX → state="pending" branch
"""

from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from modules.services.donation_ledger_service import (
    DonationLedgerService,
    LedgerError,
)


def _make_db_with_no_existing_entry(platform_fee_bps_on_eco=None):
    db = MagicMock()
    # First .filter().first() = idempotency check → no existing row
    db.query.return_value.filter.return_value.first.return_value = None
    # Second query path used inside record_settlement to read Ecosystem
    eco = MagicMock()
    eco.platform_donation_fee_bps = platform_fee_bps_on_eco
    # When the service queries Ecosystem by id, return our mock
    # (we use a side_effect-style override below for clarity)

    def _query(model):
        m = MagicMock()
        from modules.models import Ecosystem, DonationLedgerEntry as LE  # noqa: F401
        if model.__name__ == "Ecosystem":
            m.filter.return_value.first.return_value = eco
        else:
            # Default: idempotency lookup returns None
            m.filter.return_value.first.return_value = None
        return m

    db.query.side_effect = _query
    return db


class TestTreasurySplit:
    def test_zero_fee_default_full_payout_to_tenant(self):
        db = _make_db_with_no_existing_entry()
        svc = DonationLedgerService(db, ecosystem_id=42)

        with patch("modules.services.donation_ledger_service.DonationLedgerEntry") as LE:
            entry_instance = MagicMock()
            LE.side_effect = lambda **kw: _capture(entry_instance, kw)

            svc.record_settlement(
                provider_type="stripe",
                external_transaction_id="ch_test_zero_fee",
                gross_amount=Decimal("10.00"),
                currency="USD",
                provider_fee_usd=Decimal("0.59"),  # Stripe-ish fee
            )

            captured = entry_instance._captured_kwargs
            # gross_amount_usd matches gross_amount when currency=USD
            assert captured["gross_amount_usd"] == Decimal("10.00")
            assert captured["provider_fee_usd"] == Decimal("0.59")
            # 0 bps platform fee → tenant gets the rest
            assert captured["platform_fee_usd"] == Decimal("0.00")
            assert captured["tenant_payout_usd"] == Decimal("9.41")
            assert captured["state"] == "settled"

    def test_platform_fee_via_ecosystem_override(self):
        # 250 bps = 2.5%
        db = _make_db_with_no_existing_entry(platform_fee_bps_on_eco=250)
        svc = DonationLedgerService(db, ecosystem_id=42)

        with patch("modules.services.donation_ledger_service.DonationLedgerEntry") as LE:
            entry_instance = MagicMock()
            LE.side_effect = lambda **kw: _capture(entry_instance, kw)

            svc.record_settlement(
                provider_type="stripe",
                external_transaction_id="ch_test_with_fee",
                gross_amount=Decimal("100.00"),
                currency="USD",
                provider_fee_usd=Decimal("3.20"),
            )

            captured = entry_instance._captured_kwargs
            net = Decimal("100.00") - Decimal("3.20")  # 96.80
            expected_platform = (net * Decimal("250") / Decimal("10000")).quantize(Decimal("0.01"))  # 2.42
            expected_tenant = (net - expected_platform).quantize(Decimal("0.01"))  # 94.38
            assert captured["platform_fee_usd"] == expected_platform
            assert captured["tenant_payout_usd"] == expected_tenant
            assert (
                captured["provider_fee_usd"] + captured["platform_fee_usd"] + captured["tenant_payout_usd"]
                == captured["gross_amount_usd"]
            )

    def test_non_usd_no_fx_results_in_pending(self):
        db = _make_db_with_no_existing_entry()
        svc = DonationLedgerService(db, ecosystem_id=42)

        with patch("modules.services.donation_ledger_service.DonationLedgerEntry") as LE:
            entry_instance = MagicMock()
            LE.side_effect = lambda **kw: _capture(entry_instance, kw)

            svc.record_settlement(
                provider_type="ethereum",
                external_transaction_id="0xdeadbeef",
                gross_amount=Decimal("0.05"),
                currency="ETH",  # No FX provided
            )

            captured = entry_instance._captured_kwargs
            assert captured["state"] == "pending"
            assert captured["gross_amount_usd"] == Decimal("0")


class TestIdempotency:
    def test_record_returns_existing_when_duplicate_external_id(self):
        existing = MagicMock(id=99, state="settled")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing

        svc = DonationLedgerService(db, ecosystem_id=42)
        result = svc.record_settlement(
            provider_type="stripe",
            external_transaction_id="ch_dup",
            gross_amount=Decimal("5.00"),
            currency="USD",
        )

        assert result is existing
        db.add.assert_not_called()


class TestValidation:
    def test_zero_or_negative_gross_amount_raises(self):
        db = MagicMock()
        svc = DonationLedgerService(db, ecosystem_id=42)
        with pytest.raises(LedgerError):
            svc.record_settlement(
                provider_type="stripe",
                external_transaction_id="ch_bad",
                gross_amount=Decimal("0"),
                currency="USD",
            )


class TestRefundAndChargeback:
    def test_refund_zeroes_out_payout_and_recomputes(self):
        # Build a settled entry returned by get_entry()
        entry = MagicMock(
            id=7, state="settled", donor_id=3, campaign_id=2,
            tenant_payout_usd=Decimal("10"), platform_fee_usd=Decimal("1"),
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = entry

        svc = DonationLedgerService(db, ecosystem_id=42)
        with patch.object(svc, "_recompute_caches") as rc:
            result = svc.mark_refunded(7, reason="user requested")

        assert result is entry
        assert entry.state == "refunded"
        assert entry.refund_reason == "user requested"
        assert entry.tenant_payout_usd == Decimal("0")
        assert entry.platform_fee_usd == Decimal("0")
        rc.assert_called_once_with(entry)

    def test_refund_idempotent_when_already_refunded(self):
        entry = MagicMock(id=7, state="refunded")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = entry
        svc = DonationLedgerService(db, ecosystem_id=42)

        result = svc.mark_refunded(7)
        assert result is entry
        # No second commit / state transition

    def test_chargeback_transitions_to_chargeback(self):
        entry = MagicMock(
            id=8, state="settled", donor_id=None, campaign_id=None,
            tenant_payout_usd=Decimal("20"), platform_fee_usd=Decimal("2"),
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = entry
        svc = DonationLedgerService(db, ecosystem_id=42)

        with patch.object(svc, "_recompute_caches"):
            result = svc.mark_chargeback(8, reason="dispute_lost")

        assert result is entry
        assert entry.state == "chargeback"
        assert entry.tenant_payout_usd == Decimal("0")


# ---------------------------------------------------------------------------


def _capture(instance, kwargs):
    """Helper: stash kwargs on the mocked entry so we can assert on them."""
    instance._captured_kwargs = kwargs
    # Provide id on refresh
    instance.id = 1
    instance.state = kwargs.get("state", "pending")
    instance.donor_id = kwargs.get("donor_id")
    instance.campaign_id = kwargs.get("campaign_id")
    return instance
