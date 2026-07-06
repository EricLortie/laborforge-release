"""Donation receipt email composition + send.

Fired (best-effort, out-of-band) off the Stripe donation webhook after a
*settled* ledger entry receives its gapless ``receipt_number``. Composes a
themed HTML + plain-text receipt from the ecosystem's ``DonationConfig``
(``thank_you_title`` / ``thank_you_message`` / ``disclaimer_text`` /
``theme_color``) and the ledger entry, then sends it through the per-ecosystem
:class:`EmailService`.

Provider-agnostic by design: which transport actually delivers (Gmail API,
Postmark, SMTP, …) is an ``EmailProvider`` configuration concern. This module
only calls ``EmailService.send_email`` and lets the configured default provider
handle delivery. See docs/architecture/PAYMENTS_GO_LIVE_PLAN.md (Phase 1E) for
the provider-enablement story.

Compliance note: launch donations are explicitly **not** tax-deductible, so the
receipt is a transactional confirmation, not a CRA/IRS tax receipt — the body
says so. The gapless ``receipt_number`` is still issued (audit trail).

Best-effort contract: the webhook has already committed the ledger row + receipt
number before this runs, so a delivery failure here must never roll that back.
``build_receipt_content`` is pure (no I/O) so it unit-tests without a provider.
"""
from __future__ import annotations

import html
import logging
from decimal import Decimal
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.models import DonationConfig, DonationLedgerEntry
from modules.services.email_service import EmailService

logger = logging.getLogger(__name__)

# Currencies we render with 2 decimal places; everything else (crypto) keeps
# its native precision.
_FIAT = {"USD", "CAD", "EUR", "GBP", "AUD", "NZD", "CHF", "JPY"}


class ReceiptEmailSkipped(Exception):
    """No receipt could be sent (e.g. the donor left no email). Not an error —
    the caller treats this as a clean no-op."""


def _esc(value: Optional[str]) -> str:
    return html.escape(value or "")


def _format_amount(entry: DonationLedgerEntry) -> str:
    amount = entry.gross_amount if entry.gross_amount is not None else Decimal("0")
    currency = (entry.currency or "USD").upper()
    if currency in _FIAT:
        return f"{currency} {amount:,.2f}"
    # Crypto: trim trailing zeros without scientific notation.
    return f"{currency} {amount.normalize():f}"


def build_receipt_content(
    config: Optional[DonationConfig],
    entry: DonationLedgerEntry,
    donor_name: Optional[str],
) -> Dict[str, str]:
    """Compose the receipt ``subject`` + plain-text ``text`` + ``html`` bodies.

    Pure: no DB or network access, so it can be unit-tested directly.
    """
    title = (config.thank_you_title if config and config.thank_you_title else "Thank you for your donation")
    message = (config.thank_you_message if config and config.thank_you_message else "Your support is appreciated.")
    disclaimer = (config.disclaimer_text if config and config.disclaimer_text else "")
    theme = (config.theme_color if config and config.theme_color else "#FFD700")
    page_title = (config.page_title if config and config.page_title else "Donation")

    amount_str = _format_amount(entry)
    receipt_no = entry.receipt_number or "—"
    greeting = f"Hi {donor_name}," if donor_name else "Hi,"

    subject = f"{title} — receipt {receipt_no}"

    text_body = "\n".join(
        line for line in [
            greeting,
            "",
            message,
            "",
            f"Amount: {amount_str}",
            f"Receipt number: {receipt_no}",
            f"Transaction: {entry.provider_type}:{entry.external_transaction_id}",
            "",
            disclaimer,
            "",
            "This is a confirmation of your donation, not a tax receipt.",
        ]
    ).strip()

    disclaimer_html = (
        f'<p style="margin:20px 0 0;font-size:12px;line-height:1.5;'
        f'color:#8e8ba3;white-space:pre-line;">{_esc(disclaimer)}</p>'
        if disclaimer else ""
    )
    html_body = f"""\
<!doctype html>
<html>
  <body style="margin:0;padding:0;background:#0a0814;font-family:Arial,Helvetica,sans-serif;color:#e8e8f0;">
    <div style="max-width:520px;margin:0 auto;padding:32px 24px;">
      <div style="border:2px solid {_esc(theme)};border-radius:16px;padding:28px;background:#140f23;">
        <h1 style="margin:0 0 8px;font-size:20px;color:{_esc(theme)};letter-spacing:0.04em;">{_esc(title)}</h1>
        <p style="margin:0 0 20px;font-size:14px;line-height:1.6;color:#c9c7d6;">{_esc(message)}</p>
        <table style="width:100%;border-collapse:collapse;font-size:14px;">
          <tr>
            <td style="padding:6px 0;color:#8e8ba3;">Amount</td>
            <td style="padding:6px 0;text-align:right;font-weight:bold;">{_esc(amount_str)}</td>
          </tr>
          <tr>
            <td style="padding:6px 0;color:#8e8ba3;">Receipt #</td>
            <td style="padding:6px 0;text-align:right;font-family:monospace;">{_esc(receipt_no)}</td>
          </tr>
        </table>
        {disclaimer_html}
        <p style="margin:16px 0 0;font-size:11px;color:#6b6880;font-style:italic;">
          This is a confirmation of your donation, not a tax receipt.
        </p>
      </div>
      <p style="text-align:center;margin:16px 0 0;font-size:11px;color:#6b6880;">{_esc(page_title)}</p>
    </div>
  </body>
</html>"""

    return {"subject": subject, "text": text_body, "html": html_body}


async def send_donation_receipt(db: Session, ledger_entry_id: int) -> Dict[str, Any]:
    """Compose and send the receipt for one settled ledger entry.

    Raises:
        ReceiptEmailSkipped: nothing to send (entry missing, or donor has no
            email on file). The caller logs and stops — not a failure.
        RuntimeError: the configured email provider rejected the send. The
            caller (celery task) retries.
    """
    entry = (
        db.query(DonationLedgerEntry)
        .filter(DonationLedgerEntry.id == ledger_entry_id)
        .first()
    )
    if not entry:
        raise ReceiptEmailSkipped(f"ledger entry {ledger_entry_id} not found")

    donor = entry.donor
    donor_email = (donor.email if donor else None) or None
    if not donor_email:
        raise ReceiptEmailSkipped(
            f"ledger entry {ledger_entry_id} has no donor email; nothing to send"
        )

    config = (
        db.query(DonationConfig)
        .filter(DonationConfig.ecosystem_id == entry.ecosystem_id)
        .first()
    )
    content = build_receipt_content(
        config, entry, donor.display_name if donor else None
    )

    service = EmailService(db, entry.ecosystem_id)
    result = await service.send_email(
        to=[donor_email],
        subject=content["subject"],
        body=content["text"],
        body_html=content["html"],
        tags=["donation_receipt"],
        metadata={
            "donation_ledger_entry_id": entry.id,
            "receipt_number": entry.receipt_number,
        },
    )

    if not getattr(result, "success", False):
        raise RuntimeError(
            f"receipt email send failed for entry {ledger_entry_id}: "
            f"{getattr(result, 'error_message', 'unknown error')}"
        )

    return {
        "success": True,
        "ledger_entry_id": entry.id,
        "message_id": getattr(result, "message_id", None),
        "to": donor_email,
    }
