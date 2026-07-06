"""Tests for donation Stripe Checkout session creation.

The service wraps stripe.checkout.Session.create and is the
contract between the donate page POST and the webhook handler's
metadata parser. We test:

  - validation (tier resolution, amount bounds, currency, donor
    fields, disabled-config rejection)
  - Stripe metadata shape (the pinned contract with the webhook
    handler in stripe_webhooks.py)
  - line_items shape (Stripe Price for tiers with stripe_price_id,
    price_data otherwise)
  - default success/cancel URLs per launch-architecture (b)
    (platform / tenant routes)
  - per-ecosystem max_amount_cents override
  - failure paths surface as CheckoutError

Mocks stripe.checkout.Session.create — no real Stripe API call.
"""

from __future__ import annotations

import os
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import uuid

import pytest

from modules.database import SessionLocal
from modules.models import DonationConfig, DonationTier, Ecosystem, PaymentProvider
from modules.services.donation_checkout_service import (
    DEFAULT_MAX_AMOUNT_CENTS,
    STRIPE_MIN_AMOUNT_CENTS,
    CheckoutError,
    create_donation_checkout_session,
)


# ---------------------------------------------------------------------------
# Fixtures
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
def patched_stripe():
    """Stand-in for stripe with a controllable Session.create."""
    fake_stripe = MagicMock()
    fake_stripe.api_key = "sk_test_fake"
    fake_session = SimpleNamespace(
        id="cs_test_fake_session_id",
        url="https://checkout.stripe.com/c/pay/cs_test_fake",
    )
    fake_stripe.checkout.Session.create = MagicMock(return_value=fake_session)
    with patch(
        "modules.services.payment_rails.StripePaymentRail._stripe",
        return_value=fake_stripe,
    ):
        yield fake_stripe


def _unique_slug(prefix: str) -> str:
    """Append a uuid suffix so test runs don't collide on the
    ``ecosystems_slug_key`` / ``ecosystems_name_key`` unique constraints
    when a prior run aborted before its ``_cleanup`` could finish."""
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _make_ecosystem(db, slug: str, **kwargs) -> Ecosystem:
    eco = Ecosystem(
        name=kwargs.pop("name", slug.replace("-", " ").title()),
        slug=slug,
        is_active=True,
        **kwargs,
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


def _make_config(db, ecosystem_id: int, *, is_active: bool = True) -> DonationConfig:
    cfg = DonationConfig(
        ecosystem_id=ecosystem_id,
        is_active=is_active,
        page_title="Test",
        header_text="INSERT COIN",
        thank_you_title="Thanks",
    )
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    return cfg


def _make_tier(
    db,
    config_id: int,
    *,
    slug: str,
    amount: str = "10.00",
    stripe_price_id: str = None,
) -> DonationTier:
    tier = DonationTier(
        config_id=config_id,
        slug=slug,
        name=slug.title(),
        amount=Decimal(amount),
        currency="USD",
        recurrence_interval="once",
        stripe_price_id=stripe_price_id,
        is_active=True,
    )
    db.add(tier)
    db.commit()
    db.refresh(tier)
    return tier


def _make_stripe_provider(db, config_id: int) -> PaymentProvider:
    prov = PaymentProvider(
        config_id=config_id,
        provider_type="stripe",
        name="Stripe",
        is_active=True,
        is_primary=True,
    )
    db.add(prov)
    db.commit()
    db.refresh(prov)
    return prov


def _cleanup(db, ecosystem_ids):
    """Tear down test rows. Rolls back any uncommitted-or-poisoned
    transaction first so cleanup can run even if the test body raised
    an assertion / DB error (otherwise ``InFailedSqlTransaction``
    cascades through the cleanup DELETEs and leaves debris for the
    next run)."""
    if not ecosystem_ids:
        return
    db.rollback()
    db.query(PaymentProvider).filter(
        PaymentProvider.config_id.in_(
            db.query(DonationConfig.id).filter(
                DonationConfig.ecosystem_id.in_(ecosystem_ids)
            )
        )
    ).delete(synchronize_session=False)
    db.query(DonationTier).filter(
        DonationTier.config_id.in_(
            db.query(DonationConfig.id).filter(
                DonationConfig.ecosystem_id.in_(ecosystem_ids)
            )
        )
    ).delete(synchronize_session=False)
    db.query(DonationConfig).filter(
        DonationConfig.ecosystem_id.in_(ecosystem_ids)
    ).delete(synchronize_session=False)
    db.query(Ecosystem).filter(Ecosystem.id.in_(ecosystem_ids)).delete(
        synchronize_session=False
    )
    db.commit()


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class TestValidation:

    def test_rejects_when_stripe_not_installed(self, db):
        eco = _make_ecosystem(db, _unique_slug("chk-no-stripe"))
        _make_config(db, eco.id)
        try:
            with patch(
                "modules.services.payment_rails.StripePaymentRail._stripe",
                return_value=None,
            ):
                with pytest.raises(CheckoutError, match="not installed"):
                    create_donation_checkout_session(
                        db, ecosystem_id=eco.id, amount_cents=500
                    )
        finally:
            _cleanup(db, [eco.id])

    def test_rejects_when_api_key_missing(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-no-key"))
        _make_config(db, eco.id)
        try:
            patched_stripe.api_key = ""
            with pytest.raises(CheckoutError, match="STRIPE_SECRET_KEY"):
                create_donation_checkout_session(
                    db, ecosystem_id=eco.id, amount_cents=500
                )
        finally:
            _cleanup(db, [eco.id])

    def test_rejects_when_donations_disabled(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-disabled"))
        _make_config(db, eco.id, is_active=False)
        try:
            with pytest.raises(CheckoutError, match="not enabled"):
                create_donation_checkout_session(
                    db, ecosystem_id=eco.id, amount_cents=500
                )
        finally:
            _cleanup(db, [eco.id])

    def test_rejects_amount_below_stripe_min(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-below-min"))
        _make_config(db, eco.id)
        try:
            with pytest.raises(CheckoutError, match="below Stripe minimum"):
                create_donation_checkout_session(
                    db, ecosystem_id=eco.id,
                    amount_cents=STRIPE_MIN_AMOUNT_CENTS - 1,
                )
        finally:
            _cleanup(db, [eco.id])

    def test_rejects_amount_above_max(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-above-max"))
        _make_config(db, eco.id)
        try:
            with pytest.raises(CheckoutError, match="above ecosystem max"):
                create_donation_checkout_session(
                    db, ecosystem_id=eco.id,
                    amount_cents=DEFAULT_MAX_AMOUNT_CENTS + 1,
                )
        finally:
            _cleanup(db, [eco.id])

    def test_rejects_unknown_tier_slug(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-bad-tier"))
        _make_config(db, eco.id)
        try:
            with pytest.raises(CheckoutError, match="not found or inactive"):
                create_donation_checkout_session(
                    db, ecosystem_id=eco.id, tier_slug="nonexistent"
                )
        finally:
            _cleanup(db, [eco.id])

    def test_rejects_missing_amount_when_no_tier(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-no-amt"))
        _make_config(db, eco.id)
        try:
            with pytest.raises(CheckoutError, match="required and must be positive"):
                create_donation_checkout_session(db, ecosystem_id=eco.id)
        finally:
            _cleanup(db, [eco.id])


# ---------------------------------------------------------------------------
# Successful checkout creation — happy paths
# ---------------------------------------------------------------------------


class TestCheckoutCreation:

    def test_tier_with_stripe_price_uses_price(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-tier-price"))
        cfg = _make_config(db, eco.id)
        _make_tier(db, cfg.id, slug="gold", stripe_price_id="price_xyz")
        try:
            result = create_donation_checkout_session(
                db, ecosystem_id=eco.id, tier_slug="gold"
            )
            assert result["checkout_url"].startswith("https://checkout.stripe.com")
            assert result["session_id"] == "cs_test_fake_session_id"

            # Verify line_items used the Stripe Price (not price_data)
            call = patched_stripe.checkout.Session.create.call_args
            line_items = call.kwargs["line_items"]
            assert line_items == [{"price": "price_xyz", "quantity": 1}]
        finally:
            _cleanup(db, [eco.id])

    def test_tier_without_stripe_price_uses_price_data(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-tier-noprice"))
        cfg = _make_config(db, eco.id)
        _make_tier(db, cfg.id, slug="bronze", amount="5.00")
        try:
            create_donation_checkout_session(
                db, ecosystem_id=eco.id, tier_slug="bronze"
            )
            call = patched_stripe.checkout.Session.create.call_args
            line_items = call.kwargs["line_items"]
            assert len(line_items) == 1
            item = line_items[0]
            assert "price" not in item
            assert item["price_data"]["currency"] == "usd"
            assert item["price_data"]["unit_amount"] == 500
            assert item["price_data"]["product_data"]["name"] == "Bronze"
        finally:
            _cleanup(db, [eco.id])

    def test_custom_amount_with_price_data(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-custom"), name="Test Eco")
        _make_config(db, eco.id)
        try:
            create_donation_checkout_session(
                db, ecosystem_id=eco.id, amount_cents=1234,
            )
            call = patched_stripe.checkout.Session.create.call_args
            item = call.kwargs["line_items"][0]
            assert item["price_data"]["unit_amount"] == 1234
            assert item["price_data"]["product_data"]["name"] == "Donation to Test Eco"
            # custom_amount=true is pinned in metadata so the webhook
            # can tell tiered from one-off donations apart.
            assert call.kwargs["metadata"]["custom_amount"] == "true"
        finally:
            _cleanup(db, [eco.id])


# ---------------------------------------------------------------------------
# Metadata contract with the webhook handler
# ---------------------------------------------------------------------------


class TestMetadataContract:
    """Pin the metadata fields the webhook handler parses.

    Changing these breaks the webhook — both sides need to update
    together. See modules/api/stripe_webhooks.py
    _resolve_donation_ecosystem_id / _record_donation_settlement.
    """

    def test_ecosystem_id_always_set(self, db, patched_stripe):
        slug = _unique_slug("chk-meta-eco")
        eco = _make_ecosystem(db, slug)
        _make_config(db, eco.id)
        try:
            create_donation_checkout_session(
                db, ecosystem_id=eco.id, amount_cents=500
            )
            meta = patched_stripe.checkout.Session.create.call_args.kwargs["metadata"]
            assert meta["ecosystem_id"] == str(eco.id)
            assert meta["ecosystem_slug"] == slug
        finally:
            _cleanup(db, [eco.id])

    def test_tier_metadata_when_tier_slug_provided(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-meta-tier"))
        cfg = _make_config(db, eco.id)
        tier = _make_tier(db, cfg.id, slug="patron", amount="100.00")
        try:
            create_donation_checkout_session(
                db, ecosystem_id=eco.id, tier_slug="patron"
            )
            meta = patched_stripe.checkout.Session.create.call_args.kwargs["metadata"]
            assert meta["donation_tier_id"] == str(tier.id)
            assert meta["donation_tier_slug"] == "patron"
        finally:
            _cleanup(db, [eco.id])

    def test_donor_id_threaded_to_metadata_and_client_ref(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-meta-donor"))
        _make_config(db, eco.id)
        try:
            create_donation_checkout_session(
                db, ecosystem_id=eco.id, amount_cents=500, donor_id=12345
            )
            call = patched_stripe.checkout.Session.create.call_args
            assert call.kwargs["metadata"]["donor_id"] == "12345"
            assert call.kwargs["client_reference_id"] == "12345"
        finally:
            _cleanup(db, [eco.id])

    def test_provider_id_set_when_stripe_provider_exists(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-meta-prov"))
        cfg = _make_config(db, eco.id)
        prov = _make_stripe_provider(db, cfg.id)
        try:
            create_donation_checkout_session(
                db, ecosystem_id=eco.id, amount_cents=500
            )
            meta = patched_stripe.checkout.Session.create.call_args.kwargs["metadata"]
            assert meta["donation_provider_id"] == str(prov.id)
        finally:
            _cleanup(db, [eco.id])

    def test_campaign_id_threaded(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-meta-camp"))
        _make_config(db, eco.id)
        try:
            create_donation_checkout_session(
                db, ecosystem_id=eco.id, amount_cents=500, campaign_id=42
            )
            meta = patched_stripe.checkout.Session.create.call_args.kwargs["metadata"]
            assert meta["donation_campaign_id"] == "42"
        finally:
            _cleanup(db, [eco.id])


# ---------------------------------------------------------------------------
# URLs + per-ecosystem max override
# ---------------------------------------------------------------------------


class TestUrlsAndOverrides:

    def test_default_success_url_for_platform(self, db, patched_stripe, monkeypatch):
        # Make laborforge.io the trusted platform base so the origin is honored
        # (the open-redirect guard only trusts the env-configured base / its
        # subdomains; the dev container sets BASE_URL=laborforge.localhost).
        monkeypatch.setenv("LABORFORGE_PUBLIC_BASE_URL", "https://laborforge.io")
        eco = _make_ecosystem(db, "admin", name="Platform")
        # admin is id-resolved by slug; force id=1 in this test isn't
        # practical (fixture creates a fresh id), but the service
        # checks BOTH (ecosystem_id == 1 OR slug == "admin").
        _make_config(db, eco.id)
        try:
            create_donation_checkout_session(
                db, ecosystem_id=eco.id, amount_cents=500,
                request_origin="https://laborforge.io",
            )
            call = patched_stripe.checkout.Session.create.call_args
            assert call.kwargs["success_url"].startswith(
                "https://laborforge.io/donate"
            )
            assert call.kwargs["cancel_url"].startswith(
                "https://laborforge.io/donate"
            )
        finally:
            _cleanup(db, [eco.id])

    def test_default_success_url_for_tenant(self, db, patched_stripe):
        eco = _make_ecosystem(db, "tenant-x")
        _make_config(db, eco.id)
        try:
            create_donation_checkout_session(
                db, ecosystem_id=eco.id, amount_cents=500,
                request_origin="https://x.app.io",
            )
            call = patched_stripe.checkout.Session.create.call_args
            assert "/ecosystem/tenant-x/donate" in call.kwargs["success_url"]
        finally:
            _cleanup(db, [eco.id])

    def test_explicit_urls_override_defaults(self, db, patched_stripe, monkeypatch):
        # Explicit success/cancel URLs only override when same-host as the
        # trusted base (open-redirect guard); trust custom.example.com here so
        # the client-supplied URLs are honored rather than rejected.
        monkeypatch.setenv("LABORFORGE_PUBLIC_BASE_URL", "https://custom.example.com")
        eco = _make_ecosystem(db, _unique_slug("chk-url-override"))
        _make_config(db, eco.id)
        try:
            create_donation_checkout_session(
                db, ecosystem_id=eco.id, amount_cents=500,
                success_url="https://custom.example.com/yay",
                cancel_url="https://custom.example.com/cancel",
            )
            call = patched_stripe.checkout.Session.create.call_args
            assert call.kwargs["success_url"] == "https://custom.example.com/yay"
            assert call.kwargs["cancel_url"] == "https://custom.example.com/cancel"
        finally:
            _cleanup(db, [eco.id])

    def test_ecosystem_settings_max_amount_override(self, db, patched_stripe):
        eco = _make_ecosystem(db, _unique_slug("chk-max-override"))
        eco.settings = {"donations": {"max_amount_cents": 50_000}}  # $500 cap
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(eco, "settings")
        db.commit()
        _make_config(db, eco.id)
        try:
            # 49_999 cents passes
            create_donation_checkout_session(
                db, ecosystem_id=eco.id, amount_cents=49_999
            )
            # 50_001 cents rejected (above override)
            with pytest.raises(CheckoutError, match="above ecosystem max"):
                create_donation_checkout_session(
                    db, ecosystem_id=eco.id, amount_cents=50_001
                )
        finally:
            _cleanup(db, [eco.id])
