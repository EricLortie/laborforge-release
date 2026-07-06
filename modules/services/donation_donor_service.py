"""
Donation Donor Service

Optional supporter records — created when a donation arrives with attribution
metadata (name/email/message) or when a donor opts into the public wall.

The donor row is the bridge between an anonymous payment and a named human or
org. PII (email, address) lives here; the public wall renders only display_name
+ message + amount-if-shared via `to_public_dict()`.
"""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from modules.models import DonationDonor, DonationLedgerEntry

logger = logging.getLogger(__name__)


class DonationDonorService:
    """Manage donor records and produce the public donor wall."""

    def __init__(self, db: Session, ecosystem_id: int, user_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id

    # -- Lookup -------------------------------------------------------------

    def get_donor(self, donor_id: int) -> Optional[DonationDonor]:
        return (
            self.db.query(DonationDonor)
            .filter(
                DonationDonor.id == donor_id,
                DonationDonor.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

    def find_by_email(self, email: str) -> Optional[DonationDonor]:
        if not email:
            return None
        return (
            self.db.query(DonationDonor)
            .filter(
                DonationDonor.ecosystem_id == self.ecosystem_id,
                func.lower(DonationDonor.email) == email.lower(),
            )
            .first()
        )

    def find_by_user(self, user_id: int) -> Optional[DonationDonor]:
        return (
            self.db.query(DonationDonor)
            .filter(
                DonationDonor.ecosystem_id == self.ecosystem_id,
                DonationDonor.user_id == user_id,
            )
            .first()
        )

    # -- Mutations ----------------------------------------------------------

    def get_or_create(
        self,
        display_name: Optional[str] = None,
        email: Optional[str] = None,
        user_id: Optional[int] = None,
        message: Optional[str] = None,
        public_attribution: bool = False,
        show_amount: bool = True,
        wants_tax_receipt: bool = False,
    ) -> Optional[DonationDonor]:
        """
        Resolve to an existing donor by (ecosystem, email) or (ecosystem, user_id),
        else create. Returns None if no identity is provided (donor stays anonymous).
        """
        if not display_name and not email and not user_id:
            return None

        donor = None
        if email:
            donor = self.find_by_email(email)
        if not donor and user_id:
            donor = self.find_by_user(user_id)

        if donor:
            # Patch in any newly provided fields without overwriting existing values
            if display_name and not donor.display_name:
                donor.display_name = display_name
            if message and not donor.message:
                donor.message = message
            if public_attribution and not donor.public_attribution:
                donor.public_attribution = True
            if wants_tax_receipt and not donor.wants_tax_receipt:
                donor.wants_tax_receipt = True
            self.db.commit()
            self.db.refresh(donor)
            return donor

        donor = DonationDonor(
            ecosystem_id=self.ecosystem_id,
            display_name=display_name,
            email=email.lower() if email else None,
            user_id=user_id,
            message=message,
            public_attribution=public_attribution,
            show_amount=show_amount,
            wants_tax_receipt=wants_tax_receipt,
        )
        self.db.add(donor)
        self.db.commit()
        self.db.refresh(donor)
        logger.info(
            f"Created donor row id={donor.id} for ecosystem {self.ecosystem_id} "
            f"(public_attribution={public_attribution})"
        )
        return donor

    def update_donor(self, donor_id: int, **kwargs) -> Optional[DonationDonor]:
        donor = self.get_donor(donor_id)
        if not donor:
            return None
        allowed = {
            "display_name", "email", "message",
            "public_attribution", "show_amount", "wants_tax_receipt",
            "receipt_address",
        }
        for key, value in kwargs.items():
            if key in allowed:
                setattr(donor, key, value)
        self.db.commit()
        self.db.refresh(donor)
        return donor

    def delete_donor(self, donor_id: int) -> bool:
        donor = self.get_donor(donor_id)
        if not donor:
            return False
        self.db.delete(donor)
        self.db.commit()
        return True

    # -- Aggregates / wall --------------------------------------------------

    def recompute_aggregates(self, donor_id: int) -> Optional[DonationDonor]:
        """Recompute total_donated_usd_cached / donation_count_cached from ledger."""
        donor = self.get_donor(donor_id)
        if not donor:
            return None

        settled_total = (
            self.db.query(func.coalesce(func.sum(DonationLedgerEntry.gross_amount_usd), 0))
            .filter(
                DonationLedgerEntry.donor_id == donor_id,
                DonationLedgerEntry.state == "settled",
            )
            .scalar()
        )
        count = (
            self.db.query(func.count(DonationLedgerEntry.id))
            .filter(
                DonationLedgerEntry.donor_id == donor_id,
                DonationLedgerEntry.state == "settled",
            )
            .scalar()
        )
        first_at = (
            self.db.query(func.min(DonationLedgerEntry.settled_at))
            .filter(
                DonationLedgerEntry.donor_id == donor_id,
                DonationLedgerEntry.state == "settled",
            )
            .scalar()
        )
        last_at = (
            self.db.query(func.max(DonationLedgerEntry.settled_at))
            .filter(
                DonationLedgerEntry.donor_id == donor_id,
                DonationLedgerEntry.state == "settled",
            )
            .scalar()
        )

        donor.total_donated_usd_cached = Decimal(str(settled_total or 0))
        donor.donation_count_cached = int(count or 0)
        donor.first_donation_at = first_at
        donor.last_donation_at = last_at
        self.db.commit()
        self.db.refresh(donor)
        return donor

    def get_donor_wall(
        self,
        limit: int = 50,
        order: str = "amount",  # "amount" (high score) or "recent"
        campaign_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Public donor wall — high-score table for the arcade page.

        Only includes donors who opted into public_attribution. PII fields are
        stripped via DonationDonor.to_public_dict().

        If campaign_id is supplied, filters to donors who contributed to that
        campaign (joins through ledger).
        """
        query = self.db.query(DonationDonor).filter(
            DonationDonor.ecosystem_id == self.ecosystem_id,
            DonationDonor.public_attribution == True,  # noqa: E712
            DonationDonor.donation_count_cached > 0,
        )

        if campaign_id is not None:
            # Restrict to donors with at least one settled ledger entry on this campaign
            sub = (
                self.db.query(DonationLedgerEntry.donor_id)
                .filter(
                    DonationLedgerEntry.campaign_id == campaign_id,
                    DonationLedgerEntry.state == "settled",
                    DonationLedgerEntry.donor_id.isnot(None),
                )
                .distinct()
                .subquery()
            )
            query = query.filter(DonationDonor.id.in_(sub))

        if order == "recent":
            query = query.order_by(desc(DonationDonor.last_donation_at))
        else:
            query = query.order_by(desc(DonationDonor.total_donated_usd_cached))

        return [d.to_public_dict() for d in query.limit(min(limit, 200)).all()]

    def list_admin_donors(
        self,
        limit: int = 100,
        offset: int = 0,
        public_only: bool = False,
    ) -> List[DonationDonor]:
        query = self.db.query(DonationDonor).filter(
            DonationDonor.ecosystem_id == self.ecosystem_id
        )
        if public_only:
            query = query.filter(DonationDonor.public_attribution == True)  # noqa: E712
        return (
            query.order_by(desc(DonationDonor.total_donated_usd_cached))
            .limit(min(limit, 500))
            .offset(offset)
            .all()
        )
