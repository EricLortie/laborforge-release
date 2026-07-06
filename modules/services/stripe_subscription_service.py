"""
Stripe Subscription Service

Handles Stripe-specific subscription operations including:
- Customer management
- Checkout session creation
- Billing portal access
- Webhook event processing
- Subscription synchronization
"""

import logging
import os
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.models import (
    SubscriptionConfig,
    SubscriptionTier,
    EcosystemSubscription,
    SubscriptionBillingEvent,
    Ecosystem,
)

logger = logging.getLogger(__name__)


def _get_stripe():
    """Lazy import stripe to avoid import errors if not installed."""
    try:
        import stripe
        stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
        return stripe
    except ImportError:
        logger.warning("Stripe library not installed. Subscription payments disabled.")
        return None


class StripeSubscriptionService:
    """
    Service for Stripe subscription integration.

    Handles all Stripe-specific operations for the subscription system.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
    ):
        """
        Initialize the service.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.stripe = _get_stripe()

    # =========================================================================
    # CUSTOMER MANAGEMENT
    # =========================================================================

    def get_or_create_customer(
        self,
        email: str,
        name: Optional[str] = None,
    ) -> Optional[str]:
        """
        Get existing Stripe customer or create a new one.

        Args:
            email: Customer email
            name: Customer name

        Returns:
            Stripe customer ID or None if Stripe unavailable
        """
        if not self.stripe:
            return None

        config = self._get_config()
        if config and config.stripe_customer_id:
            return config.stripe_customer_id

        # Create new customer
        try:
            ecosystem = self._get_ecosystem()
            customer = self.stripe.Customer.create(
                email=email,
                name=name or (ecosystem.name if ecosystem else None),
                metadata={
                    "ecosystem_id": str(self.ecosystem_id),
                    "ecosystem_slug": ecosystem.slug if ecosystem else "",
                },
            )

            # Save customer ID to config
            if not config:
                config = SubscriptionConfig(
                    ecosystem_id=self.ecosystem_id,
                    is_enabled=True,
                    billing_email=email,
                    billing_name=name,
                )
                self.db.add(config)

            config.stripe_customer_id = customer.id
            config.billing_email = email
            if name:
                config.billing_name = name

            self.db.commit()

            logger.info(f"Created Stripe customer {customer.id} for ecosystem {self.ecosystem_id}")
            return customer.id

        except Exception as e:
            logger.error(f"Failed to create Stripe customer: {e}")
            return None

    def update_customer(
        self,
        email: Optional[str] = None,
        name: Optional[str] = None,
    ) -> bool:
        """
        Update Stripe customer details.

        Args:
            email: New email
            name: New name

        Returns:
            True if updated successfully
        """
        if not self.stripe:
            return False

        config = self._get_config()
        if not config or not config.stripe_customer_id:
            return False

        try:
            update_data = {}
            if email:
                update_data["email"] = email
            if name:
                update_data["name"] = name

            if update_data:
                self.stripe.Customer.modify(config.stripe_customer_id, **update_data)

                if email:
                    config.billing_email = email
                if name:
                    config.billing_name = name
                self.db.commit()

            return True
        except Exception as e:
            logger.error(f"Failed to update Stripe customer: {e}")
            return False

    # =========================================================================
    # CHECKOUT & PORTAL
    # =========================================================================

    def create_checkout_session(
        self,
        tier_slug: str,
        billing_interval: str = "monthly",
        success_url: str = "/settings/billing?success=true",
        cancel_url: str = "/settings/billing?canceled=true",
        customer_email: Optional[str] = None,
    ) -> Optional[Dict[str, str]]:
        """
        Create a Stripe Checkout session for subscription.

        Args:
            tier_slug: Subscription tier slug
            billing_interval: 'monthly' or 'yearly'
            success_url: Redirect URL on success
            cancel_url: Redirect URL on cancel
            customer_email: Customer email for new customers

        Returns:
            Dict with 'checkout_url' and 'session_id', or None on failure
        """
        if not self.stripe:
            return None

        tier = (
            self.db.query(SubscriptionTier)
            .filter(SubscriptionTier.slug == tier_slug)
            .first()
        )
        if not tier:
            logger.error(f"Tier not found: {tier_slug}")
            return None

        # Get the appropriate price ID
        price_id = (
            tier.stripe_price_yearly_id if billing_interval == "yearly"
            else tier.stripe_price_monthly_id
        )
        if not price_id:
            logger.error(f"No Stripe price configured for tier {tier_slug} ({billing_interval})")
            return None

        try:
            config = self._get_config()
            customer_id = config.stripe_customer_id if config else None

            session_params = {
                "mode": "subscription",
                "line_items": [{"price": price_id, "quantity": 1}],
                "success_url": success_url,
                "cancel_url": cancel_url,
                "metadata": {
                    "ecosystem_id": str(self.ecosystem_id),
                    "tier_slug": tier_slug,
                    "billing_interval": billing_interval,
                },
                "subscription_data": {
                    "metadata": {
                        "ecosystem_id": str(self.ecosystem_id),
                        "tier_slug": tier_slug,
                    },
                },
            }

            if customer_id:
                session_params["customer"] = customer_id
            elif customer_email:
                session_params["customer_email"] = customer_email

            session = self.stripe.checkout.Session.create(**session_params)

            logger.info(
                f"Created checkout session for ecosystem {self.ecosystem_id}: "
                f"tier={tier_slug}, interval={billing_interval}"
            )

            return {
                "checkout_url": session.url,
                "session_id": session.id,
            }

        except Exception as e:
            logger.error(f"Failed to create checkout session: {e}")
            return None

    def create_portal_session(
        self,
        return_url: str = "/settings/billing",
    ) -> Optional[str]:
        """
        Create a Stripe Billing Portal session.

        Args:
            return_url: URL to return to after portal

        Returns:
            Portal URL or None on failure
        """
        if not self.stripe:
            return None

        config = self._get_config()
        if not config or not config.stripe_customer_id:
            logger.error(f"No Stripe customer for ecosystem {self.ecosystem_id}")
            return None

        try:
            session = self.stripe.billing_portal.Session.create(
                customer=config.stripe_customer_id,
                return_url=return_url,
            )
            return session.url
        except Exception as e:
            logger.error(f"Failed to create billing portal session: {e}")
            return None

    # =========================================================================
    # SUBSCRIPTION SYNC
    # =========================================================================

    def sync_subscription_from_stripe(
        self,
        stripe_subscription_id: str,
    ) -> Optional[EcosystemSubscription]:
        """
        Sync subscription state from Stripe.

        Args:
            stripe_subscription_id: Stripe subscription ID

        Returns:
            Updated EcosystemSubscription or None on failure
        """
        if not self.stripe:
            return None

        try:
            stripe_sub = self.stripe.Subscription.retrieve(stripe_subscription_id)

            subscription = (
                self.db.query(EcosystemSubscription)
                .filter(EcosystemSubscription.stripe_subscription_id == stripe_subscription_id)
                .first()
            )

            if not subscription:
                # Create new subscription from Stripe data
                tier_slug = stripe_sub.metadata.get("tier_slug")
                tier = (
                    self.db.query(SubscriptionTier)
                    .filter(SubscriptionTier.slug == tier_slug)
                    .first()
                ) if tier_slug else None

                if not tier:
                    logger.error(f"Cannot sync subscription - tier not found: {tier_slug}")
                    return None

                subscription = EcosystemSubscription(
                    ecosystem_id=self.ecosystem_id,
                    tier_id=tier.id,
                    stripe_subscription_id=stripe_subscription_id,
                )
                self.db.add(subscription)

            # Update from Stripe
            subscription.stripe_status = stripe_sub.status
            subscription.status = self._map_stripe_status(stripe_sub.status)
            subscription.billing_interval = (
                "yearly" if stripe_sub.items.data[0].price.recurring.interval == "year"
                else "monthly"
            )

            if stripe_sub.current_period_start:
                subscription.current_period_start = datetime.fromtimestamp(
                    stripe_sub.current_period_start, tz=timezone.utc
                )
            if stripe_sub.current_period_end:
                subscription.current_period_end = datetime.fromtimestamp(
                    stripe_sub.current_period_end, tz=timezone.utc
                )
            if stripe_sub.canceled_at:
                subscription.canceled_at = datetime.fromtimestamp(
                    stripe_sub.canceled_at, tz=timezone.utc
                )

            self.db.commit()
            self.db.refresh(subscription)

            logger.info(f"Synced subscription {stripe_subscription_id} from Stripe")
            return subscription

        except Exception as e:
            logger.error(f"Failed to sync subscription from Stripe: {e}")
            return None

    # =========================================================================
    # WEBHOOK HANDLING
    # =========================================================================

    def handle_webhook_event(
        self,
        event_id: str,
        event_type: str,
        event_data: Dict[str, Any],
    ) -> bool:
        """
        Handle a Stripe webhook event.

        Args:
            event_id: Stripe event ID
            event_type: Event type (e.g., 'invoice.paid')
            event_data: Event payload

        Returns:
            True if processed successfully
        """
        # Check for duplicate
        existing = (
            self.db.query(SubscriptionBillingEvent)
            .filter(SubscriptionBillingEvent.stripe_event_id == event_id)
            .first()
        )
        if existing:
            logger.info(f"Duplicate webhook event: {event_id}")
            return True

        # Log the event
        billing_event = SubscriptionBillingEvent(
            stripe_event_id=event_id,
            stripe_event_type=event_type,
            event_data=event_data,
            ecosystem_id=self.ecosystem_id,
        )
        self.db.add(billing_event)

        try:
            # Route to appropriate handler
            if event_type == "invoice.paid":
                self._handle_invoice_paid(event_data)
            elif event_type == "invoice.payment_failed":
                self._handle_payment_failed(event_data)
            elif event_type == "customer.subscription.created":
                self._handle_subscription_created(event_data)
            elif event_type == "customer.subscription.updated":
                self._handle_subscription_updated(event_data)
            elif event_type == "customer.subscription.deleted":
                self._handle_subscription_deleted(event_data)
            elif event_type == "checkout.session.completed":
                self._handle_checkout_completed(event_data)

            billing_event.processed = True
            billing_event.processed_at = datetime.now(timezone.utc)

        except Exception as e:
            billing_event.processing_error = str(e)
            logger.error(f"Failed to process webhook {event_type}: {e}")

        self.db.commit()
        return billing_event.processed

    def _handle_invoice_paid(self, event_data: Dict[str, Any]) -> None:
        """Handle invoice.paid event - reset usage counters."""
        invoice = event_data.get("object", {})
        subscription_id = invoice.get("subscription")

        if subscription_id:
            subscription = (
                self.db.query(EcosystemSubscription)
                .filter(EcosystemSubscription.stripe_subscription_id == subscription_id)
                .first()
            )
            if subscription:
                # Reset usage counters for new billing period
                subscription.current_llm_spend_usd = Decimal("0")
                subscription.current_vm_hours_used = Decimal("0")
                subscription.current_platform_agent_calls = 0
                subscription.overage_charges_usd = Decimal("0")
                subscription.status = "active"
                subscription.grace_period_started_at = None

                # Update period dates
                period_start = invoice.get("period_start")
                period_end = invoice.get("period_end")
                if period_start:
                    subscription.current_period_start = datetime.fromtimestamp(
                        period_start, tz=timezone.utc
                    )
                if period_end:
                    subscription.current_period_end = datetime.fromtimestamp(
                        period_end, tz=timezone.utc
                    )

                logger.info(f"Reset usage counters for subscription {subscription.id}")

    def _handle_payment_failed(self, event_data: Dict[str, Any]) -> None:
        """Handle invoice.payment_failed event - enter grace period."""
        invoice = event_data.get("object", {})
        subscription_id = invoice.get("subscription")

        if subscription_id:
            subscription = (
                self.db.query(EcosystemSubscription)
                .filter(EcosystemSubscription.stripe_subscription_id == subscription_id)
                .first()
            )
            if subscription and subscription.status == "active":
                subscription.status = "past_due"
                subscription.grace_period_started_at = datetime.now(timezone.utc)
                logger.warning(f"Subscription {subscription.id} entered grace period")

    def _handle_subscription_created(self, event_data: Dict[str, Any]) -> None:
        """Handle customer.subscription.created event."""
        stripe_sub = event_data.get("object", {})
        self.sync_subscription_from_stripe(stripe_sub.get("id"))

    def _handle_subscription_updated(self, event_data: Dict[str, Any]) -> None:
        """Handle customer.subscription.updated event."""
        stripe_sub = event_data.get("object", {})
        subscription_id = stripe_sub.get("id")

        subscription = (
            self.db.query(EcosystemSubscription)
            .filter(EcosystemSubscription.stripe_subscription_id == subscription_id)
            .first()
        )
        if subscription:
            subscription.stripe_status = stripe_sub.get("status")
            subscription.status = self._map_stripe_status(stripe_sub.get("status"))

            # Handle tier changes
            new_price_id = stripe_sub.get("items", {}).get("data", [{}])[0].get("price", {}).get("id")
            if new_price_id:
                new_tier = (
                    self.db.query(SubscriptionTier)
                    .filter(
                        (SubscriptionTier.stripe_price_monthly_id == new_price_id) |
                        (SubscriptionTier.stripe_price_yearly_id == new_price_id)
                    )
                    .first()
                )
                if new_tier and new_tier.id != subscription.tier_id:
                    subscription.tier_id = new_tier.id
                    logger.info(f"Updated subscription {subscription.id} to tier {new_tier.slug}")

    def _handle_subscription_deleted(self, event_data: Dict[str, Any]) -> None:
        """Handle customer.subscription.deleted event."""
        stripe_sub = event_data.get("object", {})
        subscription_id = stripe_sub.get("id")

        subscription = (
            self.db.query(EcosystemSubscription)
            .filter(EcosystemSubscription.stripe_subscription_id == subscription_id)
            .first()
        )
        if subscription:
            subscription.status = "canceled"
            subscription.canceled_at = datetime.now(timezone.utc)
            logger.info(f"Subscription {subscription.id} canceled via webhook")

    def _handle_checkout_completed(self, event_data: Dict[str, Any]) -> None:
        """Handle checkout.session.completed event."""
        session = event_data.get("object", {})
        subscription_id = session.get("subscription")
        customer_id = session.get("customer")

        # Update customer ID if needed
        config = self._get_config()
        if config and not config.stripe_customer_id and customer_id:
            config.stripe_customer_id = customer_id
            self.db.commit()

        # Sync the new subscription
        if subscription_id:
            self.sync_subscription_from_stripe(subscription_id)

    # =========================================================================
    # HELPERS
    # =========================================================================

    def _get_config(self) -> Optional[SubscriptionConfig]:
        """Get subscription config for this ecosystem."""
        return (
            self.db.query(SubscriptionConfig)
            .filter(SubscriptionConfig.ecosystem_id == self.ecosystem_id)
            .first()
        )

    def _get_ecosystem(self) -> Optional[Ecosystem]:
        """Get the ecosystem."""
        return (
            self.db.query(Ecosystem)
            .filter(Ecosystem.id == self.ecosystem_id)
            .first()
        )

    def _map_stripe_status(self, stripe_status: str) -> str:
        """Map Stripe subscription status to our status."""
        mapping = {
            "active": "active",
            "past_due": "past_due",
            "canceled": "canceled",
            "unpaid": "suspended",
            "incomplete": "trialing",
            "incomplete_expired": "canceled",
            "trialing": "trialing",
            "paused": "suspended",
        }
        return mapping.get(stripe_status, "active")


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================


def get_stripe_subscription_service(
    db: Session,
    ecosystem_id: int,
) -> StripeSubscriptionService:
    """
    Factory function to create a StripeSubscriptionService.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID

    Returns:
        StripeSubscriptionService instance
    """
    return StripeSubscriptionService(db, ecosystem_id)
