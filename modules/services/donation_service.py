"""
Donation Service

Multi-tenant service for managing donation configurations, tiers, payment providers,
and tracking donation events.

This service provides:
- CRUD operations for donation configs, tiers, and payment providers
- Public config retrieval for the donation page
- Event tracking for analytics
- Admin operations for managing donation settings
"""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import and_

from modules.models import (
    DonationConfig,
    DonationTier,
    PaymentProvider,
    DonationEvent,
    Ecosystem,
    DonationLedgerEntry,
)

_ALLOWED_PAYMENT_URL_SCHEMES = {"http", "https"}


def _validate_payment_url(url: Optional[str]) -> Optional[str]:
    """Reject non-http(s) payment URLs (e.g. ``javascript:`` / ``data:``).

    ``payment_url`` is rendered into a ``window.open()`` on the public donor page, so a
    hostile scheme set by an ecosystem admin would be a stored-XSS vector. ``None`` or
    empty passes through (no URL configured).
    """
    if not url or not url.strip():
        return url
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in _ALLOWED_PAYMENT_URL_SCHEMES or not parsed.netloc:
        raise HTTPException(status_code=400, detail="payment_url must be an absolute http(s) URL")
    return cleaned

logger = logging.getLogger(__name__)


class DonationService:
    """
    Service for managing donation system.

    Provides multi-tenant operations for donation configuration,
    tier management, and event tracking.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        user_id: Optional[int] = None,
    ):
        """
        Initialize the service.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID
            user_id: Optional user ID for attribution
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id

    # =========================================================================
    # CONFIG OPERATIONS
    # =========================================================================

    def get_config(self) -> Optional[DonationConfig]:
        """
        Get donation config for the current ecosystem.

        Returns:
            DonationConfig if exists, None otherwise
        """
        return (
            self.db.query(DonationConfig)
            .filter(DonationConfig.ecosystem_id == self.ecosystem_id)
            .first()
        )

    def get_or_create_config(self) -> DonationConfig:
        """
        Get existing config or create a new one.

        Returns:
            DonationConfig (existing or newly created)
        """
        config = self.get_config()
        if config:
            return config

        config = DonationConfig(
            ecosystem_id=self.ecosystem_id,
            is_enabled=False,
            created_by_user_id=self.user_id,
        )
        self.db.add(config)
        self.db.commit()
        self.db.refresh(config)
        logger.info(f"Created donation config for ecosystem {self.ecosystem_id}")
        return config

    def update_config(self, **kwargs) -> DonationConfig:
        """
        Update donation config.

        Args:
            **kwargs: Fields to update

        Returns:
            Updated DonationConfig
        """
        config = self.get_or_create_config()

        allowed_fields = {
            'is_enabled', 'page_title', 'header_text', 'subheader_text',
            'disclaimer_text', 'show_countdown', 'show_credit_counter',
            'theme_color', 'thank_you_title', 'thank_you_message',
        }

        for key, value in kwargs.items():
            if key in allowed_fields:
                setattr(config, key, value)

        self.db.commit()
        self.db.refresh(config)
        logger.info(f"Updated donation config {config.id}")
        return config

    def get_public_config(self) -> Optional[Dict[str, Any]]:
        """
        Get public donation configuration for the donation page.

        Returns config, tiers, and payment providers in a format
        suitable for the frontend.

        Returns:
            Dict with config, tiers, and providers, or None if disabled
        """
        config = self.get_config()
        if not config or not config.is_enabled:
            return None

        tiers = (
            self.db.query(DonationTier)
            .filter(
                DonationTier.config_id == config.id,
                DonationTier.is_enabled == True,
            )
            .order_by(DonationTier.sort_order, DonationTier.amount)
            .all()
        )

        providers = (
            self.db.query(PaymentProvider)
            .filter(
                PaymentProvider.config_id == config.id,
                PaymentProvider.is_enabled == True,
            )
            .order_by(PaymentProvider.sort_order)
            .all()
        )

        # External "ways to support" links (Ko-fi, Patreon, Open Collective,
        # Liberapay, Kickstarter, itch.io, …) modeled as ecosystem entity_links
        # in support/crowdfunding categories — NOT PaymentProvider rows. Folded
        # in here so the donate page renders them in a single fetch. Fail-open:
        # a links error must not break the donation config.
        try:
            from fastapi.encoders import jsonable_encoder
            from modules.services.entity_link_service import (
                SUPPORT_LINK_CATEGORIES,
                get_public_links_for_subject,
            )
            support_links = jsonable_encoder(
                get_public_links_for_subject(
                    self.db,
                    "ecosystem",
                    config.ecosystem_id,
                    categories=SUPPORT_LINK_CATEGORIES,
                )
            )
        except Exception:
            support_links = []

        return {
            "config": {
                "page_title": config.page_title,
                "header_text": config.header_text,
                "subheader_text": config.subheader_text,
                "disclaimer_text": config.disclaimer_text,
                "show_countdown": config.show_countdown,
                "show_credit_counter": config.show_credit_counter,
                "theme_color": config.theme_color,
                "thank_you_title": config.thank_you_title,
                "thank_you_message": config.thank_you_message,
            },
            "tiers": [tier.to_dict() for tier in tiers],
            "providers": [
                {
                    "id": p.id,
                    "provider_type": p.provider_type,
                    "name": p.name,
                    "payment_url": p.payment_url,
                    "icon": p.icon,
                    "color": p.color,
                    "button_text": p.button_text,
                }
                for p in providers
                if not p.is_primary  # Primary providers are used for tiers
            ],
            # Crypto wallets a donor can send to directly. Any enabled provider
            # row that carries a wallet_address qualifies; these render the
            # Crypto tab and work per-tenant (no Stripe Connect needed).
            "crypto_addresses": [
                {
                    "id": p.id,
                    "provider_type": p.provider_type,
                    "name": p.name,
                    "wallet_address": p.wallet_address,
                    "wallet_chain": p.wallet_chain,
                    "qr_code_uri": p.qr_code_uri,
                    "icon": p.icon,
                    "color": p.color,
                    "button_text": p.button_text,
                }
                for p in providers
                if getattr(p, "wallet_address", None)
            ],
            "support_links": support_links,
        }

    # =========================================================================
    # TIER OPERATIONS
    # =========================================================================

    def list_tiers(self, include_disabled: bool = False) -> List[DonationTier]:
        """
        List donation tiers.

        Args:
            include_disabled: Include disabled tiers

        Returns:
            List of DonationTier
        """
        config = self.get_config()
        if not config:
            return []

        query = self.db.query(DonationTier).filter(DonationTier.config_id == config.id)

        if not include_disabled:
            query = query.filter(DonationTier.is_enabled == True)

        return query.order_by(DonationTier.sort_order, DonationTier.amount).all()

    def get_tier(self, tier_id: int) -> Optional[DonationTier]:
        """
        Get a specific tier by ID.

        Args:
            tier_id: Tier ID

        Returns:
            DonationTier if found and belongs to ecosystem
        """
        config = self.get_config()
        if not config:
            return None

        return (
            self.db.query(DonationTier)
            .filter(
                DonationTier.id == tier_id,
                DonationTier.config_id == config.id,
            )
            .first()
        )

    def create_tier(
        self,
        slug: str,
        name: str,
        amount: Decimal,
        currency: str = "USD",
        description: Optional[str] = None,
        tagline: Optional[str] = None,
        icon: str = "coin",
        color: str = "#CD7F32",
        is_popular: bool = False,
        payment_url: Optional[str] = None,
        stripe_price_id: Optional[str] = None,
        sort_order: int = 0,
    ) -> DonationTier:
        """
        Create a new donation tier.

        Args:
            slug: URL-safe identifier
            name: Display name
            amount: Donation amount
            currency: Currency code
            description: Tier description
            tagline: Short tagline
            icon: Icon identifier
            color: Tier color
            is_popular: Mark as popular
            payment_url: Direct payment URL
            stripe_price_id: Stripe price ID
            sort_order: Display order

        Returns:
            Created DonationTier
        """
        config = self.get_or_create_config()
        payment_url = _validate_payment_url(payment_url)

        tier = DonationTier(
            config_id=config.id,
            slug=slug,
            name=name,
            amount=amount,
            currency=currency,
            description=description,
            tagline=tagline,
            icon=icon,
            color=color,
            is_popular=is_popular,
            payment_url=payment_url,
            stripe_price_id=stripe_price_id,
            sort_order=sort_order,
            is_enabled=True,
        )
        self.db.add(tier)
        self.db.commit()
        self.db.refresh(tier)
        logger.info(f"Created donation tier {tier.slug} for config {config.id}")
        return tier

    def update_tier(self, tier_id: int, **kwargs) -> Optional[DonationTier]:
        """
        Update a donation tier.

        Args:
            tier_id: Tier ID
            **kwargs: Fields to update

        Returns:
            Updated DonationTier or None if not found
        """
        tier = self.get_tier(tier_id)
        if not tier:
            return None

        allowed_fields = {
            'slug', 'name', 'amount', 'currency', 'description', 'tagline',
            'icon', 'color', 'is_popular', 'payment_url', 'stripe_price_id',
            'sort_order', 'is_enabled',
        }

        if 'payment_url' in kwargs:
            kwargs['payment_url'] = _validate_payment_url(kwargs['payment_url'])

        for key, value in kwargs.items():
            if key in allowed_fields:
                setattr(tier, key, value)

        self.db.commit()
        self.db.refresh(tier)
        logger.info(f"Updated donation tier {tier.id}")
        return tier

    def delete_tier(self, tier_id: int) -> bool:
        """
        Delete a donation tier.

        Args:
            tier_id: Tier ID

        Returns:
            True if deleted, False if not found
        """
        tier = self.get_tier(tier_id)
        if not tier:
            return False

        self.db.delete(tier)
        self.db.commit()
        logger.info(f"Deleted donation tier {tier_id}")
        return True

    # =========================================================================
    # PAYMENT PROVIDER OPERATIONS
    # =========================================================================

    def list_providers(self, include_disabled: bool = False) -> List[PaymentProvider]:
        """
        List payment providers.

        Args:
            include_disabled: Include disabled providers

        Returns:
            List of PaymentProvider
        """
        config = self.get_config()
        if not config:
            return []

        query = self.db.query(PaymentProvider).filter(PaymentProvider.config_id == config.id)

        if not include_disabled:
            query = query.filter(PaymentProvider.is_enabled == True)

        return query.order_by(PaymentProvider.sort_order).all()

    def get_provider(self, provider_id: int) -> Optional[PaymentProvider]:
        """
        Get a specific provider by ID.

        Args:
            provider_id: Provider ID

        Returns:
            PaymentProvider if found and belongs to ecosystem
        """
        config = self.get_config()
        if not config:
            return None

        return (
            self.db.query(PaymentProvider)
            .filter(
                PaymentProvider.id == provider_id,
                PaymentProvider.config_id == config.id,
            )
            .first()
        )

    def create_provider(
        self,
        provider_type: str,
        name: str,
        payment_url: Optional[str] = None,
        icon: Optional[str] = None,
        color: Optional[str] = None,
        button_text: Optional[str] = None,
        is_primary: bool = False,
        config_json: Optional[Dict] = None,
        sort_order: int = 0,
    ) -> PaymentProvider:
        """
        Create a new payment provider.

        Args:
            provider_type: Provider type (stripe, kofi, github, etc.)
            name: Display name
            payment_url: Payment URL
            icon: Icon identifier
            color: Brand color
            button_text: Custom button text
            is_primary: Use as primary for tiers
            config_json: Provider-specific config
            sort_order: Display order

        Returns:
            Created PaymentProvider
        """
        config = self.get_or_create_config()
        payment_url = _validate_payment_url(payment_url)

        provider = PaymentProvider(
            config_id=config.id,
            provider_type=provider_type,
            name=name,
            payment_url=payment_url,
            icon=icon,
            color=color,
            button_text=button_text,
            is_primary=is_primary,
            config_json=config_json or {},
            sort_order=sort_order,
            is_enabled=True,
        )
        self.db.add(provider)
        self.db.commit()
        self.db.refresh(provider)
        logger.info(f"Created payment provider {provider.provider_type} for config {config.id}")
        return provider

    def update_provider(self, provider_id: int, **kwargs) -> Optional[PaymentProvider]:
        """
        Update a payment provider.

        Args:
            provider_id: Provider ID
            **kwargs: Fields to update

        Returns:
            Updated PaymentProvider or None if not found
        """
        provider = self.get_provider(provider_id)
        if not provider:
            return None

        allowed_fields = {
            'provider_type', 'name', 'payment_url', 'icon', 'color',
            'button_text', 'is_primary', 'config_json', 'sort_order', 'is_enabled',
        }

        if 'payment_url' in kwargs:
            kwargs['payment_url'] = _validate_payment_url(kwargs['payment_url'])

        for key, value in kwargs.items():
            if key in allowed_fields:
                setattr(provider, key, value)

        self.db.commit()
        self.db.refresh(provider)
        logger.info(f"Updated payment provider {provider.id}")
        return provider

    def delete_provider(self, provider_id: int) -> bool:
        """
        Delete a payment provider.

        Args:
            provider_id: Provider ID

        Returns:
            True if deleted, False if not found
        """
        provider = self.get_provider(provider_id)
        if not provider:
            return False

        self.db.delete(provider)
        self.db.commit()
        logger.info(f"Deleted payment provider {provider_id}")
        return True

    # =========================================================================
    # EVENT TRACKING
    # =========================================================================

    def track_event(
        self,
        event_type: str,
        tier_id: Optional[int] = None,
        provider_id: Optional[int] = None,
        amount: Optional[Decimal] = None,
        currency: Optional[str] = None,
        external_id: Optional[str] = None,
        session_id: Optional[str] = None,
        referrer: Optional[str] = None,
        utm_source: Optional[str] = None,
        utm_medium: Optional[str] = None,
        utm_campaign: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        event_metadata: Optional[Dict] = None,
    ) -> DonationEvent:
        """
        Track a donation-related event.

        Args:
            event_type: Type of event (page_view, tier_click, donation_complete, etc.)
            tier_id: Associated tier ID
            provider_id: Associated provider ID
            amount: Donation amount (for completed donations)
            currency: Currency code
            external_id: Provider's transaction ID
            session_id: Anonymous session ID
            referrer: Referrer URL
            utm_source: UTM source
            utm_medium: UTM medium
            utm_campaign: UTM campaign
            ip_address: Client IP (should be hashed)
            user_agent: Client user agent
            event_metadata: Additional metadata

        Returns:
            Created DonationEvent
        """
        event = DonationEvent(
            ecosystem_id=self.ecosystem_id,
            event_type=event_type,
            tier_id=tier_id,
            provider_id=provider_id,
            amount=amount,
            currency=currency,
            user_id=self.user_id,
            external_id=external_id,
            session_id=session_id,
            referrer=referrer,
            utm_source=utm_source,
            utm_medium=utm_medium,
            utm_campaign=utm_campaign,
            ip_address=ip_address,
            user_agent=user_agent,
            event_metadata=event_metadata or {},
        )
        self.db.add(event)
        self.db.commit()
        self.db.refresh(event)
        logger.debug(f"Tracked donation event {event_type} for ecosystem {self.ecosystem_id}")
        return event

    def get_event_stats(
        self,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Get donation event statistics.

        Args:
            start_date: Filter events after this date
            end_date: Filter events before this date

        Returns:
            Dict with event counts and totals
        """
        from sqlalchemy import func

        query = self.db.query(DonationEvent).filter(
            DonationEvent.ecosystem_id == self.ecosystem_id
        )

        if start_date:
            query = query.filter(DonationEvent.created_at >= start_date)
        if end_date:
            query = query.filter(DonationEvent.created_at <= end_date)

        events = query.all()

        # Calculate stats
        stats = {
            "total_events": len(events),
            "event_counts": {},
            "total_donations": 0,
            "total_amount": Decimal("0"),
        }

        for event in events:
            event_type = event.event_type
            stats["event_counts"][event_type] = stats["event_counts"].get(event_type, 0) + 1

            if event_type == "donation_complete" and event.amount:
                stats["total_donations"] += 1
                stats["total_amount"] += event.amount

        stats["total_amount"] = float(stats["total_amount"])
        return stats

    # =========================================================================
    # ART-PROJECT WIRING — credit counter + countdown
    # =========================================================================

    async def get_credit_counter(self) -> Dict[str, Any]:
        """
        Live "CREDITS REMAINING" payload for the arcade page.

        Returns the platform's available LLM credits (USD) so the donation page
        can render the burn-rate honestly: every pixel of the cabinet is
        attached to a real number.

        Only platform/admin ecosystem reports its own provider credits. Tenant
        ecosystems return their own donation totals as the "credit" pool —
        i.e. how much they've raised toward keeping their agents running.
        """
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.services.provider_credit_service import ProviderCreditService

        # Tenant ecosystems: show how much has been raised (the funding pool)
        if self.ecosystem_id != ADMIN_ECOSYSTEM_ID:
            from sqlalchemy import func as sa_func
            total = (
                self.db.query(sa_func.coalesce(sa_func.sum(DonationLedgerEntry.gross_amount_usd), 0))
                .filter(
                    DonationLedgerEntry.ecosystem_id == self.ecosystem_id,
                    DonationLedgerEntry.state == "settled",
                )
                .scalar()
            )
            return {
                "scope": "tenant",
                "ecosystem_id": self.ecosystem_id,
                "credits_remaining_usd": float(total or 0),
                "label": "RAISED",
                "providers": [],
                "is_critical": False,
                "is_low": False,
            }

        # Platform: aggregate provider balances where available
        service = ProviderCreditService(self.db, self.ecosystem_id)
        aggregate_remaining = 0.0
        provider_summaries: List[Dict[str, Any]] = []
        is_critical = False
        is_low = False

        try:
            for provider_name in service._get_available_providers():
                checker = service._get_credit_checker(provider_name)
                if not checker:
                    continue
                status = await service.check_credits(provider_name)
                if status.known and status.remaining_usd is not None:
                    aggregate_remaining += float(status.remaining_usd)
                    provider_summaries.append({
                        "provider": provider_name,
                        "remaining_usd": float(status.remaining_usd),
                        "is_low": status.remaining_usd < ProviderCreditService.LOW_CREDIT_USD,
                        "is_critical": status.remaining_usd < ProviderCreditService.CRITICAL_CREDIT_USD,
                    })
                    if status.remaining_usd < ProviderCreditService.CRITICAL_CREDIT_USD:
                        is_critical = True
                    elif status.remaining_usd < ProviderCreditService.LOW_CREDIT_USD:
                        is_low = True
        except Exception as e:
            logger.warning(f"Credit counter aggregation failed: {e}")

        return {
            "scope": "platform",
            "ecosystem_id": self.ecosystem_id,
            "credits_remaining_usd": round(aggregate_remaining, 2),
            "label": "CREDITS REMAINING",
            "providers": provider_summaries,
            "is_critical": is_critical,
            "is_low": is_low,
        }


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================


def get_donation_service(
    db: Session,
    ecosystem_id: int,
    user_id: Optional[int] = None,
) -> DonationService:
    """
    Factory function to create a DonationService.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        user_id: Optional user ID

    Returns:
        DonationService instance
    """
    return DonationService(db, ecosystem_id, user_id)
