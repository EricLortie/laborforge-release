"""Payment-rail abstraction — the provider seam for donation checkout.

Every other backend in LaborForge (LLM, storage, secrets, MCP, voice) is a
swappable provider; payment was the one place hardcoded to a single vendor
(Stripe). This module is the seam so a new rail — Coinbase Commerce, a
self-hosted BTCPay invoice, an x402/stablecoin path — slides in as a driver
without touching the donation flow.

Stripe is the only driver today. ``donation_checkout_service`` dispatches
through ``resolve_payment_rail``; switching or adding a rail later means
registering a driver, not rewriting the checkout. Keyed by
``PaymentProvider.provider_type``.
"""
from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Type

logger = logging.getLogger(__name__)


class PaymentRailError(Exception):
    """A rail could not create a checkout session (config / availability / SDK)."""


@dataclass
class CheckoutRequest:
    """Rail-agnostic checkout inputs. The donation service builds this; each
    rail uses the fields it needs (Stripe uses ``line_items``; a crypto rail
    would use ``amount_cents`` + ``currency`` + ``product_name``)."""
    amount_cents: int
    currency: str
    line_items: List[Dict[str, Any]]
    success_url: str
    cancel_url: str
    metadata: Dict[str, str]
    donor_email: Optional[str] = None
    client_reference_id: Optional[str] = None
    product_name: Optional[str] = None
    # Stripe Connect (Direct charge): when set, the session is created ON this
    # connected account (``acct_…``) so the tenant is the merchant of record.
    # ``None`` → the platform account (default, unchanged behaviour).
    stripe_account: Optional[str] = None


@dataclass
class CheckoutSession:
    """Rail-agnostic result handed back to the donation service."""
    checkout_url: str
    session_id: str


class PaymentRail(ABC):
    """One payment backend. Stripe today; crypto / others register later."""

    provider_type: str = "abstract"

    @abstractmethod
    def is_available(self) -> Optional[str]:
        """Return None when the rail is ready, else a human-readable reason it
        cannot process (missing SDK, unconfigured key, ...)."""

    @abstractmethod
    def create_checkout_session(self, req: CheckoutRequest) -> CheckoutSession:
        """Create a hosted checkout session for a one-time payment."""


class StripePaymentRail(PaymentRail):
    """The launch rail. Wraps the Stripe SDK behind the interface — behaviour
    is identical to the original inline checkout path."""

    provider_type = "stripe"

    def _stripe(self):
        try:
            import stripe
            stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
            return stripe
        except ImportError:
            logger.warning("Stripe library not installed.")
            return None

    def is_available(self) -> Optional[str]:
        stripe = self._stripe()
        if stripe is None:
            return "Stripe integration not installed on platform"
        if not stripe.api_key:
            return "STRIPE_SECRET_KEY not configured — donations cannot be processed"
        return None

    def create_checkout_session(self, req: CheckoutRequest) -> CheckoutSession:
        stripe = self._stripe()
        if stripe is None:
            raise PaymentRailError("Stripe integration not installed on platform")
        create_kwargs: Dict[str, Any] = dict(
            mode="payment",
            line_items=req.line_items,
            success_url=req.success_url,
            cancel_url=req.cancel_url,
            customer_email=req.donor_email or None,
            metadata=req.metadata,
            client_reference_id=req.client_reference_id,
        )
        # Stripe Connect Direct charge: create the session ON the tenant's
        # connected account so they are the merchant of record (their name on
        # the hosted checkout, their payout). Absent → platform account.
        if req.stripe_account:
            create_kwargs["stripe_account"] = req.stripe_account
        try:
            session = stripe.checkout.Session.create(**create_kwargs)
        except Exception as exc:  # noqa: BLE001 -- surfaced as PaymentRailError
            logger.exception("Stripe Checkout session create failed: %s", exc)
            raise PaymentRailError(f"Stripe session create failed: {exc}") from exc
        return CheckoutSession(checkout_url=session.url, session_id=session.id)


# Registry of rail drivers, keyed by PaymentProvider.provider_type.
_RAILS: Dict[str, Type[PaymentRail]] = {
    "stripe": StripePaymentRail,
}


def resolve_payment_rail(provider_type: str = "stripe") -> PaymentRail:
    """Return the rail driver for a provider_type (case-insensitive)."""
    cls = _RAILS.get((provider_type or "stripe").lower())
    if cls is None:
        raise PaymentRailError(
            f"No payment rail registered for provider_type={provider_type!r}"
        )
    return cls()


def register_payment_rail(provider_type: str, rail_cls: Type[PaymentRail]) -> None:
    """Register a new rail driver (e.g. a crypto / BTCPay / x402 path).

    Lets a future rail land without editing this module's registry inline.
    """
    _RAILS[(provider_type or "").lower()] = rail_cls


def available_payment_rails() -> List[str]:
    """Provider_types with a registered driver."""
    return sorted(_RAILS.keys())
