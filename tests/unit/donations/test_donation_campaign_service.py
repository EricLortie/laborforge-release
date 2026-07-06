"""
Unit tests for DonationCampaignService — progress math + slug uniqueness.
"""

from decimal import Decimal
from unittest.mock import MagicMock

from modules.services.donation_campaign_service import DonationCampaignService


class TestProgress:
    def test_get_progress_with_target(self):
        campaign = MagicMock(
            id=1,
            slug="art-fund",
            total_raised_cached=Decimal("250"),
            target_amount=Decimal("1000"),
            currency="USD",
            donor_count_cached=12,
            ends_at=None,
            stretch_goals=[],
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = campaign

        svc = DonationCampaignService(db, ecosystem_id=1)
        progress = svc.get_progress(1)

        assert progress["raised_usd"] == 250.0
        assert progress["target_usd"] == 1000.0
        assert progress["percent"] == 25.0
        assert progress["donor_count"] == 12

    def test_get_progress_no_target_returns_null_percent(self):
        campaign = MagicMock(
            id=1,
            slug="open-tip",
            total_raised_cached=Decimal("500"),
            target_amount=None,
            currency="USD",
            donor_count_cached=8,
            ends_at=None,
            stretch_goals=[],
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = campaign
        svc = DonationCampaignService(db, ecosystem_id=1)

        progress = svc.get_progress(1)
        assert progress["target_usd"] is None
        assert progress["percent"] is None

    def test_get_progress_returns_none_when_campaign_missing(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        svc = DonationCampaignService(db, ecosystem_id=1)
        assert svc.get_progress(99) is None
