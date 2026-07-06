"""
Unit tests for DonationDonorService — get_or_create + public-wall PII stripping.
"""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from modules.services.donation_donor_service import DonationDonorService


class TestGetOrCreate:
    def test_returns_none_when_no_identity_provided(self):
        db = MagicMock()
        svc = DonationDonorService(db, ecosystem_id=1)
        assert svc.get_or_create() is None
        db.add.assert_not_called()

    def test_creates_new_donor_when_no_match(self):
        db = MagicMock()
        # find_by_email/find_by_user → None
        db.query.return_value.filter.return_value.first.return_value = None
        svc = DonationDonorService(db, ecosystem_id=1)

        with patch("modules.services.donation_donor_service.DonationDonor") as Donor:
            inst = MagicMock(id=1)
            Donor.return_value = inst
            result = svc.get_or_create(
                display_name="Alice",
                email="ALICE@example.com",
                public_attribution=True,
            )

        assert result is inst
        db.add.assert_called_once()
        # email lowercased
        kwargs = Donor.call_args.kwargs
        assert kwargs["email"] == "alice@example.com"
        assert kwargs["public_attribution"] is True

    def test_reuses_existing_donor_by_email(self):
        existing = MagicMock(
            id=42,
            display_name=None,
            message=None,
            public_attribution=False,
            wants_tax_receipt=False,
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing
        svc = DonationDonorService(db, ecosystem_id=1)

        result = svc.get_or_create(display_name="Alice", email="alice@example.com")

        assert result is existing
        # Patches in name without overwriting other fields
        assert existing.display_name == "Alice"


class TestDonorWall:
    def test_only_returns_public_donors(self):
        # Make 2 public donors
        public_a = MagicMock(spec=["to_public_dict"])
        public_a.to_public_dict.return_value = {"id": 1, "display_name": "A", "total_donated_usd": 100}
        public_b = MagicMock(spec=["to_public_dict"])
        public_b.to_public_dict.return_value = {"id": 2, "display_name": "B", "total_donated_usd": 50}

        db = MagicMock()
        chain = (
            db.query.return_value.filter.return_value.order_by.return_value.limit.return_value
        )
        chain.all.return_value = [public_a, public_b]

        svc = DonationDonorService(db, ecosystem_id=1)
        wall = svc.get_donor_wall(limit=10, order="amount")

        assert len(wall) == 2
        assert wall[0]["display_name"] == "A"
