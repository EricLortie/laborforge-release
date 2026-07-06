"""
Donation Ledger Service

The settlement layer. One row per money movement, provider-agnostic.

`DonationEvent` is analytics; `DonationLedgerEntry` is money. Crypto, Stripe,
Ko-fi, lightning, and manual entries all flow through this single table —
that's the seam that lets new providers ship without a schema change.

Key invariant:
    gross_amount_usd = provider_fee_usd + platform_fee_usd + tenant_payout_usd

The service is responsible for:
- recording settlements (called from webhooks, on-chain watchers, manual ops)
- refunds / chargebacks (state transitions + cache rollback)
- recomputing campaign and donor cached aggregates
- treasury split (platform fee in basis points; default 0 = no platform cut)
"""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from modules.models import (
    DonationCampaign,
    DonationDonor,
    DonationLedgerEntry,
    Ecosystem,
)

logger = logging.getLogger(__name__)


# Default platform fee in basis points (0 = no platform cut by default).
# Tenants can override per ecosystem via Ecosystem.platform_donation_fee_bps.
DEFAULT_PLATFORM_FEE_BPS = 0


class LedgerError(Exception):
    """Raised when a ledger operation cannot complete (duplicate txn, bad state)."""


class DonationLedgerService:
    """
    Provider-agnostic settlement layer.

    Construct with the *recipient* ecosystem_id (the one being donated to).
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    # -- Read ---------------------------------------------------------------

    def get_entry(self, entry_id: int) -> Optional[DonationLedgerEntry]:
        return (
            self.db.query(DonationLedgerEntry)
            .filter(
                DonationLedgerEntry.id == entry_id,
                DonationLedgerEntry.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

    def find_by_external_id(
        self, provider_type: str, external_transaction_id: str
    ) -> Optional[DonationLedgerEntry]:
        """Idempotency lookup: same provider txn id → same ledger row."""
        return (
            self.db.query(DonationLedgerEntry)
            .filter(
                DonationLedgerEntry.provider_type == provider_type,
                DonationLedgerEntry.external_transaction_id == external_transaction_id,
            )
            .first()
        )

    def list_entries(
        self,
        campaign_id: Optional[int] = None,
        donor_id: Optional[int] = None,
        state: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[DonationLedgerEntry]:
        query = self.db.query(DonationLedgerEntry).filter(
            DonationLedgerEntry.ecosystem_id == self.ecosystem_id
        )
        if campaign_id is not None:
            query = query.filter(DonationLedgerEntry.campaign_id == campaign_id)
        if donor_id is not None:
            query = query.filter(DonationLedgerEntry.donor_id == donor_id)
        if state:
            query = query.filter(DonationLedgerEntry.state == state)
        return (
            query.order_by(DonationLedgerEntry.settled_at.desc().nullslast(),
                           DonationLedgerEntry.created_at.desc())
            .limit(min(limit, 500))
            .offset(offset)
            .all()
        )

    # -- Write --------------------------------------------------------------

    def record_settlement(
        self,
        provider_type: str,
        external_transaction_id: str,
        gross_amount: Decimal,
        currency: str,
        gross_amount_usd: Optional[Decimal] = None,
        fx_rate_to_usd: Optional[Decimal] = None,
        provider_fee_usd: Decimal = Decimal("0"),
        donor_id: Optional[int] = None,
        campaign_id: Optional[int] = None,
        tier_id: Optional[int] = None,
        provider_id: Optional[int] = None,
        donation_event_id: Optional[int] = None,
        is_recurring: bool = False,
        subscription_external_id: Optional[str] = None,
        settled_at: Optional[datetime] = None,
        metadata: Optional[Dict[str, Any]] = None,
        platform_fee_bps_override: Optional[int] = None,
    ) -> DonationLedgerEntry:
        """
        Record a settled (or pending) donation.

        Idempotent on (provider_type, external_transaction_id).

        Args:
            gross_amount_usd: USD-normalised amount. If None and currency==USD,
                              defaults to gross_amount. For other currencies the
                              caller must provide a USD figure (or the entry is
                              left in 'pending' until reconciled).
            provider_fee_usd: Fee deducted by the upstream provider (Stripe etc.).
            platform_fee_bps_override: Override platform fee (basis points).
                                       If None, uses ecosystem or default.
        """
        if gross_amount is None or gross_amount <= 0:
            raise LedgerError(f"Invalid gross_amount: {gross_amount}")

        # Idempotency
        existing = self.find_by_external_id(provider_type, external_transaction_id)
        if existing:
            logger.info(
                f"Ledger entry already exists for {provider_type}/{external_transaction_id}; "
                f"returning existing id={existing.id}"
            )
            return existing

        # USD normalisation
        if gross_amount_usd is None:
            if currency.upper() == "USD":
                gross_amount_usd = gross_amount
            else:
                # No FX provided — record as pending so a reconciler can fill it in.
                gross_amount_usd = Decimal("0")

        # Determine platform fee (basis points)
        platform_fee_bps = platform_fee_bps_override
        if platform_fee_bps is None:
            ecosystem = (
                self.db.query(Ecosystem)
                .filter(Ecosystem.id == self.ecosystem_id)
                .first()
            )
            if ecosystem and ecosystem.platform_donation_fee_bps is not None:
                platform_fee_bps = ecosystem.platform_donation_fee_bps
            else:
                platform_fee_bps = DEFAULT_PLATFORM_FEE_BPS

        # Treasury split (after provider fee)
        # net = gross_usd - provider_fee_usd
        # platform_fee = net * (bps / 10_000)
        # tenant_payout = net - platform_fee
        net_after_provider = (gross_amount_usd or Decimal("0")) - (provider_fee_usd or Decimal("0"))
        if net_after_provider < 0:
            net_after_provider = Decimal("0")
        platform_fee_usd = (
            net_after_provider * Decimal(platform_fee_bps) / Decimal("10000")
        ).quantize(Decimal("0.01"))
        tenant_payout_usd = (net_after_provider - platform_fee_usd).quantize(Decimal("0.01"))

        # State: settled if we have a USD figure and a settled_at timestamp,
        # else pending so a reconciler can finalize it later.
        is_settled = gross_amount_usd > 0
        if is_settled and settled_at is None:
            settled_at = datetime.now(timezone.utc)
        state = "settled" if is_settled else "pending"

        entry = DonationLedgerEntry(
            ecosystem_id=self.ecosystem_id,
            donor_id=donor_id,
            campaign_id=campaign_id,
            tier_id=tier_id,
            provider_id=provider_id,
            donation_event_id=donation_event_id,
            provider_type=provider_type,
            external_transaction_id=external_transaction_id,
            gross_amount=gross_amount,
            currency=currency.upper(),
            fx_rate_to_usd=fx_rate_to_usd,
            gross_amount_usd=gross_amount_usd,
            provider_fee_usd=provider_fee_usd or Decimal("0"),
            platform_fee_usd=platform_fee_usd,
            tenant_payout_usd=tenant_payout_usd,
            is_recurring=is_recurring,
            subscription_external_id=subscription_external_id,
            state=state,
            settled_at=settled_at,
            settlement_metadata=metadata or {},
        )
        self.db.add(entry)
        self.db.commit()
        self.db.refresh(entry)

        logger.info(
            f"Recorded ledger entry id={entry.id} state={state} "
            f"provider={provider_type} usd={gross_amount_usd} eco={self.ecosystem_id}"
        )

        # Recompute campaign/donor caches so the public donor wall + progress bar
        # reflect this settlement on the next read.
        if entry.state == "settled":
            self._recompute_caches(entry)

        return entry

    def mark_refunded(
        self,
        entry_id: int,
        reason: Optional[str] = None,
        refunded_at: Optional[datetime] = None,
    ) -> Optional[DonationLedgerEntry]:
        """
        Refund an entry. Zeroes out the tenant payout and triggers cache recompute.
        Idempotent — refunding an already-refunded entry is a no-op.
        """
        entry = self.get_entry(entry_id)
        if not entry:
            return None
        if entry.state == "refunded":
            return entry

        entry.state = "refunded"
        entry.refunded_at = refunded_at or datetime.now(timezone.utc)
        entry.refund_reason = reason
        # Zero out distribution amounts so totals roll back correctly
        entry.tenant_payout_usd = Decimal("0")
        entry.platform_fee_usd = Decimal("0")
        self.db.commit()
        self.db.refresh(entry)
        self._recompute_caches(entry)
        logger.info(f"Refunded ledger entry id={entry.id} eco={self.ecosystem_id}")
        return entry

    def mark_chargeback(self, entry_id: int, reason: Optional[str] = None) -> Optional[DonationLedgerEntry]:
        entry = self.get_entry(entry_id)
        if not entry:
            return None
        if entry.state == "chargeback":
            return entry
        entry.state = "chargeback"
        entry.refunded_at = datetime.now(timezone.utc)
        entry.refund_reason = reason
        entry.tenant_payout_usd = Decimal("0")
        entry.platform_fee_usd = Decimal("0")
        self.db.commit()
        self.db.refresh(entry)
        self._recompute_caches(entry)
        return entry

    # -- Aggregates / summaries --------------------------------------------

    def get_summary(
        self,
        campaign_id: Optional[int] = None,
        since: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Treasury / fundraising summary for an ecosystem (or one campaign)."""
        query = self.db.query(DonationLedgerEntry).filter(
            DonationLedgerEntry.ecosystem_id == self.ecosystem_id,
        )
        if campaign_id is not None:
            query = query.filter(DonationLedgerEntry.campaign_id == campaign_id)
        if since is not None:
            query = query.filter(DonationLedgerEntry.created_at >= since)

        rows = query.all()
        settled = [r for r in rows if r.state == "settled"]
        refunded = [r for r in rows if r.state == "refunded"]

        total_settled_usd = sum((r.gross_amount_usd or Decimal("0")) for r in settled)
        total_provider_fees = sum((r.provider_fee_usd or Decimal("0")) for r in settled)
        total_platform_fees = sum((r.platform_fee_usd or Decimal("0")) for r in settled)
        total_tenant_payout = sum((r.tenant_payout_usd or Decimal("0")) for r in settled)
        total_refunded_usd = sum((r.gross_amount_usd or Decimal("0")) for r in refunded)

        unique_donors = len({r.donor_id for r in settled if r.donor_id is not None})
        by_provider: Dict[str, Dict[str, float]] = {}
        for r in settled:
            slot = by_provider.setdefault(r.provider_type, {"count": 0, "usd": 0.0})
            slot["count"] += 1
            slot["usd"] += float(r.gross_amount_usd or 0)

        return {
            "settlement_count": len(settled),
            "refund_count": len(refunded),
            "total_settled_usd": float(total_settled_usd),
            "total_refunded_usd": float(total_refunded_usd),
            "total_provider_fees_usd": float(total_provider_fees),
            "total_platform_fees_usd": float(total_platform_fees),
            "total_tenant_payout_usd": float(total_tenant_payout),
            "unique_donors": unique_donors,
            "by_provider": by_provider,
        }

    # -- Internals ----------------------------------------------------------

    def _recompute_caches(self, entry: DonationLedgerEntry) -> None:
        """Refresh donor + campaign cached aggregates after a state change."""
        try:
            if entry.donor_id is not None:
                from modules.services.donation_donor_service import DonationDonorService
                DonationDonorService(self.db, self.ecosystem_id).recompute_aggregates(entry.donor_id)
            if entry.campaign_id is not None:
                from modules.services.donation_campaign_service import DonationCampaignService
                DonationCampaignService(self.db, self.ecosystem_id).recompute_aggregates(entry.campaign_id)
        except Exception as e:
            # Cache recompute is best-effort; ledger truth is in the rows themselves.
            logger.warning(f"Failed to recompute donation caches for entry {entry.id}: {e}")
