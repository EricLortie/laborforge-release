"""PaymentRail is the provider seam for donation checkout. The pure pieces —
the factory + the interface contract — are tested here; the Stripe driver's
SDK call and the donation-service integration verify in the stack.
"""
from unittest.mock import MagicMock

import pytest

from modules.services.payment_rails import (
    CheckoutRequest,
    CheckoutSession,
    PaymentRail,
    PaymentRailError,
    StripePaymentRail,
    available_payment_rails,
    register_payment_rail,
    resolve_payment_rail,
)


def test_resolve_stripe_default_and_case_insensitive():
    assert isinstance(resolve_payment_rail(), StripePaymentRail)
    assert isinstance(resolve_payment_rail("stripe"), StripePaymentRail)
    assert isinstance(resolve_payment_rail("STRIPE"), StripePaymentRail)
    assert resolve_payment_rail("stripe").provider_type == "stripe"


def test_unknown_rail_raises():
    with pytest.raises(PaymentRailError):
        resolve_payment_rail("does-not-exist")


def test_register_then_resolve_a_new_rail():
    class FakeRail(PaymentRail):
        provider_type = "fake"

        def is_available(self):
            return None

        def create_checkout_session(self, req):
            return CheckoutSession(checkout_url="https://pay/" + req.currency, session_id="sess_1")

    register_payment_rail("fake", FakeRail)
    assert "fake" in available_payment_rails()
    rail = resolve_payment_rail("fake")
    assert isinstance(rail, FakeRail)

    # The interface contract: a request in, a CheckoutSession out.
    req = CheckoutRequest(
        amount_cents=500, currency="usd", line_items=[], success_url="s",
        cancel_url="c", metadata={"ecosystem_id": "1"},
    )
    assert rail.is_available() is None
    out = rail.create_checkout_session(req)
    assert isinstance(out, CheckoutSession)
    assert out.session_id == "sess_1"


def test_stripe_unavailable_when_no_key(monkeypatch):
    # No STRIPE_SECRET_KEY -> is_available returns a human reason (when the SDK
    # is importable; if it isn't, we still get a non-None reason, which is the
    # contract this test cares about).
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    reason = StripePaymentRail().is_available()
    assert reason is not None and isinstance(reason, str)


def _fake_stripe():
    fake = MagicMock()
    fake.api_key = "sk_test_x"
    fake.checkout.Session.create.return_value = MagicMock(
        url="https://checkout.stripe/x", id="cs_test_1"
    )
    return fake


def _checkout_req(**kw):
    base = dict(
        amount_cents=5000,
        currency="usd",
        line_items=[{"price_data": {}}],
        success_url="s",
        cancel_url="c",
        metadata={"ecosystem_id": "1"},
    )
    base.update(kw)
    return CheckoutRequest(**base)


def test_direct_charge_routes_to_connected_account(monkeypatch):
    """A tenant with a connected account → session created ON it (Stripe Connect
    Direct charge), so the tenant is the merchant of record."""
    rail = StripePaymentRail()
    fake = _fake_stripe()
    monkeypatch.setattr(rail, "_stripe", lambda: fake)

    out = rail.create_checkout_session(_checkout_req(stripe_account="acct_123"))

    assert out.session_id == "cs_test_1"
    kwargs = fake.checkout.Session.create.call_args.kwargs
    assert kwargs.get("stripe_account") == "acct_123"


def test_platform_charge_omits_stripe_account(monkeypatch):
    """No connected account → no stripe_account kwarg → platform account
    (the pre-Connect behaviour is preserved exactly)."""
    rail = StripePaymentRail()
    fake = _fake_stripe()
    monkeypatch.setattr(rail, "_stripe", lambda: fake)

    rail.create_checkout_session(_checkout_req())

    kwargs = fake.checkout.Session.create.call_args.kwargs
    assert "stripe_account" not in kwargs
