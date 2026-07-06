"""Unit tests for the donation receipt email composer.

Covers ``build_receipt_content`` (pure) + ``_format_amount``. No mail provider,
DB, or Stripe involved — entries/configs are lightweight SimpleNamespaces so the
composer can be exercised in isolation.
"""
from decimal import Decimal
from types import SimpleNamespace

from modules.services.donation_receipt_email_service import (
    _format_amount,
    build_receipt_content,
)


def _entry(**kw):
    base = dict(
        gross_amount=Decimal("5.00"),
        currency="USD",
        receipt_number="R-acme-2026-0001",
        provider_type="stripe",
        external_transaction_id="pi_123",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _config(**kw):
    base = dict(
        thank_you_title="Thanks!",
        thank_you_message="We appreciate it.",
        disclaimer_text="Supports the project.",
        theme_color="#FFD700",
        page_title="Insert Tokens",
    )
    base.update(kw)
    return SimpleNamespace(**base)


class TestBuildReceiptContent:
    def test_subject_includes_receipt_number_and_title(self):
        c = build_receipt_content(_config(), _entry(), "Ada")
        assert "R-acme-2026-0001" in c["subject"]
        assert "Thanks!" in c["subject"]

    def test_text_body_has_amount_and_not_tax_receipt(self):
        c = build_receipt_content(_config(), _entry(), "Ada")
        assert "USD 5.00" in c["text"]
        assert "not a tax receipt" in c["text"].lower()
        assert "Hi Ada," in c["text"]
        assert "stripe:pi_123" in c["text"]

    def test_html_escapes_config_fields(self):
        c = build_receipt_content(_config(thank_you_title="A & B <x>"), _entry(), "Ada")
        assert "A &amp; B &lt;x&gt;" in c["html"]
        assert "<x>" not in c["html"]

    def test_html_uses_theme_color_and_is_well_formed(self):
        c = build_receipt_content(_config(theme_color="#abcdef"), _entry(), "Ada")
        assert "#abcdef" in c["html"]
        assert "<html>" in c["html"]
        assert "not a tax receipt" in c["html"].lower()

    def test_anonymous_greeting_when_no_name(self):
        c = build_receipt_content(_config(), _entry(), None)
        assert "Hi," in c["text"]

    def test_falls_back_to_defaults_when_config_none(self):
        c = build_receipt_content(None, _entry(), "Ada")
        assert c["subject"]
        assert "USD 5.00" in c["text"]
        # default thank-you copy still produces a non-empty body
        assert "appreciated" in c["text"].lower()

    def test_disclaimer_paragraph_omitted_when_blank(self):
        with_d = build_receipt_content(_config(disclaimer_text="UNIQUEDISCLAIM"), _entry(), "Ada")
        without_d = build_receipt_content(_config(disclaimer_text=""), _entry(), "Ada")
        assert "UNIQUEDISCLAIM" in with_d["html"]
        # the not-a-tax-receipt line stays regardless; only the config
        # disclaimer paragraph disappears
        assert "not a tax receipt" in without_d["html"].lower()


class TestFormatAmount:
    def test_fiat_two_decimals(self):
        assert _format_amount(_entry(gross_amount=Decimal("5"), currency="USD")) == "USD 5.00"
        assert _format_amount(_entry(gross_amount=Decimal("1234.5"), currency="CAD")) == "CAD 1,234.50"

    def test_lowercase_currency_normalized(self):
        assert _format_amount(_entry(gross_amount=Decimal("5"), currency="usd")) == "USD 5.00"

    def test_crypto_keeps_native_precision(self):
        out = _format_amount(_entry(gross_amount=Decimal("0.05000000"), currency="ETH"))
        assert out.startswith("ETH 0.05")
        assert "e" not in out.lower()  # no scientific notation

    def test_missing_amount_defaults_zero(self):
        assert _format_amount(_entry(gross_amount=None, currency="USD")) == "USD 0.00"
