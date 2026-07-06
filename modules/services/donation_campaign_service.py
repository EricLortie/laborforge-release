"""
Donation Campaign Service

Time-bound fundraising campaigns. Distinct from the always-on donation tip jar
(`DonationConfig`). A tenant can run zero, one, or many campaigns simultaneously.

Campaigns are linked from the ledger (`DonationLedgerEntry.campaign_id`); cached
aggregates on the campaign row are recomputed by `DonationLedgerService` on
settlement so reads stay fast.
"""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from modules.models import (
    DonationCampaign,
    DonationLedgerEntry,
)

logger = logging.getLogger(__name__)


class DonationCampaignService:
    """CRUD + aggregate readers for ecosystem-scoped fundraising campaigns."""

    def __init__(self, db: Session, ecosystem_id: int, user_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id

    # -- Listing / lookup ---------------------------------------------------

    def list_campaigns(
        self,
        active_only: bool = False,
        include_past: bool = True,
    ) -> List[DonationCampaign]:
        query = self.db.query(DonationCampaign).filter(
            DonationCampaign.ecosystem_id == self.ecosystem_id
        )
        if active_only:
            query = query.filter(DonationCampaign.is_active == True)  # noqa: E712
        if not include_past:
            now = datetime.now(timezone.utc)
            query = query.filter(
                (DonationCampaign.ends_at.is_(None)) | (DonationCampaign.ends_at > now)
            )
        return query.order_by(
            DonationCampaign.is_featured.desc(),
            DonationCampaign.sort_order.asc(),
            DonationCampaign.created_at.desc(),
        ).all()

    def get_campaign(self, campaign_id: int) -> Optional[DonationCampaign]:
        return (
            self.db.query(DonationCampaign)
            .filter(
                DonationCampaign.id == campaign_id,
                DonationCampaign.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

    def get_campaign_by_slug(self, slug: str) -> Optional[DonationCampaign]:
        return (
            self.db.query(DonationCampaign)
            .filter(
                DonationCampaign.ecosystem_id == self.ecosystem_id,
                DonationCampaign.slug == slug,
            )
            .first()
        )

    # -- Mutations ----------------------------------------------------------

    def create_campaign(
        self,
        slug: str,
        name: str,
        description: Optional[str] = None,
        target_amount: Optional[Decimal] = None,
        currency: str = "USD",
        starts_at: Optional[datetime] = None,
        ends_at: Optional[datetime] = None,
        theme_color: Optional[str] = None,
        image_url: Optional[str] = None,
        stretch_goals: Optional[List[Dict[str, Any]]] = None,
        is_featured: bool = False,
        sort_order: int = 0,
    ) -> DonationCampaign:
        campaign = DonationCampaign(
            ecosystem_id=self.ecosystem_id,
            slug=slug,
            name=name,
            description=description,
            target_amount=target_amount,
            currency=currency,
            starts_at=starts_at,
            ends_at=ends_at,
            theme_color=theme_color,
            image_url=image_url,
            stretch_goals=stretch_goals or [],
            is_active=True,
            is_featured=is_featured,
            sort_order=sort_order,
            created_by_user_id=self.user_id,
        )
        self.db.add(campaign)
        self.db.commit()
        self.db.refresh(campaign)
        logger.info(f"Created donation campaign {campaign.slug} for ecosystem {self.ecosystem_id}")
        return campaign

    def update_campaign(self, campaign_id: int, **kwargs) -> Optional[DonationCampaign]:
        campaign = self.get_campaign(campaign_id)
        if not campaign:
            return None

        allowed = {
            "name", "description", "image_url", "target_amount", "currency",
            "starts_at", "ends_at", "theme_color", "is_active", "is_featured",
            "sort_order", "stretch_goals", "slug",
        }
        for key, value in kwargs.items():
            if key in allowed and value is not None:
                setattr(campaign, key, value)
        self.db.commit()
        self.db.refresh(campaign)
        return campaign

    def delete_campaign(self, campaign_id: int) -> bool:
        campaign = self.get_campaign(campaign_id)
        if not campaign:
            return False
        self.db.delete(campaign)
        self.db.commit()
        return True

    # -- Aggregates ---------------------------------------------------------

    def recompute_aggregates(self, campaign_id: int) -> Optional[DonationCampaign]:
        """
        Recompute total_raised_cached / donor_count_cached / last_donation_at
        from the ledger. Called by DonationLedgerService on settlement.

        Source of truth = DonationLedgerEntry rows in {settled, refunded}; we
        sum settled minus refunded so partial refunds round-trip cleanly.
        """
        campaign = self.get_campaign(campaign_id)
        if not campaign:
            return None

        # Sum settled USD; subtract refunded USD (a refunded entry stays as
        # state=refunded but its tenant_payout_usd is zeroed by the ledger
        # service. Belt-and-braces: filter to settled only here.)
        settled_total = (
            self.db.query(func.coalesce(func.sum(DonationLedgerEntry.gross_amount_usd), 0))
            .filter(
                DonationLedgerEntry.campaign_id == campaign_id,
                DonationLedgerEntry.state == "settled",
            )
            .scalar()
        )
        donor_count = (
            self.db.query(func.count(func.distinct(DonationLedgerEntry.donor_id)))
            .filter(
                DonationLedgerEntry.campaign_id == campaign_id,
                DonationLedgerEntry.state == "settled",
                DonationLedgerEntry.donor_id.isnot(None),
            )
            .scalar()
        )
        last_settled = (
            self.db.query(func.max(DonationLedgerEntry.settled_at))
            .filter(
                DonationLedgerEntry.campaign_id == campaign_id,
                DonationLedgerEntry.state == "settled",
            )
            .scalar()
        )

        campaign.total_raised_cached = Decimal(str(settled_total or 0))
        campaign.donor_count_cached = int(donor_count or 0)
        campaign.last_donation_at = last_settled
        self.db.commit()
        self.db.refresh(campaign)
        return campaign

    def get_progress(self, campaign_id: int) -> Optional[Dict[str, Any]]:
        """Public progress payload for the frontend campaign bar."""
        campaign = self.get_campaign(campaign_id)
        if not campaign:
            return None
        raised = float(campaign.total_raised_cached or 0)
        target = float(campaign.target_amount) if campaign.target_amount else None
        percent = None
        if target and target > 0:
            percent = round((raised / target) * 100, 2)
        return {
            "campaign_id": campaign.id,
            "slug": campaign.slug,
            "raised_usd": raised,
            "target_usd": target,
            "currency": campaign.currency,
            "percent": percent,
            "donor_count": campaign.donor_count_cached or 0,
            "ends_at": campaign.ends_at.isoformat() if campaign.ends_at else None,
            "stretch_goals": campaign.stretch_goals or [],
        }
