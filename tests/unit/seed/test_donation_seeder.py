"""Tests for the donation seeder.

Exercises both entry points:
- ``seed_donations(db)`` — platform-level (reads donations.yaml)
- ``apply_donation_block(db, ecosystem, block)`` — per-tenant
  inline block (used by the ecosystem seeder)

Tests use a real DB session against the test stack. Real session
matters because the seeder uses ``db.flush()`` for FK-driven id
resolution and ``setattr`` for upserts; faking that loses the
contract tested here.

Pinned contracts:
  - Idempotency: re-seeding does not duplicate rows
  - Schema validation: bad recurrence/amount/missing slug rejected
  - Full field coverage: api_key_secret_ref + webhook_secret_ref +
    crypto wallet fields are persisted on create (the previous
    seeder dropped these — pin so it doesn't regress)
  - Campaign upsert: separate scoping (ecosystem_id not config_id)
  - Tenant isolation: two ecosystems get independent configs
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict

import pytest

from modules.database import SessionLocal
from modules.models import (
    DonationCampaign,
    DonationConfig,
    DonationTier,
    Ecosystem,
    PaymentProvider,
)
from modules.seed_donations import (
    VALID_RECURRENCE_INTERVALS,
    apply_donation_block,
    seed_donations,
)


@pytest.fixture
def db():
    """Real session against the test DB.

    Tracks ecosystems / configs / tiers / providers / campaigns
    created during the test and cleans them up. Order matters:
    delete tiers and providers (FK to DonationConfig) before
    DonationConfig; delete campaigns (FK to Ecosystem) anytime;
    DonationConfig last before Ecosystems.
    """
    session = SessionLocal()
    eco_ids: list[int] = []

    yield session, eco_ids

    try:
        if eco_ids:
            # Cascades handle the rest: Ecosystem→DonationConfig
            # cascades to tiers + providers; campaigns reference
            # Ecosystem so they cascade too.
            session.query(DonationCampaign).filter(
                DonationCampaign.ecosystem_id.in_(eco_ids)
            ).delete(synchronize_session=False)
            session.query(DonationTier).filter(
                DonationTier.config_id.in_(
                    session.query(DonationConfig.id).filter(
                        DonationConfig.ecosystem_id.in_(eco_ids)
                    )
                )
            ).delete(synchronize_session=False)
            session.query(PaymentProvider).filter(
                PaymentProvider.config_id.in_(
                    session.query(DonationConfig.id).filter(
                        DonationConfig.ecosystem_id.in_(eco_ids)
                    )
                )
            ).delete(synchronize_session=False)
            session.query(DonationConfig).filter(
                DonationConfig.ecosystem_id.in_(eco_ids)
            ).delete(synchronize_session=False)
            session.query(Ecosystem).filter(
                Ecosystem.id.in_(eco_ids)
            ).delete(synchronize_session=False)
        session.commit()
    finally:
        session.close()


def _make_ecosystem(session, eco_ids: list[int], slug: str) -> Ecosystem:
    eco = Ecosystem(
        name=f"test-{slug}",
        slug=f"test-donations-{slug}",
        description="donation seeder test fixture",
        is_active=True,
    )
    session.add(eco)
    session.flush()
    eco_ids.append(eco.id)
    return eco


# ---------------------------------------------------------------------------
# apply_donation_block: the core upsert path
# ---------------------------------------------------------------------------


class TestApplyDonationBlock:

    def test_creates_config_with_minimal_block(self, db):
        session, eco_ids = db
        eco = _make_ecosystem(session, eco_ids, "minimal")

        results = apply_donation_block(session, ecosystem=eco, block={})
        session.commit()

        assert results["config_created"] is True
        assert results["config_updated"] is False
        cfg = (
            session.query(DonationConfig)
            .filter(DonationConfig.ecosystem_id == eco.id)
            .one()
        )
        assert cfg.is_active is True  # default enabled
        assert cfg.page_title == "Insert Tokens to Continue"
        assert cfg.header_text == "INSERT COIN"
        assert cfg.theme_color == "#FFD700"

    def test_config_disabled_when_yaml_says_so(self, db):
        session, eco_ids = db
        eco = _make_ecosystem(session, eco_ids, "disabled")

        results = apply_donation_block(
            session,
            ecosystem=eco,
            block={"config": {"enabled": False}},
        )
        session.commit()

        cfg = (
            session.query(DonationConfig)
            .filter(DonationConfig.ecosystem_id == eco.id)
            .one()
        )
        assert cfg.is_active is False

    def test_tier_create_with_all_fields(self, db):
        session, eco_ids = db
        eco = _make_ecosystem(session, eco_ids, "tier-full")

        block: Dict[str, Any] = {
            "tiers": [
                {
                    "slug": "gold",
                    "name": "Gold Token",
                    "amount": 50.00,
                    "currency": "USD",
                    "description": "Funds a week.",
                    "tagline": "10 CREDITS",
                    "icon": "sparkle",
                    "color": "#FFD700",
                    "is_popular": True,
                    "payment_url": "https://buy.stripe.com/test_gold",
                    "stripe_price_id": "price_test_gold",
                    "recurrence_interval": "once",
                    "sort_order": 2,
                }
            ]
        }
        results = apply_donation_block(session, ecosystem=eco, block=block)
        session.commit()

        assert results["tiers_created"] == 1
        tier = session.query(DonationTier).filter(
            DonationTier.slug == "gold"
        ).one()
        assert tier.name == "Gold Token"
        assert tier.amount == Decimal("50.00")
        assert tier.currency == "USD"
        assert tier.tagline == "10 CREDITS"
        assert tier.is_popular is True
        assert tier.payment_url == "https://buy.stripe.com/test_gold"
        assert tier.stripe_price_id == "price_test_gold"
        assert tier.recurrence_interval == "once"
        assert tier.sort_order == 2

    def test_tier_rejects_missing_slug(self, db):
        session, eco_ids = db
        eco = _make_ecosystem(session, eco_ids, "tier-noslug")

        results = apply_donation_block(
            session, ecosystem=eco,
            block={"tiers": [{"amount": 5, "name": "Anon"}]},
        )
        assert results["tiers_created"] == 0
        assert any("slug" in e for e in results["errors"])

    def test_tier_rejects_invalid_recurrence(self, db):
        session, eco_ids = db
        eco = _make_ecosystem(session, eco_ids, "tier-recur")

        results = apply_donation_block(
            session,
            ecosystem=eco,
            block={
                "tiers": [
                    {
                        "slug": "bad",
                        "name": "Bad",
                        "amount": 5,
                        "recurrence_interval": "biennially",
                    }
                ]
            },
        )
        assert results["tiers_created"] == 0
        assert any("recurrence_interval" in e for e in results["errors"])

    def test_tier_rejects_non_positive_amount(self, db):
        session, eco_ids = db
        eco = _make_ecosystem(session, eco_ids, "tier-amt")

        results = apply_donation_block(
            session,
            ecosystem=eco,
            block={
                "tiers": [
                    {"slug": "zero", "name": "Zero", "amount": 0},
                    {"slug": "neg", "name": "Neg", "amount": -5},
                    {"slug": "bogus", "name": "Bogus", "amount": "not-a-number"},
                ]
            },
        )
        assert results["tiers_created"] == 0
        assert len(results["errors"]) == 3
        for e in results["errors"]:
            assert "amount" in e

    def test_provider_create_persists_all_fields(self, db):
        """Pin the previous-version bug: api_key_secret_ref,
        webhook_secret_ref, config_json, and crypto fields used
        to be dropped on the CREATE path. Pin that they're
        persisted now."""
        session, eco_ids = db
        eco = _make_ecosystem(session, eco_ids, "provider-full")

        block: Dict[str, Any] = {
            "providers": [
                {
                    "provider_type": "stripe",
                    "name": "Stripe",
                    "api_key_secret_ref": "platform:stripe:secret_key",
                    "webhook_secret_ref": "platform:stripe:webhook_secret",
                    "config_json": {"test": True},
                    "icon": "credit-card",
                    "color": "#635BFF",
                    "button_text": "Pay with Card",
                    "is_primary": True,
                    "sort_order": 0,
                },
                {
                    "provider_type": "ethereum",
                    "name": "ETH wallet",
                    "wallet_address": "0xCAFE0000000000000000000000000000000000FE",
                    "wallet_chain": "ethereum:1",
                    "qr_code_uri": "ethereum:0xCAFE...?value=5e18",
                    "sort_order": 5,
                },
            ]
        }
        results = apply_donation_block(session, ecosystem=eco, block=block)
        session.commit()

        assert results["providers_created"] == 2

        stripe = (
            session.query(PaymentProvider)
            .filter(PaymentProvider.provider_type == "stripe")
            .join(DonationConfig)
            .filter(DonationConfig.ecosystem_id == eco.id)
            .one()
        )
        assert stripe.api_key_secret_ref == "platform:stripe:secret_key"
        assert stripe.webhook_secret_ref == "platform:stripe:webhook_secret"
        assert stripe.config_json == {"test": True}
        assert stripe.is_primary is True

        eth = (
            session.query(PaymentProvider)
            .filter(PaymentProvider.provider_type == "ethereum")
            .join(DonationConfig)
            .filter(DonationConfig.ecosystem_id == eco.id)
            .one()
        )
        assert eth.wallet_address == "0xCAFE0000000000000000000000000000000000FE"
        assert eth.wallet_chain == "ethereum:1"
        assert eth.qr_code_uri.startswith("ethereum:")

    def test_campaign_create(self, db):
        session, eco_ids = db
        eco = _make_ecosystem(session, eco_ids, "camp")

        block: Dict[str, Any] = {
            "campaigns": [
                {
                    "slug": "q3-2026",
                    "name": "Q3 2026 fundraiser",
                    "target_amount": 5000,
                    "currency": "USD",
                    "is_featured": True,
                    "stretch_goals": [
                        {"amount": 7500, "description": "Unlocks X"},
                    ],
                }
            ]
        }
        results = apply_donation_block(session, ecosystem=eco, block=block)
        session.commit()

        assert results["campaigns_created"] == 1
        camp = (
            session.query(DonationCampaign)
            .filter(
                DonationCampaign.ecosystem_id == eco.id,
                DonationCampaign.slug == "q3-2026",
            )
            .one()
        )
        assert camp.name == "Q3 2026 fundraiser"
        assert camp.target_amount == Decimal("5000")
        assert camp.is_featured is True
        assert camp.stretch_goals == [
            {"amount": 7500, "description": "Unlocks X"}
        ]


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


class TestIdempotency:

    def test_reseed_does_not_duplicate(self, db):
        session, eco_ids = db
        eco = _make_ecosystem(session, eco_ids, "idem")

        block = {
            "config": {"page_title": "Help us"},
            "tiers": [
                {"slug": "small", "amount": 5, "name": "Small"},
                {"slug": "big", "amount": 50, "name": "Big"},
            ],
            "providers": [
                {"provider_type": "stripe", "name": "Stripe"},
            ],
        }

        # First seed.
        r1 = apply_donation_block(session, ecosystem=eco, block=block)
        session.commit()
        assert r1["config_created"] is True
        assert r1["tiers_created"] == 2
        assert r1["providers_created"] == 1

        # Re-seed — same block. Should update, not create.
        r2 = apply_donation_block(session, ecosystem=eco, block=block)
        session.commit()
        assert r2["config_created"] is False
        assert r2["config_updated"] is True
        assert r2["tiers_created"] == 0
        assert r2["tiers_updated"] == 2
        assert r2["providers_created"] == 0
        assert r2["providers_updated"] == 1

        # Counts in DB unchanged.
        assert (
            session.query(DonationTier)
            .join(DonationConfig)
            .filter(DonationConfig.ecosystem_id == eco.id)
            .count()
            == 2
        )
        assert (
            session.query(PaymentProvider)
            .join(DonationConfig)
            .filter(DonationConfig.ecosystem_id == eco.id)
            .count()
            == 1
        )

    def test_reseed_updates_changed_fields(self, db):
        session, eco_ids = db
        eco = _make_ecosystem(session, eco_ids, "update")

        apply_donation_block(
            session,
            ecosystem=eco,
            block={
                "tiers": [
                    {"slug": "p", "amount": 5, "name": "Pre"},
                ]
            },
        )
        session.commit()

        # Change amount + name on re-seed.
        apply_donation_block(
            session,
            ecosystem=eco,
            block={
                "tiers": [
                    {"slug": "p", "amount": 10, "name": "Post"},
                ]
            },
        )
        session.commit()

        tier = (
            session.query(DonationTier)
            .join(DonationConfig)
            .filter(
                DonationConfig.ecosystem_id == eco.id,
                DonationTier.slug == "p",
            )
            .one()
        )
        assert tier.amount == Decimal("10")
        assert tier.name == "Post"


# ---------------------------------------------------------------------------
# Tenant isolation
# ---------------------------------------------------------------------------


class TestTenantIsolation:

    def test_two_ecosystems_independent_configs(self, db):
        session, eco_ids = db
        eco_a = _make_ecosystem(session, eco_ids, "iso-a")
        eco_b = _make_ecosystem(session, eco_ids, "iso-b")

        apply_donation_block(
            session,
            ecosystem=eco_a,
            block={
                "config": {"page_title": "Tenant A"},
                "tiers": [{"slug": "shared-slug", "amount": 5, "name": "A"}],
            },
        )
        apply_donation_block(
            session,
            ecosystem=eco_b,
            block={
                "config": {"page_title": "Tenant B"},
                "tiers": [{"slug": "shared-slug", "amount": 50, "name": "B"}],
            },
        )
        session.commit()

        cfg_a = session.query(DonationConfig).filter(
            DonationConfig.ecosystem_id == eco_a.id
        ).one()
        cfg_b = session.query(DonationConfig).filter(
            DonationConfig.ecosystem_id == eco_b.id
        ).one()

        assert cfg_a.page_title == "Tenant A"
        assert cfg_b.page_title == "Tenant B"

        # Tier with same slug exists under both configs but with
        # different amounts — the unique constraint is
        # (config_id, slug), not (ecosystem_id, slug), so this works.
        tier_a = (
            session.query(DonationTier)
            .filter(DonationTier.config_id == cfg_a.id)
            .one()
        )
        tier_b = (
            session.query(DonationTier)
            .filter(DonationTier.config_id == cfg_b.id)
            .one()
        )
        assert tier_a.amount == Decimal("5")
        assert tier_a.name == "A"
        assert tier_b.amount == Decimal("50")
        assert tier_b.name == "B"


# ---------------------------------------------------------------------------
# seed_donations (platform YAML path)
# ---------------------------------------------------------------------------


class TestSeedDonationsPlatformYAML:

    def test_loads_and_applies_platform_yaml(self, db):
        """Smoke test: seed_donations() reads the actual yaml and
        creates the expected platform-default rows.

        This test mutates the admin ecosystem if one exists, so it
        cleans up its own additions but does not roll back the
        admin row itself.
        """
        session, _ = db

        # Look at the state before — count of tiers under admin
        # ecosystem's config, if any.
        admin = (
            session.query(Ecosystem).filter(Ecosystem.id == 1).first()
        )
        if admin is None:
            pytest.skip("admin ecosystem not present in test DB")

        results = seed_donations(session)
        # Note: don't commit; the seeder commits internally.

        assert results.get("errors", []) == [], (
            f"seed_donations reported errors: {results.get('errors')}"
        )
        # On a fresh test DB this would be config_created=True;
        # on a stack that's already been seeded, it's
        # config_updated=True. Either is fine — pin that at least
        # one is true.
        assert (
            results["config_created"] or results["config_updated"]
        ), "expected platform DonationConfig to be created or updated"

        cfg = session.query(DonationConfig).filter(
            DonationConfig.ecosystem_id == admin.id
        ).first()
        assert cfg is not None
        # The donations.yaml ships at least bronze + silver + gold +
        # platinum tiers; pin that they're all wired.
        slugs = {
            t.slug
            for t in session.query(DonationTier)
            .filter(DonationTier.config_id == cfg.id)
            .all()
        }
        assert {"bronze", "silver", "gold", "platinum"} <= slugs

        # Pin stripe provider with secret refs.
        stripe = (
            session.query(PaymentProvider)
            .filter(
                PaymentProvider.config_id == cfg.id,
                PaymentProvider.provider_type == "stripe",
            )
            .first()
        )
        assert stripe is not None
        assert stripe.api_key_secret_ref == "platform:stripe:secret_key"
        assert stripe.webhook_secret_ref == "platform:stripe:webhook_secret"


# ---------------------------------------------------------------------------
# Constants pinning (catches accidental schema drift)
# ---------------------------------------------------------------------------


class TestConstants:

    def test_recurrence_interval_set_pinned(self):
        # If the DonationTier model adds a recurrence interval,
        # this list must update too. Forces a paired change.
        assert VALID_RECURRENCE_INTERVALS == frozenset(
            {"once", "weekly", "monthly", "yearly"}
        )
