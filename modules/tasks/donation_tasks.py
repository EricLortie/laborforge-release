"""Donation background tasks.

Currently just the transactional receipt email. It runs out-of-band (enqueued
from the Stripe donation webhook) so a slow mail provider never delays Stripe's
2xx ack — the webhook commits the ledger row + receipt number first, then fires
this. See modules/api/stripe_webhooks.py and
modules/services/donation_receipt_email_service.py.
"""
import asyncio
import logging
from typing import Any, Dict, Optional

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.donation_tasks.send_donation_receipt_email',
    max_retries=3,
    default_retry_delay=120,
    acks_late=True,
)
def send_donation_receipt_email(
    self,
    ledger_entry_id: int,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Compose + send the donation receipt for a settled ledger entry.

    ``ecosystem_id`` is accepted only so the DatabaseTask base stamps LogEntry
    rows with the tenant; the entry's own ecosystem drives the actual send.
    """
    from modules.services.donation_receipt_email_service import (
        ReceiptEmailSkipped,
        send_donation_receipt,
    )

    try:
        result = asyncio.run(send_donation_receipt(self.db, ledger_entry_id))
        logger.info(
            "[DONATION_RECEIPT] sent for ledger entry %s (message_id=%s)",
            ledger_entry_id, result.get("message_id"),
        )
        return result
    except ReceiptEmailSkipped as skip:
        # Donor had no email, or the row vanished — a clean no-op, not a failure.
        logger.info("[DONATION_RECEIPT] skipped for entry %s: %s", ledger_entry_id, skip)
        return {"success": False, "skipped": True, "reason": str(skip)}
    except Exception as exc:
        # Provider rejected / transient. Retry with backoff (DatabaseTask adds
        # jitter). Once a default EmailProvider is configured these succeed.
        logger.warning(
            "[DONATION_RECEIPT] send failed for entry %s: %s", ledger_entry_id, exc
        )
        raise self.retry(exc=exc)
