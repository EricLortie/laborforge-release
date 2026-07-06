"""
Donations MCP Server - Core Implementation

Provides tools for agents to check donation system status, retrieve
donation statistics, and manage donation configurations.

This enables agents to understand the platform's funding status and
encourage users to support the platform when credits are low.
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timezone
from decimal import Decimal

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate
from modules.mcp_servers._framework.context import resolve_ecosystem_id

logger = logging.getLogger(__name__)


class DonationsServer(BaseMCPServer):
    """
    Donations MCP Server implementation.

    Provides tools for accessing donation system status, configuration,
    and analytics. Allows agents to be aware of platform funding status.
    """

    SERVER_NAME = "donations-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Donation system status and analytics for agents"

    @mcp_tool(
        name="get_donation_status",
        title="Get Donation Status",
        description="Get current donation system status including whether donations are enabled and summary stats",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_donation_status(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get donation system status for the current ecosystem.

        Returns:
            Dict containing:
            - is_enabled: Whether donations are enabled
            - tier_count: Number of active tiers
            - provider_count: Number of active providers
            - recent_events: Count of recent events
        """
        from modules.models import DonationConfig, DonationTier, PaymentProvider, DonationEvent
        from sqlalchemy import func
        from datetime import timedelta

        db = self._get_db_session()
        try:
            # Resolve ecosystem
            eco_id = resolve_ecosystem_id(ecosystem_id, self.context)
            if not eco_id:
                return {"status": "error", "error": "No ecosystem context available"}

            # Get donation config
            config = (
                db.query(DonationConfig)
                .filter(DonationConfig.ecosystem_id == eco_id)
                .first()
            )

            if not config:
                return {
                    "status": "success",
                    "donation_status": {
                        "is_enabled": False,
                        "is_configured": False,
                        "message": "Donations not configured for this ecosystem",
                    },
                }

            # Count active tiers
            tier_count = (
                db.query(func.count(DonationTier.id))
                .filter(
                    DonationTier.config_id == config.id,
                    DonationTier.is_enabled == True,
                )
                .scalar()
                or 0
            )

            # Count active providers
            provider_count = (
                db.query(func.count(PaymentProvider.id))
                .filter(
                    PaymentProvider.config_id == config.id,
                    PaymentProvider.is_enabled == True,
                )
                .scalar()
                or 0
            )

            # Count recent events (last 24 hours)
            cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
            recent_events = (
                db.query(func.count(DonationEvent.id))
                .filter(
                    DonationEvent.ecosystem_id == eco_id,
                    DonationEvent.created_at >= cutoff,
                )
                .scalar()
                or 0
            )

            return {
                "status": "success",
                "donation_status": {
                    "is_enabled": config.is_enabled,
                    "is_configured": True,
                    "page_title": config.page_title,
                    "tier_count": tier_count,
                    "provider_count": provider_count,
                    "recent_events_24h": recent_events,
                    "donation_page_url": "/insert-tokens-to-continue",
                },
            }

        except Exception as e:
            logger.exception(f"Error getting donation status: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_donation_analytics",
        title="Get Donation Analytics",
        description="Get donation analytics including event counts, page views, and tier clicks",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_donation_analytics(
        self,
        ecosystem_id: Optional[int] = None,
        time_period: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get donation analytics for the current ecosystem.

        Args:
            ecosystem_id: Optional ecosystem ID (uses context if not provided)
            time_period: Time period - "1d", "7d", "30d" (default: "7d")

        Returns:
            Dict containing event counts, totals, and breakdowns
        """
        from modules.models import DonationEvent
        from sqlalchemy import func
        from datetime import timedelta

        db = self._get_db_session()
        try:
            # Resolve ecosystem
            eco_id = resolve_ecosystem_id(ecosystem_id, self.context)
            if not eco_id:
                return {"status": "error", "error": "No ecosystem context available"}

            # Parse time period
            periods = {
                "1d": timedelta(days=1),
                "7d": timedelta(days=7),
                "30d": timedelta(days=30),
                "90d": timedelta(days=90),
            }
            delta = periods.get(time_period or "7d", timedelta(days=7))
            cutoff = datetime.now(timezone.utc) - delta

            # Get all events in period
            events = (
                db.query(DonationEvent)
                .filter(
                    DonationEvent.ecosystem_id == eco_id,
                    DonationEvent.created_at >= cutoff,
                )
                .all()
            )

            # Calculate stats
            event_counts: Dict[str, int] = {}
            total_donations = 0
            total_amount = Decimal("0")

            for event in events:
                event_type = event.event_type
                event_counts[event_type] = event_counts.get(event_type, 0) + 1

                if event_type == "donation_complete" and event.amount:
                    total_donations += 1
                    total_amount += event.amount

            return {
                "status": "success",
                "time_period": time_period or "7d",
                "analytics": {
                    "total_events": len(events),
                    "event_counts": event_counts,
                    "page_views": event_counts.get("page_view", 0),
                    "tier_clicks": event_counts.get("tier_click", 0),
                    "provider_clicks": event_counts.get("provider_click", 0),
                    "total_donations": total_donations,
                    "total_amount": float(total_amount),
                },
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error getting donation analytics: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_donation_tiers",
        title="List Donation Tiers",
        description="List all active donation tiers with their amounts and descriptions",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_donation_tiers(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List all active donation tiers for the current ecosystem.

        Returns:
            Dict containing list of tiers with amounts, descriptions, and payment URLs
        """
        from modules.models import DonationConfig, DonationTier

        db = self._get_db_session()
        try:
            # Resolve ecosystem
            eco_id = resolve_ecosystem_id(ecosystem_id, self.context)
            if not eco_id:
                return {"status": "error", "error": "No ecosystem context available"}

            # Get donation config
            config = (
                db.query(DonationConfig)
                .filter(DonationConfig.ecosystem_id == eco_id)
                .first()
            )

            if not config:
                return {
                    "status": "success",
                    "tiers": [],
                    "message": "No donation configuration found",
                }

            # Get active tiers
            tiers = (
                db.query(DonationTier)
                .filter(
                    DonationTier.config_id == config.id,
                    DonationTier.is_enabled == True,
                )
                .order_by(DonationTier.sort_order, DonationTier.amount)
                .all()
            )

            tier_list = [
                {
                    "id": tier.id,
                    "slug": tier.slug,
                    "name": tier.name,
                    "amount": float(tier.amount),
                    "currency": tier.currency,
                    "description": tier.description,
                    "tagline": tier.tagline,
                    "is_popular": tier.is_popular,
                    "has_payment_url": bool(tier.payment_url),
                }
                for tier in tiers
            ]

            return {
                "status": "success",
                "tiers": tier_list,
                "total_tiers": len(tier_list),
            }

        except Exception as e:
            logger.exception(f"Error listing donation tiers: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_payment_providers",
        title="List Payment Providers",
        description="List all active payment providers (Ko-fi, GitHub Sponsors, etc.)",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_payment_providers(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List all active payment providers for the current ecosystem.

        Returns:
            Dict containing list of providers with names and button text
        """
        from modules.models import DonationConfig, PaymentProvider

        db = self._get_db_session()
        try:
            # Resolve ecosystem
            eco_id = resolve_ecosystem_id(ecosystem_id, self.context)
            if not eco_id:
                return {"status": "error", "error": "No ecosystem context available"}

            # Get donation config
            config = (
                db.query(DonationConfig)
                .filter(DonationConfig.ecosystem_id == eco_id)
                .first()
            )

            if not config:
                return {
                    "status": "success",
                    "providers": [],
                    "message": "No donation configuration found",
                }

            # Get active providers
            providers = (
                db.query(PaymentProvider)
                .filter(
                    PaymentProvider.config_id == config.id,
                    PaymentProvider.is_enabled == True,
                )
                .order_by(PaymentProvider.sort_order)
                .all()
            )

            provider_list = [
                {
                    "id": p.id,
                    "provider_type": p.provider_type,
                    "name": p.name,
                    "button_text": p.button_text,
                    "has_payment_url": bool(p.payment_url),
                }
                for p in providers
            ]

            return {
                "status": "success",
                "providers": provider_list,
                "total_providers": len(provider_list),
            }

        except Exception as e:
            logger.exception(f"Error listing payment providers: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()
